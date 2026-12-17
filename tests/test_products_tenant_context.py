import copy
import re
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from coord_ecosystem import materialize_domain_store
from managed_ai_information.store.system import System
from windrow_tenant import MOON, WINDROW, PLATES, records

from products_auth_gate import auth_surface_smells
from products_brand_gate import brand_mark_smells, marks_drawn
from products_observer import install_workflows
from products_surface_gate import public_surface_smells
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
        product("tally", "Tallyhouse", mark="tally-box", providers=("Lark",)),
        product("ledgerly", "Ledgerly", "retired"),
        record("mark-tally", "products-brand-mark", {
            "mark_id": "tally-box", "status": "living", "names": ["Tally box"], "paths": [TALLY_MARK, TALLY_BAR],
            "path_sha256": [], "element_ids": [],
        }),
        record("auth-acme", "products-auth-profile", {
            "profile_id": "acme-auth", "identity_platforms": [{"name": "Gatekeep", "chrome_patterns": ["gk-"]}],
            "provider_slugs": ["lark", "birch"],
        }),
    ]


ACME = discover_tenant_context(acme_records())


def page(body, *, title="Tallyhouse", icon="/mark.svg"):
    return (
        f'<!doctype html><html><head><title>{title}</title><link rel="icon" href="{icon}"></head>'
        f"<body><header>{body}</header><main><h1>Books that close themselves</h1></main></body></html>"
    )


def svg(*paths):
    return ('<svg viewBox="0 0 64 64">' + "".join(f'<path d="{d}"/>' for d in paths) + "</svg>").encode()


class DiscoveryTest(unittest.TestCase):
    def test_windrow_context_is_discovered_from_its_mounted_records(self):
        living = [p.product_id for p in WINDROW.products if p.living]
        self.assertEqual(living, ["rivetrun", "windrow"])
        self.assertEqual(len(WINDROW.retired_names), 7)
        self.assertEqual(WINDROW.product("rivetrun").enabled_providers, ("Birch",))
        self.assertEqual(WINDROW.canvas.route, "/atlas/")
        self.assertIn("choice-positioning-pillars", WINDROW.sources)
        self.assertEqual(len(WINDROW.pillars), 2)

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

    def test_legacy_normalization_rejects_string_active_and_casefolded_duplicate_ids(self):
        inactive_str = dict(acme_records()[0], active="false")
        ctx = discover_tenant_context([inactive_str])
        self.assertEqual(ctx.products, ())

        live = product("Farsail", "Farsail", mark=None)
        retired = product("farsail", "Farsail", status="retired")
        with self.assertRaises(TenantContextError) as caught:
            discover_tenant_context([live, retired])
        self.assertEqual(caught.exception.reason, "duplicate-fact")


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


class TenantIsolationTest(unittest.TestCase):
    """Any tenant is judged by its own discovered facts, never by another tenant's."""

    def test_brand_gate_reads_the_tenants_own_mark(self):
        assets = {"/mark.svg": svg(TALLY_MARK, TALLY_BAR)}
        self.assertEqual(marks_drawn(assets["/mark.svg"], ACME), frozenset({"tally-box"}))
        self.assertEqual(brand_mark_smells({"/": page('<img src="/mark.svg" alt="">')}, assets, context=ACME, product="tally"), ())
        sundial = {"/mark.svg": svg(MOON, PLATES["atlas"])}
        found = brand_mark_smells({"/": page('<img src="/mark.svg" alt="">')}, sundial, context=ACME, product="tally")
        self.assertEqual({s.code for s in found}, {"brand-mark-missing", "brand-favicon-missing"})

    def test_retired_names_belong_to_their_tenant(self):
        assets = {"/mark.svg": svg(TALLY_MARK, TALLY_BAR)}
        foreign = WINDROW.retired_names[0][0]
        clean = page(f'<img src="/mark.svg" alt=""><p>Not {foreign}.</p>')
        self.assertEqual(brand_mark_smells({"/": clean}, assets, context=ACME, product="tally"), ())
        own = page('<img src="/mark.svg" alt=""><p>Formerly Ledgerly.</p>')
        found = brand_mark_smells({"/": own}, assets, context=ACME, product="tally")
        self.assertEqual([(s.code, s.detail) for s in found], [("retired-name-leak", "says 'Ledgerly'")])

    def test_auth_gate_reads_the_tenants_providers_and_platforms(self):
        origin = "https://tally.example"
        modal = '<dialog id="in"><form action="/session"><button type="submit">Sign in</button></form></dialog>'
        trigger = '<button aria-controls="in" aria-haspopup="dialog">Sign in</button>'
        lark = page(f'{trigger}<button>Continue with Lark</button>{modal}')
        self.assertEqual(auth_surface_smells({"/": lark}, origin=origin, context=ACME, product="tally"), ())
        chrome = page(f'{trigger}<div class="gk-login"></div><a href="/auth/birch">Birch</a>{modal}')
        found = auth_surface_smells({"/": chrome}, origin=origin, context=ACME, product="tally")
        self.assertEqual(sorted(s.code for s in found), ["auth-idp-branding", "auth-unsupported-provider"])
        rivetrun = auth_surface_smells({"/": lark}, origin=origin, context=WINDROW, product="rivetrun")
        self.assertEqual([s.code for s in rivetrun], ["auth-unsupported-provider"])

    def test_surface_gate_judges_against_the_tenants_living_products(self):
        identity = {"display_name": "Tallyhouse", "first_mention": "Tallyhouse", "maker": "Acme", "maker_site": "https://acme.example"}
        home = '<!doctype html><html><head><title>Tallyhouse</title></head><body><main><p>Tallyhouse by Acme.</p></main></body></html>'
        self.assertEqual(public_surface_smells({"/": home}, identity, origin="https://tally.example", context=ACME), ())
        found = public_surface_smells({"/": home}, identity, origin="https://tally.example", context=WINDROW)
        self.assertEqual([s.code for s in found], ["product-not-living"])


class SourceHygieneTest(unittest.TestCase):
    """Production modules carry no tenant's facts: they live in fixtures and mounted domains."""

    def test_no_production_module_names_a_tenant_fact(self):
        facts = {n for p in WINDROW.products for n in p.names}
        facts |= {n for m in WINDROW.marks for n in m.names} | {p.name for p in WINDROW.identity_platforms}
        facts |= {getattr(WINDROW.canvas, part) for part in ("root", "stage", "layer", "island", "intent_float", "zoom")}
        facts |= {"chat" + "gpt", "relaybus", "shipscreen"}
        pattern = re.compile(r"(?<![\w-])(?:" + "|".join(sorted(map(re.escape, facts))) + r")(?![\w-])", re.IGNORECASE)
        geometry = {MOON, *PLATES.values()}
        offenders = []
        for path in sorted(PACKAGE.glob("products_*.py")):
            text = path.read_text(encoding="utf-8")
            offenders += [f"{path.name}: {m.group(0)}" for m in pattern.finditer(text)]
            offenders += [f"{path.name}: tenant mark geometry" for d in geometry if d in text]
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
