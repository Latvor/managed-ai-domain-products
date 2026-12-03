"""Project source-bound product proof through the mounted Products schema."""

import re
from datetime import datetime, timezone
from hashlib import sha256

from managed_ai_information.core.storage import MAX_BYTES, strict_json_loads
from managed_ai_information.store.protocol.edition_pins import native_record

PROOF_KIND = "products-proof-projection"
FAMILIES = frozenset({"forecast", "receipt", "undo", "promotion", "export"})
PROOF_FIELDS = (
    "verdict", "actor", "occurred_at", "summary_for_people", "consequence",
    "scope", "approvals",
)
CLOSED_FORECAST_STATES = frozenset({"closed", "settled", "confirmed_by_commit"})
LEGACY_RECEIPT_TIMES = ("checked_at", "observed_at", "measured_at", "verified_at")

# The proof copy glossary supplies the word, jargon, fingerprint and grade limits.
JARGON = (
    "sha", "sha256", "sha-256", "hash", "digest", "cas", "ledger", "revision",
    "lifecycle", "lifecycle_state", "falsifier", "falsified", "epistemic",
    "posture", "edition", "edition_ref", "basis", "provenance", "namespace",
    "record id", "graph-prediction", "two-hop", "lint", "principal", "cedar", "json",
)
JARGON_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_-])(?:" + "|".join(map(re.escape, JARGON)) + r")(?![A-Za-z0-9_-])",
    re.IGNORECASE,
)
WORD_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9'’:.-]*[A-Za-z0-9]|[A-Za-z0-9]")


def _syllables(word: str) -> int:
    letters = re.sub(r"[^a-z]", "", word.lower())
    if not letters:
        return int(any(ch.isdigit() for ch in word))
    if len(letters) <= 3:
        return 1
    stem = re.sub(r"(?:[^laeiouy]es|ed|[^laeiouy]e)$", "", letters).removeprefix("y")
    return max(1, len(re.findall(r"[aeiouy]{1,2}", stem)))


def validate_summary(text: str) -> None:
    """Check the Products plain-language summary contract."""
    if not isinstance(text, str):
        raise ValueError("summary_for_people must be text")
    words = WORD_PATTERN.findall(text)
    if (
        not words or len(words) > 35 or len(text.splitlines()) != 1
        or text[-1] not in ".!?" or re.search(r"[.!?;]\s+\S", text)
        or JARGON_PATTERN.search(text) or re.search(r"[0-9a-fA-F]{7,}", text)
    ):
        raise ValueError("summary_for_people must be one plain-language sentence of up to 35 words")
    grade = round(0.39 * len(words) + 11.8 * sum(map(_syllables, words)) / len(words) - 15.59, 2)
    if grade > 8.0:
        raise ValueError("summary_for_people exceeds reading grade 8")


def _utc(value: str) -> str:
    if not isinstance(value, str) or re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})",
        value,
    ) is None:
        raise ValueError("occurred_at requires an ISO 8601 timestamp with a UTC offset")
    try:
        timestamp = datetime.fromisoformat(value).astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise ValueError("occurred_at is outside the supported calendar") from exc
    return timestamp.isoformat().replace("+00:00", "Z")


def _legacy_time(payload: dict, family: str) -> str | None:
    keys = ("occurred_at", *LEGACY_RECEIPT_TIMES) if family == "receipt" else ("occurred_at",)
    times = set()
    for key in keys:
        value = payload.get(key)
        if value is not None:
            try:
                times.add(_utc(value))
            except ValueError:
                return None
    return times.pop() if len(times) == 1 else None


def _closed_forecast(payload: dict) -> bool:
    return any(
        isinstance(payload.get(key), str) and payload[key] in CLOSED_FORECAST_STATES
        for key in ("state", "status", "lifecycle_state")
    )


def project_proof(system, family: str, source: dict, source_bytes: bytes, *, writing: bool = False) -> dict:
    """Return the mounted projection and writer warnings without persisting either."""
    if not isinstance(family, str) or family not in FAMILIES:
        raise ValueError("unknown proof family")
    if PROOF_KIND not in system.domain_selection.schemas:
        raise ValueError("mount the Products proof schema before projecting proof")
    if not isinstance(source_bytes, bytes) or len(source_bytes) > MAX_BYTES:
        raise ValueError("proof input requires bounded original JSON bytes")
    if not isinstance(source, dict) or set(source) != {"namespace", "record_id", "edition", "sha256"}:
        raise ValueError("proof input requires an exact source pin")
    fingerprint = sha256(source_bytes).hexdigest()
    if source["sha256"] != fingerprint:
        raise ValueError("proof input bytes differ from the pinned source")

    payload = strict_json_loads(source_bytes, "proof source", require_object=True)
    if payload.get("format") == "g60-agent-system/0.1":
        record = native_record(source_bytes)
        if (source["record_id"], source["edition"]) != (record["id"], str(record["revision"])):
            raise ValueError("proof source identity differs from the pinned native edition")
        payload = record["content"]
        if not isinstance(payload, dict):
            raise ValueError("proof source content must be an object")

    closed = family == "forecast" and _closed_forecast(payload)
    if "proof" in payload:
        proof = payload["proof"]
        if not isinstance(proof, dict) or set(proof).difference((*PROOF_FIELDS, "previous_fingerprint")):
            raise ValueError("source proof fields must use the Products contract")
        fields = {key: proof.get(key) for key in PROOF_FIELDS}
        if fields["occurred_at"] is not None:
            fields["occurred_at"] = _utc(fields["occurred_at"])
        previous = proof.get("previous_fingerprint")
    else:
        fields = dict.fromkeys(PROOF_FIELDS)
        fields["occurred_at"] = _legacy_time(payload, family)
        match = payload.get("matched_prediction")
        if closed and type(match) is bool:
            fields["verdict"] = "held" if match else "did-not-hold"
        previous = None

    projection = {
        "family": family,
        "source": dict(source),
        **fields,
        "fingerprint": {"algorithm": "sha256", "value": fingerprint, "previous": previous},
    }
    system.domain_selection.validate_record({"kind": PROOF_KIND, "content": projection})
    if fields["summary_for_people"] is not None:
        validate_summary(fields["summary_for_people"])
    if (scope := fields["scope"]) is not None:
        remaining = scope["remaining"]
        if len(remaining) != len(set(remaining)) or scope["total"] != scope["done"] + len(remaining):
            raise ValueError("proof scope must account for every remaining target")

    warnings = []
    if writing and closed and fields["verdict"] in (None, "pending"):
        warnings.append("closed-forecast-without-verdict")
    if writing and family == "receipt" and fields["actor"] is None:
        warnings.append("receipt-without-actor")
    return {"projection": projection, "warnings": tuple(warnings)}
