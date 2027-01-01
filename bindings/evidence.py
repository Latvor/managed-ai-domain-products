"""Products evidence port: judge a wording-gate step result against its proposal.

``step_result`` is a ``products-claim-step-result/1`` object carrying the
proposal digest it answers, the step id, a ``status`` and the register text the
read step returned. The register must match the plan's pinned input byte for
byte. ``claim_wording_smells`` (``products_claim_gate.py``) decides the
outcome: no smells supports the register's wording, any smell contradicts it,
and a failed or empty step is insufficient. This port is pure.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from managed_ai_domain_sdk.contracts import EvidenceVerdict
from managed_ai_domain_sdk.types import DomainSdkError, sha256_bytes, strict_json_loads

from products_claim_gate import REGISTER_FORMAT, claim_wording_smells

from . import constituents
from ._common import (
    COMPILER,
    DOMAIN,
    GATE_OP,
    GATE_STEP,
    PREDICATE,
    READ_OP,
    READ_STEP,
    REGISTRATION_REF,
    SCOPE,
    STEP_RESULT_FORMAT,
    BindingRefusal,
    as_proposal,
    expect,
    require,
)

CONTRACT = "evidence-verdict/1"
PREDICATES = (PREDICATE, *constituents.PREDICATES)


def verify(step_result: Mapping[str, Any], proposal: Any, ports: Any = None) -> EvidenceVerdict:
    if constituents.selected(ports):
        return constituents.verify(step_result, proposal, ports)
    return _native_verify(step_result, proposal, ports)


def _native_verify(step_result: Mapping[str, Any], proposal: Any, ports: Any = None) -> EvidenceVerdict:
    """Return the EvidenceVerdict for one wording-gate result. ``ports`` is unused."""
    del ports
    proposed = as_proposal(proposal)
    require(proposed.domain_id == DOMAIN, "proposal belongs to another domain")
    require(proposed.compiler == COMPILER, "proposal uses an unexpected compiler")
    require(proposed.plan.scope == SCOPE, "proposal plan scope is not accepted")
    require(
        proposed.plan.registration_ref == REGISTRATION_REF,
        "proposal registration_ref is not accepted",
    )
    require(
        tuple((step.id, step.op) for step in proposed.plan.steps)
        == ((READ_STEP, READ_OP), (GATE_STEP, GATE_OP)),
        "proposal plan steps do not match the wording-gate plan",
    )
    expect(step_result, "format", STEP_RESULT_FORMAT, "step result")
    proposal_digest = proposed.digest()
    require(step_result.get("proposal_digest") == proposal_digest,
            "step result answers another proposal")
    step_id = step_result.get("step_id")
    require(step_id == GATE_STEP and any(step.id == step_id for step in proposed.plan.steps),
            "step result names no wording-gate step of this proposal")
    require(len(proposed.plan.inputs) == 1, "proposal pins exactly one register")
    (pin,) = proposed.plan.inputs

    text = step_result.get("register_text")
    if step_result.get("status") != "ok" or not isinstance(text, str) or not text:
        return EvidenceVerdict(DOMAIN, proposal_digest, step_id, PREDICATE, "insufficient").validate()

    raw = text.encode("utf-8")
    require(sha256_bytes(raw) == pin.sha256, "step result register differs from the pinned input")
    try:
        register = strict_json_loads(raw, label="register")
    except DomainSdkError as exc:
        raise BindingRefusal(str(exc)) from exc
    expect(register, "format", REGISTER_FORMAT, "register")
    smells = claim_wording_smells(register)
    refs = (f"{pin.ref}#{pin.sha256}", *(f"smell:{smell.code}:{smell.detail}" for smell in smells))
    return EvidenceVerdict(
        domain_id=DOMAIN,
        proposal_digest=proposal_digest,
        step_id=step_id,
        predicate=PREDICATE,
        outcome="contradicts" if smells else "supports",
        evidence_refs=refs,
    ).validate()
