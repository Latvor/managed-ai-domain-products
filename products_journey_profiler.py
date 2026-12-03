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

from products_journey_growth_bounds import evaluate_journey_growth_bounds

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
ALLOWED_MECHANISMS: frozenset[str] = frozenset(
    {
        "A_direct_triad",
        "A_direct_triad_with_repo_invariants",
        "mechanism_a",
    }
)
PROHIBITED_SOLO_MODELS: frozenset[str] = frozenset(
    {
        "flash_lite",
        "flash-lite",
        "gemini-2.0-flash-lite",
        "gemini-2.5-flash-lite",
    }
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
    {"code", "writing", "presentation", "business"}
)
SIBLING_DIMENSIONS: frozenset[str] = frozenset(
    {"tier", "platform", "provider", "surface"}
)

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
    model_floor = str(triad.get("model_floor", "")).strip().lower()
    _require(
        bool(model_floor)
        and model_floor not in PROHIBITED_SOLO_MODELS
        and "flash_lite" not in model_floor
        and "flash-lite" not in model_floor,
        f"prohibited solo model_floor {model_floor!r}; minimum validated floor is flash",
    )
    mech = triad.get("mechanism")
    _require(mech in ALLOWED_MECHANISMS, f"mechanism must be Mechanism A: {sorted(ALLOWED_MECHANISMS)}")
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
            _require(seam.get("domain") in SEAM_DOMAINS, f"invalid contract_seam.domain on {nid!r}")
            _require(isinstance(seam.get("target"), str) and bool(seam["target"].strip()), f"invalid contract_seam.target on {nid!r}")
            _require(isinstance(seam.get("verified"), bool), f"contract_seam.verified on {nid!r} must be bool")
        nodes[nid] = dict(row)
    return nodes


def _validate_edges(raw_edges: Any, nodes: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    _require(isinstance(raw_edges, list), "edges must be a list")
    edges: list[dict[str, Any]] = []
    for edge in raw_edges:
        _require(isinstance(edge, Mapping), "every edge must be an object")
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
        if edge.get("is_recovery") is True:
            roles.add("recovery")
        if edge.get("is_surface_hop") is True:
            roles.add("surface-hop")
        prob = edge.get("probability", 1.0)
        _require(_is_nonneg_finite(prob) and 0.0 < float(prob) <= 1.0, "edge probability must be in (0, 1]")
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
    return round(
        float(node["cognitive_decisions"]) * WEIGHT_COGNITIVE
        + float(node["clicks_or_switches"]) * WEIGHT_CLICK_OR_SWITCH
        + (float(node["wait_ms"]) / 1000.0) * WEIGHT_WAIT_SECOND
        + float(node["recovery_loop_cost"]),
        4,
    )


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
            if edge["kind"] == "error":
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
) -> tuple[set[str], set[str]]:
    fwd: set[str] = {entry}
    q: deque[str] = deque([entry])
    while q:
        cur = q.popleft()
        for edge in outgoing.get(cur, ()):
            if edge["target"] not in fwd:
                fwd.add(edge["target"])
                q.append(edge["target"])
    rev: set[str] = set(terminals)
    rq: deque[str] = deque(terminals)
    while rq:
        cur = rq.popleft()
        for edge in incoming.get(cur, ()):
            if edge["source"] not in rev:
                rev.add(edge["source"])
                rq.append(edge["source"])
    return fwd, rev


def _detect_sibling_asymmetries(raw_siblings: Any) -> list[dict[str, Any]]:
    if raw_siblings is None:
        return []
    _require(isinstance(raw_siblings, list), "sibling_flows must be a list")
    by_dim: dict[str, list[Mapping[str, Any]]] = {}
    for row in raw_siblings:
        _require(isinstance(row, Mapping), "sibling flow must be an object")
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
    terminals: set[str],
    reachable: set[str],
    can_reach_terminal: set[str],
    outgoing: Mapping[str, list[dict[str, Any]]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    anomalies: list[dict[str, Any]] = []
    rejoin_overlaps: list[dict[str, Any]] = []

    for term in sorted(terminals):
        if term not in reachable:
            anomalies.append({"code": "unreachable-terminal", "node_id": term, "detail": "terminal unreachable from entry"})

    for nid in sorted(reachable):
        node = nodes[nid]
        outs = outgoing.get(nid, [])
        if nid not in terminals and nid not in can_reach_terminal:
            anomalies.append({"code": "dead-end-node", "node_id": nid, "detail": "no path reaches any terminal node"})
        if node["kind"] == "error":
            has_rec = any(
                ("recovery" in e.get("roles", (e["kind"],))) and e["target"] in can_reach_terminal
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

    for edge in edges:
        if edge["source"] not in reachable:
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
    if raw_goals is None:
        return set(terminals), False
    _require(isinstance(raw_goals, list) and len(raw_goals) > 0, "goal_terminals must be a non-empty list when provided")
    goals: set[str] = set()
    for goal in raw_goals:
        _require(isinstance(goal, str) and goal in terminals, f"goal_terminal {goal!r} must be listed in terminal_nodes")
        goals.add(goal)
    return goals, True


def profile_journey_graph(doc: Mapping[str, Any]) -> dict[str, Any]:
    """Validate and profile a `products-journey-graph/1` document deterministically."""
    _require(isinstance(doc, Mapping), "journey graph must be an object")
    _require(doc.get("format") == JOURNEY_GRAPH_FORMAT, f"expected format {JOURNEY_GRAPH_FORMAT!r}")
    jid = doc.get("journey_id")
    _require(isinstance(jid, str) and bool(jid.strip()), "journey_id must be non-empty")
    lens = doc.get("lens")
    _require(lens in PRODUCT_LENSES, f"unsupported lens {lens!r}; expected one of {sorted(PRODUCT_LENSES)}")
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

    goal_terminals, has_explicit_goals = _validate_goal_terminals(doc.get("goal_terminals"), terminals)

    edges = _validate_edges(doc.get("edges"), nodes)
    outgoing: dict[str, list[dict[str, Any]]] = {}
    incoming: dict[str, list[dict[str, Any]]] = {}
    for edge in edges:
        outgoing.setdefault(edge["source"], []).append(edge)
        incoming.setdefault(edge["target"], []).append(edge)

    reachable, can_reach_terminal = _reachability(entry, terminals, outgoing, incoming)
    e2e_cost, e2e_path, e2e_hops = _shortest_path_cost(entry, goal_terminals, nodes, outgoing)

    hotspots: list[dict[str, Any]] = []
    total_daily = 0.0
    for nid in sorted(reachable):
        node = nodes[nid]
        unit = step_unit_cost(node)
        freq = float(node["daily_frequency"])
        daily = round(freq * unit, 4)
        total_daily += daily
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
        nodes, edges, terminals, reachable, can_reach_terminal, outgoing
    )
    anomalies.extend(_detect_sibling_asymmetries(doc.get("sibling_flows")))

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
        report["goal_terminals"] = sorted(goal_terminals)
    if growth_cost is not None:
        report["growth_bounds_schema"] = growth_cost["growth_bounds_schema"]
        report["growth_compounding_cost"] = growth_cost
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
    except (ValueError, OSError, KeyError, TypeError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    sys.stdout.write(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
