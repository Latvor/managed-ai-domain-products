"""Acceptance tests for products_settings_copy_gate (AC-S9, AC-AT14, CK-G1..CK-G4)."""

from __future__ import annotations

import unittest

import products_settings_copy_gate as scg


def _sample_catalogue() -> dict:
    return {
        "format": "settings-registry/1",
        "authority": "cloud",
        "registry_edition": "sample-settings-contract-1",
        "entries": [
            {
                "key": "you.profile.display_name",
                "scope": "personal",
                "topic": "you.profile",
                "copy_ref": "settings.you.profile.display_name",
                "plain": "settings.you.profile.display_name.label",
                "explain": "settings.you.profile.display_name.consequence",
                "default": {
                    "value": "member",
                    "reason": "settings.you.profile.display_name.default_reason",
                },
                "default_reason_basis": "Keep the member's existing name",
                "goals": ["change my display name"],
            },
            {
                "key": "workspace.basics.kind",
                "scope": "workspace",
                "topic": "workspace.basics",
                "copy_ref": "settings.workspace.basics.kind",
                "plain": "settings.workspace.basics.kind.label",
                "explain": "settings.workspace.basics.kind.consequence",
                "default": {
                    "value": "code",
                    "reason": "settings.workspace.basics.kind.default_reason",
                },
                "default_reason_basis": "Keep explicit onboarding choice",
                "goals": ["set workspace kind"],
            },
        ],
    }


class SettingsCopyGateTests(unittest.TestCase):
    def test_ck_g1_and_ck_g2_deterministic_export_and_zero_unresolved(self) -> None:
        cat = _sample_catalogue()
        table = scg.build_baseline_copy_table(cat)
        m1, bytes1, sha1 = scg.export_settings_copy_manifest(cat, table)
        m2, bytes2, sha2 = scg.export_settings_copy_manifest(cat, table)

        # CK-G2: byte-identical across repeated exports
        self.assertEqual(bytes1, bytes2)
        self.assertEqual(sha1, sha2)
        self.assertEqual(m1["key_count"], 6)

        # CK-G1: 0 unresolved copy_ref
        smells = scg.settings_copy_manifest_smells(cat, m1, brand_token="Windrow")
        self.assertEqual(smells, ())

        # Removing one key triggers settings-copy-unresolved
        partial_table = dict(table)
        del partial_table["settings.workspace.basics.kind.consequence"]
        m_bad, _, _ = scg.export_settings_copy_manifest(cat, partial_table)
        bad_smells = scg.settings_copy_manifest_smells(cat, m_bad, brand_token="Windrow")
        self.assertEqual([s.code for s in bad_smells], ["settings-copy-unresolved"])

        # Tampering with digest triggers settings-copy-digest-mismatch
        tampered = dict(m1, items=[dict(it) for it in m1["items"]])
        tampered["items"][0]["digest"] = "0" * 64
        tamper_smells = scg.settings_copy_manifest_smells(cat, tampered)
        self.assertIn("settings-copy-digest-mismatch", [s.code for s in tamper_smells])

    def test_ck_g3_static_scan_flags_literals_and_passes_copy_ref_lookups(self) -> None:
        clean_component = """
        export function SettingsPanel({ copyRef }: Props) {
          return (
            <section>
              <h2>{copyRef("settings.you.profile.display_name.label")}</h2>
              <p>{copyRef("settings.you.profile.display_name.consequence")}</p>
              <input aria-label={copyRef("settings.you.profile.display_name.label")} />
            </section>
          );
        }
        """
        self.assertEqual(
            scg.settings_component_literal_smells({"apps/console/src/SettingsPanel.tsx": clean_component}),
            (),
        )

        leaky_component = """
        export function SettingsPanel() {
          return (
            <section>
              <h2>Display Name</h2>
              <input placeholder="Enter your name" />
            </section>
          );
        }
        """
        smells = scg.settings_component_literal_smells({"apps/console/src/SettingsPanel.tsx": leaky_component})
        self.assertEqual(len(smells), 2)
        self.assertTrue(all(s.code == "settings-component-literal-string" for s in smells))

    def test_ck_g4_rejects_brand_literals_lb5_terms_and_customer_origins(self) -> None:
        cat = _sample_catalogue()
        table = scg.build_baseline_copy_table(cat)
        table["settings.you.profile.display_name.label"] = "Windrow profile display name"
        table["settings.you.profile.display_name.consequence"] = "Billed on a per-user basis."
        table["settings.workspace.basics.kind.consequence"] = "Synced to https://acme.example.test/settings"
        table["settings.workspace.basics.kind.label"] = "Retired oldroom label"

        manifest, _, _ = scg.export_settings_copy_manifest(cat, table)
        smells = scg.settings_copy_manifest_smells(
            cat,
            manifest,
            brand_token="Windrow",
            retired_names=("oldroom",),
            forbidden_origins=("acme",),
        )
        codes = {s.code for s in smells}
        self.assertEqual(
            codes,
            {
                "settings-copy-brand-literal",
                "settings-copy-lb5-term",
                "settings-copy-origin-literal",
                "settings-copy-retired-name",
            },
        )

    def test_or_s9_a4_demand_payload_rejects_free_text(self) -> None:
        ok = {"category": "billing-export", "scope": "organization"}
        self.assertEqual(scg.demand_payload_smells(ok, allowed_categories=("billing-export",)), ())

        bad = {"category": "billing-export", "query": "please add custom csv export"}
        smells = scg.demand_payload_smells(bad)
        self.assertEqual([s.code for s in smells], ["settings-demand-free-text"])


if __name__ == "__main__":
    unittest.main()
