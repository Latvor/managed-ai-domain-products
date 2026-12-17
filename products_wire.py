"""Readers for the wire values of typed Products records, with the standard library alone.

Tenant context discovery reads typed records whose fields arrive as plain JSON values. These three
readers are written here from the behaviour Products documents and tests, so discovery runs
without any sibling package. Where a sibling package offers a reader for the same job, the tests
that have it available compare it with these readers value for value and message for message.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from typing import Any

Invalid = Callable[[str], BaseException]


def mapping_text(content: Mapping, key: str, *, optional: bool = False, invalid: Invalid = ValueError) -> str | None:
    """The stripped text under `key`. A missing or null value is None when `optional`, else invalid."""
    value = content.get(key) if isinstance(content, Mapping) else None
    if value is None and optional:
        return None
    if not isinstance(value, str) or not value.strip():
        raise invalid(f"{key} must be non-empty text")
    return value.strip()


def mapping_text_list(content: Mapping, key: str, *, invalid: Invalid = ValueError) -> tuple[str, ...]:
    """The stripped texts under `key`, in order and with repeats kept. A missing key is an empty list."""
    if not isinstance(content, Mapping) or key not in content:
        return ()
    value = content[key]
    if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
        raise invalid(f"{key} must be a list of non-empty text")
    return tuple(item.strip() for item in value)


def decode_domain_record(record: Mapping, kinds: Collection[str]) -> Mapping[str, Any] | None:
    """The typed record of one of `kinds` that `record` is or carries; else None.

    A record whose own kind is listed is returned as it is. A coordination `cw-decision` carries the
    typed record in its `provenance.domain_record`; that record is returned with the decision's id.
    Anything malformed, including a null or scalar decision body, yields None.
    """
    if not isinstance(record, Mapping):
        return None
    if record.get("kind") in kinds:
        return record
    if record.get("kind") != "cw-decision":
        return None
    body = record.get("content")
    provenance = body.get("provenance") if isinstance(body, Mapping) else None
    typed = provenance.get("domain_record") if isinstance(provenance, Mapping) else None
    if not isinstance(typed, Mapping) or typed.get("kind") not in kinds:
        return None
    return {**typed, "id": record.get("id")}
