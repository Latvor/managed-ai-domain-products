"""Exercise the shared replay contract with invented evidence and negative controls."""

import json
import os
import subprocess
import sys
import unittest
from dataclasses import FrozenInstanceError, replace
from pathlib import Path

from verification_replay import (
    CaseVerdict,
    ControlResult,
    Diagnostic,
    ObservedValue,
    OutcomeCounts,
    PredictionResult,
    ReceiverEdition,
    Result,
    Stages,
    StratumCounts,
    TrialObservation,
    Viewport,
    assert_binding,
    assert_correct_times,
    assert_device,
    assert_outcomes,
    assert_replay,
    assert_result,
    assert_strata,
    bind_trial,
    canonical_bytes,
    classify_result,
    correct_times,
    merge_trials,
    strata_diagnostics,
    summarize_outcomes,
    summarize_strata,
)


CRITERION = "a" * 64
ANSWER_KEY = "b" * 64
EDITION = ReceiverEdition("edition-sample", 2, "c" * 64, "d" * 40)
DESKTOP = Viewport("desktop", 1280, 720)
PHONE = Viewport("phone", 390, 844)
CONTROL = ControlResult("m1", "panel opens", "fail", "fail")


def prediction(*, prediction_id="example", edition=EDITION, key=ANSWER_KEY):
    return {"id": prediction_id, "content": {
        "criterion_sha256": CRITERION,
        "source_edition": {"id": edition.id, "revision": edition.revision,
                           "body_sha256": edition.body_sha256, "kv_version": 17},
        "answer_key_sha256": key,
    }}


def trial(**changes):
    baseline = dict(
        trial_id="trial-1", prediction_id="example", criterion_sha256=CRITERION,
        receiver_edition=EDITION, fixture_role="expected", mutation_id=None,
        viewport=DESKTOP, input_device="pointer", device_evidence="actual_device",
        focal_target_id="panel", observed_action_id="open", stages=Stages(True, True, True, True),
        elapsed_ms=90, censored=False, censor_reason=None, answer_key_sha256=ANSWER_KEY,
        answer_correct=True, verdict="pass", observed_values={"latency": ObservedValue(90, "ms", "timer")},
    )
    return TrialObservation(**(baseline | changes))


def report(trials=(), **changes):
    baseline = dict(
        prediction_id="example", criterion_sha256=CRITERION, receiver_edition=EDITION,
        expected_fixture_verdict="pass", controls=(CONTROL,), observed_values={},
        strata=summarize_strata(trials), result="supported", declared_strata=("desktop|pointer",),
        outcome_counts=summarize_outcomes(trials), human_verdict="pass", device_verdict="pass",
        diagnostics=(),
    )
    return PredictionResult(**(baseline | changes))


def invented_fixture():
    """Feed collections ordered by the interpreter's string hashes into the wire writer."""
    results = []
    for prediction_id in {"oak", "birch", "maple", "cedar"}:
        trials = tuple(trial(trial_id=key, prediction_id=prediction_id, viewport=viewport,
                             input_device=device)
                       for key, viewport, device in (("desk", DESKTOP, "pointer"), ("phone", PHONE, "touch")))
        strata = summarize_strata(trials)
        results.append(report(
            trials, prediction_id=prediction_id,
            declared_strata={"phone|touch", "desktop|pointer"},
            strata={key: strata[key] for key in {"phone|touch", "desktop|pointer"}},
            controls=[replace(CONTROL, mutation_id=name) for name in {"swap", "hide", "delay"}],
            observed_values={key: ObservedValue("café", None, "event_log") for key in {"label", "action"}},
            diagnostics=[Diagnostic("fixture", name, None, "measured") for name in {"label", "action"}],
        ))
    return results


class VerificationReplayTests(unittest.TestCase):
    def test_censor_correct_times_exclude_wrong_fast_and_missing_answers(self):
        trials = (
            trial(),
            trial(trial_id="wrong", elapsed_ms=4, answer_correct=False, censored=True,
                  censor_reason="wrong_answer", verdict="fail"),
            trial(trial_id="missing", elapsed_ms=8, answer_correct=None, censored=True,
                  censor_reason="missing_answer"),
            trial(trial_id="horizon", elapsed_ms=10, answer_correct=None, censored=True,
                  censor_reason="horizon"),
            trial(trial_id="no-time", elapsed_ms=None),
        )
        self.assertEqual(correct_times(trials), (90,))
        assert_correct_times(trials, [90])
        with self.assertRaisesRegex(AssertionError, "INV-1-censor"):
            assert_correct_times(trials, [90, 4])

    def test_dw3_unkeyed_trial_needs_no_censoring(self):
        unkeyed = trial(answer_key_sha256=None, answer_correct=None, censored=False, censor_reason=None)
        self.assertFalse(unkeyed.censored)
        assert_correct_times((unkeyed,), (90,))
        horizon = replace(unkeyed, censored=True, censor_reason="horizon")
        assert_correct_times((horizon,), ())

    def test_censor_rejects_inconsistent_flags_and_answer_status(self):
        for changes in (
            {"censored": True},
            {"censor_reason": "horizon"},
            {"answer_correct": False, "censored": True, "censor_reason": "horizon"},
            {"answer_correct": None},
            {"answer_key_sha256": None},
            {"answer_key_sha256": None, "answer_correct": None, "censored": True,
             "censor_reason": "missing_answer"},
        ):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, "INV-1-censor"):
                trial(**changes)

    def test_strata_preserve_viewport_input_pair_and_tallies(self):
        trials = (
            trial(),
            trial(trial_id="phone", viewport=PHONE, input_device="touch", verdict="fail",
                  answer_correct=False, censored=True, censor_reason="wrong_answer"),
            trial(trial_id="keyboard", input_device="keyboard", verdict="scoped"),
        )
        result = report(trials, declared_strata=("phone|touch", "desktop|keyboard", "desktop|pointer"))
        self.assertEqual(dict(result.strata), {
            "desktop|keyboard": StratumCounts(1, 0, 0, 0),
            "desktop|pointer": StratumCounts(1, 1, 0, 0),
            "phone|touch": StratumCounts(1, 0, 1, 1),
        })
        assert_strata(result, trials)
        with self.assertRaisesRegex(AssertionError, r"strata\.phone\|touch"):
            assert_strata(replace(result, strata={"desktop|pointer": result.strata["desktop|pointer"],
                                                  "desktop|keyboard": result.strata["desktop|keyboard"]}), trials)

    def test_dw5_missing_phone_stratum_forces_inconclusive_and_diagnostic(self):
        trials = tuple(trial(trial_id=f"desktop-{index}") for index in range(3))
        declared = ("desktop|pointer", "phone|touch")
        strata = {"desktop|pointer": StratumCounts(3, 3, 0, 0)}
        for summaries in (strata, strata | {"phone|touch": StratumCounts(0, 0, 0, 0)}):
            with self.subTest(summaries=summaries):
                result = report(trials, declared_strata=declared, strata=summaries, result="inconclusive",
                                diagnostics=strata_diagnostics(declared, summaries))
                self.assertIs(classify_result(CaseVerdict.PASS, (CONTROL,), declared, summaries),
                              Result.INCONCLUSIVE)
                self.assertEqual([(row.invariant, row.field) for row in result.diagnostics],
                                 [("INV-2-strata", "strata.phone|touch")])
                assert_strata(result, trials)
                assert_result(result)
                for invalid in (replace(result, result="supported"), replace(result, diagnostics=())):
                    with self.assertRaisesRegex(AssertionError, r"strata\.phone\|touch"):
                        assert_strata(invalid, trials)

    def test_outcomes_keep_six_distinct_verdicts_and_preserve_failed_cells(self):
        trials = tuple(trial(trial_id=verdict.value, verdict=verdict) for verdict in CaseVerdict)
        result = report(trials)
        self.assertEqual(result.outcome_counts, OutcomeCounts(1, 1, 1, 1, 1, 1))
        assert_outcomes(result, trials)
        for protected in (CaseVerdict.UNREAD, CaseVerdict.FAIL):
            with self.subTest(protected=protected):
                smoke = trial(trial_id=protected.value)
                self.assertEqual(merge_trials((*trials, smoke)), trials)
                assert_outcomes(result, (*trials, smoke))
                incorrectly_merged = tuple(cell for cell in trials if cell.trial_id != protected.value) + (smoke,)
                with self.assertRaisesRegex(AssertionError, "INV-3-outcomes"):
                    assert_outcomes(report(incorrectly_merged), (*trials, smoke))
        with self.assertRaisesRegex(AssertionError, "INV-3-outcomes"):
            assert_outcomes(replace(result, outcome_counts=OutcomeCounts(2, 1, 1, 1, 1, 1)), trials)

    def test_device_verdict_is_independent_and_requires_actual_evidence(self):
        observed = trial()
        result = report((observed,), human_verdict="fail", device_verdict="pass")
        assert_device(result, (observed,))
        for provenance in ("simulated", "unverified"):
            with self.subTest(provenance=provenance):
                non_actual = replace(observed, trial_id="other", device_evidence=provenance)
                with self.assertRaisesRegex(AssertionError, "INV-4-device"):
                    assert_device(result, (observed, non_actual))
                withheld = replace(result, device_verdict="withheld")
                self.assertIs(withheld.human_verdict, CaseVerdict.FAIL)
                assert_device(withheld, (observed, non_actual))

    def test_binding_accepts_edition_identity_and_optional_commit(self):
        for edition in (EDITION, replace(EDITION, commit="e" * 40), replace(EDITION, commit=None),
                        replace(EDITION, body_sha256=None)):
            with self.subTest(edition=edition):
                pin = prediction(edition=edition)
                observed = trial(receiver_edition=edition)
                self.assertEqual(bind_trial(observed, pin), (observed, ()))
                assert_binding(report((observed,), receiver_edition=edition), (observed,), pin)
        pin = prediction()
        del pin["content"]["answer_key_sha256"]
        observed = trial(answer_key_sha256=None, answer_correct=None)
        self.assertEqual(bind_trial(observed, pin), (observed, ()))

    def test_binding_withholds_mismatches_and_names_the_fields(self):
        cases = (
            ("prediction_id", trial(prediction_id="different"), prediction()),
            ("receiver_edition", trial(receiver_edition=replace(EDITION, id="different")), prediction()),
            ("receiver_edition", trial(receiver_edition=replace(EDITION, revision=1)), prediction()),
            ("receiver_edition", trial(receiver_edition=replace(EDITION, body_sha256="e" * 64)), prediction()),
            ("receiver_edition", trial(receiver_edition=ReceiverEdition(EDITION.id, EDITION.revision, None, None)),
             prediction(edition=replace(EDITION, body_sha256=None))),
            ("criterion_sha256", trial(criterion_sha256="e" * 64), prediction()),
            ("answer_key_sha256", trial(answer_key_sha256="e" * 64), prediction()),
            ("answer_key_sha256", trial(answer_key_sha256=None, answer_correct=None), prediction()),
        )
        for field, observed, pin in cases:
            with self.subTest(field=field, observed=observed):
                bound, diagnostics = bind_trial(observed, pin)
                self.assertIs(bound.verdict, CaseVerdict.WITHHELD)
                self.assertEqual([(row.invariant, row.field) for row in diagnostics],
                                 [("INV-5-binding", field)])
                self.assertEqual(summarize_outcomes((bound,)), OutcomeCounts(0, 0, 0, 0, 0, 1))
                summary_edition = EDITION if pin["content"]["source_edition"]["body_sha256"] else replace(
                    EDITION, body_sha256=None,
                )
                result = report((bound,), receiver_edition=summary_edition, diagnostics=diagnostics)
                assert_binding(result, (bound,), pin)
                for invalid, evidence in ((result, observed), (replace(result, diagnostics=()), bound)):
                    with self.assertRaisesRegex(AssertionError, field):
                        assert_binding(invalid, (evidence,), pin)
        with self.assertRaisesRegex(AssertionError, "report mismatch on receiver_edition"):
            assert_binding(report(receiver_edition=replace(EDITION, revision=0)), (), prediction())

    def test_discriminating_controls_support_or_falsify_expected_fixture(self):
        result = report((trial(),), controls=(CONTROL, replace(
            CONTROL, mutation_id="m2", expected_verdict="withheld", verdict="withheld",
        )))
        assert_result(result)
        assert_result(replace(result, expected_fixture_verdict="fail", result="falsified"))
        for verdict in ("unread", "skipped", "scoped", "withheld"):
            with self.subTest(verdict=verdict):
                assert_result(replace(result, expected_fixture_verdict=verdict, result="inconclusive"))

    def test_control_that_passes_fails_the_replay_assertion(self):
        result = report((trial(),), controls=(replace(CONTROL, verdict="pass"),), result="inconclusive")
        with self.assertRaisesRegex(AssertionError, "m1 passed panel opens"):
            assert_result(result)

    def test_dw1_empty_controls_are_inconclusive(self):
        result = report((trial(),))
        self.assertIs(classify_result(CaseVerdict.PASS, (), result.declared_strata, result.strata),
                      Result.INCONCLUSIVE)
        with self.assertRaisesRegex(ValueError, "at least one negative control"):
            replace(result, controls=())

    def test_dw2_unexpected_withheld_control_is_inconclusive(self):
        control = replace(CONTROL, mutation_id="m-swap-edition", verdict="withheld")
        result = report((trial(),), controls=(control,), result="inconclusive")
        self.assertIs(classify_result(CaseVerdict.PASS, (control,), result.declared_strata, result.strata),
                      Result.INCONCLUSIVE)
        assert_result(result)
        with self.assertRaisesRegex(AssertionError, "expected inconclusive, observed supported"):
            assert_result(replace(result, result="supported"))

    def test_canonical_wire_shape_and_bytes(self):
        data = canonical_bytes(invented_fixture())
        decoded = json.loads(data)
        self.assertEqual(data, json.dumps(decoded, sort_keys=True, separators=(",", ":"),
                                          ensure_ascii=True, allow_nan=False).encode("ascii"))
        self.assertIn(b"caf\\u00e9", data)
        self.assertEqual([row["prediction_id"] for row in decoded], ["birch", "cedar", "maple", "oak"])
        row = decoded[0]
        self.assertEqual(set(row), {
            "prediction_id", "criterion_sha256", "receiver_edition", "expected_fixture_verdict",
            "controls", "observed_values", "strata", "result", "declared_strata", "outcome_counts",
            "human_verdict", "device_verdict", "diagnostics",
        })
        self.assertEqual(row["receiver_edition"], {"id": EDITION.id, "revision": EDITION.revision,
                                                   "body_sha256": EDITION.body_sha256, "commit": EDITION.commit})
        self.assertEqual(row["controls"], [
            {"mutation_id": name, "applicable_assertion": "panel opens", "expected_verdict": "fail",
             "verdict": "fail"} for name in ("delay", "hide", "swap")
        ])
        self.assertEqual(row["diagnostics"], [
            {"invariant": "fixture", "field": name, "expected": None, "observed": "measured"}
            for name in ("action", "label")
        ])
        self.assertEqual(row["observed_values"]["label"], {"value": "café", "unit": None, "source": "event_log"})
        self.assertEqual(row["declared_strata"], ["desktop|pointer", "phone|touch"])
        self.assertEqual(row["strata"]["desktop|pointer"], {"trials": 1, "pass": 1, "fail": 0, "censored": 0})
        self.assertEqual(row["outcome_counts"], {"pass": 2, "fail": 0, "unread": 0, "skipped": 0,
                                                "scoped": 0, "withheld": 0})
        observed = json.loads(canonical_bytes(trial()))
        self.assertEqual(set(observed), {
            "trial_id", "prediction_id", "criterion_sha256", "receiver_edition", "fixture_role",
            "mutation_id", "viewport", "input_device", "device_evidence", "focal_target_id",
            "observed_action_id", "stages", "elapsed_ms", "censored", "censor_reason", "answer_key_sha256",
            "answer_correct", "verdict", "observed_values",
        })
        self.assertEqual(observed["viewport"], {"class": "desktop", "width_css_px": 1280, "height_css_px": 720})
        self.assertEqual(observed["stages"], {"noticed": True, "located": True, "acted": True, "changed": True})

    def test_canonical_bytes_match_in_fresh_hash_seed_processes(self):
        command = [sys.executable, str(Path(__file__).resolve()), "--emit-fixture"]
        options = {"creationflags": 0x08000000} if os.name == "nt" else {}
        seed_zero, seed_one = (
            subprocess.check_output(command, env=os.environ | {"PYTHONHASHSEED": seed}, timeout=15, **options)
            for seed in ("0", "1")
        )
        self.assertEqual(seed_zero, seed_one)
        self.assertEqual(seed_zero, canonical_bytes(invented_fixture()))

    def test_wire_serializer_rejects_floats_even_in_invalid_observed_values(self):
        for value in (3.5, float("nan"), float("inf")):
            with self.subTest(value=value):
                with self.assertRaisesRegex(TypeError, "observed value"):
                    ObservedValue(value, "ms", "timer")
                corrupted = ObservedValue(3, "ms", "timer")
                object.__setattr__(corrupted, "value", value)
                with self.assertRaisesRegex(TypeError, "unsupported replay wire value: float"):
                    canonical_bytes([report((trial(),), observed_values={"time": corrupted})])

    def test_ladder_accepts_true_prefix_and_dw4_rejects_skipped_stage(self):
        self.assertIs(trial(stages=Stages(True, True, False, None)).stages.located, True)
        with self.assertRaisesRegex(ValueError, "INV-8-ladder: acted"):
            Stages(True, False, True, None)
        with self.assertRaisesRegex(ValueError, "INV-8-ladder: changed"):
            Stages(True, None, False, True)

    def test_fixture_roles_require_mutation_id_only_for_negative_controls(self):
        self.assertIsNone(trial().mutation_id)
        self.assertEqual(trial(fixture_role="negative_control", mutation_id="m1").mutation_id, "m1")
        for changes in ({"mutation_id": "m1"}, {"fixture_role": "negative_control"}):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, "INV-9-fixture-role"):
                trial(**changes)

    def test_closed_enums_and_hex_digests(self):
        self.assertEqual({item.value for item in CaseVerdict}, {"pass", "fail", "unread", "skipped", "scoped", "withheld"})
        self.assertIs(trial().verdict, CaseVerdict.PASS)
        for literal in (None, True, 5, "text"):
            with self.subTest(literal=literal):
                self.assertEqual(json.loads(canonical_bytes(ObservedValue(literal, None, "device_log")))["value"], literal)
        for invalid in (
            lambda: trial(verdict="Pass"),
            lambda: trial(viewport=Viewport("tablet", 500, 500)),
            lambda: trial(fixture_role="control"),
            lambda: trial(input_device="mouse"),
            lambda: trial(device_evidence="unknown"),
            lambda: trial(censor_reason="timeout"),
            lambda: ObservedValue("5", None, "rendered_text"),
            lambda: replace(CONTROL, expected_verdict="pass"),
            lambda: report(result="unknown"),
            lambda: report(declared_strata=("tablet|touch",)),
            lambda: report(strata={"phone|mouse": StratumCounts(1, 1, 0, 0)}),
            lambda: trial(criterion_sha256=CRITERION.upper()),
            lambda: trial(answer_key_sha256=ANSWER_KEY.upper()),
            lambda: replace(EDITION, body_sha256=EDITION.body_sha256 + "\n"),
            lambda: replace(EDITION, commit=EDITION.commit.upper()),
            lambda: replace(EDITION, commit="e" * 39),
            lambda: report(criterion_sha256="a" * 63),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                invalid()

    def test_constructors_reject_unknown_fields_and_snapshot_collections(self):
        for invalid in (
            lambda: trial(extra=None), lambda: report(extra=None),
            lambda: ObservedValue(1, None, "timer", extra=None),
            lambda: Viewport("desktop", 1280, 720, extra=None),
            lambda: Stages(True, False, None, None, extra=None),
            lambda: trial(observed_values={"bad": {"value": 1, "unit": None, "source": "timer", "extra": None}}),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(TypeError):
                invalid()
        values = {"latency": ObservedValue(90, "ms", "timer")}
        controls = [CONTROL]
        observed = trial(observed_values=values)
        summary = report((observed,), observed_values=values, controls=controls)
        values.clear()
        controls.clear()
        self.assertIn("latency", observed.observed_values)
        self.assertIn("latency", summary.observed_values)
        self.assertEqual(summary.controls, (CONTROL,))
        with self.assertRaises(TypeError):
            summary.observed_values["new"] = ObservedValue(1, None, "event_log")
        with self.assertRaises(FrozenInstanceError):
            observed.verdict = CaseVerdict.FAIL
        with self.assertRaises(FrozenInstanceError):
            summary.result = Result.FALSIFIED

    def test_complete_replay_audit_uses_bound_evidence(self):
        pin = prediction()
        expected = trial()
        control, diagnostics = bind_trial(trial(
            trial_id="trial-2", fixture_role="negative_control", mutation_id="swap-edition",
            receiver_edition=replace(EDITION, revision=1),
        ), pin)
        result = report((expected, control), diagnostics=diagnostics, controls=(ControlResult(
            "swap-edition", "edition matches", "withheld", control.verdict,
        ),))
        assert_replay(result, iter((expected, control)), pin)
        with self.assertRaisesRegex(AssertionError, "prediction_id"):
            assert_replay(result, (expected, replace(control, prediction_id="different")), pin)


if __name__ == "__main__":
    if sys.argv[1:] == ["--emit-fixture"]:
        sys.stdout.buffer.write(canonical_bytes(invented_fixture()))
    else:
        unittest.main()
