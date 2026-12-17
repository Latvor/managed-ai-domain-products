"""Classify a verified Products edition pair and serialize release candidates."""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from decimal import Context, Decimal, DecimalException, ROUND_HALF_EVEN, localcontext
import json
from typing import Literal, Protocol

from managed_ai_information.store.domain_api import digest, encode, packet_id, sha

from products_capability_release_gate import (
    Candidate,
    GateContext,
    ReleaseObservationPolicy,
    capability_release_smells as capability_release_smells,
)
from products_identity import CLAIM_MODALITIES, IdentityRelease, ResolvedClaim
from products_page_reading import Smell

RELEASE_KIND = "capability-release-unit"

Change = Literal["introduced", "expanded", "changed-behaviour", "retired"]
_CAPABILITY_ID = re.compile(r"[a-z0-9][a-z0-9-]*(?:\.[a-z0-9][a-z0-9-]*)+")
_MODALITY_RANK = {"planned": 0, "attributed": 1, "demonstrated": 2}


@dataclass(frozen=True, order=True, slots=True)
class EvidencePin:
    namespace: str
    record_id: str
    edition: str
    sha256: str


@dataclass(frozen=True, slots=True)
class FrameRef:
    bundle_pin: EvidencePin
    frame_id: str
    frame_sha256: str


@dataclass(frozen=True, slots=True)
class BeforeAfter:
    before_frame: FrameRef | None
    after_frame: FrameRef | None
    kind: Literal["measured", "specimen", "historical"]


@dataclass(frozen=True, slots=True)
class TryIt:
    intent: Mapping[str, object]
    action_class: str
    requires_capability: str


@dataclass(frozen=True, slots=True)
class Relevance:
    neighborhood_ids: tuple[str, ...] = ()
    intent_kinds: tuple[str, ...] = ()
    settings_keys: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class MeasureChip:
    value: Decimal
    unit: str
    label: str
    measure_pin: EvidencePin


@dataclass(frozen=True, slots=True)
class LandingMeasures:
    contracts_unblocked: int
    objective_segments_closed: int
    neighborhoods_touched: int
    checks_passed: int
    checks_total: int
    source_commit: str
    measure_pin: EvidencePin
    closes_outer_frontier: bool = False


@dataclass(frozen=True, slots=True)
class ChangeMeasure:
    score: Decimal
    measure_pin: EvidencePin


@dataclass(frozen=True, slots=True)
class OutcomeBinding:
    """Display material resolved from an approved binding by the custody adapter."""

    capability_id: str
    change: Change
    claim_id: str | None
    outcome_sentence: str
    route: str
    evidence: tuple[EvidencePin, ...]
    neighborhood_ids: tuple[str, ...]
    before_after: BeforeAfter
    measure: LandingMeasures | ChangeMeasure | None
    try_it: TryIt | None = None
    relevance: Relevance = Relevance()
    chips: tuple[MeasureChip, ...] = ()
    attribution: str | None = None
    disclosure: str | None = None


class ReleaseBinding(Protocol):
    """Resolved members of the mounted release-input contract used by derivation."""

    @property
    def product(self) -> str: ...

    @property
    def from_edition_sha256(self) -> str: ...

    @property
    def to_edition_sha256(self) -> str: ...

    @property
    def prior_claims(self) -> Mapping[str, tuple[str, ...]]: ...

    @property
    def current_claims(self) -> Mapping[str, tuple[str, ...]]: ...

    @property
    def entries(self) -> tuple[OutcomeBinding, ...]: ...

    @property
    def published_at(self) -> datetime: ...


class VerifiedPair(Protocol):
    """The input adapter authenticates both releases and their exact attachment."""

    @property
    def previous(self) -> IdentityRelease: ...

    @property
    def current(self) -> IdentityRelease: ...

    @property
    def binding(self) -> ReleaseBinding: ...

    @property
    def input_sha256(self) -> str: ...


@dataclass(frozen=True, slots=True)
class ReleaseOrigin:
    product: str
    capability_id: str
    from_edition_sha256: str
    to_edition_sha256: str

    @property
    def cru_id(self) -> str:
        packet_id(self.product)
        if not _CAPABILITY_ID.fullmatch(self.capability_id):
            raise ValueError("invalid capability identifier")
        digest(self.from_edition_sha256, "previous edition digest")
        digest(self.to_edition_sha256, "current edition digest")
        return sha("|".join((
            self.product, self.capability_id, self.from_edition_sha256, self.to_edition_sha256,
        )).encode("utf-8"))[:16]


@dataclass(frozen=True, slots=True)
class ReleaseCandidate:
    origin: ReleaseOrigin
    cru_id: str
    body: bytes
    sha256: str


@dataclass(frozen=True, slots=True)
class HeldChange:
    capability_id: str | None
    code: str


@dataclass(frozen=True, slots=True)
class CandidateBatch:
    candidates: tuple[ReleaseCandidate, ...] = ()
    held: tuple[HeldChange, ...] = ()


@dataclass(frozen=True, slots=True)
class _Change:
    kind: Change
    changed_claim_ids: tuple[str, ...] = ()
    needs_disclosure: bool = False


class _Hold(ValueError):
    """A stable derivation diagnostic independent of input order and display copy."""


def _claim_index(
    release: IdentityRelease, references: Mapping[str, tuple[str, ...]],
) -> dict[str, dict[str, ResolvedClaim]]:
    capabilities = set(release.capabilities)
    claims = {claim.claim_id: claim for claim in release.claims}
    if (len(capabilities) != len(release.capabilities) or set(references) != capabilities
        or len(claims) != len(release.claims) or any(
            not _CAPABILITY_ID.fullmatch(capability) for capability in capabilities
        ) or any(claim.modality not in CLAIM_MODALITIES for claim in claims.values())):
        raise _Hold("cru-pair-binding-invalid")
    result = {}
    for capability, claim_ids in references.items():
        if len(set(claim_ids)) != len(claim_ids) or not claims.keys() >= set(claim_ids):
            raise _Hold("cru-pair-binding-invalid")
        result[capability] = {claim_id: claims[claim_id] for claim_id in claim_ids}
    return result


def _classify(
    prior: dict[str, ResolvedClaim] | None, current: dict[str, ResolvedClaim] | None,
) -> _Change | None:
    if prior is None:
        return _Change("introduced")
    if current is None:
        return _Change("retired", needs_disclosure=True)

    gains = {
        key for key, claim in current.items() if claim.modality == "demonstrated"
        and (key not in prior or prior[key].modality != "demonstrated")
    }
    losses = prior.keys() - current.keys()
    matched = (prior.keys() & current.keys()) - gains
    downgrades = {
        key for key in matched
        if _MODALITY_RANK[current[key].modality] < _MODALITY_RANK[prior[key].modality]
    }
    modified = {
        key for key in matched
        if prior[key].text != current[key].text
        or set(prior[key].evidence) != set(current[key].evidence)
    }
    changed = tuple(sorted(losses | downgrades | modified))
    if gains:
        return _Change("expanded", changed, bool(changed))
    if changed:
        return _Change("changed-behaviour", changed, bool(losses or downgrades))
    return None


def _log2(value: int, log_two: Decimal) -> Decimal:
    if value.bit_count() == 1:
        return Decimal(value.bit_length() - 1)
    return Decimal(value).ln() / log_two


def _magnitude(measure: LandingMeasures | ChangeMeasure | None) -> dict:
    if measure is None:
        raise _Hold("cru-magnitude-unknown")
    with localcontext(Context(prec=60, rounding=ROUND_HALF_EVEN)):
        outer = False
        if isinstance(measure, LandingMeasures):
            counts = (
                measure.contracts_unblocked, measure.objective_segments_closed,
                measure.neighborhoods_touched, measure.checks_total,
            )
            if (any(type(count) is not int or count < 0 for count in counts)
                or type(measure.checks_passed) is not int
                or measure.checks_passed != measure.checks_total
                or not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", measure.source_commit)):
                raise _Hold("cru-magnitude-unknown")
            log2 = Decimal(2).ln()
            weights = (Decimal("0.4"), Decimal("0.3"), Decimal("0.2"), Decimal("0.1"))
            score = sum(weight * _log2(count + 1, log2)
                        for weight, count in zip(weights, counts, strict=True))
            outer = measure.closes_outer_frontier
        else:
            score = measure.score
        if not score.is_finite() or score < 0:
            raise _Hold("cru-magnitude-unknown")
        if outer:
            tier = "S"
        elif score >= 1:
            tier = "A"
        elif score >= Decimal("0.5"):
            tier = "B"
        else:
            tier = "C"
        rounded = score.quantize(Decimal("0.001"))
        return {"capability_score": float(rounded) if rounded else 0.0, "tier": tier}


def _wire_chips(chips: tuple[MeasureChip, ...]) -> list[dict]:
    if any(not chip.value.is_finite() for chip in chips):
        raise _Hold("cru-candidate-invalid")
    result = []
    for chip in sorted(set(chips), key=lambda c: (c.unit, c.label, c.value, c.measure_pin)):
        value = format(chip.value, "f") if chip.value else "0"
        if "." in value:
            value = value.rstrip("0").rstrip(".")
        result.append({"value": value, "unit": chip.unit, "label": chip.label,
                       "measure_pin": asdict(chip.measure_pin)})
    return result


def _candidate_fields(
    origin: ReleaseOrigin, cru_id: str, change: _Change, entry: OutcomeBinding,
    claims: dict[str, ResolvedClaim], input_sha256: str, published_at: str, new_until: str,
) -> dict:
    if not entry.outcome_sentence.strip():
        raise _Hold("cru-outcome-binding-missing")
    if change.needs_disclosure and (not entry.disclosure or not entry.disclosure.strip()
                                    or not entry.evidence):
        raise _Hold("cru-disclosure-required")

    claim = claims.get(entry.claim_id) if entry.claim_id is not None else None
    if claim is None:
        if entry.claim_id is not None or not change.needs_disclosure:
            raise _Hold("cru-claim-unbound")
        modality = "demonstrated"  # A signed current disclosure can be the selected claim.
    else:
        modality = claim.modality
    if modality == "attributed" and (not entry.attribution or not entry.attribution.strip()):
        raise _Hold("cru-attribution-required")
    try_it = entry.try_it if change.kind != "retired" else None
    action = None if try_it is None else {
        "intent": dict(try_it.intent),
        "action_class": try_it.action_class,
        "requires_capability": try_it.requires_capability,
    }
    row = {
        "format": "capability-release-unit/1",
        "cru_id": cru_id,
        "product": origin.product,
        "capability_id": origin.capability_id,
        "origin": asdict(origin),
        "attachment_sha256": input_sha256,
        "change": change.kind,
        "outcome_sentence": entry.outcome_sentence,
        "modality": modality,
        "evidence": [asdict(pin) for pin in sorted(set(entry.evidence))],
        "route": entry.route,
        "canvas_anchor": {"neighborhood_ids": sorted(set(entry.neighborhood_ids)),
                          "station": "whats-changed"},
        "before_after": asdict(entry.before_after),
        "try_it": action,
        "relevance_keys": {key: sorted(set(values)) for key, values in asdict(entry.relevance).items()},
        "chips": _wire_chips(entry.chips),
        "magnitude": _magnitude(entry.measure),
        "published_at": published_at,
        "new_until": new_until,
        "push": modality == "demonstrated" and try_it is not None
        and try_it.action_class in ("read", "staged-proposal"),
    }
    if modality == "attributed":
        row["attribution"] = entry.attribution
    if change.changed_claim_ids:
        row["changed_claim_ids"] = list(change.changed_claim_ids)
    if entry.disclosure is not None:
        row["disclosure"] = entry.disclosure
    return row


def _pair_times(pair: VerifiedPair) -> tuple[str, str]:
    before, after, binding = pair.previous.pin, pair.current.pin, pair.binding
    if (before.product_id != binding.product or after.product_id != binding.product
        or before.edition >= after.edition or before.sha256 == after.sha256
        or (before.sha256, after.sha256) != (binding.from_edition_sha256, binding.to_edition_sha256)):
        raise _Hold("cru-pair-invalid")
    timestamp = binding.published_at
    if not isinstance(timestamp, datetime) or timestamp.utcoffset() is None:
        raise _Hold("cru-pair-invalid")
    utc = timestamp.astimezone(UTC)
    ceiling = utc + timedelta(days=30)
    return utc.isoformat().replace("+00:00", "Z"), ceiling.isoformat().replace("+00:00", "Z")


def derive_release_candidates(pair: VerifiedPair) -> CandidateBatch:
    """Return canonical candidates. The release gate qualifies them for public use."""
    try:
        published_at, new_until = _pair_times(pair)
        digest(pair.input_sha256, "attachment digest")
        binding = pair.binding
        prior = _claim_index(pair.previous, binding.prior_claims)
        current = _claim_index(pair.current, binding.current_claims)
    except _Hold as exc:
        return CandidateBatch(held=(HeldChange(None, str(exc)),))
    except (ValueError, OverflowError):
        return CandidateBatch(held=(HeldChange(None, "cru-pair-invalid"),))

    entries = {}
    for entry in binding.entries:
        entries.setdefault((entry.capability_id, entry.change), []).append(entry)

    candidates = []
    held = []
    origins_by_id = {}
    for capability in sorted(prior.keys() | current.keys()):
        change = _classify(prior.get(capability), current.get(capability))
        if change is None:
            continue
        matching = entries.get((capability, change.kind), ())
        if len(matching) != 1:
            code = "cru-outcome-binding-ambiguous" if matching else "cru-outcome-binding-missing"
            held.append(HeldChange(capability, code))
            continue
        origin = ReleaseOrigin(binding.product, capability, binding.from_edition_sha256,
                               binding.to_edition_sha256)
        cru_id = origin.cru_id
        claims = prior[capability] if change.kind == "retired" else current[capability]
        try:
            body = encode(_candidate_fields(
                origin, cru_id, change, matching[0], claims, pair.input_sha256, published_at, new_until,
            ))
        except _Hold as exc:
            held.append(HeldChange(capability, str(exc)))
        except (ValueError, TypeError, DecimalException, OverflowError):
            held.append(HeldChange(capability, "cru-candidate-invalid"))
        else:
            if origins_by_id.setdefault(cru_id, origin) != origin:
                return CandidateBatch(held=(HeldChange(None, "cru-id-collision"),))
            candidates.append(ReleaseCandidate(origin, cru_id, body, sha(body)))

    return CandidateBatch(tuple(candidates), tuple(held))


@dataclass(frozen=True, slots=True)
class Held:
    """Private producer diagnostic for a candidate held by schema or gate rules."""

    capability_id: str
    reason: str
    smells: tuple[Smell, ...] = ()


@dataclass(frozen=True, slots=True)
class ReleaseUnitBatch:
    """Public accepted canonical bytes alongside private quarantined diagnostics."""

    accepted: tuple[bytes, ...] = ()
    held: tuple[Held, ...] = ()


def qualify_release_candidate(
    candidate: Candidate, *, policy: ReleaseObservationPolicy | None = None
) -> bytes | Held:
    """Validate against the mounted CRU schema and enforce all release smells before encoding bytes."""
    wire = candidate.wire
    capability_id = wire.get("capability_id", "")
    selection = candidate.context.system.domain_selection
    if RELEASE_KIND not in selection.schemas:
        return Held(capability_id, "mounted-release-schema-missing")

    try:
        selection.validate_record({"kind": RELEASE_KIND, "content": wire})
    except ValueError:
        return Held(capability_id, "mounted-release-schema-rejected")

    smells = capability_release_smells(candidate, policy=policy)
    if smells:
        return Held(capability_id, "release-smells", smells)
    return encode(wire)


def derive_release_units(
    source: VerifiedPair | Sequence[Candidate],
    gate_contexts: Mapping[str, GateContext] | Callable[[ReleaseCandidate, dict], GateContext] | None = None,
    *,
    policy: ReleaseObservationPolicy | None = None,
) -> ReleaseUnitBatch:
    """Only public domain producer: enforces mounted schema and release smells before exporting bytes.

    Accepts either a `VerifiedPair` (with `gate_contexts` mapping `capability_id -> GateContext`
    or a resolver callable) or an explicit sequence of `Candidate` rows. Held rows never appear
    in `accepted` bytes.
    """
    accepted: list[bytes] = []
    held: list[Held] = []

    if isinstance(source, Sequence):
        candidates = source
    else:
        batch = derive_release_candidates(source)
        for item in batch.held:
            held.append(Held(item.capability_id or "", item.code))
        candidates = []
        for cand in batch.candidates:
            wire = json.loads(cand.body.decode("utf-8"))
            cap_id = cand.origin.capability_id
            ctx: GateContext | None = None
            if callable(gate_contexts):
                ctx = gate_contexts(cand, wire)
            elif isinstance(gate_contexts, Mapping):
                ctx = gate_contexts.get(cap_id)
            if ctx is None:
                held.append(Held(cap_id, "missing-gate-context"))
                continue
            candidates.append(Candidate(wire, ctx))

    for candidate in candidates:
        outcome = qualify_release_candidate(candidate, policy=policy)
        if isinstance(outcome, Held):
            held.append(outcome)
        else:
            accepted.append(outcome)

    return ReleaseUnitBatch(tuple(accepted), tuple(held))
