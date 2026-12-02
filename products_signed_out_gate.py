"""Signed-out interactive canvas qualification: browser captures joined to an evidence oracle.

A signed-out visitor's first look at a tenant's canvas is qualified from browser capture artifacts,
never from markup alone. Each artifact is the exact bytes of one `signed-out-capture/1` document a
browser run wrote: the route, the `phase` (`before` any question, or `after` one), the `viewport`
it ran at, its scroll offset, the captured DOM `markup`, the measured `boxes` (CSS pixels relative
to the first viewport) of the stage, the intent field and each island, the id of the
`active_element`, and the `queries` issued during the run. The canvas classes are the tenant's own
(`products-canvas-markup`, `products_tenant_context`); islands carry `data-island` (their key),
`data-domain` (the domain they show) and, once a question lights them, `data-guided="true"`.

The capture's own claims are not proof. Its SHA-256 digest is looked up in an external evidence
oracle, a port the receiving host supplies, which returns that party's independent
`signed-out-observation/1` of the same run: how it observed (`method`), whether the visitor was
signed in, the viewport, which islands it saw in the first viewport, which it saw lit, whether the
intent field held focus, and which queries were answered. A capture the oracle does not attest, or
attests only as a fixture with premarked state, is refused as shipping proof, and so is any
disagreement between capture and oracle.

The canvas qualifies when, at every required viewport, one signed-out run is captured before and
after a question; at both moments graphical islands from at least `min_domains` domains are visible
in the first viewport and the intent field floats over the stage in view; nothing is lit before the
question; and after a tour step and an intent question issued at overlapping times, the intent
field holds focus and the canvas answers both by lighting a strict subset of islands, at least one
in view. A page that falls back to a text-only form, or loses its visual islands, fails closed.
Nothing here fetches, opens a store or starts a process.
"""

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256

from products_page_reading import (
    Element,
    Smell,
    drawn,
    ordered,
    read_page,
    visible_elements,
    walk,
    with_class,
    within,
)
from products_tenant_context import CanvasMarkup, TenantContext

__all__ = (
    "CAPTURE_FORMAT",
    "DEFAULT_VIEWPORTS",
    "OBSERVATION_FORMAT",
    "Oracle",
    "ViewportClass",
    "capture_digest",
    "signed_out_canvas_smells",
)
CAPTURE_FORMAT = "signed-out-capture/1"
OBSERVATION_FORMAT = "signed-out-observation/1"
# The only way of observing that counts as shipping proof: a real browser run of the page.
BROWSER_METHOD = "browser"
PHASES = ("before", "after")
QUERY_KINDS = ("tour", "intent")
GRAPHIC_TAGS = frozenset({"svg", "img", "canvas", "picture", "video"})
TEXT_TYPES = frozenset({"", "text", "search"})
# An island is visible when at least this share of its measured area lies in the first viewport
# and that visible part is at least `MIN_VISIBLE_SIDE` pixels on each side.
MIN_VISIBLE_SHARE = 0.5
MIN_VISIBLE_SIDE = 24.0

Box = tuple[float, float, float, float]
Oracle = Callable[[str], Mapping | None]


@dataclass(frozen=True, slots=True)
class ViewportClass:
    """A viewport size a qualification must run at, by the CSS widths that belong to it."""

    name: str
    min_width: int = 0
    max_width: int | None = None

    def admits(self, width: int) -> bool:
        return width >= self.min_width and (self.max_width is None or width <= self.max_width)


DEFAULT_VIEWPORTS = (ViewportClass("desktop", min_width=1024), ViewportClass("mobile", max_width=480))


def capture_digest(artifact: bytes) -> str:
    """The SHA-256 digest that joins a capture artifact to the oracle's observation of it."""
    return sha256(artifact).hexdigest()


@dataclass(frozen=True, slots=True)
class _Capture:
    digest: str
    run: str
    route: str
    phase: str
    signed_in: bool
    viewport: str
    width: int
    height: int
    scrolled: bool
    document: Element
    stage: Box | None
    intent: Box | None
    islands: Mapping[str, Box]
    active: str | None
    queries: tuple[Mapping, ...]

    @property
    def label(self) -> str:
        return f"{self.viewport} {self.phase}"


class _Malformed(ValueError):
    pass


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _box(value: object, name: str) -> Box | None:
    if value is None:
        return None
    if not isinstance(value, list) or len(value) != 4 or not all(_number(v) for v in value) or min(value[2:]) < 0:
        raise _Malformed(f"box {name} is not [x, y, width, height]")
    return (float(value[0]), float(value[1]), float(value[2]), float(value[3]))


def _text(content: Mapping, key: str) -> str:
    value = content.get(key)
    if not isinstance(value, str) or not value.strip():
        raise _Malformed(f"{key} must be non-empty text")
    return value


def _size(viewport: object) -> tuple[int, int]:
    if not isinstance(viewport, Mapping):
        raise _Malformed("viewport must be an object")
    width, height = viewport.get("width"), viewport.get("height")
    if type(width) is not int or type(height) is not int or width <= 0 or height <= 0:
        raise _Malformed("viewport width and height are positive whole pixels")
    return width, height


def _parse(artifact: bytes) -> _Capture:
    try:
        content = json.loads(artifact.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise _Malformed("the artifact is not JSON") from exc
    if not isinstance(content, Mapping) or content.get("format") != CAPTURE_FORMAT:
        raise _Malformed(f"format must be {CAPTURE_FORMAT}")
    phase = content.get("phase")
    if phase not in PHASES:
        raise _Malformed(f"phase must be one of {', '.join(PHASES)}")
    if not isinstance(content.get("signed_in"), bool):
        raise _Malformed("signed_in must be true or false")
    viewport = content.get("viewport")
    width, height = _size(viewport)
    scroll = content.get("scroll", {"x": 0, "y": 0})
    if not isinstance(scroll, Mapping) or not all(_number(scroll.get(k, 0)) for k in ("x", "y")):
        raise _Malformed("scroll holds x and y offsets")
    boxes = content.get("boxes")
    if not isinstance(boxes, Mapping) or not isinstance(boxes.get("islands", {}), Mapping):
        raise _Malformed("boxes holds the stage, the intent field and the islands")
    islands = {str(k): _box(v, f"islands.{k}") for k, v in boxes.get("islands", {}).items()}
    active = content.get("active_element")
    if active is not None and not isinstance(active, str):
        raise _Malformed("active_element is an element id or null")
    queries = content.get("queries", [])
    if not isinstance(queries, list) or not all(isinstance(q, Mapping) for q in queries):
        raise _Malformed("queries must be a list of objects")
    return _Capture(
        digest=capture_digest(artifact), run=_text(content, "run"), route=_text(content, "route"),
        phase=phase, signed_in=content["signed_in"], viewport=_text(viewport, "name"),
        width=width, height=height, scrolled=bool(scroll.get("x", 0) or scroll.get("y", 0)),
        document=read_page(_text(content, "markup")), stage=_box(boxes.get("stage"), "stage"),
        intent=_box(boxes.get("intent"), "intent"),
        islands={k: v for k, v in islands.items() if v is not None},
        active=active, queries=tuple(queries),
    )


def _visible(box: Box | None, width: int, height: int) -> bool:
    """At least half of the box, and a mark-sized part of it, lies in the first viewport."""
    if box is None:
        return False
    x, y, w, h = box
    seen_w = max(0.0, min(x + w, width) - max(x, 0.0))
    seen_h = max(0.0, min(y + h, height) - max(y, 0.0))
    if w * h <= 0 or seen_w < MIN_VISIBLE_SIDE or seen_h < MIN_VISIBLE_SIDE:
        return False
    return seen_w * seen_h >= MIN_VISIBLE_SHARE * w * h


def _overlaps(a: Box | None, b: Box | None) -> bool:
    if a is None or b is None:
        return False
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def _islands(document: Element, markup: CanvasMarkup) -> list[Element]:
    """Drawn islands inside the map layer; an island hidden in the markup is not on the canvas."""
    return [
        e for layer in with_class(document, markup.layer) for e in visible_elements(layer)
        if markup.island in e.classes and e.attrs.get("data-island")
    ]


def _graphical(island: Element) -> bool:
    """The island draws a picture of its domain, not only words."""
    return any(
        (e.tag in GRAPHIC_TAGS or e.role == "img") and e is not island and drawn(e)
        for e in walk(island)
    )


def _text_fields(document: Element) -> list[Element]:
    return [
        e for e in visible_elements(document)
        if e.tag == "textarea" or e.role == "textbox"
        or (e.tag == "input" and e.attrs.get("type", "").lower() in TEXT_TYPES)
    ]


def _intent_fields(document: Element, markup: CanvasMarkup) -> list[Element]:
    floats = with_class(document, markup.intent_float)
    return [f for f in _text_fields(document) if any(within(f, bar) for bar in floats)]


def _seen_islands(capture: _Capture, markup: CanvasMarkup) -> list[Element]:
    return [
        i for i in _islands(capture.document, markup)
        if _visible(capture.islands.get(i.attrs["data-island"]), capture.width, capture.height)
    ]


def _lit(capture: _Capture, markup: CanvasMarkup) -> set[str]:
    return {i.attrs["data-island"] for i in _islands(capture.document, markup) if i.attrs.get("data-guided") == "true"}


def _canvas_smells(capture: _Capture, route: str, markup: CanvasMarkup, min_domains: int) -> list[Smell]:
    """Graphical multi-domain islands and a floating intent field in the first viewport."""
    document, label = capture.document, capture.label
    smells = []
    if not with_class(document, markup.root):
        smells.append(Smell("canvas-root-missing", route, f"{label}: the capture has no .{markup.root} canvas"))
    seen = _seen_islands(capture, markup)
    pictured = [i for i in seen if _graphical(i)]
    for island in seen:
        if island not in pictured:
            smells.append(Smell("island-not-graphical", route, f"{label}: island {island.attrs['data-island']!r} draws only words"))
    domains = {i.attrs.get("data-domain", "") for i in pictured} - {""}
    if len(domains) < min_domains:
        smells.append(Smell(
            "islands-not-visible", route,
            f"{label}: the first viewport shows {len(pictured)} graphical island(s) from {len(domains)} domain(s); it needs {min_domains}",
        ))
    fields = _text_fields(document)
    intent = _intent_fields(document, markup)
    if not pictured and fields:
        smells.append(Smell("text-only-form", route, f"{label}: the page offers a text form and no visual islands"))
    stray = [f for f in fields if f not in intent and not any(within(f, layer) for layer in with_class(document, markup.layer))]
    if stray and intent:
        smells.append(Smell("intent-bar-not-floating", route, f"{label}: a text field sits outside the floating bar"))
    if not intent:
        smells.append(Smell("intent-bar-missing", route, f"{label}: no intent field floats over the canvas"))
    elif not _visible(capture.intent, capture.width, capture.height):
        smells.append(Smell("intent-bar-offscreen", route, f"{label}: the intent field is not in the first viewport"))
    elif not _overlaps(capture.intent, capture.stage):
        smells.append(Smell("intent-bar-not-floating", route, f"{label}: the intent field does not float over the stage"))
    return smells


def _interval(query: Mapping) -> tuple[float, float] | None:
    start, end = query.get("start_ms"), query.get("end_ms")
    if not _number(start) or not _number(end) or end < start:
        return None
    return float(start), float(end)


def _before_smells(capture: _Capture, route: str, markup: CanvasMarkup) -> list[Smell]:
    smells = []
    if capture.queries:
        smells.append(Smell("before-not-at-rest", route, f"{capture.label}: {len(capture.queries)} query(ies) ran before the capture"))
    lit = _lit(capture, markup)
    if lit:
        smells.append(Smell("premarked-before-query", route, f"{capture.label}: {sorted(lit)} are lit before any question"))
    return smells


def _after_smells(capture: _Capture, before: _Capture | None, route: str, markup: CanvasMarkup) -> list[Smell]:
    label = capture.label
    smells = []
    found = {kind: [q for q in capture.queries if q.get("kind") == kind] for kind in QUERY_KINDS}
    for kind, queries in found.items():
        if not queries:
            smells.append(Smell("query-missing", route, f"{label}: no {kind} query ran"))
    spans = {kind: [s for s in map(_interval, queries) if s is not None] for kind, queries in found.items()}
    if all(found.values()) and not any(
        t[0] <= i[1] and i[0] <= t[1] for t in spans["tour"] for i in spans["intent"]
    ):
        smells.append(Smell("queries-not-simultaneous", route, f"{label}: the tour and the intent query did not overlap"))
    if found["intent"] and not any(isinstance(q.get("text"), str) and q["text"].strip() for q in found["intent"]):
        smells.append(Smell("query-missing", route, f"{label}: the intent query asked nothing"))
    fields = {f.attrs.get("id") for f in _intent_fields(capture.document, markup)} - {None, ""}
    if capture.active is None or capture.active not in fields:
        smells.append(Smell("intent-focus-lost", route, f"{label}: focus is on {capture.active or 'nothing'}, not the intent field"))
    islands = _islands(capture.document, markup)
    lit = _lit(capture, markup)
    if not lit:
        smells.append(Smell("intent-no-response", route, f"{label}: the question lights no island"))
    elif len(lit) == len(islands) and len(islands) > 1:
        smells.append(Smell("guide-highlight-everything", route, f"{label}: the question lights all {len(islands)} islands"))
    elif not {i.attrs["data-island"] for i in _seen_islands(capture, markup)} & lit:
        smells.append(Smell("response-offscreen", route, f"{label}: no lit island is in the first viewport"))
    if before is not None and lit and lit == _lit(before, markup):
        smells.append(Smell("intent-no-response", route, f"{label}: the canvas looks the same as before the question"))
    return smells


def _keys(value: object) -> set[str] | None:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        return None
    return set(value)


def _oracle_smells(capture: _Capture, oracle: Oracle, route: str, markup: CanvasMarkup) -> list[Smell]:
    """The oracle's independent observation of the same bytes agrees with what the capture claims."""
    label = capture.label
    try:
        observed = oracle(capture.digest)
    except (LookupError, OSError, ValueError) as exc:
        return [Smell("oracle-unavailable", route, f"{label}: the evidence oracle failed: {type(exc).__name__}")]
    if observed is None:
        return [Smell("capture-unattested", route, f"{label}: the evidence oracle has no observation of {capture.digest[:12]}")]
    if not isinstance(observed, Mapping) or observed.get("format") != OBSERVATION_FORMAT:
        return [Smell("capture-unattested", route, f"{label}: the oracle's answer is not a {OBSERVATION_FORMAT}")]
    if observed.get("capture_sha256") != capture.digest:
        return [Smell("capture-unattested", route, f"{label}: the oracle observed other bytes")]
    if observed.get("method") != BROWSER_METHOD:
        return [Smell("premarked-only-proof", route, f"{label}: observed as {observed.get('method')!r}, not a browser run")]
    smells = []
    if observed.get("run") != capture.run:
        smells.append(Smell("oracle-disagrees", route, f"{label}: the oracle saw run {observed.get('run')!r}, the capture claims {capture.run!r}"))
    if observed.get("signed_in") is not False:
        smells.append(Smell("capture-signed-in", route, f"{label}: the oracle did not observe a signed-out visitor"))
    try:
        size = _size(observed.get("viewport"))
    except _Malformed:
        size = None
    if size != (capture.width, capture.height):
        smells.append(Smell("oracle-disagrees", route, f"{label}: the oracle saw viewport {size}, the capture claims {(capture.width, capture.height)}"))
    claims = {"visible_islands": {i.attrs["data-island"] for i in _seen_islands(capture, markup)}}
    if capture.phase == "after":
        claims["lit_islands"] = _lit(capture, markup)
    for name, claimed in claims.items():
        seen = _keys(observed.get(name))
        if seen != claimed:
            smells.append(Smell("oracle-disagrees", route, f"{label}: the oracle saw {name} {sorted(seen) if seen is not None else None}, the capture claims {sorted(claimed)}"))
    if capture.phase == "after":
        if observed.get("intent_focused") is not True:
            smells.append(Smell("intent-focus-lost", route, f"{label}: the oracle did not see the intent field hold focus"))
        answered = _keys(observed.get("answered")) or set()
        for kind in QUERY_KINDS:
            if kind not in answered:
                smells.append(Smell("query-unanswered", route, f"{label}: the oracle saw no answer to the {kind} query"))
    return smells


def _pairs(captures: Iterable[_Capture], viewports: Sequence[ViewportClass], route: str) -> tuple[list[tuple[_Capture | None, _Capture | None]], list[Smell]]:
    """One before and one after capture of the same run at each required viewport."""
    smells, pairs = [], []
    by_name = {v.name: v for v in viewports}
    grouped: dict[str, list[_Capture]] = {v.name: [] for v in viewports}
    for capture in captures:
        viewport = by_name.get(capture.viewport)
        if viewport is None:
            continue
        if not viewport.admits(capture.width):
            smells.append(Smell("viewport-mislabeled", route, f"{capture.label}: {capture.width}px wide is not a {viewport.name} viewport"))
            continue
        grouped[viewport.name].append(capture)
    for name, found in grouped.items():
        phases = {phase: [c for c in found if c.phase == phase] for phase in PHASES}
        missing = [phase for phase, cs in phases.items() if not cs]
        if missing:
            smells.append(Smell("viewport-uncaptured", route, f"{name}: no {' or '.join(missing)} capture"))
            pairs.append((next(iter(phases["before"]), None), next(iter(phases["after"]), None)))
            continue
        joined = [(b, a) for b in phases["before"] for a in phases["after"] if a.run == b.run]
        if not joined:
            smells.append(Smell("capture-pair-unjoined", route, f"{name}: the before and after captures come from different runs"))
            joined = [(phases["before"][0], phases["after"][0])]
        pairs.append(joined[0])
    return pairs, smells


def signed_out_canvas_smells(
    artifacts: Iterable[bytes], oracle: Oracle, *, context: TenantContext, route: str | None = None,
    viewports: Sequence[ViewportClass] = DEFAULT_VIEWPORTS, min_domains: int = 2,
) -> tuple[Smell, ...]:
    """Every reason the signed-out canvas does not qualify, from its browser capture artifacts.

    `artifacts` are the exact bytes of the `signed-out-capture/1` documents the browser runs wrote.
    `oracle` is the receiving host's evidence-oracle port: given a capture's SHA-256 digest
    (`capture_digest`), it returns the independent `signed-out-observation/1` of that capture, or
    None when it has none. `context` is the tenant's discovered context; its canvas markup names
    the classes read and, unless `route` is given, the route the captures must be of. `viewports`
    are the viewport sizes the qualification must run at; `min_domains` is how many domains the
    graphical islands in the first viewport must come from. Returns an empty tuple only when every
    required viewport qualifies before and after the question; anything unreadable, unattested or
    missing is a smell, never a pass.
    """
    if not viewports:
        raise ValueError("the signed-out gate needs at least one viewport")
    if min_domains < 1:
        raise ValueError("min_domains must be at least 1")
    markup = context.require_canvas()
    route = markup.route if route is None else route
    smells: list[Smell] = []
    captures: list[_Capture] = []
    for index, artifact in enumerate(artifacts):
        try:
            if not isinstance(artifact, bytes):
                raise _Malformed("the artifact must be the captured bytes")
            captures.append(_parse(artifact))
        except _Malformed as exc:
            smells.append(Smell("capture-malformed", route, f"artifact {index}: {exc}"))
    pairs, pairing = _pairs(captures, viewports, route)
    smells += pairing
    for before, after in pairs:
        for capture in (before, after):
            if capture is None:
                continue
            if capture.route != route:
                smells.append(Smell("capture-off-route", route, f"{capture.label}: captured {capture.route}, not {route}"))
            if capture.signed_in:
                smells.append(Smell("capture-signed-in", route, f"{capture.label}: the visitor was signed in"))
            if capture.scrolled:
                smells.append(Smell("not-first-viewport", route, f"{capture.label}: the page was scrolled before the capture"))
            smells += _canvas_smells(capture, route, markup, min_domains)
            smells += _oracle_smells(capture, oracle, route, markup)
        if before is not None:
            smells += _before_smells(before, route, markup)
        if after is not None:
            smells += _after_smells(after, before, route, markup)
    return ordered(smells)
