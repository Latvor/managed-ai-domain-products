"""Compare a viewer's rendered workspace rows with independent, edition-bound evidence.

Annotate the captured DOM (no application changes needed). Each data-workspace-item
has a data-edition and named data-workspace-field values. Existing policy fences
and data-policy-answer values work directly. Capture current textarea values as
text, including whitespace. Supply one fixture per expected row for this viewer.

Use source facts and server eligibility to prepare the fixtures, never the captured
copy itself. This tests what was presented. It cannot establish understanding,
successful actions, subsequent delivery or how long a draft actually survives.
Run policy_ux_smells separately for governance, reach and Source restrictions.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from products_page_reading import Element, Smell, accessible_name, ancestors, is_control, ordered, phrase_hits
from products_policy_ux_reading import COMPONENT, Governance, read_fragment


@dataclass(frozen=True, slots=True)
class WorkspaceCapture:
    route: str
    edition: str
    viewer_id: str
    markup: str


@dataclass(frozen=True, slots=True)
class WorkspaceFixture:
    """Expected inline values, enabled controls by name, and copy withheld from this viewer.

    A None field must be absent. An empty draft means an empty editor, distinct from
    an unobserved draft (None). Use opaque item and viewer IDs in findings.
    """

    item_id: str
    edition: str
    viewer_id: str
    inline: Mapping[str, str | None]
    controls: Mapping[str, bool] = field(default_factory=dict)
    withheld: tuple[str, ...] = ()
    draft: str | None = None


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip()) and value == value.strip()


def _valid(row: WorkspaceFixture) -> bool:
    return (
        _text(row.item_id) and isinstance(row.inline, Mapping)
        and all(_text(key) and (v is None or _text(v)) for key, v in row.inline.items())
        and isinstance(row.controls, Mapping)
        and all(_text(key) and type(v) is bool for key, v in row.controls.items())
        and isinstance(row.withheld, tuple) and all(map(_text, row.withheld))
        and (row.draft is None or isinstance(row.draft, str))
        and bool(row.inline or row.controls or row.withheld or row.draft is not None)
    )


def workspace_smells(capture: WorkspaceCapture, fixtures: Sequence[WorkspaceFixture]) -> tuple[Smell, ...]:
    """Reject ambiguous evidence. Report differences without publishing private values."""
    if (not isinstance(capture, WorkspaceCapture) or not _text(capture.route)
            or not capture.route.startswith("/") or not _text(capture.edition)
            or not _text(capture.viewer_id) or not isinstance(capture.markup, str)
            or not capture.markup.strip() or not isinstance(fixtures, Sequence) or not fixtures):
        raise ValueError("expected a workspace capture and its fixtures")
    expected = {}
    for row in fixtures:
        if (not isinstance(row, WorkspaceFixture) or not _valid(row)
                or row.viewer_id != capture.viewer_id or row.edition != capture.edition
                or row.item_id in expected):
            raise ValueError("invalid, duplicate or misbound workspace fixture")
        expected[row.item_id] = row

    page = read_fragment(capture.markup)
    cards = {e for e in page.elements(page.root)
             if "data-workspace-item" in e.attrs or e.attrs.get(COMPONENT) == "fence"}
    findings = []
    for card in cards:
        ident = card.attrs.get("data-workspace-item", card.attrs.get("data-request-id"))
        if (ident not in expected or card.attrs.get("data-edition") != capture.edition
                or (card.attrs.get(COMPONENT) == "fence" and card.attrs.get("data-request-id") != ident)
                or any(parent in cards for parent in ancestors(card))):
            raise ValueError("unexpected, duplicate, nested or misbound workspace item")
        row = expected.pop(ident)
        findings.extend(_compare(page, card, row, capture.route))
    for ident in expected:
        findings.append(Smell("workspace-item-missing", capture.route,
                              f"item {ident!r} for viewer {capture.viewer_id!r}"))
    return ordered(findings)


def _compare(page: Governance, card: Element, row: WorkspaceFixture, route: str) -> list[Smell]:
    findings = []
    label = f"item {row.item_id!r} for viewer {row.viewer_id!r}"
    nodes = tuple(page.elements(card, page.exclusions(card)))
    for key, value in row.inline.items():
        values = [page.visible_text(e) for e in nodes
                  if e.attrs.get("data-workspace-field", e.attrs.get("data-policy-answer")) == key]
        if values != ([] if value is None else [value]):
            findings.append(Smell("workspace-inline-mismatch", route, f"{label}: {key}"))
    if row.controls:
        enabled = {accessible_name(e, page.document) for e in nodes if is_control(e)
                   and not any("inert" in a.attrs or (a.tag == "fieldset" and "disabled" in a.attrs)
                               for a in ancestors(e)) and "inert" not in e.attrs}
        for index, (name, allowed) in enumerate(row.controls.items(), 1):
            if (name in enabled) != allowed:
                code = "workspace-action-missing" if allowed else "workspace-action-unexpected"
                findings.append(Smell(code, route, f"{label}: control {index}"))
    if row.withheld and phrase_hits(page.copy(card), (s.split() for s in row.withheld)):
        findings.append(Smell("workspace-withheld-copy", route, label))
    if row.draft is not None:
        editors = [e for e in nodes if e.tag == "textarea"]
        if (len(editors) != 1 or not all(isinstance(c, str) for c in editors[0].children)
                or "".join(editors[0].children) != row.draft):
            findings.append(Smell("workspace-draft-mismatch", route, label))
    return findings
