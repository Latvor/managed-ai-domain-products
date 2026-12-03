"""Pure values and wire fields shared across delivery qualification."""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from math import isfinite

_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})")
_COUNT_COPY = re.compile(r"(?<![\w./+-])(\d{1,9})\s*(?:/|[- ]of[- ])\s*(\d{1,9})(?![\w./])", re.I)
_LEFT = re.compile(r"\d\s*(?:checks?\s+)?(?:left|remaining)\b|\b(?:left|remaining)\s*:", re.I)
_PIN_FIELDS = {"namespace", "record_id", "edition", "sha256"}
_SHA256 = re.compile(r"[0-9a-f]{64}")
_EDITION = re.compile(r"[1-9][0-9]*")


def text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def word(value: object, choices: tuple[str, ...]) -> bool:
    return isinstance(value, str) and value in choices


def number(value: object) -> bool:
    return (type(value) is int and abs(value).bit_length() < 1024) or (
        type(value) is float and isfinite(value)
    )


def timestamp(value: object) -> datetime | None:
    if not isinstance(value, str) or _TIMESTAMP.fullmatch(value) is None:
        return None
    try:
        return datetime.fromisoformat(value).astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def window(value: object) -> tuple[datetime, datetime] | None:
    if not isinstance(value, Mapping) or set(value) != {"start", "end"}:
        return None
    start, end = timestamp(value["start"]), timestamp(value["end"])
    return (start, end) if start is not None and end is not None and start < end else None


def counts(passed: object, total: object) -> bool:
    return type(passed) is int and type(total) is int and 0 <= passed <= total and total > 0


def prints_counts(copy: str, passed: int, total: int, *, allow_remaining: bool = False) -> bool:
    matches = list(_COUNT_COPY.finditer(copy))
    if not matches:
        return False
    for match in matches:
        remaining = allow_remaining and _LEFT.search(copy[match.start(2):])
        if (int(match[1]), int(match[2])) != (total - passed if remaining else passed, total):
            return False
    return True


def canonical_bytes(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def source_pin(value: object) -> dict[str, str] | None:
    if not isinstance(value, Mapping) or set(value) != _PIN_FIELDS:
        return None
    namespace, record, edition, digest = (value[k] for k in ("namespace", "record_id", "edition", "sha256"))
    if not all(map(text, (namespace, record, digest))) or not _SHA256.fullmatch(digest):
        return None
    if type(edition) is int and 0 < edition and edition.bit_length() < 1024:
        edition = str(edition)
    if not isinstance(edition, str) or not _EDITION.fullmatch(edition):
        return None
    return dict(value, edition=edition)


@dataclass(frozen=True, slots=True)
class DeliveryProof:
    """Trusted publication scope, mounted Products schema, and a closed digest-to-bytes set."""

    system: object
    workspace: str
    publication: str
    receipts: Mapping[str, bytes]

    def __post_init__(self) -> None:
        if not text(self.workspace) or not text(self.publication):
            raise ValueError("delivery proof requires workspace and publication identities")


@dataclass(frozen=True, slots=True)
class DeliveryPublication:
    """Read-only event projection addressed by the exact qualified capture and workspace scope."""

    workspace: str
    publication: str
    capture_sha256: str
    event_bytes: tuple[bytes, ...]

    def events(self) -> tuple[dict, ...]:
        return tuple(json.loads(raw) for raw in self.event_bytes)

    def read(self, workspace: str, publication: str, capture_sha256: str, event_key: str) -> dict | None:
        if (workspace, publication, capture_sha256) != (self.workspace, self.publication, self.capture_sha256):
            return None
        return next((event for event in self.events() if event["event_key"] == event_key), None)


def delivery_publication(
    proof: DeliveryProof, capture: bytes, events: tuple[bytes, ...],
) -> DeliveryPublication:
    digest = sha256(capture).hexdigest()
    projected = tuple(
        canonical_bytes({
            "format": "qualified-delivery-event/1", **json.loads(raw), "capture_sha256": digest,
        })
        for raw in events
    )
    return DeliveryPublication(proof.workspace, proof.publication, digest, projected)
