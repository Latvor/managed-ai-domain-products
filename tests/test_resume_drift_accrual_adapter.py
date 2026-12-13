"""End-to-end tests: journey_resume_motif -> resume_drift_accrual_adapter -> accrual_ledger_bridge."""

from __future__ import annotations

import hashlib
import unittest

from managed_ai_domain_sdk.contracts import ObservationPin
from managed_ai_domain_sdk.contracts.motif_accrual import PASS, UNKNOWN, MotifQualificationGate

from bindings.accrual_ledger_bridge import (
    AccrualBridgeError,
    InMemoryAccrualStore,
    qualify_products_accrual,
    stream_key,
)
from bindings.resume_drift_accrual_adapter import (
    RESUME_FAMILY_ID,
    resume_report_to_accrual_record,
    submit_resume_drift_report,
)
import journey_resume_motif as motif

PROMISE = {
    "edition": "promise-ed-3",
    "markup_digest": "sha256:promise-v3",
    "claim_selector": "cta-resume",
}
RELEASE = {"build_id": "build-2026-12-13", "flag_edition": "flags-7", "role_edition": "roles-2"}
SLA = 600.0
GRACE = 120.0


def _pin(tag: str, version: int = 1) -> ObservationPin:
    pin = ObservationPin(
        namespace="repo-managed-ai-domain-products",
        key=f"records/{tag}",
        version=version,
        sha256=hashlib.sha256(tag.encode("utf-8")).hexdigest(),
    )
    pin.validate()
    return pin


def _opp(
    idx: int,
    selected: str,
    resolved: str | None,
    completed: list[str] | None = None,
    *,
    root: str | None = None,
    entry_at: float = 1000.0,
) -> dict:
    rec: dict = {
        "opportunity_id": f"opp-{idx}",
        "root_id": root or f"root-{idx}",
        "entry_at": entry_at,
        "selected_task": selected,
        "promise_exposure": {**PROMISE, "served_at": entry_at + 1.0},
        "session_handoff": {
            "pre_session": f"pre-{idx}",
            "post_session": f"post-{idx}",
            "journey_token_pre": f"jt-{idx}",
            "journey_token_post": f"jt-{idx}",
            "at": entry_at + 5.0,
        },
        "receipts": [
            {"task": task, "at": entry_at + 20.0, "durable": True}
            for task in (completed or [])
        ],
    }
    if resolved is not None:
        rec["return"] = {
            **RELEASE,
            "journey_token": f"jt-{idx}",
            "resolved_task": resolved,
        }
    return rec


def _cohort(opportunities: list[dict], *, cohort_id: str = "cohort-1", readback_at: float = 2000.0) -> dict:
    return {
        "format": motif.COHORT_FORMAT,
        "cohort_id": cohort_id,
        "promise": dict(PROMISE),
        "release": dict(RELEASE),
        "horizon": {"task_sla_seconds": SLA, "telemetry_grace_seconds": GRACE},
        "readback_at": readback_at,
        "opportunities": opportunities,
    }


class ResumeDriftAccrualAdapterTests(unittest.TestCase):
    def test_drifted_cohort_translates_and_appends_with_idempotent_replay(self) -> None:
        cohort = _cohort([
            _opp(1, "export-report", "invite-teammate", ["invite-teammate"]),
            _opp(2, "invite-teammate", "export-report", ["export-report"]),
            _opp(3, "connect-repo", "connect-repo", ["connect-repo"]),
        ])
        report = motif.detect_resume_drift(cohort)
        self.assertEqual(report["verdict"], motif.VERDICT_DRIFT)

        store = InMemoryAccrualStore()
        pin = _pin("resume-cohort-drifted")
        record, appended = submit_resume_drift_report(
            report, store=store, cohort_pin=pin, regime="prod_auth_return", window="w1"
        )
        self.assertTrue(appended)
        self.assertEqual(record.family_id, RESUME_FAMILY_ID)
        self.assertTrue(record.mature)
        self.assertEqual(record.roster_n, 3)
        self.assertEqual(record.independent_roots, 3)
        self.assertEqual(record.issued, 2)
        self.assertEqual(record.unknown, 0)
        self.assertEqual(record.ledger_cut, (pin,))

        again, appended_again = submit_resume_drift_report(
            report, store=store, cohort_pin=pin, regime="prod_auth_return", window="w1"
        )
        self.assertFalse(appended_again)
        self.assertEqual(again.digest(), record.digest())

    def test_clear_cohort_records_zero_issued_mature_edition(self) -> None:
        cohort = _cohort([
            _opp(1, "export-report", "export-report", ["export-report"]),
            _opp(2, "connect-repo", "connect-repo", ["connect-repo"]),
        ])
        report = motif.detect_resume_drift(cohort)
        self.assertEqual(report["verdict"], motif.VERDICT_CLEAR)
        record = resume_report_to_accrual_record(
            report, cohort_pin=_pin("resume-cohort-clear"), regime="prod_auth_return", window="w1"
        )
        self.assertTrue(record.mature)
        self.assertEqual(record.issued, 0)
        self.assertEqual(record.unknown, 0)
        self.assertEqual(record.roster_n, 2)

    def test_immature_cohort_records_fail_closed_then_chains_to_mature_edition(self) -> None:
        opportunities = [
            _opp(1, "export-report", "invite-teammate", ["invite-teammate"]),
            _opp(2, "connect-repo", "connect-repo", ["connect-repo"]),
        ]
        immature_report = motif.detect_resume_drift(_cohort(opportunities, readback_at=1200.0))
        self.assertEqual(immature_report["verdict"], motif.VERDICT_UNKNOWN)

        store = InMemoryAccrualStore()
        ed0, app0 = submit_resume_drift_report(
            immature_report,
            store=store,
            cohort_pin=_pin("cohort-immature", version=1),
            regime="prod_auth_return",
            window="w1",
            sequence=0,
        )
        self.assertTrue(app0)
        self.assertFalse(ed0.mature)
        self.assertEqual(ed0.issued, 0)
        self.assertEqual(ed0.unknown, 2)

        mature_report = motif.detect_resume_drift(_cohort(opportunities, readback_at=2000.0))
        self.assertEqual(mature_report["verdict"], motif.VERDICT_DRIFT)
        ed1, app1 = submit_resume_drift_report(
            mature_report,
            store=store,
            cohort_pin=_pin("cohort-mature", version=2),
            regime="prod_auth_return",
            window="w1",
            sequence=1,
            predecessor_digest=ed0.digest(),
            correction_reason="readback horizon matured for all eligible roots",
        )
        self.assertTrue(app1)
        self.assertTrue(ed1.mature)
        self.assertEqual(ed1.issued, 1)
        self.assertEqual(ed1.unknown, 0)
        self.assertEqual(store.head(stream_key(ed1)), ed1)

    def test_prior_excluded_visit_and_retries_preserve_independent_root_counts(self) -> None:
        unexposed = _opp(1, "export-report", "dashboard-home", root="root-a", entry_at=900.0)
        del unexposed["promise_exposure"]
        drifted = _opp(2, "export-report", "invite-teammate", ["invite-teammate"], root="root-a", entry_at=1000.0)
        retry = _opp(3, "export-report", "export-report", ["export-report"], root="root-a", entry_at=1050.0)
        opted_out = _opp(4, "connect-repo", "connect-repo", root="root-b", entry_at=1000.0)
        opted_out["eligibility"] = "opted_out"
        report = motif.detect_resume_drift(_cohort([unexposed, drifted, retry, opted_out], readback_at=3000.0))
        record = resume_report_to_accrual_record(
            report, cohort_pin=_pin("cohort-dedup"), regime="prod_auth_return", window="w1"
        )
        self.assertTrue(record.mature)
        self.assertEqual(record.independent_roots, 2)
        self.assertEqual(record.roster_n, 1)
        self.assertEqual(record.issued, 1)

    def test_two_mature_windows_qualify_products_domain(self) -> None:
        opps = [
            _opp(i, "export-report", "invite-teammate" if i <= 160 else "export-report")
            for i in range(1, 501)
        ]
        report = motif.detect_resume_drift(_cohort(opps, readback_at=3000.0))
        store = InMemoryAccrualStore()
        for idx, window in enumerate(("w1", "w2"), start=1):
            submit_resume_drift_report(
                report,
                store=store,
                cohort_pin=_pin(f"cohort-qual-{window}", version=idx),
                regime="prod_auth_return",
                window=window,
                null_n=300,
                null_false_calls=0,
            )
        gate = MotifQualificationGate(
            family_id=RESUME_FAMILY_ID,
            regime="prod_auth_return",
            claimed_domains=("products",),
            required_windows=("w1", "w2"),
        )
        result = qualify_products_accrual(gate, store)
        self.assertEqual(result.claim_status, PASS)
        self.assertEqual(result.qualified_domains, ("products",))

    def test_malformed_or_inconsistent_report_is_refused(self) -> None:
        pin = _pin("bad-report")
        with self.assertRaises(AccrualBridgeError):
            resume_report_to_accrual_record(
                {"format": "other/1", "verdict": "NO_DRIFT"},
                cohort_pin=pin,
                regime="prod_auth_return",
                window="w1",
            )
        cohort = _cohort([_opp(1, "export-report", "invite-teammate")])
        report = motif.detect_resume_drift(cohort)
        tampered = {**report, "occurrences": []}
        with self.assertRaisesRegex(AccrualBridgeError, "drifted_roots"):
            resume_report_to_accrual_record(
                tampered, cohort_pin=pin, regime="prod_auth_return", window="w1"
            )
        empty = motif.detect_resume_drift(_cohort([]))
        empty_rec = resume_report_to_accrual_record(
            empty, cohort_pin=pin, regime="prod_auth_return", window="w1"
        )
        self.assertFalse(empty_rec.mature)
        self.assertEqual(empty_rec.roster_n, 0)
        gate = MotifQualificationGate(
            family_id=RESUME_FAMILY_ID,
            regime="prod_auth_return",
            claimed_domains=("products",),
            required_windows=("w1",),
        )
        self.assertEqual(qualify_products_accrual(gate, [empty_rec]).claim_status, UNKNOWN)


if __name__ == "__main__":
    unittest.main()
