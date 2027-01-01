import json
import shutil
import sys
import tempfile
import unittest
from dataclasses import replace
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest.mock import patch

from coord_ecosystem import (
    CoordinationTopology,
    TopologyConfig,
    WorkflowGraphResolver,
    materialize_domain_store,
)
from managed_ai_etl.core.contract import ConnectorRegistry, Target, digest
from managed_ai_etl.core.runtime import InboundRuntime
from managed_ai_information.store.system import System

from products_observer import (
    EditionPin,
    ProductsObserver,
    ProgressRuleError,
    ServedCapture,
    ServedCaptureReceipt,
    WorkflowAdoptionConflict,
    adopt_workflows,
    install_workflows,
    publish_reconciliation,
    read_edition,
    read_landing_stages,
    read_progress_journeys,
    resolve_source_passage,
    validate_progress_view,
)

ROOT = Path(__file__).resolve().parents[1]
TARGET: Target = {
    "receiver": "products",
    "artifact": "workflow-package",
    "destination": "domain",
    "authority_scope": "test",
}
STAMP = "2026-01-01T00:00:00Z"


def file_digest(path):
    return sha256(path.read_bytes()).hexdigest()


class Journal:
    def __init__(self):
        self.records = {}

    def get(self, key):
        return self.records.get(key)

    def put_once(self, key, value):
        return self.records.setdefault(key, value)

    def scan(self, prefix):
        return (value for key, value in self.records.items() if key.startswith(prefix))


class ProductsObserverTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.package = self.root / "package"
        self.package.mkdir()
        for name in (
            "README.md",
            "capability-coverage.json",
            "catalogue.json",
            "domain.json",
            "products-graph-standup.json",
            "workflow_records.json",
        ):
            shutil.copyfile(ROOT / name, self.package / name)
        shutil.copytree(ROOT / "practices", self.package / "practices")
        if (ROOT / "schemas").is_dir():
            shutil.copytree(ROOT / "schemas", self.package / "schemas")
        if (ROOT / "bindings" / "binding.json").is_file():
            (self.package / "bindings").mkdir(exist_ok=True)
            shutil.copyfile(ROOT / "bindings" / "binding.json", self.package / "bindings" / "binding.json")

    def read(self, occurrence="first"):
        return read_edition(
            self.package, occurrence, file_digest(self.package / "domain.json")
        )

    def write_json(self, name, document):
        (self.package / name).write_text(json.dumps(document), encoding="utf-8")

    def read_json(self, name):
        return json.loads((self.package / name).read_bytes())

    def materialize(self, store, pin, installer=install_workflows):
        return materialize_domain_store(
            self.package,
            store,
            expected_domain_sha256=pin,
            verified_installer=installer,
        )

    def workflow_heads(self, store):
        if not (store / "system.json").is_file():
            return {}
        with System(store) as system:
            return {row["id"]: row for row in system.records() if row["id"] != "goal"}

    def prepared_store(self, rows):
        store = self.root / "prepared"
        System.initialize(
            store,
            {"contribution": "Prepare an existing workflow store"},
            domains=[self.package / "domain.json"],
        )
        with System(store) as system:
            for row in rows:
                system.put(row, 0)
            system.put({"id": "existing-note", "kind": "observation", "content": {}}, 0)
        return store

    def resolve(self, store):
        for slot in ("work", "artifacts"):
            path = self.root / slot
            if not path.exists():
                System.initialize(path, {"contribution": "Resolve workflows"})
        config = TopologyConfig(
            self.root / "work", self.root / "artifacts", {"products": store}
        )
        with CoordinationTopology(config) as topology:
            return WorkflowGraphResolver(topology).resolve_domain("products")

    def reseal(self, catalogue=None):
        if catalogue is None:
            catalogue = self.read_json("catalogue.json")
        for member in catalogue["sources"]:
            path = self.package / member["path"]
            member.update(sha256=file_digest(path), bytes=path.stat().st_size)
        self.write_json("catalogue.json", catalogue)
        domain = self.read_json("domain.json")
        domain["catalogue"]["sha256"] = file_digest(self.package / "catalogue.json")
        self.write_json("domain.json", domain)

    def test_published_package_has_eleven_verified_members(self):
        edition = self.read()
        expected = len(self.read_json("catalogue.json")["sources"]) + 2
        self.assertEqual(len(edition.members), expected)
        self.assertGreaterEqual(len(edition.members), 13)
        self.assertIn(
            "workflow_records.json", [member["path"] for member in edition.manifest()]
        )

    def test_direct_file_loading_uses_the_sibling_validator(self):
        spec = spec_from_file_location("direct_products_observer", ROOT / "products_observer.py")
        observer = module_from_spec(spec)
        module_path = [entry for entry in sys.path if Path(entry).resolve() != ROOT]
        with (
            patch.object(sys, "path", module_path),
            patch.dict(sys.modules, {spec.name: observer, "products_workflow_validation": None}),
        ):
            spec.loader.exec_module(observer)
            edition = observer.read_edition(
                self.package, "first", file_digest(self.package / "domain.json")
            )
        self.assertEqual(edition.manifest(), self.read().manifest())

    def test_rejects_wrong_domain_or_catalogue_pin(self):
        with self.assertRaisesRegex(ValueError, "selected manifest changed"):
            read_edition(self.package, "first", "0" * 64)
        (self.package / "catalogue.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "catalogue pin mismatch"):
            self.read()

    def test_rejects_changed_workflow_before_publication(self):
        store = self.root / "store"
        manifest = self.package / "domain.json"
        pin = file_digest(manifest)
        System.initialize(
            store, {"contribution": "Test verified workflows"}, domains=[manifest]
        )
        (self.package / "workflow_records.json").write_bytes(b"{}")
        with System(store) as system:
            with self.assertRaises(ValueError):
                install_workflows(system, self.package, pin)
            self.assertEqual([row["id"] for row in system.records()], ["goal"])

    def test_rejects_cycle_edge_even_when_bytes_are_pinned(self):
        workflow = self.read_json("workflow_records.json")
        row = next(
            row for row in workflow["records"] if row["kind"] == "workflow-family"
        )
        row["relations"][0]["target"] = row["id"]
        self.write_json("workflow_records.json", workflow)
        self.reseal()
        with self.assertRaisesRegex(ValueError, "unpermitted workflow edge"):
            self.read()

    def test_rejects_content_that_overrides_typed_edges(self):
        workflow = self.read_json("workflow_records.json")
        step = next(
            row for row in workflow["records"] if row["kind"] == "workflow-step"
        )
        step["content"]["role_id"] = "different-role"
        self.write_json("workflow_records.json", workflow)
        self.reseal()
        with self.assertRaisesRegex(ValueError, "invalid workflow content"):
            self.read()

    def test_predecessor_without_catalogue_pin_requires_independent_workflow_pin(self):
        catalogue = self.read_json("catalogue.json")
        expected_members = len(catalogue["sources"]) + 2
        catalogue["sources"] = [
            s for s in catalogue["sources"] if s["path"] != "workflow_records.json"
        ]
        self.reseal(catalogue)
        with self.assertRaisesRegex(ValueError, "exact catalogue pin"):
            self.read()
        predecessor = read_edition(
            self.package,
            "old",
            file_digest(self.package / "domain.json"),
            legacy_workflow_sha256=file_digest(self.package / "workflow_records.json"),
        )
        self.assertEqual(len(predecessor.members), expected_members)

    def test_install_publishes_one_batch_and_replays_it(self):
        store = self.root / "store"
        manifest = self.package / "domain.json"
        pin = file_digest(manifest)
        System.initialize(
            store, {"contribution": "Test verified workflows"}, domains=[manifest]
        )
        with System(store) as system:
            receipt = install_workflows(system, self.package, pin)
            self.assertEqual(len(receipt["records"]), 40)
            self.assertEqual(install_workflows(system, self.package, pin), receipt)
            self.assertEqual(len(system.records()), 41)

    def test_coordination_materializes_and_resolves_all_families(self):
        store = self.root / "verified"
        pin = file_digest(self.package / "domain.json")
        receipts = []

        def installer(system, package, received_pin):
            self.assertEqual(received_pin, pin)
            receipts.append(install_workflows(system, package, received_pin))

        self.assertEqual(self.materialize(store, pin, installer), store)
        self.assertEqual(len(self.workflow_heads(store)), 40)
        self.assertEqual(self.materialize(store, pin, installer), store)
        self.assertEqual(len(receipts[0]["records"]), 40)
        self.assertEqual(receipts[0], receipts[1])
        families = self.resolve(store)
        self.assertEqual(len(families), 7)
        for family in families:
            self.assertTrue(family.steps)
            self.assertTrue(
                all(step.role_id in family.role_ids() for step in family.steps)
            )

    def test_install_refuses_an_unlisted_nested_package_member(self):
        (self.package / "practices" / "extra.txt").write_bytes(b"unlisted")
        store = self.root / "unlisted"
        with self.assertRaisesRegex(ValueError, "unexpected package member"):
            self.materialize(store, file_digest(self.package / "domain.json"))
        self.assertEqual(self.workflow_heads(store), {})

    def test_install_refuses_a_catalogued_member_outside_products_inventory(self):
        catalogue = self.read_json("catalogue.json")
        catalogue["sources"].append({
            **catalogue["sources"][0],
            "id": "products/unlisted.txt",
            "path": "unlisted.txt",
        })
        (self.package / "unlisted.txt").write_bytes(b"unlisted")
        self.reseal(catalogue)
        store = self.root / "unlisted-catalogue"
        with self.assertRaisesRegex(ValueError, "products package inventory mismatch"):
            self.materialize(store, file_digest(self.package / "domain.json"))
        self.assertEqual(self.workflow_heads(store), {})

    def test_coordination_refuses_catalogue_pinned_workflows_without_authority(self):
        pin = file_digest(self.package / "domain.json")
        for index, kwargs in enumerate(
            (
                {},
                {"expected_domain_sha256": pin},
                {"verified_installer": install_workflows},
            )
        ):
            store = self.root / f"missing-authority-{index}"
            with (
                self.subTest(kwargs=kwargs),
                self.assertRaisesRegex(ValueError, "trusted installer and domain pin"),
            ):
                materialize_domain_store(self.package, store, **kwargs)
            self.assertEqual(self.workflow_heads(store), {})

    def test_coordination_refuses_a_stale_domain_pin(self):
        store = self.root / "stale-domain"
        pin = file_digest(self.package / "domain.json")
        manifest = self.read_json("domain.json")
        manifest["title"] += " revised"
        self.write_json("domain.json", manifest)
        with self.assertRaisesRegex(ValueError, "domain pin mismatch"):
            self.materialize(store, pin)
        self.assertEqual(self.workflow_heads(store), {})

    def test_coordination_refuses_a_stale_catalogue_pin(self):
        store = self.root / "stale-catalogue"
        pin = file_digest(self.package / "domain.json")
        (self.package / "catalogue.json").write_bytes(b"{}")
        with self.assertRaises(ValueError):
            self.materialize(store, pin)
        self.assertEqual(self.workflow_heads(store), {})

    def test_coordination_refuses_stale_workflows_and_practices(self):
        pin = file_digest(self.package / "domain.json")
        for name in ("workflow_records.json", "practices/product-builds-and-rounds.md"):
            path = self.package / name
            original = path.read_bytes()
            store = self.root / ("stale-" + path.stem)
            with self.subTest(member=name):
                path.write_bytes(original + b" ")
                try:
                    with self.assertRaises(ValueError):
                        self.materialize(store, pin)
                    self.assertEqual(self.workflow_heads(store), {})
                finally:
                    path.write_bytes(original)

    def test_adoption_preserves_all_heads_and_the_read_only_predecessor(self):
        pin = file_digest(self.package / "domain.json")
        store = self.prepared_store(self.read_json("workflow_records.json")["records"])
        descriptor = (store / "system.json").read_bytes()
        before = self.workflow_heads(store)
        old_families = self.resolve(store)
        self.assertEqual(self.materialize(store, pin, adopt_workflows), store)
        with System(store) as system:
            result = adopt_workflows(system, self.package, pin)
            self.assertEqual(result, adopt_workflows(system, self.package, pin))
        self.assertEqual(result["domain_sha256"], pin)
        self.assertEqual(len(result["records"]), 40)
        self.assertEqual(
            {head["id"]: head["sha256"] for head in result["records"]},
            {
                ident: row["sha256"]
                for ident, row in before.items()
                if ident != "existing-note"
            },
        )
        self.assertEqual(self.workflow_heads(store), before)
        self.assertEqual((store / "system.json").read_bytes(), descriptor)
        self.assertEqual(len(old_families), 7)
        self.assertEqual(self.resolve(store), old_families)

    def test_adoption_rejects_another_binding_before_mutating_the_receiver(self):
        store = self.prepared_store(self.read_json("workflow_records.json")["records"])
        other_package = self.root / "other-package"
        shutil.copytree(self.package, other_package)
        before = self.workflow_heads(store)
        with self.assertRaisesRegex(ValueError, "selected domain pin"):
            materialize_domain_store(
                other_package,
                store,
                expected_domain_sha256=file_digest(other_package / "domain.json"),
                verified_installer=adopt_workflows,
            )
        self.assertEqual(self.workflow_heads(store), before)

    def test_adoption_refuses_incomplete_and_divergent_stores(self):
        pin = file_digest(self.package / "domain.json")
        rows = self.read_json("workflow_records.json")["records"]
        store = self.prepared_store(rows[:-1])
        before = self.workflow_heads(store)
        with self.assertRaisesRegex(WorkflowAdoptionConflict, "installed workflow set is incomplete"):
            self.materialize(store, pin, adopt_workflows)
        self.assertEqual(self.workflow_heads(store), before)

        with System(store) as system:
            system.put(rows[-1], 0)
            changed = rows[0].copy()
            changed["content"] = dict(
                changed["content"], summary="A divergent procedure"
            )
            system.put(changed, 1)
        before = self.workflow_heads(store)
        with self.assertRaisesRegex(WorkflowAdoptionConflict, "installed workflow heads differ from the edition.*proc-"):
            self.materialize(store, pin, adopt_workflows)
        self.assertEqual(self.workflow_heads(store), before)

    def test_adoption_refuses_unexpected_workflow_heads(self):
        rows = self.read_json("workflow_records.json")["records"]
        store = self.prepared_store([*rows, dict(rows[0], id="extra-procedure")])
        before = self.workflow_heads(store)
        with self.assertRaisesRegex(
            WorkflowAdoptionConflict, "installed workflow heads outside the edition.*extra-procedure"
        ):
            self.materialize(
                store, file_digest(self.package / "domain.json"), adopt_workflows
            )
        self.assertEqual(self.workflow_heads(store), before)

    def test_wrong_step_owner_cardinality_or_family_publishes_nothing(self):
        for case in (
            "missing",
            "double",
            "double-reversed",
            "out-of-family",
            "shared",
            "no-family",
        ):
            with self.subTest(case=case):
                workflow = json.loads((ROOT / "workflow_records.json").read_bytes())
                steps = [
                    row for row in workflow["records"] if row["kind"] == "workflow-step"
                ]
                step, other_step = steps[:2]
                other = next(
                    edge
                    for edge in other_step["relations"]
                    if edge["relation"] == "assigned-to"
                )
                edges = step["relations"]
                owner = next(
                    edge for edge in edges if edge["relation"] == "assigned-to"
                )
                has_step = {"relation": "has-step", "target": step["id"]}
                families = [
                    row
                    for row in workflow["records"]
                    if row["kind"] == "workflow-family"
                ]
                family = next(row for row in families if has_step in row["relations"])
                if case in {"missing", "out-of-family"}:
                    edges.remove(owner)
                if case in {"double", "double-reversed", "out-of-family"}:
                    edges.insert(0 if case == "double-reversed" else len(edges), other)
                if case in {"double", "double-reversed"}:
                    family["relations"].append(
                        {"relation": "includes-role", "target": other["target"]}
                    )
                if case == "shared":
                    next(row for row in families if row != family)["relations"].append(
                        has_step
                    )
                if case == "no-family":
                    workflow["records"].remove(family)
                self.write_json("workflow_records.json", workflow)
                self.reseal()
                pin = file_digest(self.package / "domain.json")
                store = self.root / case
                problem = {
                    "out-of-family": "assignee is outside its family",
                    "shared": "belongs to two families|assignee is outside its family",
                    "no-family": "workflow family set mismatch",
                }.get(case, "assigned-to cardinality violated")
                with self.assertRaisesRegex(ValueError, problem):
                    self.materialize(store, pin)
                self.assertEqual(self.workflow_heads(store), {})

    def test_progress_receiver_distinguishes_outcomes_and_resolves_source_editions(self):
        store = self.root / "progress-receiver"
        self.materialize(store, file_digest(self.package / "domain.json"))
        raw = b"Progress edition\nThe exact passage.\n"
        editions = {"current": "at-present", "historical": "past", "relocated": "past-moved"}
        with System(store) as receiver:
            for standing, occurrence in editions.items():
                source = self.progress_pin(raw, occurrence, standing)
                receiver.put(self.progress_record(standing, "products-source-passage", source), 0)
            scoped = self.progress_journey()
            receiver.put(self.progress_record("advancing", "products-progress-journey", scoped,
                                             editions), 0)
            stalled = self.progress_journey(units=2)
            stalled["outcome"].update(state="installed", installation_source="historical",
                                      consumer="release receiver")
            receiver.put(self.progress_record("stalled", "products-progress-journey", stalled,
                                             editions), 0)
            other = {**scoped, "product": "quotation"}
            receiver.put(self.progress_record("other-product", "products-progress-journey",
                                              other, editions), 0)
            receiver.put({**self.progress_record("inactive", "products-progress-journey", scoped),
                          "active": False}, 0)

            def read_body(source):
                standing = source["standing"]
                self.assertEqual(source["custody"]["locator"], f"research/{standing}.md")
                return editions[standing], raw

            advancing, stalled = read_progress_journeys(
                receiver.records(), "agent-coding", "progress", read_body
            )
        self.assertEqual((advancing["progress"], stalled["progress"]), ("advancing", "stalled"))
        for journey in (advancing, stalled):
            self.assertEqual(
                [row["completed_tasks"] for row in journey["record"]["observations"]], [7, 7]
            )
            self.assertEqual({pin["standing"] for pin in journey["sources"].values()}, set(editions))
            for pin in journey["sources"].values():
                self.assertEqual(resolve_source_passage(pin, read_body), b"The exact passage.\n")
        self.assertEqual(advancing["record"]["outcome"]["state"], "merged")
        self.assertEqual(stalled["record"]["outcome"]["state"], "installed")
        self.assertEqual(advancing["sources"]["relocated"]["relocated_from"], "research/old.md")

    def test_progress_rejects_missing_or_misbound_evidence_by_rule(self):
        raw = b"Progress edition\nThe exact passage.\n"
        good = self.progress_pin(raw, "v1")
        cases = (
            (good, None, "progress-source-body-missing"),
            ({**good, "passage": None}, ("v1", raw), "progress-source-pin-missing"),
            ({**good, "title": "HCI"}, ("v1", raw), "progress-source-acronym-only"),
            (good, ("v2", raw), "progress-source-edition-mismatch"),
            (good, ("v1", raw + b"extra"), "progress-source-edition-mismatch"),
            ({**good, "passage": {**good["passage"], "sha256": "0" * 64}}, ("v1", raw),
             "progress-source-passage-mismatch"),
        )
        for source, body, rule in cases:
            with self.subTest(rule=rule), self.assertRaisesRegex(ProgressRuleError, rule):
                resolve_source_passage(source, lambda _: body)
        scoped = self.progress_journey()
        with self.assertRaisesRegex(ProgressRuleError, "progress-source-pin-missing"):
            read_progress_journeys(
                [self.progress_record("journey", "products-progress-journey", scoped, ["current"])],
                "agent-coding", "progress", lambda _: ("v1", raw),
            )
        scoped["outcome"]["state"] = "installed"
        with self.assertRaisesRegex(ProgressRuleError, "progress-outcome-proof-missing"):
            read_progress_journeys(
                [self.progress_record("journey", "products-progress-journey", scoped, ["current"])],
                "agent-coding", "progress", lambda _: ("v1", raw),
            )

    def test_task_inventory_rejection_is_scoped_and_detail_table_passes(self):
        view = self.progress_journey()["view"]
        validate_progress_view("agent-coding", "progress", view)
        inventory = {**view, "form": "job-inventory"}
        with self.assertRaisesRegex(ProgressRuleError, "progress-default-job-inventory"):
            validate_progress_view("agent-coding", "progress", inventory)
        validate_progress_view("agent-coding", "job-triage", inventory)
        validate_progress_view("quotation", "progress", inventory)
        table = {**view, "form": "table", "position": "detail", "opened_for_detail": True,
                 "objective_visible": False, "usable_change_visible": False}
        validate_progress_view("agent-coding", "progress", table)
        with self.assertRaisesRegex(ProgressRuleError, "progress-detail-access"):
            validate_progress_view("agent-coding", "progress", {**table, "accessible": False})
        with self.assertRaisesRegex(ProgressRuleError, "progress-detail-access"):
            validate_progress_view("agent-coding", "progress", {**table, "opened_for_detail": False})

    @staticmethod
    def progress_journey(units=3):
        return {
            "product": "agent-coding", "job": "progress", "goal": "Enable normal receiving use",
            "comparison_basis": "Cumulative usable routes for the same receiver",
            "observations": [
                {"window": "first round", "completed_tasks": 7, "usable_units": 2,
                 "finding": "Two usable routes", "sources": ["current"]},
                {"window": "next round", "completed_tasks": 7, "usable_units": units,
                 "finding": "Route count rechecked", "sources": ["current"]},
            ],
            "outcome": {"state": "merged", "finding": "Reviewed change",
                        "merge_source": "current", "call_source": None,
                        "installation_source": None, "consumer": None},
            "intervention": "Check installed route", "artifact": "Candidate route",
            "uncertainty": ["Runtime adoption is checked separately"],
            "view": {"position": "default", "form": "domain-model", "accessible": True,
                     "opened_for_detail": False, "objective_visible": True,
                     "usable_change_visible": True, "next_action_visible": True},
        }

    @staticmethod
    def progress_pin(raw, occurrence, standing="current"):
        return {
            "title": "Progress edition", "authority": "design-direction",
            "standing": standing, "availability": "restricted",
            "custody": {"scope": "product-research", "locator": f"research/{standing}.md"},
            "edition": {"occurrence": occurrence, "sha256": sha256(raw).hexdigest()},
            "passage": {"first": 2, "last": 2, "sha256": sha256(raw.splitlines(keepends=True)[1]).hexdigest()},
            "relocated_from": "research/old.md" if standing == "relocated" else None,
        }

    @staticmethod
    def progress_record(ident, kind, content, sources=()):
        return {"id": ident, "kind": kind, "active": True, "content": content,
                "relations": [{"relation": "evidences", "target": source} for source in sources]}



    def test_mounted_landing_rules_return_every_blocker_by_route(self):
        store = self.root / "landing-receiver"
        self.materialize(store, file_digest(self.package / "domain.json"))
        source_bytes = b"Landing comparison\nThe exact passage.\n"
        asset_bytes = b"Trusted capture fixture"
        source = self.progress_record("landing-source", "products-source-passage",
                                      self.progress_pin(source_bytes, "source-edition"))
        endorsement = {"parent": "Parent company", "visible": True,
                       "header_marks": ["mark"], "footer_marks": ["mark"]}
        reader = {"method": "rendered", "saw_action": True, "saw_consequence": True,
                  "found_destination": True, "compared_capacity": True}
        stage = {
            "candidate_digest": "a" * 64, "product_build_digest": "b" * 64,
            "visitor_action": "Open the result", "observable_change": "The result appears in place",
            "representation": "interactive", "claim_boundary": "An example with invented records",
            "fresh_reader_result": "Found the consequence and destination",
            "route": "/", "surface": "home", "actor": "Buyer", "job": "Inspect the result",
            "primary_claim": {"text": "See your result in place", "kind": "buyer-outcome"},
            "presentation": "product-proof",
            "proof_asset": {"kind": "product-capture", "scope": "published captures",
                            "locator": "capture", "occurrence": "capture-edition",
                            "sha256": sha256(asset_bytes).hexdigest(), "product_build_digest": "b" * 64},
            "crop": {"x": 8, "y": 8, "width": 40, "height": 20},
            "intended_destination": {"target": "/demos", "purpose": "demo"},
            "endorsement": endorsement, "product_name": None, "reader_check": reader,
            "fallback": "keyboard-and-text", "auth_placement": "navigation",
            "legal_placement": "footer-link", "capacity": None,
        }
        bad_legal = {"legal_placement": "selling"}
        cases = [
            ("home", stage, ()),
            ("home-words", dict(stage, **bad_legal, representation="text", presentation="words-only",
                                proof_asset=None, crop=None, endorsement=None, product_name="Former Sample",
                                reader_check=dict(reader, method="words-only", saw_action=False),
                                primary_claim={"text": "Keep or undo", "kind": "internal-gesture"}),
             ("landing-gesture-as-benefit", "landing-legal-as-selling",
              "landing-parent-endorsement-missing", "landing-brand-mark-inconsistent",
              "landing-default-text-only",
              "landing-proof-asset-unverified", "landing-proof-crop-invalid", "landing-reader-check-failed")),
            ("demo-sign-in", dict(stage, route="/demos", surface="demo", auth_placement="demo",
                                  fallback="none", crop=dict(stage["crop"], width=999)),
             ("landing-auth-as-demo", "landing-proof-crop-invalid", "landing-interactive-fallback-missing")),
            ("demo-nav-sign-in", dict(stage, route="/demos", surface="demo"), ("landing-demo-auth-entry",)),
            ("demo", dict(stage, route="/demos", surface="demo", auth_placement="none", fallback="text"), ()),
            ("pricing-wall", dict(stage, route="/pricing", surface="plans", **bad_legal, capacity=None),
             ("landing-legal-as-selling", "landing-capacity-unscannable")),
            ("pricing", dict(stage, route="/pricing", surface="plans", legal_placement="commitment",
                             capacity={"diagram": True, "aligned_matrix": True,
                                       "plan_columns": ["Solo", "Team"], "capacity_rows": ["Concurrent runs"]}), ()),
            ("auth", dict(stage, route="/sign-in", surface="auth", auth_placement="entry", endorsement=None), ()),
            ("terms", dict(stage, route="/terms", surface="legal", legal_placement="terms", endorsement=None), ()),
            ("staged", dict(stage, route="/app", surface="in-product", endorsement=None,
                            primary_claim={"text": "Keep or undo", "kind": "internal-gesture"}), ()),
            ("company", dict(stage, surface="company"), ("landing-company-mission-missing",)),
        ]
        with System(store) as receiver:
            receiver.put(source, 0)
            for ident, payload, _ in cases:
                receiver.put(self.progress_record(ident, "products-landing-stage", payload, [source["id"]]), 0)
            records = receiver.records()
            for ident, payload, expected in cases:
                with self.subTest(case=ident):
                    rows = read_landing_stages(
                        receiver, records, payload["route"], payload["surface"],
                        lambda _: ("source-edition", source_bytes),
                        lambda _: ("capture-edition", asset_bytes, 64, 48),
                    )
                    result = next(row for row in rows if row["id"] == ident)
                    self.assertEqual(result["blocking_ids"], expected)
                    self.assertEqual(result["sources"], {source["id"]: source["content"]})
            rows = read_landing_stages(
                receiver, records, "/", "home",
                lambda _: ("wrong-edition", source_bytes),
                lambda _: ("wrong-edition", asset_bytes, 64, 48),
            )
            self.assertEqual(rows[0]["blocking_ids"],
                             ("landing-proof-asset-unverified", "progress-source-edition-mismatch"))

    def test_landing_stage_schema_preserves_legacy_and_refuses_partial_route(self):
        store = self.root / "landing-legacy"
        self.materialize(store, file_digest(self.package / "domain.json"))
        legacy = {
            "candidate_digest": "a" * 64, "product_build_digest": "b" * 64,
            "visitor_action": "Open the result", "observable_change": "The result appears",
            "representation": "still", "claim_boundary": "Example", "fresh_reader_result": "Found it",
        }
        with System(store) as receiver:
            receiver.put(self.progress_record("old-stage", "products-landing-stage", legacy), 0)
            self.assertEqual(receiver.show("old-stage")["content"], legacy)
            with self.assertRaises(ValueError):
                receiver.put(self.progress_record("partial-stage", "products-landing-stage",
                                                  dict(legacy, route="/")), 0)

    def test_changed_added_and_removed_members_have_one_sorted_delta(self):
        before = self.read()
        catalogue = self.read_json("catalogue.json")
        catalogue["sources"].append(
            {
                **catalogue["sources"][0],
                "id": "products/new.txt",
                "path": "new.txt",
            }
        )
        (self.package / "new.txt").write_bytes(b"new")
        (self.package / "README.md").write_bytes(b"changed")
        self.reseal(catalogue)
        added = self.read("second")
        observer = ProductsObserver(TARGET, before, added, STAMP)
        batch = observer.observe(TARGET, "first", 1)
        self.assertEqual(batch, observer.observe(TARGET, "first", 1))
        (item,) = batch["artifacts"]
        self.assertEqual(
            [row["path"] for row in item["delta"]],
            [
                "README.md",
                "catalogue.json",
                "domain.json",
                "new.txt",
            ],
        )
        self.assertEqual(
            item["observation"]["delta_manifest"]["sha256"], digest(item["delta"])
        )
        self.assertIsNone(item["delta"][-1]["before"])
        removed = ProductsObserver(TARGET, added, before, STAMP).observe(
            TARGET, "second", 1
        )
        self.assertIsNone(removed["artifacts"][0]["delta"][-1]["after"])
        self.assertEqual(observer.observe(TARGET, "second", 1)["artifacts"], [])

    def test_noop_advances_and_unrelated_cursor_reports_gap(self):
        observer = ProductsObserver(TARGET, self.read(), self.read("second"), STAMP)
        self.assertEqual(
            observer.observe(TARGET, "first", 1),
            {
                "artifacts": [],
                "cursor": "second",
                "truncated": False,
                "gap": False,
            },
        )
        self.assertEqual(
            observer.observe(TARGET, "unseen", 1),
            {
                "artifacts": [],
                "cursor": "unseen",
                "truncated": False,
                "gap": True,
            },
        )

    def test_served_proof_preserves_editions_and_yields_a_decision(self):
        observer, request, capture = self.served_fixture()
        page = observer.observe(TARGET, None, 1)
        proof = observer.prove_served(
            TARGET, None, request, capture=capture, capability_sha256="a" * 64,
        )
        self.assertEqual(proof["cursor"], page["cursor"])
        self.assertEqual(proof["observation_sha256"], digest(page))
        self.assertEqual([proof[key]["occurrence"] for key in ("source", "staged", "served")],
                         ["source", "stage", "live"])
        self.assertEqual(proof["route_proofs"], capture.receipt.routes)
        self.assertEqual(proof["disposition"], "awaiting-launch-decision")
        self.assertEqual(capture.calls, [request])

    def test_served_proof_holds_incomplete_observation_before_capturing(self):
        observer, request, capture = self.served_fixture()
        page = observer.observe(TARGET, None, 1)
        for partial in (
            {"gap": True}, {"truncated": True}, {"cursor": "different"}, {"artifacts": []},
        ):
            with self.subTest(partial=partial), patch.object(
                observer, "observe", return_value=page | partial,
            ):
                with self.assertRaisesRegex(ValueError, "incomplete"):
                    observer.prove_served(
                        TARGET, None, request, capture=capture, capability_sha256="a" * 64,
                    )
        self.assertEqual(capture.calls, [])

    def test_served_proof_rejects_other_authority_edition_and_route(self):
        observer, request, capture = self.served_fixture()
        for mismatch in (
            {"capability_sha256": "b" * 64},
            {"source": request.staged},
            {"staged": request.served},
            {"served": request.staged},
            {"routes": ()},
            {"routes": tuple(reversed(capture.receipt.routes))},
            {"routes": (("/", "0" * 64, "4" * 64), *capture.receipt.routes[1:])},
        ):
            with self.subTest(mismatch=mismatch):
                with patch.object(capture, "receipt", replace(capture.receipt, **mismatch)):
                    with self.assertRaisesRegex(ValueError, "route parity"):
                        observer.prove_served(
                            TARGET, None, request, capture=capture, capability_sha256="a" * 64,
                        )
        with self.assertRaisesRegex(ValueError, "capability changed"):
            observer.prove_served(
                TARGET, None, request, capture=capture, capability_sha256="c" * 64,
            )

    def served_fixture(self):
        current = self.read("source")
        observer = ProductsObserver(TARGET, None, current, STAMP)
        request = ServedCapture(
            EditionPin(current.occurrence, digest(current.manifest())),
            EditionPin("stage", "1" * 64),
            EditionPin("live", "2" * 64),
            (("/", "3" * 64), ("/details", "4" * 64)),
        )

        class Capture:
            capability_sha256 = "a" * 64

            def __init__(self):
                self.calls = []
                self.receipt = ServedCaptureReceipt(
                    self.capability_sha256, request.source, request.staged, request.served,
                    tuple((path, sha, "5" * 64) for path, sha in request.routes),
                )

            def __call__(self, selected):
                self.calls.append(selected)
                return self.receipt

        return observer, request, Capture()

    def test_native_runtime_replays_the_same_structural_intake(self):
        observer = ProductsObserver(TARGET, None, self.read(), STAMP)
        registry = ConnectorRegistry()
        registry.register_observer(TARGET["receiver"], observer)
        journal = Journal()
        runtime = InboundRuntime(registry, journal)
        self.assertEqual(runtime.poll(TARGET), runtime.poll(TARGET))
        self.assertEqual(len(journal.records), 2)
        intake = next(
            value for key, value in journal.records.items() if key.startswith("intake-")
        )
        self.assertTrue(intake["dispatch"])
        self.assertEqual(len(intake["delta"]), len(self.read().members))

    def test_obligation_and_observation_publish_once(self):
        current = self.read()
        store = self.root / "store"
        System.initialize(store, {"contribution": "Test reconciliation"})
        with System(store) as system:
            observer = ProductsObserver(TARGET, None, current, STAMP)
            (item,) = observer.observe(TARGET, None, 1)["artifacts"]
            receipt = publish_reconciliation(system, item, "goal")
            item["observation"]["observed_at"] = "2026-01-02T00:00:00Z"
            self.assertEqual(publish_reconciliation(system, item, "goal"), receipt)
            self.assertEqual(len(system.records()), 3)
            item["delta"].pop()
            with self.assertRaisesRegex(ValueError, "complete pinned"):
                publish_reconciliation(system, item, "goal")

    def test_capture_and_install_agree_on_incomplete_probing_catalogue(self):
        # Complete probing catalogue succeeds in both read_edition and install_workflows.
        pin = file_digest(self.package / "domain.json")
        self.assertTrue(self.read("complete").members)
        store_ok = self.root / "probing-complete"
        self.assertEqual(self.materialize(store_ok, pin), store_ok)
        self.assertEqual(len(self.workflow_heads(store_ok)), 40)

        # Removing one probing schema while keeping probing procedures and probing workflows
        # must fail consistently in BOTH read_edition (capture) and install_workflows.
        catalogue = self.read_json("catalogue.json")
        catalogue["sources"] = [
            entry
            for entry in catalogue["sources"]
            if entry["id"] != "products/schemas/products-journey-graph.json"
        ]
        (self.package / "schemas" / "products-journey-graph.json").unlink()
        self.reseal(catalogue)
        bad_pin = file_digest(self.package / "domain.json")

        with self.assertRaises(ValueError):
            self.read("missing-probing-schema")

        store_bad = self.root / "probing-missing-schema"
        with self.assertRaises(ValueError):
            self.materialize(store_bad, bad_pin)
        self.assertEqual(self.workflow_heads(store_bad), {})
