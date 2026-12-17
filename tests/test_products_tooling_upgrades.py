"""Regression tests for Products journey profiler, route producer, breakpoint evaluator, U4e, and fail-closed tenant loader."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from products_journey_producer import (
    derive_journey_graph_from_routes,
    evaluate_breakpoint_measurements,
)
from products_journey_profiler import JOURNEY_GRAPH_FORMAT, profile_journey_graph
from products_tenant_context import TenantContextError, load_tenant_context_fixture
from products_ux_surface_sensors import detect_u4_file


def test_journey_profiler_orthogonal_recovery_surface_hop_and_goal_terminal() -> None:
    """Seeded with the shape of a recorded console graph."""
    graph = {
        "format": JOURNEY_GRAPH_FORMAT,
        "journey_id": "console-onboarding-activation",
        "lens": "onboarding-activation",
        "triad_contract": {
            "channels": ["C_journey", "C_graph", "C_fidelity"],
            "mechanism": "A_direct_triad",
            "model_floor": "flash",
        },
        "entry_node": "pilot-request",
        "terminal_nodes": ["support", "activated"],
        "objective_terminals": ["activated"],
        "nodes": [
            {
                "id": "pilot-request",
                "kind": "step",
                "surface": "web",
                "daily_frequency": 5.0,
                "cognitive_decisions": 1,
                "clicks_or_switches": 1,
                "wait_ms": 200,
                "recovery_loop_cost": 0.0,
            },
            {
                "id": "support",
                "kind": "terminal",
                "surface": "web",
                "daily_frequency": 1.0,
                "cognitive_decisions": 0,
                "clicks_or_switches": 1,
                "wait_ms": 0,
                "recovery_loop_cost": 0.0,
            },
            {
                "id": "pairing-offer",
                "kind": "step",
                "surface": "dashboard",
                "daily_frequency": 5.0,
                "cognitive_decisions": 1,
                "clicks_or_switches": 2,
                "wait_ms": 500,
                "recovery_loop_cost": 0.0,
            },
            {
                "id": "pairing-failed",
                "kind": "error",
                "surface": "cli",
                "daily_frequency": 1.0,
                "cognitive_decisions": 1,
                "clicks_or_switches": 1,
                "wait_ms": 300,
                "recovery_loop_cost": 2.0,
            },
            {
                "id": "activated",
                "kind": "terminal",
                "surface": "dashboard",
                "daily_frequency": 5.0,
                "cognitive_decisions": 1,
                "clicks_or_switches": 1,
                "wait_ms": 100,
                "recovery_loop_cost": 0.0,
            },
        ],
        "edges": [
            {"source": "pilot-request", "target": "support", "kind": "branch"},
            {
                "source": "pilot-request",
                "target": "pairing-offer",
                "kind": "surface-hop",
                "hop_overhead": 1.0,
            },
            {
                "source": "pairing-offer",
                "target": "pairing-failed",
                "kind": "error",
                "roles": ["error", "surface-hop"],
                "hop_overhead": 1.0,
            },
            {
                "source": "pairing-failed",
                "target": "pairing-offer",
                "kind": "surface-hop",
                "roles": ["recovery", "surface-hop"],
                "hop_overhead": 1.5,
            },
            {"source": "pairing-offer", "target": "activated", "kind": "next"},
        ],
    }

    report = profile_journey_graph(graph)
    codes = [a["code"] for a in report["anomalies"]]
    assert "missing-recovery-path" not in codes
    assert "unmodeled-surface-hop" not in codes
    assert report["end_to_end_path"] == ["pilot-request", "pairing-offer", "activated"]
    assert report["objective_terminals"] == ["activated"]


def test_derive_journey_graph_from_routes_profiles_cleanly(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html><body>Home</body></html>", encoding="utf-8")
    (tmp_path / "useConsoleView.ts").write_text(
        'export type ConsoleView = "overview" | "runtime" | "domains";\n',
        encoding="utf-8",
    )
    graph = derive_journey_graph_from_routes(
        tmp_path,
        journey_id="derived-console",
        entry_node="route-home",
        objective_terminals=("route-runtime",),
    )
    report = profile_journey_graph(graph)
    assert report["anomalies"] == []
    assert report["objective_terminals"] == ["route-runtime"]
    assert "route-runtime" in report["end_to_end_path"]


def test_breakpoint_measurements_fail_closed_and_detect_defects() -> None:
    missing_report = evaluate_breakpoint_measurements({"viewports": {1280: {"overflow_px": 0}}})
    assert missing_report["passed"] is False
    assert missing_report["missing_viewports"] == [390, 768]

    defect_report = evaluate_breakpoint_measurements(
        {
            "viewports": {
                390: {
                    "overflow_px": 14,
                    "min_touch_target_px": 32,
                    "occluded_controls": ["replay-btn"],
                },
                768: {"overflow_px": 0, "min_touch_target_px": 48},
                1280: {"overflow_px": 0, "min_touch_target_px": 48},
            }
        }
    )
    assert defect_report["passed"] is False
    codes = {f["code"] for f in defect_report["findings"]}
    assert {"horizontal-overflow", "occluded-interactive-control", "touch-target-below-floor"} <= codes

    clean_report = evaluate_breakpoint_measurements(
        {
            "viewports": {
                390: {"overflow_px": 0, "min_touch_target_px": 44},
                768: {"overflow_px": 0, "min_touch_target_px": 48},
                1280: {"overflow_px": 0, "min_touch_target_px": 48},
            }
        }
    )
    assert clean_report["passed"] is True


def test_u4e_detects_unconditional_state_claims_and_skips_predicated_badges() -> None:
    bad_tsx = """
    export function Panel() {
      return (
        <div>
          <span className="badge badge-ok">Routed</span>
          <p>All scopes currently run at default</p>
          <p>confirmed from the shared wiring authority</p>
          <p>Release provenance unavailable</p>
        </div>
      );
    }
    """
    hits = detect_u4_file(bad_tsx, "apps/console/src/Panel.tsx")
    u4e = [h for h in hits if h["sub"] == "U4e_unconditional_state_badge_claim"]
    assert len(u4e) == 4

    good_tsx = """
    export function Panel({ verified, label }: { verified: boolean; label: string }) {
      return (
        <div>
          {verified ? <span className="badge badge-ok">Routed</span> : <span>Pending</span>}
          <span className="badge badge-ok">{label}</span>
        </div>
      );
    }
    """
    good_hits = [
        h
        for h in detect_u4_file(good_tsx, "apps/console/src/Panel.tsx")
        if h["sub"] == "U4e_unconditional_state_badge_claim"
    ]
    assert good_hits == []


def test_tenant_context_fixture_loader_fails_closed(tmp_path: Path) -> None:
    with pytest.raises(TenantContextError):
        load_tenant_context_fixture(tmp_path / "missing.json")
    empty = tmp_path / "empty.json"
    empty.write_text(json.dumps({"records": []}), encoding="utf-8")
    with pytest.raises(TenantContextError):
        load_tenant_context_fixture(empty)
