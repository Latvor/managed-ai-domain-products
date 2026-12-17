#!/usr/bin/env python3
"""Deterministic Tier-0/1 structural user-journey graph and compounding-cost profiler.

Profiles `products-journey-graph/1` documents for the 4-stage continuous
graph-coupled Product probing loop (`ingest-journey-graph -> probe-and-enrich
-> predict-and-recompose -> validate-and-settle`):
- Enforces the `flash` Mechanism A 3-Way Triad `(C_journey, C_graph, C_fidelity)`.
- Computes end-to-end journey cost and cross-surface hops (`web <-> CLI <-> dashboard <-> IDE/PR`).
- Computes compounding daily action cost (`f_daily * cost_step`) for repeated actions.
- Detects dead ends, missing recovery paths, unmodeled surface hops, sibling-flow
  asymmetries, and unverified `Product <-> Code` / sibling-domain contract seams.
"""

from __future__ import annotations

import argparse
import heapq
import json
import math
import sys
from collections import deque
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from products_journey_growth_bounds import (
    evaluate_journey_growth_bounds,
    validate_node_growth_fields,
)

sys.dont_write_bytecode = True

JOURNEY_GRAPH_FORMAT = "products-journey-graph/1"
JOURNEY_PROFILE_FORMAT = "products-journey-profile/1"

PRODUCT_LENSES: frozenset[str] = frozenset(
    {
        "onboarding-activation",
        "journey-continuity-recovery",
        "sibling-flow-symmetry",
        "cognitive-optical-load",
        "copy-claim-honesty",
        "compounding-action-cost",
    }
)
TRIAD_CHANNELS: tuple[str, ...] = ("C_journey", "C_graph", "C_fidelity")
TRIAD_FIELDS: frozenset[str] = frozenset({"model_floor", "mechanism", "channels"})
TRIAD_MECHANISMS: frozenset[str] = frozenset(
    {"A_direct_triad", "A_direct_triad_with_repo_invariants", "mechanism_a"}
)
NODE_FIELDS: frozenset[str] = frozenset(
    {
        "id",
        "kind",
        "surface",
        "daily_frequency",
        "cognitive_decisions",
        "clicks_or_switches",
        "wait_ms",
        "recovery_loop_cost",
        "contract_seam",
        "growth_class",
        "enforced_by",
        "control_mode",
        "control_mode_policy",
        "read_share",
        "ceiling_violation",
        "solver_contract_verified",
        "loop_multiplier",
        "safety_boundary_reason",
        "bounds",
        "trajectory",
        "workload",
    }
)
SIBLING_FLOW_FIELDS: frozenset[str] = frozenset(
    {"flow_id", "dimension", "steps_count", "has_recovery", "surfaces", "daily_cost_score"}
)
NODE_KINDS: frozenset[str] = frozenset(
    {"step", "decision", "wait", "error", "recovery", "terminal"}
)
EDGE_KINDS: frozenset[str] = frozenset(
    {"next", "branch", "error", "recovery", "surface-hop"}
)
SURFACES: frozenset[str] = frozenset(
    {"web", "cli", "dashboard", "ide", "pr", "api", "email", "mobile"}
)
SEAM_DOMAINS: frozenset[str] = frozenset(
    {
        "code",
        "writing",
        "presentation",
        "business",
        "media",
        "ui-workflows",
        "ai-system-building",
        "coordination",
    }
)
WORKLOAD_MODES: frozenset[str] = frozenset({"journey", "journey_free"})
SIBLING_DIMENSIONS: frozenset[str] = frozenset(
    {"tier", "platform", "provider", "surface"}
)
TOP_LEVEL_FIELDS: frozenset[str] = frozenset(
    {
        "format",
        "journey_id",
        "entry_node",
        "terminal_nodes",
        "objective_terminals",
        "lens",
        "workload_mode",
        "distribution_envelope",
        "horizon_days",
        "weight_by_growth",
        "provenance",
        "triad_contract",
        "nodes",
        "edges",
        "sibling_flows",
    }
)
EDGE_FIELDS: frozenset[str] = frozenset(
    {"source", "target", "kind", "roles", "is_recovery", "is_surface_hop", "probability", "hop_overhead"}
)
CONTRACT_SEAM_FIELDS: frozenset[str] = frozenset({"domain", "target", "verified", "edition_pin"})
EDITION_PIN_FIELDS: frozenset[str] = frozenset(
    {"origin_instance", "record_id", "revision", "sha256", "body_sha256"}
)
DISTRIBUTION_ENVELOPE_REQUIRED: frozenset[str] = frozenset(
    {"envelope_id", "metric", "window_samples", "lower_bound", "upper_bound"}
)
DISTRIBUTION_ENVELOPE_OPTIONAL: frozenset[str] = frozenset(
    {"confidence_alpha", "estimator", "edition_pin"}
)
PROVENANCE_FIELDS: frozenset[str] = frozenset({"producer", "route_count", "source_ref", "edition_pin"})
_HEX_LOWER: frozenset[str] = frozenset("0123456789abcdef")

WEIGHT_COGNITIVE = 2.0
WEIGHT_CLICK_OR_SWITCH = 1.0
WEIGHT_WAIT_SECOND = 0.5
HIGH_FREQUENCY_DAILY_MIN = 10.0
ASYMMETRY_RATIO_THRESHOLD = 1.5


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _is_nonneg_int(val: Any) -> bool:
    return type(val) is int and val >= 0


def _is_nonneg_finite(val: Any) -> bool:
    return not isinstance(val, bool) and isinstance(val, (int, float)) and math.isfinite(val) and val >= 0.0


def _is_finite_number(val: Any) -> bool:
    return not isinstance(val, bool) and isinstance(val, (int, float)) and math.isfinite(val)


def _is_sha256_hex(val: Any) -> bool:
    return isinstance(val, str) and len(val) == 64 and all(ch in _HEX_LOWER for ch in val)


def _validate_edition_pin(raw: Any, *, context: str) -> dict[str, Any]:
    _require(isinstance(raw, Mapping), f"{context}.edition_pin must be an object")
    _require(set(raw.keys()) == EDITION_PIN_FIELDS, f"{context}.edition_pin keys must match EditionPin")
    _require(
        isinstance(raw.get("origin_instance"), str) and bool(raw["origin_instance"].strip()),
        f"{context}.edition_pin.origin_instance must be non-empty",
    )
    _require(
        isinstance(raw.get("record_id"), str) and bool(raw["record_id"].strip()),
        f"{context}.edition_pin.record_id must be non-empty",
    )
    _require(
        type(raw.get("revision")) is int and raw["revision"] >= 1,
        f"{context}.edition_pin.revision must be an integer >= 1",
    )
    _require(_is_sha256_hex(raw.get("sha256")), f"{context}.edition_pin.sha256 must be 64-char lowercase hex")
    _require(
        _is_sha256_hex(raw.get("body_sha256")),
        f"{context}.edition_pin.body_sha256 must be 64-char lowercase hex",
    )
    return {
        "body_sha256": raw["body_sha256"],
        "origin_instance": raw["origin_instance"],
        "record_id": raw["record_id"],
        "revision": raw["revision"],
        "sha256": raw["sha256"],
    }


def _validate_distribution_envelope(raw: Any) -> dict[str, Any]:
    _require(isinstance(raw, Mapping), "distribution_envelope must be an object")
    keys = set(raw.keys())
    _require(
        DISTRIBUTION_ENVELOPE_REQUIRED.issubset(keys)
        and keys.issubset(DISTRIBUTION_ENVELOPE_REQUIRED | DISTRIBUTION_ENVELOPE_OPTIONAL),
        "distribution_envelope fields differ from schema",
    )
    _require(
        isinstance(raw.get("envelope_id"), str) and bool(raw["envelope_id"].strip()),
        "distribution_envelope.envelope_id must be non-empty",
    )
    _require(
        isinstance(raw.get("metric"), str) and bool(raw["metric"].strip()),
        "distribution_envelope.metric must be non-empty",
    )
    _require(
        type(raw.get("window_samples")) is int and raw["window_samples"] >= 1,
        "distribution_envelope.window_samples must be an integer >= 1",
    )
    low, high = raw.get("lower_bound"), raw.get("upper_bound")
    _require(_is_finite_number(low) and _is_finite_number(high), "distribution_envelope bounds must be finite numbers")
    _require(float(low) <= float(high), "distribution_envelope.lower_bound must be <= upper_bound")
    out: dict[str, Any] = {
        "envelope_id": raw["envelope_id"],
        "lower_bound": float(low),
        "metric": raw["metric"],
        "upper_bound": float(high),
        "window_samples": raw["window_samples"],
    }
    if "confidence_alpha" in raw:
        alpha = raw["confidence_alpha"]
        _require(
            _is_finite_number(alpha) and 0.0 <= float(alpha) <= 1.0,
            "distribution_envelope.confidence_alpha must be in [0, 1]",
        )
        out["confidence_alpha"] = float(alpha)
    if "estimator" in raw:
        est = raw["estimator"]
        _require(isinstance(est, str) and bool(est.strip()), "distribution_envelope.estimator must be non-empty")
        out["estimator"] = est
    if "edition_pin" in raw:
        out["edition_pin"] = _validate_edition_pin(raw["edition_pin"], context="distribution_envelope")
    return out


def _validate_provenance(raw: Any) -> dict[str, Any] | None:
    if raw is None:
        return None
    _require(isinstance(raw, Mapping), "provenance must be an object")
    _require(set(raw.keys()).issubset(PROVENANCE_FIELDS), "provenance carries unsupported keys")
    _require(
        isinstance(raw.get("producer"), str) and bool(raw["producer"].strip()),
        "provenance.producer must be non-empty",
    )
    if "route_count" in raw:
        _require(_is_nonneg_int(raw["route_count"]), "provenance.route_count must be a non-negative integer")
    if "source_ref" in raw:
        _require(
            isinstance(raw["source_ref"], str) and bool(raw["source_ref"].strip()),
            "provenance.source_ref must be non-empty",
        )
    if "edition_pin" in raw:
        _validate_edition_pin(raw["edition_pin"], context="provenance")
    return dict(raw)


def _strict_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        _require(key not in out, f"duplicate JSON key {key!r}")
        out[key] = value
    return out


def _reject_constant(token: str) -> Any:
    raise ValueError(f"non-standard JSON constant {token!r} rejected")


def load_strict_json(path: Path, max_bytes: int = 4 * 1024 * 1024) -> dict[str, Any]:
    """Read and strictly decode a bounded ordinary JSON object file."""
    _require(path.exists() and not path.is_symlink() and path.is_file(), f"missing ordinary file: {path}")
    _require(path.stat().st_size <= max_bytes, f"file exceeds {max_bytes} bytes: {path}")
    try:
        parsed = json.loads(
            path.read_bytes().decode("utf-8"),
            object_pairs_hook=_strict_pairs,
            parse_constant=_reject_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid JSON in {path}: {exc}") from exc
    if not isinstance(parsed, dict):
        raise TypeError("journey graph must be a JSON object")
    return parsed


def _validate_triad_contract(doc: Mapping[str, Any]) -> dict[str, Any]:
    triad = doc.get("triad_contract")
    if not isinstance(triad, Mapping):
        raise TypeError("triad_contract must be an object")
    extra = sorted(set(triad.keys()) - TRIAD_FIELDS)
    _require(not extra, f"triad_contract carries unsupported keys: {extra}")
    raw_floor = triad.get("model_floor")
    _require(isinstance(raw_floor, str) and bool(raw_floor.strip()), "triad_contract.model_floor must be non-empty")
    model_floor = raw_floor.strip()
    mech = triad.get("mechanism")
    _require(
        isinstance(mech, str) and mech in TRIAD_MECHANISMS,
        f"triad_contract.mechanism must be one of {sorted(TRIAD_MECHANISMS)}",
    )
    ch = triad.get("channels")
    _require(
        isinstance(ch, list) and set(ch) == set(TRIAD_CHANNELS) and len(ch) == len(TRIAD_CHANNELS),
        f"triad_contract.channels must contain exactly {list(TRIAD_CHANNELS)}",
    )
    return {"channels": list(TRIAD_CHANNELS), "mechanism": mech, "model_floor": model_floor}


def _validate_nodes(raw_nodes: Any) -> dict[str, dict[str, Any]]:
    _require(isinstance(raw_nodes, list) and len(raw_nodes) > 0, "nodes must be a non-empty list")
    nodes: dict[str, dict[str, Any]] = {}
    for row in raw_nodes:
        _require(isinstance(row, Mapping), "every node must be an object")
        extra_node_keys = sorted(set(row.keys()) - NODE_FIELDS)
        _require(not extra_node_keys, f"node carries unsupported keys: {extra_node_keys}")
        nid = row.get("id")
        _require(isinstance(nid, str) and bool(nid.strip()), "node requires non-empty id")
        _require(nid not in nodes, f"duplicate node id {nid!r}")
        _require(row.get("kind") in NODE_KINDS, f"invalid node kind for {nid!r}")
        _require(row.get("surface") in SURFACES, f"invalid node surface for {nid!r}")
        _require(_is_nonneg_finite(row.get("daily_frequency")), f"invalid daily_frequency on {nid!r}")
        _require(_is_nonneg_int(row.get("cognitive_decisions")), f"invalid cognitive_decisions on {nid!r}")
        _require(_is_nonneg_int(row.get("clicks_or_switches")), f"invalid clicks_or_switches on {nid!r}")
        _require(_is_nonneg_int(row.get("wait_ms")), f"invalid wait_ms on {nid!r}")
        _require(_is_nonneg_finite(row.get("recovery_loop_cost")), f"invalid recovery_loop_cost on {nid!r}")
        seam = row.get("contract_seam")
        if seam is not None:
            _require(isinstance(seam, Mapping), f"contract_seam on {nid!r} must be an object")
            _require(
                set(seam.keys()).issubset(CONTRACT_SEAM_FIELDS),
                f"contract_seam on {nid!r} carries unsupported keys",
            )
            _require(seam.get("domain") in SEAM_DOMAINS, f"invalid contract_seam.domain on {nid!r}")
            _require(isinstance(seam.get("target"), str) and bool(seam["target"].strip()), f"invalid contract_seam.target on {nid!r}")
            _require(isinstance(seam.get("verified"), bool), f"contract_seam.verified on {nid!r} must be bool")
            if "edition_pin" in seam:
                _validate_edition_pin(seam["edition_pin"], context=f"nodes[{nid!r}].contract_seam")
        validate_node_growth_fields(nid, row)
        nodes[nid] = dict(row)
    return nodes


def _validate_edges(raw_edges: Any, nodes: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    _require(isinstance(raw_edges, list), "edges must be a list")
    edges: list[dict[str, Any]] = []
    for edge in raw_edges:
        _require(isinstance(edge, Mapping), "every edge must be an object")
        _require(set(edge.keys()).issubset(EDGE_FIELDS), "edge carries unsupported keys")
        src, dst, kind = edge.get("source"), edge.get("target"), edge.get("kind")
        _require(isinstance(src, str) and src in nodes, f"unknown edge source {src!r}")
        _require(isinstance(dst, str) and dst in nodes, f"unknown edge target {dst!r}")
        _require(kind in EDGE_KINDS, f"invalid edge kind {kind!r}")
        raw_roles = edge.get("roles", ())
        _require(
            isinstance(raw_roles, (list, tuple)) and all(r in EDGE_KINDS for r in raw_roles),
            f"edge roles must be a list of valid edge kinds on {src}->{dst}",
        )
        roles = set(raw_roles) | {kind}
        if "is_recovery" in edge:
            _require(isinstance(edge["is_recovery"], bool), f"edge is_recovery must be bool on {src}->{dst}")
            if edge["is_recovery"]:
                roles.add("recovery")
        if "is_surface_hop" in edge:
            _require(isinstance(edge["is_surface_hop"], bool), f"edge is_surface_hop must be bool on {src}->{dst}")
            if edge["is_surface_hop"]:
                roles.add("surface-hop")
        prob = edge.get("probability", 1.0)
        _require(_is_nonneg_finite(prob) and 0.0 <= float(prob) <= 1.0, "edge probability must be in [0, 1]")
        hop = edge.get("hop_overhead", 0.0)
        _require(_is_nonneg_finite(hop), "edge hop_overhead must be non-negative finite")
        edges.append({
            "hop_overhead": float(hop),
            "kind": kind,
            "probability": float(prob),
            "roles": sorted(roles),
            "source": src,
            "target": dst,
        })
    return edges


def step_unit_cost(node: Mapping[str, Any]) -> float:
    """Compute weighted single-execution cost for one journey node."""
    val = round(
        float(node["cognitive_decisions"]) * WEIGHT_COGNITIVE
        + float(node["clicks_or_switches"]) * WEIGHT_CLICK_OR_SWITCH
        + (float(node["wait_ms"]) / 1000.0) * WEIGHT_WAIT_SECOND
        + float(node["recovery_loop_cost"]),
        4,
    )
    _require(math.isfinite(val), f"non-finite step unit cost on {node.get('id')!r}")
    return val


def _shortest_path_cost(
    entry: str,
    terminals: set[str],
    nodes: Mapping[str, Mapping[str, Any]],
    outgoing: Mapping[str, list[dict[str, Any]]],
) -> tuple[float | None, list[str], int]:
    """Find minimum-cost path from entry to any terminal and count cross-surface hops."""
    start_cost = step_unit_cost(nodes[entry])
    pq: list[tuple[float, int, str, list[str]]] = [(start_cost, 0, entry, [entry])]
    best: dict[str, float] = {entry: start_cost}
    while pq:
        cost, hops, cur, path = heapq.heappop(pq)
        if cur in terminals:
            return round(cost, 4), path, hops
        if cost > best.get(cur, math.inf):
            continue
        for edge in outgoing.get(cur, ()):
            if edge["kind"] == "error" or float(edge["probability"]) == 0.0:
                continue
            nxt = edge["target"]
            cross = 1 if nodes[cur]["surface"] != nodes[nxt]["surface"] else 0
            nxt_cost = cost + float(edge["hop_overhead"]) + step_unit_cost(nodes[nxt])
            if nxt_cost < best.get(nxt, math.inf):
                best[nxt] = nxt_cost
                heapq.heappush(pq, (nxt_cost, hops + cross, nxt, [*path, nxt]))
    return None, [], 0


def _reachability(
    entry: str,
    terminals: set[str],
    outgoing: Mapping[str, list[dict[str, Any]]],
    incoming: Mapping[str, list[dict[str, Any]]],
) -> tuple[set[str], set[str], set[str]]:
    fwd: set[str] = {entry}
    q: deque[str] = deque([entry])
    while q:
        cur = q.popleft()
        for edge in outgoing.get(cur, ()):
            if float(edge["probability"]) == 0.0:
                continue
            if edge["target"] not in fwd:
                fwd.add(edge["target"])
                q.append(edge["target"])
    structural_fwd: set[str] = {entry}
    sq: deque[str] = deque([entry])
    while sq:
        cur = sq.popleft()
        for edge in outgoing.get(cur, ()):
            if edge["target"] not in structural_fwd:
                structural_fwd.add(edge["target"])
                sq.append(edge["target"])
    rev: set[str] = set(terminals)
    rq: deque[str] = deque(terminals)
    while rq:
        cur = rq.popleft()
        for edge in incoming.get(cur, ()):
            if float(edge["probability"]) == 0.0:
                continue
            if edge["source"] not in rev:
                rev.add(edge["source"])
                rq.append(edge["source"])
    return fwd, rev, structural_fwd - fwd


def _detect_sibling_asymmetries(raw_siblings: Any) -> list[dict[str, Any]]:
    _require(isinstance(raw_siblings, list), "sibling_flows must be a list")
    by_dim: dict[str, list[Mapping[str, Any]]] = {}
    for row in raw_siblings:
        _require(isinstance(row, Mapping), "sibling flow must be an object")
        extra = sorted(set(row.keys()) - SIBLING_FLOW_FIELDS)
        _require(not extra, f"sibling flow carries unsupported keys: {extra}")
        dim = row.get("dimension")
        _require(dim in SIBLING_DIMENSIONS, f"invalid sibling dimension {dim!r}")
        _require(isinstance(row.get("flow_id"), str) and bool(row["flow_id"].strip()), "sibling flow requires flow_id")
        _require(type(row.get("steps_count")) is int and row["steps_count"] >= 1, "steps_count must be >= 1")
        _require(isinstance(row.get("has_recovery"), bool), "has_recovery must be bool")
        _require(_is_nonneg_finite(row.get("daily_cost_score")), "daily_cost_score must be non-negative")
        surfaces = row.get("surfaces")
        _require(isinstance(surfaces, list) and len(surfaces) > 0 and all(s in SURFACES for s in surfaces), "invalid sibling surfaces")
        by_dim.setdefault(dim, []).append(row)

    findings: list[dict[str, Any]] = []
    for dim, rows in sorted(by_dim.items()):
        if len(rows) < 2:
            continue
        rec_vals = {bool(r["has_recovery"]) for r in rows}
        min_steps = min(int(r["steps_count"]) for r in rows)
        max_steps = max(int(r["steps_count"]) for r in rows)
        min_cost = min(float(r["daily_cost_score"]) for r in rows)
        max_cost = max(float(r["daily_cost_score"]) for r in rows)
        cost_ratio = (max_cost / min_cost) if min_cost > 0.0 else (math.inf if max_cost > 0.0 else 1.0)
        if len(rec_vals) > 1 or (max_steps / min_steps) >= ASYMMETRY_RATIO_THRESHOLD or cost_ratio >= ASYMMETRY_RATIO_THRESHOLD:
            findings.append({
                "code": "sibling-flow-asymmetry",
                "detail": f"dimension={dim} steps={min_steps}..{max_steps} recovery_parity={len(rec_vals) == 1}",
                "dimension": dim,
                "flows": sorted(str(r["flow_id"]) for r in rows),
            })
    return findings


def _detect_structural_anomalies(
    nodes: Mapping[str, Mapping[str, Any]],
    edges: Sequence[Mapping[str, Any]],
    entry: str,
    terminals: set[str],
    reachable: set[str],
    can_reach_target: set[str],
    gated_only: set[str],
    e2e_cost: float | None,
    outgoing: Mapping[str, list[dict[str, Any]]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    anomalies: list[dict[str, Any]] = []
    rejoin_overlaps: list[dict[str, Any]] = []

    for term in sorted(terminals):
        if term not in reachable:
            anomalies.append({"code": "unreachable-terminal", "node_id": term, "detail": "terminal unreachable from entry"})

    if e2e_cost is None:
        anomalies.append({
            "code": "unreachable-objective-terminal",
            "node_id": entry,
            "detail": "no non-error path reaches any goal terminal",
        })

    for nid in sorted(reachable):
        node = nodes[nid]
        outs = outgoing.get(nid, [])
        if nid not in terminals and nid not in can_reach_target:
            anomalies.append({"code": "dead-end-node", "node_id": nid, "detail": "no path reaches any goal terminal"})
        if node["kind"] == "error":
            has_rec = any(
                ("recovery" in e.get("roles", (e["kind"],)))
                and float(e["probability"]) > 0.0
                and e["target"] in can_reach_target
                for e in outs
            )
            if not has_rec:
                anomalies.append({"code": "missing-recovery-path", "node_id": nid, "detail": "error node lacks recovery edge to active flow"})
        seam = node.get("contract_seam")
        if seam is not None:
            rejoin_overlaps.append({
                "domain": seam["domain"],
                "node_id": nid,
                "surface": node["surface"],
                "target": seam["target"],
                "verified": seam["verified"],
            })
            if not seam["verified"]:
                anomalies.append({
                    "code": "unverified-product-code-seam",
                    "node_id": nid,
                    "detail": f"unverified seam to domain={seam['domain']} target={seam['target']}",
                })

    for nid in sorted(gated_only):
        node = nodes[nid]
        anomalies.append({
            "code": "zero-probability-gated-subgraph",
            "node_id": nid,
            "detail": "node reachable only through probability=0 edges",
        })
        seam = node.get("contract_seam")
        if seam is not None:
            rejoin_overlaps.append({
                "domain": seam["domain"],
                "node_id": nid,
                "surface": node["surface"],
                "target": seam["target"],
                "verified": seam["verified"],
            })
            if not seam["verified"]:
                anomalies.append({
                    "code": "unverified-product-code-seam",
                    "node_id": nid,
                    "detail": f"unverified seam to domain={seam['domain']} target={seam['target']}",
                })

    for edge in edges:
        if edge["source"] not in reachable or float(edge["probability"]) == 0.0:
            continue
        s_surf = nodes[edge["source"]]["surface"]
        t_surf = nodes[edge["target"]]["surface"]
        if (
            s_surf != t_surf
            and "surface-hop" not in edge.get("roles", (edge["kind"],))
            and float(edge["hop_overhead"]) == 0.0
        ):
            anomalies.append({
                "code": "unmodeled-surface-hop",
                "edge": f"{edge['source']}->{edge['target']}",
                "detail": f"cross-surface transition {s_surf}->{t_surf} lacks surface-hop kind or hop_overhead",
            })
    return anomalies, rejoin_overlaps


def _validate_goal_terminals(raw_goals: Any, terminals: set[str]) -> tuple[set[str], bool]:
    _require(isinstance(raw_goals, list) and len(raw_goals) > 0, "objective_terminals must be a non-empty list when provided")
    goals: set[str] = set()
    for goal in raw_goals:
        _require(isinstance(goal, str) and goal in terminals, f"objective_terminal {goal!r} must be listed in terminal_nodes")
        goals.add(goal)
    return goals, True


def profile_journey_graph(doc: Mapping[str, Any]) -> dict[str, Any]:
    """Validate and profile a `products-journey-graph/1` document deterministically."""
    _require(isinstance(doc, Mapping), "journey graph must be an object")
    unknown_keys = sorted(set(doc.keys()) - TOP_LEVEL_FIELDS)
    _require(not unknown_keys, f"unsupported journey graph fields: {unknown_keys}")
    _require(doc.get("format") == JOURNEY_GRAPH_FORMAT, f"expected format {JOURNEY_GRAPH_FORMAT!r}")
    jid = doc.get("journey_id")
    _require(isinstance(jid, str) and bool(jid.strip()), "journey_id must be non-empty")
    lens = doc.get("lens")
    _require(lens in PRODUCT_LENSES, f"unsupported lens {lens!r}; expected one of {sorted(PRODUCT_LENSES)}")
    workload_mode: str | None = None
    if "workload_mode" in doc:
        wm = doc["workload_mode"]
        _require(
            isinstance(wm, str) and wm in WORKLOAD_MODES,
            f"unsupported workload_mode {wm!r}; expected one of {sorted(WORKLOAD_MODES)}",
        )
        workload_mode = wm
    distribution_envelope = (
        _validate_distribution_envelope(doc["distribution_envelope"])
        if "distribution_envelope" in doc
        else None
    )
    if "provenance" in doc:
        _require(doc["provenance"] is not None, "provenance must be an object")
        _validate_provenance(doc["provenance"])
    if "horizon_days" in doc:
        _require(type(doc["horizon_days"]) is int and doc["horizon_days"] >= 1, "horizon_days must be an integer >= 1")
    if "weight_by_growth" in doc:
        _require(isinstance(doc["weight_by_growth"], bool), "weight_by_growth must be bool")
    triad = _validate_triad_contract(doc)
    nodes = _validate_nodes(doc.get("nodes"))
    entry = doc.get("entry_node")
    _require(isinstance(entry, str) and entry in nodes, f"unknown entry_node {entry!r}")
    raw_terms = doc.get("terminal_nodes")
    _require(isinstance(raw_terms, list) and len(raw_terms) > 0, "terminal_nodes must be non-empty")
    terminals: set[str] = set()
    for term in raw_terms:
        _require(isinstance(term, str) and term in nodes, f"unknown terminal_node {term!r}")
        terminals.add(term)

    if "objective_terminals" in doc:
        objective_terminals, has_explicit_goals = _validate_goal_terminals(doc["objective_terminals"], terminals)
    else:
        objective_terminals, has_explicit_goals = set(terminals), False

    edges = _validate_edges(doc.get("edges"), nodes)
    outgoing: dict[str, list[dict[str, Any]]] = {}
    incoming: dict[str, list[dict[str, Any]]] = {}
    for edge in edges:
        outgoing.setdefault(edge["source"], []).append(edge)
        incoming.setdefault(edge["target"], []).append(edge)

    target_terminals = objective_terminals if has_explicit_goals else terminals
    reachable, can_reach_target, gated_only = _reachability(entry, target_terminals, outgoing, incoming)
    e2e_cost, e2e_path, e2e_hops = _shortest_path_cost(entry, objective_terminals, nodes, outgoing)
    _require(e2e_cost is None or math.isfinite(e2e_cost), "non-finite end-to-end journey cost")

    hotspots: list[dict[str, Any]] = []
    total_daily = 0.0
    for nid in sorted(reachable):
        node = nodes[nid]
        unit = step_unit_cost(node)
        freq = float(node["daily_frequency"])
        daily = round(freq * unit, 4)
        _require(math.isfinite(daily), f"non-finite daily compounding cost on {nid!r}")
        total_daily += daily
        _require(math.isfinite(total_daily), "non-finite total daily compounding cost")
        if freq >= HIGH_FREQUENCY_DAILY_MIN:
            hotspots.append({
                "daily_compounding_cost": daily,
                "daily_frequency": freq,
                "node_id": nid,
                "surface": node["surface"],
                "unit_cost": unit,
            })
    hotspots.sort(key=lambda r: (-float(r["daily_compounding_cost"]), str(r["node_id"])))

    anomalies, rejoin_overlaps = _detect_structural_anomalies(
        nodes, edges, entry, terminals, reachable, can_reach_target, gated_only, e2e_cost, outgoing
    )
    if "sibling_flows" in doc:
        anomalies.extend(_detect_sibling_asymmetries(doc["sibling_flows"]))

    growth_cost, growth_assessments, growth_anomalies = evaluate_journey_growth_bounds(
        nodes,
        reachable,
        unit_cost_fn=step_unit_cost,
        horizon_days=int(doc.get("horizon_days", 30)),
        weight_by_growth=doc.get("weight_by_growth"),
    )
    anomalies.extend(growth_anomalies)

    report: dict[str, Any] = {
        "anomalies": anomalies,
        "compass_rejoin_required": bool(rejoin_overlaps),
        "end_to_end_cost": e2e_cost,
        "end_to_end_cross_surface_hops": e2e_hops,
        "end_to_end_path": e2e_path,
        "format": JOURNEY_PROFILE_FORMAT,
        "high_frequency_hotspots": hotspots,
        "journey_id": jid,
        "lens": lens,
        "reachable_nodes": len(reachable),
        "rejoin_overlaps": rejoin_overlaps,
        "surfaces_traversed": sorted({str(nodes[nid]["surface"]) for nid in reachable}),
        "total_daily_compounding_cost": round(total_daily, 4),
        "triad_contract": triad,
    }
    if has_explicit_goals:
        report["objective_terminals"] = sorted(objective_terminals)
    if workload_mode is not None:
        report["workload_mode"] = workload_mode
    if distribution_envelope is not None:
        report["distribution_envelope"] = distribution_envelope
    if growth_cost is not None:
        if "growth_bounds_schema" in growth_cost:
            report["growth_bounds_schema"] = growth_cost["growth_bounds_schema"]
        report["growth_compounding_cost"] = growth_cost
        if "top_growth_cliff_step" in growth_cost:
            report["top_growth_cliff_step"] = growth_cost["top_growth_cliff_step"]
    if growth_assessments:
        report["growth_capacity_assessments"] = growth_assessments
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="products_journey_profiler", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p_prof = sub.add_parser("profile", help="profile a products-journey-graph/1 JSON file")
    p_prof.add_argument("--journey", required=True, help="path to journey graph JSON")
    try:
        args = parser.parse_args(argv)
        doc = load_strict_json(Path(args.journey))
        report = profile_journey_graph(doc)
        payload = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
    except (ValueError, OSError, KeyError, TypeError, OverflowError, ImportError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    sys.stdout.write(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
