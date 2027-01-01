"""Products publication port: project a claim-wording verdict to a publication intent.

A supporting verdict asks the receiver to publish a qualified claim register; a
contradicting verdict asks it to publish the wording findings. An insufficient
verdict is not publishable. The receiving platform performs the guarded commit;
this port only describes it.
"""

from __future__ import annotations

import re
from types import MappingProxyType
from typing import Any

from managed_ai_domain_sdk.contracts import EvidenceVerdict, PublicationIntent

from . import constituents
from ._common import (
    DOMAIN,
    GATE_STEP,
    PREDICATE,
    QUALIFICATION_FORMAT,
    as_verdict,
    digest,
    require,
)

CONTRACT = "publication-intent/1"
TARGETS = MappingProxyType({
    "supports": "qualified-claim-register",
    "contradicts": "claim-wording-findings",
})
_REGISTER_PIN_REF = re.compile(r"^.+@[0-9]+#[0-9a-f]{64}$")


def _checked_verdict(verdict: Any) -> tuple[EvidenceVerdict, str]:
    judged = as_verdict(verdict)
    require(judged.domain_id == DOMAIN, "verdict belongs to another domain")
    require(judged.predicate == PREDICATE, f"verdict predicate {judged.predicate!r} is not published here")
    require(judged.step_id == GATE_STEP, f"verdict step {judged.step_id!r} is not {GATE_STEP!r}")
    target = TARGETS.get(judged.outcome)
    require(target is not None, f"a {judged.outcome} verdict is not publishable")
    require(
        len(judged.evidence_refs) >= 1 and bool(_REGISTER_PIN_REF.match(judged.evidence_refs[0])),
        "verdict must pin its register at evidence_refs[0]",
    )
    trailing = judged.evidence_refs[1:]
    require(
        all(ref.startswith("smell:") for ref in trailing),
        "verdict trailing evidence_refs must be smell records",
    )
    if judged.outcome == "supports":
        require(not trailing, "a supporting verdict must carry no wording smells")
    elif judged.outcome == "contradicts":
        require(bool(trailing), "a contradicting verdict must carry at least one wording smell")
    return judged, target


def qualification_payload(verdict: Any) -> dict[str, Any]:
    """Return the canonical qualification payload whose digest PublicationIntent commits."""
    judged, _ = _checked_verdict(verdict)
    return {
        "format": QUALIFICATION_FORMAT,
        "verdict": judged.to_dict(),
        "verdict_digest": judged.digest(),
    }


def project(verdict: Any, ports: Any = None) -> PublicationIntent:
    if constituents.selected(ports):
        return constituents.project(verdict, ports)
    return _native_project(verdict, ports)


def _native_project(verdict: Any, ports: Any = None) -> PublicationIntent:
    """Return the PublicationIntent for one EvidenceVerdict. ``ports`` is unused."""
    del ports
    judged, target = _checked_verdict(verdict)
    verdict_digest = judged.digest()
    payload = {
        "format": QUALIFICATION_FORMAT,
        "verdict": judged.to_dict(),
        "verdict_digest": verdict_digest,
    }
    return PublicationIntent(
        domain_id=DOMAIN,
        verdict_digest=verdict_digest,
        target=target,
        payload_digest=digest(payload),
        labels={"outcome": judged.outcome, "predicate": judged.predicate, "step_id": judged.step_id},
    ).validate()
