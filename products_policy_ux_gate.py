"""Offline governance surface gate; validation and findings are deliberately separate.

Use PolicyCapture, ReceiptFixture and RadiusFixture to declare the capture and its evidence.
The rendered component markers bind reader copy to the visible governance subtree, each open
fence and each receipt. PolicyFixtureError means the observation is unusable, not a clean pass.

Capture contract:
* The surface is default, fence-open, receipt-open or source-open. The latter only permits
  source copy when source_authorized is explicitly True. Focused IDs are required on the
  corresponding open fence/receipt captures. Every capture names a route and immutable edition.
* Exactly one visible data-policy-component="governance" owns the captured governance UI.
  Within it, data-policy-component="consent" identifies consent chrome; "fence", "receipt"
  and "source" identify the corresponding card or pane. Unrelated page copy is not assessed.
* Each visible fence/receipt carries data-request-id/data-receipt-id, respectively, and
  data-edition. Match that pair to a unique fixture. RadiusFixture uses nonnegative integers
  for known reach (including zero), None for unknown. ReceiptFixture maps stable link IDs
  to verified, pending or broken states; it must contain at least one link.
* A fence has one visible answer element per data-policy-answer value: what, why, who,
  if-yes, if-no, until. Optional data-policy-reach attributes on branch values isolate reach
  from other counts in the answer. Optional data-policy-link-id attributes distinguish
  individual receipt link badges from the whole-receipt claim.
* Captures represent rendered DOM, not CSS or scripts to be executed. Hidden subtrees do not
  contribute copy unless a visible element explicitly references their accessible label.
"""

import re
from collections.abc import Sequence

from products_page_reading import Element, Smell, ordered, phrase_hits, within
from products_policy_ux_copy import claims_verified, conveys_unknown, machine_reason, raw_policy
from products_policy_ux_fixtures import (
    PolicyCapture, PolicyFixtureError, RadiusFixture, ReceiptFixture, evidence_index, validate_captures,
)
from products_policy_ux_reading import Governance, bound_components, modal_consent, read_governance
from products_tenant_context import TenantContext

__all__ = ("policy_ux_smells", "PolicyCapture", "ReceiptFixture", "RadiusFixture", "PolicyFixtureError")

_ANSWERS = ("what", "why", "who", "if-yes", "if-no", "until")


def _copy_smells(page: Governance, capture: PolicyCapture, context: TenantContext) -> list[Smell]:
    source = page.components("source") if capture.surface == "source-open" and capture.source_authorized else ()
    copy = page.copy(page.root, source)
    route = capture.route
    smells = []
    if raw_policy(copy):
        smells.append(Smell("raw-policy-leak", route, "governance exposes raw policy or JSON outside authorized Source"))
    if any(
        machine_reason(line) or phrase_hits(line, context.internal_vocabulary)
        or any(pattern.search(line) for pattern in context.internal_ids)
        for line in copy.splitlines() if not raw_policy(line)
    ):
        smells.append(Smell("reason-code-leak", route, "governance exposes internal reason vocabulary"))
    for term in phrase_hits(page.copy(page.root), context.retired_names + context.retired_terms):
        smells.append(Smell("retired-term-leak", route, f"governance says {term!r}"))
    if modal_consent(page):
        smells.append(Smell("modal-consent", route, "consent interrupts the canvas with a modal"))
    return smells


def _answer_text(page: Governance, node: Element, field: str) -> str:
    text = page.visible_text(node)
    label = field.replace("-", r"[\s-]+")
    answer = re.sub(rf"^{label}(?:\s+when)?\s*[:?]?\s*$|^{label}\s*[:?]\s*", "", text,
                    flags=re.IGNORECASE).strip()
    return answer if any(char.isalnum() for char in answer) else ""


def _fence_smells(page: Governance, card: Element, fixture: RadiusFixture, route: str) -> list[Smell]:
    nodes = tuple(page.elements(card, page.exclusions(card)))
    answers = {}
    for field in _ANSWERS:
        found = [e for e in nodes if e.attrs.get("data-policy-answer") == field]
        if len(found) == 1 and _answer_text(page, found[0], field):
            answers[field] = found[0]
    missing = [field for field in _ANSWERS if field not in answers]
    smells = [
        Smell("fence-card-incomplete", route, f"request {fixture.request_id!r} lacks answers: {', '.join(missing)}")
    ] if missing else []
    for branch, reach in (("if-yes", fixture.if_yes), ("if-no", fixture.if_no)):
        if reach is not None or branch not in answers:
            continue
        answer = answers[branch]
        fields = [e for e in nodes if e.attrs.get("data-policy-reach") == branch and within(e, answer)]
        texts = [page.visible_text(e) for e in fields] if fields else [_answer_text(page, answer, branch)]
        if not all(conveys_unknown(text, reach_field=bool(fields)) for text in texts):
            smells.append(Smell("unknown-as-zero", route, f"request {fixture.request_id!r} does not disclose unknown {branch} reach"))
    return smells


def _receipt_smells(page: Governance, card: Element, fixture: ReceiptFixture, route: str) -> list[Smell]:
    excluded = page.exclusions(card)
    links = {}
    for node in page.elements(card, excluded):
        if "data-policy-link-id" not in node.attrs:
            continue
        ident = node.attrs["data-policy-link-id"]
        if ident not in fixture.links or ident in links:
            raise PolicyFixtureError("receipt link is duplicate or misbound")
        links[ident] = node
    copy = page.copy(card, (*excluded, *links.values()))
    if not copy and not links:
        raise PolicyFixtureError("receipt has no captured reader copy")
    broken = "broken" in fixture.links.values()
    positive = broken and claims_verified(copy)
    positive |= any(  # A badge claims only its own words, never a nested badge's.
        fixture.links[ident] == "broken"
        and claims_verified(page.copy(node, (*excluded, *(other for other in links.values() if other is not node))))
        for ident, node in links.items()
    )
    return [
        Smell("verified-over-broken", route, f"receipt {fixture.receipt_id!r} claims verification over a broken link")
    ] if positive else []


def policy_ux_smells(
    captures: Sequence[PolicyCapture], fixture_receipts: Sequence[ReceiptFixture],
    fixture_radii: Sequence[RadiusFixture], *, context: TenantContext,
) -> tuple[Smell, ...]:
    """Return sorted, deduplicated governance findings; reject malformed evidence bindings.

    Each visible fence and receipt is joined by ID and edition to one fixture. Expected
    focused cards must actually be visible. Only an explicitly open, authorized Source pane
    is exempt from raw policy and internal reason checks, never the surrounding surface.
    """
    validate_captures(captures)
    if not isinstance(context, TenantContext):
        raise PolicyFixtureError("a discovered TenantContext is required")
    receipts, radii = evidence_index(fixture_receipts, fixture_radii)
    smells = []
    for capture in captures:
        page = read_governance(capture)
        smells.extend(_copy_smells(page, capture, context))
        for card, radius in bound_components(page, capture, "fence", capture.request_id, radii):
            smells.extend(_fence_smells(page, card, radius, capture.route))
        for card, receipt in bound_components(page, capture, "receipt", capture.receipt_id, receipts):
            smells.extend(_receipt_smells(page, card, receipt, capture.route))
    return ordered(smells)
