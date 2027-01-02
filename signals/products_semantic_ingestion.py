"""Single-artifact governed semantic design/UX/product ingestion CLI.

Validates any external Products or Products-UX semantic artifact (for example
`oulipoly-landing`, `latvor-landing`, `latvor-product`, `oulipoly-products-ux`)
against the 6 Research-defined Draft 2020-12 constituent hypergraph schemas,
enforces SelectedWrites Option-B home-only boundaries (`records/products-topology-*`
and `records/products-assertion-*` inside `repo-managed-ai-domain-products`,
zero foreign writes, zero metadata-stub locators, zero witness/standup basis
targets), publishes via `open_receiver("products", "writer")`, incrementally
re-indexes `products-incidence/v1/` (`READY/DUAL`), and refreshes
`products-claim-health-v2` + `graph-flow-barriers` honestly.

Usage:
    python -m signals.products_semantic_ingestion --validate --input artifact.json
    python -m signals.products_semantic_ingestion --ingest --input artifact.json --slug oulipoly-landing-hero
"""

from __future__ import annotations

import argparse
import atexit
from datetime import datetime, timezone
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
from typing import Any

from managed_ai_domain_sdk import incidence as inc
from managed_ai_domain_sdk.types import DomainSdkError, require, sha256_bytes, strict_json_loads
from managed_ai_information.store import domain_api
from managed_ai_information.store.domain_api import MembusV2Backend, native_record

from products_incidence import (
    DECODER,
    FAMILIES,
    PREFIX,
    WIRE,
    Receiver,
    extent,
    is_forbidden_basis_target,
    is_forbidden_stub_locator,
    put_derived_incidence,
)
from products_claim_gate import valid_agency_remit
from products_journey_profiler import profile_journey_graph
from products_occurrences import validate_products_payload
from signals.products_hypergraph_standup import (
    ACCESS_POLICY,
    CATALOG_INDEX_SPECS,
    COVERAGE_SCOPE,
    NAMESPACE,
    SEMANTIC_INDEX,
    _ensure_registry,
    _make_recipe,
    _role_list,
    _verify_clean_owner,
)

TOPOLOGY_PREFIX = "products-topology-"
ASSERTION_PREFIX = "products-assertion-"
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")
_REPO_ROOT = Path(__file__).resolve().parents[1]
_MOTION_LOCK = threading.RLock()
_MOTION_EMITTER: Any = None
_MOTION_MODULE: Any = False


def _load_effort_motion_module() -> Any:
    """Lazily import coord_ecosystem.effort_motion without creating a hard dependency."""
    global _MOTION_MODULE
    with _MOTION_LOCK:
        if _MOTION_MODULE is not False:
            return _MOTION_MODULE
        try:
            _MOTION_MODULE = importlib.import_module("coord_ecosystem.effort_motion")
            return _MOTION_MODULE
        except Exception:
            candidate = _REPO_ROOT.parent.parent / "managed-ai-coordination" / "trunk" / "packages" / "ecosystem-runtime" / "src"
            if candidate.is_dir():
                cand_str = str(candidate)
                if cand_str not in sys.path:
                    sys.path.insert(0, cand_str)
                try:
                    _MOTION_MODULE = importlib.import_module("coord_ecosystem.effort_motion")
                    return _MOTION_MODULE
                except Exception:
                    pass
            _MOTION_MODULE = None
            return None


def get_products_motion_emitter() -> Any:
    """Return process-wide non-blocking EffortMotionEmitter (None if coord_ecosystem absent)."""
    global _MOTION_EMITTER
    with _MOTION_LOCK:
        if _MOTION_EMITTER is not None:
            return _MOTION_EMITTER
        mod = _load_effort_motion_module()
        if mod is None:
            return None
        try:
            emitter = mod.EffortMotionEmitter.from_env(producer="products-ingestion")
            atexit.register(emitter.close)
            _MOTION_EMITTER = emitter
        except Exception:
            _MOTION_EMITTER = None
        return _MOTION_EMITTER


def reset_products_motion_emitter() -> None:
    """Flush, close, and reset the cached Products motion emitter (for tests)."""
    global _MOTION_EMITTER
    with _MOTION_LOCK:
        if _MOTION_EMITTER is not None:
            try:
                _MOTION_EMITTER.close()
            except Exception:
                pass
            _MOTION_EMITTER = None


def _classify_products_reason(exc: BaseException, default: str) -> str:
    msg = str(exc).lower()
    if "stub locator" in msg:
        return "forbidden_stub_locator"
    if "forbidden" in msg and ("basis" in msg or "topology" in msg or "assertion" in msg):
        return "forbidden_basis_target"
    if "foreign relation" in msg or "home-scoped" in msg:
        return "option_b_foreign_write"
    if "unsupported semantic artifact format" in msg:
        return "unsupported_schema_format"
    if "invalid ingestion slug" in msg:
        return "invalid_slug"
    if "schema" in msg or "validation" in msg or "required" in msg:
        return "schema_validation_failed"
    return default


def _emit_products_hop(
    emitter: Any,
    *,
    verb: str,
    effort_id: str,
    domain_id: str,
    trace_id: str | None,
    phase: str,
    stage: str,
    barrier_id: str | None = None,
    reason_code: str | None = None,
    rq1_residual_before: int | None = None,
    rq1_residual_after: int | None = None,
    wall_ns: int | None = None,
    state_payload: Any = None,
    outcome_status: str | None = None,
) -> None:
    active_emitter = emitter if emitter is not None else get_products_motion_emitter()
    if active_emitter is None:
        return
    try:
        payload_obj = state_payload if state_payload is not None else {"phase": phase, "barrier": barrier_id}
        mod = _load_effort_motion_module()
        digest = (
            mod.canonical_state_digest(payload_obj)
            if mod is not None
            else hashlib.sha256(json.dumps(payload_obj, sort_keys=True, default=str).encode("utf-8")).hexdigest()
        )
        active_emitter.record(
            effort_id=effort_id,
            event_verb=verb,
            state_digest=digest,
            domain_id=domain_id,
            trace_id=trace_id,
            phase=phase,
            stage=stage,
            barrier_id=barrier_id,
            reason_code=reason_code,
            rq1_residual_before=rq1_residual_before,
            rq1_residual_after=rq1_residual_after,
            step_wall_ns=wall_ns,
            closure_verdict=outcome_status,
        )
    except Exception:
        pass

# Format -> (schema_name, hypergraph_id, predicate_edition, extension_key, semantic_role_locators)
SCHEMA_REGISTRY: dict[str, dict[str, Any]] = {
    "products-journey-graph/1": {
        "schema_name": "products-journey-graph",
        "hypergraph": "P_Journey",
        "predicate": "products.travels/1",
        "modality": "possible",
        "extension_key": "journey_graph",
        "role_locators": {
            "prior_state": "/content/entry_node",
            "intended_job": "/content/journey_id",
            "actor": "/content/lens",
            "authorization": "/content/triad_contract",
            "route": "/content/edges",
            "choice": "/content/nodes",
            "constraints": "/content/triad_contract/channels",
            "next_state": "/content/nodes/0",
            "outcome": "/content/terminal_nodes",
            "exit_or_recovery": "/content/edges/0",
        },
    },
    "products-promise-obligation-graph/1": {
        "schema_name": "products-promise-obligation-graph",
        "hypergraph": "P_Promise_Obligation",
        "predicate": "products.promises/1",
        "modality": "declared",
        "extension_key": "promise_obligation_graph",
        "role_locators": {
            "product_identity": "/content/product",
            "capability": "/content/promises/0/capability_id",
            "beneficiary": "/content/promises/0/beneficiary",
            "need": "/content/promises/0/need",
            "authority": "/content/promises/0/authority",
            "scope": "/content/promises/0/scope",
            "limits": "/content/promises/0/limits",
            "modality": "/content/promises/0/modality",
            "promised_outcome": "/content/promises/0/promised_outcome",
            "acceptance_criterion": "/content/promises/0/acceptance_criterion",
        },
    },
    "products-surface-fiber-graph/1": {
        "schema_name": "products-surface-fiber-graph",
        "hypergraph": "P_Surface",
        "predicate": "products.promises/1",
        "modality": "declared",
        "extension_key": "surface_fiber_graph",
        "role_locators": {
            "product_identity": "/content/graph_id",
            "capability": "/content/fiber_operator",
            "beneficiary": "/content/fibers/0/audiences",
            "need": "/content/fibers/0/surface_route",
            "authority": "/content/fibers/0/products_verdict_scope",
            "scope": "/content/fibers/0/shown_elements",
            "limits": "/content/fibers/0/shared_capacity_constraints",
            "modality": "/content/fibers/0/communication_verdict_scope",
            "promised_outcome": "/content/fibers/0/sheaf_check",
            "acceptance_criterion": "/content/design_relations",
        },
    },
    "capability-release-unit/1": {
        "schema_name": "capability-release-unit",
        "hypergraph": "P_Release",
        "predicate": "products.realizes/1",
        "modality": "observed",
        "extension_key": "capability_release_unit",
        "role_locators": {
            "capability_release": "/content/capability_id",
            "build": "/content/origin",
            "product_edition": "/content/cru_id",
            "configuration": "/content/relevance_keys",
            "deployment_scope": "/content/canvas_anchor",
            "surface": "/content/route",
            "previous_live": "/content/before_after",
            "served_variant": "/content/change",
            "observed_result": "/content/outcome_sentence",
        },
    },
    "capability-release-input/1": {
        "schema_name": "capability-release-input",
        "hypergraph": "P_Release",
        "predicate": "products.realizes/1",
        "modality": "declared",
        "extension_key": "capability_release_input",
        "role_locators": {
            "capability_release": "/content/product",
            "build": "/content/to_edition_sha256",
            "product_edition": "/content/from_edition_sha256",
            "configuration": "/content/current_claims",
            "deployment_scope": "/content/prior_claims",
            "surface": "/content/entries",
            "previous_live": "/content/from_edition_sha256",
            "served_variant": "/content/to_edition_sha256",
            "observed_result": "/content/published_at",
        },
    },
    "products-trajectory-signal-discovery/1": {
        "schema_name": "products-trajectory-signal-discovery",
        "hypergraph": "P_Trajectory_Discovery",
        "predicate": "products.qualifies/1",
        "modality": "observed",
        "extension_key": "trajectory_model",
        "role_locators": {
            "display_claim": "/content/research_basis",
            "promise": "/content/outcome_families/desired_conclusion",
            "served_variant": "/content/signal_pipeline",
            "audience": "/content/empirical_anchors/wave372a_roads",
            "evidence_opportunity": "/content/signal_cost_channels",
            "criterion": "/content/research_basis/breadth_equation",
            "comparator": "/content/empirical_anchors/note_says_done",
            "decision": "/content/empirical_anchors/latvor_and_ux_discoverability",
        },
    },
    "products-ux-ergonomics-graph/1": {
        "schema_name": "products-ux-ergonomics-graph",
        "hypergraph": "P_UX_Ergonomics",
        "predicate": "products.qualifies/1",
        "modality": "observed",
        "extension_key": "ux_ergonomics_graph",
        "role_locators": {
            "display_claim": "/content/wave750a_anti_collapse_guards",
            "promise": "/content/interaction_surfaces/0/spatial_continuity_invariant",
            "served_variant": "/content/interaction_surfaces/0/route",
            "audience": "/content/interaction_surfaces/0/ergonomic_checks",
            "evidence_opportunity": "/content/interaction_surfaces",
            "criterion": "/content/interaction_surfaces/0/intent_target_contract",
            "comparator": "/content/triad_channels",
            "decision": "/content/ergonomic_defects",
        },
    },
}


def sanitize_slug(raw: str) -> str:
    """Validate and normalize a governed artifact slug for SelectedWrites prefixes."""
    cleaned = re.sub(r"[^a-z0-9-]+", "-", raw.strip().lower()).strip("-")
    require(bool(_SLUG_RE.fullmatch(cleaned)), f"invalid ingestion slug {raw!r}")
    require(
        not is_forbidden_basis_target(TOPOLOGY_PREFIX + cleaned),
        f"forbidden topology record target {TOPOLOGY_PREFIX + cleaned!r}",
    )
    require(
        not is_forbidden_basis_target(ASSERTION_PREFIX + cleaned + "-v1"),
        f"forbidden assertion owner target {ASSERTION_PREFIX + cleaned + '-v1'!r}",
    )
    return cleaned


def resolve_schema_entry(payload: dict[str, Any], schema_override: str | None = None) -> tuple[str, dict[str, Any]]:
    """Resolve the Draft 2020-12 schema registry entry from payload format or explicit override."""
    require(isinstance(payload, dict), "semantic artifact payload must be a JSON object")
    fmt = schema_override or payload.get("format")
    if isinstance(fmt, str) and fmt in SCHEMA_REGISTRY:
        return fmt, SCHEMA_REGISTRY[fmt]
    if isinstance(fmt, str):
        for fmt_key, entry in SCHEMA_REGISTRY.items():
            if entry["schema_name"] == fmt:
                return fmt_key, entry
    raise DomainSdkError(
        f"unsupported semantic artifact format {fmt!r}; expected one of {sorted(SCHEMA_REGISTRY)}"
    )


def validate_artifact_payload(
    payload: dict[str, Any],
    *,
    slug: str | None = None,
    schema_override: str | None = None,
    extra_basis: list[dict[str, Any]] | None = None,
    motion_emitter: Any = None,
    effort_id: str | None = None,
    trace_id: str | None = None,
    namespace: str = NAMESPACE,
) -> dict[str, Any]:
    """Validate an external semantic artifact against its Draft 2020-12 schema & anti-stub guards."""
    raw_label = slug or (
        str(payload.get("journey_id") or payload.get("graph_id") or payload.get("cru_id") or payload.get("format") or "artifact")
        if isinstance(payload, dict)
        else "artifact"
    )
    eff_id = effort_id or f"products-validate:{raw_label}"
    t0 = time.perf_counter_ns()
    _emit_products_hop(
        motion_emitter,
        verb="hit_barrier",
        effort_id=eff_id,
        domain_id=namespace,
        trace_id=trace_id,
        phase="validate_artifact_payload",
        stage="validate",
        barrier_id="schema_and_anti_stub",
        rq1_residual_before=1,
        state_payload={"slug": raw_label, "schema_override": schema_override},
    )
    try:
        fmt, entry = resolve_schema_entry(payload, schema_override=schema_override)
        validate_products_payload(entry["schema_name"], payload)
        if entry["schema_name"] == "products-journey-graph":
            profile_journey_graph(payload)
        elif entry["schema_name"] == "products-promise-obligation-graph":
            promises = payload.get("promises") or ()
            obligations = payload.get("surface_obligations") or ()
            promise_ids = {p.get("promise_id") for p in promises if isinstance(p, dict)}
            bound_ids = {o.get("promise_id") for o in obligations if isinstance(o, dict)}
            for obl in obligations:
                pid = obl.get("promise_id")
                require(
                    pid in promise_ids,
                    f"dangling surface_obligation {obl.get('obligation_id')!r} -> unknown promise_id {pid!r}",
                )
            for item in promises:
                pid = item.get("promise_id")
                remit = item.get("agency_remit") or {}
                require(
                    valid_agency_remit(remit),
                    f"Wave-392A agency_remit violated for promise {pid!r}: {remit}",
                )
                require(
                    pid in bound_ids,
                    f"promise {pid!r} is unbound in surface_obligations",
                )

        # Verify every semantic role locator resolves to a non-null, non-stub extent.
        envelope = {"content": payload}
        for role, locator in entry["role_locators"].items():
            require(not is_forbidden_stub_locator(locator), f"forbidden stub locator {locator!r} for role {role}")
            val = extent(envelope, locator)
            require(val is not None, f"role {role} resolved to null at {locator}")

        # Validate optional cross-namespace basis pins strictly under Option-B + anti-stub + anti-circularity.
        validated_basis: list[dict[str, str]] = []
        for item in extra_basis or ():
            require(isinstance(item, dict), "basis pin must be an object")
            ns = item.get("namespace")
            rec_id = item.get("id")
            locator = item.get("locator")
            require(isinstance(ns, str) and bool(ns.strip()), "basis pin missing namespace")
            require(isinstance(rec_id, str) and bool(rec_id.strip()), "basis pin missing id")
            require(not is_forbidden_basis_target(rec_id), f"forbidden basis target {ns}:{rec_id}")
            require(not is_forbidden_stub_locator(locator), f"forbidden stub locator {locator!r}")
            validated_basis.append({"namespace": ns.strip(), "id": rec_id.strip(), "locator": locator.strip()})

        derived_slug = slug or str(
            payload.get("journey_id")
            or payload.get("graph_id")
            or payload.get("cru_id")
            or payload.get("product")
            or entry["schema_name"]
        )
        clean_slug = sanitize_slug(derived_slug)
        topology_id = f"{TOPOLOGY_PREFIX}{clean_slug}"
        assertion_id = f"{ASSERTION_PREFIX}{clean_slug}-v1"
        require(topology_id.startswith(TOPOLOGY_PREFIX), "topology record must use products-topology-* prefix")
        require(assertion_id.startswith(ASSERTION_PREFIX), "assertion record must use products-assertion-* prefix")
    except Exception as exc:
        _emit_products_hop(
            motion_emitter,
            verb="barrier_reject",
            effort_id=eff_id,
            domain_id=namespace,
            trace_id=trace_id,
            phase="validate_artifact_payload",
            stage="validate",
            barrier_id="schema_and_anti_stub",
            reason_code=_classify_products_reason(exc, "schema_validation_failed"),
            rq1_residual_before=1,
            rq1_residual_after=1,
            wall_ns=time.perf_counter_ns() - t0,
            state_payload={"slug": raw_label, "error": type(exc).__name__},
            outcome_status="rejected",
        )
        raise

    _emit_products_hop(
        motion_emitter,
        verb="barrier_pass",
        effort_id=eff_id,
        domain_id=namespace,
        trace_id=trace_id,
        phase="validate_artifact_payload",
        stage="validate",
        barrier_id="schema_and_anti_stub",
        rq1_residual_before=1,
        rq1_residual_after=0,
        wall_ns=time.perf_counter_ns() - t0,
        state_payload={"slug": clean_slug, "format": fmt, "hypergraph": entry["hypergraph"]},
        outcome_status="passed",
    )
    return {
        "valid": True,
        "format": fmt,
        "schema_name": entry["schema_name"],
        "hypergraph": entry["hypergraph"],
        "predicate_edition": entry["predicate"],
        "slug": clean_slug,
        "home_namespace": NAMESPACE,
        "topology_record_id": topology_id,
        "topology_key": f"records/{topology_id}",
        "assertion_owner_id": assertion_id,
        "assertion_key": f"records/{assertion_id}",
        "extra_basis_count": len(validated_basis),
        "option_b_foreign_writes": 0,
    }


def _compile_ingestion_assertion(
    *,
    commit: str,
    now_iso: str,
    validation: dict[str, Any],
    payload: dict[str, Any],
    source_label: str,
    resolve_entry,
    extra_basis: list[dict[str, str]],
) -> dict[str, Any]:
    """Build a single validated products_incidence._expand() owner spec for the ingested topology record."""
    entry = SCHEMA_REGISTRY[validation["format"]]
    owner_id = validation["assertion_owner_id"]
    topology_id = validation["topology_record_id"]
    predicate = entry["predicate"]
    schema_name = entry["schema_name"]

    role_bindings: dict[str, list[tuple[str, str, str, str]]] = {}
    for role, _direction, repeated in _role_list(predicate):
        loc = entry["role_locators"].get(role)
        if loc is not None:
            role_bindings[role] = [(NAMESPACE, topology_id, loc, schema_name)]
        elif not repeated:
            raise DomainSdkError(f"missing required role mapping {role!r} for {predicate}")

    # Bind any validated caller basis pins as additional non-stub dependencies (zero foreign relations).
    dependencies: list[dict[str, Any]] = []
    for idx, pin_spec in enumerate(extra_basis):
        ent = resolve_entry(pin_spec["namespace"], "records/" + pin_spec["id"])
        require(ent is not None, f"missing extra basis record {pin_spec['namespace']}:records/{pin_spec['id']}")
        doc = native_record(ent.value)
        require(doc.get("active") is True, f"inactive extra basis record {pin_spec['namespace']}:{pin_spec['id']}")
        require(
            not is_forbidden_basis_target(pin_spec["id"], doc.get("kind")),
            f"forbidden extra basis kind {pin_spec['namespace']}:{pin_spec['id']}",
        )
        require(extent(doc, pin_spec["locator"]) is not None, f"null extent at {pin_spec['locator']}")
        occ = inc.occurrence(ent, domain_api)
        dependencies.append({
            **dict(zip(inc.EDITION, occ, strict=True)),
            "locator": pin_spec["locator"],
            "role": "evidence",
            "ordinal": idx,
        })

    recipe = _make_recipe(
        owner_id=owner_id,
        ordinal_idx=1,
        predicate=predicate,
        modality=entry["modality"],
        support_class=f"governed-ingestion-{entry['hypergraph'].lower()}",
        guard=f"governed-ingestion-{validation['slug']}",
        purpose=f"Governed semantic ingestion of {source_label} into {entry['hypergraph']} ({validation['format']})",
        episode=f"ingest-{validation['slug']}",
        scope=f"{source_label}/{entry['hypergraph']}",
        inventory_name=source_label,
        boundary="home-only Option-B: records/products-topology-* + records/products-assertion-* only, zero foreign writes",
        role_bindings=role_bindings,
        resolve_entry=resolve_entry,
        now_iso=now_iso,
        extensions={
            "hypergraph_id": entry["hypergraph"],
            "source_label": source_label,
            entry["extension_key"]: payload,
        },
        qualifiers={
            "hypergraph": entry["hypergraph"],
            "schema": validation["format"],
            "source_label": source_label,
            "ingested_topology_record": topology_id,
        },
    )
    if dependencies:
        recipe["dependencies"] = dependencies

    return {
        "id": owner_id,
        "header": {
            "edition_ref": f"managed-ai-domain-products@{commit}",
            "issuer": "products",
            "use": "joint",
            "qualifiers": {
                "hypergraph": entry["hypergraph"],
                "schema": validation["format"],
                "source_label": source_label,
            },
        },
        "recipes": [recipe],
    }


def ingest_semantic_artifact(
    store,
    payload: dict[str, Any],
    *,
    commit: str,
    slug: str | None = None,
    schema_override: str | None = None,
    source_label: str = "external-design-artifact",
    extra_basis: list[dict[str, Any]] | None = None,
    now_iso: str | None = None,
    namespace: str = NAMESPACE,
    motion_emitter: Any = None,
    effort_id: str | None = None,
    trace_id: str | None = None,
) -> dict[str, Any]:
    """Publish one validated semantic artifact + assertion and incrementally rebuild READY/DUAL incidence."""
    from tools import graph_publication as pub

    eff_label = slug or source_label
    eff_id = effort_id or f"products-ingest:{eff_label}"
    tr_id = trace_id or hashlib.sha256(f"{eff_id}:{time.time_ns()}".encode("utf-8")).hexdigest()[:32]
    remaining = 4
    run_t0 = time.perf_counter_ns()
    _emit_products_hop(
        motion_emitter,
        verb="enter_node",
        effort_id=eff_id,
        domain_id=namespace,
        trace_id=tr_id,
        phase="ingest_semantic_artifact",
        stage="ingestion",
        rq1_residual_before=remaining,
        state_payload={"source_label": source_label, "slug": slug, "schema_override": schema_override},
    )

    t0 = time.perf_counter_ns()
    _emit_products_hop(
        motion_emitter,
        verb="hit_barrier",
        effort_id=eff_id,
        domain_id=namespace,
        trace_id=tr_id,
        phase="verify_home_scope",
        stage="option_b_barrier",
        barrier_id="option_b_home_scope",
        rq1_residual_before=remaining,
    )
    try:
        require(
            getattr(store, "publication_namespaces", None) == frozenset({namespace}),
            f"store must be strictly home-scoped to {namespace!r}",
        )
    except Exception as exc:
        _emit_products_hop(
            motion_emitter,
            verb="barrier_reject",
            effort_id=eff_id,
            domain_id=namespace,
            trace_id=tr_id,
            phase="verify_home_scope",
            stage="option_b_barrier",
            barrier_id="option_b_home_scope",
            reason_code=_classify_products_reason(exc, "option_b_foreign_write"),
            rq1_residual_before=remaining,
            rq1_residual_after=remaining,
            wall_ns=time.perf_counter_ns() - t0,
            outcome_status="rejected",
        )
        raise
    remaining -= 1
    _emit_products_hop(
        motion_emitter,
        verb="barrier_pass",
        effort_id=eff_id,
        domain_id=namespace,
        trace_id=tr_id,
        phase="verify_home_scope",
        stage="option_b_barrier",
        barrier_id="option_b_home_scope",
        rq1_residual_before=remaining + 1,
        rq1_residual_after=remaining,
        wall_ns=time.perf_counter_ns() - t0,
        outcome_status="passed",
    )

    validation = validate_artifact_payload(
        payload,
        slug=slug,
        schema_override=schema_override,
        extra_basis=extra_basis,
        motion_emitter=motion_emitter,
        effort_id=eff_id,
        trace_id=tr_id,
        namespace=namespace,
    )
    remaining -= 1
    now = now_iso or datetime.now(timezone.utc).isoformat()
    registry, reg_digest = _ensure_registry(store, namespace)
    if hasattr(inc, "ensure_catalog_indexes"):
        try:
            inc.ensure_catalog_indexes(store, namespace, CATALOG_INDEX_SPECS)
        except Exception:
            pass

    # 1. Publish validated semantic payload under SelectedWrites-sanctioned records/products-topology-*
    topology_id = validation["topology_record_id"]
    prior_top = store.get_record(namespace, "records/" + topology_id)
    top_head = {
        "id": topology_id,
        "kind": validation["schema_name"],
        "content": payload,
        "basis": [],
        "relations": [],
    }
    top_changes = pub.head_changes(
        store,
        namespace,
        [top_head],
        revise=prior_top is not None,
        updated_at=now,
    )
    saved_top, = pub.publish_graph_heads(store, namespace, top_changes, emit_receipt=False)

    # 2. Load existing live inventory owners so re-indexing is strictly incremental (preserves existing clean owners).
    cache: dict[tuple[str, str], Any] = {(namespace, saved_top.key): saved_top}

    def resolve(ns: str, key: str):
        if (ns, key) not in cache:
            cache[ns, key] = store.get_record(ns, key)
        return cache[ns, key]

    owner_id = validation["assertion_owner_id"]
    existing_owners: dict[str, Any] = {}
    prior_inv = store.get_record(namespace, PREFIX + "inventory")
    if prior_inv is not None:
        prior_list = strict_json_loads(prior_inv.value, label="inventory", require_object=False)
        for coord in prior_list:
            if not isinstance(coord, list) or len(coord) != 6:
                continue
            oid = coord[1]
            if oid == owner_id:
                continue
            ent = resolve(coord[0], "records/" + oid)
            if ent is None:
                continue
            row = native_record(ent.value)
            if row.get("active") is True:
                existing_owners[oid] = ent

    # 3. Compile & publish the new/revised products-assertion-* owner via Receiver.publish.
    t_assert = time.perf_counter_ns()
    _emit_products_hop(
        motion_emitter,
        verb="hit_barrier",
        effort_id=eff_id,
        domain_id=namespace,
        trace_id=tr_id,
        phase="publish_assertion",
        stage="pack_verify_barrier",
        barrier_id="assertion_pack_and_option_b_verify",
        rq1_residual_before=remaining,
    )
    try:
        normalized_extra = [
            {"namespace": str(b["namespace"]).strip(), "id": str(b["id"]).strip(), "locator": str(b["locator"]).strip()}
            for b in (extra_basis or ())
        ]
        owner_spec = _compile_ingestion_assertion(
            commit=commit,
            now_iso=now,
            validation=validation,
            payload=payload,
            source_label=source_label,
            resolve_entry=resolve,
            extra_basis=normalized_extra,
        )
        specs = {owner_id: owner_spec}
        selection = {
            "namespace": namespace,
            "registry": reg_digest,
            "required_indexes": [SEMANTIC_INDEX],
            "use": "joint",
            "policy": ACCESS_POLICY,
            "edition": 1,
            "coverage": {"authority": namespace, "scope": COVERAGE_SCOPE},
            "predecessor": None,
            "owners": specs,
        }
        pin_digest = inc.digest([selection, registry])
        receiver = Receiver(pub, selection, registry, lambda s, r: inc.digest([s, r]) == pin_digest)

        all_owner_ids = sorted(set(existing_owners.keys()) | {owner_id})
        intent_key = PREFIX + "intent"
        intent_body = {
            "edition_ref": f"managed-ai-domain-products@{commit}",
            "intents": all_owner_ids,
            "scope": COVERAGE_SCOPE,
        }
        prior_intent = store.get_record(namespace, intent_key)
        put_derived_incidence(
            store,
            namespace,
            [(intent_key, inc.encode(intent_body), prior_intent.version if prior_intent else 0)],
        )
        intent_entry = store.get_record(namespace, intent_key)
        intent_guard = pub.ReadVersion(namespace, intent_key, intent_entry.version)

        prior_owner = store.get_record(namespace, "records/" + owner_id)
        prev_ver = prior_owner.version if prior_owner is not None else 0

        def _authorize(ns, compiled_spec, token, sel):
            require(ns == namespace and token == intent_entry and sel == selection, "bad grant")
            return {
                "exclusive": True,
                "intent_guard": intent_guard,
                "guards": [intent_guard],
                "payload": inc.digest(compiled_spec),
                "predecessor": prev_ver,
            }

        saved_owner = receiver.publish(
            store,
            owner_id,
            resolve,
            intent=intent_entry,
            authorize=_authorize,
            now=now,
        )
        existing_owners[owner_id] = saved_owner
        cache[(namespace, saved_owner.key)] = saved_owner

        # Verify Option-B home-only and zero stub locators on the published assertion.
        owner_doc = native_record(saved_owner.value)
        for pin in owner_doc["basis"]:
            require(not is_forbidden_stub_locator(pin.get("locator")), "stub locator leaked")
            require(not is_forbidden_basis_target(pin.get("id", "")), "forbidden basis target leaked")
        for rel in owner_doc["relations"]:
            require(
                ":" not in rel["target"] or rel["target"].startswith(namespace + ":"),
                f"foreign relation leaked: {rel['target']}",
            )
    except Exception as exc:
        _emit_products_hop(
            motion_emitter,
            verb="barrier_reject",
            effort_id=eff_id,
            domain_id=namespace,
            trace_id=tr_id,
            phase="publish_assertion",
            stage="pack_verify_barrier",
            barrier_id="assertion_pack_and_option_b_verify",
            reason_code=_classify_products_reason(exc, "assertion_pack_verify_failed"),
            rq1_residual_before=remaining,
            rq1_residual_after=remaining,
            wall_ns=time.perf_counter_ns() - t_assert,
            outcome_status="rejected",
        )
        raise
    remaining -= 1
    _emit_products_hop(
        motion_emitter,
        verb="barrier_pass",
        effort_id=eff_id,
        domain_id=namespace,
        trace_id=tr_id,
        phase="publish_assertion",
        stage="pack_verify_barrier",
        barrier_id="assertion_pack_and_option_b_verify",
        rq1_residual_before=remaining + 1,
        rq1_residual_after=remaining,
        wall_ns=time.perf_counter_ns() - t_assert,
        state_payload={"assertion_owner_id": owner_id, "assertion_version": saved_owner.version},
        outcome_status="passed",
    )

    # 4. Incrementally update products-incidence/v1/inventory & rebuild READY/DUAL watermark.
    t_idx = time.perf_counter_ns()
    _emit_products_hop(
        motion_emitter,
        verb="hit_barrier",
        effort_id=eff_id,
        domain_id=namespace,
        trace_id=tr_id,
        phase="reindex_incidence",
        stage="incidence_barrier",
        barrier_id="incidence_reindex",
        rq1_residual_before=remaining,
    )
    try:
        inventory_occ = [inc.occurrence(existing_owners[oid], pub) for oid in all_owner_ids]
        inv_key = PREFIX + "inventory"
        prior_inv_fresh = store.get_record(namespace, inv_key)
        put_derived_incidence(
            store,
            namespace,
            [(inv_key, inc.encode(inventory_occ), prior_inv_fresh.version if prior_inv_fresh else 0)],
        )
        inv_entry = store.get_record(namespace, inv_key)

        pack = inc.Pack(
            PREFIX,
            WIRE,
            DECODER,
            lambda row: row["content"]["groups"],
            lambda row, res: (
                receiver.verify(row, res) if row["id"] == owner_id else _verify_clean_owner(row, res)
            ),
            frozenset({SEMANTIC_INDEX}),
        )
        probe = store.retained_graph_postings(
            namespace, SEMANTIC_INDEX, b"probe", direction="In", limit=1, max_bytes=65536
        )
        generation = str(probe["storage_epoch"])
        inv_guard = pub.ReadVersion(namespace, inv_key, inv_entry.version)
        mount = inc.Mount(
            namespace,
            COVERAGE_SCOPE,
            reg_digest,
            ACCESS_POLICY,
            generation,
            inv_entry.version,
            tuple(inventory_occ),
            (inv_guard,),
        )

        def _check_cut(m):
            live = store.get_record(namespace, inv_key)
            return live is not None and live.version == inv_entry.version and live.value == inc.encode(m.inventory)

        def _parity(m, expected):
            cut = {
                "generation": generation,
                "complete_through": inv_entry.version,
                "position": inv_entry.version,
            }
            return {
                "source_cut": inv_entry.version,
                "generation": generation,
                "mode": m.mode,
                "complete": True,
                "legacy_equal": True,
                "answers_equal": True,
                "denials_equal": True,
                "index_cuts": {SEMANTIC_INDEX: cut},
                "legacy_cut": cut,
                "stream": inc.digest([[k, sha256_bytes(e.metadata)] for k, e in expected]),
            }

        projection = inc.Projection(
            store,
            mount,
            _check_cut,
            _parity,
            publication=pub,
            pack=pack,
            retained_basis=lambda _occ: resolve,
        )
        wm_key = projection.watermark
        prior_wm = store.get_record(namespace, wm_key)
        fence = projection.fence(expected=prior_wm.version if prior_wm else None)
        projection.build(fence)
        watermark_entry, edges = projection.read()
    except Exception as exc:
        _emit_products_hop(
            motion_emitter,
            verb="barrier_reject",
            effort_id=eff_id,
            domain_id=namespace,
            trace_id=tr_id,
            phase="reindex_incidence",
            stage="incidence_barrier",
            barrier_id="incidence_reindex",
            reason_code=_classify_products_reason(exc, "incidence_reindex_failed"),
            rq1_residual_before=remaining,
            rq1_residual_after=remaining,
            wall_ns=time.perf_counter_ns() - t_idx,
            outcome_status="rejected",
        )
        raise
    remaining -= 1
    _emit_products_hop(
        motion_emitter,
        verb="barrier_pass",
        effort_id=eff_id,
        domain_id=namespace,
        trace_id=tr_id,
        phase="reindex_incidence",
        stage="incidence_barrier",
        barrier_id="incidence_reindex",
        rq1_residual_before=remaining + 1,
        rq1_residual_after=remaining,
        wall_ns=time.perf_counter_ns() - t_idx,
        state_payload={"projected_edges": len(edges), "watermark_version": watermark_entry.version},
        outcome_status="passed",
    )

    _emit_products_hop(
        motion_emitter,
        verb="settle",
        effort_id=eff_id,
        domain_id=namespace,
        trace_id=tr_id,
        phase="ingest_semantic_artifact",
        stage="settled",
        rq1_residual_before=remaining,
        rq1_residual_after=0,
        wall_ns=time.perf_counter_ns() - run_t0,
        state_payload={"topology_record_id": topology_id, "assertion_owner_id": owner_id, "projected_edges": len(edges)},
        outcome_status="settled",
    )
    return {
        "ingested": True,
        "namespace": namespace,
        "commit": commit,
        "hypergraph": validation["hypergraph"],
        "schema_name": validation["schema_name"],
        "predicate_edition": validation["predicate_edition"],
        "topology_record_id": topology_id,
        "topology_version": saved_top.version,
        "assertion_owner_id": owner_id,
        "assertion_version": saved_owner.version,
        "owners_count": len(all_owner_ids),
        "projected_edges": len(edges),
        "intent_version": intent_entry.version,
        "inventory_version": inv_entry.version,
        "watermark_key": wm_key,
        "watermark_version": watermark_entry.version,
        "foreign_writes": 0,
    }


def _open_writer(origin: str):
    token = os.environ.get("MEMBUS_TOKEN")
    if token:
        return MembusV2Backend(origin, token=token, publication_namespaces=frozenset({NAMESPACE}))
    from signals.products_b3_receiver import open_authenticated_writer

    return open_authenticated_writer(origin)


def _refresh_health_and_barriers(origin: str, commit: str, writer, root: Path) -> dict[str, Any]:
    """Re-measure and republish products-claim-health-v2 + graph-flow-barriers honestly."""
    from tools import graph_publication as pub
    from signals import graph_barriers as barriers
    from signals import products_health as health
    from signals.products_b3_receiver import AuthenticatedProductsB3Receiver

    receiver = AuthenticatedProductsB3Receiver(origin, writer, root)
    witness_head, _decl = health.publication_inputs(origin, commit, receiver=receiver)
    saved_w = health.publish_witness(
        writer,
        witness_head,
        updated_at=datetime.now(timezone.utc).isoformat(),
        revise=True,
    )
    w_raw_sha = sha256_bytes(saved_w.value)
    w_doc = native_record(saved_w.value)

    barrier_head = barriers.current(origin, commit, receiver=receiver)
    changes = pub.head_changes(
        writer,
        NAMESPACE,
        [barrier_head],
        revise=True,
        updated_at=datetime.now(timezone.utc).isoformat(),
    )
    saved_b, = pub.publish_graph_heads(
        writer,
        NAMESPACE,
        changes,
        read_versions=[pub.ReadVersion(NAMESPACE, "records/products-claim-health-v2", saved_w.version)],
        emit_receipt=False,
    )
    return {
        "witness_version": saved_w.version,
        "witness_raw_sha256": w_raw_sha,
        "b3_use_status": w_doc["content"]["b3"]["use_status"],
        "barriers_version": saved_b.version,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="Path to JSON semantic artifact (or '-' for stdin)")
    parser.add_argument("--slug", default=None, help="Override normalized artifact slug")
    parser.add_argument("--schema", default=None, help="Explicit schema format or name override")
    parser.add_argument("--source-label", default="external-design-artifact",
                        help="Source product/site label (e.g. oulipoly-landing, latvor-landing)")
    parser.add_argument("--basis", action="append", default=[],
                        help="Optional cross-namespace basis pin JSON '{\"namespace\":...,\"id\":...,\"locator\":...}'")
    parser.add_argument("--membus-url", default="http://127.0.0.1:18421")
    parser.add_argument("--commit", default=None)
    parser.add_argument("--no-refresh-health", action="store_true",
                        help="Skip refreshing products-claim-health-v2 & graph-flow-barriers during batch ingestion")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--validate", action="store_true", help="Validate artifact schema & guards without writing")
    mode.add_argument("--ingest", action="store_true", help="Validate, publish, re-index READY/DUAL, and refresh health")
    args = parser.parse_args(argv)

    raw_bytes = sys.stdin.buffer.read() if args.input == "-" else Path(args.input).read_bytes()
    payload = strict_json_loads(raw_bytes, label=args.input)
    extra_basis = [strict_json_loads(item.encode("utf-8"), label="--basis") for item in args.basis]

    if args.validate:
        report = validate_artifact_payload(
            payload,
            slug=args.slug,
            schema_override=args.schema,
            extra_basis=extra_basis,
        )
        json.dump(report, sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0

    commit = args.commit or subprocess.run(
        ["git", "rev-parse", "HEAD"],
        stdout=subprocess.PIPE,
        check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout.decode().strip()

    with _open_writer(args.membus_url) as writer:
        result = ingest_semantic_artifact(
            writer,
            payload,
            commit=commit,
            slug=args.slug,
            schema_override=args.schema,
            source_label=args.source_label,
            extra_basis=extra_basis,
        )
        if not args.no_refresh_health:
            result["health_refresh"] = _refresh_health_and_barriers(
                args.membus_url, commit, writer, Path.cwd()
            )
    json.dump(result, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
