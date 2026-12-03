"""Read the products-training-gate/1 capture contract for training and evaluation surfaces."""

import re
from collections.abc import Iterable, Iterator

from products_page_reading import (
    Element, Smell, accessible_name, ancestors, copy_of, is_control, ordered, read_page,
    text_of, visible_elements, walk, within,
)
from products_tenant_context import TenantContext

PROFILE = "products-training-gate/1"
VALUE_STATES = frozenset({
    "measured", "estimated", "not_measured_yet", "not_measurable", "no_baseline", "stale",
    "not_comparable",
})
UNKNOWN_STATES = frozenset({"not_measured_yet", "not_measurable", "no_baseline"})
ZERO_TEXT = re.compile(r"^\s*[-\u2212]?0(?:[.,]0+)?\s*(?:%|[A-Za-z]{1,4})?\s*$")
RAW_HASH = re.compile(r"(?<![0-9a-f])[0-9a-f]{40,64}(?![0-9a-f])")
NUMERIC = re.compile(r"^\s*[-\u2212~]?\d[\d.,]*\s*(?:%|[A-Za-z]{1,4})?\s*$")
JSON_OPENER = re.compile(r'^\s*[\[{]\s*"')
ACTION_NAME = {
    action: re.compile(rf"\b{action}\b", re.IGNORECASE) for action in ("pause", "promote", "stop")
}
AGGREGATE_AXIS = {"row": "data-row", "col": "data-col"}


def _scope(node: Element) -> Iterator[Element]:
    yield node
    yield from ancestors(node)


def _value_state(node: Element, surface: Element) -> str:
    for scope in _scope(node):
        if "data-value-state" in scope.attrs:
            state = scope.attrs["data-value-state"]
            return state if state in VALUE_STATES else "not_measured_yet"
        if scope is surface:
            break
    return "not_measured_yet"


def _unknown_zero_smells(document: Element, route: str) -> Iterator[Smell]:
    # Parents follow their descendants so a nested number is judged at its innermost element.
    numeric_ancestors: set[Element] = set()
    for node in reversed(list(visible_elements(document))):
        if node in numeric_ancestors:
            continue
        surface = next((e for e in _scope(node) if "data-surface" in e.attrs), None)
        if surface is None:
            continue
        text = text_of(node)
        if not NUMERIC.fullmatch(text):
            continue
        numeric_ancestors.update(ancestors(node))
        state = _value_state(node, surface)
        if state in UNKNOWN_STATES and ZERO_TEXT.fullmatch(text):
            yield Smell(
                "training-unknown-as-zero", route,
                f"{surface.attrs['data-surface']} renders {state} as {text!r}",
            )


def _matrix(node: Element) -> Element | None:
    return next((e for e in _scope(node) if e.attrs.get("data-surface") == "parity-matrix"), None)


def _delta_smells(elements: list[Element], route: str) -> Iterator[Smell]:
    noncomparable: dict[Element, list[Element]] = {}
    for cell in elements:
        if cell.attrs.get("data-comparable") == "false" and (matrix := _matrix(cell)) is not None:
            noncomparable.setdefault(matrix, []).append(cell)

    for delta in elements:
        if "data-delta" not in delta.attrs:
            continue
        matrix = _matrix(delta)
        scope = []
        for ancestor in _scope(delta):
            scope.append(ancestor)
            if ancestor is matrix:
                break
        cell = next((e for e in scope if e.attrs.get("data-comparable") == "false"), None)
        if cell is not None:
            row, col = (cell.attrs.get(attr, "?") for attr in ("data-row", "data-col"))
            yield Smell("training-cross-comparable-delta", route, f"cell {row},{col} shows a delta")
            continue

        if matrix is None or matrix not in noncomparable:
            continue
        cells = noncomparable[matrix]
        binding = delta.attrs.get("data-aggregate-of")
        if binding is None:
            in_cell = any(
                "data-comparable" in e.attrs or {"data-row", "data-col"} <= e.attrs.keys() for e in scope
            )
            if not in_cell:
                yield Smell(
                    "training-cross-comparable-delta", route,
                    "matrix aggregate includes a non-comparable cell",
                )
        else:
            axis, _, coordinate = binding.partition(":")
            attribute = AGGREGATE_AXIS.get(axis)
            if attribute and coordinate and any(c.attrs.get(attribute) == coordinate for c in cells):
                yield Smell(
                    "training-cross-comparable-delta", route,
                    f"{binding} aggregate includes a non-comparable cell",
                )


def _control_smells(document: Element, elements: list[Element], route: str) -> Iterator[Smell]:
    training_controls = []
    for node in elements:
        if not is_control(node):
            continue
        name = accessible_name(node, document)
        actions = {
            action for action, pattern in ACTION_NAME.items()
            if node.attrs.get("data-action") == action or pattern.search(name)
        }
        if actions:
            training_controls.append(node)
        if "pause" in actions and any(e.attrs.get("data-checkpointable") == "false" for e in _scope(node)):
            yield Smell(
                "training-pause-not-checkpointable", route, f"non-checkpointable run offers {name or 'Pause'!r}",
            )
        if "promote" in actions and not any(e.attrs.get("data-surface") == "bench" for e in _scope(node)):
            yield Smell(
                "training-promote-outside-bench", route, f"control {name or 'Promote'!r} is outside the bench",
            )

    for node in elements:
        if node.tag == "dialog" or node.role == "dialog" or node.attrs.get("aria-modal") == "true":
            purpose = node.attrs.get("data-confirm-for")
            if purpose in {"lineup", "promotion"}:
                yield Smell("training-confirm-modal", route, f"{purpose} confirmation is a dialog")
            elif any(within(control, node) for control in training_controls):
                yield Smell("training-confirm-modal", route, "dialog contains a training action")


def _raw_copy_smells(document: Element, elements: list[Element], route: str) -> Iterator[Smell]:
    focus = [node for node in elements if "data-focus-detail" in node.attrs]
    for digest in set(RAW_HASH.findall(copy_of(document, skip=focus))):
        yield Smell("training-raw-hash-default", route, f"default copy exposes hash {digest}")

    visible = set(visible_elements(document, skip=focus))
    for node in visible:
        if node is document or any(isinstance(child, Element) and child in visible for child in node.children):
            continue
        if JSON_OPENER.match(text_of(node, skip=focus)):
            yield Smell("training-raw-hash-default", route, "default copy exposes raw JSON")


def _capture_smells(markup: str, route: str) -> Iterable[Smell]:
    document = read_page(markup)
    elements = list(walk(document))
    yield from _unknown_zero_smells(document, route)
    yield from _delta_smells(elements, route)
    yield from _control_smells(document, elements, route)
    yield from _raw_copy_smells(document, elements, route)


def training_surface_smells(
    online: str, offline: str, *, context: TenantContext, route: str | None = None
) -> tuple[Smell, ...]:
    """Return the ordered training surface findings from both captures."""
    route = context.require_canvas().route if route is None else route
    return ordered(smell for capture in (online, offline) for smell in _capture_smells(capture, route))
