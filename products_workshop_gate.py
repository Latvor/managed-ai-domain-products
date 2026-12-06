"""Tenant-parameterized big-picture scale observations for a tenant's workshop canvas.

Reads captures in the tenant's canvas markup (`products-canvas-markup` in `products_tenant_context`).
Zoom level defaults and show-versus-tell word budgets are tenant-parameterized via
`WorkshopObservationPolicy` rather than frozen as single-tenant hard gates, and
`observe_workshop_scale` emits a typed non-gating observation.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass

from products_page_reading import (
    Element,
    Smell,
    ancestors,
    is_control,
    ordered,
    read_page,
    text_of,
    visible_elements,
    walk,
    with_class,
    within,
)
from products_tenant_context import CanvasMarkup, TenantContext

__all__ = (
    "BIG_PICTURE_LEVELS",
    "WorkshopObservationPolicy",
    "observe_workshop_scale",
    "show_tell_smells",
    "workshop_scale_smells",
)
BIG_PICTURE_LEVELS = frozenset({"L0", "L1"})
ZOOM_LEVELS = frozenset({"L0", "L1", "L2", "L3"})
# Task-level marks: a canvas drawing these at rest has regressed to one task graph.
TASK_KIND = re.compile(r"(?:^|[.:/-])(?:task|tasks|subtask|step|todo)(?:$|[.:/-])", re.IGNORECASE)
TASK_CLASS = re.compile(r"(?:^|[-_])(?:task|dag|subtask)(?:[-_](?:graph|node|edge|list|card))?(?:$|[-_])")
# Elements that show the work itself, including a table of recorded output; their own captions
# count as part of the showing.
SHOW_TAGS = frozenset({"img", "picture", "video", "canvas", "svg", "figure", "iframe", "table"})
SHOW_CLASSES = frozenset({"demo", "live-demo"})
WORD = re.compile(r"[^\W\d_][\w'’-]*")
MAX_GUIDE_WORDS = 24
MAX_SECTION_TELL = 80
MAX_TELL_PER_SHOW = 150


@dataclass(frozen=True)
class WorkshopObservationPolicy:
    """Tenant-parameterized scale and show-versus-tell thresholds."""

    big_picture_levels: frozenset[str] = BIG_PICTURE_LEVELS
    zoom_levels: frozenset[str] = ZOOM_LEVELS
    max_guide_words: int = MAX_GUIDE_WORDS
    max_section_tell: int = MAX_SECTION_TELL
    max_tell_per_show: int = MAX_TELL_PER_SHOW


def _words(text: str) -> int:
    return len(WORD.findall(text))


def _canvas(document: Element, markup: CanvasMarkup) -> Element | None:
    found = with_class(document, markup.root)
    return found[0] if found else None


def _islands(document: Element, markup: CanvasMarkup) -> list[Element]:
    layers = with_class(document, markup.layer)
    return [
        e for layer in layers for e in visible_elements(layer)
        if markup.island in e.classes and e.attrs.get("data-island")
    ]


def _level_smells(
    canvas: Element, route: str, moment: str, policy: WorkshopObservationPolicy
) -> list[Smell]:
    level = canvas.attrs.get("data-zoom", "").upper()
    if level not in policy.zoom_levels:
        return [Smell("zoom-level-unmarked", route, f"the {moment} canvas names no zoom level")]
    if level not in policy.big_picture_levels:
        return [Smell("big-picture-lost", route, f"the {moment} canvas is at {level}, not {sorted(policy.big_picture_levels)}")]
    return []


def _task_marks(document: Element, markup: CanvasMarkup) -> list[Element]:
    return [
        e for layer in with_class(document, markup.layer) for e in visible_elements(layer)
        if TASK_KIND.search(e.attrs.get("data-kind", "")) or any(TASK_CLASS.search(c) for c in e.classes)
    ]


def _overview_smells(
    document: Element, route: str, min_workspaces: int, markup: CanvasMarkup, policy: WorkshopObservationPolicy
) -> list[Smell]:
    canvas = _canvas(document, markup)
    if canvas is None:
        return [Smell("canvas-root-missing", route, f"the overview capture has no .{markup.root} canvas")]
    smells = _level_smells(canvas, route, "overview", policy)
    if canvas.attrs.get("data-view", "canvas") != "canvas":
        smells.append(Smell("overview-not-canvas", route, f"the overview opens as a {canvas.attrs['data-view']}"))
    islands = _islands(document, markup)
    workspaces = {i.attrs.get("data-workspace", "") for i in islands} - {""}
    if len(workspaces) < min_workspaces:
        smells.append(Smell(
            "islands-overview-missing", route,
            f"the overview draws {len(islands)} island(s) from {len(workspaces)} workspace(s); it needs {min_workspaces}",
        ))
    tasks = _task_marks(document, markup)
    if tasks and len(tasks) >= len(islands):
        smells.append(Smell("task-graph-overview", route, f"the overview draws {len(tasks)} task marks for {len(islands)} islands"))
    return smells


def _chrome_words(document: Element, markup: CanvasMarkup) -> int:
    """Words drawn outside the map, the header and the intent bar: the canvas's told answer."""
    skip = [e for name in (markup.layer, markup.header, markup.intent_float) for e in with_class(document, name)]
    canvas = _canvas(document, markup)
    return _words(text_of(canvas, skip=skip)) if canvas is not None else 0


def _binding_smells(document: Element, route: str, markup: CanvasMarkup) -> list[Smell]:
    """The intent field names the stage it guides."""
    stages = {e.attrs.get("id") for e in with_class(document, markup.stage)} - {None, ""}
    fields = [
        e for f in with_class(document, markup.intent_float) for e in walk(f)
        if e.tag == "textarea" or e.role == "textbox" or e.tag == "input"
    ]
    if not fields:
        return [Smell("intent-bar-missing", route, "no intent field floats over the canvas")]
    if not any(set(f.attrs.get("aria-controls", "").split()) & stages for f in fields):
        return [Smell("intent-canvas-unbound", route, "the intent field controls no canvas stage")]
    return []


def _guide_smells(
    document: Element, route: str, overview_words: int, markup: CanvasMarkup, policy: WorkshopObservationPolicy
) -> list[Smell]:
    canvas = _canvas(document, markup)
    if canvas is None:
        return [Smell("canvas-root-missing", route, f"the guided capture has no .{markup.root} canvas")]
    smells = _level_smells(canvas, route, "guided", policy)
    islands = _islands(document, markup)
    guided = [i for i in islands if i.attrs.get("data-guided") == "true"]
    if not guided:
        smells.append(Smell("guide-highlight-missing", route, "the question lights no island"))
    elif len(guided) == len(islands) and len(islands) > 1:
        smells.append(Smell("guide-highlight-everything", route, f"the question lights all {len(islands)} islands"))
    for island in guided:
        if not any(is_control(e) for e in walk(island)):
            smells.append(Smell("guide-drill-missing", route, f"guided island {island.attrs['data-island']!r} does not open"))
    listed = {k for s in with_class(document, markup.stage) for k in s.attrs.get("data-guides", "").split()}
    lit = {i.attrs["data-island"] for i in guided}
    if listed and listed != lit:
        smells.append(Smell("guide-binding-mismatch", route, f"the stage guides {sorted(listed)}, the canvas lights {sorted(lit)}"))
    added = _chrome_words(document, markup) - overview_words
    if added > policy.max_guide_words:
        smells.append(Smell("guide-told-not-shown", route, f"the answer adds {added} words of chrome instead of showing"))
    return smells


def workshop_scale_smells(
    overview: str, guided: str | None = None, *, context: TenantContext, route: str | None = None,
    min_workspaces: int = 2, policy: WorkshopObservationPolicy | None = None,
) -> tuple[Smell, ...]:
    """Emit tenant-parameterized non-gating big-picture observations for canvas captures."""
    eff = policy or WorkshopObservationPolicy()
    markup = context.require_canvas()
    route = markup.route if route is None else route
    at_rest = read_page(overview)
    smells = _overview_smells(at_rest, route, min_workspaces, markup, eff) + _binding_smells(at_rest, route, markup)
    if guided is not None:
        asked = read_page(guided)
        smells += _binding_smells(asked, route, markup)
        smells += _guide_smells(asked, route, _chrome_words(at_rest, markup), markup, eff)
    return ordered(smells)


def observe_workshop_scale(
    overview: str, guided: str | None = None, *, context: TenantContext, route: str | None = None,
    min_workspaces: int = 2, policy: WorkshopObservationPolicy | None = None,
) -> dict[str, object]:
    """Emit a typed non-gating observation envelope for workshop canvas scale."""
    findings = workshop_scale_smells(
        overview, guided, context=context, route=route, min_workspaces=min_workspaces, policy=policy
    )
    return {
        "mode": "observation",
        "observation_count": len(findings),
        "observations": [
            {"code": item.code, "route": item.route, "detail": item.detail} for item in findings
        ],
        "schema": "products-workshop-scale-observation/1",
    }


def _shows(node: Element, show_classes: frozenset[str]) -> list[Element]:
    """Outermost drawn elements that show the work; icons inside controls do not count."""
    found = [
        e for e in visible_elements(node)
        if (e.tag in SHOW_TAGS or e.classes & show_classes or e.role == "img")
        and not any(is_control(a) for a in ancestors(e)) and e.attrs.get("aria-hidden") != "true"
    ]
    return [e for e in found if not any(within(e, other) for other in found if other is not e)]


def _section_smells(
    main: Element, route: str, show_classes: frozenset[str], policy: WorkshopObservationPolicy
) -> list[Smell]:
    smells = []
    sections = [e for e in walk(main) if e.tag in {"section", "article"}]
    for section in sections:
        if any(s is not section and within(s, section) for s in sections):
            continue
        shown = _shows(section, show_classes)
        told = _words(text_of(section, skip=shown))
        if told > policy.max_section_tell and not shown:
            heading = next((text_of(h) for h in walk(section) if h.tag in {"h1", "h2", "h3"}), "a section")
            smells.append(Smell("tell-without-show", route, f"{heading[:60]!r} tells {told} words and shows nothing"))
    return smells


def show_tell_smells(
    pages: Mapping[str, str], *, context: TenantContext | None = None,
    policy: WorkshopObservationPolicy | None = None,
) -> tuple[Smell, ...]:
    """Emit tenant-parameterized show-versus-tell balance observations for workshop pages."""
    eff = policy or WorkshopObservationPolicy()
    show_classes = SHOW_CLASSES
    if context is not None and context.canvas is not None:
        show_classes = show_classes | {context.canvas.root}
    smells: list[Smell] = []
    for route, markup in pages.items():
        document = read_page(markup)
        main = next((e for e in walk(document) if e.tag == "main"), document)
        shows = _shows(main, show_classes)
        told = _words(text_of(main, skip=shows))
        if not shows:
            smells.append(Smell("show-missing", route, f"tells {told} words and shows nothing"))
        elif told > eff.max_tell_per_show * len(shows):
            smells.append(Smell("tell-heavy-page", route, f"tells {told} words for {len(shows)} things shown"))
        smells += _section_smells(main, route, show_classes, eff)
    return ordered(smells)
