"""Resolve a portable product identity edition against its publication head and workspace custody."""

import copy
from collections.abc import Callable
from dataclasses import dataclass

from managed_ai_information.store.domain_api import (
    digest,
    encode,
    packet_id,
    relative_path,
    sha,
    strict_json_loads,
)

EDITION_KIND = "products-identity-edition"
PUBLICATION_KIND = "products-identity-publication"
COPY_FORMAT = "products-approved-copy/1"
REASONS = frozenset({
    "changed-content", "missing-content", "noncanonical-content", "invalid-content",
    "stale-edition", "unpublished-edition", "withdrawn-edition", "product-mismatch",
    "unapproved-copy",
})

ReadMember = Callable[[str, str], bytes | None]


class IdentityContentError(ValueError):
    """The supplied identity material cannot be used; `reason` names the typed cause."""

    def __init__(self, reason: str, subject: str):
        if reason not in REASONS:
            raise ValueError(f"unknown identity rejection reason: {reason}")
        self.reason = reason
        self.subject = subject
        super().__init__(f"{reason}: {subject}")


@dataclass(frozen=True, slots=True)
class IdentityPin:
    """The consumer's pinned identity edition."""

    product_id: str
    edition: int
    sha256: str

    def __post_init__(self):
        packet_id(self.product_id)
        if type(self.edition) is not int or self.edition < 1:
            raise ValueError("identity edition must be a positive integer")
        digest(self.sha256, "identity edition digest")


@dataclass(frozen=True, slots=True)
class ResolvedAsset:
    asset_id: str
    role: str
    media_type: str
    sha256: str
    body: bytes


@dataclass(frozen=True, slots=True)
class IdentityRelease:
    """One verified edition with the bytes its renderers may use."""

    pin: IdentityPin
    publication_sha256: str
    identity: dict
    claims: tuple[tuple[str, str], ...]
    assets: tuple[ResolvedAsset, ...]
    capabilities: tuple[str, ...]
    commercial_copy: tuple[tuple[str, str], ...]


def seal_document(system, kind: str, document: dict) -> tuple[bytes, str]:
    """Validate an edition or publication and return its canonical bytes and digest."""
    if kind not in (EDITION_KIND, PUBLICATION_KIND):
        raise ValueError("unknown identity document kind")
    _require_schema(system, kind)
    system.domain_selection.validate_record({"kind": kind, "content": document})
    body = encode(document)
    return body, sha(body)


def _require_schema(system, kind: str) -> None:
    if kind not in system.domain_selection.schemas:
        raise ValueError("mount the Products identity schemas before resolving identity")


def _open_document(system, kind: str, body: bytes, expected_sha256: str, subject: str) -> dict:
    if not isinstance(body, bytes):
        raise IdentityContentError("missing-content", subject)
    if sha(body) != expected_sha256:
        raise IdentityContentError("changed-content", subject)
    try:
        document = strict_json_loads(body, subject, require_object=True)
    except ValueError as exc:
        raise IdentityContentError("invalid-content", subject) from exc
    if encode(document) != body:
        raise IdentityContentError("noncanonical-content", subject)
    try:
        system.domain_selection.validate_record({"kind": kind, "content": document})
    except ValueError as exc:
        raise IdentityContentError("invalid-content", subject) from exc
    return document


def _check_head(pin: IdentityPin, edition: dict, head: dict) -> None:
    if (edition["product_id"], edition["edition"]) != (pin.product_id, pin.edition):
        raise IdentityContentError("product-mismatch", "edition")
    if head["product_id"] != pin.product_id:
        raise IdentityContentError("product-mismatch", "publication")
    if head["state"] == "withdrawn":
        raise IdentityContentError("withdrawn-edition", "publication")
    if head["state"] != "published":
        raise IdentityContentError("unpublished-edition", "publication")
    published = head["edition"]
    if published["edition"] > pin.edition:
        raise IdentityContentError("stale-edition", f"edition {pin.edition}")
    if published["edition"] < pin.edition:
        raise IdentityContentError("unpublished-edition", f"edition {pin.edition}")
    if published["sha256"] != pin.sha256:
        raise IdentityContentError("changed-content", f"edition {pin.edition}")


def _read_member(read_member: ReadMember, scope: str, member: dict) -> bytes:
    locator = member["locator"]
    try:
        canonical = relative_path(locator) == locator
    except ValueError:
        canonical = False
    if not canonical:
        raise IdentityContentError("invalid-content", locator)
    try:
        body = read_member(scope, locator)
    except FileNotFoundError as exc:
        raise IdentityContentError("missing-content", locator) from exc
    if body is None:
        raise IdentityContentError("missing-content", locator)
    if not isinstance(body, bytes) or len(body) != member["bytes"] or sha(body) != member["sha256"]:
        raise IdentityContentError("changed-content", locator)
    return body


def _unique(rows: list[dict], key: str) -> dict[str, dict]:
    indexed = {row[key]: row for row in rows}
    if len(indexed) != len(rows):
        raise IdentityContentError("invalid-content", f"duplicate {key}")
    return indexed


def _read_copy(read_member: ReadMember, scope: str, entry: dict) -> dict[str, str]:
    copy_id = entry["copy_id"]
    if entry["approval"]["state"] != "approved":
        raise IdentityContentError("unapproved-copy", copy_id)
    body = _read_member(read_member, scope, entry)
    try:
        document = strict_json_loads(body, copy_id, require_object=True)
    except ValueError as exc:
        raise IdentityContentError("invalid-content", copy_id) from exc
    nodes = document.get("nodes")
    if (
        document.get("format") != COPY_FORMAT or document.get("copy_id") != copy_id
        or not isinstance(nodes, dict) or not all(isinstance(v, str) for v in nodes.values())
    ):
        raise IdentityContentError("invalid-content", copy_id)
    return nodes


def _claims(edition: dict, copies: dict[str, dict[str, str]]) -> tuple[tuple[str, str], ...]:
    claims = []
    for claim in _unique(edition["display_claims"], "claim_id").values():
        if claim["copy_id"] not in copies:
            raise IdentityContentError("invalid-content", claim["claim_id"])
        text = copies[claim["copy_id"]].get(claim["node"])
        if text is None:
            raise IdentityContentError("missing-content", claim["claim_id"])
        claims.append((claim["claim_id"], text))
    return tuple(sorted(claims))


def resolve_identity(
    system, pin: IdentityPin, edition_bytes: bytes,
    publication_bytes: bytes, publication_sha256: str, read_member: ReadMember,
) -> IdentityRelease:
    """Verify the pinned edition, its current publication head and every member it binds."""
    for kind in (EDITION_KIND, PUBLICATION_KIND):
        _require_schema(system, kind)
    digest(publication_sha256, "publication digest")
    head = _open_document(system, PUBLICATION_KIND, publication_bytes, publication_sha256, "publication")
    edition = _open_document(system, EDITION_KIND, edition_bytes, pin.sha256, f"edition {pin.edition}")
    _check_head(pin, edition, head)
    scope = edition["custody"]["scope"]
    assets = tuple(
        ResolvedAsset(row["asset_id"], row["role"], row["media_type"], row["sha256"],
                      _read_member(read_member, scope, row))
        for row in sorted(_unique(edition["assets"], "asset_id").values(), key=lambda r: r["asset_id"])
    )
    if len(set(edition["capabilities"])) != len(edition["capabilities"]):
        raise IdentityContentError("invalid-content", "duplicate capability")
    entries = _unique(edition["commercial_copy"], "copy_id")
    copies = {copy_id: _read_copy(read_member, scope, entry) for copy_id, entry in entries.items()}
    return IdentityRelease(
        pin=pin,
        publication_sha256=publication_sha256,
        identity=copy.deepcopy(edition["identity"]),
        claims=_claims(edition, copies),
        assets=assets,
        capabilities=tuple(edition["capabilities"]),
        commercial_copy=tuple(sorted((k, v["sha256"]) for k, v in entries.items())),
    )


def identity_projection(release: IdentityRelease) -> dict:
    """Return the one renderer input for a verified edition; every surface reads the same values."""
    return {
        "edition": {
            "product_id": release.pin.product_id,
            "edition": release.pin.edition,
            "sha256": release.pin.sha256,
        },
        "publication_sha256": release.publication_sha256,
        "identity": copy.deepcopy(release.identity),
        "claims": dict(release.claims),
        "assets": {
            asset.asset_id: {
                "role": asset.role, "media_type": asset.media_type,
                "bytes": len(asset.body), "sha256": asset.sha256,
            }
            for asset in release.assets
        },
        "capabilities": list(release.capabilities),
        "commercial_copy": [{"copy_id": k, "sha256": v} for k, v in release.commercial_copy],
    }
