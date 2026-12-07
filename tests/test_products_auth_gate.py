import unittest
from dataclasses import replace

from windrow_tenant import IDENTITY_PLATFORMS, WINDROW, RETIRED_NAMES

from products_auth_gate import auth_surface_smells

ORIGIN = "https://rivetrun.windrow.example"
IDP = next(iter(IDENTITY_PLATFORMS))
TENANT = {"context": WINDROW, "product": "rivetrun"}
MODAL = (
    '<dialog id="sign-in" aria-label="Sign in to Rivetrun"><form method="post" action="/session">'
    '<label for="email">Email</label><input id="email" name="email" type="email" autocomplete="username">'
    '<input type="hidden" name="csrf_token" value="x">'
    '<a class="provider" href="/auth/birch" data-provider="birch">Continue with Birch</a>'
    '<button type="submit">Sign in</button></form></dialog>'
)


def landing(main="<h1>One live map of every workspace</h1>", *, trigger=None, modal=MODAL, title="Rivetrun"):
    trigger = trigger if trigger is not None else (
        '<button type="button" aria-haspopup="dialog" aria-controls="sign-in">Sign in</button>'
    )
    return (
        f"<!doctype html><html><head><title>{title}</title></head><body>"
        f'<header><a href="/" aria-label="Rivetrun by Windrow, home">Rivetrun</a>{trigger}</header>'
        f"<main>{main}</main>{modal}</body></html>"
    )


def found(pages, **options):
    return [(s.code, s.route) for s in auth_surface_smells(pages, origin=ORIGIN, **{**TENANT, **options})]


class HonestSurfaceTest(unittest.TestCase):
    def test_signed_out_landing_and_signed_in_product_pass(self):
        product = landing("<h1>Atlas</h1>", trigger="")
        hops = {"/": ["/", "/auth/birch", "https://birch.com/login/oauth/authorize", "/atlas/"]}
        self.assertEqual(
            found({"/": landing(), "/atlas/": product}, hops=hops, provider_hosts=("birch.com",)), []
        )

    def test_a_link_to_the_modal_fragment_is_inline(self):
        self.assertEqual(found({"/": landing(trigger='<a href="#sign-in">Start free trial</a>')}), [])

    def test_the_origin_is_required(self):
        with self.assertRaises(ValueError):
            auth_surface_smells({}, origin="rivetrun", **TENANT)


class BrandingTest(unittest.TestCase):
    def test_rejected_product_names_are_refused(self):
        for (name,) in RETIRED_NAMES[:3]:
            with self.subTest(name=name):
                page = landing(f"<h1>Start your {name} trial</h1>")
                self.assertEqual(found({"/": page}), [("auth-rejected-name", "/")])

    def test_identity_provider_brand_in_copy_title_or_assets_is_refused(self):
        pages = {
            "/": landing(f"<p>Powered by {IDP}</p>"),
            "/trial/": landing(title=f"Welcome to {IDP}"),
            "/join/": landing(f'<img src="/static/dist/assets/icons/icon_{IDP.lower()}.svg" alt="">'),
        }
        self.assertEqual(
            found(pages), [("auth-idp-branding", "/"), ("auth-idp-branding", "/join/"), ("auth-idp-branding", "/trial/")]
        )

    def test_a_reskinned_provider_login_is_known_by_its_markup(self):
        for chrome in ("<ak-flow-executor></ak-flow-executor>", '<div id="kc-form-login"></div>',
                       '<div class="pf-c-login__main"></div>'):
            with self.subTest(chrome=chrome):
                self.assertEqual(found({"/": landing(chrome)}), [("auth-idp-branding", "/")])

    def test_identity_platforms_are_the_tenants_own(self):
        bare = replace(WINDROW, identity_platforms=())
        self.assertEqual(found({"/": landing(f"<p>Powered by {IDP}</p><ak-flow-executor></ak-flow-executor>")}, context=bare), [])

    def test_a_word_that_contains_a_brand_is_not_the_brand(self):
        self.assertEqual(found({"/": landing("<p>Signports and gatehouses are not words we use.</p>")}), [])


class ProviderTest(unittest.TestCase):
    def test_a_provider_that_is_not_enabled_is_refused_however_it_is_offered(self):
        offers = [
            "<button>Sign in with Quillstack</button>",
            '<a href="/oauth/quillstack">Quillstack</a>',
            '<a href="/login?provider=quillstack">Use your assistant account</a>',
            '<button data-provider="quillstack" aria-label="Assistant"></button>',
            "<p>Log in with Quillstack is coming soon.</p>",
        ]
        for offer in offers:
            with self.subTest(offer=offer):
                self.assertEqual(found({"/": landing(offer)}), [("auth-unsupported-provider", "/")])

    def test_enabled_providers_match_whatever_the_spelling(self):
        page = landing('<button>Sign in with Lark</button><a href="/auth/birch">Birch</a>')
        self.assertEqual(found({"/": page}, enabled_providers=("lark", "Bir ch")), [])
        self.assertEqual(found({"/": page}, enabled_providers=()), [("auth-unsupported-provider", "/")] * 2)
        smells = auth_surface_smells({"/": page}, origin=ORIGIN, enabled_providers=("birch",), **TENANT)
        self.assertEqual([s.detail for s in smells], ["offers sign-in with Lark, which is not enabled"])

    def test_supported_providers_are_the_ones_the_products_domain_records(self):
        page = landing('<button>Sign in with Lark</button>')
        self.assertEqual(found({"/": page}), [("auth-unsupported-provider", "/")])
        rivetrun = replace(WINDROW.product("rivetrun"), enabled_providers=("Birch", "Lark"))
        widened = replace(WINDROW, products=tuple(rivetrun if p.product_id == "rivetrun" else p for p in WINDROW.products))
        self.assertEqual(found({"/": page}, context=widened), [])

    def test_a_provider_slug_counts_only_when_the_tenant_knows_it(self):
        page = landing('<a href="/auth/acmeid">Continue</a>')
        self.assertEqual(found({"/": page}), [])
        known = replace(WINDROW, provider_slugs=WINDROW.provider_slugs | {"acmeid"})
        self.assertEqual(found({"/": page}, context=known), [("auth-unsupported-provider", "/")])

    def test_own_methods_and_plain_phrases_are_not_providers(self):
        methods = '<button>Continue with email</button><button>Sign in with a passkey</button></form>'
        page = landing(
            "<p>Continue with the tour below.</p>"
            '<a href="/auth/callback">Back</a><a href="/login/reset">Forgot password</a>',
            modal=MODAL.replace("</form>", methods),
        )
        self.assertEqual(found({"/": page}), [])


class CredentialTest(unittest.TestCase):
    def test_developer_credentials_are_refused_on_primary_sign_in(self):
        fields = [
            '<label>Session token <input name="t"></label>',
            '<input id="session_token">',
            '<textarea placeholder="Paste your API key"></textarea>',
            '<input aria-label="Bearer token">',
            '<input name="jwt">',
        ]
        for field in fields:
            with self.subTest(field=field):
                self.assertEqual(found({"/": landing(field)}), [("auth-developer-credential", "/")])

    def test_hidden_fields_and_developer_settings_are_exempt(self):
        field = '<input name="api_key">'
        self.assertEqual(found({"/settings/developer/": landing(field)}, developer_routes=("/settings/developer/",)), [])
        self.assertEqual(found({"/": landing('<input type="hidden" name="session_token" value="x">')}), [])


class OriginTest(unittest.TestCase):
    def test_sign_in_that_leaves_the_origin_is_refused(self):
        offsite = landing(trigger='<a href="https://auth.windrow.example/if/flow/login/">Sign in</a>')
        posts = landing(modal=MODAL.replace('action="/session"', 'action="https://id.example.com/session"'))
        frame = landing('<iframe src="https://id.example.com/embed"></iframe>')
        self.assertEqual(
            found({"/": offsite, "/a/": posts, "/b/": frame}),
            [("auth-off-origin", "/"), ("auth-off-origin", "/a/"), ("auth-off-origin", "/b/")],
        )

    def test_a_surface_served_from_another_host_is_refused(self):
        self.assertEqual(found({"https://rivetrun-app.example.com/login": landing()}), [
            ("auth-off-origin", "https://rivetrun-app.example.com/login")
        ])
        self.assertEqual(found({f"{ORIGIN}/": landing()}), [])

    def test_observed_hops_stay_on_the_origin(self):
        bounce = {"/": ["/", "https://auth.windrow.example/flow", f"{ORIGIN}/atlas/"]}
        self.assertEqual(found({}, hops=bounce), [("auth-off-origin", "/")])
        away = {"/": ["/", "https://birch.com/login/oauth/authorize", "https://app.example.com/"]}
        smells = auth_surface_smells({}, origin=ORIGIN, hops=away, provider_hosts=("birch.com",), **TENANT)
        self.assertEqual([s.detail for s in smells], [
            "bounces through app.example.com", "lands on app.example.com, not rivetrun.windrow.example"
        ])

    def test_sign_in_opens_inline_rather_than_navigating(self):
        self.assertEqual(found({"/": landing(trigger='<a href="/login">Sign in</a>')}), [("auth-not-inline", "/")])
        self.assertEqual(found({"/": landing(trigger='<button type="button">Get started</button>')}), [("auth-not-inline", "/")])
        self.assertEqual(found({"/": landing(trigger='<a href="/login">Sign in</a>')}, inline_sign_in=False), [])
        inside = MODAL.replace("</form>", '</form><a href="/sign-up">Sign up</a>')
        self.assertEqual(found({"/": landing(modal=inside)}), [])


class AuthHopAnnouncementA13Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import copy
        import json
        from pathlib import Path
        import products_auth_observation as obs

        cls.copy = copy
        cls.obs = obs
        fdir = Path(__file__).resolve().parent / "fixtures" / "auth_hop_trace"
        cls.corpus = json.loads((fdir / "clean_corpus_120.json").read_text(encoding="utf-8"))
        cls.mutations = json.loads((fdir / "a13_mutations.json").read_text(encoding="utf-8"))
        cls.expected_ids = cls.corpus["enumeration"]["cell_ids"]
        cls.base_traces = cls.corpus["traces"]

    def _apply_fixture(self, spec):
        traces = self.copy.deepcopy(self.base_traces)
        if spec.get("op") == "drop_first":
            return traces[1:]
        if spec.get("op") == "duplicate_first":
            return traces + [self.copy.deepcopy(traces[0])]
        target_id = spec["cell_id"]
        target = next(t for t in traces if t["cell_id"] == target_id)
        for dotted, value in spec.get("set", {}).items():
            parts = dotted.split(".")
            node = target
            for key in parts[:-1]:
                node = node[key]
            node[parts[-1]] = value
        return traces

    def test_clean_120_cell_corpus_exits_zero_and_publishes_policy(self):
        self.assertEqual(len(self.expected_ids), 120)
        res = self.obs.evaluate_a13(self.expected_ids, self.base_traces)
        self.assertEqual(res["exit"], 0)
        self.assertEqual(res["ci_status"], "pass")
        self.assertEqual(res["findings"], [])
        self.assertEqual(res["missing"], [])
        self.assertEqual(res["metrics"]["unannounced_external_hops"], 0)
        self.assertEqual(res["metrics"]["unconfirmed_returns"], 0)
        self.assertEqual(res["metrics"]["presses_to_leave_for_provider_happy_path_min"], 1)
        self.assertEqual(res["metrics"]["presses_to_leave_for_provider_happy_path_max"], 1)
        self.assertEqual(res["policy"]["oracle_version"], "a13-oracle/1")
        self.assertEqual(res["policy"]["oracle_sha256"], self.obs.A13_ORACLE_SHA256)
        self.assertEqual(res["policy"]["enumeration_sha256"], self.corpus["enumeration"]["sha256"])

    def test_all_16_a13_mutation_and_error_fixtures_m1_to_m12_and_e1_to_e4(self):
        for spec in self.mutations["fixtures"]:
            with self.subTest(fixture=spec["id"]):
                traces = self._apply_fixture(spec)
                res = self.obs.evaluate_a13(self.expected_ids, traces)
                self.assertEqual(res["exit"], spec["expected_exit"])
                observed = [
                    {"smell": f["smell"], "row": f["row"], "facet": f["facet"]}
                    for f in res["findings"]
                ]
                self.assertEqual(observed, spec["expected_findings"])
                if spec["expected_exit"] == 1:
                    self.assertEqual(len(res["findings"]), 1)
                    self.assertEqual(res["findings"][0]["cell_id"], spec["cell_id"])
                    self.assertEqual(res["findings"][0]["ci_status"], "fail")
                if spec["expected_exit"] == 2:
                    self.assertTrue(res["missing"])

    def test_disjointness_fixtures_never_emit_a13(self):
        for spec in self.mutations["disjointness_fixtures"]:
            with self.subTest(fixture=spec["id"]):
                traces = self._apply_fixture(spec)
                res = self.obs.evaluate_a13(self.expected_ids, traces)
                self.assertEqual(res["exit"], 0)
                self.assertEqual(res["findings"], [])

    def test_a13_is_additive_with_existing_auth_surface_gate_zero_crosstalk(self):
        # Clean surface + clean A13 -> exit 0
        res_clean = self.obs.evaluate_auth_observations(
            pages={"/": landing()},
            origin=ORIGIN,
            context=WINDROW,
            product="rivetrun",
            a13_expected_cell_ids=self.expected_ids,
            a13_traces=self.base_traces,
        )
        self.assertEqual(res_clean["exit"], 0)
        self.assertEqual(res_clean["surface_findings"], [])
        self.assertEqual(res_clean["a13"]["findings"], [])

        # Existing surface fault + clean A13 -> surface fault preserved, 0 A13 findings
        res_surface_fault = self.obs.evaluate_auth_observations(
            pages={"/": landing(trigger='<a href="/login">Sign in</a>')},
            origin=ORIGIN,
            context=WINDROW,
            product="rivetrun",
            a13_expected_cell_ids=self.expected_ids,
            a13_traces=self.base_traces,
        )
        self.assertEqual(res_surface_fault["exit"], 1)
        self.assertEqual([f["smell"] for f in res_surface_fault["surface_findings"]], ["auth-not-inline"])
        self.assertEqual(res_surface_fault["a13"]["findings"], [])

    def test_schema_privacy_and_enumeration_minimum_enforced(self):
        # URL in provider_label rejected -> exit 2
        bad_traces = self.copy.deepcopy(self.base_traces)
        bad_traces[0]["provider_label"] = "https://birch.example/oauth"
        res_bad = self.obs.evaluate_a13(self.expected_ids, bad_traces)
        self.assertEqual(res_bad["exit"], 2)

        # Enumeration below 120 cells -> exit 2
        res_small = self.obs.evaluate_a13(self.expected_ids[:10], self.base_traces[:10])
        self.assertEqual(res_small["exit"], 2)

        # Findings on complete cells are preserved alongside exit 2 when another cell is missing
        m1 = self._apply_fixture(self.mutations["fixtures"][0])
        m1_plus_missing = [t for t in m1 if t["cell_id"] != self.expected_ids[0]]
        res_both = self.obs.evaluate_a13(self.expected_ids, m1_plus_missing)
        self.assertEqual(res_both["exit"], 2)
        self.assertEqual([f["facet"] for f in res_both["findings"]], ["leave-cue-missing"])

    def test_a13_cell_identity_binding_witness_digests_and_composed_verdicts(self):
        # 1) Relabelling one trace across all 120 cell_ids must exit 2.
        relabelled = [dict(self.copy.deepcopy(self.base_traces[0]), cell_id=cid) for cid in self.expected_ids]
        self.assertEqual(self.obs.evaluate_a13(self.expected_ids, relabelled)["exit"], 2)

        # 2) Arbitrary cell_ids outside A13 grammar must exit 2.
        bogus_ids = [f"x{i:03d}" for i in range(120)]
        self.assertEqual(self.obs.evaluate_a13(bogus_ids, [])["exit"], 2)

        # 3) Null evidence digests when capture claimed, unmeasured presses, and contradictory nav must exit 2.
        null_ev = self.copy.deepcopy(self.base_traces)
        null_ev[0]["evidence"]["pre_nav_ax_digest"] = None
        self.assertEqual(self.obs.evaluate_a13(self.expected_ids, null_ev)["exit"], 2)

        null_banner = self.copy.deepcopy(self.base_traces)
        null_banner[0]["evidence"]["banner_timeline_digest"] = None
        self.assertEqual(self.obs.evaluate_a13(self.expected_ids, null_banner)["exit"], 2)

        unmeasured_press = self.copy.deepcopy(self.base_traces)
        happy = next(t for t in unmeasured_press if t["path_kind"] == "happy")
        happy["press"]["activation_events_until_offorigin"] = None
        res_press = self.obs.evaluate_a13(self.expected_ids, unmeasured_press)
        self.assertEqual(res_press["exit"], 2)
        self.assertEqual(res_press["findings"], [])

        bad_nav = self.copy.deepcopy(self.base_traces)
        bad_nav[0]["navigation"]["occurred"] = False
        bad_nav[0]["navigation"]["off_origin"] = True
        self.assertEqual(self.obs.evaluate_a13(self.expected_ids, bad_nav)["exit"], 2)

        # 4) Composed evaluator: declared expected_ids with traces=None must exit 2,
        # and mounted insufficient-evidence Finding must exit 2 preserving verdict without legacy context.
        res_no_traces = self.obs.evaluate_auth_observations(a13_expected_cell_ids=self.expected_ids, a13_traces=None)
        self.assertEqual(res_no_traces["exit"], 2)

        from unittest.mock import patch
        from products_mounted_discovery import Finding, Span
        stub_finding = Finding(
            "insufficient-evidence", "unresolved-auth-configuration",
            Span(None, "/", "auth", "", 0, 0, "0" * 64, ""), (), "missing auth authority",
        )
        with patch.object(self.obs, "auth_surface_smells", return_value=(stub_finding,)):
            res_mounted = self.obs.evaluate_auth_observations(
                pages={"/": landing()}, origin=ORIGIN, product="rivetrun",
                auth_gate_options={"mounted": object()},
            )
        self.assertEqual(res_mounted["exit"], 2)
        self.assertEqual(res_mounted["surface_findings"][0]["verdict"], "insufficient-evidence")


if __name__ == "__main__":
    unittest.main()
