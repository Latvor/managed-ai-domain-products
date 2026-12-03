"""Bind caller-supplied proof bytes to a delivery event and its publication scope."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from managed_ai_information.core.storage import strict_json_loads

from products_delivery_fields import DeliveryProof, canonical_bytes, counts, source_pin, timestamp, window
from products_proof import project_proof

_EVENT_FIELDS = (
    "kind", "anchor", "capability_id", "measure", "claim_kind", "baseline",
    "headline", "chip", "summary_for_people",
)


@dataclass(frozen=True, slots=True)
class BoundEvidence:
    source: dict[str, str]
    verdict: str | None
    occurred_at: datetime
    scope: object


def event_binding(pulse: Mapping, proof: DeliveryProof, source_kind: str, effective_window: object) -> dict:
    """Fields the issuer binds in the source's delivery_event object."""
    return {
        "event_key": pulse["id"], "workspace": proof.workspace, "publication": proof.publication,
        "source_kind": source_kind, "window": effective_window,
        **{key: pulse[key] for key in _EVENT_FIELDS if key in pulse},
    }


def bound_evidence(
    proof: DeliveryProof | None, pin: dict[str, str] | None, family: str, event: dict | None,
) -> BoundEvidence | None:
    if proof is None or pin is None or event is None:
        return None
    raw = proof.receipts.get(pin["sha256"])
    if not isinstance(raw, bytes):
        return None
    try:
        projection = project_proof(proof.system, family, pin, raw)["projection"]
        payload = strict_json_loads(raw, "delivery proof", require_object=True)
        if payload.get("format") == "g60-agent-system/0.1":
            payload = payload["content"]
        identity = {key: pin[key] for key in ("namespace", "record_id", "edition")}
        if payload.get("source_identity") != identity:
            return None
        if canonical_bytes(payload.get("delivery_event")) != canonical_bytes(event):
            return None
        occurred_at = timestamp(projection["occurred_at"])
        timed = window(event["window"])
        if occurred_at is None or timed is not None and not timed[0] <= occurred_at <= timed[1]:
            return None
    except (ValueError, RecursionError):
        return None
    return BoundEvidence(pin, projection["verdict"], occurred_at, projection["scope"])


def complete_scope(evidence: BoundEvidence, total: int) -> bool:
    return evidence.scope == {"done": total, "total": total, "remaining": []}


def verified_moment(pulse: Mapping, verification: Mapping, event: dict | None, proof: DeliveryProof | None) -> dict | None:
    if verification.get("status") != "passed" or event is None or event["source_kind"] != "receipt":
        return None
    measure, timed = pulse.get("measure"), window(verification.get("window"))
    if pulse.get("claim_kind") != "check" or timed is None or timed != window(event["window"]):
        return None
    passed, total = verification.get("passed"), verification.get("total")
    if not counts(passed, total) or passed != total:
        return None
    if isinstance(measure, Mapping) and measure.get("kind") == "checks":
        checked, expected = measure.get("passed"), measure.get("total")
        if not counts(checked, expected) or checked != total or expected != total:
            return None
    evidence = bound_evidence(proof, source_pin(verification.get("source")), "receipt", event)
    if evidence is None or evidence.verdict != "held" or not complete_scope(evidence, total):
        return None
    return {
        "source": evidence.source, "window": verification["window"], "status": "passed",
        "occurred_at": evidence.occurred_at.isoformat(), "passed": passed, "total": total,
    }


def pending_verification_matches(
    verification: Mapping, event: dict | None, proof: DeliveryProof | None,
) -> bool:
    status = verification.get("status")
    if not isinstance(status, str):
        return False
    if "source" not in verification:
        return status in ("pending", "running", "failed")
    verdicts = {"pending": "pending", "running": "pending", "failed": "did-not-hold", "passed": "held"}
    receipt = bound_evidence(proof, source_pin(verification["source"]), "receipt", event)
    if receipt is None or receipt.verdict != verdicts.get(status):
        return False
    if not ({"passed", "total"} & verification.keys()):
        return True
    passed, total = verification.get("passed"), verification.get("total")
    scope = receipt.scope
    return counts(passed, total) and isinstance(scope, Mapping) and (scope["done"], scope["total"]) == (passed, total)
