"""Unit, regression, binding, and hygiene tests for Products U1 & U4 Tier-0 sensors."""

from __future__ import annotations

import ast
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
import products_ux_surface_sensors as sensors

SENSOR_SCRIPT = DOMAIN_ROOT / "products_ux_surface_sensors.py"
CREATE_FLAGS = (
    getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0
)


class ProductsUxSurfaceSensorsTests(unittest.TestCase):
    def test_u1a_clipboard_promise_positive_and_negative(self) -> None:
        bad = (
            "function copyCmd(cmd: string) {\n"
            "  navigator.clipboard.writeText(cmd).then(() => setCopied(true));\n"
            "}\n"
        )
        hits = sensors.detect_u1(bad, "src/CopyBox.tsx")
        self.assertEqual([h["sub"] for h in hits], ["U1a_unhandled_clipboard_promise"])

        good_catch = (
            "function copyCmd(cmd: string) {\n"
            "  navigator.clipboard.writeText(cmd).then(() => setCopied(true)).catch(() => setErr(true));\n"
            "}\n"
        )
        self.assertEqual(sensors.detect_u1(good_catch, "src/CopyBox.tsx"), [])

        good_two_arg = (
            "navigator.clipboard.writeText(cmd).then(() => setCopied(true), () => setErr(true));\n"
        )
        self.assertEqual(sensors.detect_u1(good_two_arg, "src/CopyBox.tsx"), [])

    def test_u1b_silent_catch_flags_poll_and_excludes_logout_redirect(self) -> None:
        bad_poll = (
            "const pollStatus = async () => {\n"
            "  const res = await api.setup.status().catch(() => undefined);\n"
            "  if (res) setReady(true);\n"
            "};\n"
        )
        hits = sensors.detect_u1(bad_poll, "src/Onboarding.tsx")
        self.assertEqual([h["sub"] for h in hits], ["U1b_silent_promise_catch_swallow"])

        # Precision exclusion: best-effort logout followed by navigation redirect
        benign_logout = (
            "async function handleSignOut() {\n"
            "  await api.auth.logout().catch(() => undefined);\n"
            "  router.replace('/login');\n"
            "}\n"
        )
        self.assertEqual(sensors.detect_u1(benign_logout, "src/AccountMenu.tsx"), [])

        # Non-TSX utility file is not flagged by U1b
        self.assertEqual(sensors.detect_u1(bad_poll, "src/client.ts"), [])

    def test_u1c_uncancelled_effect_positive_and_abort_negative(self) -> None:
        bad_eff = (
            "useEffect(() => {\n"
            "  let isCurrent = true;\n"
            "  fetch('/api/stats').then((r) => r.json()).then((d) => { if (isCurrent) setData(d); });\n"
            "  return () => { isCurrent = false; };\n"
            "}, [orgId]);\n"
        )
        hits = sensors.detect_u1(bad_eff, "src/Stats.tsx")
        self.assertEqual(
            [h["sub"] for h in hits],
            ["U1c_effect_bool_guard_without_abort_controller"],
        )

        good_eff = (
            "useEffect(() => {\n"
            "  let isCurrent = true;\n"
            "  const ac = new AbortController();\n"
            "  fetch('/api/stats', { signal: ac.signal }).then(() => { if (isCurrent) setOk(true); });\n"
            "  return () => { isCurrent = false; ac.abort(); };\n"
            "}, [orgId]);\n"
        )
        self.assertEqual(sensors.detect_u1(good_eff, "src/Stats.tsx"), [])

    def test_u4_file_checks_rule_bloat_placeholder_and_skeleton(self) -> None:
        bloated_mdc = "---\ndescription: Global\nalwaysApply: true\n---\n" + ("guidance text line\n" * 80)
        hits_mdc = sensors.detect_u4_file(bloated_mdc, "rules/global.mdc")
        self.assertEqual([h["sub"] for h in hits_mdc], ["U4a_always_apply_rule_bloat"])

        small_mdc = "---\nalwaysApply: true\n---\nShort rule.\n"
        self.assertEqual(sensors.detect_u4_file(small_mdc, "rules/small.mdc"), [])

        bad_mcp = '{"mcpServers":{"srv":{"headers":{"X-API-Key":"YOUR_API_KEY"}}}}\n'
        hits_mcp = sensors.detect_u4_file(bad_mcp, ".mcp.json")
        self.assertEqual(
            [h["sub"] for h in hits_mcp],
            ["U4c_hardcoded_placeholder_api_key_in_mcp_json"],
        )

        good_mcp = '{"mcpServers":{"srv":{"headers":{"X-API-Key":"${SERVICE_API_KEY}"}}}}\n'
        self.assertEqual(sensors.detect_u4_file(good_mcp, ".mcp.json"), [])

        bad_doc = "Hero copy\nSkeleton group placeholder\nFooter\n"
        hits_doc = sensors.detect_u4_file(bad_doc, "public/landing.html")
        self.assertEqual([h["sub"] for h in hits_doc], ["U4d_template_skeleton_copy_leak"])

    def test_u4_cross_file_enum_drift_overclaim_and_origin_sprawl(self) -> None:
        base_items = [f"- `metric_alpha_{i}`: desc" for i in range(12)]
        files = {
            "README.md": "Supports 20+ metrics:\n" + "\n".join(base_items) + "\nSee https://alpha-example.io/start\n",
            "SKILL.md": "\n".join(base_items[:10]) + "\nSee https://beta-example.dev/start and https://github.com/org/repo\n",
        }
        hits = sensors.detect_u4_package_cross_file(files)
        subs = sorted(h["sub"] for h in hits)
        self.assertEqual(
            subs,
            [
                "U4b_cross_surface_enum_count_drift",
                "U4b_overclaimed_metric_count",
                "U4c_split_brand_origin_sprawl",
            ],
        )

        # Clean aligned docs + external vendor links only
        clean_files = {
            "README.md": "Supports 12+ metrics:\n" + "\n".join(base_items) + "\nhttps://alpha-example.io/start\nhttps://github.com/a/b/docs\n",
            "SKILL.md": "\n".join(base_items) + "\nhttps://alpha-example.io/start\nhttps://npmjs.com/docs\n",
        }
        self.assertEqual(sensors.detect_u4_package_cross_file(clean_files), [])

    def test_binding_integration_and_cli_determinism(self) -> None:
        doc = {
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
                    "calibration_receipt_sha": "c" * 64,
                },
            },
            "channels": [
                *binding.BUILTIN_TIER0_UX_SURFACE_SENSORS,
                {
                    "sensor_id": "c_fidelity_open_residual",
                    "tier": "tier1_transducer",
                    "q_levels": 4,
                    "open_residual": True,
                    "covered_surfaces": [],
                },
            ],
        }
        res = binding.validate_sensor_binding(doc)
        self.assertTrue(res["valid"])
        self.assertEqual(res["tier0_count"], 2)

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "src" / "Copy.tsx").write_text(
                "navigator.clipboard.writeText('x').then(() => ok());\n",
                encoding="utf-8",
            )
            (root / ".mcp.json").write_text(
                '{"headers":{"Authorization":"YOUR_TOKEN"}}\n',
                encoding="utf-8",
            )
            r1 = sensors.scan_products_ux_surfaces(root)
            r2 = sensors.scan_products_ux_surfaces(root)
            self.assertFalse(r1["passed"])
            self.assertEqual(r1["total_hits"], 2)
            self.assertEqual(r1["content_sha256"], r2["content_sha256"])

            proc = subprocess.run(
                [sys.executable, "-B", str(SENSOR_SCRIPT), "scan", "--root", str(root)],
                capture_output=True,
                text=True,
                check=False,
                creationflags=CREATE_FLAGS,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(proc.stdout)["content_sha256"], r1["content_sha256"])

    def test_pure_stdlib_and_zero_suppressions(self) -> None:
        src = SENSOR_SCRIPT.read_text(encoding="utf-8")
        self.assertNotIn("type: ignore", src)
        self.assertNotIn("noqa", src)
        tree = ast.parse(src, filename=SENSOR_SCRIPT.name)
        allowed = {
            "__future__",
            "argparse",
            "collections",
            "hashlib",
            "json",
            "os",
            "pathlib",
            "products_sensor_discovery_binding",
            "re",
            "sys",
            "typing",
        }
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertIn(alias.name.split(".")[0], allowed)
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.assertIn(node.module.split(".")[0], allowed)


if __name__ == "__main__":
    unittest.main()
