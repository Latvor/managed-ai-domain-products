"""Validate the pinned Products workflow records and their typed relations."""

from collections import defaultdict
from typing import Any

from managed_ai_information.core.storage import strict_json_loads

WORKFLOW_SOURCE = "products/workflow_records.json"
WORKFLOW_FORMAT = "coord-ecosystem-workflow-records/1"
WORKFLOW_EDGES = {
    "workflow-family": {
        "includes-role": "agent-role",
        "has-step": "workflow-step",
        "uses-procedure": "procedure",
        "measures": "measurement-dimension",
    },
    "workflow-step": {
        "assigned-to": "agent-role",
        "uses-procedure": "procedure",
        "measures": "measurement-dimension",
    },
    "agent-role": {
        "follows-procedure": "procedure",
        "measures": "measurement-dimension",
    },
    "procedure": {},
    "measurement-dimension": {},
}
WORKFLOW_FIELDS = {
    "workflow-family": {"name": str, "summary": str, "artifact_types": list},
    "workflow-step": {
        "title": str,
        "phase_kind": str,
        "order": int,
        "expected_artifacts": list,
    },
    "agent-role": {
        "name": str,
        "summary": str,
        "capabilities": list,
        "artifact_types": list,
    },
    "procedure": {"name": str, "summary": str, "source_id": str},
    "measurement-dimension": {"name": str, "metric_kind": str, "acceptance_rule": str},
}


def _valid_field(value: object, kind: type) -> bool:
    if kind is int:
        return type(value) is int and value > 0
    if kind is list:
        return (
            isinstance(value, list)
            and bool(value)
            and all(isinstance(item, str) and item.strip() for item in value)
        )
    return isinstance(value, str) and bool(value.strip())


def _validate_workflows(
    raw: bytes, procedure_sources: set[str], predicates: set[str]
) -> list[dict[str, Any]]:
    workflow = strict_json_loads(raw, WORKFLOW_SOURCE, require_object=True)
    if (
        workflow.get("format") != WORKFLOW_FORMAT
        or workflow.get("domain_id") != "products"
    ):
        raise ValueError(
            "workflow records must declare the Products workflow format and domain"
        )
    records = workflow.get("records")
    if not isinstance(records, list) or not records:
        raise ValueError("Products workflow records must be a nonempty list")

    by_id = {}
    for row in records:
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("id"), str)
            or not row["id"]
            or row["id"] in by_id
            or row.get("kind") not in WORKFLOW_EDGES
            or row.get("active") is not True
            or row.get("basis") != []
            or not isinstance(row.get("content"), dict)
            or not isinstance(row.get("relations"), list)
        ):
            raise ValueError("invalid or duplicate Products workflow record")
        by_id[row["id"]] = row

    if not any(row["kind"] == "workflow-family" for row in records):
        raise ValueError("Products workflow records must declare a family")

    targets = {ident: defaultdict(set) for ident in by_id}
    for row in records:
        kind = row["kind"]
        allowed = WORKFLOW_EDGES[kind]
        fields = WORKFLOW_FIELDS[kind]
        content = row["content"]
        if content.keys() != fields.keys() or not all(
            _valid_field(content[key], expected) for key, expected in fields.items()
        ):
            raise ValueError(f"invalid Products workflow content: {row['id']}")
        relations = targets[row["id"]]
        for edge in row["relations"]:
            if (
                not isinstance(edge, dict)
                or set(edge) != {"relation", "target"}
                or not all(isinstance(value, str) for value in edge.values())
            ):
                raise ValueError(f"invalid workflow edge shape from {row['id']}")
            relation, target = edge["relation"], edge["target"]
            if (
                relation not in allowed
                or relation not in predicates
                or by_id.get(target, {}).get("kind") != allowed[relation]
                or target in relations[relation]
            ):
                raise ValueError(f"invalid workflow edge from {row['id']}: {edge}")
            relations[relation].add(target)
        if kind == "workflow-step" and len(relations.get("assigned-to", ())) != 1:
            raise ValueError(
                f"Products workflow step requires exactly one assignee: {row['id']}"
            )
        if relations.keys() != allowed.keys():
            raise ValueError(f"missing workflow edges from {row['id']}")
        if (
            kind == "procedure"
            and row["content"].get("source_id") not in procedure_sources
        ):
            raise ValueError(f"workflow procedure source is unpinned: {row['id']}")
    included_steps = set()
    for row in records:
        if row["kind"] != "workflow-family":
            continue
        family = targets[row["id"]]
        for step in family["has-step"]:
            if not targets[step]["assigned-to"] <= family["includes-role"]:
                raise ValueError(
                    f"Products workflow step {step} has an assignee outside family {row['id']}"
                )
            included_steps.add(step)
    for row in records:
        if row["kind"] == "workflow-step" and row["id"] not in included_steps:
            raise ValueError(f"Products workflow step has no family: {row['id']}")
    return records
