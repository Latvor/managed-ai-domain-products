#!/usr/bin/env python3
"""Growth-bounds/1 UX journey-state, queue-equilibrium, and elastic-pagination profiling."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from types import ModuleType
from typing import Any

sys.dont_write_bytecode = True

JOURNEY_GROWTH_NODE_KEYS: frozenset[str] = frozenset(
    {
        "growth_class",
        "enforced_by",
        "control_mode",
        "control_mode_policy",
        "read_share",
        "ceiling_violation",
        "solver_contract_verified",
        "bounds",
        "trajectory",
        "workload",
    }
)


def load_domain_sdk(domain_root: Path | None = None) -> ModuleType:
    """Import `managed_ai_domain_sdk` from site-packages, env var, or sibling checkout."""
    try:
        import managed_ai_domain_sdk as sdk

        return sdk
    except ImportError:
        pass
    candidates: list[Path] = []
    env_sdk = os.environ.get("MANAGED_AI_DOMAIN_SDK_SRC")
    if env_sdk:
        candidates.append(Path(env_sdk).expanduser())
    anchor = (domain_root or Path(__file__).resolve().parent).resolve()
    for ancestor in anchor.parents[:4]:
        candidates.append(ancestor / "managed-ai-domain-sdk" / "trunk" / "src")
    for cand in candidates:
        if (cand / "managed_ai_domain_sdk" / "__init__.py").is_file():
            if str(cand) not in sys.path:
                sys.path.insert(0, str(cand))
            import managed_ai_domain_sdk as sdk

            return sdk
    raise ImportError("managed_ai_domain_sdk is not installed and no sibling checkout was found")


def node_has_growth_metadata(node: Mapping[str, Any]) -> bool:
    return bool(JOURNEY_GROWTH_NODE_KEYS.intersection(node.keys()))


def _parse_bounds(sdk: ModuleType, raw: Mapping[str, Any]) -> Any:
    n_max_raw = raw.get("n_max")
    bounds = sdk.CapacityBounds(
        n_min=float(raw.get("n_min", 0.0)),
        n_max=None if n_max_raw is None else float(n_max_raw),
        n_p50=float(raw.get("n_p50", raw.get("n_min", 0.0))),
        n_p99=float(raw.get("n_p99", raw.get("n_p50", raw.get("n_min", 0.0)))),
        enforced_by=str(raw.get("enforced_by", "none_assumed")),
    )
    bounds.validate()
    return bounds


def _parse_trajectory(sdk: ModuleType, raw: Mapping[str, Any], default_class: str) -> Any:
    gc = str(raw.get("growth_class", default_class))
    traj = sdk.GrowthTrajectory(
        growth_class="equilibrium_queue" if gc == "equilibrium_queue_blowup" else gc,
        n0=float(raw.get("n0", 0.0)),
        lam=float(raw.get("lam", 0.0)),
        mu=float(raw.get("mu", 0.0)),
        kappa=float(raw.get("kappa", 1.0)),
        u0=float(raw.get("u0", 1.0)),
        lam_u=float(raw.get("lam_u", 0.0)),
        i0=float(raw.get("i0", 1.0)),
        lam_i=float(raw.get("lam_i", 0.0)),
        branch_b=float(raw.get("branch_b", 2.0)),
        d0=float(raw.get("d0", 1.0)),
        lam_d=float(raw.get("lam_d", 0.0)),
    )
    traj.validate()
    return traj


def _parse_control_mode(sdk: ModuleType, raw_mode: Any, node: Mapping[str, Any]) -> Any:
    if isinstance(raw_mode, Mapping):
        ctrl = sdk.ControlModePolicy(
            mode=str(raw_mode.get("mode", "elastic_bandwidth")),
            w_low=None if raw_mode.get("w_low") is None else float(raw_mode["w_low"]),
            w_high=None if raw_mode.get("w_high") is None else float(raw_mode["w_high"]),
            mechanism=str(raw_mode.get("mechanism", "elastic_pagination_and_progressive_disclosure")),
            safety_boundary_reason=(
                None
                if raw_mode.get("safety_boundary_reason") is None
                else str(raw_mode["safety_boundary_reason"])
            ),
        )
        ctrl.validate()
        return ctrl
    mode_str = str(raw_mode or "elastic_bandwidth")
    if mode_str == "hard_ceiling_safety_only":
        ctrl = sdk.ControlModePolicy(
            mode=mode_str,
            w_low=None,
            w_high=None,
            mechanism="safety_circuit_breaker",
            safety_boundary_reason=str(node.get("safety_boundary_reason", "ux_safety_boundary")),
        )
    elif mode_str == "brittle_internal_hard_ceiling":
        ctrl = sdk.ControlModePolicy(
            mode=mode_str,
            w_low=None,
            w_high=None,
            mechanism="fixed_ux_hard_cutoff",
        )
    else:
        ctrl = sdk.ControlModePolicy(
            mode="elastic_bandwidth",
            w_low=0.60,
            w_high=0.85,
            mechanism="elastic_pagination_and_progressive_disclosure",
        )
    ctrl.validate()
    return ctrl


def _detect_node_anomalies(
    *,
    nid: str,
    surface: str,
    traj: Any,
    bounds: Any,
    ctrl: Any,
) -> list[dict[str, Any]]:
    anomalies: list[dict[str, Any]] = []
    if traj.growth_class == "equilibrium_queue" and traj.lam >= traj.mu and traj.lam > 0.0:
        anomalies.append(
            {
                "code": "journey-queue-equilibrium-blowup",
                "detail": (
                    f"{nid} ({surface}): notification/action arrival lam={traj.lam} >= "
                    f"drain mu={traj.mu} causes unbounded queue backlog"
                ),
                "node_id": nid,
                "surface": surface,
            }
        )
    elif bounds.n_max is None and (
        traj.has_unbounded_growth() or bounds.enforced_by == "none_assumed"
    ):
        anomalies.append(
            {
                "code": "unbounded-journey-state-growth",
                "detail": (
                    f"{nid} ({surface}): unbounded {traj.growth_class} journey state "
                    f"(enforced_by={bounds.enforced_by}) lacks pagination or progressive disclosure"
                ),
                "node_id": nid,
                "surface": surface,
            }
        )
    if ctrl.mode == "brittle_internal_hard_ceiling":
        anomalies.append(
            {
                "code": "brittle-ux-hard-ceiling",
                "detail": (
                    f"{nid} ({surface}): brittle UX hard cutoff at fixed limit; prefer "
                    "elastic_bandwidth (pagination, progressive disclosure, or virtualized window)"
                ),
                "node_id": nid,
                "surface": surface,
            }
        )
    return anomalies


def _assess_node(
    sdk: ModuleType,
    nid: str,
    node: Mapping[str, Any],
    horizon_days: int,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    default_class = str(node.get("growth_class", "static_bounded"))
    raw_traj = node.get("trajectory")
    traj = (
        _parse_trajectory(sdk, raw_traj, default_class)
        if isinstance(raw_traj, Mapping)
        else sdk.GrowthTrajectory(
            growth_class="equilibrium_queue"
            if default_class == "equilibrium_queue_blowup"
            else default_class
        )
    )
    raw_bounds = node.get("bounds")
    bounds = (
        _parse_bounds(sdk, raw_bounds)
        if isinstance(raw_bounds, Mapping)
        else sdk.CapacityBounds(
            n_min=0.0,
            n_max=None if node.get("enforced_by") == "none_assumed" else 32.0,
            n_p50=0.0,
            n_p99=0.0,
            enforced_by=str(node.get("enforced_by", "compile_time_const")),
        )
    )
    ctrl = _parse_control_mode(
        sdk, node.get("control_mode_policy", node.get("control_mode")), node
    )
    optimization: dict[str, Any] | None = None
    raw_wl = node.get("workload")
    if isinstance(raw_wl, Mapping):
        wl = sdk.WorkloadProfile(
            read_rate_r=float(raw_wl.get("read_rate_r", 100.0)),
            write_rate_w=float(raw_wl.get("write_rate_w", 10.0)),
            latency_budget_ns=float(raw_wl.get("latency_budget_ns", 16_000_000.0)),
            memory_budget_bytes=int(raw_wl.get("memory_budget_bytes", 64_000_000)),
            requires_range_or_order=bool(raw_wl.get("requires_range_or_order", False)),
            mutation_surfaces_k=int(raw_wl.get("mutation_surfaces_k", 1)),
            scope=str(raw_wl.get("scope", "persistent_cross_call")),
        )
        optimization = sdk.optimize_structure(traj, bounds, wl, control_mode=ctrl)

    anomalies = _detect_node_anomalies(
        nid=nid, surface=str(node["surface"]), traj=traj, bounds=bounds, ctrl=ctrl
    )
    projected = traj.n_at(float(horizon_days))
    assessment = {
        "bounds": bounds.to_dict(),
        "control_mode": ctrl.to_dict(),
        "growth_class": traj.growth_class,
        "horizon_projected_n": None if projected == float("inf") else round(projected, 4),
        "node_id": nid,
        "optimization": optimization,
        "schema": sdk.GROWTH_BOUNDS_SCHEMA,
        "surface": str(node["surface"]),
    }
    return assessment, anomalies


def evaluate_journey_growth_bounds(
    nodes: Mapping[str, Mapping[str, Any]],
    reachable: set[str],
    *,
    unit_cost_fn: Callable[[Mapping[str, Any]], float],
    horizon_days: int = 30,
    weight_by_growth: bool | None = None,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], list[dict[str, Any]]]:
    """Compute growth-weighted compounding journey cost and UX capacity anomalies when enabled."""
    has_meta = any(node_has_growth_metadata(nodes[nid]) for nid in reachable)
    use_growth = has_meta if weight_by_growth is None else bool(weight_by_growth)
    if not use_growth and not has_meta:
        return None, [], []

    sdk = load_domain_sdk()
    steps = []
    assessments: list[dict[str, Any]] = []
    anomalies: list[dict[str, Any]] = []
    for nid in sorted(reachable):
        node = nodes[nid]
        raw_ctrl = node.get("control_mode", "elastic_bandwidth")
        ctrl_mode = (
            str(raw_ctrl.get("mode", "elastic_bandwidth"))
            if isinstance(raw_ctrl, Mapping)
            else str(raw_ctrl)
        )
        enforced_by = str(
            node.get(
                "enforced_by",
                node["bounds"].get("enforced_by", "compile_time_const")
                if isinstance(node.get("bounds"), Mapping)
                else "compile_time_const",
            )
        )
        growth_class = str(
            node.get(
                "growth_class",
                node["trajectory"].get("growth_class", "static_bounded")
                if isinstance(node.get("trajectory"), Mapping)
                else "static_bounded",
            )
        )
        steps.append(
            sdk.CostFlowStep(
                step_id=nid,
                daily_frequency=float(node["daily_frequency"]),
                unit_cost=unit_cost_fn(node),
                loop_multiplier=float(node.get("loop_multiplier", 1.0)),
                growth_class=growth_class,
                enforced_by=enforced_by,
                control_mode=ctrl_mode,
                read_share=float(node.get("read_share", 0.5)),
                ceiling_violation=bool(node.get("ceiling_violation", False)),
                solver_contract_verified=bool(node.get("solver_contract_verified", True)),
            )
        )
        if node_has_growth_metadata(node):
            assess, node_anoms = _assess_node(sdk, nid, node, horizon_days)
            assessments.append(assess)
            anomalies.extend(node_anoms)

    cost_doc = sdk.compute_compounding_cost(
        steps, horizon_days=horizon_days, weight_by_growth=True
    )
    return cost_doc, assessments, anomalies
