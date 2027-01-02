"""End-to-end Python checks using in-memory native fixtures only."""

from hashlib import sha256
import json
import unittest

from managed_ai_information.core.formats import STORE_FORMAT
from managed_ai_information.store.domain_api import seal_record_envelope

from bindings._common import BindingRefusal
from bindings import intake
from bindings.intake import NATIVE_CUT
from bindings.propose import propose
from products_native_health import NativeReader, Reading, Rule, compare_answers, inspect_records, observe


def answer(content, support):
    return Reading(content["limit"], (("limit",),))


def resolution(content, values):
    if sorted(values) == sorted(content["by_generation"].values()):
        return Reading(content["by_generation"], (("by_generation",),))


RULE = Rule("How many?", "same generation", "generation/1", answer, resolution)


class ProductBarriers(unittest.TestCase):
    def test_roster_preserves_prior_dispositions_and_detects_claim_loss(self):
        from pathlib import Path
        from signals.graph_barriers import LEGACY_WITNESS, OUTCOMES, WITNESS, declaration, observations
        from signals.products_health import NAMESPACE, claim_replay

        c = claim_replay(Path(__file__).resolve().parents[1])
        frames = [dict(native=color, retained=color, matched=True) for color in ("one", "two")]
        c.update(namespace=NAMESPACE, reference="main", base="a" * 40, format="products-claim-health/1",
                 reconciliation=dict(matches_register=True),
                 dev_handoff=dict(linked=True, steps=dict(all=2), owners=[dict(linked=True)] * 2,
                                  code=dict(id="code-graph-health-witness-v2")),
                 rendered=dict(source=dict(id="media-rendered-readback"), frames=frames, verified=True))
        witness = dict(id=WITNESS, kind=WITNESS, active=True, content=c)
        old = declaration(witness, dict(version=1, sha256="a" * 64))["content"]
        old["source"] = LEGACY_WITNESS
        old_relations = [dict(relation="derived-from", target=LEGACY_WITNESS),
                         dict(relation="supported-by", target="products-acceptance")]
        old["decisions"].append({"proposal": "prior"})
        old["returns"].append({"receipt": "prior"})
        pin = dict(version=2, sha256="b" * 64)
        successor = declaration(witness, pin, previous=old, relations=old_relations)
        new = successor["content"]
        self.assertEqual(new["source"], WITNESS)
        self.assertEqual(successor["relations"], old_relations + [dict(relation="derived-from", target=WITNESS)])
        self.assertEqual(new["decisions"], old["decisions"])
        self.assertEqual(new["returns"], old["returns"])
        self.assertEqual(new["base"], sha256(c["base"].encode()).hexdigest())
        self.assertEqual(new["pin"], pin)
        self.assertEqual({u["id"] for u in new["uses"]}, OUTCOMES.keys())
        self.assertTrue(all(u["required"] and u["protected"] for u in new["uses"]))
        self.assertTrue(all(observations(c).values()))
        c["dev_handoff"]["code"]["id"] = "code-graph-health-witness"
        self.assertFalse(observations(c)["dev-handoff-lineage"])
        c["dev_handoff"]["code"]["id"] = "code-graph-health-witness-v2"
        c["conservation"]["ids"].pop()
        self.assertFalse(observations(c)["claim-register-conservation"])
        c["challenged"]["target"] = c["qualified"]["target"]
        self.assertFalse(observations(c)["contradicted-claim-isolation"])
        old["uses"].pop()
        with self.assertRaises(BindingRefusal):
            declaration(witness, pin, previous=old)

    def test_media_native_pixels_must_match_two_distinct_retained_shots(self):
        from copy import deepcopy
        from signals.handoff import rendered

        def frame(key):
            return dict(shot=key, rgba_match=True, repeat_frames=1,
                        native_hashes=dict(rgba_sha256=key * 64),
                        pixels=dict(rgba_sha256=key * 64, png_sha256=key * 64, crop_sha256=key * 64,
                                    crop_peak_alpha=255, discarded_peak_alpha=0))

        graph = dict(scope="main", commit="a" * 40, tree="b" * 40, repo_name="managed-ai-domain-media")
        data = dict(schema="media-rendered-readback/1", commit=graph["commit"], repo_name=graph["repo_name"],
                    delivery=dict(receipt="receipt", tree=graph["tree"], emission=dict(version=1, sha256="b"*64)),
                    receipt_sha256="c"*64, first=frame("a"), second=frame("b"),
                    joint=dict(same_reader=True, distinct_crop=True, distinct_square=True))
        self.assertTrue(rendered(data, graph)["verified"])
        self.assertFalse(rendered(data, dict(graph, commit="c" * 40))["verified"])
        self.assertFalse(rendered(dict(data, second=deepcopy(data["first"])), graph)["verified"])
        data["first"]["pixels"]["rgba_sha256"] = "f"*64
        self.assertFalse(rendered(data, graph)["verified"])

    def test_development_return_needs_each_owner_and_the_launch_carrier(self):
        from signals.handoff import (CARRIER, DEMAND, HANDOFF, INDEX, INTAKE, RECEIVER,
                                     REQUEST, development_sources, lineage)

        coordination = "repo-managed-ai-coordination", "duty"
        cloud = "repo-managed-ai-cloud", "duty"
        response = coordination[0], "response"
        heads = {src: dict(relations=[], content=dict(status="partial"))
                 for src in [*HANDOFF, coordination, cloud, response]}

        def link(a, relation, b):
            heads[a]["relations"].append(dict(relation=relation, target=":".join(b)))

        link(DEMAND, "transposes-to", INTAKE)
        link(INTAKE, "receives-from", DEMAND)
        link(INTAKE, "requests-through", REQUEST)
        link(REQUEST, "received-by", RECEIVER)
        link(REQUEST, "return-example", response)
        link(RECEIVER, "receives-from", REQUEST)
        link(RECEIVER, "receives", response)
        link(response, "returns-to", RECEIVER)
        link(response, "returns-to", REQUEST)
        link(INDEX, "tracks-open-obligation", [CARRIER[1]])
        for owner in (coordination, cloud):
            link(CARRIER, "requested-from", owner)
            link(REQUEST, "transposes-to", owner)
            link(owner, "receives-from", REQUEST)
            link(owner, "returns-to", RECEIVER)
            link(owner, "considers", response)
        order = dict(index=INDEX[1], counts_match=True, unlinked=[], observation_linked=True,
                     carriers=[CARRIER[1]], steps=dict(all=1))
        self.assertTrue(lineage(heads, order)["linked"])
        self.assertEqual(lineage(heads, order)["return_status"], "partial")
        self.assertFalse(lineage(heads, dict(order, carriers=[]))["linked"])
        self.assertFalse(lineage(heads, dict(order, counts_match=False))["linked"])
        for owner in (coordination, cloud, response, DEMAND, INDEX):
            row = heads[owner]["relations"].pop()
            self.assertFalse(lineage(heads, order)["linked"])
            heads[owner]["relations"].append(row)
        link(REQUEST, "transposes-to", coordination)
        with self.assertRaises(BindingRefusal):
            development_sources(heads[REQUEST])

    def test_code_ports_distinguish_missing_and_conflicting_counterparts(self):
        from pathlib import Path
        from bindings._common import digest
        from signals.products_health import CODE, ROUTES, _flow, code_contract, route_health

        path = Path(__file__).resolve().parents[1] / "bindings/binding.json"
        product = json.loads(path.read_bytes())
        out, back = "products-to-code-workflows", "code-workflows-to-products"
        route, = (e["route"] for e in _flow(product)["emissions"] if e["route"]["id"] == out)
        receipt, = (r for r in _flow(product)["receivers"] if r["route"] == back)
        source = dict(contract="graph-flow/v1", boundary="Integration", emissions=[], receivers=[])
        ports = dict(propose=dict(capabilities=[source]), evidence=dict(contract="test"),
                     publish=dict(targets=["code-multigraph-observation"]))
        actors = {CODE: dict(domain=CODE, ports=ports), "products": product}
        for participant in receipt["obligations"][0]["participants"]:
            participant["value"] = digest(ports[participant["role"]])

        def measure():
            reports = {f"{a}-to-{b}": route_health(actors[a], actors[b], target, wake)
                       for a, b, target, wake in ROUTES if CODE in (a, b)}
            code_contract(actors, reports)
            return reports

        self.assertTrue(all(r["ready"] and not r["reconciled"] for r in measure().values()))
        source["receivers"].append(dict(route=out, port=route["to"], obligations=route["obligations"]))
        self.assertTrue(measure()[out]["reconciled"])
        source["receivers"].append(source["receivers"][0])
        self.assertFalse(measure()[out]["ready"])
        receipt["obligations"][0]["participants"][0]["value"] = "a" * 64
        self.assertFalse(measure()[back]["ready"])

    def test_peer_pointer_cannot_escape_joint_selection(self):
        from signals.products_health import CUT, REGISTRY_NAMESPACE, _peer_files

        key = REGISTRY_NAMESPACE, "domain-packs/business/active"
        selected = dict(format="domain-pack/1", domain="business", owner="official", edition_sha256="a"*64)
        cut = dict(format="domain-pack-cut/1", cut_epoch=1, packs=dict(business=selected))
        rows = {(REGISTRY_NAMESPACE, CUT): (3, json.dumps(cut).encode()),
                key: (2, json.dumps(selected).encode())}
        self.assertEqual(_peer_files(rows, {"business": key})[1]["business"], "a"*64)
        rows[key] = (4, json.dumps(dict(selected, edition_sha256="b"*64)).encode())
        with self.assertRaises(BindingRefusal):
            _peer_files(rows, {"business": key})

    def test_code_peer_witness_v2_accepts_live_kind_and_rejects_wrong_kind(self):
        from signals.handoff import CODE_WITNESS, peer_source

        ns = "repo-code-review-workflows"
        commit = "7" * 40
        decl = dict(content=dict(
            witness=CODE_WITNESS, namespace_prefix="repo-",
            namespace="/content/codegraph/repo_name",
            reference="/content/codegraph/scope",
            base="/content/codegraph/commit", target="main",
        ))
        body = dict(codegraph=dict(repo_name="code-review-workflows", scope="main", commit=commit))

        def sealed(ident, kind):
            return seal_record_envelope(dict(
                format=STORE_FORMAT, id=ident, revision=1, active=True, kind=kind,
                content=body, basis=[], relations=[], updated_at="2027-01-01T00:00:00+00:00",
            ))

        for kind in ("code-graph-health-witness", CODE_WITNESS):
            rows = {(ns, "records/" + CODE_WITNESS): (9, sealed(CODE_WITNESS, kind))}
            content, pin = peer_source(rows, ns, decl, commit)
            self.assertEqual(content, body)
            self.assertEqual(pin["id"], CODE_WITNESS)

        rows = {(ns, "records/" + CODE_WITNESS): (9, sealed(CODE_WITNESS, "unrelated-kind"))}
        with self.assertRaises(BindingRefusal):
            peer_source(rows, ns, decl, commit)


class StudyHealth(unittest.TestCase):
    def setUp(self):
        self.name = "oulipoly-study-example"
        self.spec = dict(witness="independent-name", target="current",
                         namespace="/content/measured/namespace", reference="/content/measured/reference",
                         base="/content/measured/base", signals=[
                             dict(id="entered", path="/content/measured/entered", evaluator=dict(equals=True)),
                             dict(id="open", path="/content/measured/open", evaluator=dict(equals=[])),
                             dict(id="count", path="/content/measured/count", evaluator=dict(uint_at_least=1)),
                             dict(id="debt", path="/content/measured/debt", evaluator=dict(uint_at_most=0)),
                         ])
        self.measured = dict(namespace=self.name, reference="current", base="b" * 64,
                             entered=True, open=[], count=1, debt=0)
        self.content = dict(measured=self.measured, not_met=[])

    def report(self):
        from signals.operational import study_health

        return study_health(self.name, self.spec, self.content)

    def test_inventory_is_discovered_sorted_and_nonempty(self):
        from io import BytesIO
        from unittest.mock import patch
        from signals.products_health import _study_namespaces

        def inventory(names):
            raw = json.dumps(dict(namespaces=names)).encode()
            with patch("signals.products_health.urlopen", return_value=BytesIO(raw)):
                return _study_namespaces("http://store/")

        new = "oulipoly-study-another"
        self.assertEqual(inventory([self.name, "other", new, "prefix-" + new]), [new, self.name])
        for names in ([], ["other"], [new, new], ["oulipoly-study-"], [None], new):
            with self.subTest(names=names), self.assertRaises(BindingRefusal):
                inventory(names)

    def test_failure_and_unsupported_evidence_cannot_turn_green(self):
        self.assertEqual(self.report()["verdict"], "met")
        self.measured.update(entered=1, open=["gap"], count=True, debt=1)
        report = self.report()
        self.assertEqual(report["met"], 0)
        self.assertEqual(report["unmet"], ["debt", "entered", "open"])
        self.assertEqual(report["unmeasured"], ["count"])
        self.assertEqual(report["verdict"], "not met")
        self.measured.update(entered=True, count=2, debt=0)
        del self.measured["open"]
        self.spec["signals"][0]["evaluator"] = dict(exists=True)
        self.assertEqual(self.report()["unmeasured"], ["entered", "open"])
        self.assertEqual(self.report()["verdict"], "unknown")

    def test_owner_refusals_survive_a_passing_replay(self):
        for refusal in (dict(verdict="not met"), dict(not_met={"count": "too few"}),
                        dict(not_met=[dict(condition="count")]), dict(unmet=["count"]),
                        dict(unmet=[["count", "too few"]])):
            with self.subTest(refusal=refusal):
                self.content = dict(measured=self.measured, **refusal)
                self.assertEqual(self.report()["verdict"], "not met")

    def test_compound_forecast_requires_a_population_and_a_result(self):
        self.spec["signals"] = [dict(id="forecast", path="/content/measured/debt", evaluator={
            "all": [{"uint_at_most": 0}, {"at": {"path": "/content/measured/count",
                                                 "evaluator": {"uint_at_least": 1}}}]})]
        self.assertEqual(self.report()["verdict"], "met")
        self.measured["count"] = 0
        self.assertEqual(self.report()["unmet"], ["forecast"])
        del self.measured["count"]
        self.assertEqual(self.report()["unmeasured"], ["forecast"])
        self.measured["debt"] = 1
        self.assertEqual(self.report()["unmet"], ["forecast"])

    def test_aggregate_separates_coverage_and_verdict(self):
        from signals.operational import study_summary

        reports = {self.name: self.report()}
        self.measured["debt"] = 1
        self.measured["namespace"] = self.name = "oulipoly-study-next"
        reports[self.name] = self.report()
        summary = study_summary(list(reports), reports)
        self.assertEqual((summary["discovered"], summary["covered"]), (2, 2))
        self.assertEqual((summary["conditions"], summary["met"], summary["unmet"]), (8, 7, 1))
        self.assertEqual(summary["red"], [self.name])
        self.assertEqual(summary["verdict"], "not met")
        with self.assertRaises(BindingRefusal):
            study_summary([*reports, "oulipoly-study-missing"], reports)
        with self.assertRaises(BindingRefusal):
            study_summary([], {})

    def test_pins_follow_declaration_and_reject_substitution(self):
        from unittest.mock import patch
        from signals.products_health import _studies

        def row(name, content, *, active=True, kind="health-witness"):
            return seal_record_envelope(dict(format=STORE_FORMAT, id=name, revision=1, active=active,
                                             kind=kind, content=content, basis=[], relations=[],
                                             updated_at="2000-01-01T00:00:00+00:00"))

        decl = "graph-flow-signals"
        name = self.spec["witness"]
        inputs = {(self.name, "records/" + decl): (7, row(decl, self.spec, kind=decl)),
                  (self.name, "records/" + name): (9, row(name, self.content))}

        def batch(url, keys):
            return {k: inputs[k] for k in keys}

        with patch("signals.products_health._batch", side_effect=batch):
            reports, sources = _studies("store", [self.name])
            self.assertEqual(sources, inputs)
            report = reports[self.name]
            self.assertEqual(report["declaration"]["version"], 7)
            self.assertEqual(report["witness"]["id"], name)
            self.assertEqual(report["witness"]["version"], 9)
            for invalid in (row("other", self.content), row(name, self.content, active=False),
                            row(name, self.content, kind="other"),
                            row(name, dict(measured=dict(self.measured, namespace="other"))),
                            row(name, dict(measured=dict(self.measured, reference="old"))),
                            row(name, dict(measured=dict(self.measured, base=""))),
                            row(name, self.content).replace(b'"entered"', b'"altered"')):
                inputs[self.name, "records/" + name] = (10, invalid)
                with self.assertRaises(ValueError):
                    _studies("store", [self.name])
            inputs[self.name, "records/" + name] = (9, row(name, self.content))
            self.spec["signals"].append(self.spec["signals"][0])
            inputs[self.name, "records/" + decl] = (11, row(decl, self.spec, kind=decl))
            with self.assertRaises(ValueError):
                _studies("store", [self.name])

    def test_recheck_detects_new_graph_or_moved_witness(self):
        from unittest.mock import patch
        from signals.products_health import _recheck

        key = self.name, "records/" + self.spec["witness"]
        sources = {key: (3, b"measurement")}
        with patch("signals.products_health._batch", return_value=sources) as batch, \
                patch("signals.products_health._study_namespaces", return_value=[self.name]) as names:
            _recheck("store", sources, [self.name])
            names.return_value = [self.name, "oulipoly-study-new"]
            with self.assertRaisesRegex(BindingRefusal, "inventory moved"):
                _recheck("store", sources, [self.name])
            batch.return_value = {key: (4, b"measurement")}
            with self.assertRaisesRegex(BindingRefusal, "inputs moved"):
                _recheck("store", sources, [self.name])


class UXHealth(unittest.TestCase):
    def test_digest_excludes_measurement_but_covers_all_pages(self):
        import base64
        from unittest.mock import patch
        from signals.products_health import UX_WITNESS, _ux_edition

        def page(rows, more):
            records = [dict(value=i, key=base64.b64encode(("records/" + i).encode()).decode(),
                            meta=dict(version=v)) for i, v in rows]
            return json.dumps(dict(result=dict(records=records, truncated=more, next_cursor="cursor",
                                               snapshot_seq=13, snapshot_pin="snapshot"))).encode()

        pages = [page([("a", 3), ("graph-flow-signals", 9)], True),
                 page([(UX_WITNESS, 9), ("z", 7)], False)]
        with patch("signals.products_health._run", side_effect=pages) as run:
            self.assertEqual(_ux_edition("store"), sha256(b"a@3\nz@7").hexdigest())
            query = json.loads(run.call_args.kwargs["data"])["prefix"]
            self.assertEqual((query["snapshot_seq"], query["snapshot_pin"], query["after_key_b64"]),
                             (13, "snapshot", "cursor"))
        with patch("signals.products_health._run", side_effect=[pages[0], pages[0]]):
            with self.assertRaises(BindingRefusal):
                _ux_edition("store")

    def test_ux_uses_its_own_kind_owner_and_current_digest(self):
        from unittest.mock import patch
        from signals.products_health import UX, UX_WITNESS, _recheck, _studies

        def sealed(ident, kind, content):
            return (4, seal_record_envelope(dict(format=STORE_FORMAT, id=ident, revision=1, active=True,
                                                 kind=kind, content=content, basis=[], relations=[],
                                                 updated_at="2000-01-01T00:00:00+00:00")))

        decl = "graph-flow-signals"
        spec = dict(witness=UX_WITNESS, target="current", namespace="/content/measured/namespace",
                    reference="/content/measured/reference", base="/content/measured/base",
                    signals=[dict(id="owner", path="/content/measured/owner", evaluator=dict(equals=True))])
        measured = dict(namespace=UX, reference="current", base="f" * 64, owner=False)
        w = dict(measured=measured, not_met=[dict(signal="owner")])
        key = UX, "records/" + UX_WITNESS
        rows = {(UX, "records/" + decl): sealed(decl, decl, spec), key: sealed(UX_WITNESS, "graph-health-witness", w)}
        with patch("signals.products_health._batch", side_effect=lambda url, keys: {k: rows[k] for k in keys}):
            reports, sources = _studies("store", [UX])
            self.assertEqual(reports[UX]["unmet"], ["owner"])
            self.assertEqual(reports[UX]["verdict"], "not met")
            self.assertEqual(sources, rows)
            with patch("signals.products_health._ux_edition", return_value="0" * 64):
                with self.assertRaisesRegex(BindingRefusal, "stale UX"):
                    _recheck("store", rows, [])
            rows[key] = sealed(UX_WITNESS, "health-witness", w)
            with self.assertRaises(BindingRefusal):
                _studies("store", [UX])

    def test_agency_requires_the_exact_challenged_study_and_keeps_limits(self):
        from signals.operational import AGENCY_CHALLENGE as review, AGENCY_STUDY as study, agency_basis
        from signals.products_health import agency_replay
        from signals.products_hypergraph_standup import build_promise_obligation_graph

        source = dict(wave="Wave-392A", disposition="provisional",
                      receiving_use={"Remaining uncertainty": "No human readings"})
        reply = dict(wave="Wave-392A", target_record=study + "@2", verbatim_challenge="qualified",
                     verdict_summary="open")
        heads = {study: dict(content=source),
                 review: dict(content=reply, relations=[dict(relation="challenges", target=study)])}
        versions = {study: 2, review: 3}
        basis = agency_basis(heads, versions)
        self.assertEqual(basis["challenge_verdict"], "open")
        self.assertEqual(basis["limits"], ["No human readings"])
        unmeasured = agency_replay()
        self.assertEqual(unmeasured["status"], "unmeasured")
        self.assertFalse(unmeasured["all_valid"])
        self.assertEqual(unmeasured["promises_checked"], 0)
        self.assertEqual(unmeasured["reader_comprehension"], "unmeasured")
        self.assertNotIn("advice", unmeasured)
        self.assertNotIn("delegated", unmeasured)

        # Real P_Promise_Obligation record passes when valid and fails on agency_remit violation.
        po = build_promise_obligation_graph("managed-ai-domain-products@" + "a" * 40, {"open_rows": []})
        valid_head = {
            "id": "products-assertion-p-promise-obligation-v1",
            "kind": "products-assertion",
            "active": True,
            "content": {"assertions": [{"predicate_edition": "products.promises/1",
                                        "extensions": {"promise_obligation_graph": po}}]},
        }
        good = agency_replay(assertions=[("products-assertion-p-promise-obligation-v1", 10, valid_head)])
        self.assertEqual(good["status"], "measured")
        self.assertTrue(good["all_valid"])
        self.assertEqual(good["violations"], [])

        bad_po = json.loads(json.dumps(po))
        bad_po["promises"][0]["agency_remit"] = {"user_choice": "none", "ai_remit": "act", "outcome_authority": "user"}
        bad_head = {
            "id": "products-assertion-bad-promises-v1",
            "kind": "products-assertion",
            "active": True,
            "content": {"assertions": [{"predicate_edition": "products.promises/1",
                                        "extensions": {"promise_obligation_graph": bad_po}}]},
        }
        bad = agency_replay(assertions=[("products-assertion-bad-promises-v1", 11, bad_head)])
        self.assertEqual(bad["status"], "measured")
        self.assertFalse(bad["all_valid"])
        self.assertEqual(len(bad["violations"]), 1)

        with self.assertRaises(BindingRefusal):
            agency_basis(heads, {study: 4, review: 3})
        heads[review]["relations"].clear()
        with self.assertRaises(BindingRefusal):
            agency_basis(heads, versions)


class NativeHealth(unittest.TestCase):
    def setUp(self):
        self.data = {}
        self.reader = NativeReader(self.read, allowed_namespaces={"source", "other"},
                                   covers=lambda cut, scope, pins: scope == "explicit" and cut == 9)
        self.a = self.add("first", 1, {"limit": 1})
        self.b = self.add("second", 2, {"limit": 2}, namespace="other")
        self.links = [{"relation": "reconciles", "target": name}
                      for name in ("first", "other:second")]
        self.basis = ["source:records/first@1", "other:records/second@2"]

    def read(self, cut, scope, pin):
        return self.data.get((pin.namespace, pin.key, pin.version))

    def add(self, name, version, content, *, namespace="source", links=(), basis=(),
            active=True, kind="spec"):
        raw = seal_record_envelope(dict(
            format=STORE_FORMAT, id=name, revision=1, active=active, kind=kind,
            content=content, basis=list(basis), relations=list(links),
            updated_at="2000-01-01T00:00:00+00:00",
        ))
        self.data[namespace, "records/" + name, version] = (version, raw)
        return dict(namespace=namespace, id=name, kv_version=version, revision=1,
                    raw_sha256=sha256(raw).hexdigest(), sha256=json.loads(raw)["sha256"])

    def source(self, *pins):
        return dict(format=NATIVE_CUT, cut=9, scope="explicit", records=list(pins))

    def compare(self, *pins, **options):
        args = dict(question=RULE.question, condition=RULE.condition, rule=RULE,
                    resolution=len(pins) == 3, current=lambda cut, p: True)
        return compare_answers(self.source(*pins), self.reader, **(args | options))

    def test_answer_change_reversal_and_equality(self):
        for pins in ((self.a, self.b), (self.b, self.a)):
            result = self.compare(*pins)
            self.assertEqual(result["verdict"], "drift")
            self.assertEqual(result["pins"], list(pins))
        other = self.add("second", 3, {"limit": 1}, namespace="other")
        self.assertEqual(self.compare(self.a, other)["reason"], "agreement")
        self.assertEqual(self.compare(self.b, other)["verdict"], "insufficient-evidence")

    def test_comparison_requires_an_actual_reading_of_both_sides(self):
        for pins in ((), (self.a,), (self.a, self.add("empty", 3, {})),
                     (self.a, self.add("inactive", 4, {"limit": 1}, active=False))):
            self.assertEqual(self.compare(*pins)["verdict"], "insufficient-evidence")
        for change in ({"rule": None}, {"condition": "other"}, {"question": "different"}):
            self.assertEqual(self.compare(self.a, self.b, **change)["verdict"], "insufficient-evidence")
        self.reader.covers = lambda *args: False
        self.assertEqual(self.compare(self.a, self.b)["verdict"], "insufficient-evidence")

        def interrupted(cut, scope, pins):
            self.assertEqual((cut, scope), (9, "explicit"))
            self.assertEqual([p.version for p in pins], [2, 1])
            raise OSError

        self.reader.covers = interrupted
        obs = observe(self.source(self.b, self.a), self.reader)
        self.assertFalse(obs.complete)
        self.assertFalse(obs.unpack()["covered"])
        self.assertTrue(all("record" in row for row in obs.unpack()["rows"]))
        with self.assertRaises(BindingRefusal):
            observe(self.source(self.b, self.a) | {"covered": True}, self.reader)

    def test_only_an_applicable_current_resolution_can_hold(self):
        content = {"by_generation": {"old": 1, "new": 2}}
        good = self.add("decision", 3, content, basis=self.basis, links=self.links)
        for pins in ((self.a, self.b), (self.b, self.a)):
            result = self.compare(*pins, good)
            self.assertEqual(result["verdict"], "held")
            self.assertTrue(result["conflict"])
        for guard in (None, lambda *args: False):
            self.assertEqual(self.compare(self.a, self.b, good, current=guard)["verdict"], "drift")
        for links, basis, claim in (
            (self.links[:1], self.basis, content),
            (self.links, self.basis[:1], content),
            (self.links, self.basis, {"by_generation": {"old": 1, "new": 3}}),
            ([self.links[0], self.links[1] | {"target_version": 4}], self.basis, content),
        ):
            bad = self.add("unrelated", 4, claim, links=links, basis=basis)
            self.assertEqual(self.compare(self.a, self.b, bad)["verdict"], "drift")

    def test_integrity_and_single_record_isolation(self):
        for altered in (self.a | {"revision": 2}, self.a | {"raw_sha256": "0"*64},
                        self.a | {"sha256": "0"*64}, self.a | {"kv_version": 10}):
            with self.assertRaises(BindingRefusal):
                self.compare(altered, self.b)
        with self.assertRaises(BindingRefusal):
            self.compare(self.a, self.a)
        request, ports = self.reader.bind(self.source(self.a))
        self.assertEqual(set(vars(ports)), {"read_record"})
        self.assertEqual(ports.read_record("source", "records/first", 1),
                         self.data["source", "records/first", 1][1])
        with self.assertRaises(PermissionError):
            ports.read_record("other", "records/second", 2)
        obs = intake.observe(request, ports)
        self.assertTrue(obs.complete)
        self.assertEqual(obs, observe(self.source(self.a), self.reader))
        for item in (obs, obs.to_dict()):
            with self.assertRaises(BindingRefusal):
                propose(item)
        key = ("source", "records/first", 1)
        raw = self.data[key][1]
        tampered = json.loads(raw)
        tampered["content"]["limit"] = 42
        forged = json.dumps(tampered).encode()
        self.data[key] = (1, forged)
        with self.assertRaises(ValueError):
            self.compare(self.a | {"raw_sha256": sha256(forged).hexdigest()}, self.b)
        self.data[key] = (2, raw)
        with self.assertRaises(BindingRefusal):
            self.compare(self.a, self.b)

    def test_state_links_preserve_both_ends_and_lookup_failures(self):
        links = [dict(relation=label, target="other:second")
                 for label in ("contradicts", "corrects", "settles", "finds-mended")]
        issuer = self.add("challenge", 5, {}, links=links)
        target = self.add("second", 4, {"state": "done"}, namespace="other")
        source = self.source(target, issuer)
        report = inspect_records(source, self.reader)
        self.assertEqual([e["assertion"] for e in report["links"]], links)
        self.assertEqual(report["subject"]["stated"]["state"], "done")
        self.assertNotIn("verdict", report)
        for error, expected in ((FileNotFoundError, "missing-target"), (OSError, "read-failed"),
                                (PermissionError, "denied")):
            def read(cut, scope, pin):
                if pin.namespace == "other":
                    raise error
                return self.read(cut, scope, pin)
            self.reader.read = read
            report = inspect_records(source, self.reader)
            self.assertFalse(report["observation"]["complete"])
            self.assertEqual(report["links"][0]["target_status"], expected)

    def test_row_scope_incorporation_and_prose(self):
        row = {"id": "A", "state": "open"}
        early = self.add("duty", 1, {"owner": "team", "rows": [row]}, kind="obligation")
        outcome = self.add("result", 2, {"tests": {"A": 0, "B": 1}},
                           links=[dict(relation="bears-on", target="duty")], kind="observation")
        closed = row | {"state": "closed", "closed_by": "result", "reopen_if": "red"}
        late = self.add("duty", 3, {"rows": [closed], "return_condition": "Tests pass."},
                        basis=["source:records/result@2"], kind="obligation")
        for duty, state, timing in ((early, "open", "subsequent"), (late, "closed", "incorporated")):
            report = inspect_records(self.source(duty, outcome), self.reader,
                                     result_paths=[("A", ("tests", k)) for k in ("A", "B")])
            item, = report["rows"]
            self.assertEqual(item["stated"]["state"], state)
            result, = item["results"]
            self.assertEqual(result["timing"], timing)
            self.assertEqual(result["evidence"], 0)
            self.assertEqual(bool(item["reopening"]), state == "closed")
            self.assertEqual(bool(report["subject"]["end"]), state == "closed")

    def test_register_comparison_binds_both_native_answers_to_the_checkout(self):
        from signals.products_health import NAMESPACE, reconcile

        path = "examples/landing-competence/conversion-register-b.json"
        fields = dict(repo_name=NAMESPACE.removeprefix("repo-"), path=path,
                      canonical_occurrence_id="test-occurrence")
        self.add("module", 3, dict(fields, git_blob="one"), namespace=NAMESPACE)
        self.add("file", 4, dict(fields, git_object_id="one"), namespace=NAMESPACE)
        self.add("newer", 5, dict(fields, git_object_id="two"), namespace=NAMESPACE)
        module = self.data[NAMESPACE, "records/module", 3]
        file = self.data[NAMESPACE, "records/file", 4]
        newer = self.data[NAMESPACE, "records/newer", 5]
        same = reconcile([module, file], "one")
        self.assertEqual((same["verdict"], same["reason"], same["conflict"]),
                         ("held", "agreement", False))
        self.assertTrue(same["matches_register"])
        self.assertFalse(reconcile([module, file], "two")["matches_register"])
        self.assertEqual(reconcile([module, newer], "one")["verdict"], "drift")
        self.assertEqual(reconcile([module], "one")["verdict"], "insufficient-evidence")

    def test_claim_signals_replay_the_pinned_trial_and_publication_targets(self):
        from pathlib import Path

        from managed_ai_domain_sdk.pack_signals import validate_signals
        from signals.products_health import claim_replay

        root = Path(__file__).resolve().parents[1]
        raw = (root / "signals/graph-flow-signals.json").read_bytes()
        validate_signals(raw)
        binding = json.loads(raw)["content"]
        self.assertEqual(binding["witness"], "products-claim-health-v2")
        report = claim_replay(root)
        self.assertEqual(report["trial_findings"], [])
        for label, version in (("qualified", "b"), ("challenged", "a")):
            vector = root / "bindings/conformance/fixtures" / f"observation-{version}.json"
            expected = json.loads(vector.read_bytes())["expected"]
            row = report[label]
            self.assertTrue(row["evidence_pinned"])
            self.assertEqual(row["outcome"], expected["outcome"])
            self.assertEqual(row["target"], expected["target"])
            self.assertEqual(row["publication_sha256"], expected["publication"])
        self.assertEqual(report["qualified"]["findings"], 0)
        self.assertGreater(report["challenged"]["findings"], 0)

    def test_peer_claim_routes_are_measured_and_require_a_matching_receiver(self):
        from pathlib import Path

        from signals.products_health import PEERS, ROUTES

        root = Path(__file__).resolve().parents[1]
        declaration = json.loads((root / "signals/graph-flow-signals.json").read_bytes())
        signals = declaration["content"]["signals"]
        expected = (
            ("presentation", "products", "presentation-probe-finding", "verify-product-claims"),
            ("writing", "products", "writing-composition-proof", "verify-product-claims"),
            ("products", "presentation", "qualified-claim-register", "verify-presentation-claims"),
        )
        for src, dst, target, wake in expected:
            with self.subTest(route=f"{src}-to-{dst}"):
                self.assertIn(dst if src == "products" else src, PEERS)
                self.assertEqual(ROUTES.count((src, dst, target, wake)), 1)
                path = f"/content/routes/{src}-to-{dst}/reconciled"
                self.assertEqual([s["evaluator"] for s in signals if s["path"] == path],
                                 [{"equals": True}])

    def test_joint_route_requires_distinct_participants_and_receiver_agreement(self):
        from copy import deepcopy
        from pathlib import Path

        from signals.products_health import route_health

        root = Path(__file__).resolve().parents[1]
        sender = json.loads((root / "bindings/binding.json").read_bytes())
        flow, = (c for c in sender["ports"]["propose"]["capabilities"] if "emissions" in c)
        route = flow["emissions"][0]["route"]
        received = dict(route=route["id"], port=deepcopy(route["to"]),
                        obligations=deepcopy(route["obligations"]))
        peer = dict(contract="graph-flow/v1", boundary="Integration", receivers=[received])
        receiver = dict(domain="business", ports=dict(propose=dict(capabilities=[peer])))

        def measure():
            return route_health(sender, receiver, "qualified-claim-register", "reconcile-offer")

        self.assertTrue(all(measure().values()))
        received["obligations"][0]["guard"] = "unrelated"
        self.assertFalse(measure()["reconciled"])
        # Both copies agreeing on a bad evidence pin must still fail.
        joint, = route["obligations"]
        joint["participants"][1]["value"] = joint["participants"][0]["value"]
        received["obligations"] = deepcopy(route["obligations"])
        self.assertFalse(measure()["evidence"])
        joint["participants"].pop()
        self.assertFalse(measure()["reconciled"])
        peer["receivers"].clear()
        self.assertFalse(measure()["reconciled"])

    def test_research_return_distinguishes_an_offer_from_a_matching_receipt(self):
        from copy import deepcopy
        from pathlib import Path

        from signals.products_health import _flow, route_health

        root = Path(__file__).resolve().parents[1]
        products = json.loads((root / "bindings/binding.json").read_bytes())
        route, = (e["route"] for e in _flow(products)["emissions"]
                  if e["route"]["id"] == "products-to-research")
        peer = dict(contract="graph-flow/v1", boundary="Integration", receivers=[])
        research = dict(domain="research", ports=dict(propose=dict(capabilities=["lookup", peer])))

        def report():
            return route_health(products, research, "qualified-claim-register", "investigate-residual")

        self.assertTrue(report()["offered"])
        self.assertEqual(report()["receivers"], 0)
        self.assertFalse(report()["reconciled"])
        receipt = dict(route=route["id"], port=deepcopy(route["to"]),
                       obligations=deepcopy(route["obligations"]))
        peer["receivers"].append(receipt)
        self.assertTrue(report()["reconciled"])
        peer["receivers"].append(receipt)
        self.assertFalse(report()["reconciled"])
        peer["receivers"].pop()
        receipt["obligations"][0]["participants"][1]["value"] = "other"
        self.assertFalse(report()["reconciled"])
        route["wake"] = "unrelated"
        self.assertFalse(report()["offered"])

    def test_products_handoffs_check_owner_editions_and_table_links(self):
        from signals.operational import HANDOFFS, INDEX, TABLE, products_duties

        rows = [dict(id=k, number=5, kind="obligation", asks=k, owner="Products",
                     state="open", own_state="status=standing") for k in HANDOFFS]
        versions = dict.fromkeys(HANDOFFS, 5)
        heads = {k: dict(content=dict(title=k, owner="Products", status="standing",
                                      trigger_and_action="when", distinguishing_evidence="how",
                                      return_condition="return")) for k in HANDOFFS}
        heads[INDEX] = dict(content=dict(tables=[dict(record=TABLE, rows=len(rows))]),
                            relations=[dict(relation="has-part", target=TABLE)])
        heads[TABLE] = dict(content=dict(rows=rows, how_many=len(rows)), relations=[
            dict(relation="part-of", target=INDEX),
            *(dict(relation="says-where-it-stands", target=k) for k in HANDOFFS)])
        self.assertTrue(products_duties(heads, versions)["linked"])
        self.assertEqual(products_duties(heads, versions)["drift"], [])
        versions[HANDOFFS[0]] += 1
        heads[HANDOFFS[1]]["content"]["owner"] = "new owner"
        self.assertEqual(products_duties(heads, versions)["drift"], list(HANDOFFS[:2]))
        heads[TABLE]["relations"].pop()
        self.assertFalse(products_duties(heads, versions)["linked"])

    def test_launch_order_recounts_disjoint_steps_and_checks_carriers(self):
        from signals.operational import LATVOR, OBSERVATION, carrier_keys, launch_order

        counts = {"all": 2, "left": 1, "built, a check is left": 0, "finished": 1, "waiting": 1}
        data = dict(steps=[dict(id="one", kind="waiting", carried_by="duty")],
                    built_and_to_be_checked=[], finished=[dict(id="two", carried_by="duty")],
                    counts=dict(steps=counts), limits={"scope": "inside"})
        head = dict(content=data, relations=[dict(relation="evidenced-by", target=OBSERVATION),
                                             dict(relation="tracks-open-obligation", target="duty")])
        self.assertTrue(launch_order(head)["counts_match"])
        self.assertEqual(carrier_keys(launch_order(head)), [(LATVOR, "records/duty")])
        with self.assertRaises(BindingRefusal):
            carrier_keys(dict(carriers=["other:duty"]))
        counts["left"] = 0
        head["relations"].pop()
        self.assertFalse(launch_order(head)["counts_match"])
        self.assertEqual(launch_order(head)["unlinked"], ["duty"])
        data["finished"][0]["id"] = "one"
        with self.assertRaises(BindingRefusal):
            launch_order(head)

    def test_tertiary_signals_keep_negative_and_unobserved_results_distinct(self):
        from signals.operational import DUTY, OBSERVATION, tertiary_signals

        run = dict(duty=DUTY, program="trial", on="sample 12345678", holds=["a"],
                   fails=["b"], no_program=["c"])
        observation = dict(content=dict(rows=[run], limits=["local only"]),
                           relations=[dict(relation="measures", target=DUTY)])
        rows = [dict(id=k, by="owner", do="try", fails_if="lost", state=state,
                     last_run=last, **{"pass": "kept"}) for k, state, last in (
                         ("a", "closed", dict(record=OBSERVATION, result="Holds", on="sample@12345678")),
                         ("b", "open", dict(record=OBSERVATION, result="Fails", on="sample@12345678")),
                         ("c", "open", dict(result="Never run. It has no program yet.")))]
        duty = dict(content=dict(rows=rows, claim_boundary="no external claim"),
                    relations=[dict(relation="measured-by", target=OBSERVATION)])
        report = tertiary_signals(duty, observation)
        self.assertEqual(report["Wave-276A"]["outcomes"], {"a": "met", "b": "not met", "c": "not known"})
        self.assertEqual(report["Wave-276A"]["measured"], 2)
        self.assertEqual(report["Wave-276A"]["limits"], ["local only"])
        self.assertEqual(report["Wave-297A"]["drift"], [])
        rows[0]["last_run"]["on"] = "sample@ffffffff"
        self.assertEqual(tertiary_signals(duty, observation)["Wave-297A"]["drift"], ["a"])
        rows[1]["state"] = rows[2]["state"] = "closed"
        rows[0]["last_run"]["record"] = "different"
        self.assertEqual(tertiary_signals(duty, observation)["Wave-297A"]["drift"], ["a", "b", "c"])
        run["fails"].append("a")
        with self.assertRaises(BindingRefusal):
            tertiary_signals(duty, observation)
        run["fails"] = []
        with self.assertRaises(BindingRefusal):
            tertiary_signals(duty, observation)
        run["fails"] = ["b"]
        observation["content"]["limits"] = []
        with self.assertRaises(BindingRefusal):
            tertiary_signals(duty, observation)

    def test_challenges_are_bound_to_the_current_studies(self):
        from signals.operational import RESEARCH, WAVES, research_basis

        heads, versions = {}, {}
        for wave, (study, challenge) in WAVES.items():
            versions.update({study: 3, challenge: 4})
            heads[study] = dict(content=dict(wave=wave, limits=["narrow"], disposition="provisional"))
            heads[challenge] = dict(content=dict(wave=wave, verbatim_return="qualified"),
                                    basis=[f"{RESEARCH}:records/{study}@3"])
        result = research_basis(heads, versions)
        self.assertEqual(result["Wave-297A"]["limits"], ["narrow"])
        versions[WAVES["Wave-276A"][0]] = 5
        with self.assertRaises(BindingRefusal):
            research_basis(heads, versions)

    def test_postings_must_cover_the_sealed_source_and_both_index_directions(self):
        from unittest.mock import patch

        from managed_ai_information.store.protocol.reverse_footprint import INDEX_EDITION, owner_projection
        from signals.products_health import _postings

        self.add("owner", 8, {}, links=[dict(relation="references", target="second")])
        _, raw = self.data["source", "records/owner", 8]
        key = "records/owner"
        _, (edge,) = owner_projection("source", key, raw, (INDEX_EDITION,))
        row = dict(edge.to_wire(), owner_key=list(key.encode()), in_indexed=True, out_indexed=True)
        page = dict(edges=[row], truncated=False, next_cursor=None, denied_frontier=[], redacted_views=0)

        def measure():
            with patch("signals.products_health._run", return_value=json.dumps(dict(ok=True, result=page))):
                return _postings("url", "source", [(key, raw)])["postings_match"]

        self.assertTrue(measure())
        row["in_indexed"] = False
        self.assertFalse(measure())
        row["in_indexed"], row["meta"] = True, []
        self.assertFalse(measure())
        page["truncated"] = True
        with self.assertRaises(BindingRefusal):
            measure()
