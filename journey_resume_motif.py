#!/usr/bin/env python3
"""Promise-vs-target resume drift motif detector for Products sign-in journeys.

Study design ``study/cross-domain-higher-order-motifs-and-data-accrual-20261204/design``
(``v725348``) names this Products motif: a surface promises to resume the task a user
selected (task A) after sign-in, the identity handoff replaces the session, and the
return route resolves to a default task B. Sign-in counts and aggregate task completions
can match a healthy flow even though the promised task never resumes.

This module certifies that motif from one frozen cohort (one promise edition, one
release, one role/flag edition). For every eligible entry-to-task opportunity it joins

    served promise (claim selector + markup digest + edition, exposed before handoff)
      -> selected task (entry edge)
      -> session handoff (pre/post session bridged by one scoped journey token)
      -> return route (resolved task under the pinned release, role and flag editions)
      -> durable intended-task completion read back at a fixed horizon

and reports a ``RESUME_DRIFT`` occurrence only when every relation reopens and the
resolved target differs from the selected task without an owner-verified explanation
(authorized user switch, withdrawn task, versioned promise change). A completion on any
other task is an intermediate event, never an intended-task completion.

The cohort verdict is ``UNKNOWN`` (with per-root reopening conditions) whenever any
eligible root cannot be joined, is not pinned to the cohort's promise or release,
carries an unverified explanation, or has not reached the readback horizon. Empty
denominators are also ``UNKNOWN``. A certified verdict is a structural occurrence only;
it makes no predictive or causal claim.
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

COHORT_FORMAT = "products-resume-cohort/1"
REPORT_FORMAT = "products-journey-resume-motif/1"
MOTIF_ID = "products.promise-resume-target-drift"
DESIGN_SOURCE: dict[str, Any] = {
    "namespace": "oulipoly-research-studies",
    "key": "study/cross-domain-higher-order-motifs-and-data-accrual-20261204/design",
    "version": 725348,
}
CLAIM_RUNG = "structural_occurrence"

VERDICT_DRIFT = "RESUME_DRIFT"
VERDICT_CLEAR = "NO_DRIFT"
VERDICT_UNKNOWN = "UNKNOWN"

# Per-root statuses. Determinate statuses enter the eligible denominator; excluded
# statuses never do; incomplete statuses force the cohort verdict to UNKNOWN.
STATUS_DRIFTED = "drifted"
STATUS_RESUMED = "resumed"
STATUS_CANCELLED = "cancelled"
STATUS_USER_SWITCH = "authorized_user_switch"
STATUS_TASK_WITHDRAWN = "task_withdrawn"
STATUS_PROMISE_REVISED = "promise_revised"
STATUS_INELIGIBLE = "ineligible"
STATUS_OPTED_OUT = "opted_out"
STATUS_NOT_EXPOSED = "not_exposed"
STATUS_UNJOINABLE = "unjoinable"
STATUS_UNPINNED_PROMISE = "unpinned_promise"
STATUS_RELEASE_MISMATCH = "release_mismatch"
STATUS_UNVERIFIED_EXPLANATION = "unverified_explanation"
STATUS_IMMATURE = "immature"

DETERMINATE_STATUSES: frozenset[str] = frozenset(
    {
        STATUS_DRIFTED,
        STATUS_RESUMED,
        STATUS_CANCELLED,
        STATUS_USER_SWITCH,
        STATUS_TASK_WITHDRAWN,
        STATUS_PROMISE_REVISED,
    }
)
PROMISE_OUTCOME_STATUSES: frozenset[str] = frozenset({STATUS_DRIFTED, STATUS_RESUMED})
EXCLUDED_STATUSES: frozenset[str] = frozenset(
    {STATUS_INELIGIBLE, STATUS_OPTED_OUT, STATUS_NOT_EXPOSED}
)
INCOMPLETE_STATUSES: frozenset[str] = frozenset(
    {
        STATUS_UNJOINABLE,
        STATUS_UNPINNED_PROMISE,
        STATUS_RELEASE_MISMATCH,
        STATUS_UNVERIFIED_EXPLANATION,
        STATUS_IMMATURE,
    }
)

EXPLANATION_STATUS: dict[str, str] = {
    "user_switch": STATUS_USER_SWITCH,
    "task_withdrawn": STATUS_TASK_WITHDRAWN,
    "promise_revised": STATUS_PROMISE_REVISED,
}

PROMISE_PIN_FIELDS: tuple[str, ...] = ("claim_selector", "markup_digest", "edition")
RELEASE_PIN_FIELDS: tuple[str, ...] = ("build_id", "flag_edition", "role_edition")

REOPEN_CONDITIONS: dict[str, str] = {
    STATUS_UNJOINABLE: (
        "recover the scoped journey token on both sides of the identity handoff, the "
        "pre/post session link and the return route's resolved task"
    ),
    STATUS_UNPINNED_PROMISE: (
        "reopen the served promise bytes: claim selector, markup digest and edition must "
        "match the cohort pin and be exposed no later than the handoff"
    ),
    STATUS_RELEASE_MISMATCH: (
        "move the root to the cohort of the release/flag/role edition it actually returned "
        "under, or reopen the return capture under the pinned edition"
    ),
    STATUS_UNVERIFIED_EXPLANATION: (
        "attach the owner authority and evidence digest for the claimed switch, withdrawal "
        "or versioned promise change"
    ),
    STATUS_IMMATURE: (
        "read back durable task receipts after entry + task SLA + telemetry grace"
    ),
}


class CohortError(ValueError):
    """The cohort document is malformed; no verdict can be produced."""


def _require_mapping(value: Any, where: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise CohortError(f"{where} must be an object")
    return value


def _require_text(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CohortError(f"{where} must be a non-empty string")
    return value


def _require_time(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CohortError(f"{where} must be a number of seconds")
    try:
        numeric = float(value)
    except OverflowError as exc:
        raise CohortError(f"{where} overflows float range") from exc
    if numeric != numeric or numeric in (float("inf"), float("-inf")):
        raise CohortError(f"{where} must be finite")
    return numeric


def _optional_text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _optional_time(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        numeric = float(value)
    except OverflowError:
        return None
    if numeric != numeric or numeric in (float("inf"), float("-inf")):
        return None
    return numeric


def _canonical_digest(doc: Any) -> str:
    raw = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _parse_pins(raw: Any, fields: Sequence[str], where: str) -> dict[str, str]:
    mapping = _require_mapping(raw, where)
    return {field: _require_text(mapping.get(field), f"{where}.{field}") for field in fields}


def _parse_horizon(raw: Any) -> dict[str, float]:
    mapping = _require_mapping(raw, "horizon")
    sla = _require_time(mapping.get("task_sla_seconds"), "horizon.task_sla_seconds")
    grace = _require_time(
        mapping.get("telemetry_grace_seconds"), "horizon.telemetry_grace_seconds"
    )
    if sla <= 0 or grace < 0:
        raise CohortError("horizon needs a positive task SLA and a non-negative grace")
    return {"task_sla_seconds": sla, "telemetry_grace_seconds": grace}


def _intended_completion(
    receipts: Sequence[Any], task: str, entry_at: float, sla: float
) -> tuple[bool, float | None, list[str]]:
    """Durable receipts on the selected task within the SLA; plus all durably completed tasks."""
    intended_at: float | None = None
    completed: set[str] = set()
    for raw in receipts:
        if not isinstance(raw, Mapping) or raw.get("durable") is not True:
            continue
        receipt_task = _optional_text(raw.get("task"))
        at = _optional_time(raw.get("at"))
        if receipt_task is None or at is None or at < entry_at or at > entry_at + sla:
            continue
        completed.add(receipt_task)
        if receipt_task == task and (intended_at is None or at < intended_at):
            intended_at = at
    return intended_at is not None, intended_at, sorted(completed)


def classify_opportunity(
    opp: Mapping[str, Any],
    *,
    promise: Mapping[str, str],
    release: Mapping[str, str],
    horizon: Mapping[str, float],
    readback_at: float,
) -> dict[str, Any]:
    """Classify one entry-to-task opportunity against the cohort pins and horizon."""
    opp_id = _require_text(opp.get("opportunity_id"), "opportunity.opportunity_id")
    root_id = _require_text(opp.get("root_id"), f"opportunity {opp_id}.root_id")
    entry_at = _require_time(opp.get("entry_at"), f"opportunity {opp_id}.entry_at")
    record: dict[str, Any] = {
        "opportunity_id": opp_id,
        "root_id": root_id,
        "entry_at": entry_at,
        "selected_task": _optional_text(opp.get("selected_task")),
        "resolved_task": None,
        "failed_task": None,
        "intended_completed": False,
        "intended_completed_at": None,
        "completed_tasks": [],
        "signed_in": False,
        "status": "",
        "reasons": [],
    }

    def done(status: str, *reasons: str) -> dict[str, Any]:
        record["status"] = status
        record["reasons"] = list(reasons)
        return record

    eligibility = opp.get("eligibility", "eligible")
    if eligibility == "opted_out":
        return done(STATUS_OPTED_OUT, "user opted out of resume")
    if eligibility != "eligible":
        return done(STATUS_INELIGIBLE, f"eligibility={eligibility!r}")

    exposure = opp.get("promise_exposure")
    if exposure is None:
        return done(STATUS_NOT_EXPOSED, "no served promise exposure")
    if not isinstance(exposure, Mapping):
        return done(STATUS_UNPINNED_PROMISE, "promise exposure is not an object")

    handoff_raw = opp.get("session_handoff")
    handoff = handoff_raw if isinstance(handoff_raw, Mapping) else {}
    pre_session = _optional_text(handoff.get("pre_session"))
    post_session = _optional_text(handoff.get("post_session"))
    token_pre = _optional_text(handoff.get("journey_token_pre"))
    token_post = _optional_text(handoff.get("journey_token_post"))
    handoff_at = _optional_time(handoff.get("at"))
    record["signed_in"] = post_session is not None

    unpinned = [
        field for field in PROMISE_PIN_FIELDS if exposure.get(field) != promise[field]
    ]
    served_at = _optional_time(exposure.get("served_at"))
    if unpinned:
        return done(STATUS_UNPINNED_PROMISE, f"promise pin mismatch: {', '.join(unpinned)}")
    if served_at is None:
        return done(STATUS_UNPINNED_PROMISE, "promise exposure has no served_at")

    cancelled_at = _optional_time(opp.get("cancelled_at"))
    return_raw = opp.get("return")
    if cancelled_at is not None and return_raw is None:
        return done(STATUS_CANCELLED, "journey cancelled before return")

    selected = record["selected_task"]
    if selected is None:
        return done(STATUS_UNJOINABLE, "selected task missing at entry")
    if pre_session is None or post_session is None or handoff_at is None:
        return done(STATUS_UNJOINABLE, "pre/post session handoff not observed")
    if token_pre is None or token_post is None or token_pre != token_post:
        return done(STATUS_UNJOINABLE, "journey token does not bridge the session handoff")
    if served_at > handoff_at:
        return done(STATUS_UNPINNED_PROMISE, "promise exposure not frozen before handoff")
    if not isinstance(return_raw, Mapping):
        return done(STATUS_UNJOINABLE, "return route not observed")
    resolved = _optional_text(return_raw.get("resolved_task"))
    if resolved is None or _optional_text(return_raw.get("journey_token")) != token_post:
        return done(STATUS_UNJOINABLE, "return route not joined to the journey token")
    record["resolved_task"] = resolved

    release_mismatch = [
        field for field in RELEASE_PIN_FIELDS if return_raw.get(field) != release[field]
    ]
    if release_mismatch:
        return done(
            STATUS_RELEASE_MISMATCH, f"return release pin mismatch: {', '.join(release_mismatch)}"
        )

    receipts = opp.get("receipts", [])
    if not isinstance(receipts, Sequence) or isinstance(receipts, (str, bytes)):
        return done(STATUS_UNJOINABLE, "task receipts are not a list")
    sla = horizon["task_sla_seconds"]
    completed, completed_at, completed_tasks = _intended_completion(
        receipts, selected, entry_at, sla
    )
    record["intended_completed"] = completed
    record["intended_completed_at"] = completed_at
    record["completed_tasks"] = completed_tasks
    if readback_at < entry_at + sla + horizon["telemetry_grace_seconds"]:
        return done(STATUS_IMMATURE, "readback precedes entry + task SLA + telemetry grace")

    if resolved == selected:
        return done(STATUS_RESUMED, "return resolved to the selected task")

    explanation = opp.get("explanation")
    if explanation is not None:
        kind = explanation.get("kind") if isinstance(explanation, Mapping) else None
        status = EXPLANATION_STATUS.get(kind) if isinstance(kind, str) else None
        verified = (
            status is not None
            and _optional_text(explanation.get("authority")) is not None
            and _optional_text(explanation.get("evidence_digest")) is not None
        )
        if not verified:
            return done(
                STATUS_UNVERIFIED_EXPLANATION,
                "explanation lacks a known kind, owner authority or evidence digest",
            )
        if status == STATUS_PROMISE_REVISED:
            revised_edition = _optional_text(explanation.get("edition"))
            if revised_edition is None:
                return done(
                    STATUS_UNVERIFIED_EXPLANATION,
                    "promise revision lacks a revised edition",
                )
            if revised_edition == promise["edition"]:
                return done(
                    STATUS_UNVERIFIED_EXPLANATION,
                    "promise revision names the same edition the user was served",
                )
        assert status is not None
        return done(status, f"owner-verified {kind}")

    record["failed_task"] = selected
    return done(STATUS_DRIFTED, f"promised {selected!r} but return resolved to {resolved!r}")


def _representative(records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Repeated attempts of one root count once: earliest eligible entry, else earliest excluded."""
    eligible = [rec for rec in records if rec["status"] not in EXCLUDED_STATUSES]
    pool = eligible if eligible else records
    return min(pool, key=lambda rec: (rec["entry_at"], rec["opportunity_id"]))


def detect_resume_drift(cohort: Mapping[str, Any]) -> dict[str, Any]:
    """Return the motif report for one frozen promise/release cohort."""
    doc = _require_mapping(cohort, "cohort")
    if doc.get("format") != COHORT_FORMAT:
        raise CohortError(f"cohort.format must be {COHORT_FORMAT!r}")
    cohort_id = _require_text(doc.get("cohort_id"), "cohort.cohort_id")
    promise = _parse_pins(doc.get("promise"), PROMISE_PIN_FIELDS, "promise")
    release = _parse_pins(doc.get("release"), RELEASE_PIN_FIELDS, "release")
    horizon = _parse_horizon(doc.get("horizon"))
    readback_at = _require_time(doc.get("readback_at"), "readback_at")
    opportunities = doc.get("opportunities")
    if not isinstance(opportunities, Sequence) or isinstance(opportunities, (str, bytes)):
        raise CohortError("opportunities must be a list")

    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for idx, raw in enumerate(opportunities):
        opp = _require_mapping(raw, f"opportunities[{idx}]")
        rec = classify_opportunity(
            opp, promise=promise, release=release, horizon=horizon, readback_at=readback_at
        )
        if rec["opportunity_id"] in seen:
            raise CohortError(f"duplicate opportunity_id {rec['opportunity_id']!r}")
        seen.add(rec["opportunity_id"])
        records.append(rec)

    by_root: dict[str, list[dict[str, Any]]] = {}
    for rec in records:
        by_root.setdefault(rec["root_id"], []).append(rec)
    roots = [_representative(by_root[root]) for root in sorted(by_root)]

    status_counts: dict[str, int] = {}
    for rec in roots:
        status_counts[rec["status"]] = status_counts.get(rec["status"], 0) + 1
    eligible = [rec for rec in roots if rec["status"] not in EXCLUDED_STATUSES]
    determinate = [rec for rec in eligible if rec["status"] in DETERMINATE_STATUSES]
    applicable = [rec for rec in determinate if rec["status"] in PROMISE_OUTCOME_STATUSES]
    explained_or_cancelled = [
        rec for rec in determinate if rec["status"] not in PROMISE_OUTCOME_STATUSES
    ]
    incomplete = [rec for rec in eligible if rec["status"] in INCOMPLETE_STATUSES]
    drifted = [rec for rec in applicable if rec["status"] == STATUS_DRIFTED]

    sign_ins = sum(1 for rec in eligible if rec["signed_in"])
    any_completed = sum(1 for rec in applicable if rec["completed_tasks"])
    intended_completed = sum(1 for rec in applicable if rec["intended_completed"])
    denominator = len(applicable)
    scalars = {
        "sign_ins": sign_ins,
        "completed_any_task": any_completed,
        "completed_intended_task": intended_completed,
        "aggregate_completion_rate": (any_completed / denominator) if denominator else None,
        "intended_completion_rate": (intended_completed / denominator) if denominator else None,
        "missed_intended_outcomes": denominator - intended_completed,
    }

    occurrences = [
        {
            "root_id": rec["root_id"],
            "opportunity_id": rec["opportunity_id"],
            "selected_task": rec["selected_task"],
            "resolved_task": rec["resolved_task"],
            "failed_task": rec["failed_task"],
            "intended_completed": rec["intended_completed"],
            "intended_completed_at": rec["intended_completed_at"],
            "completed_tasks": rec["completed_tasks"],
            "roles": ["promise", "selected_task", "session_handoff", "resolved_task"],
            "relations": [
                "promise_exposure->selected_task",
                "session_handoff(journey_token)->return_route",
                "return_route.resolved_task!=selected_task",
            ],
        }
        for rec in drifted
    ]
    reopen = [
        {
            "root_id": rec["root_id"],
            "opportunity_id": rec["opportunity_id"],
            "status": rec["status"],
            "reasons": rec["reasons"],
            "condition": REOPEN_CONDITIONS[rec["status"]],
        }
        for rec in incomplete
    ]

    if not eligible:
        verdict = VERDICT_UNKNOWN
        verdict_reason = "no eligible promise exposure in the cohort (empty denominator)"
    elif incomplete:
        verdict = VERDICT_UNKNOWN
        verdict_reason = (
            f"{len(incomplete)} of {len(eligible)} eligible roots cannot be joined, pinned "
            "or read back at the horizon"
        )
    elif drifted:
        verdict = VERDICT_DRIFT
        verdict_reason = (
            f"{len(drifted)} of {len(eligible)} eligible roots returned to a task other than "
            "the promised one"
        )
    else:
        verdict = VERDICT_CLEAR
        verdict_reason = "every eligible root resumed the promised task or has a verified outcome"

    aggregate_masked = (
        verdict == VERDICT_DRIFT and any_completed > intended_completed
    )
    return {
        "format": REPORT_FORMAT,
        "motif": MOTIF_ID,
        "design_source": dict(DESIGN_SOURCE),
        "cohort_id": cohort_id,
        "cohort_digest": _canonical_digest(doc),
        "pins": {"promise": promise, "release": release},
        "horizon": {**horizon, "readback_at": readback_at},
        "verdict": verdict,
        "verdict_reason": verdict_reason,
        "claim_rung": CLAIM_RUNG if verdict == VERDICT_DRIFT else None,
        "aggregate_masked": aggregate_masked,
        "denominators": {
            "opportunities": len(records),
            "independent_roots": len(roots),
            "eligible_roots": len(eligible),
            "determinate_roots": len(determinate),
            "applicable_roots": len(applicable),
            "explained_or_cancelled_roots": len(explained_or_cancelled),
            "incomplete_roots": len(incomplete),
            "drifted_roots": len(drifted),
            "status_counts": dict(sorted(status_counts.items())),
        },
        "scalars": scalars,
        "occurrences": occurrences,
        "reopen": reopen,
        "roots": [
            {
                "root_id": rec["root_id"],
                "opportunity_id": rec["opportunity_id"],
                "status": rec["status"],
                "selected_task": rec["selected_task"],
                "resolved_task": rec["resolved_task"],
                "intended_completed": rec["intended_completed"],
                "reasons": rec["reasons"],
            }
            for rec in roots
        ],
    }


EXIT_CODES: dict[str, int] = {VERDICT_CLEAR: 0, VERDICT_DRIFT: 1, VERDICT_UNKNOWN: 2}


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("usage: journey_resume_motif.py COHORT.json", file=sys.stderr)
        return 64
    try:
        cohort = json.loads(Path(args[0]).read_text(encoding="utf-8"))
        report = detect_resume_drift(cohort)
    except (OSError, UnicodeError, json.JSONDecodeError, CohortError, ValueError, OverflowError) as exc:
        print(f"journey_resume_motif: {exc}", file=sys.stderr)
        return 65
    print(json.dumps(report, indent=2, sort_keys=True))
    return EXIT_CODES[report["verdict"]]


if __name__ == "__main__":
    raise SystemExit(main())
