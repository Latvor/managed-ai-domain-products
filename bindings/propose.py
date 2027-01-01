"""Products proposal port: lower an observed register to a compiler-neutral plan.

The plan reads the pinned register and runs the claim-wording gate over it.
It names the compiler declared in ``binding.json``; the receiving platform
selects and runs that compiler. This port is pure and never compiles.
"""

from __future__ import annotations

from types import MappingProxyType
from typing import Any

from managed_ai_domain_sdk.contracts import PlanIR, PlanLimits, PlanProposal, PlanStepIR

from products_claim_gate import REGISTER_FORMAT

from .intake import NATIVE_CUT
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
    as_observation,
    require,
)

CONTRACT = "plan-proposal/1"
CAPABILITIES = (
    MappingProxyType({"op": READ_OP, "effect": "read"}),
    MappingProxyType({"op": GATE_OP, "effect": "pure"}),
    MappingProxyType({"op": constituents.OP, "effect": "pure"}),
)


def propose(observation: Any, ports: Any = None) -> PlanProposal:
    if constituents.selected(ports):
        return constituents.propose(observation, ports)
    return _native_propose(observation, ports)


def _native_propose(observation: Any, ports: Any = None) -> PlanProposal:
    """Return the PlanProposal for one ObservationEnvelope. ``ports`` is unused."""
    del ports
    observed = as_observation(observation)
    require(observed.domain_id == DOMAIN, "observation belongs to another domain")
    require(observed.complete, "an incomplete observation is not proposable: "
            + observed.incomplete_reason)
    require(not observed.source_cut.startswith(NATIVE_CUT + "/"),
            "native observations are not wording proposals")
    require(len(observed.pins) == 1, "a Products observation pins exactly one register")
    (pin,) = observed.pins

    plan = PlanIR(
        domain_id=DOMAIN,
        scope=SCOPE,
        registration_ref=REGISTRATION_REF,
        steps=(
            PlanStepIR(
                id=READ_STEP,
                op=READ_OP,
                effect="read",
                inputs=(pin.ref,),
                options={"format": REGISTER_FORMAT, "sha256": pin.sha256},
                selector="register-bytes",
                result="register",
            ),
            PlanStepIR(
                id=GATE_STEP,
                op=GATE_OP,
                effect="pure",
                inputs=(READ_STEP,),
                options={"observation": observed.payload_digest, "predicate": PREDICATE},
                selector="claim-wording-smells",
                result="smells",
            ),
        ),
        limits=PlanLimits(nodes=4, steps=2),
        inputs=(pin,),
        returns=(GATE_STEP,),
    )
    return PlanProposal(
        domain_id=DOMAIN,
        compiler=COMPILER,
        plan=plan,
        observation_digest=observed.digest(),
        reason=f"check the claim wording of {pin.ref}",
    ).validate()
