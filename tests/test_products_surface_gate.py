import json
import unittest
from pathlib import Path

from products_page_reading import copy_of, phrase_hits, read_page, segments_of
from products_surface_gate import INTERNAL_JARGON, RETIRED_NAMES, public_surface_smells

PACKAGE = Path(__file__).resolve().parents[1]
EXAMPLES = PACKAGE / "examples" / "product-identity"
IDENTITY = json.loads((EXAMPLES / "latvor-edition-2.json").read_text(encoding="utf-8"))["identity"]
ORIGIN = "https://latvor.oulipoly.ai"
RETIRED = "Head" + "land"

# The served lockup: a name, "by", and the maker mark as a labelled image, followed by the site nav.
HEADER = (
    '<header class="bar"><a class="lockup" href="/" aria-label="Latvor by Oulipoly, home">'
    '<img class="mark-img" src="/brand/mark.svg" alt=""><span class="lockup-name">Latvor</span>'
    '<span class="lockup-by">by</span><span class="ouli" role="img" aria-label="Oulipoly"><img src="/o.webp" alt=""></span></a>'
    '<nav class="parts" aria-label="Site"><a href="/">Product</a><a href="/demos/">Demos</a><a href="/pricing/">Pricing</a></nav>'
    '<a class="signin" href="https://platform.oulipoly.ai/">Sign in</a></header>'
)
FOOTER = '<footer><h2>Oulipoly</h2><p><a href="https://oulipoly.ai/">Latvor by Oulipoly</a></p></footer>'


def html(route, body, *, title="Latvor by Oulipoly", head=""):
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
        "/": html("/", "<h1>Latvor by Oulipoly puts every AI agent's work on one live map.</h1>"),
        "/demos/": html("/demos/", DEMOS, title="Demos · Latvor"),
        "/pricing/": html("/pricing/", "<h1>Plans</h1>", title="Pricing · Latvor"),
    }
    pages.update(overrides)
    return pages


def smells(pages=None, **options):
    return public_surface_smells(site() if pages is None else pages, IDENTITY, origin=ORIGIN, **options)


def codes(found):
    return sorted({s.code for s in found})


class PublicSurfaceGateTest(unittest.TestCase):
    def test_complete_latvor_surface_passes(self):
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
                found = smells(site(**{"/demos/": html("/demos/", chip, title="Demos · Latvor")}))
                self.assertEqual([(s.code, s.route) for s in found], [("dead-demo-chip", "/demos/")])

    def test_chip_may_open_a_published_route_that_was_not_captured(self):
        pages = site(**{"/demos/": html("/demos/", '<a class="chip" href="/code/">Code</a>', title="Demos · Latvor")})
        self.assertEqual(codes(smells(pages)), ["dead-demo-chip"])
        self.assertEqual(smells(pages, published_routes=["/", "/demos/", "/pricing/", "/code"]), ())

    def test_brand_host_mismatches_are_refused(self):
        cases = [
            html("/pricing/", "<h1>Plans</h1>", title="Pricing · Latvor").replace(f"{ORIGIN}/pricing/", "https://oulipoly.ai/pricing/"),
            html("/pricing/", '<a href="https://oulipoly.ai/pricing/">See plans</a>', title="Pricing · Latvor"),
            html("/pricing/", '<a href="https://latvor.ai/">Latvor</a>', title="Pricing · Latvor"),
            html("/pricing/", "<h1>Plans</h1>", title="Pricing · Latvor").replace('href="https://latvor.oulipoly.ai/pricing/"', 'href="/pricing/"'),
        ]
        for markup in cases:
            with self.subTest(markup=markup[-260:]):
                self.assertEqual(codes(smells(site(**{"/pricing/": markup}))), ["brand-host-mismatch"])

    def test_brand_name_and_maker_mismatches_are_refused(self):
        untitled = html("/pricing/", "<h1>Plans</h1>", title="Pricing")
        self.assertEqual(codes(smells(site(**{"/pricing/": untitled}))), ["brand-name-missing"])
        other_maker = html("/pricing/", "<p>Latvor by Acme runs your agents.</p>", title="Pricing · Latvor")
        self.assertEqual(codes(smells(site(**{"/pricing/": other_maker}))), ["brand-maker-mismatch"])
        reversed_name = html("/pricing/", "<p>Oulipoly Latvor runs your agents.</p>", title="Pricing · Latvor")
        self.assertEqual(codes(smells(site(**{"/pricing/": reversed_name}))), ["brand-maker-mismatch"])
        bare_home = html("/", "<h1>One live map of agent work.</h1>", title="Latvor").replace(FOOTER, "")
        bare_home = bare_home.replace('aria-label="Latvor by Oulipoly, home"', 'aria-label="Home"').replace(
            '<span class="lockup-by">by</span><span class="ouli" role="img" aria-label="Oulipoly"><img src="/o.webp" alt=""></span>', "")
        self.assertEqual(codes(smells(site(**{"/": bare_home}))), ["brand-first-mention-missing"])

    def test_lockup_reads_as_one_phrase_and_never_joins_the_nav(self):
        document = read_page(html("/", ""))
        self.assertIn("Latvor by Oulipoly", segments_of(document))
        self.assertNotIn("Latvor by Product", copy_of(document))
        self.assertNotRegex(copy_of(document), r"Oulipoly[^\S\n]+Latvor")

    def test_retired_names_and_lb5_terms_are_refused_in_text_and_names(self):
        for body in (
            f"<p>Formerly {RETIRED}.</p>",
            f'<img src="/x.png" alt="{RETIRED} map">',
            "<p>No per-" + "se" + "at pricing.</p>",
            "<p>Open your " + "Work" + "room.</p>",
        ):
            with self.subTest(body=body):
                found = smells(site(**{"/pricing/": html("/pricing/", body, title="Pricing · Latvor")}))
                self.assertEqual(codes(found), ["retired-name-leak"])

    def test_internal_jargon_and_ids_are_refused(self):
        for body in (
            "<p>Each frontier closes in order.</p>",
            "<p>Tracked as a cw-task.</p>",
            "<p>See ws-agy-r27-opus55-pricing for details.</p>",
            "<p>Built under FD-34.</p>",
        ):
            with self.subTest(body=body):
                found = smells(site(**{"/pricing/": html("/pricing/", body, title="Pricing · Latvor")}))
                self.assertEqual(codes(found), ["internal-jargon-leak"])
        extra = html("/pricing/", "<p>Our lane notes.</p>", title="Pricing · Latvor")
        self.assertEqual(codes(smells(site(**{"/pricing/": extra}), extra_jargon=[("lane", "notes")])), ["internal-jargon-leak"])

    def test_file_paths_hidden_markup_and_evidence_pages_are_not_leaks(self):
        body = "<p>store/ledger.py, rank 3, finding-ledger/1</p><template><p>frontier</p></template><p hidden>swarm</p>"
        self.assertEqual(smells(site(**{"/pricing/": html("/pricing/", body, title="Pricing · Latvor")})), ())
        receipts = html("/code/receipts/", "<p>Records on Membus v2: ws-agy-r14-classifier.</p>", title="Receipts · Latvor")
        pages = site(**{"/code/receipts/": receipts})
        self.assertEqual(codes(smells(pages)), ["internal-jargon-leak"])
        self.assertEqual(smells(pages, evidence_routes=["/code/receipts"]), ())
        retired = receipts.replace("Records", RETIRED + " records")
        found = smells(site(**{"/code/receipts/": retired}), evidence_routes=["/code/receipts/"])
        self.assertEqual(codes(found), ["retired-name-leak"])

    def test_recorded_live_claims_carry_no_retired_name_or_jargon(self):
        served = json.loads((EXAMPLES / "latvor-served-20261201.json").read_text(encoding="utf-8"))
        texts = [t for route in served["routes"].values() for t in route["claims"].values()]
        self.assertGreater(len(texts), 20)
        self.assertEqual(phrase_hits("\n".join(texts), RETIRED_NAMES + INTERNAL_JARGON), [])

    def test_inputs_are_checked_and_results_deterministic(self):
        with self.assertRaisesRegex(ValueError, "display_name"):
            public_surface_smells(site(), {}, origin=ORIGIN)
        with self.assertRaisesRegex(ValueError, "origin"):
            public_surface_smells(site(), IDENTITY, origin="latvor")
        pages = site(**{"/pricing/": html("/pricing/", '<a class="chip" href="#">x</a><p>frontier</p>', title="Pricing")})
        first = smells(pages)
        self.assertEqual(first, smells(dict(reversed(list(pages.items())))))
        self.assertEqual(list(first), sorted(first))


if __name__ == "__main__":
    unittest.main()
