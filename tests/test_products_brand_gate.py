import json
import re
import unittest
from hashlib import sha256
from pathlib import Path
from unittest import mock

import products_brand_gate
from products_brand_gate import (
    CUTS,
    MOON,
    PLATES,
    RETIRED_MARK_ID,
    RETIRED_MARK_NAMES,
    brand_mark_smells,
    counterpoise_cut,
    normalise_path,
    retired_mark_hits,
)
from products_page_reading import RETIRED_NAMES, read_page

PACKAGE = Path(__file__).resolve().parents[1]
EXAMPLES = PACKAGE / "examples" / "product-identity"
MARK = (EXAMPLES / "custody" / "brand" / "mark.svg").read_bytes()
FAVICON = (EXAMPLES / "custody" / "brand" / "favicon.svg").read_bytes()
ASSETS = {"/brand/mark.svg": MARK, "/brand/favicon.svg": FAVICON}
RING_NAME = RETIRED_MARK_NAMES[0][0]
# The retired next-step coaching line, kept as words so no source line carries it verbatim.
COACHING_WORDS = ("tell", "a", "stuck", "agent", "what", "to", "try", "next")


def svg(*plates, extra=""):
    paths = "".join(f'<path d="{d}"/>' for d in plates)
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">{extra}{paths}</svg>'


def page(body='<img class="mark-img" src="/brand/mark.svg" alt="">', *, icon="/brand/favicon.svg", title="Latvor"):
    link = f'<link rel="icon" type="image/svg+xml" href="{icon}">' if icon else ""
    return (
        f"<!doctype html><html><head><title>{title}</title>{link}</head>"
        f'<body><header><a class="lockup" href="/" aria-label="Latvor by Oulipoly, home">{body}'
        "<span>Latvor</span></a></header><main><h1>One live map</h1></main></body></html>"
    )


def found(pages, assets=ASSETS, **options):
    return [(s.code, s.route) for s in brand_mark_smells(pages, assets, **options)]


class CounterpoiseCutTest(unittest.TestCase):
    def test_example_identity_binds_the_latvor_cut(self):
        edition = json.loads((EXAMPLES / "latvor-edition-2.json").read_bytes())
        bound = {a["role"]: a for a in edition["assets"]}
        self.assertEqual(bound["mark"]["sha256"], sha256(MARK).hexdigest())
        self.assertEqual(bound["favicon"]["sha256"], sha256(FAVICON).hexdigest())
        self.assertEqual((counterpoise_cut(MARK), counterpoise_cut(FAVICON)), ("latvor", "latvor"))

    def test_cuts_are_read_by_geometry_whatever_the_number_format(self):
        compact = normalise_path(MOON).replace(" ", ",")
        padded = re.sub(r"(\d+)", r"\1.000", PLATES["atlas"])
        self.assertEqual(counterpoise_cut(svg(compact, padded)), "latvor")
        self.assertEqual(counterpoise_cut(svg(MOON, *(PLATES[p] for p in CUTS["oulipoly"]))), "oulipoly")
        self.assertEqual(normalise_path("M1,2.50L-3e1 .5Z"), "M 1 2.5 L -30 0.5 Z")

    def test_the_moon_alone_or_a_plate_alone_is_not_the_mark(self):
        self.assertIsNone(counterpoise_cut(svg(MOON)))
        self.assertIsNone(counterpoise_cut(svg(PLATES["atlas"])))
        self.assertIsNone(counterpoise_cut(svg(MOON, PLATES["vermilion"])))
        self.assertIsNone(counterpoise_cut(b"<svg/>"))


class BrandMarkGateTest(unittest.TestCase):
    def test_complete_routes_pass_with_an_image_or_an_inline_mark(self):
        inline = svg(MOON, PLATES["atlas"], extra='<title>Latvor</title>')
        self.assertEqual(found({"/": page(), "/code/": page(inline)}), [])

    def test_example_assets_carry_nothing_retired(self):
        self.assertEqual(found({}), [])

    def test_a_route_without_the_mark_is_refused_and_unread_images_are_named(self):
        smells = brand_mark_smells({"/demos/": page('<img src="/brand/other.svg" alt="">')}, ASSETS)
        self.assertEqual([(s.code, s.route) for s in smells], [("brand-mark-missing", "/demos/")])
        self.assertIn("/brand/other.svg", smells[0].detail)
        self.assertEqual(found({"/": page("<span>Latvor</span>")}), [("brand-mark-missing", "/")])

    def test_the_other_products_cut_is_not_this_products_mark(self):
        maker = svg(MOON, *(PLATES[p] for p in CUTS["oulipoly"]))
        self.assertEqual(found({"/": page(maker)}), [("brand-mark-missing", "/")])
        self.assertEqual(found({"/": page(maker)}, cut="oulipoly"), [("brand-favicon-missing", "/")])

    def test_the_favicon_must_resolve_to_the_mark(self):
        for icon in (None, "/favicon.ico", "/brand/mark.svg?v=2"):
            with self.subTest(icon=icon):
                expect = [] if icon and icon.startswith("/brand/mark") else [("brand-favicon-missing", "/")]
                self.assertEqual(found({"/": page(icon=icon)}), expect)
        assets = {**ASSETS, "/brand/favicon.svg": svg(MOON).encode()}
        self.assertEqual(found({"/": page()}, assets), [("brand-favicon-missing", "/")])

    def test_retired_ring_mark_leftovers_are_refused_on_pages_and_in_assets(self):
        gradient = f'<defs><linearGradient id="{RETIRED_MARK_ID}"></linearGradient></defs>'
        leftovers = [
            svg(MOON, PLATES["atlas"], extra=gradient),
            svg(MOON, PLATES["atlas"], extra=f'<path fill="url(#{RETIRED_MARK_ID})" d="M0 0 L1 1 Z"/>'),
            svg(MOON, PLATES["atlas"], extra=f'<use href="#{RETIRED_MARK_ID}"/>'),
            f'<img src="/brand/mark.svg" alt="{RING_NAME} mark">',
        ]
        for body in leftovers:
            with self.subTest(body=body):
                self.assertEqual(found({"/": page(body)}), [("retired-mark-leak", "/")])
        stale = {**ASSETS, "/brand/favicon.svg": FAVICON.replace(b"<defs>", gradient.encode()[:-7])}
        self.assertEqual(found({"/": page()}, stale), [("retired-mark-leak", "/brand/favicon.svg")])

    def test_retired_ring_geometry_is_known_by_digest_in_any_number_format(self):
        ring = "M2.5,16A13.5,13.5 0 0 1 29.5,16Z"
        digest = sha256(normalise_path(ring).encode()).hexdigest()
        with mock.patch.object(products_brand_gate, "RETIRED_MARK_PATHS", frozenset({digest})):
            spaced = ring.replace(",", " ").replace("2.5", "2.50")
            self.assertEqual(retired_mark_hits(read_page(svg(spaced))), ["1 path(s) of the retired ring geometry"])
            self.assertEqual(retired_mark_hits(read_page(svg(MOON, PLATES["atlas"]))), [])
        self.assertTrue(all(re.fullmatch(r"[0-9a-f]{64}", d) for d in products_brand_gate.RETIRED_MARK_PATHS))

    def test_retired_product_names_are_refused_in_copy_and_asset_titles(self):
        name = RETIRED_NAMES[2][0]
        self.assertEqual(found({"/": page(title=f"{name} · Latvor")}), [("retired-name-leak", "/")])
        titled = {**ASSETS, "/brand/mark.svg": MARK.replace(b"<title>Mark</title>", f"<title>{name}</title>".encode())}
        self.assertEqual(found({"/": page()}, titled), [("retired-name-leak", "/brand/mark.svg")])

    def test_unknown_cut_is_refused(self):
        with self.assertRaises(ValueError):
            brand_mark_smells({}, {}, cut="eclipse")


class RepositoryLeftoverTest(unittest.TestCase):
    """The package itself keeps zero retired marks, retired names and retired positioning lines."""

    def test_no_package_file_carries_a_retired_mark_name_or_line(self):
        attribute = re.compile(rf"""id\s*=\s*\\?["']{RETIRED_MARK_ID}\\?["']|url\(#{RETIRED_MARK_ID}\)""")
        names = re.compile(
            r"(?<![A-Za-z])(?:" + "|".join(w for (w,) in (*RETIRED_NAMES, *RETIRED_MARK_NAMES)) + r")(?![A-Za-z])",
            re.IGNORECASE,
        )
        coaching = re.compile(r"\s+".join(COACHING_WORDS), re.IGNORECASE)
        offenders = []
        for path in sorted(PACKAGE.rglob("*")):
            parts = path.relative_to(PACKAGE).parts
            if not path.is_file() or parts[0].startswith(".") or "__pycache__" in parts:
                continue
            text = path.read_bytes().decode("utf-8", "replace")
            for label, pattern in (("retired mark", attribute), ("retired name", names), ("coaching line", coaching)):
                if pattern.search(text):
                    offenders.append((path.relative_to(PACKAGE).as_posix(), label))
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
