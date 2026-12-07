"""Pricing cadence gate: both cadences in the plan catalog need a working Annual/Monthly toggle.

When a plan prices both `monthly_usd` and `annual_usd`, the pricing page must let the reader
choose the cadence with one control group that exposes which cadence is selected, must state
the saving the catalog implies beside that choice, and must carry both prices for each plan.
A stated saving the catalog does not support is refused as well.
"""

import re
from collections.abc import Mapping
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import NamedTuple

from products_page_reading import (
    Element,
    Smell,
    accessible_name,
    ancestors,
    copy_of,
    is_control,
    ordered,
    read_page,
    text_of,
    walk,
    within,
)

MONTHLY = re.compile(r"\bmonth(?:ly)?\b", re.IGNORECASE)
ANNUAL = re.compile(r"\b(?:annual(?:ly)?|year(?:ly)?)\b", re.IGNORECASE)
# Cadence words in prose: a page that prints both but offers no control has a static toggle.
PRINTED_MONTHLY = re.compile(r"\bmonthly\b|\bper\s+month\b|/\s*(?:mo|month)\b", re.IGNORECASE)
PRINTED_ANNUAL = re.compile(r"\bannual(?:ly)?\b|\byearly\b|\bper\s+year\b|/\s*(?:yr|year)\b", re.IGNORECASE)
TOGGLE_ROLES = frozenset({"button", "switch", "radio", "tab"})
# A switch names one cadence; the other must be printed within this many containers of it.
SWITCH_REACH = 3
STATE_ATTRIBUTES = ("aria-pressed", "aria-checked", "aria-selected")
SAVING_PERCENT = re.compile(
    r"\b(?:save|saving|savings|discount)\b[^\d\n]{0,24}?(\d{1,3}(?:\.\d+)?)\s*%"
    r"|(\d{1,3}(?:\.\d+)?)\s*%\s*(?:off|less|discount|saving|savings)\b",
    re.IGNORECASE,
)
SAVING_DOLLARS = re.compile(r"\bsave\s+(?:up\s+to\s+)?\$\s*(\d[\d,]*(?:\.\d{1,2})?)", re.IGNORECASE)
MONTHS_FREE = re.compile(r"\b(\d{1,2}|one|two|three)\s+months?\s+free\b", re.IGNORECASE)
WORD_NUMBERS = {"one": 1, "two": 2, "three": 3}
DOLLAR_AMOUNT = re.compile(r"\$\s*(\d[\d,]*(?:\.\d{1,2})?)")
BARE_AMOUNT = re.compile(r"(?<![\w.])(\d[\d,]*(?:\.\d{1,2})?)(?![\w.])")


class AnnualSaving(NamedTuple):
    """What paying for a year saves against twelve monthly payments."""

    plan: str
    monthly_usd: Decimal
    annual_usd: Decimal
    saved_usd: Decimal
    percent: int
    percent_floor: int
    months_free: Decimal | None


class Toggle(NamedTuple):
    region: Element
    controls: tuple[Element, ...]
    switch: bool


def _amount(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str, Decimal)):
        return None
    try:
        amount = Decimal(str(value))
    except ArithmeticError:
        return None
    return amount if amount.is_finite() and amount >= 0 else None


def annual_saving(plan: str, monthly_usd: object, annual_usd: object) -> AnnualSaving | None:
    """The saving one plan's catalog prices imply, or None when a year is not cheaper."""
    monthly, annual = _amount(monthly_usd), _amount(annual_usd)
    if monthly is None or annual is None or monthly <= 0:
        return None
    saved = monthly * 12 - annual
    if saved <= 0:
        return None
    ratio = saved * 100 / (monthly * 12)
    months = saved / monthly
    return AnnualSaving(
        plan, monthly, annual, saved,
        int(ratio.quantize(Decimal(1), ROUND_HALF_UP)),
        int(ratio.to_integral_value(ROUND_FLOOR)),
        months if months == months.to_integral_value() else None,
    )


def cadence_plans(catalog: Mapping) -> list[tuple[str, Decimal, Decimal]]:
    """Plans that charge for both cadences: (plan, monthly, annual), in catalog order."""
    plans = catalog.get("plans") if isinstance(catalog, Mapping) else None
    if not isinstance(plans, list):
        raise TypeError("plan catalog must carry a plans list")
    priced = []
    for entry in plans:
        if not isinstance(entry, Mapping):
            raise TypeError("each catalog plan must be an object")
        name = str(entry.get("plan") or entry.get("tier") or "?")
        monthly, annual = _amount(entry.get("monthly_usd")), _amount(entry.get("annual_usd"))
        if monthly is not None and annual is not None and monthly > 0:
            priced.append((name, monthly, annual))
    return priced


def _toggle_control(node: Element) -> bool:
    if not is_control(node) or node.tag == "a":
        return False
    if node.tag == "input":
        return node.attrs.get("type", "").lower() in {"radio", "checkbox"}
    return node.tag == "button" or node.role in TOGGLE_ROLES


def _common_ancestor(first: Element, second: Element) -> Element:
    chain = [first, *ancestors(first)]
    return next(a for a in chain if within(second, a))


def find_toggle(document: Element) -> Toggle | None:
    """The first cadence control group: a Monthly/Annual pair or a switch naming both cadences."""
    named = [(c, accessible_name(c, document)) for c in walk(document) if _toggle_control(c)]
    monthly = [c for c, n in named if MONTHLY.search(n) and not ANNUAL.search(n)]
    annual = [c for c, n in named if ANNUAL.search(n) and not MONTHLY.search(n)]
    if monthly and annual:
        pair = (monthly[0], annual[0])
        return Toggle(_common_ancestor(*pair), pair, False)
    for control, name in named:
        if control.role != "switch" and control.attrs.get("type", "").lower() != "checkbox":
            continue
        for region in list(ancestors(control))[:SWITCH_REACH]:
            context = name + " " + text_of(region)
            if MONTHLY.search(context) and ANNUAL.search(context):
                return Toggle(region, (control,), True)
    return None


def _selected(control: Element) -> bool | None:
    if control.tag == "input":
        return "checked" in control.attrs
    for attribute in STATE_ATTRIBUTES:
        if attribute in control.attrs:
            return control.attrs[attribute].strip().lower() == "true"
    return None


def _state_smells(toggle: Toggle, document: Element, route: str) -> list[Smell]:
    states = [_selected(c) for c in toggle.controls]
    unstated = [accessible_name(c, document) for c, s in zip(toggle.controls, states, strict=True) if s is None]
    if unstated:
        return [Smell("cadence-toggle-state", route, f"{' and '.join(unstated)} exposes no selected state")]
    if not toggle.switch and sum(map(bool, states)) != 1:
        return [Smell("cadence-toggle-state", route, "exactly one cadence must be selected")]
    return []


def _claims(text: str) -> list[tuple[str, Decimal]]:
    found = [("percent", Decimal(a or b)) for a, b in SAVING_PERCENT.findall(text)]
    found += [("dollars", Decimal(d.replace(",", ""))) for d in SAVING_DOLLARS.findall(text)]
    found += [
        ("months", Decimal(WORD_NUMBERS.get(m.lower(), m))) for m in MONTHS_FREE.findall(text)
    ]
    return found


def _supported(savings: list[AnnualSaving]) -> set[tuple[str, Decimal]]:
    supported = {("dollars", s.saved_usd) for s in savings}
    supported |= {("percent", Decimal(p)) for s in savings for p in (s.percent, s.percent_floor)}
    supported |= {("months", s.months_free) for s in savings if s.months_free is not None}
    return supported


def _percent_supported(value: Decimal, savings: list[AnnualSaving]) -> bool:
    exp = value.as_tuple().exponent
    if not isinstance(exp, int):
        return False
    if exp >= 0:
        return any(value in (Decimal(s.percent), Decimal(s.percent_floor)) for s in savings)
    quantum = Decimal(1).scaleb(exp)
    for s in savings:
        ratio = s.saved_usd * 100 / (s.monthly_usd * 12)
        if value in (ratio.quantize(quantum, ROUND_HALF_UP), ratio.quantize(quantum, ROUND_FLOOR)):
            return True
    return False


def _claim_supported(
    claim: tuple[str, Decimal], supported: set[tuple[str, Decimal]], savings: list[AnnualSaving]
) -> bool:
    kind, value = claim
    if kind == "percent":
        return _percent_supported(value, savings)
    return claim in supported


def _saving_smells(
    document: Element, toggle: Toggle | None, savings: list[AnnualSaving], route: str
) -> list[Smell]:
    supported = _supported(savings)
    page = _claims(copy_of(document))
    implied = ", ".join(f"{s.plan} {s.percent}%" for s in savings) or "no saving"
    smells = [
        Smell("annual-discount-mismatch", route, f"page states {kind} {value}; catalog implies {implied}")
        for kind, value in page if not _claim_supported((kind, value), supported, savings)
    ]
    if not savings:
        return smells
    if not any(_claim_supported(c, supported, savings) for c in page):
        return [*smells, Smell("annual-discount-missing", route, f"no saving shown; catalog implies {implied}")]
    if toggle is not None:
        scope = toggle.region.parent or toggle.region
        if not any(_claim_supported(c, supported, savings) for c in _claims(copy_of(scope))):
            smells.append(Smell("annual-discount-detached", route, "the saving is not shown beside the cadence toggle"))
    return smells


def _amounts(document: Element) -> set[Decimal]:
    """Every price the markup can show for any cadence, hidden alternatives and data values included."""
    found = {Decimal(a.replace(",", "")) for a in DOLLAR_AMOUNT.findall(text_of(document, drawn_only=False))}
    for element in walk(document):
        for name, value in element.attrs.items():
            if name.startswith("data-"):
                found |= {Decimal(a.replace(",", "")) for a in BARE_AMOUNT.findall(value)}
    return found


def _price_smells(document: Element, plans: list[tuple[str, Decimal, Decimal]], route: str) -> list[Smell]:
    shown = _amounts(document)
    smells = []
    for plan, monthly, annual in plans:
        if monthly not in shown:
            smells.append(Smell("monthly-price-missing", route, f"{plan} ${monthly}/month is not on the page"))
        per_month = annual / 12
        annual_forms = {
            annual, per_month.quantize(Decimal("0.01"), ROUND_HALF_UP),
            per_month.quantize(Decimal(1), ROUND_HALF_UP),
        }
        if not annual_forms & shown:
            smells.append(Smell("annual-price-missing", route, f"{plan} ${annual}/year is not on the page"))
    return smells


def pricing_cadence_smells(catalog: Mapping, markup: str, *, route: str = "/pricing/") -> tuple[Smell, ...]:
    """Every cadence smell on a captured pricing page, judged against the plan catalog.

    Returns an empty tuple when no plan prices both cadences or the page passes every check.
    """
    plans = cadence_plans(catalog)
    if not plans:
        return ()
    document = read_page(markup)
    savings = [s for s in (annual_saving(*p) for p in plans) if s is not None]
    toggle = find_toggle(document)
    smells: list[Smell] = []
    if toggle is None:
        words = copy_of(document)
        static = bool(PRINTED_MONTHLY.search(words) and PRINTED_ANNUAL.search(words))
        names = ", ".join(p[0] for p in plans)
        smells.append(Smell(
            "cadence-toggle-static" if static else "cadence-toggle-missing", route,
            f"{names} price both cadences but the page offers no Annual/Monthly control",
        ))
    else:
        smells += _state_smells(toggle, document, route)
    smells += _saving_smells(document, toggle, savings, route)
    smells += _price_smells(document, plans, route)
    return ordered(smells)
