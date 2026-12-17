"""Contract tests for 4-stage continuous Product journey probing and compounding-cost profiling."""

from __future__ import annotations

import ast
import copy
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

DOMAIN_ROOT = Path(__file__).resolve().parents[1]
if str(DOMAIN_ROOT) not in sys.path:
    sys.path.insert(0, str(DOMAIN_ROOT))

import products_journey_profiler as profiler

PROFILER_SCRIPT = DOMAIN_ROOT / "products_journey_profiler.py"
WORKFLOW_PATH = DOMAIN_ROOT / "workflow_records.json"
SCHEMA_PATH = DOMAIN_ROOT / "schemas" / "products-journey-graph.json"
DOMAIN_PATH = DOMAIN_ROOT / "domain.json"
CREATE_FLAGS = (
    getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0
)


def _clean_multi_surface_journey() -> dict:
    return {
        "format": "products-journey-graph/1",
        "journey_id": "journey-daily-change-loop",
        "entry_node": "n-web-start",
        "terminal_nodes": ["n-pr-merged"],
        "lens": "compounding-action-cost",
        "triad_contract": {
            "model_floor": "gpt-6.2-sol",
            "mechanism": "A_direct_triad_with_repo_invariants",
            "channels": ["C_journey", "C_graph", "C_fidelity"],
        },
        "nodes": [
            {
                "id": "n-web-start",
                "kind": "step",
                "surface": "web",
                "daily_frequency": 1.0,
                "cognitive_decisions": 2,
                "clicks_or_switches": 3,
                "wait_ms": 2000,
                "recovery_loop_cost": 0.0,
            },
            {
                "id": "n-cli-run",
                "kind": "step",
                "surface": "cli",
                "daily_frequency": 120.0,
                "cognitive_decisions": 1,
                "clicks_or_switches": 2,
                "wait_ms": 1000,
                "recovery_loop_cost": 0.5,
                "contract_seam": {
                    "domain": "code",
                    "target": "cli/dispatch-contract",
                    "verified": True,
                },
            },
            {
                "id": "n-dash-check",
                "kind": "decision",
                "surface": "dashboard",
                "daily_frequency": 40.0,
                "cognitive_decisions": 1,
                "clicks_or_switches": 1,
                "wait_ms": 1000,
                "recovery_loop_cost": 0.0,
            },
            {
                "id": "n-ide-edit",
                "kind": "step",
                "surface": "ide",
                "daily_frequency": 60.0,
                "cognitive_decisions": 1,
                "clicks_or_switches": 1,
                "wait_ms": 0,
                "recovery_loop_cost": 0.0,
            },
            {
                "id": "n-cli-err",
                "kind": "error",
                "surface": "cli",
                "daily_frequency": 5.0,
                "cognitive_decisions": 1,
                "clicks_or_switches": 1,
                "wait_ms": 500,
                "recovery_loop_cost": 2.0,
            },
            {
                "id": "n-pr-merged",
                "kind": "terminal",
                "surface": "pr",
                "daily_frequency": 10.0,
                "cognitive_decisions": 0,
                "clicks_or_switches": 1,
                "wait_ms": 0,
                "recovery_loop_cost": 0.0,
            },
        ],
        "edges": [
            {
                "source": "n-web-start",
                "target": "n-cli-run",
                "kind": "surface-hop",
                "hop_overhead": 1.5,
            },
            {
                "source": "n-cli-run",
                "target": "n-dash-check",
                "kind": "surface-hop",
                "hop_overhead": 1.0,
            },
            {
                "source": "n-cli-run",
                "target": "n-cli-err",
                "kind": "error",
                "probability": 0.05,
            },
            {
                "source": "n-cli-err",
                "target": "n-cli-run",
                "kind": "recovery",
            },
            {
                "source": "n-dash-check",
                "target": "n-ide-edit",
                "kind": "surface-hop",
                "hop_overhead": 1.0,
            },
            {
                "source": "n-ide-edit",
                "target": "n-pr-merged",
                "kind": "surface-hop",
                "hop_overhead": 1.0,
            },
        ],
        "sibling_flows": [
            {
                "flow_id": "tier-free",
                "dimension": "tier",
                "steps_count": 5,
                "has_recovery": True,
                "surfaces": ["web", "cli", "dashboard", "ide", "pr"],
                "daily_cost_score": 100.0,
            },
            {
                "flow_id": "tier-pro",
                "dimension": "tier",
                "steps_count": 5,
                "has_recovery": True,
                "surfaces": ["web", "cli", "dashboard", "ide", "pr"],
                "daily_cost_score": 110.0,
            },
        ],
    }


class ProductsJourneyProfilerTests(unittest.TestCase):
    def test_four_stage_workflow_family_and_schema_parity(self) -> None:
        wf = json.loads(WORKFLOW_PATH.read_bytes())
        by_id = {row["id"]: row for row in wf["records"]}
        self.assertIn("fam-continuous-journey-probing", by_id)
        fam = by_id["fam-continuous-journey-probing"]
        step_ids = [
            rel["target"]
            for rel in fam["relations"]
            if rel["relation"] == "has-step"
        ]
        self.assertEqual(
            step_ids,
            [
                "step-products-ingest-journey-graph",
                "step-products-probe-and-enrich",
                "step-products-predict-and-recompose",
                "step-products-validate-and-settle",
            ],
        )
        orders = [by_id[sid]["content"]["order"] for sid in step_ids]
        self.assertEqual(orders, [1, 2, 3, 4])

        dom = json.loads(DOMAIN_PATH.read_bytes())
        self.assertEqual(
            dom["schemas"]["products-journey-graph"],
            json.loads(SCHEMA_PATH.read_bytes()),
        )

    def test_end_to_end_cost_cross_surface_hops_and_compounding_hotspots(self) -> None:
        journey = _clean_multi_surface_journey()
        report = profiler.profile_journey_graph(journey)
        self.assertEqual(report["format"], profiler.JOURNEY_PROFILE_FORMAT)
        self.assertEqual(report["anomalies"], [])
        self.assertEqual(report["end_to_end_cross_surface_hops"], 4)
        self.assertEqual(
            report["end_to_end_path"],
            ["n-web-start", "n-cli-run", "n-dash-check", "n-ide-edit", "n-pr-merged"],
        )
        self.assertEqual(
            report["surfaces_traversed"], ["cli", "dashboard", "ide", "pr", "web"]
        )
        # 120x/day CLI action dominates compounding daily cost over 1x/day onboarding step
        hotspots = report["high_frequency_hotspots"]
        self.assertEqual(hotspots[0]["node_id"], "n-cli-run")
        self.assertAlmostEqual(hotspots[0]["unit_cost"], 5.0, places=4)
        self.assertAlmostEqual(hotspots[0]["daily_compounding_cost"], 600.0, places=4)
        self.assertTrue(report["compass_rejoin_required"])
        self.assertEqual(report["rejoin_overlaps"][0]["domain"], "code")

    def test_detects_dead_ends_missing_recovery_unmodeled_hops_asymmetry_and_unverified_seams(
        self,
    ) -> None:
        bad = _clean_multi_surface_journey()
        # 1. Remove recovery edge -> silent-failure trap + dead end
        bad["edges"] = [e for e in bad["edges"] if e["kind"] != "recovery"]
        # 2. Add unreachable terminal
        bad["nodes"].append(
            {
                "id": "n-orphan-goal",
                "kind": "terminal",
                "surface": "web",
                "daily_frequency": 0.0,
                "cognitive_decisions": 0,
                "clicks_or_switches": 0,
                "wait_ms": 0,
                "recovery_loop_cost": 0.0,
            }
        )
        bad["terminal_nodes"].append("n-orphan-goal")
        # 3. Unmodeled cross-surface hop
        bad["edges"][0]["kind"] = "next"
        bad["edges"][0]["hop_overhead"] = 0.0
        # 4. Unverified Product <-> Code seam
        bad["nodes"][1]["contract_seam"]["verified"] = False
        # 5. Sibling-flow asymmetry across platforms
        bad["sibling_flows"].append(
            {
                "flow_id": "platform-win",
                "dimension": "platform",
                "steps_count": 9,
                "has_recovery": False,
                "surfaces": ["web", "cli"],
                "daily_cost_score": 250.0,
            }
        )
        bad["sibling_flows"].append(
            {
                "flow_id": "platform-mac",
                "dimension": "platform",
                "steps_count": 4,
                "has_recovery": True,
                "surfaces": ["web", "cli"],
                "daily_cost_score": 80.0,
            }
        )

        report = profiler.profile_journey_graph(bad)
        codes = {a["code"] for a in report["anomalies"]}
        self.assertTrue(
            {
                "dead-end-node",
                "unreachable-terminal",
                "missing-recovery-path",
                "unmodeled-surface-hop",
                "unverified-product-code-seam",
                "sibling-flow-asymmetry",
            }.issubset(codes),
            f"missing expected anomalies in {codes}",
        )

    def test_validates_triad_structure_without_model_ban_and_cli_strict_json(self) -> None:
        valid = _clean_multi_surface_journey()

        any_model = copy.deepcopy(valid)
        any_model["triad_contract"]["model_floor"] = "lightweight-observer"
        self.assertEqual(
            profiler.profile_journey_graph(any_model)["format"],
            profiler.JOURNEY_PROFILE_FORMAT,
        )

        empty_model = copy.deepcopy(valid)
        empty_model["triad_contract"]["model_floor"] = "   "
        with self.assertRaisesRegex(ValueError, "model_floor"):
            profiler.profile_journey_graph(empty_model)

        bad_triad = copy.deepcopy(valid)
        bad_triad["triad_contract"]["channels"] = ["C_journey", "C_graph"]
        with self.assertRaisesRegex(ValueError, "triad_contract.channels"):
            profiler.profile_journey_graph(bad_triad)

        bad_lens = copy.deepcopy(valid)
        bad_lens["lens"] = "monolithic-all-axes"
        with self.assertRaisesRegex(ValueError, "unsupported lens"):
            profiler.profile_journey_graph(bad_lens)

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            good_p = root / "journey.json"
            good_p.write_text(json.dumps(valid), encoding="utf-8")
            p_ok = subprocess.run(
                [sys.executable, "-B", str(PROFILER_SCRIPT), "profile", "--journey", str(good_p)],
                capture_output=True,
                text=True,
                check=False,
                creationflags=CREATE_FLAGS,
            )
            self.assertEqual(p_ok.returncode, 0, p_ok.stderr)
            self.assertEqual(json.loads(p_ok.stdout)["format"], profiler.JOURNEY_PROFILE_FORMAT)

            dup_p = root / "dup.json"
            dup_p.write_text('{"format": "a", "format": "b"}\n', encoding="utf-8")
            p_bad = subprocess.run(
                [sys.executable, "-B", str(PROFILER_SCRIPT), "profile", "--journey", str(dup_p)],
                capture_output=True,
                text=True,
                check=False,
                creationflags=CREATE_FLAGS,
            )
            self.assertEqual(p_bad.returncode, 2)
            self.assertNotIn("Traceback (most recent call last)", p_bad.stderr + p_bad.stdout)

    def test_pure_stdlib_and_zero_suppressions(self) -> None:
        allowed_imports = {
            "__future__",
            "argparse",
            "collections",
            "heapq",
            "json",
            "math",
            "pathlib",
            "products_journey_growth_bounds",
            "sys",
            "typing",
        }
        src = PROFILER_SCRIPT.read_text(encoding="utf-8")
        self.assertNotIn("type: ignore", src)
        self.assertNotIn("noqa", src)
        tree = ast.parse(src, filename=PROFILER_SCRIPT.name)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertIn(alias.name.split(".")[0], allowed_imports)
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.assertIn(node.module.split(".")[0], allowed_imports)

    def test_contract_seam_supports_media_and_ui_workflows_domains(self) -> None:
        # Study 7 gap-ch-p1 regression: contract_seam.domain must accept media and ui-workflows
        # across profiler, schemas/products-journey-graph.json, and domain.json, while still
        # rejecting unknown domain names.
        for domain_name in ("media", "ui-workflows"):
            journey = _clean_multi_surface_journey()
            journey["nodes"][1]["contract_seam"] = {
                "domain": domain_name,
                "target": f"{domain_name}/cross-domain-seam",
                "verified": True,
            }
            report = profiler.profile_journey_graph(journey)
            self.assertEqual(report["anomalies"], [])
            self.assertEqual(report["rejoin_overlaps"][0]["domain"], domain_name)

        dom = json.loads(DOMAIN_PATH.read_bytes())
        seam_enum = dom["schemas"]["products-journey-graph"]["properties"]["nodes"]["items"][
            "properties"
        ]["contract_seam"]["properties"]["domain"]["enum"]
        self.assertEqual(set(seam_enum), set(profiler.SEAM_DOMAINS))
        self.assertIn("media", seam_enum)
        self.assertIn("ui-workflows", seam_enum)

        bad = _clean_multi_surface_journey()
        bad["nodes"][1]["contract_seam"]["domain"] = "unknown-domain"
        with self.assertRaisesRegex(ValueError, "invalid contract_seam.domain"):
            profiler.profile_journey_graph(bad)

    def test_study11_schema_and_profiler_parity(self) -> None:
        """Study 11 DBCE-P8 / gap-dbce-1: zero drift between profiler and products-journey-graph schema."""
        schema = json.loads(SCHEMA_PATH.read_bytes())
        dom = json.loads(DOMAIN_PATH.read_bytes())
        self.assertEqual(dom["schemas"]["products-journey-graph"], schema)

        self.assertEqual(profiler.TOP_LEVEL_FIELDS, set(schema["properties"].keys()))
        self.assertEqual(
            profiler.EDGE_FIELDS,
            set(schema["properties"]["edges"]["items"]["properties"].keys()),
        )
        seam_props = schema["properties"]["nodes"]["items"]["properties"]["contract_seam"]["properties"]
        self.assertEqual(profiler.CONTRACT_SEAM_FIELDS, set(seam_props.keys()))
        self.assertEqual(profiler.SEAM_DOMAINS, set(seam_props["domain"]["enum"]))
        self.assertIn("ai-system-building", profiler.SEAM_DOMAINS)
        self.assertIn("coordination", profiler.SEAM_DOMAINS)
        self.assertEqual(profiler.WORKLOAD_MODES, set(schema["properties"]["workload_mode"]["enum"]))

        pin = {
            "origin_instance": "repo-managed-ai-domain-ai-system-building",
            "record_id": "codegraph-main-file-abc",
            "revision": 2,
            "sha256": "a" * 64,
            "body_sha256": "b" * 64,
        }
        for mode, seam_domain in (("journey", "ai-system-building"), ("journey_free", "coordination")):
            doc = _clean_multi_surface_journey()
            doc["objective_terminals"] = ["n-pr-merged"]
            doc["workload_mode"] = mode
            doc["distribution_envelope"] = {
                "envelope_id": f"env-{mode}",
                "metric": "step_latency_ms",
                "window_samples": 128,
                "lower_bound": 12.5,
                "upper_bound": 85.0,
                "confidence_alpha": 0.05,
                "estimator": "empirical_quantile",
                "edition_pin": pin,
            }
            doc["provenance"] = {
                "producer": "products-journey-producer/1",
                "route_count": len(doc["nodes"]),
                "source_ref": "landing/routes",
                "edition_pin": pin,
            }
            doc["nodes"][1]["contract_seam"] = {
                "domain": seam_domain,
                "target": f"{seam_domain}/barrier-port",
                "verified": True,
                "edition_pin": pin,
            }
            doc["edges"][0]["roles"] = ["surface-hop", "next"]
            doc["edges"][0]["is_surface_hop"] = True
            doc["edges"][3]["roles"] = ["recovery"]
            doc["edges"][3]["is_recovery"] = True

            report = profiler.profile_journey_graph(doc)
            self.assertEqual(report["anomalies"], [])
            self.assertEqual(report["objective_terminals"], ["n-pr-merged"])
            self.assertEqual(report["workload_mode"], mode)
            self.assertEqual(report["distribution_envelope"]["envelope_id"], f"env-{mode}")
            self.assertEqual(report["rejoin_overlaps"][0]["domain"], seam_domain)

    def test_study11_rejects_malformed_optional_fields(self) -> None:
        bad_mode = _clean_multi_surface_journey()
        bad_mode["workload_mode"] = "batch"
        with self.assertRaisesRegex(ValueError, "unsupported workload_mode"):
            profiler.profile_journey_graph(bad_mode)

        bad_env = _clean_multi_surface_journey()
        bad_env["distribution_envelope"] = {
            "envelope_id": "env-1",
            "metric": "cost",
            "window_samples": 10,
            "lower_bound": 20.0,
            "upper_bound": 5.0,
        }
        with self.assertRaisesRegex(ValueError, "lower_bound"):
            profiler.profile_journey_graph(bad_env)

        bad_flag = _clean_multi_surface_journey()
        bad_flag["edges"][3]["is_recovery"] = "yes"
        with self.assertRaisesRegex(ValueError, "is_recovery must be bool"):
            profiler.profile_journey_graph(bad_flag)

        bad_top = _clean_multi_surface_journey()
        bad_top["undeclared_extra"] = True
        with self.assertRaisesRegex(ValueError, "unsupported journey graph fields"):
            profiler.profile_journey_graph(bad_top)

        bad_pin = _clean_multi_surface_journey()
        bad_pin["nodes"][1]["contract_seam"]["edition_pin"] = {
            "origin_instance": "repo-code-review-workflows",
            "record_id": "rec-1",
            "revision": 1,
            "sha256": "not-hex",
            "body_sha256": "b" * 64,
        }
        with self.assertRaisesRegex(ValueError, "sha256"):
            profiler.profile_journey_graph(bad_pin)

    def test_zero_probability_edge_matches_schema_and_remains_untraversable(self) -> None:
        schema = json.loads(SCHEMA_PATH.read_bytes())
        dom = json.loads(DOMAIN_PATH.read_bytes())
        prob_schema = schema["properties"]["edges"]["items"]["properties"]["probability"]
        self.assertEqual(prob_schema["minimum"], 0)
        self.assertEqual(prob_schema["maximum"], 1)
        self.assertNotIn("exclusiveMinimum", prob_schema)
        self.assertEqual(
            dom["schemas"]["products-journey-graph"]["properties"]["edges"]["items"]["properties"]["probability"],
            prob_schema,
        )

        doc = _clean_multi_surface_journey()
        doc["nodes"].append(
            {
                "id": "n-unwired-free",
                "kind": "terminal",
                "surface": "web",
                "daily_frequency": 0.0,
                "cognitive_decisions": 0,
                "clicks_or_switches": 0,
                "wait_ms": 0,
                "recovery_loop_cost": 0.0,
            }
        )
        doc["terminal_nodes"].append("n-unwired-free")
        doc["edges"].append(
            {
                "source": "n-web-start",
                "target": "n-unwired-free",
                "kind": "branch",
                "probability": 0,
            }
        )

        report = profiler.profile_journey_graph(doc)
        self.assertEqual(
            report["end_to_end_path"],
            ["n-web-start", "n-cli-run", "n-dash-check", "n-ide-edit", "n-pr-merged"],
        )
        unreachable = [a for a in report["anomalies"] if a["code"] == "unreachable-terminal"]
        self.assertEqual([a["node_id"] for a in unreachable], ["n-unwired-free"])

        for bad_prob in (-0.01, 1.01):
            bad = _clean_multi_surface_journey()
            bad["edges"][0]["probability"] = bad_prob
            with self.assertRaisesRegex(ValueError, r"edge probability must be in \[0, 1\]"):
                profiler.profile_journey_graph(bad)

    def test_zero_prob_gated_subgraph_and_unreachable_goal_emit_signals(self) -> None:
        doc = _clean_multi_surface_journey()
        doc["nodes"].append(
            {
                "id": "n-gated",
                "kind": "error",
                "surface": "web",
                "daily_frequency": 50.0,
                "cognitive_decisions": 1,
                "clicks_or_switches": 1,
                "wait_ms": 0,
                "recovery_loop_cost": 0.0,
                "contract_seam": {"domain": "code", "target": "gated/seam", "verified": False},
            }
        )
        doc["edges"].append({"source": "n-web-start", "target": "n-gated", "kind": "branch", "probability": 0.0})
        rep = profiler.profile_journey_graph(doc)
        codes_by_node = {(a["code"], a.get("node_id")) for a in rep["anomalies"]}
        self.assertIn(("zero-probability-gated-subgraph", "n-gated"), codes_by_node)
        self.assertIn(("unverified-product-code-seam", "n-gated"), codes_by_node)
        self.assertTrue(rep["compass_rejoin_required"])

        # Goal reachable only via an error edge must emit unreachable-objective-terminal.
        err_only = _clean_multi_surface_journey()
        err_only["edges"] = [
            {"source": "n-web-start", "target": "n-pr-merged", "kind": "error", "probability": 1.0, "hop_overhead": 1.0}
        ]
        rep_err = profiler.profile_journey_graph(err_only)
        self.assertIsNone(rep_err["end_to_end_cost"])
        self.assertIn("unreachable-objective-terminal", {a["code"] for a in rep_err["anomalies"]})

    def test_schema_closure_nonfinite_cost_and_cli_overflow_exit_2(self) -> None:
        # Unknown node key, invalid triad mechanism, non-string model_floor, string bool, null optionals.
        bad_node = _clean_multi_surface_journey()
        bad_node["nodes"][0]["extra_key"] = 1
        with self.assertRaises(ValueError):
            profiler.profile_journey_graph(bad_node)

        bad_mech = _clean_multi_surface_journey()
        bad_mech["triad_contract"]["mechanism"] = "anything-goes"
        with self.assertRaises(ValueError):
            profiler.profile_journey_graph(bad_mech)

        bad_floor = _clean_multi_surface_journey()
        bad_floor["triad_contract"]["model_floor"] = 123
        with self.assertRaises(ValueError):
            profiler.profile_journey_graph(bad_floor)

        bad_bool = _clean_multi_surface_journey()
        bad_bool["nodes"][0]["ceiling_violation"] = "false"
        with self.assertRaises(ValueError):
            profiler.profile_journey_graph(bad_bool)

        bad_null = _clean_multi_surface_journey()
        bad_null["distribution_envelope"] = None
        with self.assertRaises(ValueError):
            profiler.profile_journey_graph(bad_null)

        # Overflowing daily_frequency * unit_cost must refuse instead of emitting Infinity.
        inf_doc = _clean_multi_surface_journey()
        inf_doc["nodes"][0]["daily_frequency"] = 1e308
        inf_doc["nodes"][0]["clicks_or_switches"] = 10
        with self.assertRaises(ValueError):
            profiler.profile_journey_graph(inf_doc)

        # OverflowError and ImportError from profiling must exit 2 with an error line, no traceback.
        from unittest import mock

        comb_doc = _clean_multi_surface_journey()
        comb_doc["nodes"][0]["trajectory"] = {
            "growth_class": "combinatorial",
            "n0": 1,
            "branch_b": 10,
            "d0": 400,
        }
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "comb.json"
            p.write_text(json.dumps(comb_doc), encoding="utf-8")
            with mock.patch.object(profiler, "profile_journey_graph", side_effect=OverflowError("Result too large")):
                rc = profiler.main(["profile", "--journey", str(p)])
                self.assertEqual(rc, 2)
            with mock.patch.object(profiler, "profile_journey_graph", side_effect=ImportError("missing sdk")):
                rc = profiler.main(["profile", "--journey", str(p)])
                self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
