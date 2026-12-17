"""Study #16 end-to-end loop vectors for Products recurring failure motifs.

One occurrence per Study #16 action (preregistration v725138, motif design v725348):

* UX resume-state drift after sign-in            -> PATCH_CODE
* reusable UX/accessibility invariant            -> ENCODE_KNOWLEDGE
* ambiguous checkout drop-off                    -> RUN_PROBE (then re-routed on the return)
* external pricing-policy boundary               -> ESCALATE

Each vector runs observe -> classify -> route -> verify_effect -> publish and checks causal-id
continuity. Mutation vectors forge, re-seal, splice, reorder and mis-route receipts and
require ``publish`` (or ``verify_effect``) to fail closed. The module is loaded by file
location; it must import only the standard library.
"""

from __future__ import annotations

import ast
import copy
import importlib.util
from pathlib import Path
import sys

import pytest

MODULE_PATH = Path(__file__).resolve().parents[1] / "self_improvement_loop.py"
MODULE_NAME = "products_self_improvement_loop_under_test"


def _load():
    spec = importlib.util.spec_from_file_location(MODULE_NAME, MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[MODULE_NAME] = module
    spec.loader.exec_module(module)
    return module


loop = _load()
Refusal = loop.LoopRefusal

DECIDED = "2026-12-04T12:00:00+00:00"
EXPIRES = "2026-12-18T12:00:00+00:00"
WORLDS = ("benign", "local", "structural")
INCUMBENT = {"benign": 0.0, "local": 1.68, "structural": 2.24}
EMPTY_REGISTRY = {"families": {}, "probed_roots": []}
POLICY_OWNER = "pricing-policy-council"
CONTAINMENT = "flag:pricing.annual-discount-banner=off"


# ---------------------------------------------------------------------------
# Fixtures: realistic Products occurrences and receiver terms
# ---------------------------------------------------------------------------


def _terms(receiver, **overrides):
    terms = {
        "format": loop.TERMS_FORMAT,
        "receiver": receiver,
        "owner": "products-journeys",
        "decided_at": DECIDED,
        "reopen_expires_at": EXPIRES,
        "reopen_event": "the next release edition of the receiver surface ships",
        "prior": {"benign": 0.3, "local": 0.4, "structural": 0.3},
        "incumbent_losses": dict(INCUMBENT),
        "patch": {
            "ref": "patch:return-route-preserves-selected-task",
            "losses": {"benign": 0.0, "local": 0.0, "structural": 2.24},
            "cost": 0.15,
            "authorized": True,
            "reversible_bounded": True,
        },
        "knowledge": {
            "horizon": 8,
            "cost": 2.0,
            "pass_probability": {"benign": 0.1, "local": 0.2, "structural": 0.8},
            "per_change_delta": {"benign": -0.8, "local": -0.8, "structural": 2.24},
            "capacity_remaining": 8,
            "authorized": True,
            "stop": "two held-out surfaces validate or one falsifier fires",
            "reopen": "a new surface edition violates the encoded invariant",
        },
        "probe": None,
        "remaining_budget": 1.0,
        "known_hazard": False,
        "containment": None,
    }
    terms.update(overrides)
    return terms


def _probe(**overrides):
    probe = {
        "name": "checkout-validation-receipt",
        "outcomes": ["validation_error", "none", "?"],
        "likelihood": {
            "benign": {"validation_error": 0.05, "none": 0.90, "?": 0.05},
            "local": {"validation_error": 0.85, "none": 0.10, "?": 0.05},
            "structural": {"validation_error": 0.05, "none": 0.90, "?": 0.05},
        },
        "acquisition": 0.02,
        "verification": 0.01,
        "delay": 0.01,
        "opportunity": 0.01,
        "registered_cap": 0.05,
        "unlocks_patch_on": "validation_error",
    }
    probe.update(overrides)
    return probe


def _occurrence(n, motif, receiver, surface, evidence, *, root=None):
    return {
        "format": loop.OCCURRENCE_FORMAT,
        "occurrence_id": f"occ-{n}",
        "root_id": root or f"root-{n}",
        "receiver": receiver,
        "surface": surface,
        "release": "build-2026.12.04-r7",
        "owner": "products-journeys",
        "observed_at": "2026-12-04T09:30:00+00:00",
        "causal_predecessors": [f"occ-{n}-alert"],
        "motif": motif,
        "evidence": evidence,
    }


def drift_case():
    occ = _occurrence(1, loop.MOTIF_RESUME_DRIFT, "products.sign-in-resume", "/billing/export", {
        "selected_task": "export-invoice",
        "resolved_task": "dashboard-home",
        "journey_token_pre": "jt-71",
        "journey_token_post": "jt-71",
        "promise_edition_pinned": True,
        "precondition": "identity handoff drops the return_to task parameter",
        "failing_readback_id": "readback-intended-job-missing-71",
        "near_miss_id": "near-miss-sso-resume-71",
    })
    return occ, _terms("products.sign-in-resume", probe=_probe(name="resume-route-trace", unlocks_patch_on=None))


def invariant_case():
    occ = _occurrence(2, loop.MOTIF_UX_INVARIANT, "products.dialog-accessibility", "/settings/team", {
        "predicate": "focus returns to the invoking control when a modal dialog closes",
        "occurrences": [
            {"occurrence_id": "occ-2a", "root_id": "root-2a", "surface": "/billing/plan"},
            {"occurrence_id": "occ-2b", "root_id": "root-2b", "surface": "/projects/share"},
        ],
        "rival": "three unrelated per-surface CSS regressions",
        "predicted_opposite": "a per-surface fix on one dialog leaves the others failing the predicate",
        "falsifier": "a dialog built on the shared primitive returns focus correctly",
    })
    return occ, _terms("products.dialog-accessibility")


def drop_off_case():
    occ = _occurrence(3, loop.MOTIF_FLOW_DROP_OFF, "products.checkout-flow", "/checkout/payment", {
        "funnel_snapshot_id": "funnel-2026-12-04-payment",
        "step": "payment-details-submit",
        "baseline_drop_rate": 0.18,
        "observed_drop_rate": 0.31,
        "rivals": ["price-comprehension", "silent-validation-error", "traffic-mix-shift"],
    })
    return occ, _terms("products.checkout-flow", probe=_probe())


def policy_case():
    occ = _occurrence(4, loop.MOTIF_POLICY_BOUNDARY, "products.pricing-page", "/pricing", {
        "policy_ref": "pricing-policy/annual-discount@2026-11",
        "policy_owner": POLICY_OWNER,
        "conflict_id": "conflict-annual-discount-banner-vs-invoice",
        "conflict": "the pricing page advertises 20% annual discount; the invoicing policy grants 15%",
    })
    return occ, _terms("products.pricing-page", known_hazard=True, containment=CONTAINMENT)


CASES = {
    "drift": (drift_case, loop.PATCH_CODE),
    "invariant": (invariant_case, loop.ENCODE_KNOWLEDGE),
    "drop_off": (drop_off_case, loop.PATCH_CODE),
    "policy": (policy_case, loop.ESCALATE),
}


def world(*, outcome="validation_error", patch_passes=True, validation_passes=True,
          ack_owner=None, containment_ref=CONTAINMENT):
    """The receiver's world: answers each route with an independent readback."""

    def readback(route):
        body, bound = route["body"], route["digest"]
        action = body["action"]
        if action == loop.PATCH_CODE:
            return {"kind": "patch_readback", "route_digest": bound, "readback_id": "readback-post-patch-1",
                    "patch_ref": body["plan"]["patch_ref"], "evidence_ids": ["rcpt-post-1", "rcpt-post-2"],
                    "failing_receiver_passes": patch_passes, "near_miss_passes": True,
                    "rollback_ref": "rollback:" + body["plan"]["patch_ref"]}
        if action == loop.ENCODE_KNOWLEDGE:
            return {"kind": "knowledge_validation", "route_digest": bound, "validation_id": "validation-holdout-1",
                    "family_key": body["plan"]["family_key"], "roots": ["root-holdout-1", "root-holdout-2"],
                    "evidence_ids": ["holdout-dialog-1", "holdout-dialog-2"], "falsifier_checked": True,
                    "passed": validation_passes}
        if action == loop.RUN_PROBE:
            return {"kind": "probe_return", "route_digest": bound, "probe": body["plan"]["probe"],
                    "receipt_id": "probe-receipt-1", "outcome": outcome, "spent": body["plan"]["max_spend"]}
        return {"kind": "escalation_ack", "route_digest": bound, "ack_id": "ack-1",
                "owner": ack_owner or body["plan"]["owner"], "containment_ref": containment_ref}

    return readback


def run(case, registry=EMPTY_REGISTRY, **world_options):
    occ, terms = case()
    result = loop.run_loop(occ, terms, registry, world(**world_options))
    return occ, terms, result


def publish(chain, occ, terms, registry=EMPTY_REGISTRY, published=None):
    return loop.publish(chain, occurrence=occ, terms=terms, registry=registry, published=published)


def reseal(chain, start):
    """Recompute digests and parent links from ``start`` on: a well-formed forgery."""
    for index in range(start, len(chain)):
        receipt = chain[index]
        receipt["seq"] = index
        receipt["parent"] = None if index == 0 else chain[index - 1]["digest"]
        receipt.pop("digest", None)
        receipt["digest"] = loop.digest(receipt)
    return chain


# ---------------------------------------------------------------------------
# Contract surface and import boundary
# ---------------------------------------------------------------------------


def test_describe_crosswalks_all_four_actions_to_the_preregistered_route_clauses():
    described = loop.describe()
    assert described["stages"] == ["observe", "classify", "route", "verify_effect", "publish"]
    assert {a: d["preregistration_route"] for a, d in described["actions"].items()} == {
        "PATCH_CODE": 0, "ENCODE_KNOWLEDGE": 1, "RUN_PROBE": 2, "ESCALATE": 3}
    assert {a: d["router_action"] for a, d in described["actions"].items()} == {
        "PATCH_CODE": "local_fix", "ENCODE_KNOWLEDGE": "open_deduplicated_study",
        "RUN_PROBE": "acquire_voi_signal", "ESCALATE": "keep_incumbent_with_reopen_trigger"}
    assert [d["terminal"] for d in described["actions"].values()] == [True, True, False, True]
    assert [(p["version"], p["key"].split("/")[1]) for p in described["design"]] == [
        (725138, "study16-continuous-domain-discovery-self-improvement-20261204"),
        (725348, "cross-domain-higher-order-motifs-and-data-accrual-20261204")]
    assert len(described["motifs"]) == 4


def _imports(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield node, [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            yield node, [("." * node.level) + (node.module or "")]


@pytest.mark.parametrize("path,allowed_extra", [
    (MODULE_PATH, set()),
    (Path(__file__), {"pytest"}),
])
def test_zero_platform_internal_imports(path, allowed_extra):
    stdlib = set(sys.stdlib_module_names) - {"site", "runpy"}
    seen = set()
    for node, names in _imports(path):
        for name in names:
            top = name.split(".", 1)[0]
            assert not name.startswith("."), f"{path.name}:{node.lineno} relative import {name}"
            assert top in stdlib or top in allowed_extra, f"{path.name}:{node.lineno} imports {name}"
            seen.add(top)
    assert not {"managed_ai_domain_sdk", "coord_ecosystem", "managed_ai_information", "managed_ai_etl"} & seen
    source = path.read_text(encoding="utf-8")
    # Kept in parts so this scan does not match its own source: the test file is itself one of the sources it reads.
    assert "sys." + "path" not in source and "PYTHON" + "PATH" not in source


def test_module_is_not_a_binding_port():
    path = MODULE_PATH.parent / "binding.json"
    if not path.is_file():  # the standalone edition keeps the full binding as an inert reference copy
        path = MODULE_PATH.parent.parent / "reference" / "full-domain" / "binding.reference.json"
    manifest = path.read_text(encoding="utf-8")
    assert "self_improvement_loop" not in manifest


# ---------------------------------------------------------------------------
# End-to-end: each Study #16 action on its Products motif
# ---------------------------------------------------------------------------


def test_resume_state_drift_routes_to_patch_code_and_retains_the_verified_patch():
    occ, terms, result = run(drift_case)
    chain, record = result.chain, result.publication.record
    assert [r["stage"] for r in chain] == ["observe", "classify", "route", "verify_effect"]
    classification, routed = chain[1]["body"], chain[2]["body"]
    assert classification["verdict"] == "LOCAL"
    assert classification["posterior"] == {"benign": 0.0, "local": 1.0, "structural": 0.0}
    assert routed["action"] == "PATCH_CODE" and routed["reason"] == "positive_net_patch_gain"
    assert routed["values"]["gain"]["patch"] == pytest.approx(1.68 - 0.15)
    assert routed["values"]["probe_net"] < 0  # a determinate posterior leaves nothing to buy
    assert routed["knowledge_blocker"] == "no_registered_inquiry"  # drift carries no rival/falsifier
    assert routed["plan"]["rollback_required"] and routed["plan"]["rollout"] == loop.ROLLOUT
    assert record["actions"] == ["PATCH_CODE"] and record["disposition"] == "retained"
    assert record["preregistration_route"] == 0 and result.publication.status == "new"


@pytest.mark.parametrize("gate", ["authorized", "reversible_bounded"])
def test_witnessed_drift_without_patch_authority_or_reversibility_escalates(gate):
    occ, terms = drift_case()
    terms["patch"][gate] = False
    result = loop.run_loop(occ, terms, EMPTY_REGISTRY, world())
    routed = result.chain[2]["body"]
    assert routed["action"] == "ESCALATE" and routed["reason"] == "no_safe_authorized_action"
    assert "patch" not in routed["values"]["gain"] and routed["plan"]["owner"] == "products-journeys"


def test_repeated_copies_of_one_root_cannot_encode_knowledge():
    occ, terms = invariant_case()
    for item in occ["evidence"]["occurrences"]:
        item["root_id"] = occ["root_id"]
    result = loop.run_loop(occ, terms, EMPTY_REGISTRY, world())
    classification, routed = result.chain[1]["body"], result.chain[2]["body"]
    assert classification["verdict"] == "AMBIGUOUS" and classification["lead_roots"] == ["root-2"]
    assert routed["knowledge_blocker"] == "fewer_than_two_independent_roots"
    assert routed["action"] == "ESCALATE" and "encode" not in routed["values"]["gain"]


def test_failed_patch_readback_is_rolled_back_not_retained():
    _, _, result = run(drift_case, patch_passes=False)
    assert result.publication.record["disposition"] == "rolled_back"


def test_reusable_accessibility_invariant_routes_to_encode_knowledge_once_per_family():
    occ, terms, result = run(invariant_case)
    chain, record = result.chain, result.publication.record
    classification, routed = chain[1]["body"], chain[2]["body"]
    assert classification["verdict"] == "STRUCTURAL"
    assert classification["lead_roots"] == ["root-2", "root-2a", "root-2b"]
    assert classification["patch_witness"] == {"known_precondition": False, "failing_receiver": False,
                                               "passing_near_miss": False}
    assert routed["action"] == "ENCODE_KNOWLEDGE" and "patch" not in routed["values"]["gain"]
    assert routed["values"]["gain"]["encode"] == pytest.approx(8 * 0.8 * 2.24 - 2.0)
    plan = routed["plan"]
    for field in ("rival", "predicted_opposite", "falsifier", "owner", "cost", "stop", "reopen"):
        assert plan[field]
    assert record["disposition"] == "accepted"
    assert result.publication.registry_after["families"] == {classification["family_key"]: "accepted"}

    # The same family seen again from a new root is never encoded twice.
    again = copy.deepcopy(occ)
    again["occurrence_id"], again["root_id"] = "occ-2-again", "root-2-again"
    rerun = loop.run_loop(again, terms, result.publication.registry_after, world())
    assert rerun.chain[2]["body"]["action"] == "ESCALATE"
    assert rerun.chain[2]["body"]["reason"] == "family_already_encoded"


@pytest.mark.parametrize("state,reason", [
    ("pending", "coalesced_into_pending_family"),
    ("negative", "parked_negative_family"),
    ("accepted", "family_already_encoded"),
])
def test_registered_family_coalesces_parks_or_stays_adopted(state, reason):
    occ, terms = invariant_case()
    family = loop.classify(loop.observe(occ), terms)["body"]["family_key"]
    registry = {"families": {family: state}, "probed_roots": []}
    result = loop.run_loop(occ, terms, registry, world())
    assert result.publication.record["actions"] == ["ESCALATE"]
    assert result.chain[2]["body"]["reason"] == reason
    assert result.publication.registry_after["families"] == {family: state}


def test_negative_validation_parks_the_family():
    _, _, result = run(invariant_case, validation_passes=False)
    assert result.publication.record["disposition"] == "negative"
    assert list(result.publication.registry_after["families"].values()) == ["negative"]


def _independent_evsi(posterior, terms):
    """Independent judge: EVSI of the drop-off probe with keep vs. a patch unlocked on its return."""
    probe, patch = terms["probe"], terms["patch"]
    keep = INCUMBENT
    fix = {w: patch["losses"][w] + patch["cost"] for w in WORLDS}
    now = sum(posterior[w] * keep[w] for w in WORLDS)
    after = 0.0
    for y in probe["outcomes"]:
        joint = {w: posterior[w] * probe["likelihood"][w][y] for w in WORLDS}
        options = [keep, fix] if y == probe["unlocks_patch_on"] else [keep]
        after += min(sum(joint[w] * o[w] for w in WORLDS) for o in options)
    return now - after


def test_ambiguous_drop_off_runs_a_probe_then_patches_on_the_unlocking_return():
    occ, terms, result = run(drop_off_case)
    chain, record = result.chain, result.publication.record
    assert [r["stage"] for r in chain] == ["observe", "classify", "route", "verify_effect", "route",
                                           "verify_effect"]
    assert chain[1]["body"]["verdict"] == "AMBIGUOUS"
    probe_route = chain[2]["body"]
    assert probe_route["action"] == "RUN_PROBE" and probe_route["reason"] == "positive_net_voi"
    evsi = _independent_evsi(terms["prior"], terms)
    assert probe_route["values"]["probe_evsi"] == pytest.approx(evsi, abs=1e-9)
    assert probe_route["values"]["probe_net"] == pytest.approx(evsi - 0.05, abs=1e-9)
    effect = chain[3]["body"]["effect"]
    assert effect["witnessed"] and effect["posterior"]["local"] == pytest.approx(0.34 / 0.37)
    assert chain[4]["body"]["action"] == "PATCH_CODE" and chain[4]["body"]["probed"]
    assert record["actions"] == ["RUN_PROBE", "PATCH_CODE"] and record["spent"] == pytest.approx(0.03)
    assert result.publication.registry_after["probed_roots"] == ["root-3"]


@pytest.mark.parametrize("outcome", ["none", "?"])
def test_non_unlocking_or_missing_probe_return_escalates_without_a_second_purchase(outcome):
    occ, terms, result = run(drop_off_case, outcome=outcome)
    record, final = result.publication.record, result.chain[4]["body"]
    assert record["actions"] == ["RUN_PROBE", "ESCALATE"]
    assert final["reason"] == "no_safe_authorized_action" and final["values"]["probe_net"] is None
    assert not result.chain[3]["body"]["effect"]["witnessed"]
    if outcome == "?":
        assert result.chain[3]["body"]["effect"]["posterior"] == pytest.approx(terms["prior"])


def test_probe_is_bought_at_most_once_per_causal_root():
    occ, terms = drop_off_case()
    result = loop.run_loop(occ, terms, {"families": {}, "probed_roots": ["root-3"]}, world())
    assert result.publication.record["actions"] == ["ESCALATE"]
    assert result.chain[2]["body"]["values"]["probe_evsi"] is None


def test_probe_over_budget_is_not_bought():
    occ, terms = drop_off_case()
    terms["remaining_budget"] = 0.02
    result = loop.run_loop(occ, terms, EMPTY_REGISTRY, world())
    assert result.publication.record["actions"] == ["ESCALATE"]


def test_overpriced_probe_escalates_as_acquisition_fails_price():
    occ, terms = drop_off_case()
    terms["probe"] = _probe(opportunity=1.0, registered_cap=0.05)
    result = loop.run_loop(occ, terms, EMPTY_REGISTRY, world())
    assert result.chain[2]["body"]["reason"] == "acquisition_fails_price"


def test_external_pricing_policy_boundary_escalates_with_containment_even_if_terms_claim_authority():
    occ, terms, result = run(policy_case)
    classification, routed = result.chain[1]["body"], result.chain[2]["body"]
    assert terms["patch"]["authorized"] and classification["verdict"] == "EXTERNAL"
    assert classification["authority"] == {"patch": False, "knowledge": False, "owner": POLICY_OWNER}
    assert routed["action"] == "ESCALATE" and routed["reason"] == "no_safe_authorized_action"
    plan = routed["plan"]
    assert plan["owner"] == POLICY_OWNER and plan["containment"] == CONTAINMENT
    assert plan["expires_at"] == EXPIRES and plan["reopen_event"] and "remains open" in plan["residual"]
    assert result.publication.record["disposition"] == "parked"
    assert result.publication.record["preregistration_route"] == 3


def test_escalation_ack_from_another_owner_or_without_containment_fails_closed():
    with pytest.raises(Refusal, match="someone other than its owner"):
        run(policy_case, ack_owner="products-journeys")
    with pytest.raises(Refusal, match="contained before parking"):
        run(policy_case, containment_ref=None)


# ---------------------------------------------------------------------------
# Causal-id continuity and replay
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(CASES))
def test_causal_id_continuity_across_every_stage(name):
    occ, terms, result = run(CASES[name][0])
    chain, publication = result.chain, result.publication
    cause = "cause:" + loop.digest(loop.normalize_occurrence(occ))
    full = [*chain, publication.receipt]
    assert [r["seq"] for r in full] == list(range(len(full)))
    assert {r["cause_id"] for r in full} == {cause} and {r["root_id"] for r in full} == {occ["root_id"]}
    assert [r["parent"] for r in full] == [None, *(r["digest"] for r in full[:-1])]
    for verified in (r for r in chain if r["stage"] == "verify_effect"):
        routed = chain[verified["seq"] - 1]
        assert verified["body"]["route_digest"] == routed["digest"] == verified["body"]["readback"]["route_digest"]
    record = publication.record
    assert record["key"] == loop.PUBLICATION_PREFIX + cause and record["cause_id"] == cause
    assert record["receipt_digests"] == [r["digest"] for r in chain]
    assert record["terminal_action"] == CASES[name][1]
    assert publication.receipt["body"]["record_digest"] == loop.digest(record)


@pytest.mark.parametrize("name", sorted(CASES))
def test_repeated_alert_replays_identically_and_publication_is_absent_only(name):
    occ, terms, first = run(CASES[name][0])
    _, _, second = run(CASES[name][0])
    assert loop.canonical(list(first.chain)) == loop.canonical(list(second.chain))
    assert first.publication.record == second.publication.record
    key, record_digest = first.publication.record["key"], first.publication.receipt["body"]["record_digest"]
    replay = publish(list(first.chain), occ, terms, published={key: record_digest})
    assert replay.status == "replayed" and replay.record == first.publication.record
    with pytest.raises(Refusal, match="absent-only"):
        publish(list(first.chain), occ, terms, published={key: "0" * 64})


# ---------------------------------------------------------------------------
# Mutation vectors: forged receipts fail closed
# ---------------------------------------------------------------------------


def _set(index, path, value, *, resealed=True):
    def mutate(chain, other):
        target = chain[index]
        for part in path[:-1]:
            target = target[part]
        target[path[-1]] = value
        return reseal(chain, index) if resealed else chain
    return mutate


def _swap_order(chain, other):
    chain[2], chain[3] = chain[3], chain[2]
    return reseal(chain, 2)


def _splice_other_cause(chain, other):
    chain[3] = copy.deepcopy(other[3])
    return reseal(chain, 3)


def _drop_terminal(chain, other):
    return chain[:-1]


def _append_extra(chain, other):
    chain.append(copy.deepcopy(chain[-1]))
    return reseal(chain, len(chain) - 1)


def _break_parent(chain, other):
    chain[4]["parent"] = chain[2]["digest"]
    chain[4].pop("digest")
    chain[4]["digest"] = loop.digest(chain[4])
    return chain


def _forge_probe_outcome_and_effect(chain, other):
    readback = chain[3]["body"]["readback"]
    readback["outcome"] = "none"
    return reseal(chain, 3)


def _forge_patch_effect(chain, other):
    chain[5]["body"]["effect"]["disposition"] = "rolled_back"
    return reseal(chain, 5)


def _rebind_readback(chain, other):
    chain[5]["body"]["readback"]["route_digest"] = chain[2]["digest"]
    return reseal(chain, 5)


FORGERIES = {
    "body_tamper_without_reseal": _set(2, ("body", "posterior", "local"), 0.99, resealed=False),
    "digest_overwritten": _set(1, ("digest",), "0" * 64, resealed=False),
    "classify_verdict_resealed": _set(1, ("body", "verdict"), "LOCAL"),
    "classify_posterior_resealed": _set(1, ("body", "posterior"), {"benign": 0.0, "local": 1.0, "structural": 0.0}),
    "classify_witness_resealed": _set(1, ("body", "patch_witness", "known_precondition"), True),
    "route_reason_resealed": _set(2, ("body", "reason"), "uncertainty_cannot_change_action"),
    "route_values_resealed": _set(4, ("body", "values", "gain", "patch"), 9.0),
    "route_terms_digest_resealed": _set(2, ("body", "terms_digest"), "f" * 64),
    "cause_id_swapped": _set(3, ("cause_id",), "cause:" + "1" * 64),
    "root_id_swapped": _set(3, ("root_id",), "root-elsewhere"),
    "stages_reordered": _swap_order,
    "receipt_spliced_from_other_cause": _splice_other_cause,
    "terminal_effect_dropped": _drop_terminal,
    "receipt_appended_after_terminal": _append_extra,
    "parent_link_broken": _break_parent,
    "probe_outcome_forged": _forge_probe_outcome_and_effect,
    "patch_effect_disposition_forged": _forge_patch_effect,
    "readback_rebound_to_other_route": _rebind_readback,
    "probe_spend_understated": _set(3, ("body", "effect", "spent"), 0.0),
}


@pytest.mark.parametrize("name", sorted(FORGERIES))
def test_forged_receipts_fail_closed_at_publish(name):
    occ, terms, result = run(drop_off_case)
    _, _, other = run(drift_case)
    forged = FORGERIES[name](copy.deepcopy(list(result.chain)), list(other.chain))
    assert loop.canonical(forged) != loop.canonical(list(result.chain))
    with pytest.raises(Refusal):
        publish(forged, occ, terms)


@pytest.mark.parametrize("name,message", [
    ("body_tamper_without_reseal", "digest does not match"),
    ("digest_overwritten", "digest does not match"),
    ("cause_id_swapped", "belongs to another cause"),
    ("root_id_swapped", "another causal root"),
    ("parent_link_broken", "does not chain to its predecessor"),
    ("stages_reordered", "diverges from its re-derivation|follow"),
])
def test_chain_integrity_refusals_name_the_broken_link(name, message):
    occ, terms, result = run(drop_off_case)
    forged = FORGERIES[name](copy.deepcopy(list(result.chain)), [])
    with pytest.raises(Refusal, match=message):
        publish(forged, occ, terms)


@pytest.mark.parametrize("name,message", [
    ("body_tamper_without_reseal", "digest does not match"),
    ("cause_id_swapped", "belongs to another cause"),
    ("parent_link_broken", "does not chain to its predecessor"),
])
def test_step_functions_refuse_a_broken_chain_before_routing(name, message):
    occ, terms, result = run(drop_off_case)
    forged = FORGERIES[name](copy.deepcopy(list(result.chain)), [])
    prefix = forged[:5] if name != "body_tamper_without_reseal" else forged[:4]
    step = loop.verify_effect if prefix[-1]["stage"] == "route" else loop.route
    args = (prefix, world()(prefix[-1]), terms, EMPTY_REGISTRY) if step is loop.verify_effect else (
        prefix, terms, EMPTY_REGISTRY)
    with pytest.raises(Refusal, match=message):
        step(*args)


@pytest.mark.parametrize("swap", ["terms", "registry", "occurrence"])
def test_publish_rederives_from_the_receivers_own_inputs(swap):
    occ, terms, result = run(drop_off_case)
    registry = EMPTY_REGISTRY
    if swap == "terms":
        terms = copy.deepcopy(terms)
        terms["patch"]["cost"] = 0.0
    elif swap == "registry":
        registry = {"families": {}, "probed_roots": ["root-3"]}
    else:
        occ = copy.deepcopy(occ)
        occ["evidence"]["observed_drop_rate"] = 0.32
    with pytest.raises(Refusal):
        publish(list(result.chain), occ, terms, registry)


# ---------------------------------------------------------------------------
# Mutation vectors: wrong-action routing fails closed
# ---------------------------------------------------------------------------

WRONG_ROUTES = [(name, wrong) for name in sorted(CASES) for wrong in loop.ACTIONS
                if wrong != CASES[name][1]]


@pytest.mark.parametrize("name,wrong", WRONG_ROUTES)
def test_wrong_action_on_terminal_route_fails_closed(name, wrong):
    occ, terms, result = run(CASES[name][0])
    chain = copy.deepcopy(list(result.chain))
    terminal_route = len(chain) - 2
    chain[terminal_route]["body"]["action"] = wrong
    chain[-1]["body"]["action"] = wrong
    reseal(chain, terminal_route)
    with pytest.raises(Refusal, match="diverges from its re-derivation"):
        publish(chain, occ, terms)


FIRST_ROUTE = {"drift": loop.PATCH_CODE, "invariant": loop.ENCODE_KNOWLEDGE, "drop_off": loop.RUN_PROBE,
               "policy": loop.ESCALATE}
WRONG_READBACKS = [(name, wrong) for name in sorted(CASES) for wrong in loop.ACTIONS if wrong != FIRST_ROUTE[name]]


@pytest.mark.parametrize("name,wrong", WRONG_READBACKS)
def test_readback_for_another_action_is_refused_at_verify_effect(name, wrong):
    occ, terms = CASES[name][0]()
    chain = [loop.observe(occ)]
    chain.append(loop.classify(chain[0], terms))
    chain.append(loop.route(chain, terms, EMPTY_REGISTRY))
    routed = chain[-1]
    assert routed["body"]["action"] == FIRST_ROUTE[name]
    impostor = copy.deepcopy(routed)
    impostor["body"]["action"] = wrong
    impostor["body"]["plan"] = {"patch_ref": "patch:x", "family_key": "family:x", "probe": "p", "max_spend": 0.0,
                                "owner": "someone"}
    readback = world()(impostor)
    readback["route_digest"] = routed["digest"]
    with pytest.raises(Refusal, match=r"needs a \w+ readback"):
        loop.verify_effect(chain, readback, terms, EMPTY_REGISTRY)


def test_probe_route_cannot_be_published_as_a_terminal_action():
    occ, terms, result = run(drop_off_case)
    with pytest.raises(Refusal):
        publish(list(result.chain[:4]), occ, terms)


# ---------------------------------------------------------------------------
# Independence of confirming evidence and input validation
# ---------------------------------------------------------------------------


def _verify_first_route(case, mutate):
    occ, terms = case()
    chain = [loop.observe(occ)]
    chain.append(loop.classify(chain[0], terms))
    chain.append(loop.route(chain, terms, EMPTY_REGISTRY))
    readback = world()(chain[-1])
    mutate(readback)
    return loop.verify_effect(chain, readback, terms, EMPTY_REGISTRY)


def test_patch_readback_reusing_nominating_evidence_is_refused():
    with pytest.raises(Refusal, match="same evidence cannot confirm"):
        _verify_first_route(drift_case, lambda rb: rb["evidence_ids"].append("near-miss-sso-resume-71"))


def test_knowledge_validation_on_nominating_roots_is_refused():
    with pytest.raises(Refusal, match="not independent"):
        _verify_first_route(invariant_case, lambda rb: rb["roots"].append("root-2a"))


def test_knowledge_cannot_be_encoded_before_its_falsifier_is_checked():
    with pytest.raises(Refusal, match="falsifier"):
        _verify_first_route(invariant_case, lambda rb: rb.update(falsifier_checked=False))


def test_probe_return_outside_registered_outcomes_or_overspent_is_refused():
    with pytest.raises(Refusal, match="not a registered outcome"):
        _verify_first_route(drop_off_case, lambda rb: rb.update(outcome="maybe"))
    with pytest.raises(Refusal, match="more than registered"):
        _verify_first_route(drop_off_case, lambda rb: rb.update(spent=0.5))


@pytest.mark.parametrize("field,value,message", [
    ("prior", {"benign": 0.5, "local": 0.5, "structural": 0.5}, "sum to 1"),
    ("reopen_expires_at", DECIDED, "expire after"),
    ("known_hazard", True, "containment"),
    ("probe", _probe(outcomes=["validation_error", "none"]), "'\\?' branch"),
    ("probe", _probe(unlocks_patch_on="?"), "missing return"),
])
def test_invalid_terms_are_refused(field, value, message):
    occ, terms = drop_off_case()
    terms[field] = value
    if field == "probe" and value["outcomes"] == ["validation_error", "none"]:
        for row in value["likelihood"].values():
            row.pop("?")
    with pytest.raises(Refusal, match=message):
        loop.run_loop(occ, terms, EMPTY_REGISTRY, world())


def test_terms_for_another_receiver_are_refused():
    occ, _ = drift_case()
    _, other_terms = policy_case()
    with pytest.raises(Refusal, match="another receiver"):
        loop.classify(loop.observe(occ), other_terms)
