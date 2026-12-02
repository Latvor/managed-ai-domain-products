"""Brand mark gate: every public route draws its product's living mark, and nothing of a retired one.

Marks come from the tenant context (`products_tenant_context`): the product's
`products-living-product` record names the mark it draws, and each `products-brand-mark` record
gives a living mark's path data or a retired mark's element ids, names and path digests. Reads the
captured markup of each public route and the bytes of the SVG assets those routes reference (the
header mark, the favicon). A route passes when an inline `<svg>` or a referenced SVG asset draws
the product's mark, its favicon link resolves to an SVG that draws the same mark, and no page or
asset carries a retired mark (its element id, a reference to that id, its geometry or its name) or
a retired product name.

Marks are recognised by geometry, not by file name or title: path data is compared after its
numbers and commands are normalised, so spacing, commas and trailing zeros do not matter.
"""

import re
from collections.abc import Mapping
from dataclasses import replace
from hashlib import sha256
from urllib.parse import urljoin, urlsplit, urlunsplit

from products_mounted_discovery import Finding, MountedDiscovery
from products_page_reading import (
    Element,
    Smell,
    copy_of,
    ordered,
    phrase_hits,
    read_page,
    walk,
)
from products_tenant_context import BrandMark, TenantContext

__all__ = ("brand_mark_smells", "marks_drawn", "normalise_path", "retired_mark_hits")
_TOKEN = re.compile(r"[A-Za-z]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_REFERENCES = (("img", "src"), ("object", "data"), ("use", "href"), ("use", "xlink:href"), ("image", "href"))


def normalise_path(d: str) -> str:
    """Path data as single-spaced commands and numbers, each number in its shortest form."""
    return " ".join(t if t.isalpha() else f"{float(t):g}" for t in _TOKEN.findall(d))


def _paths(node: Element) -> frozenset[str]:
    return frozenset(normalise_path(e.attrs["d"]) for e in walk(node) if e.tag == "path" and "d" in e.attrs)


def _svg(svg: Element | str | bytes) -> Element:
    if isinstance(svg, bytes):
        svg = svg.decode("utf-8", "replace")
    return read_page(svg) if isinstance(svg, str) else svg


def marks_drawn(svg: Element | str | bytes, context: TenantContext) -> frozenset[str]:
    """The ids of the tenant's living marks whose every path the SVG draws."""
    paths = _paths(_svg(svg))
    return frozenset(
        mark.mark_id for mark in context.living_marks
        if all(normalise_path(p) in paths for p in mark.paths)
    )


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


def _retired_hits(node: Element, mark: BrandMark, paths: frozenset[str], copy: str) -> list[str]:
    hits = []
    for ident in mark.element_ids:
        if any(e.attrs.get("id") == ident for e in walk(node)):
            hits.append(f"an element with id {ident!r}")
        reference = re.compile(rf"(?:url\(\s*['\"]?#{re.escape(ident)}['\"]?\s*\)|^#{re.escape(ident)}$)")
        if any(reference.search(v.strip()) for e in walk(node) for v in e.attrs.values()):
            hits.append(f"a reference to #{ident}")
    drawn = sum(sha256(p.encode()).hexdigest() in mark.path_sha256 for p in paths)
    if drawn:
        hits.append(f"{drawn} path(s) of the retired {mark.label} geometry")
    hits += [f"the name {p!r}" for p in phrase_hits(copy, [tuple(n.split()) for n in mark.names])]
    return hits


def retired_mark_hits(node: Element, context: TenantContext) -> list[str]:
    """What of the tenant's retired marks the markup still carries: an id, a reference, geometry, a name."""
    paths, copy = _paths(node), copy_of(node)
    return [hit for mark in context.retired_marks for hit in _retired_hits(node, mark, paths, copy)]


def _draws(document: Element, assets: Mapping[str, bytes], mark_id: str, context: TenantContext) -> tuple[bool, list[str]]:
    """Whether the page draws the mark inline or through a supplied asset, and which assets were unread."""
    if any(mark_id in marks_drawn(e, context) for e in walk(document) if e.tag == "svg"):
        return True, []
    unread = []
    for path in _referenced(document):
        if path not in assets:
            unread.append(path)
        elif mark_id in marks_drawn(assets[path], context):
            return True, []
    return False, unread


def _leak_smells(node: Element, where: str, context: TenantContext) -> list[Smell]:
    smells = [Smell("retired-mark-leak", where, f"carries {hit}") for hit in retired_mark_hits(node, context)]
    smells += [Smell("retired-name-leak", where, f"says {p!r}") for p in phrase_hits(copy_of(node), context.retired_names)]
    return smells


def _route_smells(route: str, document: Element, assets: Mapping[str, bytes], mark: BrandMark, context: TenantContext) -> list[Smell]:
    smells = []
    drawn, unread = _draws(document, assets, mark.mark_id, context)
    if not drawn:
        note = f" ({len(unread)} referenced image(s) not supplied: {', '.join(sorted(set(unread)))})" if unread else ""
        smells.append(Smell("brand-mark-missing", route, f"draws no {mark.label} mark ({mark.mark_id}){note}"))
    icons = [_asset_path(h) for h in _icon_hrefs(document)]
    if not any(p in assets and mark.mark_id in marks_drawn(assets[p], context) for p in icons):
        detail = "has no favicon link" if not icons else f"no favicon draws the {mark.label} mark ({', '.join(icons)})"
        smells.append(Smell("brand-favicon-missing", route, detail))
    return smells + _leak_smells(document, route, context)


def brand_mark_smells(
    pages: Mapping[str, str], assets: Mapping[str, bytes], *, product: str,
    context: TenantContext | None = None, mounted: MountedDiscovery | None = None,
) -> tuple[Smell | Finding, ...]:
    """Every brand mark smell across the captured public routes of one product.

    `pages` maps a route path to its captured markup. `assets` maps the URL path of each SVG the
    routes reference (`/brand/mark.svg`) to the exact bytes the origin served for it. `context` is
    the tenant's discovered context and `product` the id of the living product whose surfaces
    these are; its record names the mark every route draws. Each supplied asset is also read for
    retired marks and retired product names, reported under its own path. Returns an empty tuple
    when all pass.
    """
    if mounted is not None:
        return tuple(
            finding for route, markup in pages.items()
            for finding in _mounted_mark(mounted, route, markup, assets, product)
        )
    if context is None:
        raise ValueError("brand gate needs a mounted discovery reader or a legacy context")
    owner = context.product(product)
    if owner.mark_id is None:
        raise ValueError(f"{product} names no brand mark in its products-living-product record")
    mark = context.mark(owner.mark_id)
    smells: list[Smell] = []
    for route, markup in pages.items():
        smells += _route_smells(route, read_page(markup), assets, mark, context)
    for path, body in assets.items():
        smells += _leak_smells(read_page(body.decode("utf-8", "replace")), path, context)
    return ordered(smells)


def _mounted_mark(
    mounted: MountedDiscovery, route: str, markup: str, assets: Mapping[str, bytes], product: str,
) -> list[Finding]:
    selected = mounted.component(markup, route, product, "draws-mark")
    if isinstance(selected, Finding):
        return [selected]
    paths = selected.content.get("paths")
    if selected.content.get("status") != "living" or not isinstance(paths, list) or not paths or not all(
        isinstance(path, str) and normalise_path(path) for path in paths
    ):
        return [selected.finding("insufficient-evidence", "unresolved-mark-geometry", product)]
    expected = frozenset(normalise_path(path) for path in paths)
    document = read_page(markup)
    inline = any(expected <= _paths(e) for e in walk(document) if e.tag == "svg")
    result = []
    asset_urls = (e.attrs.get(attr, "") for e in walk(document) for tag, attr in _REFERENCES if e.tag == tag)
    for role, references, drawn in (
        ("mark", asset_urls, inline),
        ("favicon", _icon_hrefs(document), False),
    ):
        if drawn:
            continue
        resolved = set()
        page_url = urlsplit(selected.observation.route)
        for reference in references:
            if not reference or reference.startswith("#"):
                continue
            try:
                target = urlsplit(urljoin(selected.observation.route, reference))
            except ValueError:
                result.append(selected.finding("insufficient-evidence", f"unresolved-{role}-asset", reference))
                continue
            if (target.scheme, target.netloc) == (page_url.scheme, page_url.netloc):
                resolved.add(urlunsplit(("", "", target.path, target.query, "")))
            else:
                resolved.add(target._replace(fragment="").geturl())
        observations = [
            (path, mounted.asset(route, path, assets[path])) for path in sorted(resolved)
            if path in assets
        ]
        if any(span is not None and expected <= _paths(_svg(assets[path])) for path, span in observations):
            continue
        if len(observations) < len(resolved) or any(span is None for _, span in observations):
            result.append(selected.finding("insufficient-evidence", f"unresolved-{role}-assets", product))
        elif observations:
            result.extend(
                replace(selected.finding("drift", f"brand-{role}-geometry-mismatch", path), observation=span)
                for path, span in observations if span is not None
            )
        else:
            result.append(selected.finding("drift", f"brand-{role}-missing", product))
    return result
