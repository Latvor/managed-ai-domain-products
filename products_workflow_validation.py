"""Products-owned inventory and constraints for Coordination's workflow verifier."""

from types import MappingProxyType
from typing import Any

from coord_ecosystem.workflow_install import (
    WORKFLOW_EDGES as WORKFLOW_EDGES,
    WORKFLOW_FIELDS as WORKFLOW_FIELDS,
    WORKFLOW_RECORDS_FORMAT as WORKFLOW_FORMAT,
    WorkflowConstraints,
    validate_workflow_records,
)

WORKFLOW_SOURCE = "products/workflow_records.json"
COVERAGE_MEMBER = "capability-coverage.json"
COVERAGE_SOURCE = f"products/{COVERAGE_MEMBER}"
CRU_SCHEMA_MEMBERS = (
    "schemas/capability-release-unit.json",
    "schemas/capability-release-input.json",
)
CRU_SCHEMA_SOURCES = frozenset(f"products/{path}" for path in CRU_SCHEMA_MEMBERS)

_PRACTICES = (
    "product-vision-and-direction",
    "product-builds-and-rounds",
    "freeze-sealed-reading-and-test",
    "merge-to-live",
    "landing-story-and-user-journey",
    "gaps-and-findings-with-owners",
)
_PROCEDURES = {f"practices/{practice}.md": "procedure" for practice in _PRACTICES}
_MEMBERS = {"README.md": "document", **_PROCEDURES, "workflow_records.json": "workflow-records"}
_CARDINALITY = MappingProxyType({
    (kind, relation): (1, 1 if relation == "assigned-to" else None)
    for kind, relations in WORKFLOW_EDGES.items()
    for relation in relations
})


def products_workflow_constraints(
    *, coverage_member: bool = False, cru_schema_members: bool = False
) -> WorkflowConstraints:
    """Select the Products inventory for the mounted catalogue generation."""
    members = dict(_MEMBERS)
    if coverage_member:
        members[COVERAGE_MEMBER] = "document"
    if cru_schema_members:
        for path in CRU_SCHEMA_MEMBERS:
            members[path] = "schema"
    return WorkflowConstraints(
        "products",
        members=MappingProxyType(members),
        cardinality=_CARDINALITY,
        families=frozenset(f"fam-{practice}" for practice in _PRACTICES),
        procedure_sources=frozenset(f"products/{path}" for path in _PROCEDURES),
    )


def _validate_workflows(
    raw: bytes, procedure_sources: set[str], predicates: set[str]
) -> list[dict[str, Any]]:
    return list(validate_workflow_records(
        raw,
        products_workflow_constraints(),
        predicates=frozenset(predicates),
        source_ids=frozenset(procedure_sources),
    ))
