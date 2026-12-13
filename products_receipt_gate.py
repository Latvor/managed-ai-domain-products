"""Narrow-tunnel evidence receipt gate: four measured axes, a stated scope, and nothing identifying.

A `narrow-tunnel-receipt/1` document reports how much work crossed one shared delivery surface
in a fixed window, on four axes a buyer can weigh together:

- throughput: `commits` landed in the window and `commits_per_hour`;
- quality: a `value` on a declared `scale` (`min`, `max` and what the scale `meaning` is);
- cost: `metered` token use (`tokens`, `tokens_per_hour`) and `usd_per_hour` at a named `tariff`;
- scope: the `scope` the numbers cover and the `method` notes that produced them.

Rates must agree with their counts over the window, and every number cites a pinned `sources`
record. The receipt is published, so it must stay anonymous: no supplied customer name or slug,
no tenant or customer identifier, no repository or account name field, no source code or source
locator, no contact address and no link off the allowed hosts. Customer names are supplied by the
caller from the tenant registry at run time; none are kept here.
"""

import math
import re
import unicodedata
from collections.abc import Iterable, Iterator, Mapping
from datetime import datetime

from products_page_reading import Smell, ordered

SCHEMA = "narrow-tunnel-receipt/1"
AXES = ("throughput", "quality", "cost", "scope")
RATE_TOLERANCE = 0.01
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
# Field names whose values name who or what was measured rather than how much.
_SINGULAR_IDENTIFYING = frozenset({
    "account", "client", "customer", "org", "organization", "repo", "repository", "tenant",
    "workspace",
})
_PLURAL_IDENTIFYING = frozenset({
    "accounts", "clients", "customers", "orgs", "organizations", "repos", "repositories",
    "tenants", "workspaces",
})
IDENTIFYING_FIELDS = _SINGULAR_IDENTIFYING | _PLURAL_IDENTIFYING
_COUNT_TOKENS = frozenset({"count", "counts", "total", "totals", "num", "number"})
_NON_COUNT_TOKENS = frozenset({"id", "ids", "name", "names", "slug", "slugs", "key", "keys", "handle", "handles"})
_FLAT_IDENTIFYING = frozenset(stem + suffix for stem in _SINGULAR_IDENTIFYING for suffix in _NON_COUNT_TOKENS)
_FIELD_TOKEN = re.compile(r"[A-Z]+(?=[A-Z][a-z]|[^A-Za-z]|$)|[A-Z]?[a-z]+|[0-9]+")
# A tenant or customer named in a key=value, key: value or path form (`tenant: x`, `customers/x`).
_SLUG = re.compile(
    r"\b(?:tenants?|customers?)(?:[\s_.-]?(?:id|slug|name))?\s*[:=/]\s*[\"']?[a-z0-9][\w.-]*", re.IGNORECASE
)
_EXT = r"(?:py|pyi|ts|tsx|js|jsx|mjs|rs|go|java|kt|rb|cs|cpp|cc|c|h|hpp|sql|sh|ps1|swift)"
_CODE = (
    re.compile(r"```"),
    re.compile(r"\b(?:def|class|function|fn|import|const|let|var)\s+[A-Za-z_]\w*\s*[(=:{<]"),
    re.compile(r"=>|[{};]\s*$|^\s*return\s+[\w({\[\'\"]"),
    # A source file inside a path, or any source file cited at a line (`Home.tsx:157`).
    re.compile(rf"(?:[\w.-]+/)+[\w.-]+\.{_EXT}\b|[\w.-]+\.{_EXT}:\d+"),
)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_URL = re.compile(r"(?:^|[\s(\[\"'<]|\b[a-z][a-z0-9+.-]*:)//([^/\s?#:)\"'>]+)", re.IGNORECASE)


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _count(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _agrees(rate: float, count: int, hours: float) -> bool:
    expected = count / hours
    return math.isclose(rate, expected, rel_tol=RATE_TOLERANCE, abs_tol=0.01)


def _window_hours(window: object) -> float | None:
    if not isinstance(window, Mapping):
        return None
    try:
        start, end = (datetime.fromisoformat(str(window[k])) for k in ("start", "end"))
    except (KeyError, ValueError):
        return None
    if start.tzinfo is None or end.tzinfo is None or end <= start:
        return None
    return (end - start).total_seconds() / 3600


def _throughput(axis: Mapping, hours: float | None) -> list[str]:
    commits, rate = axis.get("commits"), axis.get("commits_per_hour")
    if not _count(commits) or not _number(rate) or rate < 0:
        return ["commits and commits_per_hour must be non-negative numbers"]
    if hours is not None and not _agrees(rate, commits, hours):
        return [f"commits_per_hour {rate} disagrees with {commits} commits in {hours:g} h"]
    return []


def _quality(axis: Mapping, _hours: float | None) -> list[str]:
    scale, value = axis.get("scale"), axis.get("value")
    if not isinstance(scale, Mapping) or not _number(scale.get("min")) or not _number(scale.get("max")):
        return ["scale needs numeric min and max"]
    if scale["min"] >= scale["max"] or not _text(scale.get("meaning")):
        return ["scale needs min below max and a stated meaning"]
    if not _number(value) or not scale["min"] <= value <= scale["max"]:
        return [f"value {value!r} is not on the scale {scale['min']}..{scale['max']}"]
    return []


def _cost(axis: Mapping, hours: float | None) -> list[str]:
    if axis.get("metered") is not True:
        return ["tokens are not metered; an estimate is not a receipt"]
    tokens, rate, usd = axis.get("tokens"), axis.get("tokens_per_hour"), axis.get("usd_per_hour")
    if not _count(tokens) or not _number(rate) or rate < 0 or not _number(usd) or usd < 0:
        return ["tokens, tokens_per_hour and usd_per_hour must be non-negative numbers"]
    if not _text(axis.get("tariff")):
        return ["usd_per_hour names no tariff"]
    if hours is not None and not _agrees(rate, tokens, hours):
        return [f"tokens_per_hour {rate} disagrees with {tokens} tokens in {hours:g} h"]
    return []


def _axis_smells(receipt: Mapping, route: str) -> list[Smell]:
    hours = _window_hours(receipt.get("window"))
    smells = [] if hours is not None else [Smell("receipt-invalid", route, "window needs an offset start before its end")]
    for name, check in (("throughput", _throughput), ("quality", _quality), ("cost", _cost)):
        axis = receipt.get(name)
        if not isinstance(axis, Mapping) or not axis:
            smells.append(Smell("receipt-axis-missing", route, f"no {name} axis"))
            continue
        smells += [Smell("receipt-axis-invalid", route, f"{name}: {problem}") for problem in check(axis, hours)]
    method = receipt.get("method")
    if not _text(receipt.get("scope")):
        smells.append(Smell("receipt-axis-missing", route, "no scope note"))
    if not isinstance(method, list) or not method or not all(isinstance(m, str) and m.strip() for m in method):
        smells.append(Smell("receipt-axis-missing", route, "no methodology notes"))
    return smells


def _source_smells(receipt: Mapping, route: str) -> list[Smell]:
    sources = receipt.get("sources")
    if not isinstance(sources, list) or not sources:
        return [Smell("receipt-source-unpinned", route, "cites no source record")]
    smells = []
    for index, source in enumerate(sources):
        pinned = isinstance(source, Mapping) and all(_text(source.get(k)) for k in ("namespace", "id"))
        pinned = pinned and _count(source.get("revision")) and source["revision"] >= 1
        digest = source.get("sha256") if isinstance(source, Mapping) else None
        if not pinned or not (isinstance(digest, str) and _SHA256.fullmatch(digest)):
            smells.append(Smell("receipt-source-unpinned", route, f"sources[{index}] lacks namespace, id, revision or SHA-256"))
    return smells


def _normalize_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    return "".join(ch for ch in normalized if unicodedata.category(ch) != "Cf")


def _field_tokens(field: str) -> tuple[str, ...]:
    return tuple(token.lower() for token in _FIELD_TOKEN.findall(_normalize_text(field)))


def _is_identifying_field(field: str) -> bool:
    tokens = _field_tokens(field)
    return bool(tokens) and any(token in IDENTIFYING_FIELDS or token in _FLAT_IDENTIFYING for token in tokens)


def _allows_count_scalar(field: str) -> bool:
    tokens = _field_tokens(field)
    if not tokens:
        return False
    if len(tokens) == 1:
        return tokens[0] in _PLURAL_IDENTIFYING
    return tokens[-1] in _COUNT_TOKENS and not any(token in _NON_COUNT_TOKENS for token in tokens)


def _walk_values(
    value: object, path: str = "", field: str = "", *, in_list: bool = False
) -> Iterator[tuple[str, str, object, bool]]:
    """Every (path, enclosing field name, scalar or key, in_list) in a JSON value."""
    if isinstance(value, Mapping):
        for key, item in value.items():
            here = f"{path}.{key}" if path else str(key)
            yield here, field, str(key), in_list
            yield from _walk_values(item, here, str(key), in_list=False)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _walk_values(item, f"{path}[{index}]", field, in_list=True)
    elif value is not None:
        yield path, field, value, in_list


def _strings(value: object, path: str = "", field: str = "") -> Iterator[tuple[str, str, str]]:
    """Every (path, enclosing field name, text) in a JSON value; a key belongs to its enclosing field."""
    for here, enclosing, item, _in_list in _walk_values(value, path, field):
        if isinstance(item, str):
            yield here, enclosing, item


def _name_pattern(name: str) -> re.Pattern[str] | None:
    cleaned = _normalize_text(name).strip()
    words = [w for w in re.split(r"[\W_]+", cleaned) if w]
    if not words:
        return None
    return re.compile(r"(?<![A-Za-z0-9])" + r"[\W_]*".join(map(re.escape, words)) + r"(?![A-Za-z0-9])", re.IGNORECASE)


def _anonymity_smells(receipt: Mapping, route: str, customers: Iterable[str], hosts: frozenset[str]) -> list[Smell]:
    names = [(name, pat) for name in customers if (pat := _name_pattern(str(name))) is not None]
    smells = []
    for path, field, item, in_list in _walk_values(receipt):
        if isinstance(item, str):
            if _is_identifying_field(field):
                smells.append(Smell("receipt-identifier-field", route, f"{path} names a {field.lower()}"))
            text = _normalize_text(item)
            smells += [Smell("receipt-customer-leak", route, f"{path} names customer {n!r}") for n, p in names if p.search(text)]
            if slug := _SLUG.search(text):
                smells.append(Smell("receipt-customer-leak", route, f"{path} carries the identifier {slug.group(0)!r}"))
            if any(p.search(line) for p in _CODE for line in text.splitlines()):
                smells.append(Smell("receipt-code-leak", route, f"{path} carries source code or a source locator"))
            if _EMAIL.search(text):
                smells.append(Smell("receipt-contact-leak", route, f"{path} carries a contact address"))
            smells += [
                Smell("receipt-host-leak", route, f"{path} links {host}")
                for host in (h.lower() for h in _URL.findall(text)) if host not in hosts
            ]
        elif _is_identifying_field(field):
            if in_list or not (_count(item) and _allows_count_scalar(field)):
                smells.append(Smell("receipt-identifier-field", route, f"{path} names a {field.lower()}"))
    return smells


def tunnel_receipt_smells(
    receipt: Mapping, *, customers: Iterable[str] = (), allowed_hosts: Iterable[str] = (),
    route: str = "receipt",
) -> tuple[Smell, ...]:
    """Every smell in one narrow-tunnel receipt, reported under `route` (its served path or locator).

    `customers` are the tenant and customer names and slugs to keep out of the receipt, read from
    the tenant registry by the caller. `allowed_hosts` are the hosts a receipt may link (the
    product origin). Returns an empty tuple when the receipt passes.
    """
    if not isinstance(receipt, Mapping):
        raise TypeError("a receipt is a JSON object")
    if isinstance(customers, (str, bytes)):
        raise TypeError("customers must be an iterable of names, not a string")
    if isinstance(allowed_hosts, (str, bytes)):
        raise TypeError("allowed_hosts must be an iterable of hostnames, not a string")
    if receipt.get("schema") != SCHEMA:
        return (Smell("receipt-invalid", route, f"schema is {receipt.get('schema')!r}, not {SCHEMA}"),)
    hosts = frozenset(h.lower() for h in allowed_hosts)
    return ordered([
        *_axis_smells(receipt, route), *_source_smells(receipt, route),
        *_anonymity_smells(receipt, route, customers, hosts),
    ])
