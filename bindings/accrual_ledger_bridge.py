"""Products motif-accrual/1 bridge against managed_ai_domain_sdk.contracts.motif_accrual.

Pure stdlib + SDK bridge: validates Products higher-order motif certificates,
enforces append-only per-stream calibration-ledger continuity with CAS predecessor
checks and idempotent replay, and runs strict per-domain qualification without
reaching into platform storage internals.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol, runtime_checkable

from managed_ai_domain_sdk.contracts.motif_accrual import (
    MOTIF_ACCRUAL_CONTRACT,
    HigherOrderMotifCertificate,
    LongitudinalAccrualRecord,
    MotifCertificateVerdict,
    MotifQualificationGate,
    QualificationReport,
    accrual_heads,
    evaluate_certificate,
    qualify,
)
from managed_ai_domain_sdk.types import DomainSdkError

BRIDGE_FORMAT = "products-motif-accrual-bridge/1"
PRODUCTS_DOMAIN_ID = "products"
AccrualStreamKey = tuple[str, str, str, str]

__all__ = (
    "BRIDGE_FORMAT",
    "MOTIF_ACCRUAL_CONTRACT",
    "PRODUCTS_DOMAIN_ID",
    "AccrualBridgeError",
    "AccrualConflictError",
    "AccrualStorePort",
    "AccrualStreamKey",
    "InMemoryAccrualStore",
    "qualify_products_accrual",
    "record_accrual_edition",
    "stream_key",
    "validate_and_evaluate_certificate",
)


class AccrualBridgeError(DomainSdkError):
    """Raised when a Products motif-accrual certificate, record, or gate violates contract."""


class AccrualConflictError(AccrualBridgeError):
    """Raised when an append-only ledger edition conflicts with the stored stream head."""


@runtime_checkable
class AccrualStorePort(Protocol):
    """Minimal append-only storage port for motif-accrual/1 stream editions."""

    def read_stream(self, key: AccrualStreamKey) -> tuple[LongitudinalAccrualRecord, ...]:
        """Return every stored edition for ``key`` in ascending sequence order."""

    def append_edition(
        self,
        record: LongitudinalAccrualRecord,
        *,
        expected_predecessor_digest: str | None,
    ) -> LongitudinalAccrualRecord:
        """Append ``record`` iff the stream head matches ``expected_predecessor_digest``."""

    def all_records(self) -> tuple[LongitudinalAccrualRecord, ...]:
        """Return every stored edition across all streams."""


class InMemoryAccrualStore:
    """Deterministic in-memory implementation of ``AccrualStorePort`` with CAS checks."""

    def __init__(self) -> None:
        self._streams: dict[AccrualStreamKey, list[LongitudinalAccrualRecord]] = {}

    def read_stream(self, key: AccrualStreamKey) -> tuple[LongitudinalAccrualRecord, ...]:
        return tuple(self._streams.get(key, ()))

    def head(self, key: AccrualStreamKey) -> LongitudinalAccrualRecord | None:
        chain = self._streams.get(key)
        return chain[-1] if chain else None

    def all_records(self) -> tuple[LongitudinalAccrualRecord, ...]:
        records: list[LongitudinalAccrualRecord] = []
        for key in sorted(self._streams):
            records.extend(self._streams[key])
        return tuple(records)

    def append_edition(
        self,
        record: LongitudinalAccrualRecord,
        *,
        expected_predecessor_digest: str | None,
    ) -> LongitudinalAccrualRecord:
        if not isinstance(record, LongitudinalAccrualRecord):
            raise AccrualBridgeError("record must be a LongitudinalAccrualRecord")
        key = stream_key(record)
        chain = self._streams.setdefault(key, [])
        current_head = chain[-1] if chain else None
        current_digest = None if current_head is None else current_head.digest()
        if current_digest != expected_predecessor_digest:
            raise AccrualConflictError(
                f"stream {key} head {current_digest!r} does not match expected predecessor "
                f"{expected_predecessor_digest!r}"
            )
        if record.sequence != len(chain):
            raise AccrualConflictError(
                f"stream {key} expects sequence {len(chain)}, got {record.sequence}"
            )
        chain.append(record)
        return record


def stream_key(record: LongitudinalAccrualRecord) -> AccrualStreamKey:
    """Return the canonical ``(domain_id, family_id, regime, window)`` stream key."""
    if not isinstance(record, LongitudinalAccrualRecord):
        raise AccrualBridgeError("record must be a LongitudinalAccrualRecord")
    return record.stream


def validate_and_evaluate_certificate(
    certificate: HigherOrderMotifCertificate,
) -> MotifCertificateVerdict:
    """Validate that ``certificate`` belongs to Products and run SDK ``evaluate_certificate``."""
    if not isinstance(certificate, HigherOrderMotifCertificate):
        raise AccrualBridgeError("certificate must be a HigherOrderMotifCertificate")
    if certificate.domain_id != PRODUCTS_DOMAIN_ID:
        raise AccrualBridgeError(
            f"certificate domain_id {certificate.domain_id!r} must be {PRODUCTS_DOMAIN_ID!r}"
        )
    try:
        return evaluate_certificate(certificate)
    except DomainSdkError as exc:
        raise AccrualBridgeError(str(exc)) from exc


def record_accrual_edition(
    record: LongitudinalAccrualRecord,
    store: AccrualStorePort,
) -> tuple[LongitudinalAccrualRecord, bool]:
    """Validate and append one Products accrual edition, returning ``(record, appended)``.

    Replaying an edition with identical sequence and canonical digest returns
    ``(existing, False)`` without mutating the store. Conflicting forks, gaps,
    non-products records, pooled summaries, or monotonic-ledger violations raise
    ``AccrualBridgeError`` / ``AccrualConflictError``.
    """
    if not isinstance(record, LongitudinalAccrualRecord):
        raise AccrualBridgeError("record must be a LongitudinalAccrualRecord")
    if not isinstance(store, AccrualStorePort):
        raise AccrualBridgeError("store must implement AccrualStorePort")
    if record.domain_id != PRODUCTS_DOMAIN_ID:
        raise AccrualBridgeError(
            f"accrual record domain_id {record.domain_id!r} must be {PRODUCTS_DOMAIN_ID!r}"
        )
    if record.pooled_from:
        raise AccrualBridgeError("pooled accrual summaries cannot be recorded in a domain stream")
    try:
        record.validate()
    except DomainSdkError as exc:
        raise AccrualBridgeError(str(exc)) from exc

    key = stream_key(record)
    existing = store.read_stream(key)
    for prior in existing:
        if prior.sequence == record.sequence:
            if prior.digest() == record.digest():
                return prior, False
            raise AccrualConflictError(
                f"stream {key} edition {record.sequence} already exists with a different digest"
            )

    try:
        accrual_heads([*existing, record])
    except DomainSdkError as exc:
        raise AccrualConflictError(str(exc)) from exc

    stored = store.append_edition(record, expected_predecessor_digest=record.predecessor_digest)
    return stored, True


def qualify_products_accrual(
    gate: MotifQualificationGate,
    source: AccrualStorePort | Iterable[LongitudinalAccrualRecord],
) -> QualificationReport:
    """Run strict per-domain SDK ``qualify`` over a Products accrual store or record stream."""
    if not isinstance(gate, MotifQualificationGate):
        raise AccrualBridgeError("gate must be a MotifQualificationGate")
    if PRODUCTS_DOMAIN_ID not in gate.claimed_domains:
        raise AccrualBridgeError(
            f"qualification gate must claim {PRODUCTS_DOMAIN_ID!r}"
        )
    records = source.all_records() if isinstance(source, AccrualStorePort) else tuple(source)
    try:
        return qualify(gate, records)
    except DomainSdkError as exc:
        raise AccrualBridgeError(str(exc)) from exc
