import copy
import json
import re
import unittest
from pathlib import Path

from oulipoly_tenant import OULIPOLY

from products_claim_gate import (
    KINDS,
    QUESTIONS,
    claim_wording_smells,
    comprehension_report,
    register_digest,
)

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "landing-competence"
A_BYTES = (EXAMPLES / "conversion-register-a.json").read_bytes()
B_BYTES = (EXAMPLES / "conversion-register-b.json").read_bytes()
REGISTER = json.loads(B_BYTES)
TRIAL = json.loads((EXAMPLES / "claim-comprehension-trial.json").read_text(encoding="utf-8"))


def codes(register):
    return sorted({s.code for s in claim_wording_smells(register)})


def with_claim(claim_id, **changes):
    register = copy.deepcopy(REGISTER)
    claim = next(c for c in register["claims"] if c["claim_id"] == claim_id)
    for key, value in changes.items():
        if value is None:
            claim.pop(key, None)
        else:
            claim[key] = value
    return register


def pinned(register):
    data = json.dumps(register).encode("utf-8")
    return data, register_digest(data)


class ClaimWordingTest(unittest.TestCase):
    def test_example_register_passes_and_the_old_wording_does_not(self):
        self.assertEqual(KINDS, ("peak", "projection", "check"))
        self.assertEqual(claim_wording_smells(REGISTER), ())
        self.assertEqual(codes(json.loads(A_BYTES)), [
            "check-sample-unstated", "check-worded-as-guarantee", "claim-scope-overreach", "peak-unmarked",
            "peak-worded-as-typical", "projection-unmarked", "projection-worded-as-observed",
        ])

    def test_a_peak_is_worded_as_a_peak_and_never_as_typical(self):
        for text, expected in (
            ("52 commits landed in one hour of our own work.", ["peak-unmarked"]),
            ("Peak: 52 commits, which we sustain on our own work.", ["peak-worded-as-typical"]),
            ("At best 52 commits landed in one hour, typically fewer.", ["peak-worded-as-typical"]),
            ("Up to 52 commits landed in one hour of our own work.", []),
        ):
            with self.subTest(text=text):
                self.assertEqual(codes(with_claim("peak-throughput", text=text)), expected)

    def test_a_projection_is_an_estimate_from_observed_claims(self):
        self.assertEqual(codes(with_claim("projected-week", text="A 40-hour week comes to 2,080 commits.")), ["projection-unmarked"])
        self.assertEqual(
            codes(with_claim("projected-week", text="An estimated 2,080 commits were measured in a week.")),
            ["projection-worded-as-observed"],
        )
        self.assertEqual(codes(with_claim("projected-week", basis=["projected-week"])), ["projection-basis-missing"])
        self.assertEqual(codes(with_claim("projected-week", basis=None)), ["projection-basis-missing"])
        timed = REGISTER["claims"][0]["timed"]
        self.assertEqual(codes(with_claim("projected-week", timed=timed)), ["projection-worded-as-observed"])

    def test_a_check_prints_its_sample_and_is_never_a_guarantee(self):
        self.assertEqual(codes(with_claim("gate-check", text="Check: 41 sampled commits passed their gate checks.")), ["check-sample-unstated"])
        self.assertEqual(
            codes(with_claim("gate-check", text="Check: 41 of 44 commits passed; it never fails.")),
            ["check-worded-as-guarantee"],
        )
        self.assertEqual(codes(with_claim("gate-check", text="Check: all 41 of 44 commits passed.")), ["check-overstated"])
        self.assertEqual(codes(with_claim("gate-check", value=44, text="Check: 44 of 44 commits passed.")), ["check-value-mismatch"])
        percent = with_claim("gate-check", value=93.2, unit="%", text="Check: 93.2% of 44 sampled commits passed.")
        self.assertEqual(codes(percent), [])
        self.assertEqual(codes(with_claim("gate-check", passed=45)), ["claim-invalid"])

    def test_every_claim_prints_its_number_scope_and_sources(self):
        self.assertEqual(codes(with_claim("peak-throughput", text="Peak: fifty-two commits in one hour.")), ["claim-number-unstated"])
        self.assertEqual(codes(with_claim("peak-throughput", covers=[])), ["claim-scope-missing"])
        self.assertEqual(codes(with_claim("peak-throughput", scope=" ")), ["claim-scope-missing"])
        self.assertEqual(codes(with_claim("peak-throughput", sources=[{"namespace": "x", "id": "y"}])), ["claim-source-unpinned"])
        self.assertEqual(codes(with_claim("gate-check", timed={"span": "a window"})), ["claim-untimed"])
        overreach = with_claim("peak-throughput", text="Peak: 52 commits in one hour; your team will see the same.")
        self.assertEqual(codes(overreach), ["claim-scope-overreach"])

    def test_register_shape(self):
        self.assertEqual(codes({"format": "other"}), ["register-invalid"])
        doubled = copy.deepcopy(REGISTER)
        doubled["claims"].append(copy.deepcopy(doubled["claims"][0]))
        self.assertIn("register-invalid", codes(doubled))
        self.assertEqual(codes(with_claim("peak-throughput", kind="typical")), ["claim-invalid", "projection-basis-missing"])
        with self.assertRaises(TypeError):
            claim_wording_smells([])


class ComprehensionTrialTest(unittest.TestCase):
    def report(self, trial=TRIAL, registers=None):
        return comprehension_report(trial, registers if registers is not None else {"a": A_BYTES, "b": B_BYTES})

    def test_example_trial_reports_accuracy_and_time_for_each_question(self):
        report = self.report()
        self.assertEqual(report.smells, ())
        self.assertEqual(len(report.results), 6)
        expected = {
            ("a", "observed"): (1, 4, 9350.0), ("a", "timed"): (1, 4, 14300.0), ("a", "covered"): (2, 4, 6950.0),
            ("b", "observed"): (3, 4, 5400.0), ("b", "timed"): (4, 4, 7250.0), ("b", "covered"): (4, 4, 4350.0),
        }
        for (version, question), (correct, answered, ms) in expected.items():
            with self.subTest(version=version, question=question):
                result = report.result(version, question)
                self.assertEqual((result.correct, result.answered, result.median_ms), (correct, answered, ms))
                self.assertAlmostEqual(result.accuracy, correct / answered)
        self.assertEqual(report.leaders, {q: "b" for q in QUESTIONS})

    def test_versions_must_share_source_pins_and_substance(self):
        moved = json.loads(B_BYTES)
        moved["claims"][0]["sources"][0]["revision"] = 4
        data, digest = pinned(moved)
        trial = {**TRIAL, "versions": {"a": register_digest(A_BYTES), "b": digest}}
        self.assertEqual([s.code for s in self.report(trial, {"a": A_BYTES, "b": data}).smells], ["trial-sources-differ"])
        changed = json.loads(B_BYTES)
        changed["claims"][0]["value"] = 60
        data, digest = pinned(changed)
        trial = {**TRIAL, "versions": {"a": register_digest(A_BYTES), "b": digest}}
        self.assertEqual([s.code for s in self.report(trial, {"a": A_BYTES, "b": data}).smells], ["trial-substance-differs"])

    def test_registers_are_the_pinned_bytes(self):
        report = self.report(registers={"a": A_BYTES, "b": B_BYTES + b" "})
        self.assertIn("trial-register-mismatch", {s.code for s in report.smells})
        self.assertIsNone(report.leaders["observed"])
        self.assertEqual([s.code for s in self.report({**TRIAL, "versions": {"a": "0" * 64}}).smells], ["trial-invalid"])

    def test_readers_are_blinded_to_one_version(self):
        trial = copy.deepcopy(TRIAL)
        trial["readers"][0]["blinded"] = False
        trial["readers"].append({"reader": "reader-01", "version": "b", "blinded": True, "workload": "own-work"})
        details = [s.detail for s in self.report(trial).smells if s.code == "reader-unblinded"]
        self.assertEqual(sorted(details), ["reader reader-01 saw more than one version", "reader reader-01 was not blinded to the version"])

    def test_unscorable_and_missing_answers_are_named(self):
        trial = copy.deepcopy(TRIAL)
        trial["responses"] = [r for r in trial["responses"] if not (r["question"] == "covered" and r["reader"] in {"reader-05", "reader-06", "reader-07", "reader-08"})]
        trial["responses"].append({"reader": "reader-01", "claim_id": "peak-throughput", "question": "observed", "answer": "maybe", "ms": 10})
        trial["responses"].append({"reader": "nobody", "claim_id": "peak-throughput", "question": "observed", "answer": "observed", "ms": 10})
        report = self.report(trial)
        self.assertEqual(sorted(s.code for s in report.smells), ["trial-question-unanswered", "trial-response-invalid", "trial-response-invalid"])
        self.assertIsNone(report.result("b", "covered").accuracy)
        self.assertIsNone(report.leaders["covered"])
        self.assertEqual(report.leaders["timed"], "b")

    def test_timed_answer_for_a_projection_is_its_basis_span(self):
        trial = copy.deepcopy(TRIAL)
        trial["responses"].append({"reader": "reader-05", "claim_id": "projected-week", "question": "timed", "answer": "The busiest hour of one two-hour window", "ms": 6000})
        self.assertEqual(self.report(trial).result("b", "timed").correct, 5)


class FixtureHygieneTest(unittest.TestCase):
    """The landing-competence fixtures are generic: no tenant product, mark or platform names."""

    def test_fixtures_name_no_tenant_fact(self):
        facts = {n for p in OULIPOLY.products for n in p.names} | {n for m in OULIPOLY.marks for n in m.names}
        facts |= {p.name for p in OULIPOLY.identity_platforms} | {"oulipoly"}
        pattern = re.compile(r"(?<![\w-])(?:" + "|".join(sorted(map(re.escape, facts))) + r")(?![\w-])", re.IGNORECASE)
        offenders = [
            f"{path.name}: {m.group(0)}"
            for path in sorted(EXAMPLES.iterdir()) for m in pattern.finditer(path.read_text(encoding="utf-8"))
        ]
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
