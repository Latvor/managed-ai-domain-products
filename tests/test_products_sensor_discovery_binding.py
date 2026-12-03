"""Contract tests for Products recursive sensor-discovery and orthogonal basis binding."""

from __future__ import annotations

import ast
import copy
import hashlib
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

import products_sensor_discovery_binding as binding

BINDING_SCRIPT = DOMAIN_ROOT / "products_sensor_discovery_binding.py"
CONTRACT_DOC = DOMAIN_ROOT / "practices" / "sensor-discovery-and-orthogonal-basis.md"
SCHEMA_DOC = DOMAIN_ROOT / "schemas" / "products-sensor-binding.json"
CATALOGUE_PATH = DOMAIN_ROOT / "catalogue.json"
DOMAIN_PATH = DOMAIN_ROOT / "domain.json"
CREATE_FLAGS = (
    getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0
)


def _valid_binding() -> dict:
    return {
        "format": "products-sensor-binding/1",
        "profiling_engine": {
            "command": "sensor-discovery",
            "registry_format": "sensor-registry/1",
            "operations": [
                "plan-delta",
                "nyquist-gate",
                "harvest-collisions",
                "register-sensor",
            ],
        },
        "chunking": {
            "no_middle_truncation": True,
            "max_chunk_bytes": 12288,
            "overlap_bytes": 1024,
        },
        "transducer_policy": {
            "model_floor": "gpt-6.2-sol",
            "mechanism": "A_direct_triad_with_repo_invariants",
            "max_dimensions_per_prompt": 6,
            "products_max_batch_size": 10,
            "code_max_batch_size": 5,
            "scout": {
                "scout_tier": "tier2_calibrated_scout",
                "model_id": "gpt-6.2-sol",
                "effort": "low",
                "calibration_receipt_sha": "a" * 64,
            },
        },
        "channels": [
            {
                "sensor_id": "ch_brand_anchor",
                "tier": "tier0_deterministic",
                "q_levels": 2,
                "covered_surfaces": ["home", "demo", "plans"],
            },
            {
                "sensor_id": "ch_claim_access_billing",
                "tier": "tier1_transducer",
                "q_levels": 4,
                "covered_surfaces": ["home", "plans"],
            },
            {
                "sensor_id": "ch_cta_action_clarity",
                "tier": "tier1_transducer",
                "q_levels": 4,
                "covered_surfaces": ["home", "demo", "auth"],
            },
            {
                "sensor_id": "c_fidelity_open_residual",
                "tier": "tier1_transducer",
                "q_levels": 4,
                "open_residual": True,
                "covered_surfaces": [],
            },
        ],
    }


class ProductsSensorDiscoveryBindingTests(unittest.TestCase):
    def test_catalogue_and_domain_manifest_parity(self) -> None:
        summary = binding.check_products_catalogue(CATALOGUE_PATH, DOMAIN_PATH)
        self.assertTrue(summary["valid"])
        self.assertGreaterEqual(summary["source_count"], 13)

        cat_raw = CATALOGUE_PATH.read_bytes()
        cat = json.loads(cat_raw)
        dom = json.loads(DOMAIN_PATH.read_bytes())
        self.assertEqual(dom["catalogue"]["sha256"], hashlib.sha256(cat_raw).hexdigest())
        self.assertEqual(
            dom["schemas"]["products-sensor-binding"],
            json.loads(SCHEMA_DOC.read_bytes()),
        )

        by_id = {row["id"]: row for row in cat["sources"]}
        for sid in (
            "products/README.md",
            "products/practices/sensor-discovery-and-orthogonal-basis.md",
            "products/schemas/products-sensor-binding.json",
        ):
            self.assertIn(sid, by_id)
            raw = (DOMAIN_ROOT / by_id[sid]["path"]).read_bytes()
            self.assertEqual(by_id[sid]["bytes"], len(raw))
            self.assertEqual(by_id[sid]["sha256"], hashlib.sha256(raw).hexdigest())

        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                str(BINDING_SCRIPT),
                "check-catalogue",
                "--catalogue",
                str(CATALOGUE_PATH),
                "--domain",
                str(DOMAIN_PATH),
            ],
            capture_output=True,
            text=True,
            check=False,
            creationflags=CREATE_FLAGS,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout), summary)

    def test_rejects_monolithic_checklists_flash_lite_truncation_nyquist_and_missing_residual(
        self,
    ) -> None:
        valid = _valid_binding()
        res = binding.validate_sensor_binding(valid)
        self.assertTrue(res["valid"])
        self.assertEqual((res["tier0_count"], res["tier1_count"]), (1, 3))
        self.assertTrue(res["has_open_residual"])

        # 1. Collinearity-blind monolithic checklists refused
        bad_mono = copy.deepcopy(valid)
        bad_mono["transducer_policy"]["max_dimensions_per_prompt"] = 30
        with self.assertRaisesRegex(ValueError, "monolithic checklist"):
            binding.validate_sensor_binding(bad_mono)

        bad_bundle = copy.deepcopy(valid)
        bad_bundle["channels"][1]["covered_surfaces"] = [f"s{i}" for i in range(12)]
        with self.assertRaisesRegex(ValueError, "too many surfaces"):
            binding.validate_sensor_binding(bad_bundle)

        # 2. Solo flash_lite model floor refused
        for bad_model_name in ("flash_lite", "flash-lite", "gemini-2.5-flash-lite"):
            bad_model = copy.deepcopy(valid)
            bad_model["transducer_policy"]["model_floor"] = bad_model_name
            with self.assertRaisesRegex(ValueError, "prohibited solo model_floor"):
                binding.validate_sensor_binding(bad_model)

        # 3. Non-Mechanism-A refused
        bad_mech = copy.deepcopy(valid)
        bad_mech["transducer_policy"]["mechanism"] = "B_summary_only"
        with self.assertRaisesRegex(ValueError, "Mechanism A"):
            binding.validate_sensor_binding(bad_mech)

        # 4. Over-Nyquist q > 4 refused
        bad_q = copy.deepcopy(valid)
        bad_q["channels"][1]["q_levels"] = 5
        with self.assertRaisesRegex(ValueError, "Nyquist ceiling"):
            binding.validate_sensor_binding(bad_q)

        # 5. No-Middle-Truncation / oversized chunk (>12 KB) refused
        bad_trunc = copy.deepcopy(valid)
        bad_trunc["chunking"]["no_middle_truncation"] = False
        with self.assertRaisesRegex(ValueError, "No-Middle-Truncation"):
            binding.validate_sensor_binding(bad_trunc)

        bad_chunk_sz = copy.deepcopy(valid)
        bad_chunk_sz["chunking"]["max_chunk_bytes"] = 24576
        with self.assertRaisesRegex(ValueError, "max_chunk_bytes"):
            binding.validate_sensor_binding(bad_chunk_sz)

        # 6. Missing C_fidelity open_residual channel refused
        bad_no_res = copy.deepcopy(valid)
        bad_no_res["channels"][3]["open_residual"] = False
        with self.assertRaisesRegex(ValueError, "open_residual"):
            binding.validate_sensor_binding(bad_no_res)

        # 7. Missing required profiling.py operation refused
        bad_ops = copy.deepcopy(valid)
        bad_ops["profiling_engine"]["operations"] = ["plan-delta", "nyquist-gate"]
        with self.assertRaisesRegex(ValueError, "missing required"):
            binding.validate_sensor_binding(bad_ops)

        # 8. CLI strict JSON validation exits cleanly with code 2 (no traceback)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            good_p = root / "good.json"
            good_p.write_text(json.dumps(valid), encoding="utf-8")
            p_ok = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(BINDING_SCRIPT),
                    "validate",
                    "--binding",
                    str(good_p),
                ],
                capture_output=True,
                text=True,
                check=False,
                creationflags=CREATE_FLAGS,
            )
            self.assertEqual(p_ok.returncode, 0, p_ok.stderr)

            dup_p = root / "dup.json"
            dup_p.write_text('{"format": "a", "format": "b"}\n', encoding="utf-8")
            p_bad = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(BINDING_SCRIPT),
                    "validate",
                    "--binding",
                    str(dup_p),
                ],
                capture_output=True,
                text=True,
                check=False,
                creationflags=CREATE_FLAGS,
            )
            self.assertEqual(p_bad.returncode, 2)
            self.assertNotIn("Traceback (most recent call last)", p_bad.stderr + p_bad.stdout)

    def test_corollary_8_1_nyquist_lifecycle_classifier(self) -> None:
        self.assertEqual(
            binding.classify_nyquist_disposition(0.0, 1.0, 0.2), "compile_to_tier0"
        )
        self.assertEqual(
            binding.classify_nyquist_disposition(0.0745, 0.9444, 0.59), "retain_q4"
        )
        self.assertEqual(
            binding.classify_nyquist_disposition(0.1667, 0.5902, 0.40), "cap_q3_or_split"
        )
        self.assertEqual(
            binding.classify_nyquist_disposition(0.2981, 0.0, 0.30),
            "prune_noisy_collinear",
        )
        self.assertEqual(
            binding.classify_nyquist_disposition(0.09, 0.85, 0.89),
            "prune_noisy_collinear",
        )

    def test_profiling_sensor_discovery_self_check_alignment(self) -> None:
        cli = binding.locate_profiling_cli(DOMAIN_ROOT)
        if cli is None:
            self.skipTest("sibling profiling/trunk/profiling.py not present")

        chk = binding.run_profiling_sensor_discovery("self-check", profiling_cli=cli)
        self.assertEqual(chk["format"], "sensor-discovery-self-check/1")
        self.assertTrue(chk["all_passed"])

    def test_domain_sdk_sensor_binding_and_validate_domain_alignment(self) -> None:
        sdk_doc = binding.to_domain_sdk_sensor_binding(_valid_binding())
        self.assertEqual(sdk_doc["schema"], "domain-sdk-sensor-binding/1")
        self.assertEqual(sdk_doc["domain_id"], "products")
        self.assertEqual(sdk_doc["transducer_policy"]["scout"]["model_id"], "gpt-6.2-sol")
        self.assertEqual(sdk_doc["transducer_policy"]["scout"]["effort"], "low")

        # Also verify terra (medium) calibrated scout projection
        terra = _valid_binding()
        terra["transducer_policy"]["model_floor"] = "terra"
        terra["transducer_policy"]["scout"] = {
            "scout_tier": "tier2_calibrated_scout",
            "model_id": "terra",
            "effort": "medium",
            "calibration_receipt_sha": "b" * 64,
        }
        terra_sdk = binding.to_domain_sdk_sensor_binding(terra)
        self.assertEqual(terra_sdk["transducer_policy"]["scout"]["model_id"], "terra")
        self.assertEqual(terra_sdk["transducer_policy"]["scout"]["effort"], "medium")

        sdk_src = next(
            (
                anc / "managed-ai-domain-sdk" / "trunk" / "src"
                for anc in DOMAIN_ROOT.resolve().parents[:4]
                if (anc / "managed-ai-domain-sdk" / "trunk" / "src" / "managed_ai_domain_sdk").is_dir()
            ),
            None,
        )
        if sdk_src is None:
            self.skipTest("sibling managed-ai-domain-sdk not present")

        if str(sdk_src) not in sys.path:
            sys.path.insert(0, str(sdk_src))
        from managed_ai_domain_sdk.manifest import validate_domain_manifest
        from managed_ai_domain_sdk.sensor_binding import (
            validate_sensor_binding as sdk_validate_sensor_binding,
        )

        sdk_res = sdk_validate_sensor_binding(sdk_doc)
        self.assertTrue(sdk_res["valid"])
        terra_res = sdk_validate_sensor_binding(terra_sdk)
        self.assertTrue(terra_res["valid"])
        audit = validate_domain_manifest(DOMAIN_ROOT)
        self.assertTrue(audit["passed"], audit.get("errors"))
        self.assertEqual(audit["errors"], [])

    def test_pure_stdlib_zero_suppressions_and_create_no_window(self) -> None:
        allowed_stdlib = {
            "__future__",
            "argparse",
            "collections",
            "hashlib",
            "json",
            "math",
            "os",
            "pathlib",
            "subprocess",
            "sys",
            "typing",
        }
        src = BINDING_SCRIPT.read_text(encoding="utf-8")
        self.assertNotIn("type: ignore", src)
        self.assertNotIn("noqa", src)
        tree = ast.parse(src, filename=BINDING_SCRIPT.name)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertIn(alias.name.split(".")[0], allowed_stdlib)
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.assertIn(node.module.split(".")[0], allowed_stdlib)
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "subprocess"
            ):
                self.assertIn("creationflags", {kw.arg for kw in node.keywords})


if __name__ == "__main__":
    unittest.main()
