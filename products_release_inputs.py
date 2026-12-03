"""Authenticate one consecutive Products release pair and its custody-bound inputs."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType
from typing import Protocol

from managed_ai_information.store.domain_api import digest, encode, sha, strict_json_loads
from managed_ai_information.store.selection.domain_selection import load_json

from products_identity import (
    EDITION_KIND, PUBLICATION_KIND, IdentityContentError, IdentityPin, ResolvedClaim,
    resolve_identity,
)
from products_proof import project_proof

INPUT_KIND = "capability-release-input"
UNIT_KIND = "capability-release-unit"
POLICY_VERSION = "products-release-pair/1"


@dataclass(frozen=True, slots=True)
class PublicationPin:
    sequence: int
    sha256: str

    def __post_init__(self):
        if type(self.sequence) is not int or self.sequence < 1:
            raise ValueError("publication sequence must be a positive integer")
        digest(self.sha256, "publication digest")


@dataclass(frozen=True, slots=True)
class Occurrence:
    scope: str
    occurrence: str
    sha256: str


@dataclass(frozen=True, slots=True)
class SourcePin:
    namespace: str
    record_id: str
    edition: str
    sha256: str


@dataclass(frozen=True, slots=True)
class OccurrenceRead:
    occurrence: Occurrence
    body: bytes


@dataclass(frozen=True, slots=True)
class SourceRead:
    pin: SourcePin
    body: bytes


@dataclass(frozen=True, slots=True)
class SupplementalAttachment:
    previous_publication: PublicationPin
    current_publication: PublicationPin
    occurrence: Occurrence


class PairCustody(Protocol):
    """Read the authoritative lineage and resolve permitted, edition-scoped original bytes.

    A fork at a sequence must be reported as unavailable or as a custody error.
    Supplemental lookup returns only the immutable winning attestation for the exact pair.
    """

    def current_publication(self, product: str) -> PublicationPin | None: ...
    def publication(self, product: str, sequence: int) -> bytes | None: ...
    def edition(self, pin: IdentityPin) -> bytes | None: ...
    def member(self, pin: IdentityPin, scope: str, locator: str) -> bytes | None: ...
    def occurrence(self, pin: Occurrence) -> OccurrenceRead | None: ...
    def source(self, pin: SourcePin) -> SourceRead | None: ...


class SupplementalPairCustody(PairCustody, Protocol):
    """Optional authority for a retained publication without a primary attachment."""

    def supplemental_attachment(
        self, previous: PublicationPin, current: PublicationPin,
    ) -> SupplementalAttachment | None: ...


@dataclass(frozen=True, slots=True)
class VerifiedEdition:
    pin: IdentityPin
    publication: PublicationPin
    publication_bytes: bytes
    release_evidence: OccurrenceRead
    routes: tuple[str, ...]
    claims: tuple[ResolvedClaim, ...]
    capabilities: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class VerifiedBinding:
    entry: Mapping
    claim: ResolvedClaim
    historical_claim: ResolvedClaim | None
    outcome_sentence: str
    promotion: Mapping
    promotion_bytes: bytes
    served_route: OccurrenceRead
    media_sources: tuple[SourceRead, ...]


@dataclass(frozen=True, slots=True)
class PairReceipt:
    input_sha256: str
    old_publication_sha256: str
    new_publication_sha256: str
    package_sha256: str
    policy_version: str


@dataclass(frozen=True, slots=True)
class VerifiedPair:
    previous: VerifiedEdition
    current: VerifiedEdition
    original_publication: PublicationPin
    original_publication_bytes: bytes
    attachment: OccurrenceRead
    prior_claims: Mapping[str, tuple[str, ...]]
    current_claims: Mapping[str, tuple[str, ...]]
    bindings: Mapping[str, VerifiedBinding]
    published_at: str
    receipt: PairReceipt


@dataclass(frozen=True, slots=True)
class PairHold:
    code: str
    subject: str


class _Rejected(ValueError):
    def __init__(self, code: str, subject: str):
        self.hold = PairHold(code, subject)
        super().__init__(code, subject)


def _freeze(value):
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(map(_freeze, value))
    return value


def _exact(body, expected_sha256, subject):
    if body is None:
        raise _Rejected("missing-content", subject)
    if not isinstance(body, bytes) or sha(body) != expected_sha256:
        raise _Rejected("digest-mismatch", subject)
    return body


def _document(system, kind, body, expected_sha256, subject):
    raw = _exact(body, expected_sha256, subject)
    try:
        document = strict_json_loads(raw, subject, require_object=True)
        system.domain_selection.validate_record({"kind": kind, "content": document})
        if encode(document) != raw:
            raise ValueError("noncanonical input")
    except ValueError as exc:
        raise _Rejected("invalid-content", subject) from exc
    return document


def _occurrence(custody, pin, subject):
    result = custody.occurrence(pin)
    if result is None:
        raise _Rejected("missing-content", subject)
    if not isinstance(result, OccurrenceRead) or result.occurrence != pin:
        raise _Rejected("occurrence-mismatch", subject)
    _exact(result.body, pin.sha256, subject)
    return result


def _source(custody, pin, subject):
    result = custody.source(pin)
    if result is None:
        raise _Rejected("missing-content", subject)
    if not isinstance(result, SourceRead) or result.pin != pin:
        raise _Rejected("occurrence-mismatch", subject)
    _exact(result.body, pin.sha256, subject)
    return result


def _identity_pin(head):
    return IdentityPin(head["product_id"], **head["edition"])


def _lineage(system, custody, product, current_publication, current_pin):
    """Walk original links, checking each against the authority's unique sequence read."""
    publication = current_publication
    original = previous = current = None
    withdrawals = set()
    selected_editions = {}
    last_published = current_pin.edition
    while publication is not None:
        subject = f"publication {publication.sequence}"
        raw = custody.publication(product, publication.sequence)
        head = _document(system, PUBLICATION_KIND, raw, publication.sha256, subject)
        if head["product_id"] != product:
            raise _Rejected("product-mismatch", subject)
        if head["sequence"] != publication.sequence:
            raise _Rejected("broken-lineage", subject)
        edition = _identity_pin(head)
        if publication == current_publication:
            if (head["state"], edition) != ("published", current_pin):
                raise _Rejected("stale-head", subject)
            current = (raw, head)
        if head["state"] != "candidate":
            other = selected_editions.setdefault(edition.edition, edition.sha256)
            if other != edition.sha256:
                raise _Rejected("forked-edition", subject)
        if head["state"] == "withdrawn":
            withdrawals.add(edition)
        if head["state"] == "published":
            if edition.edition > last_published:
                raise _Rejected("reversed-editions", subject)
            last_published = edition.edition
            if previous is None:
                if edition == current_pin:
                    if head["release_evidence"] != current[1]["release_evidence"]:
                        raise _Rejected("replaced-attachment", subject)
                    if head["custody"] != current[1]["custody"]:
                        raise _Rejected("custody-mismatch", subject)
                    original = (publication, raw, head)
                else:
                    previous = (publication, raw, head)
        link = head["supersedes"]
        if (link is None) != (publication.sequence == 1):
            raise _Rejected("broken-lineage", subject)
        if link is not None and link["sequence"] != publication.sequence - 1:
            raise _Rejected("broken-lineage", subject)
        publication = None if link is None else PublicationPin(**link)

    if previous is None:
        raise _Rejected("missing-baseline", product)
    previous_pin = _identity_pin(previous[2])
    if current_pin in withdrawals or previous_pin in withdrawals:
        raise _Rejected("withdrawn-edition", product)
    if previous_pin.edition >= current_pin.edition:
        raise _Rejected("reversed-editions", product)
    return previous, original, current


def _read_edition(system, custody, pin, publication, raw, head, evidence):
    edition_bytes = _exact(custody.edition(pin), pin.sha256, f"edition {pin.edition}")
    members = {}

    def read_member(scope, locator):
        if (scope, locator) not in members:
            members[scope, locator] = custody.member(pin, scope, locator)
        return members[scope, locator]

    release = resolve_identity(system, pin, edition_bytes, raw, publication.sha256, read_member)
    edition = strict_json_loads(edition_bytes, f"edition {pin.edition}", require_object=True)
    if edition["custody"] != head["custody"]:
        raise _Rejected("custody-mismatch", f"edition {pin.edition}")
    verified = VerifiedEdition(
        pin, publication, raw, evidence, release.routes, release.claims, tuple(sorted(release.capabilities)),
    )
    return verified, edition, members


def _claims(edition, claims, subject):
    if set(claims) != set(edition.capabilities):
        raise _Rejected("capability-coverage", subject)
    registry = {claim.claim_id: claim for claim in edition.claims}
    for capability, claim_ids in claims.items():
        if len(set(claim_ids)) != len(claim_ids):
            raise _Rejected("duplicate-claim", capability)
        if sorted(claim_ids) != claim_ids:
            raise _Rejected("unordered-claims", capability)
        if not registry.keys() >= set(claim_ids):
            raise _Rejected("unknown-claim", capability)
    return registry


def _copy(edition, members, pin, capability):
    scope = edition["custody"]["scope"]
    for row in edition["commercial_copy"]:
        if row["copy_id"] == pin["copy_id"]:
            body = strict_json_loads(members[scope, row["locator"]], "approved copy", require_object=True)
            text = body["nodes"].get(pin["node"])
            if text and text.strip():
                return text
    raise _Rejected("missing-copy", capability)


def _promotion(system, custody, pin_dict, binding, published_at):
    capability = binding["capability_id"]
    source = _source(custody, SourcePin(**pin_dict), capability)
    try:
        result = project_proof(system, "promotion", pin_dict, source.body)["projection"]
        payload = strict_json_loads(source.body, "promotion source", require_object=True)
        if payload.get("format") == "g60-agent-system/0.1":
            payload = payload["content"]
        if (
            payload.get("format") != "capability-release-promotion/1"
            or payload.get("family") != "promotion"
            or payload.get("binding") != binding
            or result["verdict"] != "held"
            or result["occurred_at"] != published_at
        ):
            raise ValueError("proof does not attest the selected change")
    except ValueError as exc:
        raise _Rejected("invalid-promotion", capability) from exc
    return _freeze(result), source.body


def _served_route(custody, entry, current, claim):
    capability = entry["capability_id"]
    read = _occurrence(custody, Occurrence(**entry["served_route"]), capability)
    try:
        observed = strict_json_loads(read.body, "served route", require_object=True)
    except ValueError as exc:
        raise _Rejected("route-mismatch", capability) from exc
    if observed != {
        "format": "capability-release-served-route/1",
        "product": current.pin.product_id, "edition_sha256": current.pin.sha256,
        "route": claim.path, "claim_id": claim.claim_id, "text": claim.text,
    } or entry["route"] != claim.path:
        raise _Rejected("route-mismatch", capability)
    return read


def _binding(system, custody, entry, context, current, edition, members):
    previous_registry, current_registry, attachment = context
    capability = entry["capability_id"]
    change = entry["change"]
    prior_claims = attachment["prior_claims"]
    current_claims = attachment["current_claims"]
    was_present, is_present = capability in prior_claims, capability in current_claims
    expected_membership = {
        "introduced": (False, True), "expanded": (True, True),
        "changed-behaviour": (True, True), "retired": (True, False),
    }
    if (was_present, is_present) != expected_membership[change]:
        raise _Rejected("capability-mismatch", capability)
    claim = current_registry.get(entry["claim_id"])
    historical_id = entry["historical_claim_id"]
    historical = None
    if change == "retired":
        if historical_id not in prior_claims[capability] or entry["try_it"] is not None:
            raise _Rejected("retirement-binding", capability)
        historical = previous_registry[historical_id]
    elif entry["claim_id"] not in current_claims[capability] or historical_id is not None:
        raise _Rejected("claim-binding", capability)
    if claim is None:
        raise _Rejected("unknown-claim", capability)
    if claim.modality == "attributed" and entry["attribution"] is None:
        raise _Rejected("missing-attribution", capability)
    for selected in (claim, historical):
        if selected is not None:
            for scope, occurrence, fingerprint in selected.evidence:
                _occurrence(custody, Occurrence(scope, occurrence, fingerprint), capability)
    outcome = _copy(edition, members, entry["approved_copy"], capability)
    proof_binding = {
        key: attachment[key] for key in ("product", "from_edition_sha256", "to_edition_sha256")
    }
    proof_binding.update({
        key: entry[key] for key in ("capability_id", "change", "claim_id", "historical_claim_id", "approved_copy")
    })
    promotion, promotion_bytes = _promotion(
        system, custody, entry["promotion_pin"], proof_binding, attachment["published_at"],
    )
    served_route = _served_route(custody, entry, current, claim)
    media = [SourcePin(**pin) for pin in entry["measure_pins"]]
    media.extend(
        SourcePin(**frame["bundle_pin"])
        for end in ("before_frame", "after_frame")
        if (frame := entry["before_after"][end]) is not None
    )
    sources = tuple(_source(custody, pin, capability) for pin in dict.fromkeys(media))
    return VerifiedBinding(
        _freeze(entry), claim, historical, outcome, promotion, promotion_bytes, served_route, sources,
    )


def _attachment(system, custody, previous_publication, original_publication, original_evidence):
    read = original_evidence
    try:
        payload = strict_json_loads(read.body, "release evidence", require_object=True)
    except ValueError:
        payload = {}
    if payload.get("format") != INPUT_KIND + "/1":
        lookup = getattr(custody, "supplemental_attachment", None)
        supplement = None if lookup is None else lookup(previous_publication, original_publication)
        if supplement is None:
            raise _Rejected("missing-attachment", "publication evidence")
        if (
            not isinstance(supplement, SupplementalAttachment)
            or (supplement.previous_publication, supplement.current_publication)
            != (previous_publication, original_publication)
        ):
            raise _Rejected("attachment-pair-mismatch", "supplemental attachment")
        read = _occurrence(custody, supplement.occurrence, "supplemental attachment")
    return read, _document(system, INPUT_KIND, read.body, read.occurrence.sha256, "release attachment")


def _package_digest(system):
    mounts = system.persisted_descriptor["domains"]
    selected = system.domain_selection.schemas
    kinds = (INPUT_KIND, UNIT_KIND, EDITION_KIND, PUBLICATION_KIND)
    if all(kind in selected for kind in kinds):
        for mount in mounts:
            try:
                domain = load_json(system.root / mount["path"], mount["sha256"])
            except (OSError, ValueError) as exc:
                raise _Rejected("unmounted-package", "Products release schemas") from exc
            if domain["id"] == "products" and all(
                domain.get("schemas", {}).get(kind) == selected[kind] for kind in kinds
            ):
                return mount["sha256"]
    raise _Rejected("unmounted-package", "Products release schemas")


def read_release_pair(
    system, previous_pin: IdentityPin | None, current_pin: IdentityPin, custody: PairCustody,
) -> VerifiedPair | PairHold:
    """Verify the two publication cuts, their original evidence and explicit claim bindings."""
    try:
        product = current_pin.product_id
        if previous_pin is not None and previous_pin.product_id != product:
            raise _Rejected("product-mismatch", "edition pins")
        package = _package_digest(system)
        current_publication = custody.current_publication(product)
        if current_publication is None:
            raise _Rejected("missing-head", product)
        previous, original, current = _lineage(system, custody, product, current_publication, current_pin)
        original_publication, original_raw, original_head = original
        previous_publication, previous_raw, previous_head = previous
        if previous_pin != _identity_pin(previous_head):
            raise _Rejected("missing-baseline" if previous_pin is None else "nonconsecutive-editions", product)

        current_raw, current_head = current
        old_evidence = _occurrence(custody, Occurrence(**previous_head["release_evidence"]), "previous publication")
        new_evidence = _occurrence(custody, Occurrence(**original_head["release_evidence"]), "current publication")
        old, _, _ = _read_edition(system, custody, previous_pin, previous_publication, previous_raw, previous_head, old_evidence)
        new, edition, members = _read_edition(system, custody, current_pin, current_publication, current_raw, current_head, new_evidence)

        attachment_read, attachment = _attachment(system, custody, previous_publication, original_publication, new_evidence)
        if (attachment["product"], attachment["from_edition_sha256"], attachment["to_edition_sha256"]) != (
            product, previous_pin.sha256, current_pin.sha256,
        ):
            raise _Rejected("attachment-pair-mismatch", product)
        try:
            datetime.fromisoformat(attachment["published_at"])
        except ValueError as exc:
            raise _Rejected("invalid-publication-time", product) from exc
        old_registry = _claims(old, attachment["prior_claims"], "previous claims")
        new_registry = _claims(new, attachment["current_claims"], "current claims")
        entries = {}
        for entry in attachment["entries"]:
            capability = entry["capability_id"]
            if capability in entries:
                raise _Rejected("duplicate-binding", capability)
            if capability not in attachment["prior_claims"] and capability not in attachment["current_claims"]:
                raise _Rejected("capability-mismatch", capability)
            entries[capability] = entry
        expected = set(old.capabilities) ^ set(new.capabilities)
        if not entries.keys() >= expected:
            raise _Rejected("missing-binding", min(expected - entries.keys()))
        if not entries and new_evidence != attachment_read:
            raise _Rejected("unattested-publication-time", product)

        context = (old_registry, new_registry, attachment)
        bindings = {
            capability: _binding(system, custody, entries[capability], context, new, edition, members)
            for capability in sorted(entries)
        }
        if custody.current_publication(product) != current_publication:
            raise _Rejected("stale-head", product)
        return VerifiedPair(
            old, new, original_publication, original_raw, attachment_read,
            _freeze(attachment["prior_claims"]), _freeze(attachment["current_claims"]),
            MappingProxyType(bindings), attachment["published_at"],
            PairReceipt(attachment_read.occurrence.sha256, previous_publication.sha256,
                        current_publication.sha256, package, POLICY_VERSION),
        )
    except _Rejected as exc:
        return exc.hold
    except IdentityContentError as exc:
        return PairHold(exc.reason, exc.subject)
    except OSError:
        return PairHold("custody-unavailable", "release pair")
