"""Constants and envelope coercion shared by the Products binding ports.

The ports exchange the SDK envelopes (``ObservationEnvelope``, ``PlanProposal``,
``EvidenceVerdict``, ``PublicationIntent``). A platform may hand a port either
the envelope object or its ``to_dict()`` wire form; both are checked against
the contract edition this binding accepts before anything else is read.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from managed_ai_domain_sdk.contracts import (
    EVIDENCE_VERDICT_CONTRACT,
    OBSERVATION_ENVELOPE_CONTRACT,
    PLAN_PROPOSAL_CONTRACT,
    EvidenceVerdict,
    ObservationEnvelope,
    ObservationPin,
    PlanIR,
    PlanProposal,
    PlanRefused,
)
from managed_ai_domain_sdk.types import DomainSdkError, canonical_json_bytes, sha256_bytes

DOMAIN = "products"
EDITION = "products-constituents-1"
# The registered Profiling wrapper backend owns the `tool:` operation family.
COMPILER = "profiling-wrapper/1@schema-8bc71d240a0aac2f"
REGISTRATION_REF = f"domain-binding:{DOMAIN}@1"
SCOPE = "claim_wording"

CUT_FORMAT = "products-claim-register-cut/1"
OBSERVED_FORMAT = "products-claim-register-observation/1"
STEP_RESULT_FORMAT = "products-claim-step-result/1"
QUALIFICATION_FORMAT = "products-claim-qualification/1"

PREDICATE = "claim-wording"
READ_STEP = "read-register"
GATE_STEP = "wording-gate"
READ_OP = "tool:products.claim-register.read"
GATE_OP = "tool:products.claim-wording.check"


class BindingRefusal(DomainSdkError):
    """A port declined its input and produced nothing."""


class StaleSchema(BindingRefusal):
    """An input names a contract or format edition this binding does not accept."""


def digest(value: Any) -> str:
    """sha256 over the SDK's canonical JSON bytes."""
    return sha256_bytes(canonical_json_bytes(value))


def require(condition: Any, message: str) -> None:
    if not condition:
        raise BindingRefusal(message)


def expect(value: Any, field: str, expected: str, label: str) -> Mapping[str, Any]:
    require(isinstance(value, Mapping), f"{label} must be an object")
    found = value.get(field)
    if found != expected:
        raise StaleSchema(f"{label} {field} {found!r} is not {expected!r}")
    return value


def pin_from(value: Any, label: str) -> ObservationPin:
    require(isinstance(value, Mapping), f"{label} must be an object")
    try:
        pin = ObservationPin.from_dict(value)
        pin.validate()
    except (KeyError, TypeError, ValueError) as exc:
        raise BindingRefusal(f"{label} is not a pinned record ({exc})") from exc
    return pin


def _contract(value: Any, cls: type, expected: str, label: str) -> None:
    found = value.contract if isinstance(value, cls) else (
        value.get("contract") if isinstance(value, Mapping) else None
    )
    if found != expected:
        raise StaleSchema(f"{label} contract {found!r} is not {expected!r}")


def _snapshot_tuple(value: Any, label: str) -> tuple[Any, ...]:
    if isinstance(value, (str, bytes, bytearray, Mapping)):
        raise BindingRefusal(f"{label} must be a sequence or iterable of items")
    try:
        return tuple(value)
    except TypeError as exc:
        raise BindingRefusal(f"{label} is not iterable ({exc})") from exc


def as_observation(value: Any) -> ObservationEnvelope:
    _contract(value, ObservationEnvelope, OBSERVATION_ENVELOPE_CONTRACT, "observation")
    if isinstance(value, ObservationEnvelope):
        if not isinstance(value.pins, tuple):
            value = ObservationEnvelope(
                domain_id=value.domain_id,
                source_cut=value.source_cut,
                pins=_snapshot_tuple(value.pins, "observation pins"),
                payload_digest=value.payload_digest,
                complete=value.complete,
                incomplete_reason=value.incomplete_reason,
            )
    else:
        try:
            raw_pins = _snapshot_tuple(value["pins"], "observation pins")
            value = ObservationEnvelope(
                domain_id=value["domain_id"],
                source_cut=value["source_cut"],
                pins=tuple(pin_from(pin, "observation pin") for pin in raw_pins),
                payload_digest=value["payload_digest"],
                complete=value["complete"],
                incomplete_reason=value["incomplete_reason"],
            )
        except (KeyError, TypeError) as exc:
            raise BindingRefusal(f"observation is malformed ({exc})") from exc
    try:
        return value.validate()
    except (DomainSdkError, TypeError, AttributeError) as exc:
        raise BindingRefusal(f"observation is invalid ({exc})") from exc


def as_proposal(value: Any) -> PlanProposal:
    _contract(value, PlanProposal, PLAN_PROPOSAL_CONTRACT, "proposal")
    if not isinstance(value, PlanProposal):
        try:
            plan = PlanIR.from_dict(value["plan"])
            value_digest = value.get("plan_digest")
            value = PlanProposal(
                domain_id=value["domain_id"],
                compiler=value["compiler"],
                plan=plan,
                observation_digest=value["observation_digest"],
                reason=value.get("reason", ""),
            )
        except PlanRefused as exc:
            if exc.code == "adapter-edition":
                raise StaleSchema(f"proposal plan edition is not accepted ({exc})") from exc
            raise BindingRefusal(f"proposal is malformed ({exc})") from exc
        except (KeyError, TypeError) as exc:
            raise BindingRefusal(f"proposal is malformed ({exc})") from exc
        require(value_digest == plan.plan_digest(), "proposal plan_digest does not match its plan")
    try:
        return value.validate()
    except (DomainSdkError, TypeError, AttributeError) as exc:
        raise BindingRefusal(f"proposal is invalid ({exc})") from exc


def as_verdict(value: Any) -> EvidenceVerdict:
    _contract(value, EvidenceVerdict, EVIDENCE_VERDICT_CONTRACT, "verdict")
    if isinstance(value, EvidenceVerdict):
        if not isinstance(value.evidence_refs, tuple):
            value = EvidenceVerdict(
                domain_id=value.domain_id,
                proposal_digest=value.proposal_digest,
                step_id=value.step_id,
                predicate=value.predicate,
                outcome=value.outcome,
                evidence_refs=_snapshot_tuple(
                    value.evidence_refs, "verdict evidence_refs"
                ),
            )
    else:
        try:
            raw_refs = _snapshot_tuple(value["evidence_refs"], "verdict evidence_refs")
            value = EvidenceVerdict(
                domain_id=value["domain_id"],
                proposal_digest=value["proposal_digest"],
                step_id=value["step_id"],
                predicate=value["predicate"],
                outcome=value["outcome"],
                evidence_refs=raw_refs,
            )
        except (KeyError, TypeError) as exc:
            raise BindingRefusal(f"verdict is malformed ({exc})") from exc
    try:
        return value.validate()
    except (DomainSdkError, TypeError, AttributeError) as exc:
        raise BindingRefusal(f"verdict is invalid ({exc})") from exc
