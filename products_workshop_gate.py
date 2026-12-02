"""Big-picture scale gate for the Latvor workshop canvas and the pages that present it.

Reads captures in the presentation domain's `LatvorCanvas` markup (`.lvc`, `.lvc-stage`,
`.lvc-layer`, `.lvc-island`, `.lvc-intent-float`) with the attributes this gate defines: the
canvas root's `data-zoom` names the semantic zoom level it draws (`L0` multi-workspace islands,
`L1` domain capabilities, `L2` and `L3` detail); each island carries `data-island` (its key) and
`data-workspace`; an island the intent bar points at carries `data-guided="true"`; the intent
field names the stage it guides with `aria-controls`, and the stage may list the guided island
keys in `data-guides`.

The overview at rest is the big picture: a canvas at L0 or L1 with islands from more than one
workspace, never one task graph. A question asked in the intent bar keeps that level, lights a
strict subset of islands, each of which drills down in one step, and answers by showing rather
than by adding a wall of words. Pages that present the workshop show at least as much as they tell.
"""

import re
from collections.abc import Mapping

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

__all__ = ("BIG_PICTURE_LEVELS", "show_tell_smells", "workshop_scale_smells")
BIG_PICTURE_LEVELS = frozenset({"L0", "L1"})
ZOOM_LEVELS = frozenset({"L0", "L1", "L2", "L3"})
# Task-level marks: a canvas drawing these at rest has regressed to one task graph.
TASK_KIND = re.compile(r"(?:^|[.:/-])(?:task|tasks|subtask|step|todo)(?:$|[.:/-])", re.IGNORECASE)
TASK_CLASS = re.compile(r"(?:^|[-_])(?:task|dag|subtask)(?:[-_](?:graph|node|edge|list|card))?(?:$|[-_])")
# Elements that show the work itself, including a table of recorded output; their own captions
# count as part of the showing.
SHOW_TAGS = frozenset({"img", "picture", "video", "canvas", "svg", "figure", "iframe", "table"})
SHOW_CLASSES = frozenset({"lvc", "demo", "live-demo"})
WORD = re.compile(r"[^\W\d_][\w'’-]*")
MAX_GUIDE_WORDS = 24
MAX_SECTION_TELL = 80
MAX_TELL_PER_SHOW = 150


def _words(text: str) -> int:
    return len(WORD.findall(text))


def _canvas(document: Element) -> Element | None:
    found = with_class(document, "lvc")
    return found[0] if found else None


def _islands(document: Element) -> list[Element]:
    layers = with_class(document, "lvc-layer")
    return [
        e for layer in layers for e in visible_elements(layer)
        if "lvc-island" in e.classes and e.attrs.get("data-island")
    ]


def _level_smells(canvas: Element, route: str, moment: str) -> list[Smell]:
    level = canvas.attrs.get("data-zoom", "").upper()
    if level not in ZOOM_LEVELS:
        return [Smell("zoom-level-unmarked", route, f"the {moment} canvas names no zoom level")]
    if level not in BIG_PICTURE_LEVELS:
        return [Smell("big-picture-lost", route, f"the {moment} canvas is at {level}, not L0 or L1")]
    return []


def _task_marks(document: Element) -> list[Element]:
    return [
        e for layer in with_class(document, "lvc-layer") for e in visible_elements(layer)
        if TASK_KIND.search(e.attrs.get("data-kind", "")) or any(TASK_CLASS.search(c) for c in e.classes)
    ]


def _overview_smells(document: Element, route: str, min_workspaces: int) -> list[Smell]:
    canvas = _canvas(document)
    if canvas is None:
        return [Smell("canvas-root-missing", route, "the overview capture has no Latvor canvas")]
    smells = _level_smells(canvas, route, "overview")
    if canvas.attrs.get("data-view", "canvas") != "canvas":
        smells.append(Smell("overview-not-canvas", route, f"the overview opens as a {canvas.attrs['data-view']}"))
    islands = _islands(document)
    workspaces = {i.attrs.get("data-workspace", "") for i in islands} - {""}
    if len(workspaces) < min_workspaces:
        smells.append(Smell(
            "islands-overview-missing", route,
            f"the overview draws {len(islands)} island(s) from {len(workspaces)} workspace(s); it needs {min_workspaces}",
        ))
    tasks = _task_marks(document)
    if tasks and len(tasks) >= len(islands):
        smells.append(Smell("task-graph-overview", route, f"the overview draws {len(tasks)} task marks for {len(islands)} islands"))
    return smells


def _chrome_words(document: Element) -> int:
    """Words drawn outside the map, the header and the intent bar: the canvas's told answer."""
    skip = [*with_class(document, "lvc-layer"), *with_class(document, "lvc-header"), *with_class(document, "lvc-intent-float")]
    canvas = _canvas(document)
    return _words(text_of(canvas, skip=skip)) if canvas is not None else 0


def _binding_smells(document: Element, route: str) -> list[Smell]:
    """The intent field names the stage it guides."""
    stages = {e.attrs.get("id") for e in with_class(document, "lvc-stage")} - {None, ""}
    fields = [
        e for f in with_class(document, "lvc-intent-float") for e in walk(f)
        if e.tag == "textarea" or e.role == "textbox" or e.tag == "input"
    ]
    if not fields:
        return [Smell("intent-bar-missing", route, "no intent field floats over the canvas")]
    if not any(set(f.attrs.get("aria-controls", "").split()) & stages for f in fields):
        return [Smell("intent-canvas-unbound", route, "the intent field controls no canvas stage")]
    return []


def _guide_smells(document: Element, route: str, overview_words: int) -> list[Smell]:
    canvas = _canvas(document)
    if canvas is None:
        return [Smell("canvas-root-missing", route, "the guided capture has no Latvor canvas")]
    smells = _level_smells(canvas, route, "guided")
    islands = _islands(document)
    guided = [i for i in islands if i.attrs.get("data-guided") == "true"]
    if not guided:
        smells.append(Smell("guide-highlight-missing", route, "the question lights no island"))
    elif len(guided) == len(islands) and len(islands) > 1:
        smells.append(Smell("guide-highlight-everything", route, f"the question lights all {len(islands)} islands"))
    for island in guided:
        if not any(is_control(e) for e in walk(island)):
            smells.append(Smell("guide-drill-missing", route, f"guided island {island.attrs['data-island']!r} does not open"))
    listed = {k for s in with_class(document, "lvc-stage") for k in s.attrs.get("data-guides", "").split()}
    lit = {i.attrs["data-island"] for i in guided}
    if listed and listed != lit:
        smells.append(Smell("guide-binding-mismatch", route, f"the stage guides {sorted(listed)}, the canvas lights {sorted(lit)}"))
    added = _chrome_words(document) - overview_words
    if added > MAX_GUIDE_WORDS:
        smells.append(Smell("guide-told-not-shown", route, f"the answer adds {added} words of chrome instead of showing"))
    return smells


def workshop_scale_smells(
    overview: str, guided: str | None = None, *, route: str = "/atlas/", min_workspaces: int = 2,
) -> tuple[Smell, ...]:
    """Every big-picture smell in a capture of the canvas at rest and one after an intent question.

    `overview` is the canvas as it first opens; `guided` is the same canvas after a question such
    as "why is it held up?" was sent from the intent bar. `min_workspaces` is how many workspaces
    the overview's islands must come from. Returns an empty tuple when both captures pass.
    """
    at_rest = read_page(overview)
    smells = _overview_smells(at_rest, route, min_workspaces) + _binding_smells(at_rest, route)
    if guided is not None:
        asked = read_page(guided)
        smells += _binding_smells(asked, route) + _guide_smells(asked, route, _chrome_words(at_rest))
    return ordered(smells)


def _shows(node: Element) -> list[Element]:
    """Outermost drawn elements that show the work; icons inside controls do not count."""
    found = [
        e for e in visible_elements(node)
        if (e.tag in SHOW_TAGS or e.classes & SHOW_CLASSES or e.role == "img")
        and not any(is_control(a) for a in ancestors(e)) and e.attrs.get("aria-hidden") != "true"
    ]
    return [e for e in found if not any(within(e, other) for other in found if other is not e)]


def _section_smells(main: Element, route: str) -> list[Smell]:
    smells = []
    sections = [e for e in walk(main) if e.tag in {"section", "article"}]
    for section in sections:
        if any(s is not section and within(s, section) for s in sections):
            continue
        told = _words(text_of(section, skip=_shows(section)))
        if told > MAX_SECTION_TELL and not _shows(section):
            heading = next((text_of(h) for h in walk(section) if h.tag in {"h1", "h2", "h3"}), "a section")
            smells.append(Smell("tell-without-show", route, f"{heading[:60]!r} tells {told} words and shows nothing"))
    return smells


def show_tell_smells(pages: Mapping[str, str]) -> tuple[Smell, ...]:
    """Show-versus-tell balance on each captured page that presents the workshop.

    Every page shows the work at least once, no innermost section tells more than
    `MAX_SECTION_TELL` words without showing anything, and the page tells no more than
    `MAX_TELL_PER_SHOW` words for each thing it shows. Returns an empty tuple when every page passes.
    """
    smells: list[Smell] = []
    for route, markup in pages.items():
        document = read_page(markup)
        main = next((e for e in walk(document) if e.tag == "main"), document)
        shows = _shows(main)
        told = _words(text_of(main, skip=shows))
        if not shows:
            smells.append(Smell("show-missing", route, f"tells {told} words and shows nothing"))
        elif told > MAX_TELL_PER_SHOW * len(shows):
            smells.append(Smell("tell-heavy-page", route, f"tells {told} words for {len(shows)} things shown"))
        smells += _section_smells(main, route)
    return ordered(smells)
