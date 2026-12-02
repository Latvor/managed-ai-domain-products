import json
import unittest
from dataclasses import replace
from pathlib import Path

from windrow_tenant import WINDROW, RETIRED_NAMES

from products_page_reading import copy_of, phrase_hits, read_page, segments_of
from products_surface_gate import public_surface_smells

PACKAGE = Path(__file__).resolve().parents[1]
EXAMPLES = PACKAGE / "examples" / "product-identity"
IDENTITY = json.loads((EXAMPLES / "rivetrun-edition-2.json").read_text(encoding="utf-8"))["identity"]
ORIGIN = "https://rivetrun.windrow.example"
RETIRED = RETIRED_NAMES[0][0]

# The served lockup: a name, "by", and the maker mark as a labelled image, followed by the site nav.
HEADER = (
    '<header class="bar"><a class="lockup" href="/" aria-label="Rivetrun by Windrow, home">'
    '<img class="mark-img" src="/brand/mark.svg" alt=""><span class="lockup-name">Rivetrun</span>'
    '<span class="lockup-by">by</span><span class="ouli" role="img" aria-label="Windrow"><img src="/o.webp" alt=""></span></a>'
    '<nav class="parts" aria-label="Site"><a href="/">Product</a><a href="/demos/">Demos</a><a href="/pricing/">Pricing</a></nav>'
    '<a class="signin" href="https://platform.windrow.example/">Sign in</a></header>'
)
FOOTER = '<footer><h2>Windrow</h2><p><a href="https://windrow.example/">Rivetrun by Windrow</a></p></footer>'


def html(route, body, *, title="Rivetrun by Windrow", head=""):
    return (
        f'<!doctype html><html><head><title>{title}</title><link rel="canonical" href="{ORIGIN}{route}">'
        f'<meta property="og:url" content="{ORIGIN}{route}">{head}</head>'
        f"<body>{HEADER}<main>{body}</main>{FOOTER}</body></html>"
    )


DEMOS = (
    '<ul class="dl-chips" aria-label="Ask the sample">'
    '<li class="claim"><a class="chip" href="/pricing/">What does the team plan cost?</a></li>'
    '<li class="claim"><a class="chip" href="#walk">Walk the sample</a></li>'
    '<li class="claim"><span class="chip is-off" aria-disabled="true">Open the live atlas</span></li>'
    '<li class="status status-later">Sample only. Not open to customers yet.</li></ul>'
    '<section id="walk"><h2>Walk</h2><button class="chip" aria-controls="walk">Replay</button></section>'
)


def site(**overrides):
    pages = {
        "/": html("/", "<h1>Rivetrun by Windrow puts every AI agent's work on one live map.</h1>"),
        "/demos/": html("/demos/", DEMOS, title="Demos · Rivetrun"),
        "/pricing/": html("/pricing/", "<h1>Plans</h1>", title="Pricing · Rivetrun"),
    }
    pages.update(overrides)
    return pages


def smells(pages=None, **options):
    options.setdefault("context", WINDROW)
    return public_surface_smells(site() if pages is None else pages, IDENTITY, origin=ORIGIN, **options)


def codes(found):
    return sorted({s.code for s in found})


class PublicSurfaceGateTest(unittest.TestCase):
    def test_complete_rivetrun_surface_passes(self):
        self.assertEqual(smells(), ())

    def test_dead_demo_chips_are_refused(self):
        chips = [
            '<a class="chip" href="#">Try it</a>',
            '<a class="chip" href="javascript:void(0)">Try it</a>',
            '<a class="chip">Try it</a>',
            '<span class="chip">Try it</span>',
            '<ul><li><span class="chip" aria-disabled="true">Try it</span></li></ul>',
            '<a class="chip" href="/demos/atlas/">Try it</a>',
            f'<a class="chip" href="{ORIGIN}/demos/atlas/">Try it</a>',
            '<a class="chip" href="#missing">Try it</a>',
            '<button class="chip">Try it</button>',
        ]
        for chip in chips:
            with self.subTest(chip=chip):
                found = smells(site(**{"/demos/": html("/demos/", chip, title="Demos · Rivetrun")}))
                self.assertEqual([(s.code, s.route) for s in found], [("dead-demo-chip", "/demos/")])

    def test_chip_may_open_a_published_route_that_was_not_captured(self):
        pages = site(**{"/demos/": html("/demos/", '<a class="chip" href="/code/">Code</a>', title="Demos · Rivetrun")})
        self.assertEqual(codes(smells(pages)), ["dead-demo-chip"])
        self.assertEqual(smells(pages, published_routes=["/", "/demos/", "/pricing/", "/code"]), ())

    def test_brand_host_mismatches_are_refused(self):
        cases = [
            html("/pricing/", "<h1>Plans</h1>", title="Pricing · Rivetrun").replace(f"{ORIGIN}/pricing/", "https://windrow.example/pricing/"),
            html("/pricing/", '<a href="https://windrow.example/pricing/">See plans</a>', title="Pricing · Rivetrun"),
            html("/pricing/", '<a href="https://rivetrun.ai/">Rivetrun</a>', title="Pricing · Rivetrun"),
            html("/pricing/", "<h1>Plans</h1>", title="Pricing · Rivetrun").replace('href="https://rivetrun.windrow.example/pricing/"', 'href="/pricing/"'),
        ]
        for markup in cases:
            with self.subTest(markup=markup[-260:]):
                self.assertEqual(codes(smells(site(**{"/pricing/": markup}))), ["brand-host-mismatch"])

    def test_brand_name_and_maker_mismatches_are_refused(self):
        untitled = html("/pricing/", "<h1>Plans</h1>", title="Pricing")
        self.assertEqual(codes(smells(site(**{"/pricing/": untitled}))), ["brand-name-missing"])
        other_maker = html("/pricing/", "<p>Rivetrun by Acme runs your agents.</p>", title="Pricing · Rivetrun")
        self.assertEqual(codes(smells(site(**{"/pricing/": other_maker}))), ["brand-maker-mismatch"])
        reversed_name = html("/pricing/", "<p>Windrow Rivetrun runs your agents.</p>", title="Pricing · Rivetrun")
        self.assertEqual(codes(smells(site(**{"/pricing/": reversed_name}))), ["brand-maker-mismatch"])
        bare_home = html("/", "<h1>One live map of agent work.</h1>", title="Rivetrun").replace(FOOTER, "")
        bare_home = bare_home.replace('aria-label="Rivetrun by Windrow, home"', 'aria-label="Home"').replace(
            '<span class="lockup-by">by</span><span class="ouli" role="img" aria-label="Windrow"><img src="/o.webp" alt=""></span>', "")
        self.assertEqual(codes(smells(site(**{"/": bare_home}))), ["brand-first-mention-missing"])

    def test_lockup_reads_as_one_phrase_and_never_joins_the_nav(self):
        document = read_page(html("/", ""))
        self.assertIn("Rivetrun by Windrow", segments_of(document))
        self.assertNotIn("Rivetrun by Product", copy_of(document))
        self.assertNotRegex(copy_of(document), r"Windrow[^\S\n]+Rivetrun")

    def test_retired_names_and_lb5_terms_are_refused_in_text_and_names(self):
        for body in (
            f"<p>Formerly {RETIRED}.</p>",
            f'<img src="/x.png" alt="{RETIRED} map">',
            "<p>No per-" + "se" + "at pricing.</p>",
            "<p>Open your " + "Work" + "room.</p>",
        ):
            with self.subTest(body=body):
                found = smells(site(**{"/pricing/": html("/pricing/", body, title="Pricing · Rivetrun")}))
                self.assertEqual(codes(found), ["retired-name-leak"])

    def test_the_identity_names_a_living_product_of_the_tenant(self):
        retired = RETIRED_NAMES[0][0]
        for name in (retired, "Brightline"):
            with self.subTest(name=name):
                found = public_surface_smells(site(), {**IDENTITY, "display_name": name}, origin=ORIGIN, context=WINDROW)
                self.assertIn(("product-not-living", "/"), [(s.code, s.route) for s in found])

    def test_retired_names_and_vocabulary_are_the_tenants_own(self):
        body = f"<p>Formerly {RETIRED}. Each frontier closes under FD-34.</p>"
        pages = site(**{"/pricing/": html("/pricing/", body, title="Pricing · Rivetrun")})
        self.assertEqual(codes(smells(pages)), ["internal-jargon-leak", "retired-name-leak"])
        living = tuple(p for p in WINDROW.products if p.living)
        quiet = replace(WINDROW, products=living, internal_vocabulary=(), internal_ids=())
        self.assertEqual(smells(pages, context=quiet), ())

    def test_internal_jargon_and_ids_are_refused(self):
        for body in (
            "<p>Each frontier closes in order.</p>",
            "<p>Tracked as a cw-task.</p>",
            "<p>See ws-agy-r27-opus55-pricing for details.</p>",
            "<p>Built under FD-34.</p>",
        ):
            with self.subTest(body=body):
                found = smells(site(**{"/pricing/": html("/pricing/", body, title="Pricing · Rivetrun")}))
                self.assertEqual(codes(found), ["internal-jargon-leak"])
        extra = html("/pricing/", "<p>Our lane notes.</p>", title="Pricing · Rivetrun")
        widened = replace(WINDROW, internal_vocabulary=(*WINDROW.internal_vocabulary, ("lane", "notes")))
        self.assertEqual(codes(smells(site(**{"/pricing/": extra}))), [])
        self.assertEqual(codes(smells(site(**{"/pricing/": extra}), context=widened)), ["internal-jargon-leak"])

    def test_file_paths_hidden_markup_and_evidence_pages_are_not_leaks(self):
        body = "<p>store/ledger.py, rank 3, finding-ledger/1</p><template><p>frontier</p></template><p hidden>swarm</p>"
        self.assertEqual(smells(site(**{"/pricing/": html("/pricing/", body, title="Pricing · Rivetrun")})), ())
        receipts = html("/code/receipts/", "<p>Records on Membus v2: ws-agy-r14-classifier.</p>", title="Receipts · Rivetrun")
        pages = site(**{"/code/receipts/": receipts})
        self.assertEqual(codes(smells(pages)), ["internal-jargon-leak"])
        self.assertEqual(smells(pages, evidence_routes=["/code/receipts"]), ())
        retired = receipts.replace("Records", RETIRED + " records")
        found = smells(site(**{"/code/receipts/": retired}), evidence_routes=["/code/receipts/"])
        self.assertEqual(codes(found), ["retired-name-leak"])

    def test_recorded_live_claims_carry_no_retired_name_or_jargon(self):
        served = json.loads((EXAMPLES / "rivetrun-served-20261201.json").read_text(encoding="utf-8"))
        texts = [t for route in served["routes"].values() for t in route["claims"].values()]
        self.assertGreater(len(texts), 20)
        self.assertEqual(phrase_hits("\n".join(texts), RETIRED_NAMES + WINDROW.internal_vocabulary), [])

    def test_inputs_are_checked_and_results_deterministic(self):
        with self.assertRaisesRegex(ValueError, "display_name"):
            public_surface_smells(site(), {}, origin=ORIGIN, context=WINDROW)
        with self.assertRaisesRegex(ValueError, "origin"):
            public_surface_smells(site(), IDENTITY, origin="rivetrun", context=WINDROW)
        pages = site(**{"/pricing/": html("/pricing/", '<a class="chip" href="#">x</a><p>frontier</p>', title="Pricing")})
        first = smells(pages)
        self.assertEqual(first, smells(dict(reversed(list(pages.items())))))
        self.assertEqual(list(first), sorted(first))


NOT_FOUND = (
    '<!doctype html><html><head><title>Not found · Rivetrun</title><meta name="robots" content="noindex">'
    '</head><body><main><h1>This page does not exist</h1><p>Every page on this site:</p><ul>{links}</ul></main></body></html>'
)


def not_found(links=("/", "/demos/", "/pricing/"), robots="noindex"):
    markup = NOT_FOUND.format(links="".join(f'<li><a href="{r}">{r}</a></li>' for r in links))
    return "/404/", markup.replace('content="noindex"', f'content="{robots}"')


class BuyerJourneySmellTest(unittest.TestCase):
    def page(self, body, route="/code/"):
        return site(**{route: html(route, body, title="Code · Rivetrun")})

    def test_a_short_note_said_three_times_is_one_too_many(self):
        twice = "<figure><p>Sample only.</p></figure>" * 2
        self.assertEqual(smells(self.page(twice)), ())
        found = smells(self.page(twice + "<aside><p>Sample only.</p></aside>"))
        self.assertEqual([(s.code, s.route) for s in found], [("repeated-disclaimer", "/code/")])
        self.assertIn("3 times", found[0].detail)

    def test_a_repeated_availability_sentence_is_shared_once(self):
        card = '<article><h2>{}</h2><p class="status">Sample only. Not open to customers yet.</p></article>'
        cards = card.format("Business") + card.format("Code")
        self.assertEqual(codes(smells(self.page(cards, route="/domains/"))), ["repeated-disclaimer"])
        self.assertEqual(smells(self.page(card.format("Business"), route="/domains/")), ())

    def test_table_cells_and_hidden_copy_are_not_disclaimers(self):
        rows = "".join(f"<tr><th>{plan}</th><td>Planned feature</td></tr>" for plan in ("Solo", "Team", "Org", "Pro"))
        hidden = '<p hidden>Sample only.</p>' * 3
        self.assertEqual(smells(self.page(f"<table>{rows}</table>{hidden}", route="/pricing/")), ())

    def test_one_link_label_must_not_open_different_places(self):
        same = '<a href="#chart">Back to the chart</a>' * 2
        self.assertEqual(smells(self.page(same)), ())
        split = '<a href="#chart-1">Back to the chart</a><a href="#chart-2">back to the chart</a>'
        found = smells(self.page(split + '<p id="chart-1"></p><p id="chart-2"></p>'))
        self.assertEqual([(s.code, s.detail) for s in found], [
            ("ambiguous-link-label", "'back to the chart' opens 2 different places")])

    def test_error_page_stays_out_of_search_and_lists_what_it_promises(self):
        self.assertEqual(smells(not_found=not_found()), ())
        self.assertEqual(codes(smells(not_found=not_found(robots="index,follow"))), ["not-found-indexable"])
        short = smells(not_found=not_found(links=("/", "/demos/")), published_routes=["/", "/demos/", "/pricing/", "/terms"])
        self.assertEqual([(s.code, s.route) for s in short], [("not-found-incomplete", "/404/")])
        self.assertIn("/pricing/, /terms/", short[0].detail)
        modest = not_found(links=("/",))
        modest = (modest[0], modest[1].replace("Every page on this site:", "Popular destinations:"))
        self.assertEqual(smells(not_found=modest), ())

    def test_the_makers_site_links_the_product(self):
        parent = '<html><head><title>Windrow</title></head><body><a href="https://windrow.example/about/">About</a></body></html>'
        found = smells(parent_pages={"/": parent})
        self.assertEqual([(s.code, s.route) for s in found], [("parent-link-missing", "windrow.example/")])
        linked = parent.replace("</body>", f'<a href="{ORIGIN}/">Rivetrun by Windrow</a></body>')
        self.assertEqual(smells(parent_pages={"/": parent, "/work/": linked}), ())


if __name__ == "__main__":
    unittest.main()
