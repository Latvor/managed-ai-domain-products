"""Public surface completeness gate for a product's served landing routes.

Reads the captured markup of each public route with the product identity an edition projects
(`identity_projection(...)["identity"]`: `display_name`, `first_mention`, `maker`, `maker_site`)
and the product origin. It refuses demo chips that open nothing, brand hosts and names that do not
match the identity, and retired product names or internal working vocabulary in reader copy.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from urllib.parse import urlsplit

from products_page_reading import (
    LB5_TERMS,
    RETIRED_NAMES,
    Element,
    Smell,
    accessible_name,
    ancestors,
    copy_of,
    is_control,
    ordered,
    phrase_hits,
    read_page,
    segments_of,
    text_of,
    walk,
)

__all__ = ("INTERNAL_JARGON", "RETIRED_NAMES", "public_surface_smells")
# Working vocabulary of the people and agents who build the product; readers never need it.
# Measures the product publishes and defines for readers (graph health terms) are not listed.
INTERNAL_JARGON = (
    ("membus",), ("cw-task",), ("ledger",), ("frontier",), ("namespace",), ("swarm",),
    ("pushscreen",), ("falsifier",), ("prediction-id",), ("lease", "generation"),
    ("epistemic",), ("winwatch",),
)
INTERNAL_IDS = re.compile(r"\b(?:ws-(?:agy|scout)-[a-z0-9-]+|FD-\d{1,3}|LB\d{1,2}|RU\d{1,3}[A-Z]?)\b")
CONTAINERS = frozenset({"ul", "ol", "section", "nav", "div", "aside", "header", "footer"})
# Availability and sample notes. Said once where they apply, they inform; repeated down the page
# they bury the result they qualify (a short label three times, a sentence twice).
DISCLAIMER = re.compile(
    r"\b(?:samples?|illustrative|illustration|planned|fictional|invented|preview"
    r"|not\s+(?:yet\s+)?(?:open|available|live))\b", re.IGNORECASE,
)
TABULAR = frozenset({"table", "thead", "tbody", "tr", "td", "th"})
COMPLETENESS = re.compile(r"\b(?:every|all)\s+(?:of\s+)?(?:our\s+|the\s+)?pages?\b", re.IGNORECASE)


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def _path(path: str) -> str:
    return path if path.endswith("/") else path + "/"


def _chip_name(chip: Element, document: Element) -> str:
    return accessible_name(chip, document) or text_of(chip) or "?"


def _status_beside(chip: Element) -> bool:
    """True when the chip's nearest list or section also says why the chip is off."""
    container = next((a for a in ancestors(chip) if a.tag in CONTAINERS), None)
    return container is not None and any("status" in e.classes for e in walk(container))


def _chip_smells(document: Element, route: str, origin_host: str, published: frozenset[str]) -> list[Smell]:
    ids = {e.attrs["id"] for e in walk(document) if e.attrs.get("id")}
    smells = []
    for chip in (e for e in walk(document) if "chip" in e.classes or "data-chip" in e.attrs):
        name = _chip_name(chip, document)
        if chip.attrs.get("aria-disabled") == "true" or not is_control(chip):
            if chip.attrs.get("aria-disabled") != "true":
                smells.append(Smell("dead-demo-chip", route, f"chip {name!r} is not a link"))
            elif not _status_beside(chip):
                smells.append(Smell("dead-demo-chip", route, f"chip {name!r} is off with no note saying why"))
            continue
        if chip.tag != "a":
            target = chip.attrs.get("aria-controls", "")
            if target not in ids:
                smells.append(Smell("dead-demo-chip", route, f"chip {name!r} controls nothing on the page"))
            continue
        smells += _chip_link_smells(chip.attrs["href"].strip(), name, route, origin_host, published, ids)
    return smells


def _chip_link_smells(
    href: str, name: str, route: str, origin_host: str, published: frozenset[str], ids: set[str]
) -> list[Smell]:
    parts = urlsplit(href)
    if not href or href == "#" or parts.scheme.lower() == "javascript":
        return [Smell("dead-demo-chip", route, f"chip {name!r} links nowhere")]
    if not parts.scheme and not parts.netloc and not parts.path:
        return [] if parts.fragment in ids else [Smell("dead-demo-chip", route, f"chip {name!r} opens a missing #{parts.fragment}")]
    same_origin = not parts.netloc or (parts.hostname or "").lower() == origin_host
    if same_origin and parts.path.startswith("/") and _path(parts.path) not in published:
        return [Smell("dead-demo-chip", route, f"chip {name!r} opens unpublished {parts.path}")]
    return []


def _brand_links(document: Element) -> list[tuple[str, str]]:
    links = [("link", e.attrs.get("href", "")) for e in walk(document) if e.tag == "a" and "href" in e.attrs]
    links += [
        ("canonical", e.attrs.get("href", "")) for e in walk(document)
        if e.tag == "link" and "canonical" in e.attrs.get("rel", "").lower().split()
    ]
    links += [
        ("og:url", e.attrs.get("content", "")) for e in walk(document)
        if e.tag == "meta" and e.attrs.get("property", "").lower() == "og:url"
    ]
    return links


def _host_smells(document: Element, route: str, identity: Mapping, origin_host: str, published: frozenset[str]) -> list[Smell]:
    maker_host = _host(str(identity.get("maker_site", "")))
    product = str(identity.get("display_name", "")).lower()
    smells = []
    for kind, url in _brand_links(document):
        host = _host(url)
        if kind != "link" and host != origin_host:
            smells.append(Smell("brand-host-mismatch", route, f"{kind} names {host or url!r}, not {origin_host}"))
        elif host == maker_host and _path(urlsplit(url).path or "/") in published - {"/"}:
            smells.append(Smell("brand-host-mismatch", route, f"links {url} on {maker_host} for a page {origin_host} serves"))
        elif host and host not in {origin_host, maker_host} and product and product in host:
            smells.append(Smell("brand-host-mismatch", route, f"links {host}, a {product} host that is not {origin_host}"))
    return smells


def _name_smells(document: Element, route: str, identity: Mapping) -> list[Smell]:
    product, maker = str(identity.get("display_name", "")), str(identity.get("maker", ""))
    smells = []
    titles = [text_of(e) for e in walk(document) if e.tag == "title"]
    if not titles or not any(product.lower() in t.lower() for t in titles):
        smells.append(Smell("brand-name-missing", route, f"the page title does not name {product}"))
    copy = copy_of(document)
    for found in re.findall(rf"\b(?i:{re.escape(product)})[^\S\n]+by[^\S\n]+([A-Z][\w.-]*)", copy):
        if found.rstrip(".").lower() != maker.lower():
            smells.append(Smell("brand-maker-mismatch", route, f"says {product} by {found}, not by {maker}"))
    if maker and re.search(rf"\b{re.escape(maker)}[^\S\n]+{re.escape(product)}\b", copy, re.IGNORECASE):
        smells.append(Smell("brand-maker-mismatch", route, f"says {maker} {product}; the first mention is {identity.get('first_mention')}"))
    return smells


def _leak_smells(document: Element, route: str, jargon: Sequence[Sequence[str]], evidence: bool) -> list[Smell]:
    copy = copy_of(document)
    smells = [Smell("retired-name-leak", route, f"says {p!r}") for p in phrase_hits(copy, RETIRED_NAMES + LB5_TERMS)]
    smells += [Smell("internal-jargon-leak", route, f"says {p!r}") for p in phrase_hits(copy, jargon)]
    if not evidence:
        smells += [Smell("internal-jargon-leak", route, f"says {m!r}") for m in INTERNAL_IDS.findall(copy)]
    return smells


def _repeat_smells(document: Element, route: str) -> list[Smell]:
    """A disclaimer repeated down one page, and one link label sent to different places."""
    main = next((e for e in walk(document) if e.tag == "main"), document)
    tables = [e for e in walk(main) if e.tag in TABULAR]
    counts: dict[str, int] = {}
    for segment in segments_of(main, skip=tables):
        if DISCLAIMER.search(segment) and len(segment.split()) >= 2:
            counts[segment] = counts.get(segment, 0) + 1
    smells = [
        Smell("repeated-disclaimer", route, f"says {text!r} {n} times; say it once where it applies")
        for text, n in counts.items() if n >= (2 if len(text.split()) >= 5 else 3)
    ]
    targets: dict[str, set[str]] = {}
    for link in (e for e in walk(document) if e.tag == "a" and e.attrs.get("href", "").strip()):
        name = accessible_name(link, document).lower()
        if name:
            targets.setdefault(name, set()).add(link.attrs["href"].strip())
    smells += [
        Smell("ambiguous-link-label", route, f"{name!r} opens {len(hrefs)} different places")
        for name, hrefs in targets.items() if len(hrefs) > 1
    ]
    return smells


def _not_found_smells(markup: str, route: str, published: frozenset[str], origin_host: str) -> list[Smell]:
    """The error page keeps itself out of search and lists every route it says it lists."""
    document = read_page(markup)
    robots = " ".join(
        e.attrs.get("content", "").lower() for e in walk(document)
        if e.tag == "meta" and e.attrs.get("name", "").lower() == "robots"
    )
    smells = [] if "noindex" in robots else [Smell("not-found-indexable", route, "the error page has no noindex")]
    if COMPLETENESS.search(copy_of(document)):
        linked = {
            _path(parts.path) for parts in (urlsplit(e.attrs["href"].strip()) for e in walk(document) if e.tag == "a" and "href" in e.attrs)
            if (not parts.netloc or (parts.hostname or "").lower() == origin_host) and parts.path.startswith("/")
        }
        missing = sorted(published - linked - {_path(route)})
        if missing:
            smells.append(Smell("not-found-incomplete", route, f"promises every page and omits {', '.join(missing)}"))
    return smells


def _parent_smells(parent_pages: Mapping[str, str], identity: Mapping, origin_host: str) -> list[Smell]:
    """A visitor on the maker's site can reach the product origin."""
    maker_host = _host(str(identity.get("maker_site", ""))) or "maker"
    for markup in parent_pages.values():
        if any(_host(href) == origin_host for kind, href in _brand_links(read_page(markup)) if kind == "link"):
            return []
    return [Smell("parent-link-missing", f"{maker_host}{route}", f"no link to {origin_host}") for route in parent_pages]


def public_surface_smells(
    pages: Mapping[str, str], identity: Mapping, *, origin: str,
    published_routes: Iterable[str] | None = None, evidence_routes: Iterable[str] = (),
    extra_jargon: Sequence[Sequence[str]] = (), not_found: tuple[str, str] | None = None,
    parent_pages: Mapping[str, str] | None = None,
) -> tuple[Smell, ...]:
    """Every completeness smell across the captured public routes of one product.

    `pages` maps a route path to its captured markup. `published_routes` lists every route the
    origin serves (default: the captured ones), so a chip may open a route that was not captured.
    `evidence_routes` are receipt pages whose purpose is to cite the records behind a claim; they
    are exempt from the working-vocabulary check and still refuse retired names. Every route also
    refuses a sample or availability note repeated down the page and one link label that opens
    different places. `not_found` is the `(route, markup)` of the error template: it carries
    `noindex`, and when it promises every page it links every published route. `parent_pages` are
    captured routes of the maker's site; at least one links to the product origin. Returns an
    empty tuple when every route passes.
    """
    origin_host = _host(origin)
    if not origin_host or not identity.get("display_name"):
        raise ValueError("surface gate needs the product origin and the identity display_name")
    published = frozenset(_path(r) for r in (pages if published_routes is None else published_routes))
    evidence = frozenset(_path(r) for r in evidence_routes)
    jargon = INTERNAL_JARGON + tuple(tuple(w) for w in extra_jargon)
    smells: list[Smell] = []
    for route, markup in pages.items():
        document = read_page(markup)
        smells += _chip_smells(document, route, origin_host, published)
        smells += _host_smells(document, route, identity, origin_host, published)
        smells += _name_smells(document, route, identity)
        smells += _leak_smells(document, route, () if _path(route) in evidence else jargon, _path(route) in evidence)
        smells += _repeat_smells(document, route)
    if not_found is not None:
        smells += _not_found_smells(not_found[1], not_found[0], published, origin_host)
    if parent_pages:
        smells += _parent_smells(parent_pages, identity, origin_host)
    if "/" in pages:
        first = str(identity.get("first_mention") or "")
        if first and first.lower() not in copy_of(read_page(pages["/"])).lower():
            smells.append(Smell("brand-first-mention-missing", "/", f"home never says {first}"))
    return ordered(smells)
