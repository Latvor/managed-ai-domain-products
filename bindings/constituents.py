"""Host-selected, read-only Products constituent ports."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from managed_ai_domain_sdk.contracts import (
    EvidenceVerdict, ObservationEnvelope, PlanIR, PlanProposal, PlanStepIR, PublicationIntent,
)

from ._common import COMPILER, DOMAIN, EDITION, require

OP = "tool:products.assess"
TARGET = "products-assertion"
PREDICATES = ("products.promises/1", "products.travels/1", "products.realizes/1", "products.qualifies/1")
HANDLES = {"read_inventory", "authorized_plan", "matches_plan", "verify_occurrences", "bound_payload"}


@dataclass(frozen=True)
class Context:
    release: str
    receiver: str
    tenant: str
    purpose: str
    use: str
    predicate: str
    cut: str
    registry: str
    policy_epoch: str
    predecessor: int
    domain: str = DOMAIN
    profile: str = EDITION
    target: str = TARGET
    schema: str = "products-assertion/1"


@dataclass(frozen=True)
class Provider:
    """The host rechecks the unique registration and preceding chain at each call.

    authorize must compare the actual arguments with the authenticated call
    context and return the matching registration names, including duplicates.
    Handles are scoped to this context and never grant a write.
    """

    context: Context
    authorize: Callable
    handles: Mapping

    def __post_init__(self):
        object.__setattr__(self, "handles", MappingProxyType(dict(self.handles)))

    def check(self, step, *args):
        c = self.context
        require(isinstance(c, Context) and c.domain == DOMAIN and c.profile == EDITION
                and c.target == TARGET and c.schema == "products-assertion/1"
                and c.predicate in PREDICATES and type(c.predecessor) is int and c.predecessor >= 0
                and all(isinstance(v, str) and v.strip() for k, v in vars(c).items()
                        if k != "predecessor"), "invalid constituent registration")
        require(self.handles.keys() == HANDLES and all(callable(h) for h in self.handles.values())
                and callable(self.authorize) and self.authorize(c, step, *args) == (EDITION,),
                "unbound or ambiguous constituent context")
        return self.handles


def selected(ports):
    # Existing host providers retain their original positional and optional arguments.
    if isinstance(ports, Provider):
        return True
    require(ports is None or (callable(getattr(ports, "read_record", None))
            and not hasattr(ports, "context") and not any(hasattr(ports, key) for key in HANDLES)),
            "unregistered or mixed provider")
    return False


def observe(source_cut, ports):
    require(source_cut == ports.context.cut, "different source cut")
    handles = ports.check("observe", source_cut)
    pins, payload, gaps = handles["read_inventory"](DOMAIN, source_cut)
    pins = tuple(pins)
    keys = [(p.namespace, p.key) for p in pins]
    require(keys == sorted(set(keys)), "ambiguous inventory")
    return ObservationEnvelope(DOMAIN, source_cut, pins, payload, not gaps, " | ".join(gaps)).validate()


def propose(observation, ports):
    o = observation.validate()
    require(o.domain_id == DOMAIN and o.complete and o.pins and o.source_cut == ports.context.cut,
            "incomplete or crossed inventory")
    handles = ports.check("propose", o)
    scope, registration, limits = handles["authorized_plan"](o.digest())
    step = PlanStepIR("assess", OP, "pure", options={"observation": o.digest()})
    plan = PlanIR(DOMAIN, scope, registration, (step,), limits, inputs=o.pins,
                  returns=("assess",)).validate()
    return PlanProposal(DOMAIN, COMPILER, plan, o.digest()).validate()


def verify(step_result, proposal, ports):
    p = proposal.validate()
    expected = PlanStepIR("assess", OP, "pure", options={"observation": p.observation_digest})
    require(p.domain_id == p.plan.domain_id == DOMAIN and p.compiler == COMPILER
            and p.plan.inputs and p.plan.steps == (expected,) and p.plan.returns == ("assess",),
            "wrong assessment plan")
    handles = ports.check("verify", p, step_result)
    require(handles["matches_plan"](p, step_result, OP) is True, "assessment mismatch")
    predicate, outcome, refs = handles["verify_occurrences"](p, step_result)
    require(predicate == ports.context.predicate, "crossed family")
    return EvidenceVerdict(DOMAIN, p.digest(), "assess", predicate, outcome, tuple(refs)).validate()


def project(verdict, ports):
    v = verdict.validate()
    require(v.domain_id == DOMAIN and v.predicate == ports.context.predicate
            and v.step_id == "assess" and v.outcome in ("supports", "contradicts", "refines"),
            "unpublishable assessment")
    handles = ports.check("project", v)
    payload, predecessor = handles["bound_payload"](v)
    require(type(predecessor) is int and predecessor == ports.context.predecessor,
            "predecessor mismatch")
    return PublicationIntent(DOMAIN, v.digest(), TARGET, payload, predecessor).validate(
        allowed_targets=(TARGET,))
