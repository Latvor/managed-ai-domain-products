"""Contract tests for the Products promise-vs-target resume drift motif (design v725348)."""

from __future__ import annotations

import contextlib
import copy
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

DOMAIN_ROOT = Path(__file__).resolve().parents[1]
if str(DOMAIN_ROOT) not in sys.path:
    sys.path.insert(0, str(DOMAIN_ROOT))

import journey_resume_motif as motif

SLA = 600.0
GRACE = 120.0
PROMISE = {
    "claim_selector": "[data-claim=resume-after-sign-in]",
    "markup_digest": "sha256:9f2c" + "0" * 60,
    "edition": "promise-ed-3",
}
RELEASE = {"build_id": "build-2026.12.04-r7", "flag_edition": "flags-41", "role_edition": "roles-12"}


def _opp(
    n: int,
    selected: str,
    resolved: str | None,
    completed: list[str] | None = None,
    *,
    entry_at: float = 1000.0,
    root: str | None = None,
) -> dict:
    """One fully pinned, joinable, mature opportunity: entry -> handoff -> return -> receipts."""
    token = f"jt-{n}"
    opp: dict = {
        "opportunity_id": f"opp-{n}",
        "root_id": root or f"root-{n}",
        "entry_at": entry_at,
        "eligibility": "eligible",
        "selected_task": selected,
        "promise_exposure": {**PROMISE, "served_at": entry_at + 1},
        "session_handoff": {
            "pre_session": f"anon-{n}",
            "post_session": f"user-{n}",
            "journey_token_pre": token,
            "journey_token_post": token,
            "at": entry_at + 5,
        },
        "receipts": [
            {"task": task, "at": entry_at + 60 + i, "durable": True, "receipt_id": f"rcpt-{n}-{i}"}
            for i, task in enumerate(completed if completed is not None else [])
        ],
    }
    if resolved is not None:
        opp["return"] = {"resolved_task": resolved, "journey_token": token, **RELEASE}
    return opp


def _cohort(opps: list[dict], *, readback_at: float = 1000.0 + SLA + GRACE + 10) -> dict:
    return {
        "format": motif.COHORT_FORMAT,
        "cohort_id": "cohort-resume-01",
        "promise": dict(PROMISE),
        "release": dict(RELEASE),
        "horizon": {"task_sla_seconds": SLA, "telemetry_grace_seconds": GRACE},
        "readback_at": readback_at,
        "opportunities": opps,
    }


def _healthy() -> dict:
    return _cohort(
        [
            _opp(1, "export-report", "export-report", ["export-report"]),
            _opp(2, "invite-teammate", "invite-teammate", ["invite-teammate"]),
            _opp(3, "connect-repo", "connect-repo", ["connect-repo"]),
        ]
    )


def _swapped_twin() -> dict:
    """Scalar-matched breaking twin: swap return targets (and what got completed) for 1 and 2."""
    return _cohort(
        [
            _opp(1, "export-report", "invite-teammate", ["invite-teammate"]),
            _opp(2, "invite-teammate", "export-report", ["export-report"]),
            _opp(3, "connect-repo", "connect-repo", ["connect-repo"]),
        ]
    )


def _stage_counts(cohort: dict) -> dict:
    """Lower-order dashboard marginals a scalar monitor would see."""
    opps = cohort["opportunities"]
    return {
        "entries": len(opps),
        "promise_exposures": sum(1 for o in opps if "promise_exposure" in o),
        "sign_ins": sum(1 for o in opps if o["session_handoff"].get("post_session")),
        "returns": sum(1 for o in opps if "return" in o),
        "selected_tasks": sorted(o["selected_task"] for o in opps),
        "resolved_tasks": sorted(o["return"]["resolved_task"] for o in opps if "return" in o),
        "completed_tasks": sorted(r["task"] for o in opps for r in o["receipts"]),
        "release_editions": sorted({o["return"]["build_id"] for o in opps if "return" in o}),
    }


class HealthyAndBreakingTwinTests(unittest.TestCase):
    def test_healthy_cohort_is_no_drift(self) -> None:
        rep = motif.detect_resume_drift(_healthy())
        self.assertEqual(rep["format"], motif.REPORT_FORMAT)
        self.assertEqual(rep["motif"], motif.MOTIF_ID)
        self.assertEqual(rep["design_source"]["version"], 725348)
        self.assertEqual(rep["verdict"], motif.VERDICT_CLEAR)
        self.assertIsNone(rep["claim_rung"])
        self.assertEqual(rep["occurrences"], [])
        self.assertEqual(rep["reopen"], [])
        self.assertFalse(rep["aggregate_masked"])
        self.assertEqual(rep["scalars"]["intended_completion_rate"], 1.0)

    def test_scalar_matched_twin_certifies_drift_and_predicts_exact_failed_tasks(self) -> None:
        healthy, twin = _healthy(), _swapped_twin()
        self.assertEqual(_stage_counts(healthy), _stage_counts(twin))
        h_rep = motif.detect_resume_drift(healthy)
        t_rep = motif.detect_resume_drift(twin)
        for key in ("sign_ins", "completed_any_task", "aggregate_completion_rate"):
            self.assertEqual(h_rep["scalars"][key], t_rep["scalars"][key], key)

        self.assertEqual(t_rep["verdict"], motif.VERDICT_DRIFT)
        self.assertEqual(t_rep["claim_rung"], motif.CLAIM_RUNG)
        self.assertTrue(t_rep["aggregate_masked"])
        self.assertEqual(t_rep["scalars"]["aggregate_completion_rate"], 1.0)
        self.assertAlmostEqual(t_rep["scalars"]["intended_completion_rate"], 1 / 3)
        self.assertEqual(t_rep["scalars"]["missed_intended_outcomes"], 2)
        self.assertEqual(
            [(o["root_id"], o["failed_task"], o["resolved_task"]) for o in t_rep["occurrences"]],
            [
                ("root-1", "export-report", "invite-teammate"),
                ("root-2", "invite-teammate", "export-report"),
            ],
        )
        occ = t_rep["occurrences"][0]
        self.assertGreaterEqual(len(occ["roles"]), 3)
        self.assertGreaterEqual(len(occ["relations"]), 2)
        self.assertFalse(occ["intended_completed"])
        self.assertEqual(occ["completed_tasks"], ["invite-teammate"])
        self.assertEqual(t_rep["denominators"]["drifted_roots"], 2)

    def test_restoring_selected_target_in_eligible_replay_clears_the_drift(self) -> None:
        twin = _swapped_twin()
        for opp in twin["opportunities"]:
            opp["return"]["resolved_task"] = opp["selected_task"]
            for receipt in opp["receipts"]:
                receipt["task"] = opp["selected_task"]
        rep = motif.detect_resume_drift(twin)
        self.assertEqual(rep["verdict"], motif.VERDICT_CLEAR)
        self.assertEqual(rep["scalars"]["completed_intended_task"], 3)

    def test_single_edge_mechanism_break_flips_the_conclusion(self) -> None:
        cohort = _healthy()
        cohort["opportunities"][2]["return"]["resolved_task"] = "dashboard-home"
        rep = motif.detect_resume_drift(cohort)
        self.assertEqual(rep["verdict"], motif.VERDICT_DRIFT)
        self.assertEqual([o["failed_task"] for o in rep["occurrences"]], ["connect-repo"])
        # Intended task still durably completed within the SLA (user navigated back manually):
        # the routing drift is real but this root is not a missed intended outcome.
        self.assertTrue(rep["occurrences"][0]["intended_completed"])
        self.assertFalse(rep["aggregate_masked"])

    def test_completion_on_another_task_is_not_intended_completion(self) -> None:
        cohort = _cohort([_opp(1, "export-report", "export-report", ["dashboard-home"])])
        rep = motif.detect_resume_drift(cohort)
        self.assertEqual(rep["verdict"], motif.VERDICT_CLEAR)
        self.assertEqual(rep["scalars"]["completed_any_task"], 1)
        self.assertEqual(rep["scalars"]["completed_intended_task"], 0)
        self.assertEqual(rep["roots"][0]["status"], motif.STATUS_RESUMED)


class FixedHorizonReadbackTests(unittest.TestCase):
    def test_receipt_after_sla_or_non_durable_does_not_count(self) -> None:
        late = _opp(1, "export-report", "export-report")
        late["receipts"] = [
            {"task": "export-report", "at": 1000.0 + SLA + 1, "durable": True},
            {"task": "export-report", "at": 1010.0, "durable": False},
            {"task": "export-report", "at": 999.0, "durable": True},
        ]
        rep = motif.detect_resume_drift(_cohort([late]))
        self.assertFalse(rep["roots"][0]["intended_completed"])
        self.assertEqual(rep["scalars"]["missed_intended_outcomes"], 1)

    def test_receipt_exactly_at_sla_counts(self) -> None:
        opp = _opp(1, "export-report", "export-report")
        opp["receipts"] = [{"task": "export-report", "at": 1000.0 + SLA, "durable": True}]
        rep = motif.detect_resume_drift(_cohort([opp]))
        self.assertTrue(rep["roots"][0]["intended_completed"])

    def test_immature_root_downgrades_drift_cohort_to_unknown(self) -> None:
        twin = _swapped_twin()
        twin["opportunities"][2]["entry_at"] = 1000.0 + 50
        rep = motif.detect_resume_drift(twin)
        self.assertEqual(rep["verdict"], motif.VERDICT_UNKNOWN)
        self.assertIsNone(rep["claim_rung"])
        self.assertFalse(rep["aggregate_masked"])
        self.assertEqual([r["status"] for r in rep["reopen"]], [motif.STATUS_IMMATURE])
        self.assertIn("SLA", rep["reopen"][0]["condition"])
        # Matured readback restores the certificate.
        twin["readback_at"] = 1050.0 + SLA + GRACE
        self.assertEqual(motif.detect_resume_drift(twin)["verdict"], motif.VERDICT_DRIFT)

    def test_readback_inside_grace_is_immature(self) -> None:
        cohort = _healthy()
        cohort["readback_at"] = 1000.0 + SLA + GRACE - 1
        rep = motif.detect_resume_drift(cohort)
        self.assertEqual(rep["verdict"], motif.VERDICT_UNKNOWN)
        self.assertEqual(rep["denominators"]["incomplete_roots"], 3)


class IncompleteCohortDowngradeTests(unittest.TestCase):
    def _assert_unknown(self, cohort: dict, status: str) -> dict:
        rep = motif.detect_resume_drift(cohort)
        self.assertEqual(rep["verdict"], motif.VERDICT_UNKNOWN)
        self.assertIn(status, [r["status"] for r in rep["reopen"]])
        self.assertTrue(all(r["condition"] for r in rep["reopen"]))
        return rep

    def test_unbridged_journey_token_is_unjoinable(self) -> None:
        twin = _swapped_twin()
        # Post-handoff session and return route still agree; only the bridge across sign-in breaks.
        twin["opportunities"][2]["session_handoff"]["journey_token_pre"] = "jt-other"
        rep = self._assert_unknown(twin, motif.STATUS_UNJOINABLE)
        self.assertIn("bridge", rep["reopen"][0]["reasons"][0])

    def test_missing_post_session_is_unjoinable(self) -> None:
        cohort = _healthy()
        del cohort["opportunities"][0]["session_handoff"]["post_session"]
        rep = self._assert_unknown(cohort, motif.STATUS_UNJOINABLE)
        self.assertEqual(rep["scalars"]["sign_ins"], 2)

    def test_return_not_joined_to_token_is_unjoinable(self) -> None:
        cohort = _swapped_twin()
        cohort["opportunities"][0]["return"]["journey_token"] = "jt-2"
        self._assert_unknown(cohort, motif.STATUS_UNJOINABLE)

    def test_missing_return_without_cancellation_is_unjoinable(self) -> None:
        cohort = _healthy()
        del cohort["opportunities"][1]["return"]
        self._assert_unknown(cohort, motif.STATUS_UNJOINABLE)

    def test_promise_markup_digest_mismatch_is_unpinned(self) -> None:
        cohort = _swapped_twin()
        cohort["opportunities"][0]["promise_exposure"]["markup_digest"] = "sha256:other"
        rep = self._assert_unknown(cohort, motif.STATUS_UNPINNED_PROMISE)
        self.assertIn("markup_digest", rep["reopen"][0]["reasons"][0])

    def test_promise_served_after_handoff_is_unpinned(self) -> None:
        cohort = _healthy()
        cohort["opportunities"][0]["promise_exposure"]["served_at"] = 1000.0 + 6
        self._assert_unknown(cohort, motif.STATUS_UNPINNED_PROMISE)

    def test_return_under_other_release_edition_is_mismatch(self) -> None:
        cohort = _swapped_twin()
        cohort["opportunities"][2]["return"]["flag_edition"] = "flags-42"
        self._assert_unknown(cohort, motif.STATUS_RELEASE_MISMATCH)

    def test_empty_eligible_denominator_is_unknown(self) -> None:
        ineligible = _opp(1, "export-report", "dashboard-home")
        ineligible["eligibility"] = "ineligible"
        opted = _opp(2, "export-report", "dashboard-home")
        opted["eligibility"] = "opted_out"
        rep = motif.detect_resume_drift(_cohort([ineligible, opted]))
        self.assertEqual(rep["verdict"], motif.VERDICT_UNKNOWN)
        self.assertEqual(rep["reopen"], [])
        self.assertEqual(
            rep["denominators"]["status_counts"],
            {motif.STATUS_INELIGIBLE: 1, motif.STATUS_OPTED_OUT: 1},
        )
        self.assertIsNone(rep["scalars"]["aggregate_completion_rate"])
        self.assertEqual(motif.detect_resume_drift(_cohort([]))["verdict"], motif.VERDICT_UNKNOWN)


class DistinctOutcomeTests(unittest.TestCase):
    def test_excluded_and_cancelled_roots_are_distinct_and_do_not_block_certificate(self) -> None:
        twin = _swapped_twin()
        unexposed = _opp(4, "export-report", "dashboard-home")
        del unexposed["promise_exposure"]
        opted = _opp(5, "export-report", "dashboard-home")
        opted["eligibility"] = "opted_out"
        cancelled = _opp(6, "connect-repo", None)
        cancelled["cancelled_at"] = 1000.0 + 3
        twin["opportunities"] += [unexposed, opted, cancelled]
        rep = motif.detect_resume_drift(twin)
        self.assertEqual(rep["verdict"], motif.VERDICT_DRIFT)
        counts = rep["denominators"]["status_counts"]
        self.assertEqual(counts[motif.STATUS_NOT_EXPOSED], 1)
        self.assertEqual(counts[motif.STATUS_OPTED_OUT], 1)
        self.assertEqual(counts[motif.STATUS_CANCELLED], 1)
        self.assertEqual(rep["denominators"]["eligible_roots"], 4)
        self.assertEqual(rep["denominators"]["applicable_roots"], 3)
        self.assertEqual(rep["denominators"]["explained_or_cancelled_roots"], 1)
        self.assertEqual(rep["denominators"]["drifted_roots"], 2)
        # Cancelled root must not inflate missed_intended_outcomes or completion denominators.
        self.assertEqual(rep["scalars"]["missed_intended_outcomes"], 2)
        self.assertEqual(rep["scalars"]["aggregate_completion_rate"], 1.0)
        self.assertEqual(rep["scalars"]["intended_completion_rate"], 1 / 3)

    def test_owner_verified_explanations_are_not_drift(self) -> None:
        for kind, status, extra in (
            ("user_switch", motif.STATUS_USER_SWITCH, {}),
            ("task_withdrawn", motif.STATUS_TASK_WITHDRAWN, {}),
            ("promise_revised", motif.STATUS_PROMISE_REVISED, {"edition": "promise-ed-4"}),
        ):
            with self.subTest(kind=kind):
                opp = _opp(1, "export-report", "invite-teammate", ["invite-teammate"])
                opp["explanation"] = {
                    "kind": kind,
                    "authority": "products-owner",
                    "evidence_digest": "sha256:abc",
                    **extra,
                }
                rep = motif.detect_resume_drift(_cohort([opp]))
                self.assertEqual(rep["verdict"], motif.VERDICT_CLEAR)
                self.assertEqual(rep["roots"][0]["status"], status)
                self.assertEqual(rep["denominators"]["applicable_roots"], 0)
                self.assertEqual(rep["denominators"]["explained_or_cancelled_roots"], 1)
                self.assertEqual(rep["scalars"]["missed_intended_outcomes"], 0)
                self.assertIsNone(rep["scalars"]["aggregate_completion_rate"])
                self.assertFalse(rep["aggregate_masked"])

    def test_unverified_explanation_forces_unknown_not_clear(self) -> None:
        for explanation in (
            {"kind": "user_switch"},
            {"kind": "user_switch", "authority": "products-owner"},
            {"kind": "rerouted", "authority": "x", "evidence_digest": "sha256:abc"},
            {"kind": "promise_revised", "authority": "x", "evidence_digest": "d", "edition": "promise-ed-3"},
            {"kind": "promise_revised", "authority": "x", "evidence_digest": "d"},
            {"kind": "promise_revised", "authority": "x", "evidence_digest": "d", "edition": "  "},
            "user said so",
        ):
            with self.subTest(explanation=explanation):
                opp = _opp(1, "export-report", "invite-teammate", ["invite-teammate"])
                opp["explanation"] = explanation
                rep = motif.detect_resume_drift(_cohort([opp]))
                self.assertEqual(rep["verdict"], motif.VERDICT_UNKNOWN)
                self.assertEqual(rep["reopen"][0]["status"], motif.STATUS_UNVERIFIED_EXPLANATION)


class IndependenceAndInvarianceTests(unittest.TestCase):
    def test_repeated_attempts_of_one_root_count_once_earliest_wins(self) -> None:
        first = _opp(1, "export-report", "invite-teammate", ["invite-teammate"], root="root-x")
        retry = _opp(2, "export-report", "export-report", ["export-report"], root="root-x")
        retry["entry_at"] = 1000.0 + 30
        retry["opportunity_id"] = "opp-0"  # sorts first by id; entry time must still win
        retry["receipts"] = []
        rep = motif.detect_resume_drift(_cohort([retry, first], readback_at=5000.0))
        self.assertEqual(rep["denominators"]["opportunities"], 2)
        self.assertEqual(rep["denominators"]["independent_roots"], 1)
        self.assertEqual(rep["verdict"], motif.VERDICT_DRIFT)
        self.assertEqual(rep["occurrences"][0]["opportunity_id"], "opp-1")

    def test_prior_excluded_visit_does_not_shadow_later_drifted_attempt(self) -> None:
        unexposed = _opp(1, "export-report", "dashboard-home", root="root-x")
        del unexposed["promise_exposure"]
        unexposed["entry_at"] = 900.0
        drifted = _opp(2, "export-report", "invite-teammate", ["invite-teammate"], root="root-x")
        drifted["entry_at"] = 1000.0
        healthy = _opp(3, "connect-repo", "connect-repo", ["connect-repo"], root="root-y")
        rep = motif.detect_resume_drift(_cohort([unexposed, drifted, healthy], readback_at=5000.0))
        self.assertEqual(rep["verdict"], motif.VERDICT_DRIFT)
        self.assertEqual(rep["denominators"]["eligible_roots"], 2)
        self.assertEqual(rep["denominators"]["drifted_roots"], 1)
        self.assertEqual(rep["occurrences"][0]["opportunity_id"], "opp-2")

    def test_reorder_preserves_report_except_digest(self) -> None:
        twin = _swapped_twin()
        shuffled = copy.deepcopy(twin)
        shuffled["opportunities"].reverse()
        a, b = motif.detect_resume_drift(twin), motif.detect_resume_drift(shuffled)
        a.pop("cohort_digest")
        b.pop("cohort_digest")
        self.assertEqual(a, b)

    def test_renaming_preserves_exact_sites_after_inverse_mapping(self) -> None:
        rename = {"export-report": "t-17", "invite-teammate": "t-03", "connect-repo": "t-99"}
        roots = {"root-1": "r-zz", "root-2": "r-aa", "root-3": "r-mm"}
        renamed = _swapped_twin()
        for opp in renamed["opportunities"]:
            opp["root_id"] = roots[opp["root_id"]]
            opp["selected_task"] = rename[opp["selected_task"]]
            opp["return"]["resolved_task"] = rename[opp["return"]["resolved_task"]]
            for receipt in opp["receipts"]:
                receipt["task"] = rename[receipt["task"]]
        inv_task = {v: k for k, v in rename.items()}
        inv_root = {v: k for k, v in roots.items()}
        base = motif.detect_resume_drift(_swapped_twin())
        rep = motif.detect_resume_drift(renamed)
        self.assertEqual(rep["verdict"], base["verdict"])
        self.assertEqual(rep["scalars"], base["scalars"])
        sites = sorted(
            (inv_root[o["root_id"]], inv_task[o["failed_task"]], inv_task[o["resolved_task"]])
            for o in rep["occurrences"]
        )
        self.assertEqual(
            sites,
            [(o["root_id"], o["failed_task"], o["resolved_task"]) for o in base["occurrences"]],
        )


class InputValidationAndCliTests(unittest.TestCase):
    def test_malformed_cohorts_raise(self) -> None:
        bad_cases = []
        for mutate in (
            lambda c: c.update(format="products-resume-cohort/0"),
            lambda c: c["promise"].pop("markup_digest"),
            lambda c: c["release"].update(build_id=""),
            lambda c: c["horizon"].update(task_sla_seconds=0),
            lambda c: c.update(readback_at=True),
            lambda c: c.update(opportunities="nope"),
            lambda c: c["opportunities"][0].pop("root_id"),
            lambda c: c["opportunities"][1].update(opportunity_id="opp-1"),
        ):
            cohort = _healthy()
            mutate(cohort)
            bad_cases.append(cohort)
        for cohort in bad_cases:
            with self.assertRaises(motif.CohortError):
                motif.detect_resume_drift(cohort)

    def test_cli_exit_codes_follow_verdict(self) -> None:
        unknown = _healthy()
        unknown["readback_at"] = 0.0
        with tempfile.TemporaryDirectory() as tmp:
            for cohort, expected in (
                (_healthy(), 0),
                (_swapped_twin(), 1),
                (unknown, 2),
            ):
                path = Path(tmp) / "cohort.json"
                path.write_text(json.dumps(cohort), encoding="utf-8")
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    code = motif.main([str(path)])
                self.assertEqual(code, expected)
                self.assertEqual(json.loads(out.getvalue())["format"], motif.REPORT_FORMAT)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(motif.main([]), 64)
                self.assertEqual(motif.main([str(Path(tmp) / "missing.json")]), 65)
                bad_utf8 = Path(tmp) / "bad_utf8.json"
                bad_utf8.write_bytes(b"\xff\xfe")
                self.assertEqual(motif.main([str(bad_utf8)]), 65)
                overflow = _healthy()
                overflow["readback_at"] = 10**400
                with self.assertRaises(motif.CohortError):
                    motif.detect_resume_drift(overflow)
                overflow_path = Path(tmp) / "overflow.json"
                overflow_path.write_text('{"readback_at": ' + "9" * 400 + '}', encoding="utf-8")
                self.assertEqual(motif.main([str(overflow_path)]), 65)


if __name__ == "__main__":
    unittest.main()
