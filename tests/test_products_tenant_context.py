import copy
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from coord_ecosystem import materialize_domain_store
from managed_ai_information.store.system import System
from oulipoly_tenant import OULIPOLY, records

from products_observer import install_workflows
from products_tenant_context import (
    KINDS,
    TenantContextError,
    discover_tenant_context,
    domain_record,
)

PACKAGE = Path(__file__).resolve().parents[1]
DIGEST = "0" * 64
# A second, invented tenant: its own product, mark geometry, retired name, providers and platform.
TALLY_MARK = "M8 8 L56 8 L56 56 L8 56 Z"
TALLY_BAR = "M16 20 L48 20 L48 26 L16 26 Z"


def record(ident, kind, content, **extra):
    return {"id": ident, "kind": kind, "active": True, "relations": [], "content": {"format": f"{kind}/1", **content}, **extra}


def product(product_id, name, status="living", *, mark=None, providers=(), evidence=True):
    proof = [{"scope": "acme-site", "occurrence": "capture-1", "sha256": DIGEST}] if evidence and status == "living" else []
    return record(f"product-{product_id}", "products-living-product", {
        "product_id": product_id, "display_name": name, "aliases": [], "status": status, "mark_id": mark,
        "enabled_providers": list(providers), "evidence": proof,
    })


def acme_records():
    return [
        product("tally", "Tallyhouse", mark="tally-box", providers=("Google",)),
        product("ledgerly", "Ledgerly", "retired"),
        record("mark-tally", "products-brand-mark", {
            "mark_id": "tally-box", "status": "living", "names": ["Tally box"], "paths": [TALLY_MARK, TALLY_BAR],
            "path_sha256": [], "element_ids": [],
        }),
        record("auth-acme", "products-auth-profile", {
            "profile_id": "acme-auth", "identity_platforms": [{"name": "Gatekeep", "chrome_patterns": ["gk-"]}],
            "provider_slugs": ["google", "github"],
        }),
    ]


ACME = discover_tenant_context(acme_records())



class DiscoveryTest(unittest.TestCase):
    def test_oulipoly_context_is_discovered_from_its_mounted_records(self):
        living = [p.product_id for p in OULIPOLY.products if p.living]
        self.assertEqual(living, ["latvor", "oulipoly"])
        self.assertEqual(len(OULIPOLY.retired_names), 7)
        self.assertEqual(OULIPOLY.product("latvor").enabled_providers, ("GitHub",))
        self.assertEqual(OULIPOLY.canvas.route, "/atlas/")
        self.assertIn("decision-positioning-pillars", OULIPOLY.sources)
        self.assertEqual(len(OULIPOLY.pillars), 2)

    def test_inactive_and_unrelated_records_are_skipped(self):
        retired = copy.deepcopy(acme_records())
        retired[0]["active"] = False
        context = discover_tenant_context([*retired, record("note", "cw-task", {"title": "x"})])
        self.assertEqual([p.product_id for p in context.products], ["ledgerly"])

    def test_a_typed_record_inside_a_decision_is_read(self):
        inner = acme_records()[0]
        wrapped = {"id": "d", "kind": "cw-decision", "active": True, "content": {"provenance": {"domain_record": inner}}}
        self.assertEqual(domain_record(wrapped)["kind"], "products-living-product")
        self.assertIsNone(domain_record({"kind": "cw-decision", "content": {"provenance": {"domain_record": {"kind": "x"}}}}))

    def test_incoherent_records_are_refused_with_a_typed_reason(self):
        bad_regex = record("r", "products-copy-rule", {"rule_id": "r", "use": "internal-id", "phrases": [], "patterns": ["(unclosed"]})
        bad_use = record("u", "products-copy-rule", {"rule_id": "u", "use": "banned-words", "phrases": [["x"]], "patterns": []})
        canvas = next(r for r in records() if r["kind"] == "products-canvas-markup")
        cases = {
            "duplicate-fact": [*acme_records(), product("tally", "Tallyhouse", mark="tally-box")],
            "unproven-product": [product("tally", "Tallyhouse", evidence=False)],
            "unknown-mark": [product("tally", "Tallyhouse", mark="missing")],
            "invalid-fact": [bad_regex],
        }
        cases_more = {"invalid-fact": [bad_use], "duplicate-fact": [canvas, canvas]}
        for reason, rows in [*cases.items(), *cases_more.items()]:
            with self.subTest(reason=reason, rows=[r["id"] for r in rows]), self.assertRaises(TenantContextError) as caught:
                discover_tenant_context(rows)
            self.assertEqual(caught.exception.reason, reason)

    def test_a_record_in_another_format_is_refused(self):
        wrong = acme_records()[0]
        wrong["content"]["format"] = "products-living-product/2"
        with self.assertRaises(TenantContextError):
            discover_tenant_context([wrong])


class MountedSchemaTest(unittest.TestCase):
    """Every tenant record kind is a typed schema of the mounted Products domain."""

    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        store = Path(temp.name) / "products"
        expected = sha256((PACKAGE / "domain.json").read_bytes()).hexdigest()
        materialize_domain_store(PACKAGE, store, expected_domain_sha256=expected, verified_installer=install_workflows)
        cls.system = System(store)
        cls.addClassCleanup(cls.system.close)

    def test_fixture_records_validate_against_the_mounted_schemas(self):
        self.assertTrue(set(KINDS) <= set(self.system.domain_selection.schemas))
        typed = [domain_record(r) for r in [*records(), *acme_records()]]
        self.assertEqual({t["kind"] for t in typed}, set(KINDS))
        for row in typed:
            with self.subTest(record=row["id"]):
                self.system.domain_selection.validate_record({"kind": row["kind"], "content": row["content"]})

    def test_the_mounted_schema_refuses_an_unknown_status(self):
        row = acme_records()[0]
        row["content"]["status"] = "sunset"
        with self.assertRaises(ValueError):
            self.system.domain_selection.validate_record(row)


if __name__ == "__main__":
    unittest.main()
