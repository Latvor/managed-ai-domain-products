"""Observe pinned Products packages at the managed-ai-integrator/1 boundary."""

from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

from managed_ai_etl.core.contract import (
    ArtifactObservation,
    Member,
    ObservationBatch,
    ObservedArtifact,
    Target,
    digest,
    parse_utc,
)
from managed_ai_information.core.storage import (
    MAX_BYTES,
    exclusive,
    read_bytes,
    shared,
    strict_json_loads,
)
from managed_ai_information.store.ingest import (
    load_existing_records,
    record_matches_desired,
)
from managed_ai_information.store.selection.domain_selection import (
    DomainSelection,
    load_json,
)
from managed_ai_information.store.system import System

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
STRUCTURAL_PROFILE = {
    "format": "products-edition/1",
    "members": ["domain manifest", "source catalogue", "catalogue member bytes"],
    "order": "path",
}
PROFILE_PIN = {
    "handle": "products-edition-profile",
    "edition": "1",
    "sha256": digest(STRUCTURAL_PROFILE),
}


@dataclass(frozen=True)
class Edition:
    """Verified file identities at an immutable native occurrence."""

    occurrence: str
    members: tuple[tuple[str, str, int], ...]

    def manifest(self) -> list[Member]:
        return [
            {"path": path, "sha256": sha, "bytes": size}
            for path, sha, size in self.members
        ]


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


def _capture(
    root: Path,
    occurrence: str,
    domain_sha256: str,
    *,
    legacy_workflow_sha256: str | None = None,
) -> tuple[Edition, list[dict[str, Any]]]:
    if not occurrence or not domain_sha256:
        raise ValueError("an immutable native occurrence and domain pin are required")
    domain = load_json(root / "domain.json", domain_sha256)
    if domain.get("id") != "products" or domain.get("source_root", ".") != ".":
        raise ValueError("expected the Products package with a local source root")
    catalogue = domain["catalogue"]
    if catalogue["path"] != "catalogue.json":
        raise ValueError("expected catalogue.json in the Products package")
    catalogue_path = root / "catalogue.json"
    catalogue_raw = read_bytes(catalogue_path, MAX_BYTES)
    if sha256(catalogue_raw).hexdigest() != catalogue["sha256"]:
        raise ValueError("Products catalogue pin mismatch")
    if (
        strict_json_loads(catalogue_raw, str(catalogue_path), require_object=True).get(
            "source_root", "."
        )
        != "."
    ):
        raise ValueError("Products catalogue must use a local source root")
    selection = DomainSelection(
        root, {"domains": [{"path": "domain.json", "sha256": domain_sha256}]}
    )
    entries = {entry["id"]: entry for entry in selection.entries}
    selection.validate_catalogue(entries)
    workflow = entries.get(WORKFLOW_SOURCE)
    if workflow and workflow["path"] != "workflow_records.json":
        raise ValueError(
            "workflow_records.json catalogue entry must name the workflow file"
        )
    if not workflow and not legacy_workflow_sha256:
        raise ValueError("workflow_records.json must have an exact catalogue pin")

    domain_raw = read_bytes(root / "domain.json", MAX_BYTES)
    if sha256(domain_raw).hexdigest() != domain_sha256:
        raise ValueError("Products domain changed during capture")
    members = [
        ("domain.json", domain_sha256, len(domain_raw)),
        ("catalogue.json", catalogue["sha256"], len(catalogue_raw)),
    ]
    paths = {path.casefold() for path, _, _ in members}
    procedure_sources = {
        entry["id"] for entry in selection.entries if entry["kind"] == "procedure"
    }
    predicates = set(selection.relation_predicates)
    workflow_raw = None
    for entry in selection.entries:
        path = entry["path"]
        if path.casefold() in paths:
            raise ValueError(f"duplicate Products package path: {path}")
        paths.add(path.casefold())
        raw = selection.body(entry, byte_limit=MAX_BYTES)
        members.append((path, entry["sha256"], len(raw)))
        if entry["id"] == WORKFLOW_SOURCE:
            workflow_raw = raw

    if workflow_raw is None:
        workflow_raw = read_bytes(root / "workflow_records.json", MAX_BYTES)
        if (
            "workflow_records.json" in paths
            or sha256(workflow_raw).hexdigest() != legacy_workflow_sha256
        ):
            raise ValueError(
                "legacy workflow bytes must match the independent predecessor pin"
            )
        members.append(
            ("workflow_records.json", legacy_workflow_sha256, len(workflow_raw))
        )
    workflow_records = _validate_workflows(workflow_raw, procedure_sources, predicates)

    return Edition(occurrence, tuple(sorted(members))), workflow_records


def read_edition(
    root: Path,
    occurrence: str,
    domain_sha256: str,
    *,
    legacy_workflow_sha256: str | None = None,
) -> Edition:
    """Read a package selected by its external domain pin and verify every catalogue member."""
    return _capture(
        root, occurrence, domain_sha256, legacy_workflow_sha256=legacy_workflow_sha256
    )[0]


def _mounted_workflows(
    system: System, root: Path, domain_sha256: str
) -> list[dict[str, Any]]:
    manifest = (root / "domain.json").resolve()
    if not any(
        (system.root / binding["path"]).resolve() == manifest
        and binding["sha256"] == domain_sha256
        for binding in system.persisted_descriptor.get("domains", ())
    ):
        raise ValueError("receiving store must mount the exact Products domain pin")
    return _capture(root, domain_sha256, domain_sha256)[1]


def install_workflows(system: System, root: Path, domain_sha256: str) -> dict:
    """Publish verified workflows in one batch to a store already mounting this exact domain."""
    records = _mounted_workflows(system, root, domain_sha256)
    with exclusive(system.ex.root / "owner.lock"):
        return system.put_batch(
            {
                "format": "managed-ai-batch-update/1",
                "id": f"products-workflows-{domain_sha256}",
                "instance_id": system.instance_id,
                "operations": [
                    {
                        "id": row["id"],
                        "expected_revision": 0,
                        "mode": "replace",
                        "record": row,
                    }
                    for row in records
                ],
            }
        )


class WorkflowAdoptionConflict(ValueError):
    """The existing workflow store differs from the independently pinned edition."""


def adopt_workflows(system: System, root: Path, domain_sha256: str) -> dict:
    """Qualify a complete native predecessor in place and return its existing head pins."""
    if system.backend_bridge.is_primary:
        raise WorkflowAdoptionConflict(
            "workflow adoption requires an authoritative native store"
        )
    with shared(system.ex.root / "owner.lock"):
        records = _mounted_workflows(system, root, domain_sha256)
        heads = load_existing_records(system)
        expected = {row["id"]: row for row in records}
        missing = sorted(expected.keys() - heads.keys())
        unexpected = sorted(
            ident
            for ident in heads.keys() - expected.keys()
            if heads[ident]["kind"] in WORKFLOW_EDGES
        )
        different = sorted(
            ident
            for ident in expected.keys() & heads.keys()
            if not record_matches_desired(heads[ident], expected[ident], {})
        )
        if missing or unexpected or different:
            raise WorkflowAdoptionConflict(
                f"workflow adoption conflict (missing={missing}, unexpected={unexpected}, divergent={different})"
            )
        return {
            "domain_sha256": domain_sha256,
            "records": [
                {key: heads[ident][key] for key in ("id", "revision", "sha256")}
                for ident in sorted(expected)
            ],
        }


def publish_reconciliation(
    system: System, item: ObservedArtifact, anchor_id: str
) -> dict:
    """Publish a structural change and its open obligation under one stable graph identity."""
    observation = item["observation"]
    delta = item["delta"]
    delta_pin = observation["delta_manifest"]
    if (
        not delta
        or observation["type"] != "artifact-observation/1"
        or observation["coverage"] != "complete"
        or delta_pin["handle"] != "products-edition-delta"
        or delta_pin["edition"] != observation["source_occurrence"]
        or delta_pin["sha256"] != digest(delta)
    ):
        raise ValueError("expected a complete pinned Products edition change")

    identity = digest([observation["target"], observation["source_occurrence"]])
    edition_id = f"products-edition-change-{identity}"
    obligation_id = f"products-reconcile-{identity}"
    edition = {
        "id": edition_id,
        "kind": "products-edition-change",
        "content": {
            "title": "Products package edition changed",
            "target": observation["target"],
            "source_occurrence": observation["source_occurrence"],
            "parent_occurrences": observation["parent_occurrences"],
            "native_manifest": observation["native_manifest"],
            "delta_manifest": delta_pin,
            "members": delta,
        },
        "relations": [{"relation": "observes", "target": anchor_id}],
    }
    obligation = {
        "id": obligation_id,
        "kind": "obligation",
        "content": {
            "text": "Reconcile the changed Products edition with its graph and consuming workflows.",
            "disposition": "open",
            "source_scope": edition_id,
        },
        "relations": [{"relation": "references-artifact", "target": edition_id}],
    }
    return system.put_batch(
        {
            "format": "managed-ai-batch-update/1",
            "id": f"products-reconciliation-{identity}",
            "instance_id": system.instance_id,
            "operations": [
                {
                    "id": row["id"],
                    "expected_revision": 0,
                    "mode": "replace",
                    "record": row,
                }
                for row in (edition, obligation)
            ],
        }
    )


class ProductsObserver:
    """Expose one consecutive edition pair through the inbound observer port."""

    def __init__(
        self,
        target: Target,
        previous: Edition | None,
        current: Edition,
        observed_at: str,
    ):
        parse_utc(observed_at)
        if (
            previous
            and previous.occurrence == current.occurrence
            and previous != current
        ):
            raise ValueError(
                "one occurrence cannot identify different Products editions"
            )
        self.target = target.copy()
        self.previous = previous
        self.current = current
        self.observed_at = observed_at

    def observe(
        self, target: Target, cursor: str | None, limit: int
    ) -> ObservationBatch:
        if target != self.target or limit < 1:
            raise ValueError(
                "observation requires its registered target and a positive limit"
            )
        after = self.current.manifest()
        current = self.current.occurrence
        parent = self.previous.occurrence if self.previous else None
        if cursor == current:
            return {
                "artifacts": [],
                "cursor": current,
                "truncated": False,
                "gap": False,
            }
        if cursor != parent:
            return {
                "artifacts": [],
                "cursor": cursor or "",
                "truncated": False,
                "gap": True,
            }

        prior_members = self.previous.manifest() if self.previous else []
        before_paths = {m["path"]: m for m in prior_members}
        after_paths = {m["path"]: m for m in after}
        delta = [
            {
                "path": path,
                "before": before_paths.get(path),
                "after": after_paths.get(path),
            }
            for path in sorted(before_paths.keys() | after_paths.keys())
            if before_paths.get(path) != after_paths.get(path)
        ]
        if not delta:
            return {
                "artifacts": [],
                "cursor": current,
                "truncated": False,
                "gap": False,
            }

        observation: ArtifactObservation = {
            "type": "artifact-observation/1",
            "target": self.target.copy(),
            "source_occurrence": current,
            "parent_occurrences": [parent] if parent else [],
            "cursor": current,
            "observed_at": self.observed_at,
            "native_manifest": {
                "handle": "products-edition",
                "edition": current,
                "sha256": digest(after),
            },
            "delta_manifest": {
                "handle": "products-edition-delta",
                "edition": current,
                "sha256": digest(delta),
            },
            "coverage": "complete",
            "fingerprint": {
                "profile": dict(PROFILE_PIN),
                "binding": dict(PROFILE_PIN),
                "coverage": "unknown",
                "semantic_sha256": None,
            },
        }
        return {
            "artifacts": [
                {"observation": observation, "delta": delta, "normalization": None}
            ],
            "cursor": current,
            "truncated": False,
            "gap": False,
        }
