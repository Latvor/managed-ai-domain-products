"""Contract tests for growth-bounds/1 journey-state, queue-blowup, and UX hard-ceiling profiling."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

DOMAIN_ROOT = Path(__file__).resolve().parents[1]
if str(DOMAIN_ROOT) not in sys.path:
    sys.path.insert(0, str(DOMAIN_ROOT))

import products_journey_profiler as profiler


def _base_journey(nodes: list[dict], edges: list[dict]) -> dict:
    return {
        "format": "products-journey-graph/1",
        "journey_id": "journey-growth-bounds-01",
        "entry_node": nodes[0]["id"],
        "terminal_nodes": [nodes[-1]["id"]],
        "lens": "compounding-action-cost",
        "triad_contract": {
            "model_floor": "gpt-6.2-sol",
            "mechanism": "A_direct_triad_with_repo_invariants",
            "channels": ["C_journey", "C_graph", "C_fidelity"],
        },
        "nodes": nodes,
        "edges": edges,
    }


class ProductsJourneyGrowthBoundsTests(unittest.TestCase):
    def test_backward_compatible_when_growth_fields_omitted(self) -> None:
        doc = _base_journey(
            [
                {
                    "id": "n-start",
                    "kind": "step",
                    "surface": "web",
                    "daily_frequency": 10.0,
                    "cognitive_decisions": 1,
                    "clicks_or_switches": 1,
                    "wait_ms": 500,
                    "recovery_loop_cost": 0.0,
                },
                {
                    "id": "n-done",
                    "kind": "terminal",
                    "surface": "web",
                    "daily_frequency": 10.0,
                    "cognitive_decisions": 0,
                    "clicks_or_switches": 1,
                    "wait_ms": 0,
                    "recovery_loop_cost": 0.0,
                },
            ],
            [{"source": "n-start", "target": "n-done", "kind": "next"}],
        )
        rep = profiler.profile_journey_graph(doc)
        self.assertEqual(rep["anomalies"], [])
        self.assertNotIn("top_growth_cliff_step", rep)
        self.assertNotIn("growth_compounding_cost", rep)
        self.assertNotIn("growth_capacity_assessments", rep)

    def test_detects_unbounded_notification_feed_and_brittle_ux_hard_ceiling(self) -> None:
        doc = _base_journey(
            [
                {
                    "id": "n-nav-static",
                    "kind": "step",
                    "surface": "web",
                    "daily_frequency": 20.0,
                    "cognitive_decisions": 1,
                    "clicks_or_switches": 1,
                    "wait_ms": 0,
                    "recovery_loop_cost": 0.0,
                    "growth_class": "static_bounded",
                    "enforced_by": "compile_time_const",
                    "control_mode": "elastic_bandwidth",
                    "bounds": {
                        "n_min": 5,
                        "n_max": 12,
                        "n_p50": 8,
                        "n_p99": 12,
                        "enforced_by": "compile_time_const",
                    },
                    "trajectory": {"growth_class": "static_bounded", "n0": 8},
                },
                {
                    "id": "n-activity-feed-unbounded",
                    "kind": "step",
                    "surface": "dashboard",
                    "daily_frequency": 20.0,
                    "cognitive_decisions": 1,
                    "clicks_or_switches": 1,
                    "wait_ms": 0,
                    "recovery_loop_cost": 0.0,
                    "growth_class": "linear_append",
                    "enforced_by": "none_assumed",
                    "control_mode": "brittle_internal_hard_ceiling",
                    "read_share": 0.90,
                    "ceiling_violation": True,
                    "bounds": {
                        "n_min": 0,
                        "n_max": None,
                        "n_p50": 1500,
                        "n_p99": 25000,
                        "enforced_by": "none_assumed",
                    },
                    "trajectory": {"growth_class": "linear_append", "n0": 100, "lam": 200.0},
                    "workload": {
                        "read_rate_r": 2000.0,
                        "write_rate_w": 200.0,
                        "latency_budget_ns": 16_000_000.0,
                        "memory_budget_bytes": 64_000_000,
                    },
                },
                {
                    "id": "n-complete",
                    "kind": "terminal",
                    "surface": "dashboard",
                    "daily_frequency": 5.0,
                    "cognitive_decisions": 0,
                    "clicks_or_switches": 1,
                    "wait_ms": 0,
                    "recovery_loop_cost": 0.0,
                },
            ],
            [
                {
                    "source": "n-nav-static",
                    "target": "n-activity-feed-unbounded",
                    "kind": "surface-hop",
                    "hop_overhead": 1.0,
                },
                {
                    "source": "n-activity-feed-unbounded",
                    "target": "n-complete",
                    "kind": "next",
                },
            ],
        )
        rep = profiler.profile_journey_graph(doc)
        self.assertEqual(rep["growth_bounds_schema"], "growth-bounds/1")
        self.assertEqual(rep["top_growth_cliff_step"], "n-activity-feed-unbounded")
        codes = {a["code"] for a in rep["anomalies"]}
        self.assertIn("unbounded-journey-state-growth", codes)
        self.assertIn("brittle-ux-hard-ceiling", codes)
        by_node = {a["node_id"]: a for a in rep["growth_capacity_assessments"]}
        self.assertEqual(
            by_node["n-activity-feed-unbounded"]["optimization"]["decision_rule"],
            "enforce_bound_or_evict",
        )

    def test_notification_queue_blowup_vs_elastic_paginated_progressive_disclosure(self) -> None:
        blowup_doc = _base_journey(
            [
                {
                    "id": "n-inbox-triage",
                    "kind": "decision",
                    "surface": "web",
                    "daily_frequency": 30.0,
                    "cognitive_decisions": 2,
                    "clicks_or_switches": 2,
                    "wait_ms": 500,
                    "recovery_loop_cost": 0.0,
                    "growth_class": "equilibrium_queue",
                    "enforced_by": "none_assumed",
                    "control_mode": "elastic_bandwidth",
                    "trajectory": {
                        "growth_class": "equilibrium_queue",
                        "n0": 30,
                        "lam": 150.0,
                        "mu": 90.0,
                    },
                    "bounds": {
                        "n_min": 0,
                        "n_max": None,
                        "n_p50": 60,
                        "n_p99": 500,
                        "enforced_by": "none_assumed",
                    },
                },
                {
                    "id": "n-inbox-clear",
                    "kind": "terminal",
                    "surface": "web",
                    "daily_frequency": 5.0,
                    "cognitive_decisions": 0,
                    "clicks_or_switches": 1,
                    "wait_ms": 0,
                    "recovery_loop_cost": 0.0,
                },
            ],
            [{"source": "n-inbox-triage", "target": "n-inbox-clear", "kind": "next"}],
        )
        rep = profiler.profile_journey_graph(blowup_doc)
        self.assertEqual([a["code"] for a in rep["anomalies"]], ["journey-queue-equilibrium-blowup"])

        elastic_doc = _base_journey(
            [
                {
                    "id": "n-inbox-paginated",
                    "kind": "decision",
                    "surface": "web",
                    "daily_frequency": 30.0,
                    "cognitive_decisions": 1,
                    "clicks_or_switches": 1,
                    "wait_ms": 200,
                    "recovery_loop_cost": 0.0,
                    "growth_class": "equilibrium_queue",
                    "enforced_by": "pagination",
                    "control_mode": {
                        "mode": "elastic_bandwidth",
                        "w_low": 0.60,
                        "w_high": 0.85,
                        "mechanism": "progressive_disclosure_pagination",
                    },
                    "trajectory": {
                        "growth_class": "equilibrium_queue",
                        "n0": 10,
                        "lam": 60.0,
                        "mu": 100.0,
                    },
                    "bounds": {
                        "n_min": 0,
                        "n_max": 200,
                        "n_p50": 5,
                        "n_p99": 25,
                        "enforced_by": "pagination",
                    },
                },
                {
                    "id": "n-inbox-clear",
                    "kind": "terminal",
                    "surface": "web",
                    "daily_frequency": 5.0,
                    "cognitive_decisions": 0,
                    "clicks_or_switches": 1,
                    "wait_ms": 0,
                    "recovery_loop_cost": 0.0,
                },
            ],
            [{"source": "n-inbox-paginated", "target": "n-inbox-clear", "kind": "next"}],
        )
        clean = profiler.profile_journey_graph(elastic_doc)
        self.assertEqual(clean["anomalies"], [])
        self.assertEqual(clean["growth_bounds_schema"], "growth-bounds/1")

    def test_absent_bounds_none_assumed_finite_nmax_and_hard_ceiling_reason(self) -> None:
        # 1) Absent bounds must default to none_assumed / n_max=None and emit unbounded anomaly.
        no_bounds = _base_journey(
            [
                {
                    "id": "n-append",
                    "kind": "step",
                    "surface": "web",
                    "daily_frequency": 10.0,
                    "cognitive_decisions": 1,
                    "clicks_or_switches": 1,
                    "wait_ms": 0,
                    "recovery_loop_cost": 0.0,
                    "growth_class": "linear_append",
                    "trajectory": {"growth_class": "linear_append", "lam": 200.0},
                },
                {
                    "id": "n-end",
                    "kind": "terminal",
                    "surface": "web",
                    "daily_frequency": 1.0,
                    "cognitive_decisions": 0,
                    "clicks_or_switches": 1,
                    "wait_ms": 0,
                    "recovery_loop_cost": 0.0,
                },
            ],
            [{"source": "n-append", "target": "n-end", "kind": "next"}],
        )
        rep = profiler.profile_journey_graph(no_bounds)
        self.assertIn("unbounded-journey-state-growth", {a["code"] for a in rep["anomalies"]})
        assess = rep["growth_capacity_assessments"][0]
        self.assertEqual(assess["bounds"]["enforced_by"], "none_assumed")
        self.assertIsNone(assess["bounds"]["n_max"])

        # 2) Finite n_max with enforced_by='none_assumed' must still flag unbounded growth.
        assumed_finite = _base_journey(
            [
                {
                    "id": "n-assumed",
                    "kind": "step",
                    "surface": "web",
                    "daily_frequency": 10.0,
                    "cognitive_decisions": 1,
                    "clicks_or_switches": 1,
                    "wait_ms": 0,
                    "recovery_loop_cost": 0.0,
                    "growth_class": "linear_append",
                    "trajectory": {"growth_class": "linear_append", "lam": 500.0},
                    "bounds": {"n_min": 0, "n_max": 50000, "enforced_by": "none_assumed"},
                },
                {
                    "id": "n-end",
                    "kind": "terminal",
                    "surface": "web",
                    "daily_frequency": 1.0,
                    "cognitive_decisions": 0,
                    "clicks_or_switches": 1,
                    "wait_ms": 0,
                    "recovery_loop_cost": 0.0,
                },
            ],
            [{"source": "n-assumed", "target": "n-end", "kind": "next"}],
        )
        rep2 = profiler.profile_journey_graph(assumed_finite)
        self.assertIn("unbounded-journey-state-growth", {a["code"] for a in rep2["anomalies"]})

        # 3) hard_ceiling_safety_only without safety_boundary_reason must be refused.
        no_reason = _base_journey(
            [
                {
                    "id": "n-hard",
                    "kind": "step",
                    "surface": "web",
                    "daily_frequency": 10.0,
                    "cognitive_decisions": 1,
                    "clicks_or_switches": 1,
                    "wait_ms": 0,
                    "recovery_loop_cost": 0.0,
                    "control_mode": "hard_ceiling_safety_only",
                },
                {
                    "id": "n-end",
                    "kind": "terminal",
                    "surface": "web",
                    "daily_frequency": 1.0,
                    "cognitive_decisions": 0,
                    "clicks_or_switches": 1,
                    "wait_ms": 0,
                    "recovery_loop_cost": 0.0,
                },
            ],
            [{"source": "n-hard", "target": "n-end", "kind": "next"}],
        )
        with self.assertRaises(ValueError):
            profiler.profile_journey_graph(no_reason)

    def test_step_vs_assessment_parity_and_weight_by_growth_optout(self) -> None:
        doc = _base_journey(
            [
                {
                    "id": "n-diverged",
                    "kind": "step",
                    "surface": "web",
                    "daily_frequency": 20.0,
                    "cognitive_decisions": 1,
                    "clicks_or_switches": 1,
                    "wait_ms": 0,
                    "recovery_loop_cost": 0.0,
                    "growth_class": "static_bounded",
                    "control_mode_policy": {"mode": "brittle_internal_hard_ceiling"},
                    "trajectory": {"growth_class": "linear_append", "lam": 100.0},
                    "bounds": {"n_max": None},
                },
                {
                    "id": "n-end",
                    "kind": "terminal",
                    "surface": "web",
                    "daily_frequency": 1.0,
                    "cognitive_decisions": 0,
                    "clicks_or_switches": 1,
                    "wait_ms": 0,
                    "recovery_loop_cost": 0.0,
                },
            ],
            [{"source": "n-diverged", "target": "n-end", "kind": "next"}],
        )
        rep = profiler.profile_journey_graph(doc)
        ranked = {r["step_id"]: r for r in rep["growth_compounding_cost"]["ranked_steps"]}
        assess = {a["node_id"]: a for a in rep["growth_capacity_assessments"]}
        self.assertEqual(ranked["n-diverged"]["control_mode"], assess["n-diverged"]["control_mode"]["mode"])
        self.assertEqual(ranked["n-diverged"]["growth_class"], assess["n-diverged"]["growth_class"])
        self.assertEqual(ranked["n-diverged"]["enforced_by"], assess["n-diverged"]["bounds"]["enforced_by"])

        doc["weight_by_growth"] = False
        rep_optout = profiler.profile_journey_graph(doc)
        self.assertNotIn("top_growth_cliff_step", rep_optout)
        self.assertNotIn("growth_weighted_daily_cost", rep_optout["growth_compounding_cost"])
        self.assertIn("growth_capacity_assessments", rep_optout)


class SdkSourceConfiguration(unittest.TestCase):
    """The SDK source directories come from configuration or from what a neighbouring directory holds."""

    def _candidates(self, anchor: Path, **env: str) -> list[Path]:
        from unittest import mock

        import products_journey_growth_bounds as bounds

        clean = {k: v for k, v in os.environ.items() if k not in ("MANAGED_AI_DOMAIN_SDK_SRC", "MANAGED_AI_SIBLING_SRC")}
        with mock.patch.dict(os.environ, {**clean, **env}, clear=True):
            return bounds._sdk_source_candidates(anchor)

    def test_configured_directories_come_first_in_order(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            anchor = Path(tmp) / "a" / "b" / "c"
            anchor.mkdir(parents=True)
            sdk, one, two = (str(Path(tmp) / name) for name in ("sdk-src", "one", "two"))
            found = self._candidates(
                anchor, MANAGED_AI_DOMAIN_SDK_SRC=sdk, MANAGED_AI_SIBLING_SRC=one + os.pathsep + two
            )
            self.assertEqual(found[:3], [Path(sdk), Path(one), Path(two)])

    def test_neighbours_are_probed_by_content_not_by_name(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            anchor = root / "here" / "trunk"
            anchor.mkdir(parents=True)
            holder = root / "any-name-at-all" / "trunk" / "src" / "managed_ai_domain_sdk"
            holder.mkdir(parents=True)
            (holder / "__init__.py").write_text("", encoding="utf-8")
            found = self._candidates(anchor)
            self.assertIn(holder.parent, found)
            self.assertTrue(all(path.parts[-2:] == ("trunk", "src") for path in found))


if __name__ == "__main__":
    unittest.main()
