"""Typed, edition-bound inputs for offline governance capture qualification."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PolicyCapture:
    route: str
    edition: str
    surface: str
    markup: str
    request_id: str | None = None
    receipt_id: str | None = None
    source_authorized: bool = False


@dataclass(frozen=True, slots=True)
class ReceiptFixture:
    receipt_id: str
    edition: str
    links: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class RadiusFixture:
    request_id: str
    edition: str
    if_yes: int | None
    if_no: int | None


class PolicyFixtureError(ValueError):
    """A capture or its evidence cannot be bound; not a finding about the UX."""


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip()) and value == value.strip()


def _rows(value: object, kind: type) -> None:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        raise PolicyFixtureError(f"expected a sequence of {kind.__name__}")
    if not all(isinstance(row, kind) for row in value):
        raise PolicyFixtureError(f"expected only {kind.__name__} rows")


def _reach(value: object) -> bool:
    return value is None or (type(value) is int and value >= 0)


def _receipt_valid(receipt: ReceiptFixture) -> bool:
    return (
        isinstance(receipt.links, Mapping) and bool(receipt.links)
        and all(
            _text(key) and isinstance(state, str) and state in ("verified", "pending", "broken")
            for key, state in receipt.links.items()
        )
    )


def evidence_index(
    receipts: Sequence[ReceiptFixture], radii: Sequence[RadiusFixture],
) -> tuple[dict[tuple[str, str], ReceiptFixture], dict[tuple[str, str], RadiusFixture]]:
    """Reject malformed and duplicate evidence even if a capture does not use it."""
    _rows(receipts, ReceiptFixture)
    _rows(radii, RadiusFixture)
    receipt_index = {}
    for receipt in receipts:
        key = (receipt.receipt_id, receipt.edition)
        if not all(map(_text, key)) or not _receipt_valid(receipt) or key in receipt_index:
            raise PolicyFixtureError("invalid or duplicate receipt fixture")
        receipt_index[key] = receipt
    radius_index = {}
    for radius in radii:
        key = (radius.request_id, radius.edition)
        if (not all(map(_text, key)) or not _reach(radius.if_yes) or not _reach(radius.if_no)
                or key in radius_index):
            raise PolicyFixtureError("invalid or duplicate radius fixture")
        radius_index[key] = radius
    return receipt_index, radius_index


def validate_captures(captures: Sequence[PolicyCapture]) -> None:
    _rows(captures, PolicyCapture)
    if not captures:
        raise PolicyFixtureError("at least one capture is required")
    for capture in captures:
        if not (_text(capture.route) and capture.route.startswith("/") and _text(capture.edition)
                and isinstance(capture.markup, str) and capture.markup.strip()):
            raise PolicyFixtureError("capture requires route, edition and markup")
        if capture.surface not in ("default", "fence-open", "receipt-open", "source-open"):
            raise PolicyFixtureError("unknown capture surface")
        if type(capture.source_authorized) is not bool:
            raise PolicyFixtureError("Source authorization must be explicit and boolean")
        for ident in (capture.request_id, capture.receipt_id):
            if ident is not None and not _text(ident):
                raise PolicyFixtureError("invalid focused evidence ID")
        if capture.surface == "fence-open" and capture.request_id is None:
            raise PolicyFixtureError("fence-open requires a focused request")
        if capture.surface == "receipt-open" and capture.receipt_id is None:
            raise PolicyFixtureError("receipt-open requires a focused receipt")
