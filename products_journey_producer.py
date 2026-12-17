#!/usr/bin/env python3
"""Auto-generated journey graph producer and real-page breakpoint occlusion evaluator.

Derives `products-journey-graph/1` documents directly from built HTML pages and
frontend route or place declarations (`useConsoleView`, `<Route path=...>`, static
page directories), and evaluates real-page headless viewport measurements across
the standard `390/768/1280` breakpoint contract (fail-closed when unmeasured).
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from products_journey_profiler import JOURNEY_GRAPH_FORMAT, TRIAD_CHANNELS

PRODUCER_VERSION = "products-journey-producer/1"
BREAKPOINT_EVIDENCE_FORMAT = "products-breakpoint-evidence/1"
REQUIRED_VIEWPORTS: tuple[int, ...] = (390, 768, 1280)
MIN_TOUCH_TARGET_PX = 44.0

_SKIP_DIRS = frozenset(
    {".git", "node_modules", "target", ".venv", ".venv2", "__pycache__", "tests", "test", "coverage"}
)
_ROUTE_PATH_RE = re.compile(r'<Route(?![A-Za-z0-9_])[^>]*\bpath\s*=\s*["\'](/[^"\']*)["\']')
_PLACE_KEY_RE = re.compile(r'["\']([a-z][a-z0-9_-]{1,31})["\']\s*:\s*\{[^}]{0,120}\b(?:label|title)\s*:')
_VIEW_UNION_RE = re.compile(r'type\s+(?:ConsoleView|AppView|PlaceKey)\s*=\s*([^;]+);', re.S)
_QUOTED_SLUG_RE = re.compile(r'["\']([a-z][a-z0-9_-]{1,31})["\']')


def _slug_to_node_id(slug: str) -> str:
    clean = re.sub(r"[^a-z0-9_-]+", "-", slug.strip("/").lower()).strip("-")
    return f"route-{clean}" if clean else "route-home"


def _discover_routes(root: Path) -> list[tuple[str, str]]:
    """Return sorted unique `(node_id, surface)` pairs discovered from built pages and route files."""
    found: dict[str, str] = {}
    for rd, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS and not d.startswith("."))
        for fn in sorted(files):
            fp = Path(rd) / fn
            if fp.is_symlink() or not fp.is_file():
                continue
            rel = fp.relative_to(root).as_posix()
            if fn.endswith(".html"):
                slug = rel[:-5]
                if slug.endswith("/index"):
                    slug = slug[:-6]
                elif slug == "index":
                    slug = ""
                found[_slug_to_node_id(slug)] = "web"
            elif fn.endswith((".ts", ".tsx", ".js", ".jsx")):
                txt = fp.read_text(encoding="utf-8", errors="replace")
                for m in _ROUTE_PATH_RE.finditer(txt):
                    found[_slug_to_node_id(m.group(1))] = "web"
                for vm in _VIEW_UNION_RE.finditer(txt):
                    for sm in _QUOTED_SLUG_RE.finditer(vm.group(1)):
                        found[_slug_to_node_id(sm.group(1))] = "dashboard"
                if "useConsoleView" in txt or "PLACE_KEYS" in txt:
                    for pm in _PLACE_KEY_RE.finditer(txt):
                        found[_slug_to_node_id(pm.group(1))] = "dashboard"
    return sorted(found.items())


def derive_journey_graph_from_routes(
    root: Path,
    *,
    journey_id: str,
    lens: str = "onboarding-activation",
    entry_node: str | None = None,
    objective_terminals: Sequence[str] = (),
    default_daily_frequency: float = 5.0,
) -> dict[str, Any]:
    """Derive a valid `products-journey-graph/1` document from real route or page declarations."""
    if not root.exists() or not root.is_dir():
        raise ValueError(f"route root is not an existing directory: {root}")
    discovered = _discover_routes(root)
    if not discovered:
        raise ValueError(f"no routes or HTML pages discovered under {root}")

    node_ids = [nid for nid, _ in discovered]
    selected_entry = entry_node if entry_node in node_ids else node_ids[0]
    goal_set = [g for g in objective_terminals if g in node_ids]
    terminal_ids = goal_set if goal_set else [node_ids[-1]]
    terminal_lookup = set(terminal_ids)

    nodes: list[dict[str, Any]] = []
    for nid, surface in discovered:
        nodes.append({
            "clicks_or_switches": 1,
            "cognitive_decisions": 1,
            "daily_frequency": float(default_daily_frequency),
            "id": nid,
            "kind": "terminal" if nid in terminal_lookup else "step",
            "recovery_loop_cost": 0.0,
            "surface": surface,
            "wait_ms": 200,
        })

    ordered = [selected_entry] + [n for n in node_ids if n != selected_entry]
    surface_by_id = dict(discovered)
    edges: list[dict[str, Any]] = []
    for idx in range(len(ordered) - 1):
        src, dst = ordered[idx], ordered[idx + 1]
        is_hop = surface_by_id[src] != surface_by_id[dst]
        edges.append({
            "hop_overhead": 1.0 if is_hop else 0.0,
            "kind": "surface-hop" if is_hop else "next",
            "probability": 1.0,
            "roles": ["surface-hop", "next"] if is_hop else ["next"],
            "source": src,
            "target": dst,
        })

    doc: dict[str, Any] = {
        "edges": edges,
        "entry_node": selected_entry,
        "format": JOURNEY_GRAPH_FORMAT,
        "objective_terminals": list(terminal_ids),
        "journey_id": journey_id,
        "lens": lens,
        "nodes": nodes,
        "provenance": {"producer": PRODUCER_VERSION, "route_count": len(nodes)},
        "terminal_nodes": list(terminal_ids),
        "triad_contract": {
            "channels": list(TRIAD_CHANNELS),
            "mechanism": "A_direct_triad",
            "model_floor": "flash",
        },
    }
    return doc


def evaluate_breakpoint_measurements(
    measurements: Mapping[str, Any],
    *,
    required_viewports: Sequence[int] = REQUIRED_VIEWPORTS,
    min_touch_target_px: float = MIN_TOUCH_TARGET_PX,
) -> dict[str, Any]:
    """Evaluate real-page breakpoint occlusion, overflow, touch-target, and narrow-column checks.

    Fails closed whenever any required viewport breakpoint (`390/768/1280`) is missing
    or unmeasured rather than silently passing.
    """
    raw_vp = measurements.get("viewports")
    if not isinstance(raw_vp, Mapping):
        raise ValueError("measurements.viewports must be a mapping keyed by viewport width")

    normalized: dict[int, Mapping[str, Any]] = {}
    for key, val in raw_vp.items():
        if isinstance(val, Mapping):
            try:
                normalized[int(key)] = val
            except (TypeError, ValueError):
                continue

    missing: list[int] = []
    findings: list[dict[str, Any]] = []
    for vp in required_viewports:
        row = normalized.get(int(vp))
        if row is None or row.get("measured") is False:
            missing.append(int(vp))
            findings.append({
                "code": "missing-breakpoint-measurement",
                "detail": f"required viewport {vp}px was not measured",
                "viewport": int(vp),
            })
            continue
        overflow = float(row.get("overflow_px", 0.0))
        if overflow > 0.0:
            findings.append({
                "code": "horizontal-overflow",
                "detail": f"viewport {vp}px overflows horizontally by {overflow:.1f}px",
                "viewport": int(vp),
            })
        occluded = row.get("occluded_controls", ())
        if isinstance(occluded, (list, tuple)) and occluded:
            findings.append({
                "code": "occluded-interactive-control",
                "detail": f"viewport {vp}px has {len(occluded)} occluded interactive control(s)",
                "controls": list(occluded),
                "viewport": int(vp),
            })
        min_target = row.get("min_touch_target_px")
        if min_target is not None and float(min_target) < float(min_touch_target_px):
            findings.append({
                "code": "touch-target-below-floor",
                "detail": f"viewport {vp}px min touch target {float(min_target):.1f}px < {min_touch_target_px:.1f}px",
                "viewport": int(vp),
            })
        narrow_cols = row.get("narrow_columns", ())
        if isinstance(narrow_cols, (list, tuple)) and narrow_cols:
            findings.append({
                "code": "narrow-column-collapse",
                "detail": f"viewport {vp}px collapsed {len(narrow_cols)} column(s)",
                "columns": list(narrow_cols),
                "viewport": int(vp),
            })

    return {
        "findings": findings,
        "format": BREAKPOINT_EVIDENCE_FORMAT,
        "measured_viewports": sorted(vp for vp in required_viewports if int(vp) not in missing),
        "missing_viewports": missing,
        "passed": len(findings) == 0 and len(missing) == 0,
        "required_viewports": [int(v) for v in required_viewports],
    }
