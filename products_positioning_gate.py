"""Positioning gate: public copy shows the tenant's positioning pillars and none of its refused framing.

What a tenant's product is positioned on comes from the tenant context (`products_tenant_context`),
discovered from the tenant's mounted communication domain: its `products-positioning` pillars, each
shown when every facet of it appears on the page, and its `products-copy-rule` records of refused
framings (patterns that cast the buyer in a role the positioning rejects) and retired positioning
lines. Copy fails when it uses a refused framing or a retired line, and each positioned route (Home
by default) must show every pillar.

The detectors are deterministic, case-insensitive and match whole words; copy includes accessible
names, the title and description meta tags.
"""

from collections.abc import Iterable, Mapping, Sequence

from products_mounted_discovery import Finding, MountedDiscovery
from products_page_reading import Smell, copy_of, ordered, phrase_hits, read_page
from products_tenant_context import Pillar, TenantContext

__all__ = ("framing_hits", "missing_pillars", "positioning_smells")


def framing_hits(texts: Iterable[str], context: TenantContext) -> list[str]:
    """The phrases that match one of the tenant's refused framings, lower-cased, once each."""
    found = {
        " ".join(match.group(0).split()).lower()
        for text in texts for pattern in context.refused_framings for match in pattern.finditer(text)
    }
    return sorted(found)


def missing_pillars(text: str, pillars: Sequence[Pillar]) -> dict[str, list[str]]:
    """Each pillar the copy does not show, with the facets it lacks."""
    gaps = {pillar.name: [facet for facet, pattern in pillar.facets if not pattern.search(text)] for pillar in pillars}
    return {pillar: facets for pillar, facets in gaps.items() if facets}


def positioning_smells(
    pages: Mapping[str, str], *, context: TenantContext | None = None,
    positioned_routes: Iterable[str] = ("/",), mounted: MountedDiscovery | None = None,
) -> tuple[Smell | Finding, ...]:
    """Every positioning smell across the captured public routes of one product.

    `pages` maps a route path to its captured markup and `context` is the tenant's discovered
    context. Every route refuses the tenant's refused framings and retired positioning lines. Each
    captured route in `positioned_routes` must show all of the tenant's pillars. Returns an empty
    tuple when every route passes.
    """
    positioned = set(positioned_routes)
    if mounted is not None:
        return tuple(
            result for route, markup in pages.items()
            for result in mounted.assess(markup, route, offers=False, require_claim=route in positioned)
        )
    if context is None:
        raise ValueError("positioning gate needs a mounted discovery reader or a legacy context")
    smells: list[Smell] = []
    for route, markup in pages.items():
        copy = copy_of(read_page(markup))
        if hits := framing_hits(copy.split("\n"), context):
            smells.append(Smell("refused-framing", route, f"says {', '.join(map(repr, hits))}"))
        smells += [Smell("retired-positioning-copy", route, f"says {p!r}") for p in phrase_hits(copy, context.retired_lines)]
        if route in positioned:
            smells += [
                Smell("ungrounded-positioning", route, f"does not show {pillar}; missing {', '.join(facets)}")
                for pillar, facets in missing_pillars(copy, context.pillars).items()
            ]
    return ordered(smells)
