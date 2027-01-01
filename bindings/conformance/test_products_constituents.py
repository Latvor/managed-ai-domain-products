"""Exercise the registered route through all four public entry points."""

from dataclasses import replace

import pytest

from managed_ai_domain_sdk.contracts import ObservationPin, PlanLimits
from managed_ai_domain_sdk.types import DomainSdkError

from bindings import evidence, intake, propose, publish
from bindings.constituents import Context, EDITION, OP, PREDICATES, Provider, TARGET


@pytest.mark.parametrize("predicate", PREDICATES)
def test_context_chain(predicate):
    pin = ObservationPin("source", "records/route", 7, "a"*64)
    context = Context("release", "products", "tenant", "scope", "joint", predicate,
                      "cut", "registry", "policy", 0)
    calls = []

    def authorize(c, step, *args):
        calls.append(step)
        return (EDITION,) if c == context else ()

    handles = dict(read_inventory=lambda domain, cut: ([pin], "b"*64, []),
                   authorized_plan=lambda observed: ("products", "registered", PlanLimits(3, 1)),
                   matches_plan=lambda p, result, op: op == OP and result == p.digest(),
                   verify_occurrences=lambda p, result: (predicate, "supports", (pin.ref,)),
                   bound_payload=lambda verdict: ("c"*64, 0))
    provider = Provider(context, authorize, handles)
    observed = intake.observe("cut", provider)
    plan = propose.propose(observed, provider)
    verdict = evidence.verify(plan.digest(), plan, provider)
    intent = publish.project(verdict, provider)
    assert calls == ["observe", "propose", "verify", "project"]
    assert plan.plan.inputs == (pin,) and plan.plan.steps[0].op == OP
    assert intent.expected_version == 0 and intent.target == TARGET
    assert verdict.predicate == predicate and intent.verdict_digest == verdict.digest()
    crossed = replace(provider, context=replace(context, receiver="other"))
    for call in (lambda: propose.propose(observed, object()),
                 lambda: intake.observe("cut", crossed),
                 lambda: propose.propose(observed, crossed),
                 lambda: evidence.verify(plan.digest(), plan, crossed),
                 lambda: publish.project(verdict, crossed),
                 lambda: intake.observe("cut", handles),
                 lambda: intake.observe("cut", replace(provider, authorize=lambda *a: (EDITION, EDITION))),
                 lambda: intake.observe("other", provider),
                 lambda: propose.propose(replace(observed, complete=False, incomplete_reason="gap"), provider),
                 lambda: evidence.verify("other", plan, provider),
                 lambda: publish.project(replace(verdict, outcome="insufficient"), provider),
                 lambda: publish.project(verdict, replace(provider, handles=dict(
                     handles, bound_payload=lambda v: ("c"*64, True))))):
        with pytest.raises(DomainSdkError):
            call()
