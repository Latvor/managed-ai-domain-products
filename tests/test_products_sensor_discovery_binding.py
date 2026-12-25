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
if not DOMAIN_PATH.is_file():  # the standalone edition keeps the full domain descriptor as an inert reference copy
    DOMAIN_PATH = DOMAIN_ROOT / "reference" / "full-domain" / "domain.reference.json"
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
            "model_floor": "observer-a",
            "mechanism": "direct",
            "products_max_batch_size": 10,
            "code_max_batch_size": 5,
            "scout": {
                "scout_tier": "observer",
                "model_id": "observer-a",
                "effort": "standard",
                "calibration_receipt_sha": "a" * 64,
            },
        },
        "channels": [
            {
                "sensor_id": "ch_brand_anchor",
                "tier": "deterministic",
                "covered_surfaces": ["home", "demo", "plans"],
            },
            {
                "sensor_id": "ch_claim_access_billing",
                "tier": "observational",
                "covered_surfaces": ["home", "plans"],
            },
            {
                "sensor_id": "ch_cta_action_clarity",
                "tier": "observational",
                "covered_surfaces": ["home", "demo", "auth"],
            },
            {
                "sensor_id": "c_fidelity_open_residual",
                "tier": "observational",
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

    def test_validates_neutral_framing_without_model_or_tier_bans(
        self,
    ) -> None:
        valid = _valid_binding()
        res = binding.validate_sensor_binding(valid)
        self.assertTrue(res["valid"])
        self.assertEqual(res["channel_tiers"], {"deterministic": 1, "observational": 3})
        self.assertEqual(res["channel_count"], 4)

        # Accepts arbitrary model IDs and custom channel tier names without blacklists
        custom = copy.deepcopy(valid)
        custom["transducer_policy"]["model_floor"] = "lightweight-observer"
        custom["transducer_policy"]["scout"]["model_id"] = "lightweight-observer"
        custom["channels"][1]["tier"] = "custom_observer_tier"
        custom_res = binding.validate_sensor_binding(custom)
        self.assertTrue(custom_res["valid"])
        self.assertEqual(custom_res["channel_tiers"]["custom_observer_tier"], 1)

        # Structural framing invariants still hold: No-Middle-Truncation, chunk ceiling, duplicate IDs
        bad_trunc = copy.deepcopy(valid)
        bad_trunc["chunking"]["no_middle_truncation"] = False
        with self.assertRaisesRegex(ValueError, "No-Middle-Truncation"):
            binding.validate_sensor_binding(bad_trunc)

        bad_chunk_sz = copy.deepcopy(valid)
        bad_chunk_sz["chunking"]["max_chunk_bytes"] = 24576
        with self.assertRaisesRegex(ValueError, "max_chunk_bytes"):
            binding.validate_sensor_binding(bad_chunk_sz)

        dup_chan = copy.deepcopy(valid)
        dup_chan["channels"][1]["sensor_id"] = "ch_brand_anchor"
        with self.assertRaisesRegex(ValueError, "duplicate channel"):
            binding.validate_sensor_binding(dup_chan)

        # CLI strict JSON validation exits cleanly with code 2 (no traceback)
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

    def test_domain_sdk_sensor_binding_conversion(self) -> None:
        sdk_doc = binding.to_domain_sdk_sensor_binding(_valid_binding())
        self.assertEqual(sdk_doc["schema"], "domain-sdk-sensor-binding/1")
        self.assertEqual(sdk_doc["domain_id"], "products")
        self.assertEqual(sdk_doc["transducer_policy"]["scout"]["model_id"], "observer-a")
        self.assertEqual(sdk_doc["transducer_policy"]["scout"]["effort"], "standard")

        alt = _valid_binding()
        alt["transducer_policy"]["model_floor"] = "observer-b"
        alt["transducer_policy"]["scout"] = {
            "scout_tier": "custom",
            "model_id": "observer-b",
            "effort": "medium",
            "calibration_receipt_sha": "b" * 64,
        }
        alt_sdk = binding.to_domain_sdk_sensor_binding(alt)
        self.assertEqual(alt_sdk["transducer_policy"]["scout"]["model_id"], "observer-b")
        self.assertEqual(alt_sdk["transducer_policy"]["scout"]["effort"], "medium")

        doc = _valid_binding()
        engine = doc["profiling_engine"]
        for operations in (engine["operations"], []):
            with self.subTest(operations=operations):
                engine["operations"] = operations.copy()
                projected = binding.to_domain_sdk_sensor_binding(doc)
                engine["operations"].append(" ")
                self.assertEqual(projected["profiling_engine"]["operations"], operations)

        del engine["operations"]
        projected = binding.to_domain_sdk_sensor_binding(doc)
        self.assertNotIn("operations", projected["profiling_engine"])

    def test_check_products_catalogue_rejects_path_escape_and_rebound_required_ids(self) -> None:
        with TemporaryDirectory() as td:
            outer = Path(td)
            secret = outer / "other-tenant-secret.md"
            secret.write_bytes(b"secret tenant data\n")
            secret_sha = hashlib.sha256(secret.read_bytes()).hexdigest()
            pkg = outer / "pkg"
            pkg.mkdir()
            (pkg / "README.md").write_bytes(b"ok\n")
            ok_sha = hashlib.sha256(b"ok\n").hexdigest()

            for bad_path in ("../other-tenant-secret.md", str(secret.resolve())):
                cat_doc = {
                    "format": "managed-ai-source-catalogue/1",
                    "id": "products-catalogue",
                    "version": "1.0.0",
                    "sources": [
                        {
                            "id": sid,
                            "path": bad_path,
                            "bytes": len(secret.read_bytes()),
                            "sha256": secret_sha,
                        }
                        for sid in binding.REQUIRED_CATALOGUE_IDS
                    ],
                }
                cat_path = pkg / "catalogue.json"
                cat_path.write_text(json.dumps(cat_doc), encoding="utf-8")
                with self.assertRaises(ValueError):
                    binding.check_products_catalogue(cat_path)

            # A relative path inside pkg that does not match the required source's expected relative path.
            rebound_doc = {
                "format": "managed-ai-source-catalogue/1",
                "id": "products-catalogue",
                "version": "1.0.0",
                "sources": [
                    {
                        "id": sid,
                        "path": "README.md",
                        "bytes": 3,
                        "sha256": ok_sha,
                    }
                    for sid in binding.REQUIRED_CATALOGUE_IDS
                ],
            }
            cat_path = pkg / "catalogue.json"
            cat_path.write_text(json.dumps(rebound_doc), encoding="utf-8")
            with self.assertRaises(ValueError):
                binding.check_products_catalogue(cat_path)

    def test_pure_stdlib_zero_suppressions_and_no_external_judge_subprocess(self) -> None:
        allowed_stdlib = {
            "__future__",
            "argparse",
            "collections",
            "hashlib",
            "json",
            "pathlib",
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

    def test_validator_aligns_with_schema_on_q_levels_open_residual_and_closed_properties(
        self,
    ) -> None:
        valid = _valid_binding()
        valid["channels"][0]["q_levels"] = 4
        valid["transducer_policy"]["max_dimensions_per_prompt"] = 6
        res = binding.validate_sensor_binding(valid)
        self.assertTrue(res["valid"])
        sdk_doc = binding.to_domain_sdk_sensor_binding(valid)
        self.assertEqual(sdk_doc["channels"][0]["q_levels"], 4)

        def reject(doc: dict, field: str) -> None:
            for check in (binding.validate_sensor_binding, binding.to_domain_sdk_sensor_binding):
                with self.subTest(check=check.__name__), self.assertRaisesRegex(ValueError, field):
                    check(doc)

        schema = json.loads(SCHEMA_DOC.read_bytes())["properties"]
        batch_schema = schema["transducer_policy"]["properties"]
        for field, limit in (("products_max_batch_size", 10), ("code_max_batch_size", 5)):
            self.assertEqual(batch_schema[field]["maximum"], limit)
            for value in (limit + 1, 0, -1, None, True, 1.5, "2"):
                doc = copy.deepcopy(valid)
                doc["transducer_policy"][field] = value
                with self.subTest(field=field, value=value):
                    reject(doc, field)

        for policy, expected in (({}, 10), ({"products_max_batch_size": 1, "code_max_batch_size": 1}, 1)):
            doc = copy.deepcopy(valid)
            doc["transducer_policy"] = policy
            projected = binding.to_domain_sdk_sensor_binding(doc)
            self.assertEqual(
                projected["transducer_policy"]["batch_policy"],
                {"default_size": expected, "limit": expected},
            )

        bounded, other_tiers = schema["channels"]["items"]["anyOf"]
        self.assertEqual(bounded["properties"]["q_levels"]["maximum"], 4)
        unbounded_tier = other_tiers["properties"]["tier"]["pattern"]
        for tier in ("observational", "semantic", "tier1", "tier1_semantic", " tier1_transducer "):
            with self.subTest(tier=tier):
                self.assertNotRegex(tier, unbounded_tier)
                doc = copy.deepcopy(valid)
                doc["channels"][1].update(tier=tier, q_levels=4)
                self.assertEqual(binding.to_domain_sdk_sensor_binding(doc)["channels"][1]["q_levels"], 4)
                doc["channels"][1]["q_levels"] = 5
                reject(doc, "q_levels")

        for tier in ("deterministic", "custom_observer_tier"):
            doc = copy.deepcopy(valid)
            self.assertRegex(tier, unbounded_tier)
            doc["channels"][0].update(tier=tier, q_levels=5)
            self.assertEqual(binding.to_domain_sdk_sensor_binding(doc)["channels"][0]["q_levels"], 5)

        for bad_q in ("four", 0, -1, True, 2.5, None):
            doc = copy.deepcopy(valid)
            doc["channels"][0]["q_levels"] = bad_q
            with self.subTest(q_levels=bad_q):
                reject(doc, "q_levels")

        for bad_open in ("yes", 1, None):
            doc = copy.deepcopy(valid)
            doc["channels"][0]["open_residual"] = bad_open
            with self.subTest(open_residual=bad_open), self.assertRaises(ValueError):
                binding.validate_sensor_binding(doc)

        bad_dims = copy.deepcopy(valid)
        bad_dims["transducer_policy"]["max_dimensions_per_prompt"] = True
        with self.assertRaises(ValueError):
            binding.validate_sensor_binding(bad_dims)

        extra_top = copy.deepcopy(valid)
        extra_top["unexpected_key"] = 1
        with self.assertRaises(ValueError):
            binding.validate_sensor_binding(extra_top)

        extra_ch = copy.deepcopy(valid)
        extra_ch["channels"][0]["unexpected_field"] = True
        with self.assertRaises(ValueError):
            binding.validate_sensor_binding(extra_ch)


if __name__ == "__main__":
    unittest.main()
