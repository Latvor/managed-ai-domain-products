"""Transpose pinned Research nodes into Products hypotheses and compare them with gate outputs."""

import ast
import dataclasses
import importlib
import json
import os
import socket
import unittest
from hashlib import sha256
from pathlib import Path
from unittest import mock

from managed_ai_information.core.storage import MAX_BYTES
from managed_ai_information.core.wire_values import encode, sha

import journey_resume_motif
import products_research_transposition as transposition
from products_mounted_discovery import Finding
from products_page_reading import Smell
from products_research_transposition import (
    DRIFT, HELD, INSUFFICIENT, canonical_bytes, compare_hypothesis, transpose_research_node,
)


PACKAGE = Path(__file__).resolve().parents[1]
MODULE_PATH = PACKAGE / "products_research_transposition.py"

# The pinned Research observation, stored bytes exactly as published at revision 1.
HERO_ENTRY_BYTES = (
    b'{\n'
    b'  "active": true,\n'
    b'  "basis": [\n'
    b'    {\n'
    b'      "bytes": 67304,\n'
    b'      "path": "object:d8f1f42ccc241bda639247e6753e3daaa5bca3d93538eacf02'
    b'ddb1b085f5b3a7",\n'
    b'      "sha256": "d8f1f42ccc241bda639247e6753e3daaa5bca3d93538eacf02ddb1b'
    b'085f5b3a7"\n'
    b'    },\n'
    b'    {\n'
    b'      "bytes": 59578,\n'
    b'      "path": "object:eaec7b57fbfb7aa63747b1496487555c6f708e27e7ac302c48'
    b'8d2d28543cd99d",\n'
    b'      "sha256": "eaec7b57fbfb7aa63747b1496487555c6f708e27e7ac302c488d2d2'
    b'8543cd99d"\n'
    b'    }\n'
    b'  ],\n'
    b'  "content": {\n'
    b'    "statement": "The primary pilot action opens a pre-addressed email d'
    b'raft. The local engine link is elsewhere. The audit calls for separate c'
    b'ounts of clicks, received requests and answers.",\n'
    b'    "title": "P0 \xc2\xb7 Pilot access opens a mail draft"\n'
    b'  },\n'
    b'  "format": "g60-agent-system/0.1",\n'
    b'  "id": "oulipoly-latvor-landing-page-teardown-growth-and-conversion-202'
    b'61205-hero-entry",\n'
    b'  "kind": "observation",\n'
    b'  "previous_object": null,\n'
    b'  "relations": [\n'
    b'    {\n'
    b'      "relation": "part_of",\n'
    b'      "target": "oulipoly-latvor-landing-page-teardown-growth-and-conver'
    b'sion-20261205-teardown"\n'
    b'    },\n'
    b'    {\n'
    b'      "relation": "supports",\n'
    b'      "target": "oulipoly-latvor-landing-page-teardown-growth-and-conver'
    b'sion-20261205-pilot-entry"\n'
    b'    }\n'
    b'  ],\n'
    b'  "retention": {\n'
    b'    "policy": "append-history",\n'
    b'    "retained_from_revision": 1\n'
    b'  },\n'
    b'  "revision": 1,\n'
    b'  "sha256": "106a25e84532b2f5a57d97c2c6e2833209cd36ef9af1dbd6cfa2cf71490'
    b'33a8d",\n'
    b'  "updated_at": "2026-12-06T04:16:03.571643+00:00"\n'
    b'}\n'
)
HERO_PIN = {
    "namespace": "oulipoly-research-studies",
    "record_id": "oulipoly-latvor-landing-page-teardown-growth-and-conversion-20261205-hero-entry",
    "edition": "1",
    "sha256": "fc3bf89ea85ded4685494edc834b9a7f74546556d781071682d9af08cccd9e1f",
}
HERO_ENVELOPE_SHA256 = "106a25e84532b2f5a57d97c2c6e2833209cd36ef9af1dbd6cfa2cf7149033a8d"
ALLOWED = frozenset({"oulipoly-research-studies"})
LENS = "journey-continuity-recovery"
ROUTES = ["/", "sign-in destination"]
PREDICTS = [
    {"source": "smell", "code": "dead-demo-chip", "route": "/", "expect": "absent"},
    {"source": "finding", "code": "offer-route-mismatch", "route": "/", "expect": "absent"},
    {"source": "resume", "code": journey_resume_motif.MOTIF_ID, "route": "sign-in destination",
     "expect": "NO_DRIFT"},
    {"source": "coverage", "code": "proof-before-tour", "route": "/", "expect": "observed"},
]
BUILD = {"repo": "example-site", "commit": "0" * 40}


def hero_record():
    return json.loads(HERO_ENTRY_BYTES)


def sealed(record):
    """Reseal a native record after a change so only the intended field differs."""
    body = {key: value for key, value in record.items() if key != "sha256"}
    raw = encode({**body, "sha256": sha(encode(body))})
    return raw


def pin_for(raw, **changes):
    return {**HERO_PIN, "sha256": sha256(raw).hexdigest(), **changes}


def transpose(source=None, raw=None, **overrides):
    arguments = {"allowed_namespaces": ALLOWED, "lens": LENS, "routes": ROUTES,
                 "predicts": PREDICTS, **overrides}
    return transpose_research_node(
        HERO_PIN if source is None else source, HERO_ENTRY_BYTES if raw is None else raw,
        **arguments,
    )


def report(verdict, motif=journey_resume_motif.MOTIF_ID):
    return {"format": journey_resume_motif.REPORT_FORMAT, "motif": motif, "verdict": verdict}


def observations(**overrides):
    base = {"build": BUILD, "covered_routes": ["/", "sign-in destination"], "smells": [],
            "findings": [], "resume": [report(journey_resume_motif.VERDICT_CLEAR)],
            "observed": [("proof-before-tour", "/")]}
    return {**base, **overrides}


def row_verdicts(result):
    return [row["verdict"] for row in result["rows"]]


class TransposeResearchNodeTests(unittest.TestCase):
    """T1: a pinned research record becomes a hypothesis only under every listed condition."""

    def test_pinned_hero_entry_transposes_with_its_pin_unchanged(self):
        self.assertEqual(sha256(HERO_ENTRY_BYTES).hexdigest(), HERO_PIN["sha256"])
        document = transpose()
        record = hero_record()
        self.assertEqual(record["sha256"], HERO_ENVELOPE_SHA256)
        self.assertEqual(document["format"], "products-research-hypothesis/2")
        self.assertEqual(document["source"], HERO_PIN)
        self.assertIsNot(document["source"], HERO_PIN)
        self.assertEqual(document["kind"], "observation")
        self.assertEqual(document["title"], record["content"]["title"])
        self.assertEqual(document["statement"], record["content"]["statement"])
        self.assertIsNone(document["question"])
        ns = HERO_PIN["namespace"]
        self.assertEqual(document["relations"], [
            [item["relation"], f"graph:{ns}:{item['target']}"] for item in record["relations"]
        ])
        from managed_ai_information.store.protocol.graph_targets import relation_target
        for _rel, target in document["relations"]:
            self.assertEqual(relation_target("products-target", target)[0], ns)
        self.assertEqual(
            (document["lens"], document["routes"], document["predicts"]), (LENS, ROUTES, PREDICTS)
        )
        body = {key: value for key, value in document.items() if key != "sha256"}
        self.assertEqual(document["sha256"], sha256(canonical_bytes(body)).hexdigest())
        # The canonical form is the information layer's encoding, so its digests agree.
        self.assertEqual(canonical_bytes(body), encode(body))

    def test_relation_target_qualification_positive_and_negative_controls(self):
        from managed_ai_information.store.protocol.graph_targets import relation_target
        record = hero_record()
        long_id = "a" * 121
        record["relations"] = [
            {"relation": "supports", "target": "record:abc"},
            {"relation": "supports", "target": "plain_id-123"},
            {
                "relation": "aligns-with",
                "target": "graph:sample-strategy-namespace:choice-sample-product-positioning",
            },
            {"relation": "evidenced-by", "target": "object:deadbeef/x.json"},
            {"relation": "evidenced-by", "target": "dotted.name"},
            {"relation": "evidenced-by", "target": "has space"},
            {"relation": "evidenced-by", "target": long_id},
        ]
        raw = sealed(record)
        ns = "custom-research-ns"
        doc = transpose(
            pin_for(raw, namespace=ns),
            raw,
            allowed_namespaces={ns},
        )
        self.assertEqual(doc["relations"], [
            ["supports", f"graph:{ns}:abc"],
            ["supports", f"graph:{ns}:plain_id-123"],
            ["aligns-with", "graph:sample-strategy-namespace:choice-sample-product-positioning"],
            ["evidenced-by", "object:deadbeef/x.json"],
            ["evidenced-by", "dotted.name"],
            ["evidenced-by", "has space"],
            ["evidenced-by", long_id],
        ])
        self.assertEqual(relation_target("products-ns", doc["relations"][0][1]), (ns, "abc"))
        self.assertEqual(relation_target("products-ns", doc["relations"][1][1]), (ns, "plain_id-123"))
        self.assertEqual(
            relation_target("products-ns", doc["relations"][2][1]),
            ("sample-strategy-namespace", "choice-sample-product-positioning"),
        )

    def test_a_question_record_carries_its_question_verbatim(self):
        record = hero_record()
        record["kind"] = "open_question"
        record["content"] = {"title": "Which route?", "question": "Does the draft count?"}
        raw = sealed(record)
        document = transpose(pin_for(raw), raw)
        self.assertEqual(
            (document["kind"], document["title"], document["statement"], document["question"]),
            ("open_question", "Which route?", None, "Does the draft count?"),
        )

    def test_every_research_kind_and_lens_is_accepted(self):
        for kind in sorted(transposition.RESEARCH_KINDS):
            record = hero_record()
            record["kind"] = kind
            raw = sealed(record)
            with self.subTest(kind=kind):
                self.assertEqual(transpose(pin_for(raw), raw)["kind"], kind)
        for lens in sorted(transposition.LENSES):
            with self.subTest(lens=lens):
                self.assertEqual(transpose(lens=lens)["lens"], lens)
        self.assertEqual(len(transposition.RESEARCH_KINDS), 9)
        self.assertEqual(len(transposition.LENSES), 6)

    def refusals(self):
        flipped = bytearray(HERO_ENTRY_BYTES)
        flipped[40] ^= 1
        inactive = hero_record()
        inactive["active"] = False
        study = hero_record()
        study["kind"] = "study"
        other_format = json.dumps({"format": "products-proof/1", "id": HERO_PIN["record_id"]}).encode()
        tampered = hero_record()
        tampered["content"]["statement"] = "A different statement."
        tampered_raw = encode(tampered)
        no_relations = hero_record()
        no_relations["relations"] = [{"relation": "supports"}]
        oversized = b" " * (MAX_BYTES + 1)
        row = PREDICTS[0]
        return {
            "research source requires an exact pin": [
                {"source": {**HERO_PIN, "extra": "x"}},
                {"source": {k: v for k, v in HERO_PIN.items() if k != "edition"}},
                {"source": {**HERO_PIN, "edition": 1}},
                {"source": list(HERO_PIN.items())},
            ],
            "allowed_namespaces must be a collection of names": [
                {"allowed_namespaces": "oulipoly-research-studies"},
                {"allowed_namespaces": None},
                {"allowed_namespaces": [1]},
            ],
            "allowed_namespaces must not be empty": [
                {"allowed_namespaces": frozenset()}, {"allowed_namespaces": []},
            ],
            "research source namespace is not allowed": [
                {"allowed_namespaces": {"another-research-store"}},
            ],
            "research source requires bounded original bytes": [
                {"raw": HERO_ENTRY_BYTES.decode()}, {"raw": bytearray(HERO_ENTRY_BYTES)},
                {"raw": oversized, "source": pin_for(oversized)},
            ],
            "research source bytes differ from the pin": [{"raw": bytes(flipped)}],
            "research source is not a strict JSON object": [
                {"raw": b"[1]", "source": pin_for(b"[1]")},
                {"raw": b'{"a": 1, "a": 2}', "source": pin_for(b'{"a": 1, "a": 2}')},
                {"raw": b"\xff{}", "source": pin_for(b"\xff{}")},
                {"raw": b'{"a": NaN}', "source": pin_for(b'{"a": NaN}')},
            ],
            "research source is not a native g60 record": [
                {"raw": other_format, "source": pin_for(other_format)},
            ],
            "research record envelope does not verify": [
                {"raw": tampered_raw, "source": pin_for(tampered_raw)},
            ],
            "research source identity differs from the pinned edition": [
                {"source": {**HERO_PIN, "edition": "2"}},
                {"source": {**HERO_PIN, "record_id": "another-record"}},
            ],
            "research record is not active": [
                {"raw": sealed(inactive), "source": pin_for(sealed(inactive))},
            ],
            "research kind is not transposable": [
                {"raw": sealed(study), "source": pin_for(sealed(study))},
            ],
            "research relations are malformed": [
                {"raw": sealed(no_relations), "source": pin_for(sealed(no_relations))},
            ],
            "unknown Products lens": [{"lens": "pricing-clarity"}, {"lens": None}],
            "routes must be a list of text": [{"routes": "/"}, {"routes": [1]}, {"routes": {"/"}}],
            "predicts must be a non-empty list of rows": [{"predicts": []}, {"predicts": row}],
            "a prediction row has exactly source, code, route and expect": [
                {"predicts": [{**row, "note": "x"}]},
                {"predicts": [{k: v for k, v in row.items() if k != "expect"}]},
                {"predicts": ["smell"]},
            ],
            "prediction row fields must be text": [{"predicts": [{**row, "code": 7}]}],
            "unknown prediction row source": [{"predicts": [{**row, "source": "survey"}]}],
            "prediction row expectation is not comparable": [
                {"predicts": [{**row, "expect": "present"}]},
                {"predicts": [{**PREDICTS[1], "expect": "observed"}]},
                {"predicts": [{**PREDICTS[2], "expect": "UNKNOWN"}]},
                {"predicts": [{**PREDICTS[3], "expect": "absent"}]},
            ],
        }

    def test_every_refusal_reason_raises_value_error(self):
        for reason, cases in self.refusals().items():
            for case in cases:
                case = dict(case)
                source, raw = case.pop("source", None), case.pop("raw", None)
                with self.subTest(reason=reason, case=sorted(case) or "pin/bytes"):
                    with self.assertRaises(ValueError) as caught:
                        transpose(source, raw, **case)
                    self.assertEqual(str(caught.exception), reason)

    def test_refusal_cases_cover_every_transposition_reason_in_the_module(self):
        tested = set(self.refusals())
        # Every document field comes from strict JSON or checked text, so the canonical
        # encoding cannot refuse here; the comparison tests exercise that reason.
        reachable = module_reasons("transpose_research_node") - module_reasons("canonical_bytes")
        self.assertEqual(reachable, tested)


class CompareHypothesisTests(unittest.TestCase):
    """T2: each prediction row reads Smell, Finding, resume and coverage observations."""

    def setUp(self):
        self.hypothesis = transpose()

    def test_absent_smell_on_a_covered_route_and_a_clear_resume_report_hold(self):
        result = compare_hypothesis(self.hypothesis, observations())
        self.assertEqual(row_verdicts(result), [HELD, HELD, HELD, HELD])
        self.assertEqual(result["verdict"], HELD)
        self.assertEqual(result["format"], "products-research-hypothesis-report/1")
        self.assertEqual(result["source"], HERO_PIN)
        self.assertEqual(result["hypothesis_sha256"], self.hypothesis["sha256"])
        self.assertEqual(result["build"], BUILD)
        self.assertEqual(set(result), {
            "format", "hypothesis_sha256", "source", "build", "rows", "verdict",
        })
        self.assertEqual(
            [{k: v for k, v in row.items() if k != "verdict"} for row in result["rows"]], PREDICTS
        )

    def test_a_matching_smell_drifts_and_other_smells_do_not(self):
        smells = [Smell("dead-demo-chip", "/", "Demo chip leads nowhere")]
        result = compare_hypothesis(self.hypothesis, observations(smells=smells))
        self.assertEqual(row_verdicts(result)[0], DRIFT)
        self.assertEqual(result["verdict"], DRIFT)
        elsewhere = [Smell("dead-demo-chip", "/pricing/", "x"), Smell("other-code", "/", "x")]
        self.assertEqual(
            row_verdicts(compare_hypothesis(self.hypothesis, observations(smells=elsewhere)))[0], HELD
        )

    def test_finding_verdicts_map_to_drift_insufficient_evidence_or_held(self):
        key = ("offer-route-mismatch", "/")
        cases = {
            DRIFT: [("drift", *key)],
            INSUFFICIENT: [("insufficient-evidence", *key)],
            HELD: [("drift", "offer-route-mismatch", "/pricing/")],
        }
        cases_both = [("insufficient-evidence", *key), ("drift", *key)]
        for expected, findings in (*cases.items(), (DRIFT, cases_both)):
            with self.subTest(findings=findings):
                result = compare_hypothesis(self.hypothesis, observations(findings=findings))
                self.assertEqual(row_verdicts(result)[1], expected)

    def test_resume_reports_follow_the_motif_verdicts(self):
        cases = {
            journey_resume_motif.VERDICT_DRIFT: DRIFT,
            journey_resume_motif.VERDICT_CLEAR: HELD,
            journey_resume_motif.VERDICT_UNKNOWN: INSUFFICIENT,
        }
        for verdict, expected in cases.items():
            with self.subTest(verdict=verdict):
                result = compare_hypothesis(self.hypothesis, observations(resume=[report(verdict)]))
                self.assertEqual(row_verdicts(result)[2], expected)
        self.assertEqual(row_verdicts(compare_hypothesis(self.hypothesis, observations(resume=[])))[2],
                         INSUFFICIENT)

    def test_resume_row_honours_expected_drift_verdict(self):
        drift_row = {**PREDICTS[2], "expect": journey_resume_motif.VERDICT_DRIFT}
        hyp = transpose(predicts=[drift_row])
        self.assertEqual(
            row_verdicts(compare_hypothesis(hyp, observations(resume=[report(journey_resume_motif.VERDICT_DRIFT)]))),
            [HELD],
        )
        self.assertEqual(
            row_verdicts(compare_hypothesis(hyp, observations(resume=[report(journey_resume_motif.VERDICT_CLEAR)]))),
            [DRIFT],
        )
        self.assertEqual(
            row_verdicts(compare_hypothesis(hyp, observations(resume=[report(journey_resume_motif.VERDICT_UNKNOWN)]))),
            [INSUFFICIENT],
        )

    def test_a_report_for_another_motif_or_format_is_ignored(self):
        other = report(journey_resume_motif.VERDICT_DRIFT, motif="products.another-motif")
        result = compare_hypothesis(self.hypothesis, observations(resume=[other]))
        self.assertEqual(row_verdicts(result)[2], INSUFFICIENT)
        clear = report(journey_resume_motif.VERDICT_CLEAR)
        result = compare_hypothesis(self.hypothesis, observations(resume=[other, clear]))
        self.assertEqual(row_verdicts(result)[2], HELD)
        foreign = {**report(journey_resume_motif.VERDICT_DRIFT), "format": "another-report/1"}
        result = compare_hypothesis(self.hypothesis, observations(resume=[foreign, clear]))
        self.assertEqual(row_verdicts(result)[2], HELD)

    def test_coverage_rows_hold_only_when_observed(self):
        result = compare_hypothesis(self.hypothesis, observations(observed=[]))
        self.assertEqual(row_verdicts(result)[3], INSUFFICIENT)
        self.assertEqual(result["verdict"], INSUFFICIENT)

    def test_an_uncovered_route_is_insufficient_evidence_for_every_row_source(self):
        smells = [Smell("dead-demo-chip", "/", "x")]
        result = compare_hypothesis(
            self.hypothesis, observations(covered_routes=["sign-in destination"], smells=smells)
        )
        self.assertEqual(row_verdicts(result), [INSUFFICIENT, INSUFFICIENT, HELD, INSUFFICIENT])
        self.assertEqual(result["verdict"], INSUFFICIENT)

    def test_no_observations_is_insufficient_evidence_never_held(self):
        empty = {"build": BUILD, "covered_routes": [], "smells": [], "findings": [], "resume": [],
                 "observed": []}
        result = compare_hypothesis(self.hypothesis, empty)
        self.assertEqual(row_verdicts(result), [INSUFFICIENT] * 4)
        self.assertEqual(result["verdict"], INSUFFICIENT)
        covered_only = {**empty, "covered_routes": ROUTES}
        result = compare_hypothesis(self.hypothesis, covered_only)
        self.assertEqual(row_verdicts(result), [HELD, HELD, INSUFFICIENT, INSUFFICIENT])
        self.assertEqual(result["verdict"], INSUFFICIENT)

    def test_overall_verdict_is_drift_then_insufficient_evidence_then_held(self):
        smells = [Smell("dead-demo-chip", "/", "x")]
        result = compare_hypothesis(self.hypothesis, observations(smells=smells, observed=[]))
        self.assertEqual(row_verdicts(result), [DRIFT, HELD, HELD, INSUFFICIENT])
        self.assertEqual(result["verdict"], DRIFT)

    def refusals(self):
        tampered = {**self.hypothesis, "lens": "copy-claim-honesty"}
        stale = dict(self.hypothesis)
        del stale["question"]
        def rehashed(**changes):
            document = {**self.hypothesis, **changes}
            body = {k: v for k, v in document.items() if k != "sha256"}
            return {**document, "sha256": sha256(canonical_bytes(body)).hexdigest()}
        row = PREDICTS[0]
        coverage = PREDICTS[3]
        return {
            "compare requires a transposed hypothesis": [
                {"hypothesis": stale}, {"hypothesis": []},
                {"hypothesis": rehashed(format="products-research-hypothesis/1")},
                {"hypothesis": rehashed(format="products-proof-projection")},
                {"hypothesis": rehashed(source={"namespace": "x"})},
            ],
            "hypothesis digest does not verify": [{"hypothesis": tampered}],
            "predicts must be a non-empty list of rows": [{"hypothesis": rehashed(predicts=[])}],
            "a prediction row has exactly source, code, route and expect": [
                {"hypothesis": rehashed(predicts=[{**row, "note": "x"}])},
            ],
            "prediction row fields must be text": [
                {"hypothesis": rehashed(predicts=[{**row, "route": None}])},
            ],
            "unknown prediction row source": [
                {"hypothesis": rehashed(predicts=[{**row, "source": "survey"}])},
            ],
            "prediction row expectation is not comparable": [
                {"hypothesis": rehashed(predicts=[{**row, "expect": "present"}])},
                {"hypothesis": rehashed(predicts=[{**PREDICTS[1], "expect": "observed"}])},
                {"hypothesis": rehashed(predicts=[{**coverage, "expect": "absent"}])},
            ],
            "observations require build, covered_routes, smells, findings, resume and observed": [
                {"observations": {}},
                {"observations": {k: v for k, v in observations().items() if k != "observed"}},
                {"observations": {**observations(), "extra": []}},
                {"observations": None},
            ],
            "observations build pin must be JSON": [
                {"observations": observations(build=("repo", "commit"))},
                {"observations": observations(build={"commit": ("a",)})},
                {"observations": observations(build={1: "a"})},
            ],
            "value is not canonical JSON": [
                {"observations": observations(build={"at": object()})},
                {"observations": observations(build=float("nan"))},
            ],
            "covered_routes must be text": [
                {"observations": observations(covered_routes="/")},
                {"observations": observations(covered_routes=[None])},
            ],
            "smells must be (code, route, detail) text rows": [
                {"observations": observations(smells=[("dead-demo-chip", "/")])},
                {"observations": observations(smells=[("dead-demo-chip", "/", 3)])},
                {"observations": observations(smells="dead-demo-chip")},
            ],
            "findings must be (verdict, code, route) text rows": [
                {"observations": observations(findings=[("drift", "offer-route-mismatch")])},
            ],
            "unknown finding verdict": [
                {"observations": observations(findings=[("held", "offer-route-mismatch", "/")])},
            ],
            "resume must be a list of motif reports": [
                {"observations": observations(resume=report(journey_resume_motif.VERDICT_CLEAR))},
                {"observations": observations(resume=["NO_DRIFT"])},
            ],
            "unknown resume motif verdict": [
                {"observations": observations(resume=[report("CLEAR")])},
                {"observations": observations(resume=[report(None)])},
            ],
            "resume motif report release pin does not match observed build": [
                {
                    "observations": observations(
                        build={"build_id": "build-2", "flag_edition": "flags-7", "role_edition": "roles-2"},
                        resume=[{
                            **report(journey_resume_motif.VERDICT_CLEAR),
                            "pins": {"release": {"build_id": "build-1", "flag_edition": "flags-7", "role_edition": "roles-2"}},
                        }],
                    ),
                },
                {
                    "observations": observations(
                        build={"build_id": "build-2"},
                        resume=[report(journey_resume_motif.VERDICT_CLEAR)],
                    ),
                },
                {
                    "observations": observations(
                        build="build-2",
                        resume=[{
                            **report(journey_resume_motif.VERDICT_CLEAR),
                            "pins": {"release": {"build_id": "build-1", "flag_edition": "flags-7", "role_edition": "roles-2"}},
                        }],
                    ),
                },
            ],
            "observed must be (code, route) text rows": [
                {"observations": observations(observed=[("proof-before-tour",)])},
            ],
        }

    def test_every_comparison_refusal_raises_value_error(self):
        for reason, cases in self.refusals().items():
            for index, case in enumerate(cases):
                hypothesis = case.get("hypothesis", self.hypothesis)
                seen = case.get("observations", observations())
                with self.subTest(reason=reason, case=index):
                    with self.assertRaises(ValueError) as caught:
                        compare_hypothesis(hypothesis, seen)
                    self.assertEqual(str(caught.exception), reason)

    def test_refusal_cases_cover_every_comparison_reason_in_the_module(self):
        tested = set(self.refusals())
        expected = module_reasons(
            "compare_hypothesis", "_hypothesis", "_Observations", "canonical_bytes"
        )
        self.assertEqual(expected, tested)

    def test_matching_resume_release_pin_succeeds(self):
        pinned_report = {
            **report(journey_resume_motif.VERDICT_CLEAR),
            "pins": {"release": {"build_id": "build-2", "flag_edition": "flags-7", "role_edition": "roles-2"}},
        }
        seen = observations(
            build={"build_id": "build-2", "flag_edition": "flags-7", "role_edition": "roles-2"},
            resume=[pinned_report],
        )
        result = compare_hypothesis(self.hypothesis, seen)
        self.assertEqual(result["verdict"], HELD)

    def test_the_port_shapes_match_the_gates_that_produce_them(self):
        self.assertEqual(Smell._fields, ("code", "route", "detail"))
        names = [field.name for field in dataclasses.fields(Finding)]
        self.assertEqual(names[:2], ["verdict", "code"])
        self.assertIsInstance(Finding.route, property)
        self.assertEqual(transposition.RESUME_REPORT_FORMAT, journey_resume_motif.REPORT_FORMAT)
        self.assertEqual(transposition.RESUME_VERDICTS, {
            journey_resume_motif.VERDICT_DRIFT: DRIFT,
            journey_resume_motif.VERDICT_CLEAR: HELD,
            journey_resume_motif.VERDICT_UNKNOWN: INSUFFICIENT,
        })


def module_tree():
    return ast.parse(MODULE_PATH.read_text(encoding="utf-8"))


def _reasons_in(node):
    reasons = set()
    for call in ast.walk(node):
        if not isinstance(call, ast.Call):
            continue
        name = getattr(call.func, "id", None)
        texts = [arg for arg in call.args if isinstance(arg, ast.Constant) and isinstance(arg.value, str)]
        if name == "ValueError" or name in ("_texts", "_tuples"):
            reasons.update(arg.value for arg in texts[-1:])
    return reasons


def module_reasons(*entries):
    """Collect refusal messages reachable from the named entries through module helpers."""
    definitions = {
        node.name: node for node in module_tree().body
        if isinstance(node, (ast.FunctionDef, ast.ClassDef))
    }
    seen, pending, reasons = set(), list(entries), set()
    while pending:
        name = pending.pop()
        if name in seen or name not in definitions:
            continue
        seen.add(name)
        node = definitions[name]
        reasons |= _reasons_in(node)
        pending.extend(
            call.func.id for call in ast.walk(node)
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
        )
    return reasons


class ModuleSurfaceTests(unittest.TestCase):
    """T3: the module is additive, pure and tenant-agnostic."""

    def test_imports_are_the_standard_library_and_the_proof_projection_imports(self):
        imported = set()
        for node in ast.walk(module_tree()):
            if isinstance(node, ast.Import):
                imported.update((alias.name, None) for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.update((node.module, alias.name) for alias in node.names)
        information = {item for item in imported if item[0].startswith("managed_ai_information")}
        self.assertEqual(information, {
            ("managed_ai_information.core.storage", "MAX_BYTES"),
            ("managed_ai_information.core.storage", "strict_json_loads"),
            ("managed_ai_information.store.protocol.edition_pins", "native_record"),
        })
        proof = ast.parse((PACKAGE / "products_proof.py").read_text(encoding="utf-8"))
        proof_imports = {
            (node.module, alias.name) for node in ast.walk(proof)
            if isinstance(node, ast.ImportFrom) for alias in node.names
        }
        self.assertLessEqual(information, proof_imports)
        self.assertEqual({module for module, _ in imported - information}, {
            "json", "collections.abc", "hashlib", "typing",
        })

    def test_no_io_clock_network_process_or_store_access(self):
        tree = module_tree()
        names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
        attributes = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
        forbidden = {"open", "print", "input", "eval", "exec", "compile", "__import__", "os", "sys",
                     "socket", "subprocess", "time", "datetime", "urllib", "http", "random",
                     "pathlib", "Path", "MembusClient"}
        self.assertEqual((names | attributes) & forbidden, set())

    def test_no_tenant_product_or_namespace_literals(self):
        source = MODULE_PATH.read_text(encoding="utf-8").lower()
        extra = tuple(x for x in os.environ.get("PRODUCTS_TENANT_LITERAL_DENY", "").lower().split(",") if x)
        for literal in ("oulipoly", "latvor", "research-studies", "repo-", "http://",
                        "https://", "127.0.0.1", "windrow", "tenant", *extra):
            with self.subTest(literal=literal):
                self.assertNotIn(literal, source)

    def test_import_and_use_succeed_with_the_network_unreachable(self):
        attempts = []

        def unreachable(*args, **_kwargs):
            attempts.append(args)
            raise OSError("network unreachable in this test")

        with mock.patch.object(socket.socket, "connect", unreachable), \
                mock.patch.object(socket, "create_connection", unreachable):
            module = importlib.reload(transposition)
            document = module.transpose_research_node(
                HERO_PIN, HERO_ENTRY_BYTES, allowed_namespaces=ALLOWED, lens=LENS, routes=ROUTES,
                predicts=PREDICTS,
            )
            self.assertEqual(module.compare_hypothesis(document, observations())["verdict"], HELD)
        self.assertEqual(attempts, [])


class DeterminismTests(unittest.TestCase):
    """T4: identical inputs give byte-identical documents and reports in prediction order."""

    def test_two_calls_produce_equal_digests_and_bytes(self):
        first, second = transpose(), transpose()
        self.assertEqual(first["sha256"], second["sha256"])
        self.assertEqual(canonical_bytes(first), canonical_bytes(second))
        seen = observations(smells=[Smell("dead-demo-chip", "/", "x")])
        self.assertEqual(canonical_bytes(compare_hypothesis(first, seen)),
                         canonical_bytes(compare_hypothesis(second, seen)))

    def test_reordered_observations_do_not_change_the_report(self):
        hypothesis = transpose()
        smells = [Smell("dead-demo-chip", "/", "first"), Smell("other", "/", "second"),
                  Smell("dead-demo-chip", "/pricing/", "third")]
        findings = [("insufficient-evidence", "offer-route-mismatch", "/"),
                    ("drift", "unrelated", "/")]
        observed = [("proof-before-tour", "/"), ("another", "/")]
        forward = compare_hypothesis(
            hypothesis, observations(smells=smells, findings=findings, observed=observed)
        )
        backward = compare_hypothesis(hypothesis, observations(
            smells=smells[::-1], findings=findings[::-1], observed=observed[::-1],
            covered_routes=ROUTES[::-1],
        ))
        self.assertEqual(canonical_bytes(forward), canonical_bytes(backward))

    def test_rows_keep_the_input_order_of_predicts(self):
        reordered = transpose(predicts=PREDICTS[::-1])
        self.assertEqual(reordered["predicts"], PREDICTS[::-1])
        self.assertNotEqual(reordered["sha256"], transpose()["sha256"])
        result = compare_hypothesis(reordered, observations(observed=[]))
        self.assertEqual([row["code"] for row in result["rows"]],
                         [row["code"] for row in PREDICTS[::-1]])
        self.assertEqual(row_verdicts(result), [INSUFFICIENT, HELD, HELD, HELD])


if __name__ == "__main__":
    unittest.main()
