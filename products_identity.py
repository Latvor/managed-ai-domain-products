"""Resolve a portable product identity edition against its publication head and workspace custody."""

import copy
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from managed_ai_information.store.domain_api import (
    EditionPin,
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
    "unapproved-copy", "unproven-claim",
})
# A claim's modality says how a reader may trust it: "demonstrated" is shown from recorded output,
# "attributed" is reported by a named source, "planned" is specified and not yet available.
# Demonstrated and attributed claims cite evidence; planned claims cite none.
CLAIM_MODALITIES = ("demonstrated", "planned", "attributed")
EVIDENCED_MODALITIES = frozenset({"demonstrated", "attributed"})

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


SHARED_IDENTITY_FORMAT = "products-identity-reference/1"
SHARED_IDENTITY_KIND = "products-identity-reference"
_PRODUCT_DISPLAY_FIELDS = ("display_name", "first_mention", "maker", "maker_site")


@dataclass(frozen=True, slots=True)
class ProductIdentityReference:
    """One shared configuration pins Products, Business seller, and Media mark editions."""

    product: IdentityPin
    publication_sha256: str
    seller: EditionPin
    mark: EditionPin

    def __post_init__(self) -> None:
        digest(self.publication_sha256, "publication digest")
        if self.seller.origin == self.mark.origin:
            raise ValueError("seller and mark require distinct edition origins")

    @classmethod
    def from_dict(cls, system, value: dict) -> "ProductIdentityReference":
        _require_schema(system, SHARED_IDENTITY_KIND)
        system.domain_selection.validate_record({"kind": SHARED_IDENTITY_KIND, "content": value})
        product = value["product"]
        return cls(
            IdentityPin(product["product_id"], product["edition"], product["sha256"]),
            product["publication_sha256"],
            EditionPin.from_dict(value["seller"]),
            EditionPin.from_dict(value["mark"]),
        )

    def to_dict(self) -> dict:
        return {
            "format": SHARED_IDENTITY_FORMAT,
            "product": {
                "product_id": self.product.product_id,
                "edition": self.product.edition,
                "sha256": self.product.sha256,
                "publication_sha256": self.publication_sha256,
            },
            "seller": self.seller.to_dict(),
            "mark": self.mark.to_dict(),
        }

    def project(self, release: "IdentityRelease") -> dict:
        """Bind verified product display fields and pass exact external pins to their owners."""
        if (release.pin, release.publication_sha256) != (self.product, self.publication_sha256):
            raise ValueError("product release does not match the shared identity reference")
        return {
            "reference": self.to_dict(),
            "identity": {field: release.identity[field] for field in _PRODUCT_DISPLAY_FIELDS},
        }


@dataclass(frozen=True, slots=True)
class ResolvedAsset:
    asset_id: str
    role: str
    media_type: str
    sha256: str
    body: bytes


@dataclass(frozen=True, slots=True)
class ResolvedClaim:
    """One display claim: its approved text, the route that prints it, its modality and evidence."""

    claim_id: str
    path: str
    modality: str
    text: str
    evidence: tuple[tuple[str, str, str], ...]


@dataclass(frozen=True, slots=True)
class IdentityRelease:
    """One verified edition with the bytes its renderers may use."""

    pin: IdentityPin
    publication_sha256: str
    identity: dict
    routes: tuple[str, ...]
    claims: tuple[ResolvedClaim, ...]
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


def _routes(edition: dict) -> tuple[str, ...]:
    routes = edition["routes"]
    if len(set(routes)) != len(routes):
        raise IdentityContentError("invalid-content", "duplicate route")
    return tuple(sorted(routes))


def _evidence(claim: dict) -> tuple[tuple[str, str, str], ...]:
    rows = [(row["scope"], row["occurrence"], row["sha256"]) for row in claim["evidence"]]
    if len(set(rows)) != len(rows):
        raise IdentityContentError("invalid-content", claim["claim_id"])
    if claim["modality"] in EVIDENCED_MODALITIES and not rows:
        raise IdentityContentError("unproven-claim", claim["claim_id"])
    if claim["modality"] not in EVIDENCED_MODALITIES and rows:
        raise IdentityContentError("invalid-content", claim["claim_id"])
    return tuple(rows)


def _claims(
    edition: dict, routes: tuple[str, ...], copies: dict[str, dict[str, str]],
) -> tuple[ResolvedClaim, ...]:
    claims = []
    for claim in _unique(edition["display_claims"], "claim_id").values():
        claim_id = claim["claim_id"]
        if claim["copy_id"] not in copies or claim["path"] not in routes:
            raise IdentityContentError("invalid-content", claim_id)
        text = copies[claim["copy_id"]].get(claim["node"])
        if text is None:
            raise IdentityContentError("missing-content", claim_id)
        claims.append(ResolvedClaim(claim_id, claim["path"], claim["modality"], text, _evidence(claim)))
    return tuple(sorted(claims, key=lambda c: c.claim_id))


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
    routes = _routes(edition)
    return IdentityRelease(
        pin=pin,
        publication_sha256=publication_sha256,
        identity=copy.deepcopy(edition["identity"]),
        routes=routes,
        claims=_claims(edition, routes, copies),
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
        "routes": list(release.routes),
        "claims": {claim.claim_id: claim.text for claim in release.claims},
        "claim_registry": {
            claim.claim_id: {"path": claim.path, "modality": claim.modality} for claim in release.claims
        },
        "claim_evidence": {
            claim.claim_id: [
                {"scope": scope, "occurrence": occurrence, "sha256": sha256}
                for scope, occurrence, sha256 in claim.evidence
            ]
            for claim in release.claims if claim.evidence
        },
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


def served_claim_drift(projection: dict, served: Mapping[str, Mapping[str, str]]) -> dict:
    """Compare an identity projection with the claims a live origin served on each route.

    `served` maps a route path to the claim ids observed on it and their rendered text. The result
    names the edition routes nobody observed, registered claims a route did not serve, served claim
    ids the edition does not register on that route, and served text that differs from approved copy.
    Routes outside the edition are not judged.
    """
    registry, texts = projection["claim_registry"], projection["claims"]
    routes = projection["routes"]
    unserved, unregistered, changed = [], [], []
    for path in (route for route in routes if route in served):
        observed = served[path]
        registered = {claim_id for claim_id, entry in registry.items() if entry["path"] == path}
        unserved += [[path, claim_id] for claim_id in sorted(registered - observed.keys())]
        unregistered += [[path, claim_id] for claim_id in sorted(observed.keys() - registered)]
        changed += [
            [path, claim_id] for claim_id in sorted(registered & observed.keys())
            if observed[claim_id] != texts[claim_id]
        ]
    drift = {
        "unobserved_routes": [route for route in routes if route not in served],
        "unserved": unserved,
        "unregistered": unregistered,
        "changed": changed,
    }
    return dict(drift, aligned=not any(drift.values()))
