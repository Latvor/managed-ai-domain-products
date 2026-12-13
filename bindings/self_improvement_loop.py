"""Products self-improvement loop: observe -> classify -> route -> verify_effect -> publish.

Study #16 preregistration (``study/study16-continuous-domain-discovery-self-improvement-
20261204/preregistration``, v725138) freezes four route clauses for one eligible receiver
operation. This module binds them to Products recurring failure motifs (motif design
``study/cross-domain-higher-order-motifs-and-data-accrual-20261204/design``, v725348) under
four action names:

``PATCH_CODE``        route[0] "fix locally": a known precondition, a failing receiver, a
                      passing near miss and a reversible, bounded, authorized patch.
``ENCODE_KNOWLEDGE``  route[1] "open one deduplicated inquiry": a reusable invariant seen on
                      at least two independent causal roots is registered once per family
                      key, with rival, predicted opposite result, falsifier, owner, cost,
                      stop and reopen conditions, then validated on held-out roots.
``RUN_PROBE``         route[2] "buy a missing observation first": only when gross EVSI
                      exceeds acquisition + verification + delay + opportunity cost, at
                      most once per causal root; the actual return is re-routed.
``ESCALATE``          route[3] "keep or park with owner, expiry and objective reopening
                      event": when no safe authorized action exists, acquisition fails its
                      price or uncertainty cannot change the action. A residual obligation
                      persists and a known hazard still receives containment.

Products motifs and their classifier verdicts:

* ``products.promise-resume-target-drift`` - sign-in resumes default task B instead of the
  promised task A. ``LOCAL`` when the journey token bridges the handoff, the promise is
  pinned and a failing readback, a passing near miss and a named precondition exist.
* ``products.ux-accessibility-invariant`` - one predicate (for example "focus returns to the
  invoking control") fails on several surfaces. ``STRUCTURAL`` with >= 2 distinct roots on
  >= 2 distinct surfaces.
* ``products.user-flow-drop-off`` - a funnel step loses users with several rival
  explanations. Always ``AMBIGUOUS``: an alert supplies no mechanism and no denominator.
* ``products.external-policy-boundary`` - the failure sits on a product/pricing policy owned
  outside Products. ``EXTERNAL``: no Products patch or encoding is authorized.

Decision rule (deterministic FP64, every compared value rounded to ten decimals, strict
positivity), over worlds ``benign``, ``local`` and ``structural``::

    E[L_o]      = sum_w p(w) * L_o(w)
    L_patch(w)  = patched loss(w) + patch cost
    L_encode(w) = L_keep(w) - K * a_w * d_w + encoding cost
    EVSI        = min_o E[L_o] - sum_y min_{o feasible after y} sum_w p(w) P(y|w) L_o(w)

1. ``RUN_PROBE`` when the probe fits its cap and the remaining budget, this root has not
   been probed, and EVSI - price > 0.
2. Otherwise ``PATCH_CODE`` or ``ENCODE_KNOWLEDGE`` with the strictly highest positive gain
   over keeping the incumbent (ties: patch, then encode).
3. Otherwise ``ESCALATE``.

Causal continuity: every receipt carries the same ``cause_id`` (sha256 of the normalized
occurrence) and ``root_id``, a contiguous ``seq`` and the ``parent`` digest of the previous
receipt. ``publish`` re-derives the whole chain from the occurrence, the receiver's own
terms and registry, and the external readbacks recorded in it; any forged, re-sealed,
reordered, truncated or wrongly routed receipt fails closed with ``LoopRefusal``. The same
evidence can never both nominate and confirm an effect.

Everything is pure standard-library Python: no I/O, storage, network or platform import.
The caller supplies readbacks and applies ``registry_after``. This module is not a
``domain-binding/1`` port and is not listed in ``binding.json``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
import copy
from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
import math
from typing import Any

LOOP_FORMAT = "products-self-improvement-loop/1"
OCCURRENCE_FORMAT = "products-recurring-failure-occurrence/1"
TERMS_FORMAT = "products-self-improvement-terms/1"
RECEIPT_FORMAT = "products-self-improvement-receipt/1"
PUBLICATION_FORMAT = "products-self-improvement-publication/1"
PUBLICATION_PREFIX = "products/self-improvement/"

DESIGN_PINS: tuple[dict[str, Any], ...] = (
    {
        "namespace": "oulipoly-research-studies",
        "key": "study/study16-continuous-domain-discovery-self-improvement-20261204/preregistration",
        "version": 725138,
        "sha256": "506af9259f196047a779def80ad044a3a0feee3691cd04689100cdd22398ec34",
        "uses": "four route clauses, decision rule, feedback and replay controls",
    },
    {
        "namespace": "oulipoly-research-studies",
        "key": "study/cross-domain-higher-order-motifs-and-data-accrual-20261204/design",
        "version": 725348,
        "sha256": "b9341ecde3ff391263942502ad81c8cb37d275d599b136cdd0f6279ccb4761c1",
        "uses": "Products resume-drift motif, receiver unit, information boundary",
    },
)

PATCH_CODE = "PATCH_CODE"
ENCODE_KNOWLEDGE = "ENCODE_KNOWLEDGE"
RUN_PROBE = "RUN_PROBE"
ESCALATE = "ESCALATE"
ACTIONS: tuple[str, ...] = (PATCH_CODE, ENCODE_KNOWLEDGE, RUN_PROBE, ESCALATE)
TERMINAL_ACTIONS = frozenset({PATCH_CODE, ENCODE_KNOWLEDGE, ESCALATE})

#: Action -> (v725138 ``loop.route`` index, SDK ``self-improvement-router/1`` action name).
PREREGISTRATION_ROUTES: dict[str, tuple[int, str]] = {
    PATCH_CODE: (0, "local_fix"),
    ENCODE_KNOWLEDGE: (1, "open_deduplicated_study"),
    RUN_PROBE: (2, "acquire_voi_signal"),
    ESCALATE: (3, "keep_incumbent_with_reopen_trigger"),
}

STAGES: tuple[str, ...] = ("observe", "classify", "route", "verify_effect", "publish")
WORLDS: tuple[str, ...] = ("benign", "local", "structural")
MISSING_OUTCOME = "?"
DECISION_PLACES = 10
PROBABILITY_TOLERANCE = 1e-9

MOTIF_RESUME_DRIFT = "products.promise-resume-target-drift"
MOTIF_UX_INVARIANT = "products.ux-accessibility-invariant"
MOTIF_FLOW_DROP_OFF = "products.user-flow-drop-off"
MOTIF_POLICY_BOUNDARY = "products.external-policy-boundary"
MOTIFS: tuple[str, ...] = (
    MOTIF_RESUME_DRIFT,
    MOTIF_UX_INVARIANT,
    MOTIF_FLOW_DROP_OFF,
    MOTIF_POLICY_BOUNDARY,
)

VERDICT_LOCAL = "LOCAL"
VERDICT_STRUCTURAL = "STRUCTURAL"
VERDICT_BENIGN = "BENIGN"
VERDICT_AMBIGUOUS = "AMBIGUOUS"
VERDICT_EXTERNAL = "EXTERNAL"
COLLAPSED_WORLD = {VERDICT_LOCAL: "local", VERDICT_STRUCTURAL: "structural", VERDICT_BENIGN: "benign"}

REASON_POSITIVE_NET_VOI = "positive_net_voi"
REASON_POSITIVE_PATCH_GAIN = "positive_net_patch_gain"
REASON_POSITIVE_ENCODE_GAIN = "positive_net_encode_gain"
REASON_ACQUISITION_FAILS_PRICE = "acquisition_fails_price"
REASON_NO_SAFE_AUTHORIZED_ACTION = "no_safe_authorized_action"
REASON_UNCERTAINTY_CANNOT_CHANGE_ACTION = "uncertainty_cannot_change_action"
REASON_FAMILY = {
    "pending": "coalesced_into_pending_family",
    "negative": "parked_negative_family",
    "accepted": "family_already_encoded",
}
REGISTRY_STATES: tuple[str, ...] = ("pending", "negative", "accepted")

READBACK_KIND = {
    PATCH_CODE: "patch_readback",
    ENCODE_KNOWLEDGE: "knowledge_validation",
    RUN_PROBE: "probe_return",
    ESCALATE: "escalation_ack",
}
ROLLOUT = "shadow -> bounded reversible comparison -> independently verified effect -> retain or roll back"


class LoopRefusal(ValueError):
    """An input, receipt or readback is not acceptable; nothing is produced."""


# ---------------------------------------------------------------------------
# Canonical form and field checks
# ---------------------------------------------------------------------------


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def _require(condition: Any, message: str) -> None:
    if not condition:
        raise LoopRefusal(message)


def _mapping(value: Any, name: str) -> Mapping[str, Any]:
    _require(isinstance(value, Mapping), f"{name} must be an object")
    return value


def _fields(value: Any, name: str, required: set[str], optional: frozenset[str] = frozenset()) -> Mapping[str, Any]:
    doc = _mapping(value, name)
    missing = required - set(doc)
    unknown = set(doc) - required - optional
    _require(not missing, f"{name} is missing {sorted(missing)}")
    _require(not unknown, f"{name} has unknown fields {sorted(unknown)}")
    return doc


def _text(value: Any, name: str) -> str:
    _require(isinstance(value, str) and value.strip() != "", f"{name} must be a non-empty string")
    return value


def _optional_text(value: Any, name: str) -> str | None:
    return None if value is None else _text(value, name)


def _flag(value: Any, name: str) -> bool:
    _require(isinstance(value, bool), f"{name} must be a boolean")
    return value


def _number(value: Any, name: str, *, minimum: float | None = None) -> float:
    _require(not isinstance(value, bool) and isinstance(value, (int, float)), f"{name} must be a number")
    _require(math.isfinite(value), f"{name} must be finite")
    _require(minimum is None or value >= minimum, f"{name} must be >= {minimum}")
    return float(value)


def _probability(value: Any, name: str) -> float:
    number = _number(value, name, minimum=0.0)
    _require(number <= 1.0, f"{name} must be <= 1")
    return number


def _integer(value: Any, name: str, *, minimum: int) -> int:
    _require(not isinstance(value, bool) and isinstance(value, int) and value >= minimum,
             f"{name} must be an integer >= {minimum}")
    return value


def _ids(value: Any, name: str, *, minimum: int = 0) -> list[str]:
    _require(isinstance(value, Sequence) and not isinstance(value, (str, bytes)), f"{name} must be a list")
    items = [_text(item, f"{name}[]") for item in value]
    _require(len(set(items)) == len(items), f"{name} must not repeat an id")
    _require(len(items) >= minimum, f"{name} needs at least {minimum} ids")
    return sorted(items)


def _world_vector(value: Any, name: str, *, probabilities: bool = False) -> dict[str, float]:
    doc = _mapping(value, name)
    _require(set(doc) == set(WORLDS), f"{name} must name exactly the worlds {WORLDS}")
    check = _probability if probabilities else _number
    return {world: check(doc[world], f"{name}.{world}") for world in WORLDS}


def _instant(value: Any, name: str) -> datetime:
    try:
        moment = datetime.fromisoformat(_text(value, name))
    except ValueError:
        raise LoopRefusal(f"{name} must be an ISO-8601 instant") from None
    _require(moment.tzinfo is not None, f"{name} must carry a UTC offset")
    return moment


def _rounded(value: float) -> float:
    return round(value, DECISION_PLACES) + 0.0


# ---------------------------------------------------------------------------
# Receiver terms and registry
# ---------------------------------------------------------------------------


def normalize_terms(doc: Any) -> dict[str, Any]:
    """Validate the receiver's declared economics and authority (``products-self-improvement-terms/1``)."""
    terms = _fields(doc, "terms", {
        "format", "receiver", "owner", "decided_at", "reopen_expires_at", "reopen_event", "prior",
        "incumbent_losses", "patch", "knowledge", "probe", "remaining_budget", "known_hazard",
        "containment",
    })
    _require(terms["format"] == TERMS_FORMAT, f"terms.format must be {TERMS_FORMAT}")
    prior = _world_vector(terms["prior"], "terms.prior", probabilities=True)
    _require(abs(sum(prior.values()) - 1.0) <= PROBABILITY_TOLERANCE, "terms.prior must sum to 1")
    _require(_instant(terms["reopen_expires_at"], "terms.reopen_expires_at")
             > _instant(terms["decided_at"], "terms.decided_at"),
             "the reopen trigger must expire after the decision time")
    known_hazard = _flag(terms["known_hazard"], "terms.known_hazard")
    containment = _optional_text(terms["containment"], "terms.containment")
    _require(not known_hazard or containment is not None, "a known hazard must name its containment")
    out: dict[str, Any] = {
        "format": TERMS_FORMAT,
        "receiver": _text(terms["receiver"], "terms.receiver"),
        "owner": _text(terms["owner"], "terms.owner"),
        "decided_at": terms["decided_at"],
        "reopen_expires_at": terms["reopen_expires_at"],
        "reopen_event": _text(terms["reopen_event"], "terms.reopen_event"),
        "prior": prior,
        "incumbent_losses": _world_vector(terms["incumbent_losses"], "terms.incumbent_losses"),
        "patch": None,
        "knowledge": None,
        "probe": None,
        "remaining_budget": _number(terms["remaining_budget"], "terms.remaining_budget", minimum=0.0),
        "known_hazard": known_hazard,
        "containment": containment,
    }
    if terms["patch"] is not None:
        patch = _fields(terms["patch"], "terms.patch", {"ref", "losses", "cost", "authorized", "reversible_bounded"})
        out["patch"] = {
            "ref": _text(patch["ref"], "terms.patch.ref"),
            "losses": _world_vector(patch["losses"], "terms.patch.losses"),
            "cost": _number(patch["cost"], "terms.patch.cost", minimum=0.0),
            "authorized": _flag(patch["authorized"], "terms.patch.authorized"),
            "reversible_bounded": _flag(patch["reversible_bounded"], "terms.patch.reversible_bounded"),
        }
    if terms["knowledge"] is not None:
        know = _fields(terms["knowledge"], "terms.knowledge", {
            "horizon", "cost", "pass_probability", "per_change_delta", "capacity_remaining",
            "authorized", "stop", "reopen"})
        out["knowledge"] = {
            "horizon": _integer(know["horizon"], "terms.knowledge.horizon", minimum=1),
            "cost": _number(know["cost"], "terms.knowledge.cost", minimum=0.0),
            "pass_probability": _world_vector(know["pass_probability"], "terms.knowledge.pass_probability",
                                              probabilities=True),
            "per_change_delta": _world_vector(know["per_change_delta"], "terms.knowledge.per_change_delta"),
            "capacity_remaining": _integer(know["capacity_remaining"], "terms.knowledge.capacity_remaining",
                                           minimum=0),
            "authorized": _flag(know["authorized"], "terms.knowledge.authorized"),
            "stop": _text(know["stop"], "terms.knowledge.stop"),
            "reopen": _text(know["reopen"], "terms.knowledge.reopen"),
        }
    if terms["probe"] is not None:
        probe = _fields(terms["probe"], "terms.probe", {
            "name", "outcomes", "likelihood", "acquisition", "verification", "delay", "opportunity",
            "registered_cap", "unlocks_patch_on"})
        outcomes = [_text(y, "terms.probe.outcomes[]") for y in probe["outcomes"]]
        _require(len(set(outcomes)) == len(outcomes), "terms.probe.outcomes must be distinct")
        _require(MISSING_OUTCOME in outcomes, "the probe must price its missing/late/refused '?' branch")
        likelihood = _mapping(probe["likelihood"], "terms.probe.likelihood")
        _require(set(likelihood) == set(WORLDS), f"terms.probe.likelihood must name the worlds {WORLDS}")
        table: dict[str, dict[str, float]] = {}
        for world in WORLDS:
            row = _mapping(likelihood[world], f"terms.probe.likelihood.{world}")
            _require(set(row) == set(outcomes), f"terms.probe.likelihood.{world} must price every outcome")
            table[world] = {y: _probability(row[y], f"terms.probe.likelihood.{world}.{y}") for y in outcomes}
            _require(abs(sum(table[world].values()) - 1.0) <= PROBABILITY_TOLERANCE,
                     f"terms.probe.likelihood.{world} must sum to 1")
        unlock = _optional_text(probe["unlocks_patch_on"], "terms.probe.unlocks_patch_on")
        _require(unlock is None or (unlock in outcomes and unlock != MISSING_OUTCOME),
                 "a missing return can never unlock a patch witness")
        out["probe"] = {
            "name": _text(probe["name"], "terms.probe.name"),
            "outcomes": outcomes,
            "likelihood": table,
            "acquisition": _number(probe["acquisition"], "terms.probe.acquisition", minimum=0.0),
            "verification": _number(probe["verification"], "terms.probe.verification", minimum=0.0),
            "delay": _number(probe["delay"], "terms.probe.delay", minimum=0.0),
            "opportunity": _number(probe["opportunity"], "terms.probe.opportunity", minimum=0.0),
            "registered_cap": _number(probe["registered_cap"], "terms.probe.registered_cap", minimum=0.0),
            "unlocks_patch_on": unlock,
        }
    return out


def normalize_registry(doc: Any) -> dict[str, Any]:
    """``{"families": {family_key: pending|negative|accepted}, "probed_roots": [root_id, ...]}``."""
    registry = _fields(doc, "registry", {"families", "probed_roots"})
    families = _mapping(registry["families"], "registry.families")
    for key, state in families.items():
        _text(key, "registry.families key")
        _require(state in REGISTRY_STATES, f"registry state for {key} must be one of {REGISTRY_STATES}")
    return {"families": dict(sorted(families.items())),
            "probed_roots": _ids(registry["probed_roots"], "registry.probed_roots")}


# ---------------------------------------------------------------------------
# Stage 1: observe
# ---------------------------------------------------------------------------


def _drift_evidence(doc: Any) -> dict[str, Any]:
    ev = _fields(doc, "evidence", {
        "selected_task", "resolved_task", "journey_token_pre", "journey_token_post",
        "promise_edition_pinned", "precondition", "failing_readback_id", "near_miss_id"})
    return {
        "selected_task": _text(ev["selected_task"], "evidence.selected_task"),
        "resolved_task": _text(ev["resolved_task"], "evidence.resolved_task"),
        "journey_token_pre": _optional_text(ev["journey_token_pre"], "evidence.journey_token_pre"),
        "journey_token_post": _optional_text(ev["journey_token_post"], "evidence.journey_token_post"),
        "promise_edition_pinned": _flag(ev["promise_edition_pinned"], "evidence.promise_edition_pinned"),
        "precondition": _optional_text(ev["precondition"], "evidence.precondition"),
        "failing_readback_id": _optional_text(ev["failing_readback_id"], "evidence.failing_readback_id"),
        "near_miss_id": _optional_text(ev["near_miss_id"], "evidence.near_miss_id"),
    }


def _invariant_evidence(doc: Any) -> dict[str, Any]:
    ev = _fields(doc, "evidence", {"predicate", "occurrences", "rival", "predicted_opposite", "falsifier"})
    _require(isinstance(ev["occurrences"], Sequence) and not isinstance(ev["occurrences"], (str, bytes)),
             "evidence.occurrences must be a list")
    occurrences = []
    for item in ev["occurrences"]:
        occ = _fields(item, "evidence.occurrences[]", {"occurrence_id", "root_id", "surface"})
        occurrences.append({key: _text(occ[key], f"evidence.occurrences[].{key}") for key in sorted(occ)})
    ids = [occ["occurrence_id"] for occ in occurrences]
    _require(len(set(ids)) == len(ids), "evidence.occurrences must not repeat an occurrence id")
    return {
        "predicate": _text(ev["predicate"], "evidence.predicate"),
        "occurrences": sorted(occurrences, key=lambda occ: occ["occurrence_id"]),
        "rival": _text(ev["rival"], "evidence.rival"),
        "predicted_opposite": _text(ev["predicted_opposite"], "evidence.predicted_opposite"),
        "falsifier": _text(ev["falsifier"], "evidence.falsifier"),
    }


def _drop_off_evidence(doc: Any) -> dict[str, Any]:
    ev = _fields(doc, "evidence", {"funnel_snapshot_id", "step", "baseline_drop_rate", "observed_drop_rate", "rivals"})
    baseline = _probability(ev["baseline_drop_rate"], "evidence.baseline_drop_rate")
    observed = _probability(ev["observed_drop_rate"], "evidence.observed_drop_rate")
    _require(observed > baseline, "a drop-off occurrence needs an observed rate above its baseline")
    return {
        "funnel_snapshot_id": _text(ev["funnel_snapshot_id"], "evidence.funnel_snapshot_id"),
        "step": _text(ev["step"], "evidence.step"),
        "baseline_drop_rate": baseline,
        "observed_drop_rate": observed,
        "rivals": _ids(ev["rivals"], "evidence.rivals", minimum=2),
    }


def _policy_evidence(doc: Any) -> dict[str, Any]:
    ev = _fields(doc, "evidence", {"policy_ref", "policy_owner", "conflict_id", "conflict"})
    return {key: _text(ev[key], f"evidence.{key}") for key in sorted(ev)}


_EVIDENCE = {
    MOTIF_RESUME_DRIFT: _drift_evidence,
    MOTIF_UX_INVARIANT: _invariant_evidence,
    MOTIF_FLOW_DROP_OFF: _drop_off_evidence,
    MOTIF_POLICY_BOUNDARY: _policy_evidence,
}


def normalize_occurrence(doc: Any) -> dict[str, Any]:
    """Validate one ``products-recurring-failure-occurrence/1`` record."""
    occ = _fields(doc, "occurrence", {
        "format", "occurrence_id", "root_id", "receiver", "surface", "release", "owner", "observed_at",
        "causal_predecessors", "motif", "evidence"})
    _require(occ["format"] == OCCURRENCE_FORMAT, f"occurrence.format must be {OCCURRENCE_FORMAT}")
    _require(occ["motif"] in MOTIFS, f"occurrence.motif must be one of {MOTIFS}")
    _instant(occ["observed_at"], "occurrence.observed_at")
    occurrence_id = _text(occ["occurrence_id"], "occurrence.occurrence_id")
    predecessors = _ids(occ["causal_predecessors"], "occurrence.causal_predecessors")
    _require(occurrence_id not in predecessors, "an occurrence cannot be its own causal predecessor")
    return {
        "format": OCCURRENCE_FORMAT,
        "occurrence_id": occurrence_id,
        "root_id": _text(occ["root_id"], "occurrence.root_id"),
        "receiver": _text(occ["receiver"], "occurrence.receiver"),
        "surface": _text(occ["surface"], "occurrence.surface"),
        "release": _text(occ["release"], "occurrence.release"),
        "owner": _text(occ["owner"], "occurrence.owner"),
        "observed_at": occ["observed_at"],
        "causal_predecessors": predecessors,
        "motif": occ["motif"],
        "evidence": _EVIDENCE[occ["motif"]](occ["evidence"]),
    }


def _receipt(stage: str, seq: int, cause_id: str, root_id: str, parent: str | None,
             body: Mapping[str, Any]) -> dict[str, Any]:
    receipt = {
        "format": RECEIPT_FORMAT,
        "stage": stage,
        "seq": seq,
        "cause_id": cause_id,
        "root_id": root_id,
        "parent": parent,
        "body": copy.deepcopy(dict(body)),
    }
    receipt["digest"] = digest(receipt)
    return receipt


def _next(chain: Sequence[Mapping[str, Any]], stage: str, body: Mapping[str, Any]) -> dict[str, Any]:
    last = chain[-1]
    return _receipt(stage, last["seq"] + 1, last["cause_id"], last["root_id"], last["digest"], body)


def observe(occurrence: Any) -> dict[str, Any]:
    """Stage 1: normalize the occurrence and mint its causal id."""
    normalized = normalize_occurrence(occurrence)
    cause_id = "cause:" + digest(normalized)
    return _receipt("observe", 0, cause_id, normalized["root_id"], None, {"occurrence": normalized})


# ---------------------------------------------------------------------------
# Stage 2: classify
# ---------------------------------------------------------------------------


def _classification(occ: Mapping[str, Any], terms: Mapping[str, Any]) -> dict[str, Any]:
    motif, ev = occ["motif"], occ["evidence"]
    nominating = [occ["occurrence_id"]]
    lead_roots = [occ["root_id"]]
    witness = {"known_precondition": False, "failing_receiver": False, "passing_near_miss": False}
    authority = {"patch": True, "knowledge": True, "owner": terms["owner"]}
    inquiry: dict[str, Any] | None = None

    if motif == MOTIF_RESUME_DRIFT:
        signature: Any = {"surface": occ["surface"], "precondition": ev["precondition"]}
        nominating += [ref for ref in (ev["failing_readback_id"], ev["near_miss_id"]) if ref is not None]
        bridged = ev["journey_token_pre"] is not None and ev["journey_token_pre"] == ev["journey_token_post"]
        witness = {
            "known_precondition": ev["precondition"] is not None,
            "failing_receiver": ev["failing_readback_id"] is not None,
            "passing_near_miss": ev["near_miss_id"] is not None,
        }
        if ev["selected_task"] == ev["resolved_task"] and bridged:
            verdict = VERDICT_BENIGN
        elif bridged and ev["promise_edition_pinned"] and all(witness.values()):
            verdict = VERDICT_LOCAL
        else:
            verdict = VERDICT_AMBIGUOUS
    elif motif == MOTIF_UX_INVARIANT:
        signature = {"predicate": ev["predicate"]}
        nominating += [o["occurrence_id"] for o in ev["occurrences"]]
        lead_roots += [o["root_id"] for o in ev["occurrences"]]
        surfaces = {occ["surface"]} | {o["surface"] for o in ev["occurrences"]}
        distinct_roots = set(lead_roots)
        verdict = VERDICT_STRUCTURAL if len(distinct_roots) >= 2 and len(surfaces) >= 2 else VERDICT_AMBIGUOUS
        inquiry = {key: ev[key] for key in ("predicate", "rival", "predicted_opposite", "falsifier")}
    elif motif == MOTIF_FLOW_DROP_OFF:
        signature = {"step": ev["step"]}
        nominating.append(ev["funnel_snapshot_id"])
        verdict = VERDICT_AMBIGUOUS
    else:
        signature = {"policy_ref": ev["policy_ref"]}
        nominating.append(ev["conflict_id"])
        verdict = VERDICT_EXTERNAL
        authority = {"patch": False, "knowledge": False, "owner": ev["policy_owner"]}

    if verdict in COLLAPSED_WORLD:
        posterior = {world: 1.0 if world == COLLAPSED_WORLD[verdict] else 0.0 for world in WORLDS}
    else:
        posterior = dict(terms["prior"])
    family_key = "family:" + digest({"motif": motif, "receiver": occ["receiver"], "signature": signature})
    return {
        "motif": motif,
        "verdict": verdict,
        "family_key": family_key,
        "posterior": posterior,
        "patch_witness": witness,
        "lead_roots": sorted(set(lead_roots)),
        "nominating_evidence_ids": sorted(set(nominating)),
        "authority": authority,
        "inquiry": inquiry,
        "terms_digest": digest(terms),
    }


def classify(observed: Mapping[str, Any], terms: Any) -> dict[str, Any]:
    """Stage 2: classify the observed occurrence under the receiver's terms."""
    _check_receipt(observed, "observe")
    normalized_terms = normalize_terms(terms)
    occ = observed["body"]["occurrence"]
    _require(occ["receiver"] == normalized_terms["receiver"], "the terms belong to another receiver")
    return _next([observed], "classify", _classification(occ, normalized_terms))


# ---------------------------------------------------------------------------
# Stage 3: route
# ---------------------------------------------------------------------------


def _expected(posterior: Mapping[str, float], losses: Mapping[str, float]) -> float:
    return math.fsum(posterior[w] * losses[w] for w in WORLDS)


def _patch_gates(classification: Mapping[str, Any], terms: Mapping[str, Any]) -> bool:
    """Authority and reversibility: evidence can never buy these."""
    patch = terms["patch"]
    return bool(patch and classification["authority"]["patch"] and patch["authorized"] and patch["reversible_bounded"])


def _knowledge_blocker(classification: Mapping[str, Any], terms: Mapping[str, Any],
                       registry: Mapping[str, Any]) -> str | None:
    know = terms["knowledge"]
    if know is None or classification["inquiry"] is None:
        return "no_registered_inquiry"
    if not (classification["authority"]["knowledge"] and know["authorized"]):
        return "unauthorized"
    if len(classification["lead_roots"]) < 2:
        return "fewer_than_two_independent_roots"
    if know["capacity_remaining"] < 1:
        return "capacity_exhausted"
    state = registry["families"].get(classification["family_key"])
    if state is not None:
        return REASON_FAMILY[state]
    return None


def _option_losses(classification: Mapping[str, Any], terms: Mapping[str, Any], registry: Mapping[str, Any],
                   witnessed: bool) -> dict[str, dict[str, float]]:
    incumbent = terms["incumbent_losses"]
    options = {"keep": dict(incumbent)}
    if witnessed and _patch_gates(classification, terms):
        patch = terms["patch"]
        options["patch"] = {w: patch["losses"][w] + patch["cost"] for w in WORLDS}
    if _knowledge_blocker(classification, terms, registry) is None:
        know = terms["knowledge"]
        options["encode"] = {
            w: incumbent[w] - know["horizon"] * know["pass_probability"][w] * know["per_change_delta"][w]
            + know["cost"] for w in WORLDS}
    return options


def _probe_value(state: Mapping[str, Any], classification: Mapping[str, Any], terms: Mapping[str, Any],
                 registry: Mapping[str, Any]) -> tuple[float, float]:
    probe, posterior = terms["probe"], state["posterior"]
    now = _option_losses(classification, terms, registry, state["witnessed"])
    best_now = min(_expected(posterior, losses) for losses in now.values())
    after = []
    for y in probe["outcomes"]:
        witnessed = state["witnessed"] or y == probe["unlocks_patch_on"]
        options = _option_losses(classification, terms, registry, witnessed)
        joint = {w: posterior[w] * probe["likelihood"][w][y] for w in WORLDS}
        after.append(min(_expected(joint, losses) for losses in options.values()))
    evsi = best_now - math.fsum(after)
    price = probe["acquisition"] + probe["verification"] + probe["delay"] + probe["opportunity"]
    return evsi, evsi - price


def _probe_fits(state: Mapping[str, Any], terms: Mapping[str, Any]) -> bool:
    probe = terms["probe"]
    if probe is None or state["probed"]:
        return False
    spend = probe["acquisition"] + probe["verification"]
    return spend <= probe["registered_cap"] and spend <= state["budget"]


def _decide(occ: Mapping[str, Any], classification: Mapping[str, Any], state: Mapping[str, Any],
            terms: Mapping[str, Any], registry: Mapping[str, Any]) -> dict[str, Any]:
    posterior = state["posterior"]
    options = _option_losses(classification, terms, registry, state["witnessed"])
    expected = {name: _rounded(_expected(posterior, losses)) for name, losses in options.items()}
    gains = {name: _rounded(expected["keep"] - value) for name, value in expected.items() if name != "keep"}
    values: dict[str, Any] = {"expected_loss": expected, "gain": gains, "probe_evsi": None, "probe_net": None}
    blocker = _knowledge_blocker(classification, terms, registry)
    common = {"posterior": dict(posterior), "witnessed": state["witnessed"], "budget": state["budget"],
              "probed": state["probed"], "knowledge_blocker": blocker, "values": values,
              "terms_digest": digest(terms), "registry_digest": digest(registry)}

    probe_considered = _probe_fits(state, terms)
    if probe_considered:
        evsi, net = _probe_value(state, classification, terms, registry)
        values["probe_evsi"], values["probe_net"] = _rounded(evsi), _rounded(net)
        if values["probe_net"] > 0.0:
            probe = terms["probe"]
            return {**common, "action": RUN_PROBE, "reason": REASON_POSITIVE_NET_VOI,
                    "plan": {"probe": probe["name"], "max_spend": probe["acquisition"] + probe["verification"],
                             "outcomes": list(probe["outcomes"])}}

    best: str | None = None
    for name in ("patch", "encode"):
        if name in gains and gains[name] > 0.0 and (best is None or gains[name] > gains[best]):
            best = name
    if best == "patch":
        return {**common, "action": PATCH_CODE, "reason": REASON_POSITIVE_PATCH_GAIN,
                "plan": {"patch_ref": terms["patch"]["ref"], "rollback_required": True, "rollout": ROLLOUT,
                         "nominating_evidence_ids": list(classification["nominating_evidence_ids"])}}
    if best == "encode":
        know = terms["knowledge"]
        return {**common, "action": ENCODE_KNOWLEDGE, "reason": REASON_POSITIVE_ENCODE_GAIN,
                "plan": {"family_key": classification["family_key"], "lead_roots": list(classification["lead_roots"]),
                         **classification["inquiry"], "owner": terms["owner"], "cost": know["cost"],
                         "horizon": know["horizon"], "stop": know["stop"], "reopen": know["reopen"]}}

    # Options any registered probe return could make feasible: if none beyond keeping exist,
    # the binding constraint is authority, not the price of evidence.
    reachable = set(options)
    if probe_considered:
        unlock = terms["probe"]["unlocks_patch_on"]
        for y in terms["probe"]["outcomes"]:
            reachable |= set(_option_losses(classification, terms, registry, state["witnessed"] or y == unlock))
    if blocker in REASON_FAMILY.values():
        reason = blocker
    elif reachable == {"keep"}:
        reason = REASON_NO_SAFE_AUTHORIZED_ACTION
    elif probe_considered:
        reason = REASON_ACQUISITION_FAILS_PRICE
    else:
        reason = REASON_UNCERTAINTY_CANNOT_CHANGE_ACTION
    return {**common, "action": ESCALATE, "reason": reason,
            "plan": {"owner": classification["authority"]["owner"], "decided_at": terms["decided_at"],
                     "expires_at": terms["reopen_expires_at"], "reopen_event": terms["reopen_event"],
                     "residual": f"{occ['motif']} on {occ['surface']} remains open for {occ['receiver']} "
                                 f"({classification['family_key']})",
                     "containment": terms["containment"] if terms["known_hazard"] else None}}


def _state(chain: Sequence[Mapping[str, Any]], terms: Mapping[str, Any],
           registry: Mapping[str, Any]) -> dict[str, Any]:
    """Loop state replayed from the classification and every verified probe return."""
    classification = chain[1]["body"]
    state = {
        "posterior": dict(classification["posterior"]),
        "witnessed": all(classification["patch_witness"].values()),
        "budget": terms["remaining_budget"],
        "probed": chain[0]["root_id"] in registry["probed_roots"],
    }
    for receipt in chain[2:]:
        if receipt["stage"] == "verify_effect" and receipt["body"]["action"] == RUN_PROBE:
            effect = receipt["body"]["effect"]
            state = {"posterior": dict(effect["posterior"]), "witnessed": effect["witnessed"],
                     "budget": effect["remaining_budget"], "probed": True}
    return state


def route(chain: Sequence[Mapping[str, Any]], terms: Any, registry: Any) -> dict[str, Any]:
    """Stage 3: route the current state to exactly one action."""
    _check_links(chain)
    normalized_terms, normalized_registry = normalize_terms(terms), normalize_registry(registry)
    _require(len(chain) >= 2 and chain[1]["stage"] == "classify", "route needs an observed and classified chain")
    last = chain[-1]
    _require(last["stage"] == "classify"
             or (last["stage"] == "verify_effect" and last["body"]["action"] == RUN_PROBE),
             "route follows classification or a verified probe return only")
    _require(chain[1]["body"]["terms_digest"] == digest(normalized_terms),
             "the classification was made under other terms")
    body = _decide(chain[0]["body"]["occurrence"], chain[1]["body"],
                   _state(chain, normalized_terms, normalized_registry), normalized_terms, normalized_registry)
    return _next(chain, "route", body)


# ---------------------------------------------------------------------------
# Stage 4: verify_effect
# ---------------------------------------------------------------------------


def _independent(evidence_ids: list[str], nominating: Sequence[str], what: str) -> None:
    reused = sorted(set(evidence_ids) & set(nominating))
    _require(not reused, f"{what} reuses nominating evidence {reused}: the same evidence cannot confirm")


def _verify_patch(readback: Mapping[str, Any], plan: Mapping[str, Any], classification: Mapping[str, Any]) -> dict:
    doc = _fields(readback, "readback", {"kind", "route_digest", "readback_id", "patch_ref", "evidence_ids",
                                         "failing_receiver_passes", "near_miss_passes", "rollback_ref"})
    _require(doc["patch_ref"] == plan["patch_ref"], "the readback measured another patch")
    evidence = _ids(doc["evidence_ids"], "readback.evidence_ids", minimum=1)
    _independent(evidence + [_text(doc["readback_id"], "readback.readback_id")],
                 classification["nominating_evidence_ids"], "the patch readback")
    _text(doc["rollback_ref"], "readback.rollback_ref")
    fixed = _flag(doc["failing_receiver_passes"], "readback.failing_receiver_passes")
    near = _flag(doc["near_miss_passes"], "readback.near_miss_passes")
    return {"disposition": "retained" if fixed and near else "rolled_back", "patch_ref": plan["patch_ref"]}


def _verify_knowledge(readback: Mapping[str, Any], plan: Mapping[str, Any], classification: Mapping[str, Any]) -> dict:
    doc = _fields(readback, "readback", {"kind", "route_digest", "validation_id", "family_key", "roots",
                                         "evidence_ids", "falsifier_checked", "passed"})
    _require(doc["family_key"] == plan["family_key"], "the validation belongs to another family")
    roots = _ids(doc["roots"], "readback.roots", minimum=1)
    overlap = sorted(set(roots) & set(plan["lead_roots"]))
    _require(not overlap, f"validation roots {overlap} nominated the family: the encounter is not independent")
    evidence = _ids(doc["evidence_ids"], "readback.evidence_ids", minimum=1)
    _independent(evidence + [_text(doc["validation_id"], "readback.validation_id")],
                 classification["nominating_evidence_ids"], "the knowledge validation")
    _require(_flag(doc["falsifier_checked"], "readback.falsifier_checked"),
             "an invariant cannot be encoded before its falsifier is checked")
    passed = _flag(doc["passed"], "readback.passed")
    return {"disposition": "accepted" if passed else "negative", "family_key": plan["family_key"]}


def _verify_probe(readback: Mapping[str, Any], plan: Mapping[str, Any], state: Mapping[str, Any],
                  terms: Mapping[str, Any]) -> dict:
    doc = _fields(readback, "readback", {"kind", "route_digest", "probe", "receipt_id", "outcome", "spent"})
    probe = terms["probe"]
    _require(doc["probe"] == plan["probe"] == probe["name"], "the return answers another probe")
    _text(doc["receipt_id"], "readback.receipt_id")
    outcome = doc["outcome"]
    _require(outcome in probe["outcomes"], f"probe outcome {outcome!r} is not a registered outcome")
    spent = _number(doc["spent"], "readback.spent", minimum=0.0)
    _require(spent <= plan["max_spend"] and spent <= state["budget"], "the probe spent more than registered")
    joint = {w: state["posterior"][w] * probe["likelihood"][w][outcome] for w in WORLDS}
    total = math.fsum(joint.values())
    _require(total > 0.0, f"outcome {outcome!r} is impossible under the declared likelihood")
    return {
        "outcome": outcome,
        "posterior": {w: joint[w] / total for w in WORLDS},
        "witnessed": state["witnessed"] or outcome == probe["unlocks_patch_on"],
        "remaining_budget": state["budget"] - spent,
        "spent": spent,
    }


def _verify_escalation(readback: Mapping[str, Any], plan: Mapping[str, Any]) -> dict:
    doc = _fields(readback, "readback", {"kind", "route_digest", "ack_id", "owner", "containment_ref"})
    _text(doc["ack_id"], "readback.ack_id")
    _require(doc["owner"] == plan["owner"], "the escalation was acknowledged by someone other than its owner")
    if plan["containment"] is not None:
        _require(doc["containment_ref"] == plan["containment"], "a known hazard must be contained before parking")
    return {"disposition": "parked", "owner": plan["owner"], "expires_at": plan["expires_at"],
            "reopen_event": plan["reopen_event"], "residual": plan["residual"],
            "containment": plan["containment"]}


def verify_effect(chain: Sequence[Mapping[str, Any]], readback: Any, terms: Any, registry: Any) -> dict[str, Any]:
    """Stage 4: bind an external readback to the last route and verify its effect."""
    _check_links(chain)
    normalized_terms, normalized_registry = normalize_terms(terms), normalize_registry(registry)
    _require(len(chain) >= 3 and chain[-1]["stage"] == "route", "verify_effect must follow a route")
    routed = chain[-1]
    action, plan = routed["body"]["action"], routed["body"]["plan"]
    doc = _mapping(readback, "readback")
    _require(doc.get("kind") == READBACK_KIND[action],
             f"{action} needs a {READBACK_KIND[action]} readback, not {doc.get('kind')!r}")
    _require(doc.get("route_digest") == routed["digest"], "the readback is bound to another route receipt")
    classification = chain[1]["body"]
    if action == PATCH_CODE:
        effect = _verify_patch(doc, plan, classification)
    elif action == ENCODE_KNOWLEDGE:
        effect = _verify_knowledge(doc, plan, classification)
    elif action == RUN_PROBE:
        effect = _verify_probe(doc, plan, _state(chain[:-1], normalized_terms, normalized_registry),
                               normalized_terms)
    else:
        effect = _verify_escalation(doc, plan)
    return _next(chain, "verify_effect", {"action": action, "route_digest": routed["digest"],
                                          "readback": copy.deepcopy(dict(doc)), "effect": effect})


# ---------------------------------------------------------------------------
# Chain integrity, audit and Stage 5: publish
# ---------------------------------------------------------------------------


def _check_receipt(receipt: Any, stage: str) -> None:
    doc = _fields(receipt, f"{stage} receipt", {"format", "stage", "seq", "cause_id", "root_id", "parent",
                                                "body", "digest"})
    _require(doc["format"] == RECEIPT_FORMAT and doc["stage"] == stage, f"expected a {stage} receipt")
    unsealed = {key: value for key, value in doc.items() if key != "digest"}
    _require(digest(unsealed) == doc["digest"], f"receipt seq {doc['seq']} digest does not match its content")


def _check_links(chain: Sequence[Mapping[str, Any]]) -> None:
    _require(isinstance(chain, Sequence) and len(chain) >= 1, "the chain must be a non-empty list")
    head = chain[0]
    for index, receipt in enumerate(chain):
        _require(isinstance(receipt, Mapping) and receipt.get("stage") in STAGES,
                 f"receipt {index} names no loop stage")
        _check_receipt(receipt, receipt["stage"])
        _require(receipt["seq"] == index, f"receipt {index} is out of sequence")
        _require(receipt["cause_id"] == head["cause_id"], f"receipt {index} belongs to another cause")
        _require(receipt["root_id"] == head["root_id"], f"receipt {index} belongs to another causal root")
        expected_parent = None if index == 0 else chain[index - 1]["digest"]
        _require(receipt["parent"] == expected_parent, f"receipt {index} does not chain to its predecessor")


def audit(chain: Sequence[Mapping[str, Any]], *, occurrence: Any, terms: Any, registry: Any) -> None:
    """Re-derive every stage and refuse unless the chain is byte-identical to the re-derivation."""
    _check_links(chain)
    _require(chain[-1]["stage"] == "verify_effect", "an unfinished loop cannot be audited")
    rebuilt = [observe(occurrence)]
    rebuilt.append(classify(rebuilt[0], terms))
    while True:
        index = len(rebuilt)
        rebuilt.append(route(rebuilt, terms, registry))
        _same(chain, rebuilt, index)
        _require(index + 1 < len(chain) and chain[index + 1]["stage"] == "verify_effect",
                 f"route seq {index} has no verified effect")
        rebuilt.append(verify_effect(rebuilt, chain[index + 1]["body"]["readback"], terms, registry))
        _same(chain, rebuilt, index + 1)
        if rebuilt[-1]["body"]["action"] in TERMINAL_ACTIONS:
            break
    _require(len(chain) == len(rebuilt), "the chain carries receipts after its terminal effect")


def _same(chain: Sequence[Mapping[str, Any]], rebuilt: Sequence[Mapping[str, Any]], upto: int) -> None:
    for index in range(upto + 1):
        _require(index < len(chain) and canonical(chain[index]) == canonical(rebuilt[index]),
                 f"receipt seq {index} diverges from its re-derivation")


@dataclass(frozen=True)
class Publication:
    record: dict[str, Any]
    receipt: dict[str, Any]
    registry_after: dict[str, Any]
    status: str  # "new" or "replayed"


def publish(chain: Sequence[Mapping[str, Any]], *, occurrence: Any, terms: Any, registry: Any,
            published: Mapping[str, str] | None = None) -> Publication:
    """Stage 5: audit the chain and project one absent-only publication record."""
    audit(chain, occurrence=occurrence, terms=terms, registry=registry)
    normalized_registry = normalize_registry(registry)
    classification = chain[1]["body"]
    routes = [r for r in chain if r["stage"] == "route"]
    effects = [r for r in chain if r["stage"] == "verify_effect"]
    terminal = effects[-1]["body"]
    families = dict(normalized_registry["families"])
    if terminal["action"] == ENCODE_KNOWLEDGE:
        families[terminal["effect"]["family_key"]] = terminal["effect"]["disposition"]
    probed = set(normalized_registry["probed_roots"])
    if any(r["body"]["action"] == RUN_PROBE for r in routes):
        probed.add(chain[0]["root_id"])
    registry_after = {"families": dict(sorted(families.items())), "probed_roots": sorted(probed)}
    record = {
        "format": PUBLICATION_FORMAT,
        "key": PUBLICATION_PREFIX + chain[0]["cause_id"],
        "cause_id": chain[0]["cause_id"],
        "root_id": chain[0]["root_id"],
        "receiver": chain[0]["body"]["occurrence"]["receiver"],
        "motif": classification["motif"],
        "verdict": classification["verdict"],
        "family_key": classification["family_key"],
        "actions": [r["body"]["action"] for r in routes],
        "terminal_action": terminal["action"],
        "disposition": terminal["effect"]["disposition"],
        "preregistration_route": PREREGISTRATION_ROUTES[terminal["action"]][0],
        "spent": math.fsum(e["body"]["effect"]["spent"] for e in effects if e["body"]["action"] == RUN_PROBE),
        "receipt_digests": [r["digest"] for r in chain],
        "terms_digest": classification["terms_digest"],
        "registry_after": registry_after,
        "design": [dict(pin) for pin in DESIGN_PINS],
    }
    record_digest = digest(record)
    prior = (published or {}).get(record["key"])
    _require(prior is None or prior == record_digest,
             f"{record['key']} is already published with different content (absent-only)")
    receipt = _next(chain, "publish", {"record": record, "record_digest": record_digest})
    return Publication(record, receipt, registry_after, "new" if prior is None else "replayed")


# ---------------------------------------------------------------------------
# Driver and self-description
# ---------------------------------------------------------------------------

#: Readback source: ``(route_receipt) -> readback`` supplied by the receiver's world.
Readback = Callable[[Mapping[str, Any]], Mapping[str, Any]]


@dataclass(frozen=True)
class LoopRun:
    chain: tuple[dict[str, Any], ...]
    publication: Publication


def run_loop(occurrence: Any, terms: Any, registry: Any, readback: Readback,
             published: Mapping[str, str] | None = None) -> LoopRun:
    """Run observe -> classify -> (route -> verify_effect)+ -> publish for one occurrence.

    A probe may be bought at most once per causal root, so the loop routes at most twice.
    """
    chain = [observe(occurrence)]
    chain.append(classify(chain[0], terms))
    while True:
        chain.append(route(chain, terms, registry))
        chain.append(verify_effect(chain, readback(copy.deepcopy(chain[-1])), terms, registry))
        if chain[-1]["body"]["action"] in TERMINAL_ACTIONS:
            break
    publication = publish(chain, occurrence=occurrence, terms=terms, registry=registry, published=published)
    return LoopRun(tuple(chain), publication)


def describe() -> dict[str, Any]:
    """This contract as data."""
    return {
        "format": LOOP_FORMAT,
        "stages": list(STAGES),
        "actions": {
            action: {"preregistration_route": index, "router_action": name, "readback": READBACK_KIND[action],
                     "terminal": action in TERMINAL_ACTIONS}
            for action, (index, name) in PREREGISTRATION_ROUTES.items()
        },
        "worlds": list(WORLDS),
        "motifs": list(MOTIFS),
        "decision_places": DECISION_PLACES,
        "registry_states": list(REGISTRY_STATES),
        "formats": {"occurrence": OCCURRENCE_FORMAT, "terms": TERMS_FORMAT, "receipt": RECEIPT_FORMAT,
                    "publication": PUBLICATION_FORMAT},
        "design": [dict(pin) for pin in DESIGN_PINS],
        "effects": "pure; no I/O, storage, network or platform import",
    }
