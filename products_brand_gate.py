"""Brand mark gate: every public route draws the Counterpoise mark, and nothing of the retired one.

Reads the captured markup of each public route and the bytes of the SVG assets those routes
reference (the header mark, the favicon). A route passes when an inline `<svg>` or a referenced
SVG asset draws the Counterpoise cut for the product, its favicon link resolves to an SVG that
draws the same cut, and no page or asset carries the retired gradient ring mark (its gradient id,
a reference to that id, its ring geometry or its name) or a retired product name.

Marks are recognised by geometry, not by file name or title: path data is compared after its
numbers and commands are normalised, so spacing, commas and trailing zeros do not matter.
"""

import re
from collections.abc import Mapping
from hashlib import sha256
from urllib.parse import urlsplit

from products_page_reading import (
    RETIRED_NAMES,
    Element,
    Smell,
    copy_of,
    ordered,
    phrase_hits,
    read_page,
    walk,
)

# Counterpoise on its 64-unit grid: the lunar path every cut keeps and the plates hung across it.
MOON = "M16 5 C0 12 0 37 13 49 C26 62 48 59 55 44 L54 42 C43 51 29 49 20 40 C10 30 8 17 18 7 Z"
PLATES = {
    "atlas": "M23 18 L55 7 L48 30 L23 35 Z",
    "vermilion": "M25 17 L55 7 L50 24 L25 30 Z",
    "cobalt": "M34 33 L59 26 L54 40 Z",
    "ochre": "M17 10 L24 3 L31 10 L24 17 Z",
}
# The product workspace draws the single sloped plate; the maker draws its three angular weights.
CUTS = {"latvor": ("atlas",), "oulipoly": ("vermilion", "cobalt", "ochre")}

# The retired gradient ring mark is known only by its gradient id, its name and SHA-256 digests of
# its normalised path data, so no retired geometry or name is kept in this source.
RETIRED_MARK_ID = "tu" + "rn"
RETIRED_MARK_NAMES = (("Vol" + "ta",),)
RETIRED_MARK_PATHS = frozenset({
    "2c8b8f76d4b79be61664059eb731532669da032be4baf548e4e1b2c7325b4af0",
    "dcb642bee9113ff17a855291bb94c8cd7d6edad9de239f1b598f2a9926ec1834",
    "9b77863c611a5e82badff13a6283322c9743cd06482c13193fe139a44a6da448",
    "562ded613a4d163d99483df6665a426e1ad80888104e628ebdd96acdeb42754c",
    "7b162d63a7e4be29156671a702f2656408253f4f0ba064909e80c45860f3294a",
    "d8c2835a2f612f446e9a8ae2b45fc573c19da09b576e1875b88df42216099f90",
    "c59b58fb029daa45a5d6fef0b66bac9bf465f8043de3df19510af2c5148ee33b",
    "9790094d6cbc60dd6484197f43084277a6a70675b6cc06d17666f301f1746084",
})
_TOKEN = re.compile(r"[A-Za-z]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_REFERENCES = (("img", "src"), ("object", "data"), ("use", "href"), ("use", "xlink:href"), ("image", "href"))


def normalise_path(d: str) -> str:
    """Path data as single-spaced commands and numbers, each number in its shortest form."""
    return " ".join(t if t.isalpha() else f"{float(t):g}" for t in _TOKEN.findall(d))


def _paths(node: Element) -> frozenset[str]:
    return frozenset(normalise_path(e.attrs["d"]) for e in walk(node) if e.tag == "path" and "d" in e.attrs)


def counterpoise_cut(svg: Element | str | bytes) -> str | None:
    """The Counterpoise cut an SVG draws (`latvor` or `oulipoly`), or None when it draws neither."""
    if isinstance(svg, bytes):
        svg = svg.decode("utf-8", "replace")
    paths = _paths(read_page(svg) if isinstance(svg, str) else svg)
    if normalise_path(MOON) not in paths:
        return None
    return next((cut for cut, plates in CUTS.items() if all(normalise_path(PLATES[p]) in paths for p in plates)), None)


def _asset_path(url: str) -> str:
    return urlsplit(url.strip()).path


def _icon_hrefs(document: Element) -> list[str]:
    return [
        e.attrs.get("href", "") for e in walk(document)
        if e.tag == "link" and "icon" in e.attrs.get("rel", "").lower().split()
    ]


def _referenced(document: Element) -> list[str]:
    found = [e.attrs.get(attr, "") for e in walk(document) for tag, attr in _REFERENCES if e.tag == tag]
    return [_asset_path(url) for url in found if _asset_path(url)]


def retired_mark_hits(node: Element) -> list[str]:
    """What of the retired ring mark the markup still carries: its id, a reference to it, its geometry."""
    hits = []
    if any(e.attrs.get("id") == RETIRED_MARK_ID for e in walk(node)):
        hits.append(f"an element with id {RETIRED_MARK_ID!r}")
    reference = re.compile(rf"(?:url\(\s*['\"]?#{RETIRED_MARK_ID}['\"]?\s*\)|^#{RETIRED_MARK_ID}$)")
    if any(reference.search(v.strip()) for e in walk(node) for v in e.attrs.values()):
        hits.append(f"a reference to #{RETIRED_MARK_ID}")
    rings = sum(sha256(p.encode()).hexdigest() in RETIRED_MARK_PATHS for p in _paths(node))
    if rings:
        hits.append(f"{rings} path(s) of the retired ring geometry")
    hits += [f"the name {p!r}" for p in phrase_hits(copy_of(node), RETIRED_MARK_NAMES)]
    return hits


def _draws(document: Element, assets: Mapping[str, bytes], cut: str) -> tuple[bool, list[str]]:
    """Whether the page draws the cut inline or through a supplied asset, and which assets were unread."""
    if any(counterpoise_cut(e) == cut for e in walk(document) if e.tag == "svg"):
        return True, []
    unread = []
    for path in _referenced(document):
        if path not in assets:
            unread.append(path)
        elif counterpoise_cut(assets[path]) == cut:
            return True, []
    return False, unread


def _route_smells(route: str, document: Element, assets: Mapping[str, bytes], cut: str) -> list[Smell]:
    smells = []
    drawn, unread = _draws(document, assets, cut)
    if not drawn:
        note = f" ({len(unread)} referenced image(s) not supplied: {', '.join(sorted(set(unread)))})" if unread else ""
        smells.append(Smell("brand-mark-missing", route, f"draws no Counterpoise {cut} mark{note}"))
    icons = [_asset_path(h) for h in _icon_hrefs(document)]
    if not any(p in assets and counterpoise_cut(assets[p]) == cut for p in icons):
        detail = "has no favicon link" if not icons else f"no favicon draws the Counterpoise {cut} mark ({', '.join(icons)})"
        smells.append(Smell("brand-favicon-missing", route, detail))
    smells += [Smell("retired-mark-leak", route, f"carries {hit}") for hit in retired_mark_hits(document)]
    smells += [Smell("retired-name-leak", route, f"says {p!r}") for p in phrase_hits(copy_of(document), RETIRED_NAMES)]
    return smells


def brand_mark_smells(
    pages: Mapping[str, str], assets: Mapping[str, bytes], *, cut: str = "latvor"
) -> tuple[Smell, ...]:
    """Every brand mark smell across the captured public routes of one product.

    `pages` maps a route path to its captured markup. `assets` maps the URL path of each SVG the
    routes reference (`/brand/mark.svg`) to the exact bytes the origin served for it. `cut` is the
    Counterpoise cut the product draws. Each supplied asset is also read for the retired mark and
    retired product names, reported under its own path. Returns an empty tuple when all pass.
    """
    if cut not in CUTS:
        raise ValueError(f"unknown Counterpoise cut {cut!r}; expected one of {sorted(CUTS)}")
    smells: list[Smell] = []
    for route, markup in pages.items():
        smells += _route_smells(route, read_page(markup), assets, cut)
    for path, body in assets.items():
        svg = read_page(body.decode("utf-8", "replace"))
        smells += [Smell("retired-mark-leak", path, f"carries {hit}") for hit in retired_mark_hits(svg)]
        smells += [Smell("retired-name-leak", path, f"says {p!r}") for p in phrase_hits(copy_of(svg), RETIRED_NAMES)]
    return ordered(smells)
