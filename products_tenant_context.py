"""Tenant Brand & Product Domain Context: what one workspace's mounted domains say about it.

The Products gates keep no tenant's product names, marks, vocabulary, sign-in platforms or canvas
markup. Each gate judges a tenant's captured surfaces against a `TenantContext` that
`discover_tenant_context(records)` folds from the active typed records the receiver reads from
that tenant's own mounted domains:

- `products-living-product` (products): a product, its names, its lifecycle `status` (`living`,
  `retired` or `rejected`), the brand mark it draws, the sign-in providers it supports and, while
  living, the measured evidence that it is served;
- `products-brand-mark` (branding): a living mark by the path data it draws, or a retired mark by
  its element ids, its names and SHA-256 digests of its normalised path data;
- `products-copy-rule` (communication): retired terms, internal working vocabulary, internal
  record-id patterns, retired interface chrome, retired positioning lines and refused framings;
- `products-positioning` (communication): the pillars a positioned page must show;
- `products-auth-profile` (products): the identity platforms the tenant runs behind, with the
  login chrome they leave behind, and the provider slugs its sign-in links use;
- `products-canvas-markup` (presentation): the class names of the tenant's canvas markup and the
  route that serves it.

A record published inside a coordination `cw-decision` is read from its
`provenance.domain_record`, as Products evidence records are. Discovery reads only the records it
is given and checks they agree: a living product cites evidence and names a living mark, and no
fact is stated twice. Nothing here fetches, opens a store or starts a process.
Use Managed AI Information 0.5.2 or newer with this module.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from products_wire import decode_domain_record, mapping_text, mapping_text_list

LIVING_PRODUCT = "products-living-product"
BRAND_MARK = "products-brand-mark"
COPY_RULE = "products-copy-rule"
POSITIONING = "products-positioning"
AUTH_PROFILE = "products-auth-profile"
CANVAS_MARKUP = "products-canvas-markup"
KINDS = (LIVING_PRODUCT, BRAND_MARK, COPY_RULE, POSITIONING, AUTH_PROFILE, CANVAS_MARKUP)
PRODUCT_STATUSES = ("living", "retired", "rejected")
MARK_STATUSES = ("living", "retired")
PHRASE_USES = ("retired-term", "internal-vocabulary", "retired-chrome", "retired-positioning")
PATTERN_USES = ("internal-id", "refused-framing")
CANVAS_PARTS = ("root", "stage", "layer", "island", "intent_float", "zoom", "connectivity", "header")
REASONS = frozenset({
    "invalid-fact", "duplicate-fact", "unproven-product", "unknown-mark", "unknown-product",
    "missing-canvas-markup",
})
_SHA256 = re.compile(r"^[0-9a-f]{64}$")

Phrase = tuple[str, ...]


class TenantContextError(ValueError):
    """The discovered records cannot form one coherent context; `reason` names the typed cause."""

    def __init__(self, reason: str, subject: str) -> None:
        if reason not in REASONS:
            raise ValueError(f"unknown tenant context reason: {reason}")
        super().__init__(f"{reason}: {subject}")
        self.reason = reason
        self.subject = subject


@dataclass(frozen=True, slots=True)
class TenantProduct:
    """One product of the tenant, with the names a reader may see and the facts it is judged by."""

    product_id: str
    display_name: str
    status: str
    aliases: tuple[str, ...] = ()
    mark_id: str | None = None
    enabled_providers: tuple[str, ...] = ()
    evidence: tuple[tuple[str, str, str], ...] = ()

    @property
    def names(self) -> tuple[str, ...]:
        return (self.display_name, *self.aliases)

    @property
    def living(self) -> bool:
        return self.status == "living"


@dataclass(frozen=True, slots=True)
class BrandMark:
    """A living mark is known by the path data it draws; a retired one by ids, names and digests."""

    mark_id: str
    status: str
    names: tuple[str, ...] = ()
    paths: tuple[str, ...] = ()
    path_sha256: frozenset[str] = frozenset()
    element_ids: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        return self.names[0] if self.names else self.mark_id


@dataclass(frozen=True, slots=True)
class IdentityPlatform:
    """An identity platform the tenant runs behind: its name and the login chrome it leaves."""

    name: str
    chrome: tuple[re.Pattern[str], ...] = ()


@dataclass(frozen=True, slots=True)
class Pillar:
    """A positioning pillar: each facet is shown when one of its patterns matches whole words."""

    name: str
    facets: tuple[tuple[str, re.Pattern[str]], ...]


@dataclass(frozen=True, slots=True)
class CanvasMarkup:
    """Class names of the tenant's canvas markup, and the route that serves the canvas."""

    route: str
    root: str
    stage: str
    layer: str
    island: str
    intent_float: str
    zoom: str
    connectivity: str
    header: str


@dataclass(frozen=True, slots=True)
class TenantContext:
    """Everything the gates may know about one tenant, discovered from its mounted domains."""

    products: tuple[TenantProduct, ...] = ()
    marks: tuple[BrandMark, ...] = ()
    retired_terms: tuple[Phrase, ...] = ()
    internal_vocabulary: tuple[Phrase, ...] = ()
    retired_chrome: tuple[Phrase, ...] = ()
    retired_lines: tuple[Phrase, ...] = ()
    internal_ids: tuple[re.Pattern[str], ...] = ()
    refused_framings: tuple[re.Pattern[str], ...] = ()
    pillars: tuple[Pillar, ...] = ()
    identity_platforms: tuple[IdentityPlatform, ...] = ()
    provider_slugs: frozenset[str] = frozenset()
    canvas: CanvasMarkup | None = None
    sources: tuple[str, ...] = field(default=(), compare=False)

    @property
    def retired_names(self) -> tuple[Phrase, ...]:
        """Every name of a retired or rejected product, as words."""
        return tuple(tuple(n.split()) for p in self.products if not p.living for n in p.names)

    def product(self, product_id: str) -> TenantProduct:
        """The living product with this id; a retired, rejected or unknown one is refused."""
        found = next((p for p in self.products if p.product_id == product_id), None)
        if found is None or not found.living:
            raise TenantContextError("unknown-product", f"{product_id} is not a living product of this tenant")
        return found

    def living_product_named(self, name: str) -> TenantProduct | None:
        key = name.casefold().strip()
        return next((p for p in self.products if p.living and key in {n.casefold() for n in p.names}), None)

    def mark(self, mark_id: str) -> BrandMark:
        found = next((m for m in self.marks if m.mark_id == mark_id), None)
        if found is None:
            raise TenantContextError("unknown-mark", mark_id)
        return found

    @property
    def living_marks(self) -> tuple[BrandMark, ...]:
        return tuple(m for m in self.marks if m.status == "living")

    @property
    def retired_marks(self) -> tuple[BrandMark, ...]:
        return tuple(m for m in self.marks if m.status == "retired")

    def require_canvas(self) -> CanvasMarkup:
        if self.canvas is None:
            raise TenantContextError("missing-canvas-markup", "no products-canvas-markup record was discovered")
        return self.canvas


def _fail(subject: str, problem: str) -> TenantContextError:
    return TenantContextError("invalid-fact", f"{subject}: {problem}")


def _text(content: Mapping, key: str, subject: str, *, optional: bool = False) -> str | None:
    return mapping_text(content, key, optional=optional, invalid=lambda problem: _fail(subject, problem))


def _texts(content: Mapping, key: str, subject: str) -> tuple[str, ...]:
    return mapping_text_list(content, key, invalid=lambda problem: _fail(subject, problem))


def _phrases(content: Mapping, subject: str) -> tuple[Phrase, ...]:
    value = content.get("phrases", [])
    if not isinstance(value, list):
        raise _fail(subject, "phrases must be a list of word lists")
    phrases = []
    for words in value:
        if not isinstance(words, list) or not words or not all(isinstance(w, str) and w.strip() and not re.search(r"\s", w.strip()) for w in words):
            raise _fail(subject, "each phrase is a non-empty list of single words")
        phrases.append(tuple(w.strip() for w in words))
    return tuple(phrases)


def _pattern(source: str, subject: str, flags: int = 0) -> re.Pattern[str]:
    try:
        return re.compile(source, flags)
    except re.error as exc:
        raise _fail(subject, f"pattern {source!r} does not compile: {exc}") from exc


def _evidence(content: Mapping, subject: str) -> tuple[tuple[str, str, str], ...]:
    rows = content.get("evidence", [])
    if not isinstance(rows, list):
        raise _fail(subject, "evidence must be a list")
    found = []
    for row in rows:
        if not isinstance(row, Mapping) or not all(isinstance(row.get(k), str) and row[k].strip() for k in ("scope", "occurrence")):
            raise _fail(subject, "each evidence entry names a scope and an occurrence")
        if not _SHA256.match(str(row.get("sha256", ""))):
            raise _fail(subject, "each evidence entry pins a SHA-256 digest")
        found.append((row["scope"], row["occurrence"], row["sha256"]))
    return tuple(found)


def _status(content: Mapping, allowed: tuple[str, ...], subject: str) -> str:
    status = content.get("status")
    if status not in allowed:
        raise _fail(subject, f"status must be one of {', '.join(allowed)}")
    return status


def _product(content: Mapping, subject: str) -> TenantProduct:
    status = _status(content, PRODUCT_STATUSES, subject)
    product = TenantProduct(
        product_id=_text(content, "product_id", subject), display_name=_text(content, "display_name", subject),
        status=status, aliases=_texts(content, "aliases", subject),
        mark_id=_text(content, "mark_id", subject, optional=True),
        enabled_providers=_texts(content, "enabled_providers", subject), evidence=_evidence(content, subject),
    )
    if product.living and not product.evidence:
        raise TenantContextError("unproven-product", f"{product.product_id} is living but cites no measured evidence")
    return product


def _mark(content: Mapping, subject: str) -> BrandMark:
    status = _status(content, MARK_STATUSES, subject)
    digests = _texts(content, "path_sha256", subject)
    if not all(_SHA256.match(d) for d in digests):
        raise _fail(subject, "path_sha256 holds SHA-256 digests")
    mark = BrandMark(
        mark_id=_text(content, "mark_id", subject), status=status, names=_texts(content, "names", subject),
        paths=_texts(content, "paths", subject), path_sha256=frozenset(digests),
        element_ids=_texts(content, "element_ids", subject),
    )
    if status == "living" and not mark.paths:
        raise _fail(subject, "a living mark names the path data it draws")
    if status == "retired" and not (mark.path_sha256 or mark.element_ids or mark.names):
        raise _fail(subject, "a retired mark is known by digests, element ids or names")
    return mark


def _pillars(content: Mapping, subject: str) -> tuple[Pillar, ...]:
    rows = content.get("pillars")
    if not isinstance(rows, list) or not rows:
        raise _fail(subject, "pillars must be a non-empty list")
    pillars = []
    for row in rows:
        facets = row.get("facets") if isinstance(row, Mapping) else None
        if not isinstance(facets, Mapping) or not facets:
            raise _fail(subject, "each pillar names its facets")
        compiled = []
        for facet, sources in facets.items():
            alternatives = _texts({"facet": sources}, "facet", f"{subject} {facet}")
            if not alternatives:
                raise _fail(subject, f"facet {facet} lists no pattern")
            body = "|".join(f"(?:{s})" for s in alternatives)
            compiled.append((str(facet), _pattern(rf"(?<![A-Za-z0-9])(?:{body})(?![A-Za-z0-9])", subject, re.IGNORECASE)))
        pillars.append(Pillar(_text(row, "pillar", subject), tuple(compiled)))
    return tuple(pillars)


def _platforms(content: Mapping, subject: str) -> tuple[IdentityPlatform, ...]:
    rows = content.get("identity_platforms", [])
    if not isinstance(rows, list) or not all(isinstance(r, Mapping) for r in rows):
        raise _fail(subject, "identity_platforms must be a list of objects")
    return tuple(
        IdentityPlatform(
            _text(row, "name", subject),
            tuple(_pattern(p, subject) for p in _texts(row, "chrome_patterns", subject)),
        )
        for row in rows
    )


def _canvas(content: Mapping, subject: str) -> CanvasMarkup:
    classes = content.get("classes")
    if not isinstance(classes, Mapping) or set(classes) != set(CANVAS_PARTS):
        raise _fail(subject, f"classes names exactly {', '.join(CANVAS_PARTS)}")
    names = {part: _text(classes, part, subject) for part in CANVAS_PARTS}
    if any(re.search(r"\s", n) for n in names.values()) or len(set(names.values())) != len(names):
        raise _fail(subject, "canvas classes are distinct single class names")
    route = _text(content, "route", subject)
    if not route.startswith("/"):
        raise _fail(subject, "route is a path")
    return CanvasMarkup(route=route, **names)


def domain_record(record: Mapping) -> Mapping | None:
    """The typed tenant record a record carries, directly or inside a `cw-decision`; else None."""
    return decode_domain_record(record, KINDS)


class _Facts:
    """Discovered facts by kind; a key stated twice is refused rather than silently overridden."""

    def __init__(self) -> None:
        self.products: dict[str, TenantProduct] = {}
        self.marks: dict[str, BrandMark] = {}
        self.phrases: dict[str, list[Phrase]] = {use: [] for use in PHRASE_USES}
        self.patterns: dict[str, list[re.Pattern[str]]] = {use: [] for use in PATTERN_USES}
        self.pillars: dict[str, Pillar] = {}
        self.platforms: dict[str, IdentityPlatform] = {}
        self.slugs: set[str] = set()
        self.canvas: CanvasMarkup | None = None
        self.sources: list[str] = []

    @staticmethod
    def _once(table: dict, key: str, value, subject: str) -> None:
        if key in table:
            raise TenantContextError("duplicate-fact", f"{subject} restates {key}")
        table[key] = value

    def add(self, kind: str, content: Mapping, subject: str) -> None:
        if content.get("format") != f"{kind}/1":
            raise _fail(subject, f"format must be {kind}/1")
        if kind == LIVING_PRODUCT:
            product = _product(content, subject)
            self._once(self.products, product.product_id.casefold(), product, subject)
        elif kind == BRAND_MARK:
            mark = _mark(content, subject)
            self._once(self.marks, mark.mark_id.casefold(), mark, subject)
        elif kind == COPY_RULE:
            self._rule(content, subject)
        elif kind == POSITIONING:
            for pillar in _pillars(content, subject):
                self._once(self.pillars, pillar.name, pillar, subject)
        elif kind == AUTH_PROFILE:
            for platform in _platforms(content, subject):
                self._once(self.platforms, platform.name.casefold(), platform, subject)
            self.slugs |= {s.lower() for s in _texts(content, "provider_slugs", subject)}
        else:
            if self.canvas is not None:
                raise TenantContextError("duplicate-fact", f"{subject} restates the canvas markup")
            self.canvas = _canvas(content, subject)
        self.sources.append(subject)

    def _rule(self, content: Mapping, subject: str) -> None:
        use = content.get("use")
        if use in PHRASE_USES:
            phrases = _phrases(content, subject)
            if not phrases or content.get("patterns"):
                raise _fail(subject, f"a {use} rule lists phrases only")
            self.phrases[use] += phrases
        elif use in PATTERN_USES:
            patterns = _texts(content, "patterns", subject)
            if not patterns or content.get("phrases"):
                raise _fail(subject, f"a {use} rule lists patterns only")
            flags = re.IGNORECASE if use == "refused-framing" else 0
            self.patterns[use] += [_pattern(p, subject, flags) for p in patterns]
        else:
            raise _fail(subject, f"use must be one of {', '.join(PHRASE_USES + PATTERN_USES)}")

    def context(self) -> TenantContext:
        for product in self.products.values():
            if product.living and product.mark_id is not None:
                mark = self.marks.get(product.mark_id.casefold())
                if mark is None or mark.status != "living":
                    raise TenantContextError("unknown-mark", f"{product.product_id} draws {product.mark_id}, which is not a living mark")
        return TenantContext(
            products=tuple(self.products[k] for k in sorted(self.products)),
            marks=tuple(self.marks[k] for k in sorted(self.marks)),
            retired_terms=_unique(self.phrases["retired-term"]),
            internal_vocabulary=_unique(self.phrases["internal-vocabulary"]),
            retired_chrome=_unique(self.phrases["retired-chrome"]),
            retired_lines=_unique(self.phrases["retired-positioning"]),
            internal_ids=tuple(self.patterns["internal-id"]),
            refused_framings=tuple(self.patterns["refused-framing"]),
            pillars=tuple(self.pillars[k] for k in sorted(self.pillars)),
            identity_platforms=tuple(self.platforms[k] for k in sorted(self.platforms)),
            provider_slugs=frozenset(self.slugs),
            canvas=self.canvas,
            sources=tuple(sorted(self.sources)),
        )


def _unique(phrases: list[Phrase]) -> tuple[Phrase, ...]:
    return tuple(dict.fromkeys(phrases))


def discover_tenant_context(records: Iterable[Mapping]) -> TenantContext:
    """Fold the active typed tenant records from a workspace's mounted domains into one context.

    `records` is the bounded record set the receiver read from the tenant's mounted branding,
    communication, products and presentation domains. Inactive records and records of other kinds
    are skipped. Raises `TenantContextError` when the records do not agree.
    """
    facts = _Facts()
    for record in records:
        if not isinstance(record, Mapping) or record.get("active", True) is not True:
            continue
        typed = domain_record(record)
        if typed is None:
            continue
        content = typed.get("content")
        subject = str(record.get("id") or typed["kind"])
        if not isinstance(content, Mapping):
            raise _fail(subject, "content must be an object")
        facts.add(typed["kind"], content, subject)
    return facts.context()


def load_tenant_context_fixture(path: object, *, require_non_empty: bool = True) -> TenantContext:
    """Load and validate an explicit tenant context fixture JSON file (fail-closed)."""
    import json
    from pathlib import Path

    fixture = Path(path) if not isinstance(path, Path) else path
    if not fixture.exists() or fixture.is_symlink() or not fixture.is_file():
        raise TenantContextError("invalid-fact", f"tenant context fixture missing: {fixture}")
    try:
        raw = json.loads(fixture.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TenantContextError("invalid-fact", f"unreadable tenant context fixture: {exc}") from None
    records = raw.get("records") if isinstance(raw, Mapping) else raw
    if not isinstance(records, list) or (require_non_empty and len(records) == 0):
        raise TenantContextError("invalid-fact", "tenant context fixture must contain a non-empty records list")
    ctx = discover_tenant_context(records)
    if require_non_empty and not ctx.sources:
        raise TenantContextError("invalid-fact", "tenant context fixture yielded zero active domain records")
    return ctx
