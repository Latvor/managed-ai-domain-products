"""Qualify resolved release candidates before the producer encodes public bytes.

Leaf gate module referencing only input types, pure readers, and stable `Smell` values.
Enforces the eight release-unit smell codes (`AC-CRU-GATE-01..08`) plus stable ordering
and deduplication (`AC-CRU-GATE-MULTI`), including `DIV-CRU-GATE-03-attributed-code`
(attributed claims without a verified attribution pin or with `push=True` emit
`cru-planned-claim`).
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from hashlib import sha256
import re
from unicodedata import normalize

from managed_ai_information.store.domain_api import native_record, strict_json_loads
from products_capture_fidelity import capture_fidelity_smells, read_manifest
from products_identity import identity_projection, served_claim_drift
from products_page_reading import Smell, ordered
from products_proof import project_proof

__all__ = (
    "Candidate",
    "FrameEndpoint",
    "GateContext",
    "PinnedBody",
    "capability_release_smells",
)

_WORD = re.compile(r"[^\W_]+(?:[-'’][^\W_]+)*")
_SENTENCE = re.compile(r"[.!?。！？…]")
_HYPE = re.compile(
    r"(?<!\w)(?:huge|massive|major|game[-‐‑ ]changing|revolutionary|powerful|seamless|magic)(?!\w)"
)
_NUMERIC_STR = re.compile(r"^-?(0|[1-9][0-9]*)(\.[0-9]{1,6})?$")
_PIN_FIELDS = {"namespace", "record_id", "edition", "sha256"}
_FRAME_SIDES = ("before_frame", "after_frame")


@dataclass(frozen=True)
class PinnedBody:
    pin: dict
    raw: bytes


@dataclass(frozen=True)
class FrameEndpoint:
    frame_sha256: str
    frame_bytes: bytes
    edition_sha256: str
    commit: str
    attachment: PinnedBody | None = None
    capture_id: str = ""
    manifest: PinnedBody | None = None


@dataclass(frozen=True)
class GateContext:
    """Inputs supplied by the verified pair and its authorized custody adapter.

    Evidence bodies and independent observations must originate from the configured
    custodian. This context is transient and is never included in a CRU.
    """

    system: object
    previous: object
    current: object
    claim_id: str
    approved_copy: str
    outcome_verb: str
    served: dict
    promotion: PinnedBody | None
    attribution: PinnedBody | None
    measures: tuple[PinnedBody, ...]
    measurement_window: str
    topology: frozenset[str]
    allowed_actions: frozenset[tuple[str, str, str, str]]
    frames: tuple[FrameEndpoint, ...]
    example_frames: frozenset[tuple[str, str]]
    provenance: object
    capture_context: object
    read_scene_bytes: object
    oracle: object


@dataclass(frozen=True)
class Candidate:
    wire: dict
    context: GateContext


def _scope(context: GateContext, wire: dict) -> dict:
    return {
        "product": context.current.pin.product_id,
        "capability_id": wire["capability_id"],
        "from_edition_sha256": context.previous.pin.sha256,
        "to_edition_sha256": context.current.pin.sha256,
    }


def _payload(body: PinnedBody | None) -> dict:
    if body is None or set(body.pin) != _PIN_FIELDS or not isinstance(body.raw, bytes):
        raise ValueError("missing pinned body")
    if any(not isinstance(value, str) or not value for value in body.pin.values()):
        raise ValueError("invalid pin fields")
    if sha256(body.raw).hexdigest() != body.pin["sha256"]:
        raise ValueError("pinned body digest differs")
    value = strict_json_loads(body.raw, "release evidence", require_object=True)
    if value.get("format") == "g60-agent-system/0.1":
        record = native_record(body.raw)
        if (record["id"], str(record["revision"])) != (body.pin["record_id"], body.pin["edition"]):
            raise ValueError("pinned record identity differs")
        return record["content"]
    return value


def _proof(wire: dict, context: GateContext, scope: dict) -> bool:
    body = context.promotion
    try:
        source = _payload(body)
        promotion = source.get("capability_release")
        if (
            source.get("family") != "promotion"
            or source.get("status") != "promoted"
            or promotion != {**scope, "change": wire["change"], "claim_id": context.claim_id}
            or body.pin not in wire.get("evidence", ())
        ):
            return False
        proof = project_proof(context.system, "promotion", body.pin, body.raw)["projection"]
        return proof["verdict"] == "held" and proof["occurred_at"] == wire["published_at"]
    except (LookupError, TypeError, ValueError, OSError):
        return False


def _attribution(wire: dict, context: GateContext, scope: dict) -> bool:
    try:
        pinned = context.attribution
        source = _payload(pinned)
        name = wire.get("attribution")
        return (
            isinstance(name, str)
            and bool(name.strip())
            and pinned.pin in wire.get("evidence", ())
            and source.get("format") == "capability-attribution/1"
            and source.get("scope") == scope
            and source.get("source_name") == name
            and source.get("claim_id") == context.claim_id
            and wire.get("push") is False
        )
    except (LookupError, TypeError, ValueError, OSError):
        return False


def _frame_sha(side_value: object) -> str | None:
    if isinstance(side_value, dict):
        sha_val = side_value.get("frame_sha256")
        return sha_val if isinstance(sha_val, str) else None
    return side_value if isinstance(side_value, str) else None


def _frames(wire: dict, context: GateContext, scope: dict) -> bool:
    frame = wire.get("before_after") or {}
    if len(context.frames) != 2 or frame.get("kind") not in {"measured", "specimen"}:
        return False
    for side, endpoint in zip(_FRAME_SIDES, context.frames):
        edition = scope["from_edition_sha256" if side == "before_frame" else "to_edition_sha256"]
        side_val = frame.get(side)
        expected_sha = _frame_sha(side_val)
        if (
            expected_sha != endpoint.frame_sha256
            or endpoint.edition_sha256 != edition
            or not isinstance(endpoint.frame_bytes, bytes)
            or sha256(endpoint.frame_bytes).hexdigest() != endpoint.frame_sha256
        ):
            return False
        try:
            attestation = _payload(endpoint.attachment)
        except (LookupError, TypeError, ValueError, OSError):
            return False
        if attestation != {
            "format": "capability-release-frame/1",
            "scope": scope,
            "side": side,
            "kind": frame["kind"],
            "edition_sha256": edition,
            "commit": endpoint.commit,
            "frame_sha256": endpoint.frame_sha256,
            "capture_id": endpoint.capture_id,
            "manifest_pin": endpoint.manifest.pin if endpoint.manifest is not None else None,
        }:
            return False
        if frame["kind"] == "specimen":
            # Mounted capability-release-unit/1 uses FrameRef objects without a 'label' key;
            # flat-string DTOs carry explicit label='Specimen'.
            if not isinstance(side_val, dict) and frame.get("label") != "Specimen":
                return False
            if "label" in frame and frame.get("label") != "Specimen":
                return False
            if (edition, endpoint.frame_sha256) not in context.example_frames:
                return False
            continue

        try:
            if endpoint.commit != context.provenance(edition):
                return False
            _payload(endpoint.manifest)
            manifest = read_manifest(endpoint.manifest.raw)
            capture = manifest.capture(endpoint.capture_id)
            if (
                manifest.product_id != scope["product"]
                or manifest.edition_commit != endpoint.commit
                or capture is None
                or capture.commit != endpoint.commit
                or capture.scene_sha256 != endpoint.frame_sha256
            ):
                return False
            if capture_fidelity_smells(
                endpoint.manifest.raw,
                context.read_scene_bytes,
                context.oracle,
                context=context.capture_context,
                served_commit=endpoint.commit,
            ):
                return False
        except (LookupError, TypeError, ValueError, OSError):
            return False
    return True


def _chip_numeric_fraction(raw_value: object) -> Fraction | None:
    if isinstance(raw_value, bool):
        return None
    if isinstance(raw_value, int):
        return Fraction(raw_value)
    if isinstance(raw_value, float):
        return Fraction(str(raw_value))
    if isinstance(raw_value, str) and _NUMERIC_STR.fullmatch(raw_value):
        return Fraction(raw_value)
    return None


def _measured(chip: dict, context: GateContext, scope: dict) -> bool:
    matches = [body for body in context.measures if body.pin == chip.get("measure_pin")]
    if len(matches) != 1:
        return False
    try:
        measure = _payload(matches[0])
        if (
            measure.get("format") != "capability-release-measure/1"
            or measure.get("scope") != scope
            or not isinstance(measure.get("window"), str)
            or not measure["window"].strip()
            or not isinstance(measure.get("unit"), str)
            or not measure["unit"].strip()
            or measure["window"] != context.measurement_window
            or measure["unit"] != chip.get("unit")
            or chip.get("window", context.measurement_window) != context.measurement_window
        ):
            return False
        numerator, denominator = measure.get("numerator"), measure.get("denominator")
        if type(numerator) is not int or numerator < 0:
            return False
        if denominator is not None and (type(denominator) is not int or denominator < 1):
            return False
        chip_frac = _chip_numeric_fraction(chip.get("value"))
        if chip_frac is None:
            return False
        expected_frac = Fraction(numerator) if denominator is None else Fraction(numerator, denominator)
        display = str(numerator) if denominator is None else f"{numerator}/{denominator}"
        label = f"{display} {measure['unit']}"
        if "window" in chip:
            label += f" ({measure['window']})"
        return (
            chip_frac == expected_frac
            and chip.get("numerator", numerator) == numerator
            and chip.get("denominator", denominator) == denominator
            and chip.get("label") == label
        )
    except (LookupError, TypeError, ValueError, OverflowError, OSError):
        return False


def _short_copy(value: object, context: GateContext) -> bool:
    if not isinstance(value, str) or value != context.approved_copy or value.splitlines() != [value]:
        return False
    words = [word.casefold() for word in _WORD.findall(normalize("NFC", value))]
    sentence = value.strip()
    if sentence and _SENTENCE.fullmatch(sentence[-1]):
        sentence = sentence[:-1]
    if not 1 <= len(words) <= 14 or _SENTENCE.search(sentence):
        return False
    verb = context.outcome_verb.casefold()
    return (
        words[:4] == ["you", "can", "now", verb]
        or words[:3] == ["you", "now", verb]
        or words[0] == verb
    )


def _safe_try(wire: dict, allowed: frozenset[tuple[str, str, str, str]]) -> bool:
    action, change = wire.get("try_it"), wire.get("change")
    if change == "retired":
        return action is None and wire.get("push") is False
    if action is None:
        return change not in {"introduced", "expanded"}
    intent = action.get("intent") or {}
    action_class = action.get("action_class")
    key = (intent.get("kind"), action_class, action.get("requires_capability"), intent.get("target"))
    return (
        action_class in {"read", "staged-proposal"}
        and all(isinstance(part, str) and part.strip() for part in key)
        and key in allowed
    )


def _served(wire: dict, context: GateContext) -> bool:
    projection = identity_projection(context.current)
    claim, route = context.claim_id, wire.get("route")
    if route not in projection["routes"] or projection["claim_registry"].get(claim, {}).get("path") != route:
        return False
    selected = [route, claim]
    drift = served_claim_drift(projection, context.served)
    return route not in drift["unobserved_routes"] and all(
        selected not in drift[key] for key in ("changed", "unserved", "unregistered")
    )


def capability_release_smells(cru: Candidate) -> tuple[Smell, ...]:
    """Return one stable diagnostic for each failed policy rule."""
    wire, context = cru.wire, cru.context
    scope = _scope(context, wire)
    route = wire.get("route", "")
    modality = wire.get("modality")
    chips = wire.get("chips", ())
    anchor = wire.get("canvas_anchor") or {}
    outcome = wire.get("outcome_sentence", "")
    claim = next((c for c in context.current.claims if c.claim_id == context.claim_id), None)

    # DIV-CRU-GATE-03-attributed-code: attributed without verified pin or with push=True -> cru-planned-claim
    attributed_invalid = modality == "attributed" and not _attribution(wire, context, scope)
    planned_or_invalid_attribution = (
        modality == "planned"
        or (claim is not None and claim.modality == "planned")
        or attributed_invalid
    )

    proof_ok = (
        wire.get("product") == scope["product"] == context.previous.pin.product_id
        and _proof(wire, context, scope)
        and _frames(wire, context, scope)
        and claim is not None
        and claim.modality == modality
        and modality in {"demonstrated", "planned", "attributed"}
    )
    copy = (outcome, *(chip.get("label", "") for chip in chips))
    failures = (
        (
            "cru-planned-claim",
            planned_or_invalid_attribution,
            "selected claim is planned or lacks verified non-push attribution",
        ),
        (
            "cru-unproven",
            not proof_ok,
            "release proof, claim modality binding or frames differ from verified evidence",
        ),
        (
            "cru-unanchored",
            anchor.get("station") != "whats-changed"
            or context.topology.isdisjoint(anchor.get("neighborhood_ids", ())),
            "no verified neighborhood at the station",
        ),
        (
            "cru-no-try",
            not _safe_try(wire, context.allowed_actions),
            "release action is unavailable or outside the approved scope",
        ),
        (
            "cru-text-wall",
            not _short_copy(outcome, context),
            "outcome must match approved action copy in one sentence of at most 14 words",
        ),
        (
            "cru-hype",
            any(
                isinstance(text, str) and ("!" in text or "！" in text or _HYPE.search(text.casefold()))
                for text in copy
            ),
            "promotional wording appears in the outcome or a chip",
        ),
        (
            "cru-route-mismatch",
            not _served(wire, context),
            "the current route did not serve the selected approved claim",
        ),
        (
            "cru-unmeasured-number",
            any(
                (chip.get("value") is not None or any(char.isnumeric() for char in chip.get("label", "")))
                and not _measured(chip, context, scope)
                for chip in chips
            ),
            "a numeric chip differs from its pinned scoped measure",
        ),
    )
    return ordered(Smell(code, route, detail) for code, triggered, detail in failures if triggered)
