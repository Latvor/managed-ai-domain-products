"""Conformance vectors for the Products motif-accrual/1 bridge against the pinned domain SDK."""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
from pathlib import Path
import sys

import pytest

from managed_ai_domain_sdk.contracts import ObservationPin
from managed_ai_domain_sdk.contracts.motif_accrual import (
    CERTIFIED,
    CONTRADICTED,
    FAIL,
    PASS,
    UNKNOWN,
    DistinguishingObservationSpec,
    HigherOrderMotifCertificate,
    LongitudinalAccrualRecord,
    MotifOccurrence,
    MotifQualificationGate,
    MotifRelation,
    WitnessAnchor,
    pool_records,
)

BINDINGS = Path(__file__).resolve().parents[1]


def _load_bridge(alias: str = "products_motif_accrual_bridge_test"):
    spec = importlib.util.spec_from_file_location(
        alias, BINDINGS / "__init__.py", submodule_search_locations=[str(BINDINGS)]
    )
    pkg = importlib.util.module_from_spec(spec)
    sys.modules[alias] = pkg
    spec.loader.exec_module(pkg)
    return importlib.import_module(alias + ".accrual_ledger_bridge")


bridge = _load_bridge()


def _sha(tag: str) -> str:
    return hashlib.sha256(tag.encode("utf-8")).hexdigest()


def _pin(tag: str, version: int = 1) -> ObservationPin:
    pin = ObservationPin(
        namespace="repo-managed-ai-domain-products",
        key=f"records/{tag}",
        version=version,
        sha256=_sha(tag),
    )
    pin.validate()
    return pin


def _anchor(tag: str, coord: str) -> WitnessAnchor:
    return WitnessAnchor(pin=_pin(tag), selector=coord)


def _occurrence(idx: int) -> MotifOccurrence:
    return MotifOccurrence(
        opportunity_id=f"opp-{idx}",
        independent_root=f"root-{idx}",
        roles={
            "promise": _anchor(f"promise-{idx}", f"route:/#{idx}"),
            "handoff": _anchor(f"handoff-{idx}", f"session:{idx}"),
            "return_route": _anchor(f"return-{idx}", f"route:/done#{idx}"),
        },
        relations=(
            MotifRelation("r_promise_handoff", "binds/1", "promise", "handoff", _anchor(f"rel1-{idx}", "e1")),
            MotifRelation("r_handoff_return", "resumes/1", "handoff", "return_route", _anchor(f"rel2-{idx}", "e2")),
        ),
    )


def _certificate(
    *,
    domain_id: str = "products",
    channel: str = "joint",
    returned_signature: str | None = None,
    occurrences: tuple[MotifOccurrence, ...] | None = None,
    recovery_tag: str = "custodian-recovery-0",
    blinded: bool = True,
    future_return: bool = True,
) -> HigherOrderMotifCertificate:
    claimed_sig = _sha("sig-claimed")
    rival_sig = _sha("sig-rival")
    summary = _sha("matched-summary")
    return HigherOrderMotifCertificate(
        domain_id=domain_id,
        family_id="journey_resume_drift",
        motif_edition="products-journey-resume-motif/1",
        regime="prod_auth_return",
        occurrences=occurrences if occurrences is not None else (_occurrence(1), _occurrence(2)),
        observation=DistinguishingObservationSpec(
            observation_id="obs_resume_1",
            rival_history="independent_marginals_no_handoff_swap",
            differs_in="join",
            channel=channel,
            required_relations=("r_promise_handoff", "r_handoff_return"),
            matched_summary_digest_claimed=summary,
            matched_summary_digest_rival=summary,
            predicted_outcome_claimed="resume_drift",
            predicted_outcome_rival="no_drift",
            expected_signature_claimed=claimed_sig,
            expected_signature_rival=rival_sig,
            ablated_outcomes={
                "r_promise_handoff": "ambiguous",
                "r_handoff_return": "ambiguous",
            },
            nominator_id="products-detector",
            custodian_id="independent-telemetry-custodian",
            recovery=_anchor(recovery_tag, "audit:0"),
            returned_signature=claimed_sig if returned_signature is None else returned_signature,
            blinded=blinded,
            future_return=future_return,
        ),
        claimed_strength="predictive",
        breaking_twin="scalar-matched non-drifting cohort",
        reopen_trigger="re-verify on next release edition",
        expiry="2027-01-01",
    )


def _record(
    *,
    domain_id: str = "products",
    window: str = "w1",
    sequence: int = 0,
    predecessor_digest: str | None = None,
    mature: bool = True,
    roster_n: int = 500,
    independent_roots: int = 500,
    issued: int = 160,
    wrong: int = 0,
    unknown: int = 0,
    null_n: int = 300,
    null_false_calls: int = 0,
    family_occurrences: int = 160,
    family_hits: int = 160,
    natural_sites: int = 200,
    proposed_natural_sites: int = 198,
    correction_reason: str = "",
) -> LongitudinalAccrualRecord:
    return LongitudinalAccrualRecord(
        domain_id=domain_id,
        family_id="journey_resume_drift",
        regime="prod_auth_return",
        window=window,
        generation=1,
        sequence=sequence,
        predecessor_digest=predecessor_digest,
        ledger_cut=(_pin(f"cut-{window}-{sequence}"),),
        mature=mature,
        roster_n=roster_n,
        independent_roots=independent_roots,
        issued=issued,
        wrong=wrong,
        unknown=unknown,
        null_n=null_n,
        null_false_calls=null_false_calls,
        family_occurrences=family_occurrences,
        family_hits=family_hits,
        natural_sites=natural_sites,
        proposed_natural_sites=proposed_natural_sites,
        correction_reason=correction_reason,
    )


def test_certificate_evaluation_certifies_contradicts_and_fails_closed():
    verdict = bridge.validate_and_evaluate_certificate(_certificate())
    assert verdict.status == CERTIFIED
    assert verdict.strength == "predictive"

    contradicted = bridge.validate_and_evaluate_certificate(
        _certificate(returned_signature=_sha("sig-rival"))
    )
    assert contradicted.status == CONTRADICTED

    scalar_only = bridge.validate_and_evaluate_certificate(_certificate(channel="scalar"))
    assert scalar_only.status == UNKNOWN
    assert "scalar_only_observation" in scalar_only.reasons

    single_root = bridge.validate_and_evaluate_certificate(
        _certificate(occurrences=(_occurrence(1),))
    )
    assert single_root.status == UNKNOWN
    assert "insufficient_independent_roots" in single_root.reasons

    with pytest.raises(bridge.AccrualBridgeError, match="domain_id"):
        bridge.validate_and_evaluate_certificate(_certificate(domain_id="code"))


def test_append_only_accrual_ledger_cas_replay_and_conflict():
    store = bridge.InMemoryAccrualStore()
    ed0 = _record(window="w1", sequence=0, predecessor_digest=None, mature=False, roster_n=100, independent_roots=100, issued=20, family_occurrences=20, family_hits=20, natural_sites=100, proposed_natural_sites=95)
    stored0, appended0 = bridge.record_accrual_edition(ed0, store)
    assert appended0 is True
    assert stored0.digest() == ed0.digest()

    # Identical replay is idempotent.
    replayed0, appended_again = bridge.record_accrual_edition(ed0, store)
    assert appended_again is False
    assert replayed0.digest() == ed0.digest()

    # Conflicting edition at same sequence is refused.
    fork0 = _record(window="w1", sequence=0, predecessor_digest=None, mature=False, roster_n=101, independent_roots=101, issued=20, family_occurrences=20, family_hits=20, natural_sites=101, proposed_natural_sites=95)
    with pytest.raises(bridge.AccrualConflictError, match="different digest"):
        bridge.record_accrual_edition(fork0, store)

    # Shrinking roster at edition 1 is refused.
    shrunk1 = _record(window="w1", sequence=1, predecessor_digest=ed0.digest(), mature=True, roster_n=99, independent_roots=99, issued=20, family_occurrences=20, family_hits=20, natural_sites=100, proposed_natural_sites=95)
    with pytest.raises(bridge.AccrualConflictError, match="shrank"):
        bridge.record_accrual_edition(shrunk1, store)

    # Valid edition 1 chains cleanly.
    ed1 = _record(window="w1", sequence=1, predecessor_digest=ed0.digest(), mature=True)
    stored1, appended1 = bridge.record_accrual_edition(ed1, store)
    assert appended1 is True
    assert store.head(bridge.stream_key(ed1)) == stored1

    # Foreign domain and pooled records are refused.
    with pytest.raises(bridge.AccrualBridgeError, match="domain_id"):
        bridge.record_accrual_edition(_record(domain_id="code"), store)
    pooled = pool_records([ed1], domain_id="products")
    with pytest.raises(bridge.AccrualBridgeError, match="pooled"):
        bridge.record_accrual_edition(pooled, store)


def test_per_domain_qualification_passes_and_fails_closed():
    gate = MotifQualificationGate(
        family_id="journey_resume_drift",
        regime="prod_auth_return",
        claimed_domains=("products",),
        required_windows=("w1", "w2"),
    )
    store = bridge.InMemoryAccrualStore()
    bridge.record_accrual_edition(_record(window="w1", sequence=0), store)

    # Missing w2 -> UNKNOWN.
    partial = bridge.qualify_products_accrual(gate, store)
    assert partial.claim_status == UNKNOWN
    assert partial.qualified_domains == ()

    # Adding mature passing w2 -> PASS.
    bridge.record_accrual_edition(_record(window="w2", sequence=0), store)
    passing = bridge.qualify_products_accrual(gate, store)
    assert passing.claim_status == PASS
    assert passing.qualified_domains == ("products",)

    # High wrong-call rate in a separate store -> FAIL.
    bad_store = bridge.InMemoryAccrualStore()
    bridge.record_accrual_edition(_record(window="w1", sequence=0, issued=120, wrong=40, family_hits=80), bad_store)
    bridge.record_accrual_edition(_record(window="w2", sequence=0, issued=120, wrong=40, family_hits=80), bad_store)
    failing = bridge.qualify_products_accrual(gate, bad_store)
    assert failing.claim_status == FAIL
    assert failing.qualified_domains == ()
