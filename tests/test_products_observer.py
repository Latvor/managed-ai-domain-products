import json
import shutil
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from managed_ai_etl.core.contract import ConnectorRegistry, Target, digest
from managed_ai_etl.core.runtime import InboundRuntime
from managed_ai_information.store.system import System

from products_observer import (
    ProductsObserver,
    install_workflows,
    publish_reconciliation,
    read_edition,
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
            "catalogue.json",
            "domain.json",
            "workflow_records.json",
        ):
            shutil.copyfile(ROOT / name, self.package / name)
        shutil.copytree(ROOT / "practices", self.package / "practices")

    def read(self, occurrence="first"):
        return read_edition(
            self.package, occurrence, file_digest(self.package / "domain.json")
        )

    def write_json(self, name, document):
        (self.package / name).write_text(json.dumps(document), encoding="utf-8")

    def read_json(self, name):
        return json.loads((self.package / name).read_bytes())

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

    def test_published_package_has_ten_verified_members(self):
        edition = self.read()
        self.assertEqual(len(edition.members), 10)
        self.assertIn(
            "workflow_records.json", [member["path"] for member in edition.manifest()]
        )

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
        with self.assertRaisesRegex(ValueError, "invalid workflow edge"):
            self.read()

    def test_rejects_content_that_overrides_typed_edges(self):
        workflow = self.read_json("workflow_records.json")
        step = next(
            row for row in workflow["records"] if row["kind"] == "workflow-step"
        )
        step["content"]["role_id"] = "different-role"
        self.write_json("workflow_records.json", workflow)
        self.reseal()
        with self.assertRaisesRegex(ValueError, "invalid Products workflow content"):
            self.read()

    def test_predecessor_without_catalogue_pin_requires_independent_workflow_pin(self):
        catalogue = self.read_json("catalogue.json")
        catalogue["sources"] = catalogue["sources"][:-1]
        self.reseal(catalogue)
        with self.assertRaisesRegex(ValueError, "exact catalogue pin"):
            self.read()
        predecessor = read_edition(
            self.package,
            "old",
            file_digest(self.package / "domain.json"),
            legacy_workflow_sha256=file_digest(self.package / "workflow_records.json"),
        )
        self.assertEqual(len(predecessor.members), 10)

    def test_install_publishes_one_batch_and_replays_it(self):
        store = self.root / "store"
        manifest = self.package / "domain.json"
        pin = file_digest(manifest)
        System.initialize(
            store, {"contribution": "Test verified workflows"}, domains=[manifest]
        )
        with System(store) as system:
            receipt = install_workflows(system, self.package, pin)
            self.assertEqual(len(receipt["records"]), 30)
            self.assertEqual(install_workflows(system, self.package, pin), receipt)
            self.assertEqual(len(system.records()), 31)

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
        self.assertEqual(len(intake["delta"]), 10)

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
