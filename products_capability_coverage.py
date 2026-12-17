"""The Products acceptance profile for a pinned capability portfolio."""

from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from fractions import Fraction
from graphlib import TopologicalSorter
from typing import Any

from managed_ai_information.store.domain_api import EditionCut, EditionPin, LogicalOrigin
from managed_ai_information.store.query.capability_scope import (
    AcceptanceKey,
    AcceptanceUnit,
    CapabilityScope,
    ScopeNode,
    capability_rollup_scope,
)

PROFILE_SHA256 = "83e2d83298e65effdf76ec8f1e9434cf8e3140dd8dd69587a1a367dd3fc2e831"
COVERAGE_PROFILE = f"products/capability-coverage@{PROFILE_SHA256}"
SCOPE_KIND = "products-capability-scope"


class ProductsAcceptanceRules:
    """Count one scoped acceptance key and replace a parent by a conserving partition."""

    profile = COVERAGE_PROFILE

    def current_units(self, nodes: Sequence[ScopeNode]) -> tuple[AcceptanceUnit, ...]:
        unique: dict[AcceptanceKey, AcceptanceUnit] = {}
        for node in nodes:
            for unit in node.units:
                if unique.setdefault(unit.key, unit) != unit:
                    raise ValueError("aliases disagree on acceptance weight or lineage")

        children_weight: dict[AcceptanceKey, Fraction] = defaultdict(Fraction)
        lineage: dict[AcceptanceKey, tuple[AcceptanceKey, ...]] = {}
        for key, unit in unique.items():
            parent = unit.supersedes
            if parent is None:
                continue
            if parent not in unique or (parent.owner, parent.scope) != (key.owner, key.scope):
                raise ValueError("acceptance repartition lacks its pinned parent in scope")
            children_weight[parent] += unit.weight
            lineage[key] = (parent,)

        TopologicalSorter(lineage).prepare()
        if any(unique[parent].weight != weight for parent, weight in children_weight.items()):
            raise ValueError("acceptance repartition fails weight conservation")
        return tuple(unique[key] for key in sorted(unique.keys() - children_weight.keys()))

    def denominator(self, units: Sequence[AcceptanceUnit]) -> Fraction:
        return sum((Fraction(unit.weight) for unit in units), Fraction())


PRODUCTS_ACCEPTANCE_RULES = ProductsAcceptanceRules()


def _key(row: dict[str, str]) -> AcceptanceKey:
    return AcceptanceKey(row["owner"], row["acceptance"], row["scope"])


def _unit(row: dict[str, Any]) -> AcceptanceUnit:
    weight = row["weight"]
    top, bottom = weight["numerator"], weight["denominator"]
    if type(top) is not int or type(bottom) is not int or top < 1 or bottom < 1:
        raise ValueError("acceptance weight requires two positive integers")
    parent = row["supersedes"]
    return AcceptanceUnit(_key(row["key"]), Fraction(top, bottom), _key(parent) if parent else None)


def decode_capability_scope(record: dict[str, Any]) -> ScopeNode:
    """Decode a validated Products capability-scope record from the selected cut."""
    if record["kind"] != SCOPE_KIND:
        raise ValueError("expected a Products capability-scope record")
    content = record["content"]
    return ScopeNode(
        tuple(LogicalOrigin(item["origin_instance"], item["record_id"]) for item in content["requires"]),
        tuple(_unit(row) for row in content["units"]),
    )


def portfolio_coverage(
    cut: EditionCut,
    roots: Sequence[LogicalOrigin],
    pins: Mapping[LogicalOrigin, EditionPin],
    decode: Callable[[dict[str, Any]], ScopeNode] = decode_capability_scope,
) -> CapabilityScope:
    """Return the Products portfolio union with Information's exact read guards."""
    return capability_rollup_scope(cut, roots, pins, decode, rules=PRODUCTS_ACCEPTANCE_RULES)
