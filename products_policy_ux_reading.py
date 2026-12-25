"""Read the governance subtree of a capture, including its attributed accessible copy."""

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import TypeVar

from products_page_reading import (
    CONTROL_ROLES, Element, accessible_name, ancestors, drawn, is_control, read_page,
    segments_of, text_of, walk, within,
)
from products_policy_ux_fixtures import PolicyCapture, PolicyFixtureError

COMPONENT = "data-policy-component"
EVIDENCE_COMPONENTS = frozenset({"fence", "receipt", "source"})
SCREEN_READER_ONLY = frozenset({"sr-only", "visually-hidden", "screen-reader-only", "screen-reader-text"})
Evidence = TypeVar("Evidence")


def _drawn(element: Element) -> bool:
    return (drawn(element) and (element.tag != "dialog" or "open" in element.attrs)
            and not (element.tag == "input" and element.attrs.get("type", "").lower() == "hidden"))


def _summary(details: Element) -> Element | None:
    """The rendered summary of a details element: its first summary child, if any."""
    return next((c for c in details.children if isinstance(c, Element) and c.tag == "summary"), None)


def _closed(root: Element) -> tuple[Element, ...]:
    """Closed details under the root; only their summary is drawn, so their own text is not."""
    return tuple(e for e in walk(root) if e.tag == "details" and "open" not in e.attrs)


def _visible(element: Element) -> bool:
    child = element
    for node in (element, *ancestors(element)):
        if not _drawn(node):
            return False
        if (node.tag == "details" and "open" not in node.attrs
                and child is not node and child is not _summary(node)):
            return False
        child = node
    return True


@dataclass(frozen=True, slots=True)
class Governance:
    document: Element
    root: Element
    visible: frozenset[Element]

    def components(self, name: str) -> tuple[Element, ...]:
        return tuple(e for e in walk(self.root) if e in self.visible and e.attrs.get(COMPONENT) == name)

    def elements(self, root: Element, skip: Sequence[Element] = ()) -> Iterator[Element]:
        skipped = frozenset(skip)
        for node in walk(root):
            if node in self.visible and not any(e in skipped for e in (node, *ancestors(node))):
                yield node

    def exclusions(self, root: Element) -> tuple[Element, ...]:
        """Hidden subtrees, plus nested evidence owned by a separate card or Source pane."""
        return tuple(
            e for e in walk(root) if e is not root and (
                e not in self.visible or e.attrs.get(COMPONENT) in EVIDENCE_COMPONENTS
            )
        )

    def visible_text(self, root: Element) -> str:
        if any(e.classes & SCREEN_READER_ONLY for e in (root, *ancestors(root))):
            return ""
        screen_reader_only = tuple(e for e in walk(root) if e.classes & SCREEN_READER_ONLY)
        return text_of(root, skip=(*self.exclusions(root), *screen_reader_only), muted=_closed(root))

    def copy(self, root: Element, skip: Sequence[Element] = ()) -> str:
        hidden = tuple(e for e in walk(root) if e not in self.visible)
        excluded = (*skip, *hidden)
        lines = segments_of(root, excluded, muted=_closed(root))
        by_id: dict[str, Element] = {}
        for e in walk(self.document):  # The first element with an ID wins, as in the DOM.
            if e.attrs.get("id"):
                by_id.setdefault(e.attrs["id"], e)
        for node in self.elements(root, excluded):
            lines.extend(node.attrs[k] for k in (
                "aria-label", "aria-description", "title", "alt", "placeholder",
            ) if k in node.attrs)
            # Disabled controls still have names that a reader may see or hear.
            if (is_control(node) or node.tag in {"button", "input", "select", "textarea", "summary"}
                    or node.role in CONTROL_ROLES or "aria-labelledby" in node.attrs):
                lines.append(accessible_name(node, self.document))
            lines.extend(
                text_of(by_id[ident], drawn_only=False)
                for ident in node.attrs.get("aria-describedby", "").split() if ident in by_id
            )
        return "\n".join(" ".join(line.split()) for line in lines if line.strip())


def read_fragment(markup: str) -> Governance:
    """Use the same visibility and accessible-copy rules for a captured workspace fragment."""
    document = read_page(markup)
    return Governance(document, document, frozenset(e for e in walk(document) if _visible(e)))


def read_governance(capture: PolicyCapture) -> Governance:
    document = read_page(capture.markup)
    roots = [
        e for e in walk(document) if e.attrs.get(COMPONENT) == "governance" and _visible(e)
    ]
    if len(roots) != 1:
        raise PolicyFixtureError("capture needs exactly one visible governance component")
    root = roots[0]
    page = Governance(document, root, frozenset(e for e in walk(root) if _visible(e)))
    if not page.copy(root):
        raise PolicyFixtureError("governance component has no captured reader copy")
    if capture.surface == "source-open" and len(page.components("source")) != 1:
        raise PolicyFixtureError("source-open requires exactly one visible Source pane")
    return page


def bound_components(
    page: Governance, capture: PolicyCapture, name: str, expected_id: str | None,
    evidence: Mapping[tuple[str, str], Evidence],
) -> Iterator[tuple[Element, Evidence]]:
    """Join each visible card to its own fixture, not to the capture's page-wide status."""
    attr = "data-request-id" if name == "fence" else "data-receipt-id"
    seen = set()
    for component in page.components(name):
        ident = component.attrs.get(attr, "")
        edition = component.attrs.get("data-edition", "")
        key = (ident, edition)
        if edition != capture.edition or key not in evidence or ident in seen:
            raise PolicyFixtureError(f"missing, duplicate or misbound {name} evidence")
        seen.add(ident)
        yield component, evidence[key]
    if expected_id is not None and expected_id not in seen:
        raise PolicyFixtureError(f"focused {name} not visible or mismatched")


def modal_consent(page: Governance) -> bool:
    """Find an active modal in the consent subtree or a modal enclosing the consent card,
    including one that encloses the whole governance component."""
    consent = (*page.components("consent"), *page.components("fence"))
    for node in (*page.elements(page.root), *ancestors(page.root)):
        if not any(within(node, card) or within(card, node) for card in consent):
            continue
        if (node.tag == "dialog" or node.attrs.get("aria-modal", "").lower() == "true"
                or node.attrs.get("data-modal", "").lower() == "true"
                or node.attrs.get("data-consent-overlay") == "modal"
                or node.attrs.get("data-overlay") == "modal"
                or node.classes & {"modal", "modal-overlay", "modal-backdrop", "consent-modal"}):
            return True
    return False
