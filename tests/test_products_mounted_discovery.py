import unittest
from dataclasses import asdict
from pathlib import Path

from managed_ai_information.core.formats import STORE_FORMAT
from managed_ai_information.core.wire_values import encode, sha
from managed_ai_information.store.selection.domain_selection import DomainSelection

from products_auth_gate import auth_surface_smells
from products_brand_gate import brand_mark_smells
from products_canvas_gate import canvas_chrome_smells
from products_mounted_discovery import Capture, MountedDiscovery, Pin, Proposition
from products_page_reading import read_page, walk
from products_positioning_gate import positioning_smells
from products_surface_gate import public_surface_smells

URL = "https://fleetwood.example/"
AT = "2026-02-01T12:00:00+00:00"
SINCE = "2026-01-01T00:00:00+00:00"
IDENTITY = {"display_name": "Farsail"}
PATH = "M0 0 L8 0 L4 5 Z"
SVG = f'<svg><path d="{PATH}"/></svg>'.encode()
ASSET = "/badge.svg"
MARKUP = '<title>Farsail</title><main id="catalogue" data-products>'
PRODUCTS = {"farsail": "Farsail", "grovebook": "Grovebook", "updraft": "Updraft", "silverwick": "Silverwick"}
SCOPE = {"url": URL, "surface": "home", "effective_from": SINCE}
FACTS = {
    "subject": "farsail", "predicate": "deliveries", "modality": "demonstrated",
    "polarity": True, "quantity": 12, "unit": "reports", "population": "design partners", "window": "one day",
}
OLD_QUOTE = '<blockquote cite="/archive">We used to call the printed version "Silverwick".</blockquote>'


def offer(key):
    return (
        f'<article class="product-card" data-endorsement="Fleetwood"><h2>{PRODUCTS[key]}</h2>'
        f'<a href="/{key}/">Open {PRODUCTS[key]}</a></article>'
    )


def page(*keys, claim="", extra=""):
    return MARKUP + "\n".join(offer(key) for key in keys) + OLD_QUOTE + claim + extra + "</main>"


class MountedFixture:
    def __init__(self, selection, markup, keys, *, complete=True, tenant="fleetwood",
                 facts=None, marked=None, measurement=True, assets=None, surface="home", revision=1):
        self.selection = selection
        self.records = {}
        self.reads = []
        mount = {role: f"{tenant}-{role}" for role in
                 ("products", "branding", "communication", "capture", "measurement", "presentation")}
        self.mount = mount
        self.scope = {**SCOPE, "surface": surface}
        links = []
        for key in keys:
            served = self.put("products", f"route-{key}", "products-served-route",
                              url=URL + key + "/", status="served", effective_from=SINCE)
            endorsed = self.put("branding", f"endorsement-{key}", "products-endorsement",
                                url=URL, allowed=["Fleetwood"], effective_from=SINCE)
            edges = [self.edge("serves", served), self.edge("endorses", endorsed)]
            if key == "farsail":
                mark = self.put("branding", "badge", "products-brand-mark", mark_id="badge", status="living",
                                names=["Sail"], paths=[PATH], path_sha256=[], element_ids=[])
                auth = self.put("products", "auth", "products-auth-authority", **self.scope,
                                purpose="user", enabled_providers=["Birch"], provider_slugs=["birch", "lark"],
                                provider_hosts=["login.birch.example"])
                classes = dict(
                    root="sky", stage="sky-stage", layer="sky-layer", island="sky-island",
                    intent_float="sky-intent", zoom="sky-zoom", connectivity="sky-network", header="sky-header",
                )
                canvas = self.put("presentation", "canvas", "products-canvas-markup",
                                  markup_id="sky", route="/", classes=classes)
                edges += [self.edge("draws-mark", mark), self.edge("enables-auth", auth),
                          self.edge("presents-canvas", canvas)]
                measured = self.put("measurement", "reports-receipt", "products-claim-measurement",
                                    **self.scope, facts=FACTS, receipt="measurement-12-partner-reports")
                proposition = self.put("communication", "daily-report-position", "products-positioning-evidence",
                                       **self.scope, facts=FACTS, measurement=asdict(measured),
                                       rationale="Show the work delivered to each design partner.")
                edges += [self.edge("positions", proposition), self.edge("measures", measured)]
                if not measurement:
                    del self.records[(measured.namespace, measured.record_id)]
            product = self.put("products", key, "products-living-product", edges,
                               product_id=key, display_name=PRODUCTS[key], aliases=[],
                               status="retired" if key == "silverwick" else "living",
                               mark_id="badge" if key == "farsail" else None, enabled_providers=[],
                               evidence=[{"scope": served.namespace, "occurrence": served.record_id,
                                          "sha256": served.sha256}],
                               effective_from=SINCE, complete_authorities=["serves", "endorses"])
            links.append(self.edge("has-product", product))
        self.portfolio = self.put("products", "portfolio", "products-portfolio", links, revision=revision,
                                  complete=complete, product_ids=list(keys),
                                  scope={"urls": [URL], "surfaces": [surface], "effective_from": SINCE})
        self.workspace = self.put(tenant, "products-binding", "products-workspace-mounts",
                                  [self.edge("mounts-portfolio", self.portfolio)],
                                  workspace_id=tenant, products_mounts=mount)
        asset_pins = {
            path: asdict(self.put("capture", "badge-observation", "products-captured-asset",
                                  path=path, sha256=sha(body), bytes=len(body)))
            for path, body in (assets or {}).items()
        }
        capture = self.put("capture", "home-capture", "products-route-capture", url=URL,
                           surface=surface, observed_at=AT, markup_sha256=sha(markup.encode()), assets=asset_pins)
        interpretations = {}
        if facts is not None:
            element = next(e for e in walk(read_page(markup)) if e.attrs.get("data-claim") == marked)
            start, end = element.span
            digest = sha(markup[start:end].encode())
            witness = self.put("capture", "observed-daily-claim", "products-proposition-observation",
                               capture_sha256=capture.sha256, start=start, end=end, span_sha256=digest, facts=facts)
            interpretations[(start, end)] = Proposition(digest, facts, witness)
        self.reader = MountedDiscovery(self.workspace, self.read, {
            "/": Capture(capture, URL, surface, AT, sha(markup.encode()), interpretations),
        })

    def put(self, namespace, ident, kind, relations=(), *, revision=1, **content):
        namespace = self.mount.get(namespace, namespace)
        envelope = {
            "format": STORE_FORMAT, "id": ident, "kind": kind, "active": True,
            "revision": revision, "relations": list(relations),
            "content": {"format": kind + "/1", **content},
        }
        self.selection.validate_record(envelope)
        value = sha(encode(envelope))
        self.records[(namespace, ident)] = encode({**envelope, "sha256": value})
        return Pin(namespace, ident, revision, value)

    @staticmethod
    def edge(relation, pin):
        return {"relation": relation, "target": f"graph:{pin.namespace}:{pin.record_id}",
                "revision": pin.revision, "sha256": pin.sha256}

    def read(self, pin):
        self.reads.append(pin)
        return self.records.get((pin.namespace, pin.record_id))


class MountedDiscoveryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        cls.selection = DomainSelection(root, {"domains": [
            {"path": "domain.json", "sha256": sha((root / "domain.json").read_bytes())},
        ]})

    def fixture(self, body, *keys, **options):
        return MountedFixture(self.selection, body, keys, **options)

    def gate(self, body, fixture):
        return public_surface_smells({"/": body}, IDENTITY, origin=URL, mounted=fixture.reader)

    def test_new_offer_drift_is_bound_to_exact_card_and_portfolio(self):
        two = page("farsail", "grovebook")
        third = page("farsail", "grovebook", "updraft")
        self.assertEqual(self.gate(two, self.fixture(two, "farsail", "grovebook")), ())
        unknown = self.fixture(third, "farsail", "grovebook")
        finding, = self.gate(third, unknown)
        self.assertEqual((finding.verdict, finding.code), ("drift", "offer-outside-portfolio"))
        self.assertEqual(finding.observation.markup, offer("updraft"))
        self.assertEqual(finding.observation.sha256, sha(offer("updraft").encode()))
        self.assertEqual(third[finding.observation.start:finding.observation.end], offer("updraft"))
        self.assertIn(unknown.portfolio, finding.authority)
        active = self.fixture(third, "farsail", "grovebook", "updraft", revision=2)
        self.assertEqual(self.gate(third, active), ())
        self.assertNotEqual(unknown.portfolio, active.portfolio)
        foreign = self.fixture(third, "farsail", "grovebook", "updraft", tenant="shoal")
        self.assertEqual(self.gate(third, foreign), ())

    def test_retired_name_in_a_quotation_passes_and_an_offer_of_it_drifts(self):
        quoted = page("farsail")
        self.assertEqual(self.gate(quoted, self.fixture(quoted, "farsail", "silverwick")), ())
        offered = page("farsail", "silverwick")
        result, = self.gate(offered, self.fixture(offered, "farsail", "silverwick"))
        self.assertEqual((result.code, result.observation.markup),
                         ("offer-product-not-living", offer("silverwick")))

    def test_incomplete_damaged_and_cross_workspace_authority_are_unknown(self):
        body = page("farsail", "updraft")
        incomplete = self.fixture(body, "farsail", complete=False)
        finding, = self.gate(body, incomplete)
        self.assertEqual(finding.verdict, "insufficient-evidence")
        self.assertIn(incomplete.portfolio, finding.authority)
        known = self.fixture(body, "farsail")
        self.assertEqual(self.gate(body + " ", known)[0].verdict, "insufficient-evidence")
        foreign = self.fixture(body, "farsail", tenant="shoal")
        self.assertEqual(self.gate(body, known)[0].verdict, "drift")
        crossed = MountedDiscovery(known.workspace, known.read, foreign.reader.captures)
        result = public_surface_smells({"/": body}, IDENTITY, origin=URL, mounted=crossed)
        self.assertEqual(result[0].verdict, "insufficient-evidence")

    def test_faithful_paraphrase_passes_and_window_change_has_measurement_pin(self):
        for clause in ("Design partners received twelve reports in one day.",
                       "We sent a dozen reports to the design partners that day."):
            body = page("farsail", claim=f'<p data-claim="delivery">{clause}</p>')
            observed = self.fixture(body, "farsail", facts=FACTS, marked="delivery")
            self.assertEqual(positioning_smells({"/": body}, mounted=observed.reader), ())
        body = page("farsail", claim='<p data-claim="delivery">We sent twelve reports all week.</p>')
        drift = self.fixture(body, "farsail", facts={**FACTS, "window": "one week"}, marked="delivery")
        finding, = positioning_smells({"/": body}, mounted=drift.reader)
        self.assertEqual(finding.code, "positioning-claim-mismatch")
        self.assertIn("reports-receipt", [pin.record_id for pin in finding.authority])
        missing = self.fixture(body, "farsail", facts=FACTS, marked="delivery", measurement=False)
        self.assertEqual(positioning_smells({"/": body}, mounted=missing.reader)[0].verdict,
                         "insufficient-evidence")

    def test_asset_geometry_uses_its_exact_capture_and_brand_owner(self):
        body = f'<link rel="icon" href="{ASSET}"><img src="{ASSET}">'
        fixture = self.fixture(body, "farsail", assets={ASSET: SVG})
        self.assertEqual(brand_mark_smells({"/": body}, {ASSET: SVG}, product="farsail",
                                          mounted=fixture.reader), ())
        wrong = b"<svg><path d='M0 0 L1 2 Z'/></svg>"
        fixture = self.fixture(body, "farsail", assets={ASSET: wrong})
        findings = brand_mark_smells({"/": body}, {ASSET: wrong}, product="farsail", mounted=fixture.reader)
        self.assertEqual({f.verdict for f in findings}, {"drift"})
        self.assertTrue(all(f.observation.sha256 == sha(wrong) for f in findings))

    def test_auth_and_canvas_use_the_mounted_gate_authority(self):
        body = '<button data-provider="lark">Continue with Lark</button>'
        fixture = self.fixture(body, "farsail", surface="auth")
        result = auth_surface_smells({"/": body}, origin=URL, product="farsail", mounted=fixture.reader)
        self.assertEqual([f.code for f in result], ["auth-unsupported-provider"])
        self.assertEqual(result[0].authority[-1].record_id, "auth")
        online = page("farsail", "updraft")
        offline = '<main class="sky"></main>'
        online_fixture = self.fixture(online, "farsail", surface="canvas")
        offline_fixture = self.fixture(offline, "farsail", surface="canvas")
        outcome = canvas_chrome_smells(online, offline, [], route="/", product="farsail",
                                       mounted=(online_fixture.reader, offline_fixture.reader))
        self.assertIn("offer-outside-portfolio", [f.code for f in outcome])

    def test_retired_name_in_copy_and_claims_read_failure_optional_fields_facts_and_url_norm(self):
        from types import MappingProxyType

        # 1) Unquoted drawn paragraph naming retired product drifts in mounted mode.
        body = page("farsail", extra="<p>Try Silverwick today.</p>")
        res = self.gate(body, self.fixture(body, "farsail", "silverwick"))
        self.assertIn(("drift", "retired-product-name"), {(f.verdict, f.code) for f in res})

        # 2) Claim whose subject is retired drifts in mounted mode.
        claim_body = page("farsail", claim='<p data-claim="old">Silverwick shipped twelve reports.</p>')
        retired_facts = {**FACTS, "subject": "silverwick"}
        ret_fix = self.fixture(claim_body, "farsail", "silverwick", facts=retired_facts, marked="old")
        claim_res = positioning_smells({"/": claim_body}, mounted=ret_fix.reader)
        self.assertEqual([(f.verdict, f.code) for f in claim_res], [("drift", "claim-product-not-living")])

        # 3) Transient read(pin) failure produces distinct 'unavailable' / 'authority-read-failed' verdict.
        good_body = page("farsail")
        good_fix = self.fixture(good_body, "farsail")
        for exc_cls in (TimeoutError, RuntimeError):
            def failing_read(_pin, _e=exc_cls):
                raise _e("backend down")
            broken = MountedDiscovery(good_fix.workspace, failing_read, good_fix.reader.captures)
            out = public_surface_smells({"/": good_body}, IDENTITY, origin=URL, mounted=broken)
            self.assertEqual([(f.verdict, f.code) for f in out], [("unavailable", "authority-read-failed")])

        # 4) Claim facts with MappingProxyType and integral float (12.0 vs 12) pass without false drift.
        cbody = page("farsail", claim='<p data-claim="delivery">Twelve reports in one day.</p>')
        float_facts = MappingProxyType({**FACTS, "quantity": 12.0})
        ffix = self.fixture(cbody, "farsail", facts=dict(FACTS), marked="delivery")
        cap = ffix.reader.captures["/"]
        span_key, orig_prop = next(iter(cap.propositions.items()))
        # Re-seal proposition witness with float quantity while authority keeps int 12.
        from products_mounted_discovery import Capture as Cap, Proposition as Prop
        new_witness = ffix.put(
            "capture", "observed-float-claim", "products-proposition-observation",
            capture_sha256=cap.pin.sha256, start=span_key[0], end=span_key[1],
            span_sha256=orig_prop.span_sha256, facts=dict(float_facts),
        )
        proxy_reader = MountedDiscovery(
            ffix.workspace, ffix.read,
            {"/": Cap(cap.pin, cap.url, cap.surface, cap.observed_at, cap.markup_sha256,
                      {span_key: Prop(orig_prop.span_sha256, float_facts, new_witness)})},
        )
        self.assertEqual(positioning_smells({"/": cbody}, mounted=proxy_reader), ())

        # 5) Capture URL without trailing slash still matches canvas markup route '/'.
        bare_url = URL.rstrip("/")
        bare_cap_pin = ffix.put(
            "capture", "bare-capture", "products-route-capture", url=bare_url,
            surface="home", observed_at=AT, markup_sha256=sha(good_body.encode()), assets={},
        )
        bare_reader = MountedDiscovery(
            ffix.workspace, ffix.read,
            {"/": Cap(bare_cap_pin, bare_url, "home", AT, sha(good_body.encode()))},
        )
        comp = bare_reader.component(good_body, "/", "farsail", "presents-canvas")
        self.assertFalse(hasattr(comp, "verdict"), f"expected Authority, got {comp}")

        # 6) Schema-valid products-living-product without optional effective_from / complete_authorities succeeds.
        opt_body = page("farsail")
        opt_fix = self.fixture(opt_body, "farsail")
        # Re-write farsail product record without effective_from or complete_authorities.
        import json
        raw_p = json.loads(opt_fix.records[(opt_fix.mount["products"], "farsail")].decode("utf-8"))
        raw_p["content"].pop("effective_from", None)
        raw_p["content"].pop("complete_authorities", None)
        p_pin = opt_fix.put("products", "farsail", "products-living-product", raw_p["relations"], **{
            k: v for k, v in raw_p["content"].items() if k != "format"
        })
        port_raw = json.loads(opt_fix.records[(opt_fix.mount["products"], "portfolio")].decode("utf-8"))
        port_pin = opt_fix.put("products", "portfolio", "products-portfolio", [opt_fix.edge("has-product", p_pin)], **{
            k: v for k, v in port_raw["content"].items() if k != "format"
        })
        ws_raw = json.loads(opt_fix.records[("fleetwood", "products-binding")].decode("utf-8"))
        ws_pin = opt_fix.put("fleetwood", "products-binding", "products-workspace-mounts", [opt_fix.edge("mounts-portfolio", port_pin)], **{
            k: v for k, v in ws_raw["content"].items() if k != "format"
        })
        opt_reader = MountedDiscovery(ws_pin, opt_fix.read, opt_fix.reader.captures)
        self.assertEqual(public_surface_smells({"/": opt_body}, IDENTITY, origin=URL, mounted=opt_reader), ())

    def test_semantic_profile_declares_mounted_discovery_layer_and_gate_edges(self):
        import json
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        profile = json.loads((root / "semantic-profile.json").read_text(encoding="utf-8"))
        layers = {layer["name"]: set(layer["globs"]) for layer in profile["layers"]}
        self.assertIn("mounted-discovery", layers)
        self.assertIn("products_mounted_discovery.py", layers["mounted-discovery"])
        edges = {(e["from"], e["to"]) for e in profile["allowed_edges"]}
        self.assertIn(("smell-gates", "mounted-discovery"), edges)
        self.assertIn(("mounted-discovery", "page-reading"), edges)
        for gate in (
            "products_auth_gate.py",
            "products_brand_gate.py",
            "products_canvas_gate.py",
            "products_positioning_gate.py",
            "products_surface_gate.py",
        ):
            self.assertIn(gate, layers["smell-gates"])
