#!/usr/bin/env python3
"""Growth-bounds/1 UX journey-state, queue-equilibrium, and elastic-pagination profiling."""

from __future__ import annotations

import math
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
CONTROL_MODE_NAMES: frozenset[str] = frozenset(
    {"elastic_bandwidth", "hard_ceiling_safety_only", "brittle_internal_hard_ceiling"}
)
CONTROL_MODE_POLICY_KEYS: frozenset[str] = frozenset(
    {"mode", "w_low", "w_high", "mechanism", "safety_boundary_reason"}
)
BOUNDS_KEYS: frozenset[str] = frozenset({"n_min", "n_max", "n_p50", "n_p99", "enforced_by"})
TRAJECTORY_KEYS: frozenset[str] = frozenset(
    {"growth_class", "n0", "lam", "mu", "kappa", "u0", "lam_u", "i0", "lam_i", "branch_b", "d0", "lam_d"}
)
WORKLOAD_KEYS: frozenset[str] = frozenset(
    {
        "read_rate_r",
        "write_rate_w",
        "latency_budget_ns",
        "memory_budget_bytes",
        "requires_range_or_order",
        "mutation_surfaces_k",
        "scope",
    }
)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _nonneg_finite(val: Any, label: str) -> float:
    _require(
        not isinstance(val, bool) and isinstance(val, (int, float)) and math.isfinite(val) and val >= 0.0,
        f"{label} must be a non-negative finite number",
    )
    return float(val)


def _nonempty_str(val: Any, label: str) -> str:
    _require(isinstance(val, str) and bool(val.strip()), f"{label} must be a non-empty string")
    return val


def _strict_int(val: Any, label: str, *, minimum: int = 0) -> int:
    _require(type(val) is int and val >= minimum, f"{label} must be an integer >= {minimum}")
    return val


def _strict_bool(val: Any, label: str) -> bool:
    _require(isinstance(val, bool), f"{label} must be a bool")
    return val


def _sdk_source_candidates(anchor: Path) -> list[Path]:
    """Source directories to probe for the SDK, from configuration first, then the nearby checkouts.

    `MANAGED_AI_DOMAIN_SDK_SRC` names the SDK source directory itself. `MANAGED_AI_SIBLING_SRC` is
    a path-separator list of source directories to probe. Last, each directory beside this one, up
    to four levels up, is probed for `<directory>/trunk/src` holding the SDK package, by what the
    directory contains and not by what it is called.
    """
    candidates: list[Path] = []
    env_sdk = os.environ.get("MANAGED_AI_DOMAIN_SDK_SRC")
    if env_sdk:
        candidates.append(Path(env_sdk).expanduser())
    candidates.extend(
        Path(entry).expanduser()
        for entry in os.environ.get("MANAGED_AI_SIBLING_SRC", "").split(os.pathsep)
        if entry.strip()
    )
    for ancestor in anchor.parents[:4]:
        if not ancestor.is_dir():
            continue
        try:
            candidates.extend(sibling / "trunk" / "src" for sibling in sorted(ancestor.iterdir()))
        except OSError:
            continue
    return candidates


def load_domain_sdk(domain_root: Path | None = None) -> ModuleType:
    """Import `managed_ai_domain_sdk` from site-packages, the configured source directories, or a nearby checkout."""
    try:
        import managed_ai_domain_sdk as sdk

        return sdk
    except ImportError:
        pass
    anchor = (domain_root or Path(__file__).resolve().parent).resolve()
    for cand in _sdk_source_candidates(anchor):
        if (cand / "managed_ai_domain_sdk" / "__init__.py").is_file():
            if str(cand) not in sys.path:
                sys.path.insert(0, str(cand))
            import managed_ai_domain_sdk as sdk

            return sdk
    raise ImportError(
        "managed_ai_domain_sdk is not installed and no source directory was found; "
        "set MANAGED_AI_DOMAIN_SDK_SRC or MANAGED_AI_SIBLING_SRC"
    )


def node_has_growth_metadata(node: Mapping[str, Any]) -> bool:
    return bool(JOURNEY_GROWTH_NODE_KEYS.intersection(node.keys()))


def validate_node_growth_fields(nid: str, node: Mapping[str, Any]) -> None:
    """Strictly validate growth-bounds/1 fields on a node against the closed schema."""
    if "growth_class" in node:
        _nonempty_str(node["growth_class"], f"nodes[{nid!r}].growth_class")
    if "enforced_by" in node:
        _nonempty_str(node["enforced_by"], f"nodes[{nid!r}].enforced_by")
    if "read_share" in node:
        rs = _nonneg_finite(node["read_share"], f"nodes[{nid!r}].read_share")
        _require(rs <= 1.0, f"nodes[{nid!r}].read_share must be in [0, 1]")
    if "ceiling_violation" in node:
        _strict_bool(node["ceiling_violation"], f"nodes[{nid!r}].ceiling_violation")
    if "solver_contract_verified" in node:
        _strict_bool(node["solver_contract_verified"], f"nodes[{nid!r}].solver_contract_verified")
    if "loop_multiplier" in node:
        _nonneg_finite(node["loop_multiplier"], f"nodes[{nid!r}].loop_multiplier")
    if "safety_boundary_reason" in node:
        sbr = node["safety_boundary_reason"]
        _require(sbr is None or isinstance(sbr, str), f"nodes[{nid!r}].safety_boundary_reason must be string or null")
    if "control_mode" in node:
        cm = node["control_mode"]
        if isinstance(cm, str):
            _require(cm in CONTROL_MODE_NAMES, f"nodes[{nid!r}].control_mode invalid: {cm!r}")
        elif isinstance(cm, Mapping):
            _validate_control_mode_policy_dict(nid, "control_mode", cm)
        else:
            raise ValueError(f"nodes[{nid!r}].control_mode must be a mode string or object")
    if "control_mode_policy" in node:
        cmp_val = node["control_mode_policy"]
        _require(isinstance(cmp_val, Mapping), f"nodes[{nid!r}].control_mode_policy must be an object")
        _validate_control_mode_policy_dict(nid, "control_mode_policy", cmp_val)
    if "bounds" in node:
        raw_b = node["bounds"]
        _require(isinstance(raw_b, Mapping), f"nodes[{nid!r}].bounds must be an object")
        extra = sorted(set(raw_b.keys()) - BOUNDS_KEYS)
        _require(not extra, f"nodes[{nid!r}].bounds carries unsupported keys: {extra}")
        for key in ("n_min", "n_p50", "n_p99"):
            if key in raw_b:
                _nonneg_finite(raw_b[key], f"nodes[{nid!r}].bounds.{key}")
        if "n_max" in raw_b and raw_b["n_max"] is not None:
            _nonneg_finite(raw_b["n_max"], f"nodes[{nid!r}].bounds.n_max")
        if "enforced_by" in raw_b:
            _nonempty_str(raw_b["enforced_by"], f"nodes[{nid!r}].bounds.enforced_by")
    if "trajectory" in node:
        raw_t = node["trajectory"]
        _require(isinstance(raw_t, Mapping), f"nodes[{nid!r}].trajectory must be an object")
        extra = sorted(set(raw_t.keys()) - TRAJECTORY_KEYS)
        _require(not extra, f"nodes[{nid!r}].trajectory carries unsupported keys: {extra}")
        if "growth_class" in raw_t:
            _nonempty_str(raw_t["growth_class"], f"nodes[{nid!r}].trajectory.growth_class")
        for key in ("n0", "lam", "mu", "kappa", "u0", "lam_u", "i0", "lam_i", "branch_b", "d0", "lam_d"):
            if key in raw_t:
                _nonneg_finite(raw_t[key], f"nodes[{nid!r}].trajectory.{key}")
    if "workload" in node:
        raw_w = node["workload"]
        _require(isinstance(raw_w, Mapping), f"nodes[{nid!r}].workload must be an object")
        extra = sorted(set(raw_w.keys()) - WORKLOAD_KEYS)
        _require(not extra, f"nodes[{nid!r}].workload carries unsupported keys: {extra}")
        for key in ("read_rate_r", "write_rate_w", "latency_budget_ns"):
            if key in raw_w:
                _nonneg_finite(raw_w[key], f"nodes[{nid!r}].workload.{key}")
        if "memory_budget_bytes" in raw_w:
            _strict_int(raw_w["memory_budget_bytes"], f"nodes[{nid!r}].workload.memory_budget_bytes", minimum=0)
        if "requires_range_or_order" in raw_w:
            _strict_bool(raw_w["requires_range_or_order"], f"nodes[{nid!r}].workload.requires_range_or_order")
        if "mutation_surfaces_k" in raw_w:
            _strict_int(raw_w["mutation_surfaces_k"], f"nodes[{nid!r}].workload.mutation_surfaces_k", minimum=1)
        if "scope" in raw_w:
            _nonempty_str(raw_w["scope"], f"nodes[{nid!r}].workload.scope")


def _validate_control_mode_policy_dict(nid: str, field: str, raw: Mapping[str, Any]) -> None:
    extra = sorted(set(raw.keys()) - CONTROL_MODE_POLICY_KEYS)
    _require(not extra, f"nodes[{nid!r}].{field} carries unsupported keys: {extra}")
    _require("mode" in raw and raw["mode"] in CONTROL_MODE_NAMES, f"nodes[{nid!r}].{field}.mode invalid")
    for key in ("w_low", "w_high"):
        if key in raw and raw[key] is not None:
            v = _nonneg_finite(raw[key], f"nodes[{nid!r}].{field}.{key}")
            _require(v <= 1.0, f"nodes[{nid!r}].{field}.{key} must be in [0, 1]")
    if "mechanism" in raw:
        _nonempty_str(raw["mechanism"], f"nodes[{nid!r}].{field}.mechanism")
    if "safety_boundary_reason" in raw:
        sbr = raw["safety_boundary_reason"]
        _require(sbr is None or isinstance(sbr, str), f"nodes[{nid!r}].{field}.safety_boundary_reason must be string or null")


def _parse_bounds(sdk: ModuleType, raw: Mapping[str, Any]) -> Any:
    n_max_raw = raw.get("n_max")
    n_min = _nonneg_finite(raw.get("n_min", 0.0), "bounds.n_min")
    n_p50 = _nonneg_finite(raw.get("n_p50", n_min), "bounds.n_p50")
    n_p99 = _nonneg_finite(raw.get("n_p99", n_p50), "bounds.n_p99")
    enforced_by = _nonempty_str(raw.get("enforced_by", "none_assumed"), "bounds.enforced_by")
    bounds = sdk.CapacityBounds(
        n_min=n_min,
        n_max=None if n_max_raw is None else _nonneg_finite(n_max_raw, "bounds.n_max"),
        n_p50=n_p50,
        n_p99=n_p99,
        enforced_by=enforced_by,
    )
    bounds.validate()
    return bounds


def _parse_trajectory(sdk: ModuleType, raw: Mapping[str, Any], default_class: str) -> Any:
    gc = _nonempty_str(raw.get("growth_class", default_class), "trajectory.growth_class")
    traj = sdk.GrowthTrajectory(
        growth_class="equilibrium_queue" if gc == "equilibrium_queue_blowup" else gc,
        n0=_nonneg_finite(raw.get("n0", 0.0), "trajectory.n0"),
        lam=_nonneg_finite(raw.get("lam", 0.0), "trajectory.lam"),
        mu=_nonneg_finite(raw.get("mu", 0.0), "trajectory.mu"),
        kappa=_nonneg_finite(raw.get("kappa", 1.0), "trajectory.kappa"),
        u0=_nonneg_finite(raw.get("u0", 1.0), "trajectory.u0"),
        lam_u=_nonneg_finite(raw.get("lam_u", 0.0), "trajectory.lam_u"),
        i0=_nonneg_finite(raw.get("i0", 1.0), "trajectory.i0"),
        lam_i=_nonneg_finite(raw.get("lam_i", 0.0), "trajectory.lam_i"),
        branch_b=_nonneg_finite(raw.get("branch_b", 2.0), "trajectory.branch_b"),
        d0=_nonneg_finite(raw.get("d0", 1.0), "trajectory.d0"),
        lam_d=_nonneg_finite(raw.get("lam_d", 0.0), "trajectory.lam_d"),
    )
    traj.validate()
    return traj


def _parse_control_mode(sdk: ModuleType, raw_mode: Any, node: Mapping[str, Any]) -> Any:
    if isinstance(raw_mode, Mapping):
        mode = _nonempty_str(raw_mode.get("mode", "elastic_bandwidth"), "control_mode.mode")
        _require(mode in CONTROL_MODE_NAMES, f"unsupported control_mode {mode!r}")
        ctrl = sdk.ControlModePolicy(
            mode=mode,
            w_low=None if raw_mode.get("w_low") is None else _nonneg_finite(raw_mode["w_low"], "control_mode.w_low"),
            w_high=None if raw_mode.get("w_high") is None else _nonneg_finite(raw_mode["w_high"], "control_mode.w_high"),
            mechanism=_nonempty_str(
                raw_mode.get("mechanism", "elastic_pagination_and_progressive_disclosure"),
                "control_mode.mechanism",
            ),
            safety_boundary_reason=(
                None
                if raw_mode.get("safety_boundary_reason") is None
                else _nonempty_str(raw_mode["safety_boundary_reason"], "control_mode.safety_boundary_reason")
            ),
        )
        ctrl.validate()
        return ctrl
    mode_str = "elastic_bandwidth" if raw_mode is None else _nonempty_str(raw_mode, "control_mode")
    _require(mode_str in CONTROL_MODE_NAMES, f"unsupported control_mode {mode_str!r}")
    if mode_str == "hard_ceiling_safety_only":
        raw_reason = node.get("safety_boundary_reason")
        reason = None if raw_reason is None else _nonempty_str(raw_reason, "safety_boundary_reason")
        ctrl = sdk.ControlModePolicy(
            mode=mode_str,
            w_low=None,
            w_high=None,
            mechanism="safety_circuit_breaker",
            safety_boundary_reason=reason,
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
    elif (
        (bounds.n_max is None and (traj.has_unbounded_growth() or bounds.enforced_by == "none_assumed"))
        or (bounds.enforced_by == "none_assumed" and traj.has_unbounded_growth())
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


def _parse_node_growth(
    sdk: ModuleType,
    node: Mapping[str, Any],
) -> tuple[Any, Any, Any]:
    default_class = _nonempty_str(node.get("growth_class", "static_bounded"), "growth_class")
    raw_traj = node.get("trajectory")
    if isinstance(raw_traj, Mapping):
        traj = _parse_trajectory(sdk, raw_traj, default_class)
    else:
        traj = sdk.GrowthTrajectory(
            growth_class="equilibrium_queue"
            if default_class == "equilibrium_queue_blowup"
            else default_class
        )
        traj.validate()
    raw_bounds = node.get("bounds")
    if isinstance(raw_bounds, Mapping):
        bounds = _parse_bounds(sdk, raw_bounds)
    else:
        enforced = _nonempty_str(node.get("enforced_by", "none_assumed"), "enforced_by")
        bounds = sdk.CapacityBounds(
            n_min=0.0,
            n_max=None,
            n_p50=0.0,
            n_p99=0.0,
            enforced_by=enforced,
        )
        bounds.validate()
    raw_ctrl = node["control_mode_policy"] if "control_mode_policy" in node else node.get("control_mode")
    ctrl = _parse_control_mode(sdk, raw_ctrl, node)
    return traj, bounds, ctrl


def _assess_node(
    sdk: ModuleType,
    nid: str,
    node: Mapping[str, Any],
    horizon_days: int,
) -> tuple[dict[str, Any], list[dict[str, Any]], Any, Any, Any]:
    traj, bounds, ctrl = _parse_node_growth(sdk, node)
    optimization: dict[str, Any] | None = None
    raw_wl = node.get("workload")
    if isinstance(raw_wl, Mapping):
        wl = sdk.WorkloadProfile(
            read_rate_r=_nonneg_finite(raw_wl.get("read_rate_r", 100.0), "workload.read_rate_r"),
            write_rate_w=_nonneg_finite(raw_wl.get("write_rate_w", 10.0), "workload.write_rate_w"),
            latency_budget_ns=_nonneg_finite(raw_wl.get("latency_budget_ns", 16_000_000.0), "workload.latency_budget_ns"),
            memory_budget_bytes=_strict_int(raw_wl.get("memory_budget_bytes", 64_000_000), "workload.memory_budget_bytes", minimum=0),
            requires_range_or_order=_strict_bool(raw_wl.get("requires_range_or_order", False), "workload.requires_range_or_order"),
            mutation_surfaces_k=_strict_int(raw_wl.get("mutation_surfaces_k", 1), "workload.mutation_surfaces_k", minimum=1),
            scope=_nonempty_str(raw_wl.get("scope", "persistent_cross_call"), "workload.scope"),
        )
        optimization = sdk.optimize_structure(traj, bounds, wl, control_mode=ctrl)

    anomalies = _detect_node_anomalies(
        nid=nid, surface=str(node["surface"]), traj=traj, bounds=bounds, ctrl=ctrl
    )
    projected = traj.n_at(float(horizon_days))
    if not math.isfinite(projected) and projected != float("inf"):
        raise ValueError(f"nodes[{nid!r}]: non-finite projected trajectory")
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
    return assessment, anomalies, traj, bounds, ctrl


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
        if node_has_growth_metadata(node):
            assess, node_anoms, traj, bounds, ctrl = _assess_node(sdk, nid, node, horizon_days)
            assessments.append(assess)
            anomalies.extend(node_anoms)
            step_growth_class = (
                "equilibrium_queue_blowup"
                if traj.growth_class == "equilibrium_queue" and traj.lam >= traj.mu and traj.lam > 0.0
                else traj.growth_class
            )
            step_enforced_by = bounds.enforced_by
            step_ctrl_mode = ctrl.mode
        else:
            step_growth_class = "static_bounded"
            step_enforced_by = "compile_time_const"
            step_ctrl_mode = "elastic_bandwidth"

        steps.append(
            sdk.CostFlowStep(
                step_id=nid,
                daily_frequency=float(node["daily_frequency"]),
                unit_cost=unit_cost_fn(node),
                loop_multiplier=_nonneg_finite(node.get("loop_multiplier", 1.0), f"nodes[{nid!r}].loop_multiplier"),
                growth_class=step_growth_class,
                enforced_by=step_enforced_by,
                control_mode=step_ctrl_mode,
                read_share=_nonneg_finite(node.get("read_share", 0.5), f"nodes[{nid!r}].read_share"),
                ceiling_violation=_strict_bool(node.get("ceiling_violation", False), f"nodes[{nid!r}].ceiling_violation"),
                solver_contract_verified=_strict_bool(
                    node.get("solver_contract_verified", True), f"nodes[{nid!r}].solver_contract_verified"
                ),
            )
        )

    cost_doc = sdk.compute_compounding_cost(
        steps, horizon_days=horizon_days, weight_by_growth=use_growth
    )
    return cost_doc, assessments, anomalies
