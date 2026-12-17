"""Truthful apex goal affordance: the goal input a page shows is a live, keyboard-operable handoff.

The apex of a product, its home route or its canvas, invites the visitor to state a goal. That
invitation is truthful only when what looks like a goal input is one. `objective_affordance_smells`
reads captured markup:

- The goal field is the drawn text field (`input` of type text or search, `textarea`, `textbox`
  role or editable element) that carries `data-goal`, or, with a tenant context that has canvas
  markup, sits in the canvas intent float. There is exactly one.
- It has an accessible name of its own (a placeholder is not a name), takes keyboard focus, is not
  disabled or read-only, sits in a `form` with a submit control, and names its handoff target with
  the form `action` or `data-handoff`. With `live_routes` the target is a live route.
- A preserved example is a control with `data-example`: its visible text shows the goal it hands
  off, it names the goal field it fills (`aria-controls` or `data-fills`) and, with
  `live_capabilities`, its `data-capability` is live.
- A picture of a goal input (`figure`, `img`, `svg`, `picture`, `canvas` or `role="img"` that
  carries `data-illustration`, input-like class names or typing cues) is clearly static: it holds
  no control or focus stop, is labelled, and shows no caret, placeholder or typing invitation.
- Nothing else looks like a goal input: an element that is not a field carries no placeholder,
  and no input-styled element invites typing while accepting none.

`objective_handoff_report` scores a `objective-handoff-trial/1`: participants at each required viewport take
one of the compared routes (for example typing the goal, or activating the preserved example)
toward a named result. Per viewport and route it counts wrong first activations (including
activations of the static illustration) and recovered results, and keeps the fastest route that is
accurate at every viewport. Nothing here fetches, opens a store or starts a process.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from statistics import median
from urllib.parse import urlsplit

from products_page_reading import (
    Element,
    Smell,
    accessible_name,
    ancestors,
    drawn,
    is_control,
    ordered,
    read_page,
    text_of,
    visible_elements,
    walk,
    with_class,
    within,
)
from products_signed_out_gate import DEFAULT_VIEWPORTS, ViewportClass
from products_tenant_context import TenantContext

__all__ = (
    "TARGETS",
    "TRIAL_FORMAT",
    "GoalHandoffReport",
    "RouteResult",
    "objective_affordance_smells",
    "objective_handoff_report",
)
TRIAL_FORMAT = "objective-handoff-trial/1"
TARGETS = ("goal", "example", "illustration", "other")
ROUTE_TARGETS = frozenset({"goal", "example"})
TEXT_TYPES = frozenset({"", "text", "search"})
PICTURE_TAGS = frozenset({"figure", "img", "svg", "picture", "canvas"})
SUBMIT_TYPES = frozenset({"submit", "image"})
# Class-name words that style an element as a text input.
_INPUT_LOOK = re.compile(r"(?:^|[-_])(?:input|prompt|composer|searchbox|textbox|textfield)(?:$|[-_])", re.IGNORECASE)
# Words and glyphs that invite the reader to type into what they see.
_TYPING_CUE = re.compile(
    r"\b(?:type|enter|ask|describe|tell\s+us|start\s+typing|press\s+enter|what\s+do\s+you\s+want)\b|[|▍▌█]\s*$",
    re.IGNORECASE,
)
_CARET = re.compile(r"(?:^|[-_])(?:caret|cursor|blink(?:ing)?)(?:$|[-_])", re.IGNORECASE)


def _normal(text: object) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().strip("\"'“”‘’").casefold()


def _editable(node: Element) -> bool:
    return "contenteditable" in node.attrs and node.attrs["contenteditable"].lower() in {"", "true", "plaintext-only"}


def _text_field(node: Element) -> bool:
    if node.tag == "input":
        return node.attrs.get("type", "").lower() in TEXT_TYPES
    return node.tag == "textarea" or node.role in {"textbox", "searchbox"} or _editable(node)


def _picture(node: Element) -> bool:
    return node.tag in PICTURE_TAGS or node.role == "img"


def _looks_like_input(node: Element) -> bool:
    return any(_INPUT_LOOK.search(c) for c in node.classes)


def _focusable(node: Element) -> bool:
    tabindex = node.attrs.get("tabindex", "").strip()
    return (tabindex.lstrip("-").isdigit() and int(tabindex) >= 0) or _editable(node)


def _goal_fields(document: Element, context: TenantContext | None) -> list[Element]:
    floats = with_class(document, context.canvas.intent_float) if context is not None and context.canvas else []
    return [
        e for e in visible_elements(document)
        if _text_field(e) and ("data-goal" in e.attrs or any(within(e, f) for f in floats))
    ]


def _dead(field: Element) -> bool:
    attrs = field.attrs
    return (
        "disabled" in attrs or "readonly" in attrs or attrs.get("aria-disabled") == "true"
        or attrs.get("aria-readonly") == "true" or attrs.get("contenteditable", "").lower() == "false"
    )


def _form(field: Element) -> Element | None:
    return next((a for a in ancestors(field) if a.tag == "form"), None)


def _submits(form: Element) -> bool:
    for e in visible_elements(form):
        if "disabled" in e.attrs or e.attrs.get("aria-disabled") == "true":
            continue
        if e.tag == "button" and e.attrs.get("type", "submit").lower() == "submit":
            return True
        if e.tag == "input" and e.attrs.get("type", "").lower() in SUBMIT_TYPES:
            return True
    return False


def _target(field: Element, form: Element | None) -> str | None:
    for node in (field, form):
        if node is not None:
            for attr in ("data-handoff", "action"):
                if node.attrs.get(attr, "").strip():
                    return node.attrs[attr].strip()
    return None


def _field_smells(field: Element, document: Element, route: str, live_routes: frozenset[str] | None) -> list[Smell]:
    label = field.attrs.get("id") or field.tag
    if _dead(field):
        return [Smell("dead-objective-prompt", route, f"goal field {label} invites a goal but accepts no input")]
    smells = []
    name = accessible_name(field, document)
    if not name or name == re.sub(r"\s+", " ", field.attrs.get("placeholder", "")).strip():
        smells.append(Smell("objective-field-unnamed", route, f"goal field {label} has no name beyond its placeholder"))
    if field.attrs.get("tabindex", "").strip().startswith("-"):
        smells.append(Smell("objective-not-keyboard-operable", route, f"goal field {label} is taken out of the tab order"))
    form = _form(field)
    if form is None or not _submits(form):
        smells.append(Smell("objective-submit-missing", route, f"goal field {label} has no form submit to hand the goal off"))
    target = _target(field, form)
    if target is None:
        smells.append(Smell("objective-handoff-missing", route, f"goal field {label} names no handoff target"))
    elif live_routes is not None and (urlsplit(target).path or "/") not in live_routes:
        smells.append(Smell("objective-handoff-dead", route, f"goal field {label} hands off to {target}, which is not live"))
    return smells


def _example_smells(
    example: Element, goal_ids: frozenset[str], route: str, live_capabilities: frozenset[str] | None,
) -> list[Smell]:
    goal = example.attrs.get("data-example", "")
    smells = []
    if not is_control(example):
        return [Smell("dead-objective-prompt", route, f"example {goal!r} looks selectable but is not a control")]
    if not _normal(goal) or _normal(goal) not in _normal(text_of(example)):
        smells.append(Smell("example-text-mismatch", route, f"example hands off {goal!r} but shows {text_of(example)!r}"))
    bound = set(example.attrs.get("aria-controls", "").split()) | set(example.attrs.get("data-fills", "").split())
    if not bound & goal_ids:
        smells.append(Smell("example-unbound", route, f"example {goal!r} names no goal field it fills"))
    if live_capabilities is not None:
        capability = example.attrs.get("data-capability", "").strip()
        if not capability:
            smells.append(Smell("example-capability-unstated", route, f"example {goal!r} names no capability"))
        elif capability not in live_capabilities:
            smells.append(Smell("example-capability-not-live", route, f"example {goal!r} needs {capability}, which is not live"))
    return smells


def _illustration(node: Element) -> bool:
    """A picture that depicts a goal input rather than a picture of something else."""
    if not _picture(node):
        return False
    if "data-illustration" in node.attrs or any(_looks_like_input(e) for e in walk(node)):
        return True
    labels = [node.attrs.get(a, "") for a in ("alt", "aria-label")]
    return any(_TYPING_CUE.search(t) for t in [text_of(node), *labels] if t)


def _labelled(node: Element) -> bool:
    if node.tag == "img":
        return bool(node.attrs.get("alt", "").strip())
    if node.attrs.get("aria-label", "").strip() or node.attrs.get("aria-labelledby", "").strip():
        return True
    return any(e.tag in {"figcaption", "title"} and text_of(e, drawn_only=False) for e in walk(node))


def _illustration_smells(picture: Element, route: str) -> list[Smell]:
    label = picture.attrs.get("id") or picture.tag
    smells = []
    inside = [e for e in walk(picture) if e is not picture]
    if any(is_control(e) or _text_field(e) or _focusable(e) for e in [picture, *inside]):
        smells.append(Smell("illustration-interactive", route, f"illustration {label} holds a control or a focus stop"))
    if not _labelled(picture):
        smells.append(Smell("illustration-unlabelled", route, f"illustration {label} is not labelled as a picture"))
    caption = [e for e in walk(picture) if e.tag in {"figcaption", "title"}]
    shown = text_of(picture, skip=caption)
    style = re.sub(r"\s+", "", " ".join(e.attrs.get("style", "") for e in walk(picture)).lower())
    if (
        _TYPING_CUE.search(shown) or any("placeholder" in e.attrs or "aria-placeholder" in e.attrs for e in walk(picture))
        or any(_CARET.search(c) for e in walk(picture) for c in e.classes)
        or "cursor:text" in style or "cursor:pointer" in style
    ):
        smells.append(Smell("illustration-mimics-input", route, f"illustration {label} shows a caret, placeholder or typing cue"))
    return smells


def objective_affordance_smells(
    markup: str, *, route: str = "/", context: TenantContext | None = None,
    live_routes: Iterable[str] | None = None, live_capabilities: Iterable[str] | None = None,
) -> tuple[Smell, ...]:
    """Every way the apex goal affordance in one captured page is not truthful.

    `markup` is the captured page; smells are reported under `route`. `context` adds the tenant's
    canvas intent float as a place goal fields live. `live_routes` are the paths a goal may be handed
    off to and `live_capabilities` the capability ids an example may need; when omitted those checks
    are skipped. Returns an empty tuple when the page passes.
    """
    document = read_page(markup)
    routes = frozenset(live_routes) if live_routes is not None else None
    capabilities = frozenset(live_capabilities) if live_capabilities is not None else None
    smells: list[Smell] = []
    fields = _goal_fields(document, context)
    if not fields:
        smells.append(Smell("objective-field-missing", route, "the page offers no goal field"))
    elif len(fields) > 1:
        smells.append(Smell("objective-field-ambiguous", route, f"the page offers {len(fields)} goal fields"))
    for field in fields:
        smells += _field_smells(field, document, route, routes)
    goal_ids = frozenset(f.attrs["id"] for f in fields if f.attrs.get("id"))
    pictures = [e for e in visible_elements(document) if _illustration(e)]
    outermost = [p for p in pictures if not any(a in pictures for a in ancestors(p))]
    for picture in outermost:
        smells += _illustration_smells(picture, route)
    for element in visible_elements(document):
        if any(within(element, p) for p in outermost) or element in fields:
            continue
        if "data-example" in element.attrs:
            smells += _example_smells(element, goal_ids, route, capabilities)
        elif not _text_field(element) and ("placeholder" in element.attrs or "aria-placeholder" in element.attrs):
            smells.append(Smell("dead-objective-prompt", route, f"{element.tag} shows a placeholder but is not a field"))
        elif (
            _looks_like_input(element) and not is_control(element) and not _text_field(element)
            and element.tag != "label" and not any(a.tag == "label" for a in ancestors(element))
            and not any(_text_field(e) for e in walk(element))
            and _TYPING_CUE.search(text_of(element)) and drawn(element)
        ):
            smells.append(Smell("dead-objective-prompt", route, f"{element.tag} is styled as an input and invites typing"))
    return ordered(smells)


@dataclass(frozen=True, slots=True)
class RouteResult:
    """One compared route at one viewport: how often it started wrong and how often it recovered."""

    viewport: str
    route: str
    sessions: int
    wrong_first: int
    illustration_first: int
    recovered: int
    accuracy: float | None
    median_ms: float | None


@dataclass(frozen=True, slots=True)
class GoalHandoffReport:
    results: tuple[RouteResult, ...]
    kept_route: str | None
    smells: tuple[Smell, ...]

    def result(self, viewport: str, route: str) -> RouteResult:
        return next(r for r in self.results if r.viewport == viewport and r.route == route)


@dataclass(frozen=True, slots=True)
class _Session:
    participant: str
    viewport: str
    route: str
    keyboard: bool
    first: str | None
    handoff: str
    recovered: bool
    ms: float


def _session(entry: object, routes: Mapping[str, str], named: str, by_name: Mapping[str, ViewportClass]) -> _Session | str | None:
    """A parsed session, the reason it is unreadable, or None for a viewport the caller does not require."""
    if not isinstance(entry, Mapping) or not isinstance(entry.get("participant"), str) or entry.get("route") not in routes:
        return "needs a participant and one of the trial's routes"
    viewport = entry.get("viewport")
    width = viewport.get("width") if isinstance(viewport, Mapping) else None
    if not isinstance(viewport, Mapping) or not isinstance(viewport.get("name"), str) or type(width) is not int:
        return "needs a named viewport with a whole-pixel width"
    if viewport["name"] not in by_name:
        return None
    if not by_name[viewport["name"]].admits(width):
        return f"is labelled {viewport['name']} at {width}px"
    activations, ms = entry.get("activations"), entry.get("ms")
    if not isinstance(activations, list) or not all(isinstance(a, Mapping) and a.get("target") in TARGETS for a in activations):
        return f"activations name one of {', '.join(TARGETS)}"
    if not isinstance(ms, (int, float)) or isinstance(ms, bool) or ms < 0 or entry.get("input") not in ("keyboard", "pointer"):
        return "needs an input (keyboard or pointer) and a time"
    return _Session(
        entry["participant"], viewport["name"], entry["route"], entry["input"] == "keyboard",
        activations[0]["target"] if activations else None, _normal(entry.get("handoff_goal", "")),
        _normal(entry.get("result", "")) == named, float(ms),
    )


def _results(sessions: Sequence[_Session], viewports: Sequence[ViewportClass], routes: Mapping[str, str]) -> list[RouteResult]:
    results = []
    for viewport in viewports:
        for route, expected in sorted(routes.items()):
            group = [s for s in sessions if s.viewport == viewport.name and s.route == route]
            good = [s for s in group if s.recovered]
            results.append(RouteResult(
                viewport.name, route, len(group), sum(s.first != expected for s in group),
                sum(s.first == "illustration" for s in group), len(good),
                len(good) / len(group) if group else None, median(s.ms for s in good) if good else None,
            ))
    return results


def objective_handoff_report(
    trial: Mapping, *, viewports: Sequence[ViewportClass] = DEFAULT_VIEWPORTS, min_accuracy: float = 1.0,
) -> GoalHandoffReport:
    """Score a `objective-handoff-trial/1`: wrong first activations, recovered results and the kept route.

    The trial names the `named_result` participants must recover, the preserved `example` text,
    and its compared `routes`, each mapped to the target a correct first activation hits (`goal` or
    `example`). Each session names the `participant`, the `viewport` it ran at, its `route`, its
    `input` (`keyboard` or `pointer`), the ordered `activations` by target (one of `TARGETS`), the
    `handoff_goal` the goal field handed off, the `result` recovered and the `ms` it took. The kept
    route is accurate (at least `min_accuracy`) at every viewport and has the lowest worst-viewport
    median time of accurate sessions.
    """
    if not isinstance(trial, Mapping):
        raise TypeError("a trial is a JSON object")
    if not viewports:
        raise ValueError("the goal handoff trial needs at least one viewport")
    label = str(trial.get("route", trial.get("trial_id", "trial")))
    routes, named, example = trial.get("routes"), trial.get("named_result"), trial.get("example")
    if (
        trial.get("format") != TRIAL_FORMAT or not isinstance(routes, Mapping) or not routes
        or not all(isinstance(k, str) and v in ROUTE_TARGETS for k, v in routes.items())
        or not isinstance(named, str) or not named.strip() or not isinstance(example, str) or not example.strip()
    ):
        smell = Smell("trial-invalid", label, f"a {TRIAL_FORMAT} names its result, its example and routes to goal or example")
        return GoalHandoffReport((), None, (smell,))
    by_name = {v.name: v for v in viewports}
    smells: list[Smell] = []
    sessions: list[_Session] = []
    entries = trial.get("sessions")
    for index, entry in enumerate(entries if isinstance(entries, list) else ()):
        parsed = _session(entry, routes, _normal(named), by_name)
        if parsed is None:
            continue
        if isinstance(parsed, str):
            code = "viewport-mislabeled" if parsed.startswith("is labelled") else "trial-invalid"
            smells.append(Smell(code, label, f"sessions[{index}] {parsed}"))
            continue
        sessions.append(parsed)
        if routes[parsed.route] == "example" and parsed.handoff != _normal(example):
            smells.append(Smell("example-not-preserved", label, f"{parsed.participant}: the example arrived as {parsed.handoff!r}"))
    results = _results(sessions, viewports, routes)
    for result in results:
        if not result.sessions:
            smells.append(Smell("viewport-uncovered", label, f"{result.viewport}: no session took route {result.route}"))
        if result.illustration_first:
            smells.append(Smell("illustration-activated", label, f"{result.viewport} {result.route}: {result.illustration_first} first activation(s) hit the static illustration"))
    for viewport in viewports:
        if not any(s.keyboard and s.recovered and s.viewport == viewport.name for s in sessions):
            smells.append(Smell("objective-not-keyboard-operable", label, f"{viewport.name}: no keyboard session recovered the named result"))
    accurate = {
        route: [r for r in results if r.route == route]
        for route in routes
        if all(
            r.accuracy is not None and r.accuracy >= min_accuracy and r.median_ms is not None
            for r in results if r.route == route
        )
    }
    ranked = sorted(accurate.items(), key=lambda item: (max(r.median_ms for r in item[1]), sum(r.median_ms for r in item[1]), item[0]))
    kept = ranked[0][0] if ranked else None
    if kept is None:
        smells.append(Smell("no-accurate-route", label, "no route recovered the named result accurately at every viewport"))
    return GoalHandoffReport(tuple(results), kept, ordered(smells))
