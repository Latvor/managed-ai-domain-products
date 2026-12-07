"""Resolve product offers and propositions using the workspace's mounted graph.

A receiver supplies the selected workspace head, exact capture occurrences and
a read-only record loader. The workspace declares mounted roles and the pinned
portfolio root. An authority read follows pinned, typed outgoing relations
from that root through products to their evidence (two hops).
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
import math
import re
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit

from managed_ai_information.core.formats import STORE_FORMAT
from managed_ai_information.core.payload_schema import same_literal
from managed_ai_information.core.storage import strict_json_loads
from managed_ai_information.core.wire_values import encode, sha, validate_identifier, validate_sha256
from managed_ai_information.store.protocol.graph_targets import resolve_edge_target

from products_page_reading import INLINE, Element, accessible_name, ancestors, read_page, text_of, visible_elements

PORTFOLIO = "products-portfolio"
PRODUCT = "products-living-product"
WORKSPACE_MOUNTS = "products-workspace-mounts"
ROLES = {
    "serves": ("products", "products-served-route"),
    "endorses": ("branding", "products-endorsement"),
    "draws-mark": ("branding", "products-brand-mark"),
    "positions": ("communication", "products-positioning-evidence"),
    "measures": ("measurement", "products-claim-measurement"),
    "enables-auth": ("products", "products-auth-authority"),
    "presents-canvas": ("presentation", "products-canvas-markup"),
}
SEMANTIC_FIELDS = frozenset({
    "subject", "predicate", "modality", "polarity", "quantity", "unit", "population", "window",
})


@dataclass(frozen=True, slots=True)
class Pin:
    namespace: str
    record_id: str
    revision: int
    sha256: str

    def __post_init__(self) -> None:
        validate_identifier(self.namespace, "namespace")
        validate_identifier(self.record_id, "record ID")
        validate_sha256(self.sha256)
        if type(self.revision) is not int or self.revision < 1:
            raise ValueError("a positive record revision is required")


@dataclass(frozen=True, slots=True)
class Span:
    capture: Pin | None
    route: str
    surface: str
    observed_at: str
    start: int
    end: int
    sha256: str
    markup: str


@dataclass(frozen=True, slots=True)
class Finding:
    verdict: str
    code: str
    observation: Span
    authority: tuple[Pin, ...]
    detail: str

    @property
    def route(self) -> str:
        return self.observation.route


@dataclass(frozen=True, slots=True)
class Proposition:
    """An independent interpretation bound to the precise captured span."""

    span_sha256: str
    facts: Mapping[str, Any]
    interpretation: Pin


@dataclass(frozen=True, slots=True)
class Capture:
    pin: Pin
    url: str
    surface: str
    observed_at: str
    markup_sha256: str
    propositions: Mapping[tuple[int, int], Proposition] | None = None


@dataclass(frozen=True, slots=True)
class Authority:
    observation: Span
    pins: tuple[Pin, ...]
    content: Mapping

    def finding(self, verdict: str, code: str, detail: str) -> Finding:
        return Finding(verdict, code, self.observation, self.pins, detail)


class AuthorityGap(ValueError):
    def __init__(self, detail: str, *pins: Pin) -> None:
        super().__init__(detail)
        self.pins = pins


class AuthorityReadError(AuthorityGap):
    """Transient or unexpected read(pin) failure, distinct from absent authority."""


def _plain_json(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {k: _plain_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain_json(v) for v in value]
    return value


def _same_json_value(a: Any, b: Any) -> bool:
    if isinstance(a, Mapping) and isinstance(b, Mapping):
        if a.keys() != b.keys():
            return False
        return all(_same_json_value(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_same_json_value(x, y) for x, y in zip(a, b))
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isfinite(a) and math.isfinite(b) and a == b
    return type(a) is type(b) and a == b


def _word_pattern(phrase: str) -> re.Pattern[str]:
    words = [w for w in phrase.split() if w]
    return re.compile(r"(?<!\w)" + r"\s+".join(map(re.escape, words)) + r"(?!\w)", re.IGNORECASE)


def _instant(value: str) -> datetime:
    instant = datetime.fromisoformat(value)
    if instant.utcoffset() is None:
        raise ValueError("a timezone-qualified observation is required")
    return instant


def _seen(section: Mapping, instant: datetime, *, optional_start: bool = False) -> bool:
    try:
        if "effective_from" in section and section["effective_from"] is not None:
            if not (_instant(section["effective_from"]) <= instant):
                return False
        elif not optional_start:
            return False
        return section.get("effective_to") is None or instant < _instant(section["effective_to"])
    except (KeyError, TypeError, ValueError):
        return False


def _kind(record: Mapping) -> tuple[str, Mapping]:
    content = record["content"]
    if record["kind"] == "cw-decision":
        provenance = content.get("provenance")
        typed = provenance.get("domain_record") if isinstance(provenance, dict) else None
        if isinstance(typed, dict) and isinstance(typed.get("content"), dict):
            return typed["kind"], typed["content"]
    return record["kind"], content


def _record_bytes(raw: bytes | None, pin: Pin) -> Mapping | None:
    if raw is None:
        return None
    try:
        record = strict_json_loads(raw)
        if (
            isinstance(record, dict)
            and record.get("format") == STORE_FORMAT
            and type(record.get("revision")) is int
            and (record.get("id"), record.get("revision"), record.get("sha256"))
            == (pin.record_id, pin.revision, pin.sha256)
            and record.get("active") is True
            and isinstance(record.get("kind"), str)
            and isinstance(record.get("content"), dict)
            and isinstance(record.get("relations"), list)
            and all(isinstance(edge, dict) for edge in record["relations"])
            and sha(encode({k: v for k, v in record.items() if k != "sha256"})) == pin.sha256
        ):
            return record
    except (TypeError, ValueError):
        return None
    return None


def _edges(record: Mapping, parent: Pin, label: str, namespace: str) -> Iterable[Pin]:
    for edge in record["relations"]:
        if edge["relation"] == label:
            target = resolve_edge_target(parent.namespace, edge["target"], {namespace})
            if target.namespace != namespace or target.record_id is None:
                raise ValueError(f"{label} points outside its declared mount")
            yield Pin(target.namespace, target.record_id, edge["revision"], edge["sha256"])


def _names(product: Mapping) -> set[str]:
    return {
        " ".join(value.casefold().split())
        for value in (product["display_name"], *product["aliases"])
    }


def _url(base: str, target: str) -> str:
    try:
        parts = urlsplit(urljoin(base, target))
    except ValueError:
        return ""
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None:
        return ""
    host = parts.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    try:
        port = parts.port
    except ValueError:
        return ""
    default_port = 80 if parts.scheme == "http" else 443
    netloc = host if (port is None or port == default_port) else f"{host}:{port}"
    return urlunsplit((parts.scheme, netloc, parts.path or "/", parts.query, ""))


def _card(element: Element) -> bool:
    return (
        "data-product" in element.attrs
        or "data-offer" in element.attrs
        or bool({"product-card", "offer-card"} & element.classes)
        or element.attrs.get("itemtype", "").rstrip("/").rsplit("/", 1)[-1] in {"Product", "Offer"}
    )


def _offered(document: Element, names: set[str]) -> Iterable[tuple[Element, str, str]]:
    elements = list(visible_elements(document))
    for element in elements:
        parents = tuple(ancestors(element))
        if not _card(element) and any(_card(parent) for parent in parents):
            continue
        href = element.attrs.get("href", "")
        if _card(element):
            title = next(
                (text_of(child) for child in visible_elements(element)
                 if child.tag in {"h1", "h2", "h3", "h4"} or child.attrs.get("itemprop") == "name"),
                "",
            )
            label = title or accessible_name(element, document)
            links = [
                child for child in visible_elements(element)
                if child.tag == "a" and child.attrs.get("href")
            ]
            primary_links = [
                child for child in links if child.attrs.get("itemprop") == "url"
                or "product-link" in child.classes or "data-product-link" in child.attrs
            ]
            destinations = [href] if href else [child.attrs["href"] for child in (primary_links or links)]
            for destination in dict.fromkeys(destinations or [""]):
                yield element, label, destination
        elif element.tag == "a" and href:
            label = accessible_name(element, document)
            if (
                " ".join(label.casefold().split()) in names
                or "product-link" in element.classes
                or any("data-products" in parent.attrs for parent in parents)
            ):
                yield element, label, href


def _claim_candidate(element: Element, capture: Capture) -> bool:
    if "data-claim" in element.attrs or "claim" in element.classes or (
        capture.propositions is not None and element.span in capture.propositions
    ):
        return True
    parents = tuple(ancestors(element))
    return (
        element.tag == "p" and any(_card(parent) for parent in parents)
        and not any(parent.tag in {"blockquote", "q"} for parent in parents)
    )


class MountedDiscovery:
    """A bounded, workspace-scoped read of pinned product authority."""

    def __init__(
        self,
        workspace: Pin,
        read: Callable[[Pin], bytes | None],
        captures: Mapping[str, Capture],
    ) -> None:
        self.workspace = workspace
        self._read = read
        self.captures = captures

    def _record(self, pin: Pin) -> Mapping | None:
        try:
            raw = self._read(pin)
        except FileNotFoundError:
            return None
        except Exception as exc:
            raise AuthorityReadError(f"read failed for {pin.record_id}: {type(exc).__name__}", pin) from exc
        return _record_bytes(raw, pin)

    def _portfolio(
        self, capture: Capture,
    ) -> tuple[Pin, Mapping, Mapping, dict[str, tuple[Pin, Mapping]]]:
        workspace = self._record(self.workspace)
        if workspace is None or workspace["kind"] != WORKSPACE_MOUNTS:
            raise ValueError("unresolved workspace mounts")
        mounts = workspace["content"]["products_mounts"]
        if workspace["content"]["workspace_id"] != self.workspace.namespace:
            raise ValueError("workspace namespace mismatch")
        if capture.pin.namespace != self.workspace.namespace and capture.pin.namespace != mounts.get("capture"):
            raise ValueError("capture namespace is outside selected workspace")
        (root_pin,) = tuple(_edges(workspace, self.workspace, "mounts-portfolio", mounts["products"]))
        root = self._record(root_pin)
        if root is None or _kind(root)[0] != PORTFOLIO:
            raise AuthorityGap("unresolved portfolio edition", root_pin)
        portfolio = _kind(root)[1]
        scope = portfolio["scope"]
        scope_urls = {_url(u, u) for u in scope["urls"] if isinstance(u, str)}
        if (
            portfolio["complete"] is not True
            or _url(capture.url, capture.url) not in scope_urls
            or capture.surface not in scope["surfaces"]
            or not _seen(scope, _instant(capture.observed_at))
        ):
            raise AuthorityGap("portfolio is incomplete or outside capture scope", root_pin)
        products = {}
        for pin in _edges(root, root_pin, "has-product", mounts["products"]):
            row = self._record(pin)
            if row is None or _kind(row)[0] != PRODUCT:
                raise AuthorityGap(f"unresolved portfolio member {pin.record_id}", root_pin, pin)
            product = _kind(row)[1]
            if (
                product["status"] not in {"living", "retired", "rejected"}
                or product["product_id"] in products
                or not _seen(product, _instant(capture.observed_at), optional_start=True)
            ):
                raise AuthorityGap(f"ambiguous or out-of-scope product {pin.record_id}", root_pin, pin)
            products[product["product_id"]] = (pin, row)
        if sorted(products) != sorted(portfolio["product_ids"]):
            raise AuthorityGap("portfolio membership is incomplete", root_pin)
        return root_pin, portfolio, mounts, products

    def _authority(self, pin: Pin, row: Mapping, mounts: Mapping, relation: str) -> list[tuple[Pin, Mapping]]:
        mount, kind = ROLES[relation]
        result = []
        for target in _edges(row, pin, relation, mounts[mount]):
            proof = self._record(target)
            if proof is None or _kind(proof)[0] != kind:
                raise AuthorityGap(f"unresolved {relation} edition {target.record_id}", target)
            result.append((target, _kind(proof)[1]))
        if not result:
            raise ValueError(f"missing {relation} authority")
        return result

    def _capture_exact(self, capture: Capture, markup: str) -> bool:
        row = self._record(capture.pin)
        if row is None or row["kind"] != "products-route-capture":
            return False
        content = row["content"]
        row_url = content.get("url")
        expected_sha = sha(markup.encode("utf-8"))
        return (
            capture.markup_sha256 == expected_sha
            and isinstance(row_url, str)
            and _url(row_url, row_url) == _url(capture.url, capture.url)
            and content.get("surface") == capture.surface
            and content.get("observed_at") == capture.observed_at
            and content.get("markup_sha256") == expected_sha
        )

    def observation(
        self, markup: str, route: str, element: Element | None = None,
    ) -> Span:
        capture = self.captures.get(route)
        start, end = element.span if element and element.span else (0, len(markup))
        passage = markup[start:end]
        return Span(
            capture.pin if capture else None, capture.url if capture else route,
            capture.surface if capture else "", capture.observed_at if capture else "",
            start, end, sha(passage.encode("utf-8")), passage,
        )

    def _selection(self, markup: str, route: str) -> tuple[Capture, Pin, Mapping, dict]:
        capture = self.captures.get(route)
        if capture is None:
            raise ValueError("no exact capture occurrence is selected")
        root, _, mounts, products = self._portfolio(capture)
        if _url(capture.url, route) != _url(capture.url, capture.url) or not self._capture_exact(capture, markup):
            raise ValueError("capture edition is missing, out of scope or differs from the markup")
        return capture, root, mounts, products

    def auth_hops(self, route: str) -> tuple[str, ...] | None:
        """Read the hop chain retained in the already scoped capture occurrence."""
        capture = self.captures[route]
        record = self._record(capture.pin)
        value = record["content"].get("auth_hops") if record is not None else None
        if isinstance(value, list) and all(isinstance(url, str) for url in value):
            return tuple(value)
        return None

    def component(
        self, markup: str, route: str, product_id: str, relation: str,
    ) -> Authority | Finding:
        observed = self.observation(markup, route)
        pins = (self.workspace,)
        try:
            capture, root, mounts, products = self._selection(markup, route)
            pins += (root,)
            product, row = products[product_id]
            pins += (product,)
            if _kind(row)[1]["status"] != "living":
                return Finding("drift", "surface-product-not-living", observed, pins, product_id)
            capture_url = _url(capture.url, capture.url)
            candidates = [
                (pin, value) for pin, value in self._authority(product, row, mounts, relation)
                if _url(value.get("url", capture.url), value.get("url", capture.url)) == capture_url
                and value.get("surface", capture.surface) == capture.surface
                and _seen(value, _instant(capture.observed_at), optional_start=True)
            ]
            (pin, value), = candidates
            if relation == "draws-mark" and value["mark_id"] != _kind(row)[1]["mark_id"]:
                raise ValueError("the product and brand mark editions disagree")
            if relation == "presents-canvas" and value["route"] != (urlsplit(capture.url).path or "/"):
                raise ValueError("canvas markup edition names a different route")
            return Authority(observed, (*pins, pin), value)
        except AuthorityReadError as exc:
            return Finding("unavailable", "authority-read-failed", observed, pins + exc.pins, str(exc))
        except (KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, AuthorityGap):
                pins += exc.pins
            return Finding("insufficient-evidence", "unresolved-" + relation, observed, pins, str(exc))

    def asset(self, route: str, path: str, body: bytes) -> Span | None:
        capture = self.captures[route]
        record = self._record(capture.pin)
        try:
            if record is None:
                return None
            pin = Pin(**record["content"]["assets"][path])
            if pin.namespace != capture.pin.namespace:
                return None
            asset = self._record(pin)
            if asset is None or asset["kind"] != "products-captured-asset":
                return None
            digest = sha(body)
            if asset["content"] != {
                "format": "products-captured-asset/1", "path": path, "sha256": digest, "bytes": len(body),
            }:
                return None
            return Span(pin, path, capture.surface, capture.observed_at, 0, len(body), digest, "")
        except (KeyError, TypeError, ValueError):
            return None

    def assess(
        self, markup: str, route: str, *, offers: bool = True,
        claims: bool = True, require_claim: bool = False, surface: str | None = None,
    ) -> tuple[Finding, ...]:
        document = read_page(markup)
        pins = (self.workspace,)
        try:
            capture, root, mounts, products = self._selection(markup, route)
            pins += (root,)
            if surface is not None and capture.surface != surface:
                raise ValueError("capture does not cover the requested surface")
            index: dict[str, list[str]] = {}
            for key, (_, row) in products.items():
                for name in _names(_kind(row)[1]):
                    index.setdefault(name, []).append(key)
        except AuthorityReadError as exc:
            return (Finding("unavailable", "authority-read-failed",
                            self.observation(markup, route), pins + exc.pins, str(exc)),)
        except (KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, AuthorityGap):
                pins += exc.pins
            return (Finding("insufficient-evidence", "unresolved-portfolio",
                            self.observation(markup, route), pins, str(exc)),)

        findings = []
        if offers:
            offered_elements: set[int] = set()
            for element, label, href in _offered(document, set(index)):
                offered_elements.add(id(element))
                observed = self.observation(markup, route, element)
                found = self._offer(element, label, href, observed, root, mounts, products, index)
                if found is not None:
                    findings.append(found)
            retired_matchers = [
                (pid, pin, _word_pattern(name))
                for pid, (pin, row) in sorted(products.items())
                if _kind(row)[1]["status"] != "living"
                for name in (_kind(row)[1]["display_name"], *_kind(row)[1]["aliases"])
                if name.strip()
            ]
            if retired_matchers:
                def _unquoted_copy(node: Element) -> str:
                    parts: list[str] = []
                    for child in node.children:
                        if isinstance(child, str):
                            parts.append(child)
                        elif isinstance(child, Element) and child.tag in INLINE and child.tag != "q":
                            parts.append(_unquoted_copy(child))
                    return " ".join(" ".join(parts).split())

                for element in visible_elements(document):
                    if element.tag in {"blockquote", "q"} or element.tag in INLINE:
                        continue
                    parents = tuple(ancestors(element))
                    if any(parent.tag in {"blockquote", "q"} or _card(parent) for parent in parents):
                        continue
                    if id(element) in offered_elements or _card(element):
                        continue
                    text = _unquoted_copy(element)
                    if not text:
                        continue
                    for pid, product_pin, pattern in retired_matchers:
                        if pattern.search(text):
                            observed = self.observation(markup, route, element)
                            findings.append(Finding(
                                "drift", "retired-product-name", observed, (*pins, product_pin),
                                f"copy names non-living product {pid!r}",
                            ))
                            break
        if claims:
            count = 0
            for element in visible_elements(document):
                if _claim_candidate(element, capture):
                    count += 1
                    found = self._claim(
                        element, self.observation(markup, route, element), root, mounts, products, capture,
                    )
                    if found is not None:
                        findings.append(found)
            if require_claim and not count:
                findings.append(Finding("insufficient-evidence", "unobserved-positioning",
                                        self.observation(markup, route), pins, "No proposition was observed."))
        return tuple(findings)

    def _offer(self, element, label, href, observed, root, mounts, products, index):
        pins = (self.workspace, root)
        name = " ".join(label.casefold().split())
        candidates = index.get(name, [])
        if not name or len(candidates) > 1:
            return Finding("insufficient-evidence", "ambiguous-offer", observed, pins, label)
        if not candidates:
            return Finding("drift", "offer-outside-portfolio", observed, pins, label)
        product, row = products[candidates[0]]
        pins += (product,)
        if _kind(row)[1]["status"] != "living":
            return Finding("drift", "offer-product-not-living", observed, pins, label)
        try:
            product_doc = _kind(row)[1]
            if "complete_authorities" in product_doc and not {"serves", "endorses"} <= set(product_doc["complete_authorities"]):
                raise ValueError("route or endorsement inventory is incomplete")
            routes = self._authority(product, row, mounts, "serves")
            endorsements = self._authority(product, row, mounts, "endorses")
            moment = _instant(observed.observed_at)
            routes = [(pin, value) for pin, value in routes if _seen(value, moment)]
            endorsements = [(pin, value) for pin, value in endorsements if _seen(value, moment)]
            if not routes or not endorsements or not all(
                value["status"] == "served" and type(value["url"]) is str
                and bool(_url(value["url"], value["url"])) for _, value in routes
            ):
                raise ValueError("route or endorsement has no effective edition")
            observed_url = _url(observed.route, observed.route)
            permitted = [
                value for _, value in endorsements
                if isinstance(value.get("url"), str) and _url(value["url"], value["url"]) == observed_url
            ]
            if not permitted or not all(isinstance(value["allowed"], list) for value in permitted):
                raise ValueError("endorsement scope is unresolved")
        except AuthorityReadError as exc:
            return Finding("unavailable", "authority-read-failed", observed, pins + exc.pins, str(exc))
        except (KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, AuthorityGap):
                pins += exc.pins
            return Finding("insufficient-evidence", "unresolved-offer-authority", observed, pins, str(exc))
        target = _url(observed.route, href) if href else ""
        pins += tuple(pin for pin, _ in routes + endorsements)
        if target not in {_url(value["url"], value["url"]) for _, value in routes}:
            return Finding("drift", "offer-route-mismatch", observed, pins, href)
        endorser = element.attrs.get("data-endorsement")
        if not any(endorser in value["allowed"] for value in permitted):
            return Finding("drift", "offer-endorsement-mismatch", observed, pins, str(endorser))
        return None

    def _claim(self, element, observed, root, mounts, products, capture):
        pins = (self.workspace, root)
        interpreted = (capture.propositions or {}).get((observed.start, observed.end))
        if (
            interpreted is None
            or interpreted.span_sha256 != observed.sha256
            or interpreted.interpretation.namespace != capture.pin.namespace
        ):
            return Finding("insufficient-evidence", "uninterpreted-claim", observed, pins, text_of(element))
        try:
            source = self._record(interpreted.interpretation)
        except AuthorityReadError as exc:
            return Finding("unavailable", "authority-read-failed", observed, pins + exc.pins, str(exc))
        facts = interpreted.facts
        if (
            source is None or source["kind"] != "products-proposition-observation"
            or not _same_json_value(source["content"], {
                "format": "products-proposition-observation/1",
                "capture_sha256": capture.pin.sha256, "start": observed.start, "end": observed.end,
                "span_sha256": observed.sha256, "facts": _plain_json(facts),
            })
            or facts.keys() != SEMANTIC_FIELDS
            or type(facts["subject"]) is not str
        ):
            return Finding("insufficient-evidence", "unverified-interpretation", observed, pins, text_of(element))
        pins += (interpreted.interpretation,)
        match = products.get(facts["subject"])
        if match is None:
            return Finding("insufficient-evidence", "claim-subject-unresolved", observed, pins, facts["subject"])
        product, row = match
        pins += (product,)
        if _kind(row)[1]["status"] != "living":
            return Finding("drift", "claim-product-not-living", observed, pins, facts["subject"])
        observed_url = _url(observed.route, observed.route)
        try:
            authorities = self._authority(product, row, mounts, "positions")
            applicable = [
                (pin, value) for pin, value in authorities
                if isinstance(value.get("url"), str) and _url(value["url"], value["url"]) == observed_url
                and value["surface"] == observed.surface
                and value["facts"]["predicate"] == facts["predicate"]
                and _seen(value, _instant(observed.observed_at))
                and value["rationale"].strip()
            ]
        except AuthorityReadError as exc:
            return Finding("unavailable", "authority-read-failed", observed, pins + exc.pins, str(exc))
        except (KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, AuthorityGap):
                pins += exc.pins
            return Finding("insufficient-evidence", "unresolved-positioning", observed, pins, str(exc))
        if len(applicable) != 1:
            return Finding("insufficient-evidence", "unresolved-positioning", observed, pins, text_of(element))
        pin, authority = applicable[0]
        try:
            measurement_pin = Pin(**authority["measurement"])
            measurements = dict(self._authority(product, row, mounts, "measures"))
            measurement = measurements[measurement_pin]
            if (
                not _same_json_value(measurement["facts"], authority["facts"])
                or not isinstance(measurement.get("url"), str)
                or _url(measurement["url"], measurement["url"]) != observed_url
                or measurement["surface"] != observed.surface
                or not _seen(measurement, _instant(observed.observed_at))
            ):
                raise ValueError("measurement disagrees with positioning authority")
        except AuthorityReadError as exc:
            return Finding("unavailable", "authority-read-failed", observed, (*pins, pin) + exc.pins, str(exc))
        except (KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, AuthorityGap):
                pins += exc.pins
            return Finding("insufficient-evidence", "unresolved-measurement", observed, (*pins, pin), str(exc))
        pins += (pin, measurement_pin)
        expected = authority["facts"]
        if expected.keys() != SEMANTIC_FIELDS:
            return Finding("insufficient-evidence", "unresolved-positioning", observed, pins, text_of(element))
        if not _same_json_value(expected, facts):
            return Finding("drift", "positioning-claim-mismatch", observed, pins, text_of(element))
        return None
