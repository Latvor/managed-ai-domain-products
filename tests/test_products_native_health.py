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
