"""Positioning gate: public copy sells goal-driven autonomous execution and visual exploration.

The product is positioned on two pillars a buyer can check on the page: agents carry a goal to
done on their own, and the buyer explores their live work visually. Copy fails when it casts the
buyer as the supervisor who coaches, nudges or rescues a stalled agent, or reuses retired
positioning lines. Each positioned route (Home by default) must also name both pillars.

The detectors are deterministic, case-insensitive and match whole words; the same supervision
vocabulary is refused by the Communication domain's positioning rules.
"""

import re
from collections.abc import Iterable, Mapping

from products_page_reading import Smell, copy_of, ordered, phrase_hits, read_page

_I = re.IGNORECASE
_DET = r"(?:(?:a|an|the|your|each|every|any|that|this|one)\s+)?"
_ADJ = r"(?:[a-z’'-]+\s+)?"
_AGENT = r"agents?\b"
_SUPERVISE = (
    "nudge", "nudges", "nudged", "nudging", "coach", "coaches", "coached", "coaching", "babysit",
    "babysits", "babysitting", "hand-hold", "hand-holds", "hand-holding", "micromanage",
    "micromanages", "micromanaging", "steer", "steers", "steering",
)
# Each pattern casts the buyer as the operator who rescues or directs a stalled agent instead of
# setting a goal and reading the outcome.
MICROMANAGEMENT_PATTERNS = (
    re.compile(rf"\btell(?:s|ing)?\s+{_DET}{_ADJ}{_AGENT}\s+what\s+to\s+(?:try|do)\b", _I),
    re.compile(r"\bwhat\s+to\s+try\s+next\b", _I),
    re.compile(r"\b(?:stuck|stalled|struggling|confused)\s+agents?\b", _I),
    re.compile(r"\bagents?\s+(?:gets?|got|are|is|becomes?)\s+(?:stuck|stalled|lost)\b", _I),
    re.compile(rf"\b(?:unstick|unsticks|unblock|unblocks|rescue|rescues)\s+{_DET}{_ADJ}{_AGENT}", _I),
    re.compile(rf"\b(?:{'|'.join(_SUPERVISE)})\s+{_DET}{_ADJ}{_AGENT}", _I),
)
# Retired positioning lines the site no longer prints. The next-step coaching line is refused by
# the micromanagement patterns above, so no source line carries it verbatim.
RETIRED_LINES = (("say", "what", "you", "want"), ("cold", "resume"))
PILLARS = {
    "goal-driven autonomous execution": {
        "goal": r"goals?|goal-driven|objectives?",
        "autonomous": (
            r"autonomous(?:ly)?|on\s+(?:their|its)\s+own|by\s+themselves|unattended"
            r"|without\s+(?:supervision|hand-holding|babysitting)"
        ),
    },
    "visual exploration": {
        "visual": r"visual(?:ly)?|visuali[sz]e[sd]?|maps?|canvas(?:es)?|atlas(?:es)?|see|watch(?:es)?",
        "exploration": r"explor(?:e|es|ed|ing|ation)|brows(?:e|es|ing)|inspect(?:s|ing)?|zoom(?:s|ing)?|navigat(?:e|es|ing)",
    },
}
_FACETS = {
    facet: re.compile(rf"(?<![A-Za-z0-9])(?:{body})(?![A-Za-z0-9])", _I)
    for facets in PILLARS.values() for facet, body in facets.items()
}


def micromanagement_hits(texts: Iterable[str]) -> list[str]:
    """The phrases that cast the buyer as the supervisor of stalled agents, lower-cased, once each."""
    found = {
        " ".join(match.group(0).split()).lower()
        for text in texts for pattern in MICROMANAGEMENT_PATTERNS for match in pattern.finditer(text)
    }
    return sorted(found)


def missing_pillars(text: str) -> dict[str, list[str]]:
    """Each pillar the copy does not show, with the facets it lacks."""
    gaps = {
        pillar: [facet for facet in facets if not _FACETS[facet].search(text)]
        for pillar, facets in PILLARS.items()
    }
    return {pillar: facets for pillar, facets in gaps.items() if facets}


def positioning_smells(pages: Mapping[str, str], *, positioned_routes: Iterable[str] = ("/",)) -> tuple[Smell, ...]:
    """Every positioning smell across the captured public routes of one product.

    `pages` maps a route path to its captured markup; copy includes accessible names, the title
    and description meta tags. Every route refuses micromanagement framing and retired positioning
    lines. Each captured route in `positioned_routes` must show both pillars. Returns an empty
    tuple when every route passes.
    """
    positioned = set(positioned_routes)
    smells: list[Smell] = []
    for route, markup in pages.items():
        copy = copy_of(read_page(markup))
        lines = copy.split("\n")
        if hits := micromanagement_hits(lines):
            smells.append(Smell("micromanagement-framing", route, f"says {', '.join(map(repr, hits))}"))
        smells += [Smell("retired-positioning-copy", route, f"says {p!r}") for p in phrase_hits(copy, RETIRED_LINES)]
        if route in positioned:
            smells += [
                Smell("ungrounded-positioning", route, f"does not show {pillar}; missing {', '.join(facets)}")
                for pillar, facets in missing_pillars(copy).items()
            ]
    return ordered(smells)
