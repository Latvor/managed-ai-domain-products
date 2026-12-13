"""Products cross-domain handoff adapter for ``domain-handoff/1`` (both directions).

A producer's ``PublicationIntent``, the immutable edition a receiving authority
committed for it, and a consumer's own ``ObservationEnvelope`` of that edition
are three separate facts. This module is the Products side of both hops:

Receive (Business or Research -> Products)
    ``receive`` admits one ``domain-handoff/1`` delivery on a Products-owned
    ``InboundRoute``. Every source must be a ``committed-edition-ref/1`` with a
    positive store version, the sha256 of its stored bytes and an immutable mode;
    a head, cursor or unpinned edition is refused. Products re-reads each pinned
    edition through an injected ``read(namespace, key, version) -> bytes | None``,
    checks the stored bytes against the pin and the canonical payload against the
    edition's payload digest, applies the route's field projection and carries any
    upstream lineage pins. It then forms its own ``observation-envelope/1`` whose
    ``domain_id`` is ``products`` and whose pins are the source editions, exactly
    as the SDK's ``CrossDomainHandoffEnvelope.to_observation`` would. The
    delivery's ``causal_ids`` must be exactly the sorted set of its editions'
    causal ids and are preserved unchanged into the intake payload.

Emit (Products -> Business or Presentation)
    ``publication_intent`` builds a Products ``publication-intent/1``;
    ``commit_edition`` binds that intent to the edition its receiver committed,
    after checking the committed bytes against both the pin and the intent's
    payload digest; ``handoff`` and ``fan_out`` address that pinned edition to
    consumer routes as ``domain-handoff/1`` envelopes. An incompatible route
    parks with its refusal while unrelated routes proceed.

Dispositions are fail-closed. Unverifiable digests, floating or mutable
editions, causal-id drift, wrong routes, authorities, schemas, grades or
adapters are *refused*. An unreadable edition or a join still waiting for a role
is *held* with a wake condition. Neither yields an intake payload.

Wire shapes, field order of the canonical forms, digests (sha256 over sorted-key
compact JSON) and the delivery identity follow the SDK contracts byte for byte,
so an SDK host and this adapter compute identical digests. The module imports
only the standard library, performs no I/O beyond the injected reader and
makes no commits: the caller persists results under its own put-once guard
keyed by ``delivery_identity``.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

DOMAIN = "products"

HANDOFF_CONTRACT = "domain-handoff/1"
COMMITTED_EDITION_CONTRACT = "committed-edition-ref/1"
HANDOFF_ROUTE_CONTRACT = "handoff-route/1"
HANDOFF_ADAPTER_CONTRACT = "handoff-adapter/1"
OBSERVATION_ENVELOPE_CONTRACT = "observation-envelope/1"
PUBLICATION_INTENT_CONTRACT = "publication-intent/1"

INTAKE_FORMAT = "products-handoff-intake/1"
PROJECTION_FORMAT = "products-handoff-projection/1"

EVIDENCE_GRADES: tuple[str, ...] = ("ungraded", "graded", "verified")
EDITION_MODES: tuple[str, ...] = ("immutable", "content-addressed")

# The hops this adapter edition serves. Anything else needs a new edition.
INBOUND_PRODUCERS: tuple[str, ...] = ("business", "research")
OUTBOUND_CONSUMERS: tuple[str, ...] = ("business", "presentation")

ADMITTED, HELD, REFUSED = "admitted", "held", "refused"

REFUSAL_CODES: tuple[str, ...] = (
    # shared with the SDK's domain-handoff/1 catalogue
    "contract",
    "unpinned-edition",
    "mutable-edition",
    "intent-mismatch",
    "causal-id",
    "authority",
    "route-mismatch",
    "duplicate-role",
    "schema-edition",
    "evidence-grade",
    "unverified-adapter",
    "payload-digest",
    "adapter-nondeterministic",
    "replay-conflict",
    # Products receiver checks on the re-read edition
    "edition-digest",
    "edition-undecodable",
    "projection",
)
HOLD_REASONS: tuple[str, ...] = ("edition-unavailable", "join-incomplete")

_SHA256_RE = re.compile(r"^[0-9a-f]{64}\Z")
_IDENTIFIER_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}\Z")
_SCHEMA_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,127}\Z")
_MAX_TOKEN = 256

_PIN_KEYS = frozenset({"namespace", "key", "version", "sha256"})
_EDITION_KEYS = frozenset(
    {
        "authority",
        "causal_id",
        "commit_receipt_digest",
        "contract",
        "evidence_grade",
        "intent_digest",
        "mode",
        "payload_digest",
        "pin",
        "producer_domain_id",
        "revision",
        "schema",
        "target",
    }
)
_ADAPTER_KEYS = frozenset(
    {
        "adapter_id",
        "contract",
        "edition",
        "from_grade",
        "from_schema",
        "manifest_digest",
        "to_grade",
        "to_schema",
        "verification_digest",
    }
)
_INPUT_KEYS = frozenset({"adapter", "edition", "role"})
_ENVELOPE_KEYS = frozenset(
    {
        "causal_ids",
        "consumer_domain_id",
        "contract",
        "inputs",
        "projection_digest",
        "receiver_binding",
        "route_id",
        "tenant_scope",
        "workflow_instance",
    }
)
_INTENT_KEYS = frozenset(
    {
        "contract",
        "domain_id",
        "expected_version",
        "labels",
        "payload_digest",
        "target",
        "verdict_digest",
    }
)

Reader = Callable[[str, str, int], "bytes | None"]
PayloadAdapter = Callable[[Mapping[str, Any], Any], Any]


class HandoffRefused(ValueError):
    """A handoff was refused at ``subject`` with one catalogued ``code``."""

    def __init__(self, subject: str, code: str, detail: str = "") -> None:
        if code not in REFUSAL_CODES:
            raise ValueError(f"uncatalogued handoff refusal code {code!r}")
        self.subject, self.code, self.detail = subject, code, detail
        super().__init__(f"{subject}: {code}" + (f": {detail}" if detail else ""))

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "detail": self.detail, "subject": self.subject}


class _Held(Exception):
    def __init__(self, reason: str, detail: str, wake: str) -> None:
        super().__init__(detail)
        self.reason, self.detail, self.wake = reason, detail, wake


# ---------------------------------------------------------------------------
# primitives


def _refuse_unless(condition: bool, subject: str, code: str, detail: str) -> None:
    if not condition:
        raise HandoffRefused(subject, code, detail)


def _is_sha256(value: object) -> bool:
    return isinstance(value, str) and bool(_SHA256_RE.match(value))


def _is_identifier(value: object) -> bool:
    return isinstance(value, str) and bool(_IDENTIFIER_RE.match(value))


def _is_schema(value: object) -> bool:
    return isinstance(value, str) and bool(_SCHEMA_RE.match(value))


def _is_token(value: object) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value) <= _MAX_TOKEN
        and value == value.strip()
        and value.isprintable()
    )


def _is_count(value: object, minimum: int) -> bool:
    return type(value) is int and value >= minimum


def _strict_keys(doc: object, expected: frozenset[str], subject: str) -> Mapping[str, Any]:
    _refuse_unless(isinstance(doc, Mapping), subject, "contract", "wire value must be an object")
    assert isinstance(doc, Mapping)
    keys = frozenset(doc)
    _refuse_unless(
        keys == expected,
        subject,
        "contract",
        f"unknown fields {sorted(keys - expected)} / missing fields {sorted(expected - keys)}",
    )
    return doc


def _wire(value: Any) -> Any:
    """Accept an SDK object (anything with ``to_dict``) or its wire form."""
    to_dict = getattr(value, "to_dict", None)
    return to_dict() if callable(to_dict) and not isinstance(value, Mapping) else value


def canonical_bytes(value: Any) -> bytes:
    """Sorted-key compact UTF-8 JSON; NaN and Infinity are refused (SDK canonical form)."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def canonical_digest(value: Any) -> str:
    """``H(x)``: lowercase sha256 of ``canonical_bytes(x)``."""
    try:
        return hashlib.sha256(canonical_bytes(value)).hexdigest()
    except (TypeError, ValueError) as exc:
        raise HandoffRefused("payload", "contract", f"value is not canonical JSON: {exc}") from exc


def grade_rank(grade: str) -> int:
    _refuse_unless(grade in EVIDENCE_GRADES, "grade", "evidence-grade", f"unknown grade {grade!r}")
    return EVIDENCE_GRADES.index(grade)


def _strict_json(raw: bytes, subject: str) -> Any:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key, value in pairs:
            if key in out:
                raise ValueError(f"duplicate key {key!r}")
            out[key] = value
        return out

    def no_constant(name: str) -> Any:
        raise ValueError(f"non-finite number {name}")

    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=no_constant)
    except (UnicodeDecodeError, ValueError) as exc:
        raise HandoffRefused(subject, "edition-undecodable", str(exc)) from None


# ---------------------------------------------------------------------------
# pins and committed editions


@dataclass(frozen=True, order=True)
class Pin:
    """A committed store record: ``(namespace, key, version >= 1, sha256 of stored bytes)``."""

    namespace: str
    key: str
    version: int
    sha256: str

    @classmethod
    def from_wire(cls, doc: object, subject: str) -> Pin:
        _refuse_unless(isinstance(doc, Mapping), subject, "unpinned-edition", "pin must be an object")
        row = _strict_keys(doc, _PIN_KEYS, subject)
        return cls(row["namespace"], row["key"], row["version"], row["sha256"]).validate(subject)

    def validate(self, subject: str) -> Pin:
        _refuse_unless(
            isinstance(self.namespace, str)
            and bool(self.namespace.strip())
            and isinstance(self.key, str)
            and bool(self.key.strip()),
            subject,
            "unpinned-edition",
            "pin requires namespace and key",
        )
        _refuse_unless(
            _is_count(self.version, 1),
            subject,
            "unpinned-edition",
            f"pin {self.key!r} requires a positive integer store version",
        )
        _refuse_unless(
            _is_sha256(self.sha256),
            subject,
            "unpinned-edition",
            f"pin {self.key!r} requires the lowercase sha256 of its stored bytes",
        )
        return self

    def to_wire(self) -> dict[str, Any]:
        return {"key": self.key, "namespace": self.namespace, "sha256": self.sha256, "version": self.version}


@dataclass(frozen=True)
class EditionRef:
    """``committed-edition-ref/1``: an immutable edition committed for one intent."""

    authority: str
    pin: Pin
    mode: str
    producer_domain_id: str
    target: str
    intent_digest: str
    payload_digest: str
    schema: str
    evidence_grade: str
    causal_id: str
    commit_receipt_digest: str
    revision: int | None = None
    contract: str = COMMITTED_EDITION_CONTRACT

    @classmethod
    def from_wire(cls, doc: object, subject: str = "edition") -> EditionRef:
        row = _strict_keys(doc, _EDITION_KEYS, subject)
        return cls(
            authority=row["authority"],
            pin=Pin.from_wire(row["pin"], subject),
            mode=row["mode"],
            producer_domain_id=row["producer_domain_id"],
            target=row["target"],
            intent_digest=row["intent_digest"],
            payload_digest=row["payload_digest"],
            schema=row["schema"],
            evidence_grade=row["evidence_grade"],
            causal_id=row["causal_id"],
            commit_receipt_digest=row["commit_receipt_digest"],
            revision=row["revision"],
            contract=row["contract"],
        ).validate(subject)

    def validate(self, subject: str = "edition") -> EditionRef:
        _refuse_unless(
            self.contract == COMMITTED_EDITION_CONTRACT, subject, "contract", "wrong edition contract"
        )
        _refuse_unless(_is_token(self.authority), subject, "authority", "edition names no authority")
        _refuse_unless(isinstance(self.pin, Pin), subject, "unpinned-edition", "edition has no pin")
        self.pin.validate(subject)
        _refuse_unless(
            self.revision is None or _is_count(self.revision, 0),
            subject,
            "unpinned-edition",
            "edition revision must be a non-negative integer when present",
        )
        _refuse_unless(
            self.mode in EDITION_MODES,
            subject,
            "mutable-edition",
            f"edition mode {self.mode!r} is not one of {list(EDITION_MODES)}; "
            "a head, cursor or latest pointer cannot be handed off",
        )
        _refuse_unless(
            _is_identifier(self.producer_domain_id),
            subject,
            "contract",
            "producer_domain_id must be an identifier",
        )
        _refuse_unless(
            isinstance(self.target, str) and bool(self.target.strip()),
            subject,
            "contract",
            "edition target is required",
        )
        for label in ("intent_digest", "payload_digest", "commit_receipt_digest"):
            _refuse_unless(
                _is_sha256(getattr(self, label)),
                subject,
                "contract",
                f"edition {label} must be a lowercase sha256",
            )
        _refuse_unless(_is_schema(self.schema), subject, "schema-edition", "edition schema is invalid")
        _refuse_unless(
            self.evidence_grade in EVIDENCE_GRADES,
            subject,
            "evidence-grade",
            f"edition evidence_grade must be one of {list(EVIDENCE_GRADES)}",
        )
        _refuse_unless(
            _is_sha256(self.causal_id), subject, "causal-id", "edition must carry its causal_id"
        )
        return self

    @property
    def edition_key(self) -> list[Any]:
        return [self.authority, self.pin.namespace, self.pin.key, self.pin.version]

    def to_wire(self) -> dict[str, Any]:
        return {
            "authority": self.authority,
            "causal_id": self.causal_id,
            "commit_receipt_digest": self.commit_receipt_digest,
            "contract": self.contract,
            "evidence_grade": self.evidence_grade,
            "intent_digest": self.intent_digest,
            "mode": self.mode,
            "payload_digest": self.payload_digest,
            "pin": self.pin.to_wire(),
            "producer_domain_id": self.producer_domain_id,
            "revision": self.revision,
            "schema": self.schema,
            "target": self.target,
        }

    def digest(self) -> str:
        return canonical_digest(self.to_wire())


@dataclass(frozen=True)
class AdapterRef:
    """``handoff-adapter/1``: an installed adapter that maps one schema/grade into another."""

    adapter_id: str
    edition: str
    manifest_digest: str
    from_schema: str
    to_schema: str
    from_grade: str
    to_grade: str
    verification_digest: str
    contract: str = HANDOFF_ADAPTER_CONTRACT

    @classmethod
    def from_wire(cls, doc: object, subject: str = "adapter") -> AdapterRef:
        row = _strict_keys(doc, _ADAPTER_KEYS, subject)
        return cls(**{name: row[name] for name in _ADAPTER_KEYS}).validate(subject)

    def validate(self, subject: str = "adapter") -> AdapterRef:
        _refuse_unless(
            self.contract == HANDOFF_ADAPTER_CONTRACT, subject, "contract", "wrong adapter contract"
        )
        _refuse_unless(
            _is_token(self.adapter_id)
            and _is_token(self.edition)
            and _is_sha256(self.manifest_digest)
            and _is_sha256(self.verification_digest),
            subject,
            "unverified-adapter",
            "adapter requires id, edition, manifest and verification digests",
        )
        _refuse_unless(
            _is_schema(self.from_schema) and _is_schema(self.to_schema),
            subject,
            "schema-edition",
            "adapter schemas must be schema edition tokens",
        )
        _refuse_unless(
            self.from_grade in EVIDENCE_GRADES and self.to_grade in EVIDENCE_GRADES,
            subject,
            "evidence-grade",
            "adapter grades are not catalogued",
        )
        return self

    def to_wire(self) -> dict[str, Any]:
        return {name: getattr(self, name) for name in sorted(_ADAPTER_KEYS)}

    def digest(self) -> str:
        return canonical_digest(self.to_wire())


# ---------------------------------------------------------------------------
# the handoff envelope (structure only; route admission is direction-specific)


@dataclass(frozen=True)
class _Input:
    role: str
    edition: EditionRef
    adapter: AdapterRef | None


@dataclass(frozen=True)
class _Envelope:
    wire: Mapping[str, Any]
    route_id: str
    consumer_domain_id: str
    tenant_scope: str
    workflow_instance: str
    inputs: tuple[_Input, ...]
    causal_ids: tuple[str, ...]
    projection_digest: str
    receiver_binding: str


def _parse_envelope(value: Any) -> _Envelope:
    wire = _strict_keys(_wire(value), _ENVELOPE_KEYS, "handoff")
    subject = f"handoff:{wire['route_id']}"
    _refuse_unless(
        wire["contract"] == HANDOFF_CONTRACT,
        subject,
        "contract",
        f"contract {wire['contract']!r} is not {HANDOFF_CONTRACT!r}",
    )
    _refuse_unless(
        _is_identifier(wire["route_id"]) and _is_identifier(wire["consumer_domain_id"]),
        subject,
        "route-mismatch",
        "route_id and consumer_domain_id must be identifiers",
    )
    _refuse_unless(
        _is_token(wire["tenant_scope"]) and _is_token(wire["workflow_instance"]),
        subject,
        "contract",
        "tenant_scope and workflow_instance are required",
    )
    _refuse_unless(
        _is_sha256(wire["projection_digest"]) and _is_sha256(wire["receiver_binding"]),
        subject,
        "route-mismatch",
        "handoff requires projection and receiver binding digests",
    )
    raw_inputs = wire["inputs"]
    _refuse_unless(
        isinstance(raw_inputs, list | tuple) and bool(raw_inputs),
        subject,
        "contract",
        "inputs must be a non-empty list",
    )
    inputs = []
    for raw in raw_inputs:
        row = _strict_keys(raw, _INPUT_KEYS, subject)
        role = row["role"]
        _refuse_unless(_is_identifier(role), subject, "contract", "role must be an identifier")
        edition = EditionRef.from_wire(row["edition"], f"{subject}:{role}")
        adapter = None if row["adapter"] is None else AdapterRef.from_wire(row["adapter"], f"{subject}:{role}")
        inputs.append(_Input(role, edition, adapter))
    roles = [item.role for item in inputs]
    _refuse_unless(len(set(roles)) == len(roles), subject, "duplicate-role", "a role appears twice")
    _refuse_unless(roles == sorted(roles), subject, "contract", "inputs must be sorted by role")
    causal = wire["causal_ids"]
    _refuse_unless(
        isinstance(causal, list | tuple) and bool(causal) and all(_is_sha256(c) for c in causal),
        subject,
        "causal-id",
        "a handoff must carry the causal ids of its source editions",
    )
    expected = sorted({item.edition.causal_id for item in inputs})
    _refuse_unless(
        list(causal) == expected,
        subject,
        "causal-id",
        "causal_ids must equal the sorted set of source edition causal ids",
    )
    return _Envelope(
        wire=wire,
        route_id=wire["route_id"],
        consumer_domain_id=wire["consumer_domain_id"],
        tenant_scope=wire["tenant_scope"],
        workflow_instance=wire["workflow_instance"],
        inputs=tuple(inputs),
        causal_ids=tuple(causal),
        projection_digest=wire["projection_digest"],
        receiver_binding=wire["receiver_binding"],
    )


def _delivery_identity(env: _Envelope) -> str:
    """SDK replay identity: content digests are excluded so changed bytes conflict."""
    return canonical_digest(
        [
            HANDOFF_CONTRACT,
            "delivery",
            env.tenant_scope,
            env.workflow_instance,
            env.route_id,
            env.consumer_domain_id,
            [[item.role, *item.edition.edition_key] for item in env.inputs],
            env.receiver_binding,
            env.projection_digest,
        ]
    )


def delivery_identity(envelope: Any) -> str:
    """Replay identity of a ``domain-handoff/1`` envelope (object or wire form)."""
    return _delivery_identity(_parse_envelope(envelope))


def envelope_digest(envelope: Any) -> str:
    """Full-content digest of a ``domain-handoff/1`` envelope (object or wire form)."""
    return canonical_digest(_parse_envelope(envelope).wire)


def reconcile_redelivery(recorded: Any, incoming: Any) -> str:
    """``"replay"`` for an identical redelivery, ``"distinct"`` for another delivery;
    a different envelope under a recorded delivery identity is refused."""
    old, new = _parse_envelope(recorded), _parse_envelope(incoming)
    if _delivery_identity(old) != _delivery_identity(new):
        return "distinct"
    _refuse_unless(
        canonical_digest(old.wire) == canonical_digest(new.wire),
        f"handoff:{new.route_id}",
        "replay-conflict",
        "a different envelope was presented for an already-recorded delivery identity",
    )
    return "replay"


def _route_input_wire(
    role: str, schemas: Iterable[str], grade: str, authorities: Iterable[str]
) -> dict[str, Any]:
    return {
        "accepted_schemas": sorted(schemas),
        "authorities": sorted(authorities),
        "required_grade": grade,
        "role": role,
    }


def _check_role_set(
    subject: str, role: str, schemas: Sequence[str], grade: str, authorities: Sequence[str]
) -> None:
    _refuse_unless(_is_identifier(role), subject, "contract", "role must be an identifier")
    _refuse_unless(
        bool(schemas) and all(_is_schema(s) for s in schemas) and len(set(schemas)) == len(schemas),
        subject,
        "schema-edition",
        f"role {role!r} must accept a non-empty set of schema editions",
    )
    _refuse_unless(grade in EVIDENCE_GRADES, subject, "evidence-grade", f"role {role!r} grade")
    _refuse_unless(
        bool(authorities)
        and all(_is_token(a) for a in authorities)
        and len(set(authorities)) == len(authorities),
        subject,
        "authority",
        f"role {role!r} must name its accepted committing authorities",
    )


# ---------------------------------------------------------------------------
# receive: Business or Research -> Products


@dataclass(frozen=True)
class InboundRole:
    """One join role Products accepts: producers, schemas, grade, authorities, projection.

    ``fields`` is the evidence field selection Products may read from the
    re-read payload; ``lineage_field`` (one of ``fields``) holds upstream edition
    pins that must themselves be committed pins and are carried as lineage.
    """

    role: str
    producers: tuple[str, ...]
    accepted_schemas: tuple[str, ...]
    required_grade: str
    authorities: tuple[str, ...]
    fields: tuple[str, ...]
    lineage_field: str = ""

    def validate(self, subject: str) -> InboundRole:
        _check_role_set(subject, self.role, self.accepted_schemas, self.required_grade, self.authorities)
        _refuse_unless(
            bool(self.producers)
            and len(set(self.producers)) == len(self.producers)
            and all(p in INBOUND_PRODUCERS for p in self.producers),
            subject,
            "route-mismatch",
            f"role {self.role!r} producers must be among {list(INBOUND_PRODUCERS)}",
        )
        _refuse_unless(
            bool(self.fields)
            and all(isinstance(f, str) and f.strip() == f and f for f in self.fields)
            and len(set(self.fields)) == len(self.fields),
            subject,
            "projection",
            f"role {self.role!r} must select a non-empty set of payload fields",
        )
        _refuse_unless(
            not self.lineage_field or self.lineage_field in self.fields,
            subject,
            "projection",
            f"role {self.role!r} lineage_field must be one of its selected fields",
        )
        return self


@dataclass(frozen=True)
class InboundRoute:
    """A Products-owned receiver transition from committed editions into Products intake.

    The route is data. ``projection_digest`` is derived from the role projections,
    so a delivery addressed to a different field selection is a route mismatch.
    ``receiver_binding`` pins the Products binding edition the route was authorized
    against. ``verified_adapters`` lists the only adapters that may bridge a schema
    or grade gap; ``adapters`` supplies their pure implementations by adapter digest.
    """

    route_id: str
    roles: tuple[InboundRole, ...]
    receiver_binding: str
    verified_adapters: tuple[AdapterRef, ...] = ()
    adapters: Mapping[str, PayloadAdapter] = field(default_factory=dict, compare=False)

    @property
    def consumer_domain_id(self) -> str:
        return DOMAIN

    def validate(self) -> InboundRoute:
        subject = f"route:{self.route_id}"
        _refuse_unless(_is_identifier(self.route_id), subject, "route-mismatch", "route_id")
        _refuse_unless(bool(self.roles), subject, "route-mismatch", "a route needs a role")
        names = [role.validate(subject).role for role in self.roles]
        _refuse_unless(len(set(names)) == len(names), subject, "duplicate-role", "roles repeat")
        _refuse_unless(
            _is_sha256(self.receiver_binding), subject, "route-mismatch", "receiver_binding digest"
        )
        digests = [adapter.validate(subject).digest() for adapter in self.verified_adapters]
        _refuse_unless(
            len(set(digests)) == len(digests), subject, "unverified-adapter", "adapters repeat"
        )
        _refuse_unless(
            set(self.adapters) <= set(digests),
            subject,
            "unverified-adapter",
            "an adapter implementation is registered for an unverified adapter",
        )
        return self

    def role(self, name: str) -> InboundRole:
        for item in self.roles:
            if item.role == name:
                return item
        raise HandoffRefused(f"route:{self.route_id}", "route-mismatch", f"no role {name!r}")

    def projection(self) -> dict[str, Any]:
        return {
            "consumer_domain_id": DOMAIN,
            "format": PROJECTION_FORMAT,
            "roles": [
                {
                    "fields": sorted(item.fields),
                    "lineage_field": item.lineage_field,
                    "producers": sorted(item.producers),
                    "role": item.role,
                }
                for item in sorted(self.roles, key=lambda r: r.role)
            ],
        }

    @property
    def projection_digest(self) -> str:
        return canonical_digest(self.projection())

    def to_wire(self) -> dict[str, Any]:
        """The SDK ``handoff-route/1`` form of this route."""
        return {
            "consumer_domain_id": DOMAIN,
            "contract": HANDOFF_ROUTE_CONTRACT,
            "inputs": [
                _route_input_wire(r.role, r.accepted_schemas, r.required_grade, r.authorities)
                for r in sorted(self.roles, key=lambda r: r.role)
            ],
            "projection_digest": self.projection_digest,
            "receiver_binding": self.receiver_binding,
            "route_id": self.route_id,
            "verified_adapters": sorted(
                (adapter.to_wire() for adapter in self.verified_adapters), key=canonical_digest
            ),
        }

    def digest(self) -> str:
        return canonical_digest(self.to_wire())


@dataclass(frozen=True)
class IntakeResult:
    """``admitted`` carries an intake payload; ``held`` and ``refused`` never do.

    ``observation`` is Products' own ``observation-envelope/1`` wire (complete when
    admitted, incomplete with the hold reason when held, absent when refused).
    """

    disposition: str
    code: str = ""
    detail: str = ""
    wake: str = ""
    delivery_identity: str = ""
    causal_ids: tuple[str, ...] = ()
    intake: Mapping[str, Any] | None = None
    observation: Mapping[str, Any] | None = None

    @property
    def admitted(self) -> bool:
        return self.disposition == ADMITTED


def receive(delivery: Any, *, route: InboundRoute, read: Reader) -> IntakeResult:
    """Admit one Business/Research ``domain-handoff/1`` delivery into Products intake.

    ``read(namespace, key, version)`` returns the stored bytes of exactly that
    edition, or ``None`` when it cannot be reopened (which is not absence).
    """
    env: _Envelope | None = None
    identity = ""
    try:
        route.validate()
        env = _parse_envelope(delivery)
        identity = _delivery_identity(env)
        _admit_on_route(env, route)
        inputs, holds = [], []
        for item in env.inputs:
            try:
                inputs.append(_reopen_input(item, route, read, f"handoff:{env.route_id}:{item.role}"))
            except _Held as held:
                holds.append(held)
        missing = [r.role for r in sorted(route.roles, key=lambda r: r.role)
                   if r.role not in {i.role for i in env.inputs}]
        if missing:
            raise _Held("join-incomplete", f"join still waits for roles {missing}",
                        f"committed editions for roles {missing} on route {route.route_id}")
        if holds:
            raise holds[0]
    except HandoffRefused as refused:
        causal = env.causal_ids if env is not None else ()
        return IntakeResult(REFUSED, refused.code, str(refused), "", identity, causal)
    except _Held as held:
        assert env is not None
        payload = {
            "consumer_domain_id": DOMAIN,
            "delivery_identity": identity,
            "causal_ids": list(env.causal_ids),
            "format": INTAKE_FORMAT,
            "hold": {"reason": held.reason, "wake": held.wake},
            "route": _route_summary(route),
        }
        observation = _observation(env, identity, payload, held.detail)
        return IntakeResult(HELD, held.reason, held.detail, held.wake, identity, env.causal_ids,
                            None, observation)

    intake = {
        "causal_ids": list(env.causal_ids),
        "consumer_domain_id": DOMAIN,
        "delivery_identity": identity,
        "envelope_digest": canonical_digest(env.wire),
        "format": INTAKE_FORMAT,
        "inputs": inputs,
        "route": _route_summary(route),
        "tenant_scope": env.tenant_scope,
        "workflow_instance": env.workflow_instance,
    }
    return IntakeResult(ADMITTED, "", "", "", identity, env.causal_ids, intake,
                        _observation(env, identity, intake, ""))


def _route_summary(route: InboundRoute) -> dict[str, Any]:
    return {
        "digest": route.digest(),
        "projection_digest": route.projection_digest,
        "receiver_binding": route.receiver_binding,
        "route_id": route.route_id,
    }


def _admit_on_route(env: _Envelope, route: InboundRoute) -> None:
    subject = f"handoff:{env.route_id}"
    _refuse_unless(
        env.consumer_domain_id == DOMAIN and env.route_id == route.route_id,
        subject,
        "route-mismatch",
        f"delivery is addressed to {env.consumer_domain_id!r}/{env.route_id!r}",
    )
    _refuse_unless(
        env.projection_digest == route.projection_digest
        and env.receiver_binding == route.receiver_binding,
        subject,
        "route-mismatch",
        "delivery projection or receiver binding differs from the route",
    )
    known = {r.role for r in route.roles}
    extra = sorted(item.role for item in env.inputs if item.role not in known)
    _refuse_unless(not extra, subject, "route-mismatch", f"roles {extra} are not on this route")
    for item in env.inputs:
        accepted = route.role(item.role)
        where = f"{subject}:{item.role}"
        edition = item.edition
        _refuse_unless(
            edition.producer_domain_id in accepted.producers,
            where,
            "route-mismatch",
            f"producer {edition.producer_domain_id!r} is not accepted for role {item.role!r}",
        )
        _refuse_unless(
            edition.authority in accepted.authorities,
            where,
            "authority",
            f"authority {edition.authority!r} is not accepted for role {item.role!r}",
        )
        _check_grade_and_schema(
            item, accepted.accepted_schemas, accepted.required_grade, where,
            route.verified_adapters,
        )


def _check_grade_and_schema(
    item: _Input,
    schemas: Sequence[str],
    grade: str,
    subject: str,
    verified: Sequence[AdapterRef],
) -> None:
    edition, adapter = item.edition, item.adapter
    if adapter is None:
        _refuse_unless(
            edition.schema in schemas,
            subject,
            "schema-edition",
            f"schema {edition.schema!r} is not accepted; an explicit verified adapter is required",
        )
        _refuse_unless(
            grade_rank(edition.evidence_grade) >= grade_rank(grade),
            subject,
            "evidence-grade",
            f"{edition.evidence_grade!r} evidence cannot satisfy a {grade!r} requirement",
        )
        return
    _refuse_unless(
        any(known.digest() == adapter.digest() for known in verified),
        subject,
        "unverified-adapter",
        f"adapter {adapter.adapter_id!r}@{adapter.edition!r} is not verified on this route",
    )
    _refuse_unless(
        adapter.from_schema == edition.schema and adapter.from_grade == edition.evidence_grade,
        subject,
        "unverified-adapter",
        "adapter does not apply to this edition's schema and grade",
    )
    _refuse_unless(
        adapter.to_schema in schemas, subject, "schema-edition", "adapter output schema not accepted"
    )
    _refuse_unless(
        grade_rank(adapter.to_grade) >= grade_rank(grade),
        subject,
        "evidence-grade",
        f"adapter output grade {adapter.to_grade!r} is below {grade!r}",
    )


def _reopen_input(item: _Input, route: InboundRoute, read: Reader, subject: str) -> dict[str, Any]:
    _refuse_unless(callable(read), subject, "contract", "receive requires an injected read handle")
    pin = item.edition.pin
    raw = read(pin.namespace, pin.key, pin.version)
    if raw is None:
        raise _Held(
            "edition-unavailable",
            f"edition {pin.namespace}/{pin.key}@{pin.version} could not be reopened",
            f"{pin.namespace}/{pin.key}@{pin.version} readable with sha256 {pin.sha256}",
        )
    _refuse_unless(
        isinstance(raw, bytes | bytearray) and hashlib.sha256(raw).hexdigest() == pin.sha256,
        subject,
        "edition-digest",
        f"stored bytes of {pin.key!r}@{pin.version} do not match the pin",
    )
    payload = _strict_json(bytes(raw), subject)
    _refuse_unless(
        canonical_digest(payload) == item.edition.payload_digest,
        subject,
        "payload-digest",
        "re-read payload does not hash to the committed edition's payload digest",
    )
    adapted_digest = None
    if item.adapter is not None:
        payload, adapted_digest = _apply_adapter(item, route, payload, subject)
    accepted = route.role(item.role)
    _refuse_unless(isinstance(payload, Mapping), subject, "projection", "payload is not an object")
    missing = [name for name in accepted.fields if name not in payload]
    _refuse_unless(not missing, subject, "projection", f"payload lacks selected fields {missing}")
    projected = {name: payload[name] for name in sorted(accepted.fields)}
    lineage: list[dict[str, Any]] = []
    if accepted.lineage_field:
        rows = payload[accepted.lineage_field]
        _refuse_unless(
            isinstance(rows, list), subject, "unpinned-edition", "lineage must be a list of pins"
        )
        pins = sorted({Pin.from_wire(row, f"{subject}:lineage") for row in rows})
        lineage = [p.to_wire() for p in pins]
    return {
        "adapted_payload_digest": adapted_digest,
        "adapter": None if item.adapter is None else item.adapter.to_wire(),
        "edition": item.edition.to_wire(),
        "edition_digest": item.edition.digest(),
        "lineage": lineage,
        "projection": projected,
        "role": item.role,
    }


def _apply_adapter(item: _Input, route: InboundRoute, payload: Any, subject: str) -> tuple[Any, str]:
    assert item.adapter is not None
    implementation = route.adapters.get(item.adapter.digest())
    _refuse_unless(
        callable(implementation),
        subject,
        "unverified-adapter",
        "no installed implementation for the verified adapter",
    )
    assert implementation is not None
    before = canonical_digest(payload)
    edition = item.edition.to_wire()
    first = implementation(edition, payload)
    second = implementation(edition, payload)
    _refuse_unless(
        canonical_digest(payload) == before and canonical_digest(edition) == item.edition.digest(),
        subject,
        "adapter-nondeterministic",
        "adapter mutated its input",
    )
    first_digest = canonical_digest(first)
    _refuse_unless(
        canonical_digest(second) == first_digest,
        subject,
        "adapter-nondeterministic",
        "adapter output differs across identical calls",
    )
    return first, first_digest


def _observation(
    env: _Envelope, identity: str, payload: Mapping[str, Any], incomplete_reason: str
) -> dict[str, Any]:
    """Products' own observation: destination domain, source pins in role order."""
    return {
        "complete": not incomplete_reason,
        "contract": OBSERVATION_ENVELOPE_CONTRACT,
        "domain_id": DOMAIN,
        "incomplete_reason": incomplete_reason,
        "payload_digest": canonical_digest(payload),
        "pins": [item.edition.pin.to_wire() for item in env.inputs],
        "source_cut": f"{HANDOFF_CONTRACT}:{identity}",
    }


# ---------------------------------------------------------------------------
# emit: Products -> Business or Presentation


def publication_intent(
    *,
    target: str,
    payload: Any,
    verdict_digest: str,
    expected_version: int | None = None,
    labels: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """A Products ``publication-intent/1`` wire whose payload digest is ``H(payload)``."""
    intent = {
        "contract": PUBLICATION_INTENT_CONTRACT,
        "domain_id": DOMAIN,
        "expected_version": expected_version,
        "labels": dict(sorted((labels or {}).items())),
        "payload_digest": canonical_digest(payload),
        "target": target,
        "verdict_digest": verdict_digest,
    }
    return _parse_intent(intent)


def intent_digest(intent: Any) -> str:
    return canonical_digest(_parse_intent(intent))


def _parse_intent(value: Any) -> dict[str, Any]:
    subject = "intent"
    wire = dict(_strict_keys(_wire(value), _INTENT_KEYS, subject))
    _refuse_unless(
        wire["contract"] == PUBLICATION_INTENT_CONTRACT,
        subject,
        "contract",
        f"contract {wire['contract']!r} is not {PUBLICATION_INTENT_CONTRACT!r}",
    )
    _refuse_unless(
        wire["domain_id"] == DOMAIN,
        subject,
        "intent-mismatch",
        f"only Products intents leave through this adapter, not {wire['domain_id']!r}",
    )
    _refuse_unless(
        _is_sha256(wire["verdict_digest"]) and _is_sha256(wire["payload_digest"]),
        subject,
        "intent-mismatch",
        "intent verdict and payload digests must be lowercase sha256",
    )
    _refuse_unless(
        isinstance(wire["target"], str) and bool(wire["target"].strip()),
        subject,
        "intent-mismatch",
        "intent target is required",
    )
    expected = wire["expected_version"]
    _refuse_unless(
        expected is None or _is_count(expected, 0),
        subject,
        "intent-mismatch",
        "expected_version must be a non-negative integer when present",
    )
    labels = wire["labels"]
    _refuse_unless(
        isinstance(labels, Mapping)
        and all(isinstance(k, str) and isinstance(v, str) for k, v in labels.items()),
        subject,
        "intent-mismatch",
        "intent labels must map strings to strings",
    )
    wire["labels"] = dict(sorted(labels.items()))
    return wire


def commit_edition(
    intent: Any,
    *,
    stored: bytes,
    authority: str,
    pin: Mapping[str, Any],
    mode: str,
    schema: str,
    evidence_grade: str,
    causal_id: str,
    commit_receipt_digest: str,
    revision: int | None = None,
) -> dict[str, Any]:
    """Bind a Products intent to the edition its receiver committed, as ``committed-edition-ref/1``.

    ``stored`` is the committed bytes re-read at ``pin``; they must hash to the pin
    and decode to the payload the intent named.
    """
    wire = _parse_intent(intent)
    committed = Pin.from_wire(pin, "edition")
    _refuse_unless(
        isinstance(stored, bytes | bytearray)
        and hashlib.sha256(stored).hexdigest() == committed.sha256,
        "edition",
        "edition-digest",
        "committed bytes do not match the edition pin",
    )
    _refuse_unless(
        canonical_digest(_strict_json(bytes(stored), "edition")) == wire["payload_digest"],
        "edition",
        "payload-digest",
        "committed payload does not hash to the intent's payload digest",
    )
    if wire["expected_version"] is not None:
        _refuse_unless(
            committed.version > wire["expected_version"],
            "edition",
            "intent-mismatch",
            "the committed version must follow the intent's guarded expected_version",
        )
    edition = EditionRef(
        authority=authority,
        pin=committed,
        mode=mode,
        producer_domain_id=DOMAIN,
        target=wire["target"],
        intent_digest=canonical_digest(wire),
        payload_digest=wire["payload_digest"],
        schema=schema,
        evidence_grade=evidence_grade,
        causal_id=causal_id,
        commit_receipt_digest=commit_receipt_digest,
        revision=revision,
    ).validate()
    return edition.to_wire()


@dataclass(frozen=True)
class OutboundRoute:
    """A consumer-registered single-role route accepting a Products edition."""

    route_id: str
    consumer_domain_id: str
    role: str
    accepted_schemas: tuple[str, ...]
    required_grade: str
    authorities: tuple[str, ...]
    projection_digest: str
    receiver_binding: str

    def validate(self) -> OutboundRoute:
        subject = f"route:{self.route_id}"
        _refuse_unless(
            _is_identifier(self.route_id) and self.consumer_domain_id in OUTBOUND_CONSUMERS,
            subject,
            "route-mismatch",
            f"consumer must be one of {list(OUTBOUND_CONSUMERS)}",
        )
        _check_role_set(subject, self.role, self.accepted_schemas, self.required_grade, self.authorities)
        _refuse_unless(
            _is_sha256(self.projection_digest) and _is_sha256(self.receiver_binding),
            subject,
            "route-mismatch",
            "route requires projection and receiver binding digests",
        )
        return self

    def to_wire(self) -> dict[str, Any]:
        """The SDK ``handoff-route/1`` form of this route."""
        return {
            "consumer_domain_id": self.consumer_domain_id,
            "contract": HANDOFF_ROUTE_CONTRACT,
            "inputs": [
                _route_input_wire(self.role, self.accepted_schemas, self.required_grade, self.authorities)
            ],
            "projection_digest": self.projection_digest,
            "receiver_binding": self.receiver_binding,
            "route_id": self.route_id,
            "verified_adapters": [],
        }

    def digest(self) -> str:
        return canonical_digest(self.to_wire())


def handoff(
    edition: Mapping[str, Any], route: OutboundRoute, *, tenant_scope: str, workflow_instance: str
) -> dict[str, Any]:
    """Address one pinned Products edition to one consumer route as ``domain-handoff/1``."""
    route.validate()
    ref = EditionRef.from_wire(_wire(edition))
    subject = f"handoff:{route.route_id}:{route.role}"
    _refuse_unless(
        ref.producer_domain_id == DOMAIN,
        subject,
        "intent-mismatch",
        f"only Products editions leave through this adapter, not {ref.producer_domain_id!r}",
    )
    _refuse_unless(
        ref.authority in route.authorities,
        subject,
        "authority",
        f"authority {ref.authority!r} is not accepted by {route.consumer_domain_id!r}",
    )
    _check_grade_and_schema(
        _Input(route.role, ref, None), route.accepted_schemas, route.required_grade, subject, ()
    )
    wire = {
        "causal_ids": [ref.causal_id],
        "consumer_domain_id": route.consumer_domain_id,
        "contract": HANDOFF_CONTRACT,
        "inputs": [{"adapter": None, "edition": ref.to_wire(), "role": route.role}],
        "projection_digest": route.projection_digest,
        "receiver_binding": route.receiver_binding,
        "route_id": route.route_id,
        "tenant_scope": tenant_scope,
        "workflow_instance": workflow_instance,
    }
    return dict(_parse_envelope(wire).wire)


def fan_out(
    edition: Mapping[str, Any],
    routes: Sequence[OutboundRoute],
    *,
    tenant_scope: str,
    workflow_instance: str,
) -> dict[str, dict[str, Any] | HandoffRefused]:
    """Deliver one pinned Products edition to every consumer route independently.

    An incompatible route parks with its ``HandoffRefused``; the others proceed.
    """
    EditionRef.from_wire(_wire(edition))
    ids = [route.route_id for route in routes]
    _refuse_unless(len(set(ids)) == len(ids), "fan-out", "route-mismatch", "route ids must be unique")
    results: dict[str, dict[str, Any] | HandoffRefused] = {}
    for route in sorted(routes, key=lambda r: r.route_id):
        try:
            results[route.route_id] = handoff(
                edition, route, tenant_scope=tenant_scope, workflow_instance=workflow_instance
            )
        except HandoffRefused as refused:
            results[route.route_id] = refused
    return results


__all__ = [
    "ADMITTED",
    "COMMITTED_EDITION_CONTRACT",
    "DOMAIN",
    "EDITION_MODES",
    "EVIDENCE_GRADES",
    "HANDOFF_CONTRACT",
    "HELD",
    "HOLD_REASONS",
    "INBOUND_PRODUCERS",
    "INTAKE_FORMAT",
    "OUTBOUND_CONSUMERS",
    "REFUSAL_CODES",
    "REFUSED",
    "AdapterRef",
    "EditionRef",
    "HandoffRefused",
    "InboundRole",
    "InboundRoute",
    "IntakeResult",
    "OutboundRoute",
    "Pin",
    "canonical_bytes",
    "canonical_digest",
    "commit_edition",
    "delivery_identity",
    "envelope_digest",
    "fan_out",
    "handoff",
    "intent_digest",
    "publication_intent",
    "receive",
    "reconcile_redelivery",
]
