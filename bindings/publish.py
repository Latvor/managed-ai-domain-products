"""Products publication port: project a claim-wording verdict to a publication intent.

A supporting verdict asks the receiver to publish a qualified claim register; a
contradicting verdict asks it to publish the wording findings. An insufficient
verdict is not publishable. The receiving platform performs the guarded commit;
this port only describes it.
"""

from __future__ import annotations

from typing import Any

from managed_ai_domain_sdk.contracts import PublicationIntent

from ._common import DOMAIN, PREDICATE, QUALIFICATION_FORMAT, as_verdict, digest, require

CONTRACT = "publication-intent/1"
TARGETS = {
    "supports": "qualified-claim-register",
    "contradicts": "claim-wording-findings",
}


def project(verdict: Any, ports: Any = None) -> PublicationIntent:
    """Return the PublicationIntent for one EvidenceVerdict. ``ports`` is unused."""
    del ports
    judged = as_verdict(verdict)
    require(judged.domain_id == DOMAIN, "verdict belongs to another domain")
    require(judged.predicate == PREDICATE, f"verdict predicate {judged.predicate!r} is not published here")
    target = TARGETS.get(judged.outcome)
    require(target is not None, f"a {judged.outcome} verdict is not publishable")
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
