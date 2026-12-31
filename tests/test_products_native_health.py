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
        self.assertEqual(binding["witness"], "products-claim-health")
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
