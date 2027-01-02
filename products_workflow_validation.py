"""Products-owned inventory and constraints for Coordination's workflow verifier."""

from collections.abc import Iterable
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
ASSERTION_SCHEMA = "schemas/products-assertion.json"
COVERAGE_MEMBER = "capability-coverage.json"
COVERAGE_SOURCE = f"products/{COVERAGE_MEMBER}"
GRAPH_STANDUP_MEMBER = "products-graph-standup.json"
GRAPH_STANDUP_SOURCE = f"products/{GRAPH_STANDUP_MEMBER}"
HYPERGRAPH_SCHEMA_MEMBERS = (
    "schemas/products-surface-fiber-graph.json",
    "schemas/products-promise-obligation-graph.json",
    "schemas/products-trajectory-signal-discovery.json",
    "schemas/products-ux-ergonomics-graph.json",
)
HYPERGRAPH_SCHEMA_SOURCES = frozenset(f"products/{path}" for path in HYPERGRAPH_SCHEMA_MEMBERS)
CRU_SCHEMA_MEMBERS = (
    "schemas/capability-release-unit.json",
    "schemas/capability-release-input.json",
)
CRU_SCHEMA_SOURCES = frozenset(f"products/{path}" for path in CRU_SCHEMA_MEMBERS)
SENSOR_AND_PROBING_PROCEDURES = (
    "practices/sensor-discovery-and-orthogonal-basis.md",
    "practices/continuous-journey-probing-and-cost-profiling.md",
)
SENSOR_AND_PROBING_SCHEMAS = (
    "schemas/products-sensor-binding.json",
    "schemas/products-journey-graph.json",
)
SENSOR_AND_PROBING_PROCEDURE_SOURCES = frozenset(
    f"products/{path}" for path in SENSOR_AND_PROBING_PROCEDURES
)
SENSOR_AND_PROBING_SOURCES = frozenset(
    f"products/{path}"
    for path in (*SENSOR_AND_PROBING_PROCEDURES, *SENSOR_AND_PROBING_SCHEMAS)
)
CONTINUOUS_PROBING_FAMILY = "fam-continuous-journey-probing"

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
    *,
    assertion_member: bool = False,
    coverage_member: bool = False,
    cru_schema_members: bool = False,
    sensor_and_probing_members: bool = False,
    graph_standup_member: bool = False,
    hypergraph_schema_members: bool = False,
) -> WorkflowConstraints:
    """Select the Products inventory for the mounted catalogue generation."""
    members = dict(_MEMBERS)
    families = {f"fam-{practice}" for practice in _PRACTICES}
    procedure_sources = {f"products/{path}" for path in _PROCEDURES}
    if assertion_member:
        members[ASSERTION_SCHEMA] = "schema"
    if coverage_member:
        members[COVERAGE_MEMBER] = "document"
    if cru_schema_members:
        for path in CRU_SCHEMA_MEMBERS:
            members[path] = "schema"
    if sensor_and_probing_members:
        for path in SENSOR_AND_PROBING_PROCEDURES:
            members[path] = "procedure"
            procedure_sources.add(f"products/{path}")
        for path in SENSOR_AND_PROBING_SCHEMAS:
            members[path] = "schema"
        families.add(CONTINUOUS_PROBING_FAMILY)
    if graph_standup_member:
        members[GRAPH_STANDUP_MEMBER] = "document"
    if hypergraph_schema_members:
        for path in HYPERGRAPH_SCHEMA_MEMBERS:
            members[path] = "schema"
    return WorkflowConstraints(
        "products",
        members=MappingProxyType(members),
        cardinality=_CARDINALITY,
        families=frozenset(families),
        procedure_sources=frozenset(procedure_sources),
    )


def products_workflow_constraints_for_entries(
    entry_ids: Iterable[str],
) -> WorkflowConstraints:
    """Select the Products workflow inventory from the mounted catalogue entry IDs."""
    ids = frozenset(entry_ids)
    return products_workflow_constraints(
        assertion_member=f"products/{ASSERTION_SCHEMA}" in ids,
        coverage_member=COVERAGE_SOURCE in ids,
        cru_schema_members=CRU_SCHEMA_SOURCES.issubset(ids),
        sensor_and_probing_members=SENSOR_AND_PROBING_SOURCES.issubset(ids),
        graph_standup_member=GRAPH_STANDUP_SOURCE in ids,
        hypergraph_schema_members=HYPERGRAPH_SCHEMA_SOURCES.issubset(ids),
    )


def _validate_workflows(
    raw: bytes,
    procedure_sources: set[str],
    predicates: set[str],
    *,
    entry_ids: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    constraints = (
        products_workflow_constraints_for_entries(entry_ids)
        if entry_ids is not None
        else products_workflow_constraints(
            sensor_and_probing_members=SENSOR_AND_PROBING_PROCEDURE_SOURCES.issubset(
                procedure_sources
            )
        )
    )
    return list(
        validate_workflow_records(
            raw,
            constraints,
            predicates=frozenset(predicates),
            source_ids=frozenset(procedure_sources),
        )
    )
