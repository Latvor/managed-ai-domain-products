"""Pure per-pulse qualification for captured delivery wins and anticipation."""

import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Protocol

from products_claim_wording import KINDS, OBSERVED_CUES, PEAK_CUES, PROMISE_CUES, PROJECTION_CUES, TIMER
from products_delivery_evidence import (
    BoundEvidence, bound_evidence, event_binding, pending_verification_matches, verified_moment,
)
from products_delivery_fields import DeliveryProof, canonical_bytes, prints_counts, source_pin, text, window, word
from products_delivery_measure import checks_reason, magnitude_findings, measure_reason
from products_delivery_moment import moment_findings, moment_shape
from products_page_reading import Smell, ordered
from products_proof import validate_summary

FORMAT = "delivery-win/1"
DELIVERED = frozenset({"shipped_outcome", "rising_health_delta"})
APPROACHING = frozenset({"outer_frontier_anticipation"})
# Objective-ring states before every check holds; a held delivery receipt has already passed them.
_PRE_VERIFYING = frozenset({"dormant", "converging", "approaching", "almost-landed"})
_BASELINES = ("measured-before-after", "simulated", "counterfactual", "budget")
_RELATIVE_UNIT = re.compile(
    r"\b(?:\d+(?:\.\d+)?\s*(?:ms|s|sec(?:onds?)?|milliseconds?|µs|us|ns)\s+(?:faster|less|lower)"
    r"|(?:cut|reduced|saved)\s+(?:by\s+)?\d+(?:\.\d+)?\s*(?:ms|s|sec(?:onds?)?|milliseconds?|µs|us|ns)\b)",
    re.I,
)
_COMPLETION_COPY = re.compile(r"\b(?:shipped|(?:is|are|went)\s+live)\b", re.I)
_DETAILS = {
    "anticipation-countdown": "anticipation copy uses a countdown",
    "anticipation-scope-unbalanced": "passed and distinct remaining checks must account for the total",
    "anticipation-uncountable": "anticipation needs a balanced check count and matching displayed count",
    "anticipation-worded-as-observed": "anticipation copy describes a result as observed",
    "moment-capability-bursts": "a capability release can reveal a static card",
    "moment-copy-premature": "status copy announces completion or uses urgency before landing",
    "moment-landed-unverified": "landing needs a matching timed verification receipt and a complete displayed count",
    "moment-malformed": "moment origin, state, entry and status copy must agree",
    "moment-verification-malformed": "verification metadata or its supplied receipt does not match this event",
    "moment-verify-uncountable": "verifying status needs the matching sub-check count or one named final check",
    "win-anchor-missing": "anchor must resolve to a mark in the stated view",
    "win-before-missing": "relative claim needs a structured starting endpoint",
    "win-below-floor": "the measured improvement falls below the delivery floor",
    "win-claim-malformed": "claim kind, provenance and public copy must agree",
    "win-copy-malformed": "delivery requires a headline, chip and text for any other public copy",
    "win-identity-duplicate": "more than one pulse uses this event key",
    "win-identity-malformed": "delivery requires a supported format, kind and stable identity",
    "win-measure-missing": "delivery needs a usable ratio, delta or checks measure",
    "win-peak-unmarked": "peak claim needs an explicit peak qualifier",
    "win-promise": "public copy promises the reader their own result",
    "win-source-unpinned": "source pin, bytes, verdict and event binding must agree",
    "win-stat-misprinted": "displayed statistic does not match the evidence, units or sample",
    "win-summary-malformed": "summary needs one plain-language sentence of up to 35 words at grade 8 or below",
    "win-window-malformed": "the event requires a consistent, offset-aware time window",
}


class DeliveryCapture(Protocol):
    @property
    def content(self) -> Mapping: ...

    @property
    def marks(self) -> Mapping: ...


@dataclass(frozen=True, slots=True)
class PulseQualification:
    """A pulse's evidence, guide disposition, and immutable projected facts, when qualified."""

    kind: str
    path: str
    event_key: str | None
    smells: tuple[Smell, ...]
    disposition: str = "historical"
    event_bytes: bytes | None = None

    @property
    def backs_guide(self) -> bool:
        return self.disposition in ("delivered", "anticipation")


def _anchor(marks: Mapping, anchor: object) -> bool:
    return (
        isinstance(anchor, Mapping) and set(anchor) == {"view", "mark_id"}
        and word(anchor["view"], ("info", "task")) and text(anchor["mark_id"])
        and anchor["mark_id"] in marks.get(anchor["view"], {})
    )


def _copy(pulse: Mapping, *keys: str) -> str:
    return " ".join(pulse[key] for key in keys if text(pulse.get(key)))


def _shape_findings(pulse: Mapping, kind: str) -> list[str]:
    codes = []
    if pulse.get("format") != FORMAT or not text(pulse.get("id")):
        codes.append("win-identity-malformed")
    if not word(pulse.get("claim_kind"), KINDS) or not word(pulse.get("baseline"), _BASELINES):
        codes.append("win-claim-malformed")
    if not all(text(pulse.get(key)) for key in ("headline", "chip")) or any(
        key in pulse and not isinstance(pulse[key], str) for key in ("badge", "line", "receipt", "action", "modality")
    ):
        codes.append("win-copy-malformed")
    try:
        validate_summary(pulse.get("summary_for_people"))
    except ValueError:
        codes.append("win-summary-malformed")
    if "capability_id" in pulse and not text(pulse["capability_id"]):
        codes.append("win-identity-malformed")
    if kind in APPROACHING and pulse.get("claim_kind") != "projection":
        codes.append("win-claim-malformed")
    return codes


def _anticipation_findings(pulse: Mapping, measure: object, claim: str, public: str) -> list[str]:
    codes = []
    checks = measure if isinstance(measure, Mapping) and measure.get("kind") == "checks" else None
    if checks is None and "format" not in pulse and isinstance(pulse.get("checks"), Mapping):
        checks = pulse["checks"]
    if checks is None or (reason := checks_reason(checks)) == "win-measure-missing":
        codes.append("anticipation-uncountable")
    elif reason is not None:
        codes.append(reason)
    elif not prints_counts(claim, checks["passed"], checks["total"], allow_remaining=True):
        codes.append("anticipation-uncountable")
    if pulse.get("modality") == "observed" or OBSERVED_CUES.search(public) or _COMPLETION_COPY.search(public):
        codes.append("anticipation-worded-as-observed")
    if TIMER.search(claim):
        codes.append("anticipation-countdown")
    return codes


def _claim_findings(pulse: Mapping, enriched: bool, kind: str, measure: object) -> tuple[list[str], float, str]:
    claim = _copy(pulse, "chip", "headline")
    public = _copy(pulse, "badge", "headline", "line", "chip", "summary_for_people")
    codes = ["win-promise"] if PROMISE_CUES.search(public) else []
    if kind in APPROACHING:
        return codes + _anticipation_findings(pulse, measure, claim, public), 1.0, "C"
    reason = measure_reason(measure)
    if reason == "win-measure-missing" and measure is None and not enriched and _RELATIVE_UNIT.search(claim):
        reason = "win-before-missing"
    if reason is not None:
        return codes + [reason], 1.0, "C"
    findings, weight, tier = magnitude_findings(measure, claim, public, pulse.get("baseline"))
    codes.extend(findings)
    if enriched and pulse.get("claim_kind") == "peak" and not PEAK_CUES.search(claim):
        codes.append("win-peak-unmarked")
    if pulse.get("claim_kind") == "projection" and (
        pulse.get("modality") == "observed" or OBSERVED_CUES.search(public) or not PROJECTION_CUES.search(public)
    ):
        codes.append("win-claim-malformed")
    return codes, weight, tier


def _source_kind(pulse: Mapping, kind: str, moment: Mapping) -> str:
    if moment.get("origin") == "cru":
        return "cru"
    if kind in APPROACHING or pulse.get("claim_kind") == "projection":
        return "forecast"
    return "receipt"


def _event_window(pulse: Mapping) -> tuple[object, bool]:
    measure = pulse.get("measure")
    if isinstance(measure, Mapping) and measure.get("kind") == "ratio":
        timed = measure.get("window")
        return timed, "window" not in pulse or window(pulse["window"]) == window(timed)
    if "window" in pulse:
        timed = pulse["window"]
        return timed, window(timed) is not None
    return None, True


def _checks(measure: object) -> Mapping | None:
    valid = isinstance(measure, Mapping) and measure.get("kind") == "checks" and checks_reason(measure) is None
    return measure if valid else None


def _has_verdict(evidence: BoundEvidence | None, family: str, measure: object) -> bool:
    if evidence is None or evidence.verdict != ("pending" if family == "forecast" else "held"):
        return False
    if family == "export" or not (isinstance(measure, Mapping) and measure.get("kind") == "checks"):
        return True
    checks = _checks(measure)
    if checks is None:
        # A forecast's anticipation finding already names the measure.
        return family == "forecast"
    if family == "forecast" and evidence.scope is None:
        return True
    # The issuer's scope must count exactly what the bound measure prints.
    return evidence.scope == {"done": checks["passed"], "total": checks["total"], "remaining": checks["remaining"]}


def _smells(codes: list[str], path: str) -> tuple[Smell, ...]:
    return ordered(Smell(code, path, _DETAILS[code]) for code in codes)


def _disposition(
    codes: set[str], pulse: Mapping, source_kind: str, moment: Mapping, kind: str,
) -> str:
    if codes == {"win-below-floor"}:
        return "digest-only"
    if codes:
        return "historical"
    if source_kind == "cru":
        return "reveal"
    if pulse["baseline"] == "budget" or moment.get("state") in ("digest-only", "ineligible", "slipped"):
        return "digest-only"
    if source_kind == "forecast":
        return "anticipation" if kind in APPROACHING else "digest-only"
    if moment and moment["state"] not in ("landed", "settled"):
        return "verifying" if moment["state"] in ("verifying", "eligible") else "historical"
    return "delivered"


def _project(
    event: dict, evidence: BoundEvidence, pulse: Mapping, moment: Mapping,
    verified: dict | None, disposition: str, weight: float, tier: str,
) -> bytes:
    default_state = "approaching" if disposition == "anticipation" else "settled"
    state = "digest-only" if disposition == "digest-only" else moment.get("state", default_state)
    measured = pulse["baseline"] == "measured-before-after"
    live_claim = (
        disposition == "delivered" and measured and window(event["window"]) is not None
        and verified is not None and state == "landed" and moment.get("entry") == "burst"
    )
    return canonical_bytes({
        **event, "source": evidence.source, "occurred_at": evidence.occurred_at.isoformat(),
        "verification": verified, "disposition": disposition, "state": state,
        "status_copy": moment.get("status_copy"), "live_claim": live_claim, "confidence_weight": weight,
        "tier": tier if live_claim else "C",
    })


def qualify_pulse(
    marks: Mapping, pulse: object, proof: DeliveryProof | None = None, *, path: str = "pulse",
) -> PulseQualification:
    """Qualify one raw pulse against parsed marks and supplied proof."""
    if not isinstance(pulse, Mapping):
        return PulseQualification("", path, None, _smells(["win-identity-malformed"], path))
    kind, key = pulse.get("kind"), pulse.get("id")
    event_key = key if text(key) else None
    if not isinstance(kind, str) or kind not in DELIVERED | APPROACHING:
        codes = ["win-identity-malformed"] if "format" in pulse or not text(kind) else []
        return PulseQualification("", path, event_key, _smells(codes, path))

    enriched = "format" in pulse or "moment" in pulse
    codes = _shape_findings(pulse, kind) if enriched else []
    raw_moment = pulse.get("moment")
    moment = raw_moment if moment_shape(raw_moment) else {}
    if "moment" in pulse and not moment:
        codes.append("moment-malformed")
    claim_codes, weight, tier = _claim_findings(pulse, enriched, kind, pulse.get("measure"))
    codes.extend(claim_codes)
    anchor_ok = _anchor(marks, pulse.get("anchor"))
    if not anchor_ok:
        codes.append("win-anchor-missing")
    pin, source_kind = source_pin(pulse.get("source")), _source_kind(pulse, kind, moment)
    checks = _checks(pulse.get("measure"))
    if source_kind == "receipt" and checks is not None and checks["passed"] != checks["total"]:
        codes.append("win-measure-missing")
    timed, consistent = _event_window(pulse)
    if not consistent:
        codes.append("win-window-malformed")
    event = event_binding(pulse, proof, source_kind, timed) if proof and enriched and event_key else None
    family = "export" if source_kind == "cru" else source_kind
    evidence = bound_evidence(proof, pin, family, event) if pin is not None else None
    if not _has_verdict(evidence, family, pulse.get("measure")):
        codes.append("win-source-unpinned")
    verified = None
    if moment:
        verification = moment.get("verification")
        landed = moment["state"] in ("landed", "settled")
        if landed and isinstance(verification, Mapping):
            verified = verified_moment(pulse, verification, event, proof)
        pending = not landed and isinstance(verification, Mapping) and pending_verification_matches(verification, event, proof)
        codes.extend(moment_findings(moment, event, verified is not None, pending))
        if source_kind == "receipt" and moment["state"] in _PRE_VERIFYING:
            codes.append("moment-malformed")
    if not enriched and not codes:
        return PulseQualification(kind, path, event_key, ())
    disposition = _disposition(set(codes), pulse, source_kind, moment, kind)
    projected = None
    if event is not None and evidence is not None and disposition != "historical":
        projected = _project(event, evidence, pulse, moment, verified, disposition, weight, tier)
    return PulseQualification(kind, path, event_key, _smells(codes, path), disposition, projected)


def qualify_pulses(bundle: DeliveryCapture, proof: DeliveryProof | None = None) -> tuple[PulseQualification, ...]:
    """Evaluate every row once and refuse ambiguous event keys."""
    rows = bundle.content.get("pulses", [])
    if not isinstance(rows, list):
        return (qualify_pulse(bundle.marks, None, proof, path="pulses"),)
    results = tuple(qualify_pulse(bundle.marks, row, proof, path=f"pulses[{i}]") for i, row in enumerate(rows))
    keys = Counter(result.event_key for result in results if result.kind and result.event_key is not None)
    return tuple(
        replace(result, smells=ordered((*result.smells, *_smells(["win-identity-duplicate"], result.path))),
                disposition="historical", event_bytes=None)
        if keys[result.event_key] > 1 else result
        for result in results
    )


def delivery_win_smells(bundle: DeliveryCapture, proof: DeliveryProof | None = None) -> tuple[Smell, ...]:
    """Return ordered, path-addressed findings from the capture's delivery pulses."""
    return ordered(smell for result in qualify_pulses(bundle, proof) for smell in result.smells)
