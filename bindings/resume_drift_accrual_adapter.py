"""Adapter from ``products-journey-resume-motif/1`` reports to SDK ``motif-accrual/1`` records.

Operates strictly on the report wire shape plus an ``ObservationPin`` to preserve
the Products binding import boundary (stdlib + ``managed_ai_domain_sdk`` only).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from managed_ai_domain_sdk.contracts import ObservationPin
from managed_ai_domain_sdk.contracts.motif_accrual import LongitudinalAccrualRecord
from managed_ai_domain_sdk.types import DomainSdkError

from .accrual_ledger_bridge import (
    PRODUCTS_DOMAIN_ID,
    AccrualBridgeError,
    AccrualStorePort,
    record_accrual_edition,
)

ADAPTER_FORMAT = "products-resume-drift-accrual-adapter/1"
RESUME_REPORT_FORMAT = "products-journey-resume-motif/1"
RESUME_FAMILY_ID = "journey_resume_drift"
_VERDICTS = frozenset({"NO_DRIFT", "RESUME_DRIFT", "UNKNOWN"})

__all__ = (
    "ADAPTER_FORMAT",
    "RESUME_FAMILY_ID",
    "RESUME_REPORT_FORMAT",
    "resume_report_to_accrual_record",
    "submit_resume_drift_report",
)


def _require_nonneg_int(value: Any, label: str) -> int:
    if type(value) is not int or value < 0:
        raise AccrualBridgeError(f"{label} must be a non-negative integer")
    return value


def resume_report_to_accrual_record(
    report: Mapping[str, Any],
    *,
    cohort_pin: ObservationPin,
    regime: str,
    window: str,
    generation: int = 1,
    sequence: int = 0,
    predecessor_digest: str | None = None,
    family_id: str = RESUME_FAMILY_ID,
    wrong: int = 0,
    null_n: int = 0,
    null_false_calls: int = 0,
    family_occurrences: int | None = None,
    family_hits: int | None = None,
    natural_sites: int | None = None,
    proposed_natural_sites: int | None = None,
    correction_reason: str = "",
) -> LongitudinalAccrualRecord:
    """Translate one ``products-journey-resume-motif/1`` report into a validated SDK record.

    - ``independent_roots`` and ``roster_n`` preserve the detector's root-deduplicated
      independent-root and eligible-root denominators (never inflated by retries).
    - An ``UNKNOWN`` or incomplete cohort is recorded fail-closed with ``mature=False``,
      ``issued=0``, and ``unknown`` carrying the unresolved root count.
    - A determinate cohort (``NO_DRIFT`` or ``RESUME_DRIFT``) with ``eligible_roots > 0``
      and ``incomplete_roots == 0`` is recorded with ``mature=True`` and
      ``issued=drifted_roots``.
    """
    if not isinstance(report, Mapping):
        raise AccrualBridgeError("resume report must be a mapping")
    if report.get("format") != RESUME_REPORT_FORMAT:
        raise AccrualBridgeError(
            f"resume report format {report.get('format')!r} must be {RESUME_REPORT_FORMAT!r}"
        )
    verdict = report.get("verdict")
    if not isinstance(verdict, str) or verdict not in _VERDICTS:
        raise AccrualBridgeError(f"unknown resume report verdict {verdict!r}")
    if not isinstance(cohort_pin, ObservationPin):
        raise AccrualBridgeError("cohort_pin must be an ObservationPin")

    denominators = report.get("denominators")
    if not isinstance(denominators, Mapping):
        raise AccrualBridgeError("resume report denominators must be a mapping")
    independent_roots = _require_nonneg_int(
        denominators.get("independent_roots"), "denominators.independent_roots"
    )
    eligible_roots = _require_nonneg_int(
        denominators.get("eligible_roots"), "denominators.eligible_roots"
    )
    incomplete_roots = _require_nonneg_int(
        denominators.get("incomplete_roots"), "denominators.incomplete_roots"
    )
    drifted_roots = _require_nonneg_int(
        denominators.get("drifted_roots"), "denominators.drifted_roots"
    )

    occurrences = report.get("occurrences")
    reopen = report.get("reopen")
    if not isinstance(occurrences, Sequence) or isinstance(occurrences, (str, bytes)):
        raise AccrualBridgeError("resume report occurrences must be a list")
    if not isinstance(reopen, Sequence) or isinstance(reopen, (str, bytes)):
        raise AccrualBridgeError("resume report reopen must be a list")
    if len(occurrences) != drifted_roots:
        raise AccrualBridgeError("resume report occurrences count disagrees with drifted_roots")
    if len(reopen) != incomplete_roots:
        raise AccrualBridgeError("resume report reopen count disagrees with incomplete_roots")

    if verdict == "NO_DRIFT" and (drifted_roots != 0 or incomplete_roots != 0):
        raise AccrualBridgeError("NO_DRIFT report cannot carry drifted or incomplete roots")
    if verdict == "RESUME_DRIFT" and (drifted_roots == 0 or incomplete_roots != 0):
        raise AccrualBridgeError(
            "RESUME_DRIFT report requires positive drifted_roots and zero incomplete_roots"
        )

    mature = verdict != "UNKNOWN" and incomplete_roots == 0 and eligible_roots > 0
    if mature:
        issued = drifted_roots
        unknown = 0
    else:
        issued = 0
        unknown = incomplete_roots if incomplete_roots > 0 else eligible_roots

    wrong_count = _require_nonneg_int(wrong, "wrong")
    correct_calls = max(0, issued - wrong_count)
    resolved_family_occurrences = (
        (drifted_roots if mature else 0)
        if family_occurrences is None
        else _require_nonneg_int(family_occurrences, "family_occurrences")
    )
    resolved_family_hits = (
        min(correct_calls, resolved_family_occurrences)
        if family_hits is None
        else _require_nonneg_int(family_hits, "family_hits")
    )
    resolved_natural_sites = (
        eligible_roots
        if natural_sites is None
        else _require_nonneg_int(natural_sites, "natural_sites")
    )
    resolved_proposed_sites = (
        resolved_natural_sites
        if proposed_natural_sites is None
        else _require_nonneg_int(proposed_natural_sites, "proposed_natural_sites")
    )

    try:
        return LongitudinalAccrualRecord(
            domain_id=PRODUCTS_DOMAIN_ID,
            family_id=family_id,
            regime=regime,
            window=window,
            generation=generation,
            sequence=sequence,
            predecessor_digest=predecessor_digest,
            ledger_cut=(cohort_pin,),
            mature=mature,
            roster_n=eligible_roots,
            independent_roots=independent_roots,
            issued=issued,
            wrong=wrong_count,
            unknown=unknown,
            null_n=null_n,
            null_false_calls=null_false_calls,
            family_occurrences=resolved_family_occurrences,
            family_hits=resolved_family_hits,
            natural_sites=resolved_natural_sites,
            proposed_natural_sites=resolved_proposed_sites,
            correction_reason=correction_reason,
        ).validate()
    except DomainSdkError as exc:
        raise AccrualBridgeError(str(exc)) from exc


def submit_resume_drift_report(
    report: Mapping[str, Any],
    *,
    store: AccrualStorePort,
    cohort_pin: ObservationPin,
    regime: str,
    window: str,
    generation: int = 1,
    sequence: int = 0,
    predecessor_digest: str | None = None,
    **kwargs: Any,
) -> tuple[LongitudinalAccrualRecord, bool]:
    """Translate ``report`` and append it to ``store`` via ``record_accrual_edition``."""
    record = resume_report_to_accrual_record(
        report,
        cohort_pin=cohort_pin,
        regime=regime,
        window=window,
        generation=generation,
        sequence=sequence,
        predecessor_digest=predecessor_digest,
        **kwargs,
    )
    return record_accrual_edition(record, store)
