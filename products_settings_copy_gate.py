"""Settings copy-key manifest exporter and static acceptance gates (AC-S9 / AC-AT14 / CK-G1..CK-G4).

Pure, deterministic, tenant-agnostic tooling that:
- Exports a deterministic `communication-content-manifest/1` from a `settings-registry/1` catalogue
  and copy table (`export_settings_copy_manifest`, byte-identical across repeated runs, CK-G2).
- Verifies every catalogue `copy_ref`, `plain`, `explain`, `default.reason` and optional `answer`
  key resolves in the manifest with intact digests (CK-G1, CK-G2).
- Verifies zero product-name literals (brand token passed at call time, never hardcoded), zero
  LB5 per-person billing or retired terms, and zero hardcoded customer slugs/origins (CK-G4).
- Statically scans settings UI component sources for user-facing strings rendered outside
  `copy_ref` lookups (CK-G3).
- Validates A4 `"not offered"` demand payloads carry at most a category and never free text
  (OR-S9).

Nothing here fetches, opens a store, writes files or starts a process.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
import hashlib
import json
import re
from typing import Any

from products_page_reading import Smell, ordered

__all__ = (
    "DEFAULT_LB5_PATTERNS",
    "MANIFEST_FORMAT",
    "SETTINGS_REGISTRY_FORMAT",
    "build_baseline_copy_table",
    "catalogue_copy_keys",
    "demand_payload_smells",
    "export_settings_copy_manifest",
    "settings_component_literal_smells",
    "settings_copy_manifest_smells",
)

MANIFEST_FORMAT = "communication-content-manifest/1"
SETTINGS_REGISTRY_FORMAT = "settings-registry/1"

DEFAULT_LB5_PATTERNS: tuple[str, ...] = (
    r"\bper[\s-]+user\b",
    r"\bper[\s-]+person\b",
    r"\bper[\s-]+member\b",
)

_ORIGIN_RE = re.compile(r"https?://[A-Za-z0-9.-]+(?::\d+)?(?:/[^\s\"'`]*)?", re.IGNORECASE)
_ALLOWED_DEMAND_KEYS = frozenset({"category", "scope", "setting_key", "occurred_at", "count"})
_FORBIDDEN_DEMAND_TEXT_KEYS = frozenset({
    "text",
    "free_text",
    "query",
    "prompt",
    "message",
    "words",
    "input",
    "raw_input",
    "comment",
    "note",
    "description",
    "body",
    "content",
    "user_text",
})

# Static JSX scan helpers for CK-G3
_JSX_ATTR_LITERAL_RE = re.compile(
    r"""\b(?P<attr>label|title|description|placeholder|aria-label|helperText|heading|subheading)\s*=\s*(?:"(?P<dq>[^"]+)"|'(?P<sq>[^']+)'|\{\s*(?:"(?P<bdq>[^"]+)"|'(?P<bsq>[^']+)')\s*\})"""
)
_JSX_TEXT_NODE_RE = re.compile(r">\s*([^<>{}\n]+?)\s*<")
_COPY_REF_CALL_RE = re.compile(
    r"\b(?:copy_ref|copyRef|resolveCopy|getCopy|settingsCopy|t)\s*(?:\(|\[)"
)
_WHITESPACE_OR_PUNCT_RE = re.compile(r"^[\s\W\d_]+$")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical_json_bytes(document: Mapping[str, Any]) -> bytes:
    return (json.dumps(document, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def _whole_word_pattern(term: str) -> re.Pattern[str]:
    parts = [re.escape(part) for part in re.split(r"[\s-]+", term.strip()) if part]
    body = r"[\s-]+".join(parts)
    return re.compile(rf"(?<![A-Za-z0-9]){body}(?![A-Za-z0-9])", re.IGNORECASE)


def catalogue_copy_keys(catalogue: Mapping[str, Any]) -> list[dict[str, str]]:
    """Extract every copy key required by a `settings-registry/1` catalogue in stable order."""
    if not isinstance(catalogue, Mapping) or catalogue.get("format") != SETTINGS_REGISTRY_FORMAT:
        raise ValueError(f"catalogue must have format {SETTINGS_REGISTRY_FORMAT!r}")
    entries = catalogue.get("entries")
    if not isinstance(entries, Sequence) or isinstance(entries, (str, bytes)):
        raise ValueError("catalogue entries must be a sequence")

    rows: list[dict[str, str]] = []
    seen_keys: set[str] = set()
    for entry in entries:
        if not isinstance(entry, Mapping):
            raise ValueError("every catalogue entry must be a mapping")
        setting_key = str(entry.get("key", "")).strip()
        copy_ref = str(entry.get("copy_ref", "")).strip()
        scope = str(entry.get("scope", "")).strip()
        topic = str(entry.get("topic", "")).strip()
        if not setting_key or not copy_ref or not scope:
            raise ValueError(f"catalogue entry missing key/copy_ref/scope: {setting_key!r}")

        slots: list[tuple[str, str]] = []
        plain = entry.get("plain")
        if isinstance(plain, str) and plain.strip():
            slots.append(("label", plain.strip()))
        explain = entry.get("explain")
        if isinstance(explain, str) and explain.strip():
            slots.append(("consequence", explain.strip()))
        default_obj = entry.get("default")
        if isinstance(default_obj, Mapping):
            reason = default_obj.get("reason")
            if isinstance(reason, str) and reason.strip():
                slots.append(("default_reason", reason.strip()))
        answer = entry.get("answer")
        if isinstance(answer, str) and answer.strip():
            slots.append(("answer", answer.strip()))
        if not slots:
            slots.append(("root", copy_ref))

        for slot, key in slots:
            if key in seen_keys:
                continue
            seen_keys.add(key)
            rows.append({
                "key": key,
                "copy_ref": copy_ref,
                "setting_key": setting_key,
                "slot": slot,
                "scope": scope,
                "topic": topic,
            })

    rows.sort(key=lambda r: (r["key"], r["setting_key"], r["slot"]))
    return rows


def build_baseline_copy_table(catalogue: Mapping[str, Any]) -> dict[str, str]:
    """Derive a deterministic, token-neutral baseline copy table from a `settings-registry/1` catalogue.

    Uses only structural metadata (`key`, `scope`, `topic`, `default_reason_basis`, `goals`) with
    zero product-name literals, zero LB5 terms and zero customer origins.
    """
    entries_by_key = {
        str(e["key"]): e
        for e in catalogue.get("entries", [])
        if isinstance(e, Mapping) and "key" in e
    }
    table: dict[str, str] = {}
    for item in catalogue_copy_keys(catalogue):
        entry = entries_by_key[item["setting_key"]]
        leaf = item["setting_key"].rsplit(".", 1)[-1].replace("_", " ").strip()
        label_text = leaf[:1].upper() + leaf[1:] if leaf else item["setting_key"]
        slot = item["slot"]
        if slot == "label":
            table[item["key"]] = label_text
        elif slot == "consequence":
            goals = entry.get("goals")
            if isinstance(goals, Sequence) and not isinstance(goals, (str, bytes)) and goals:
                first_goal = str(goals[0]).strip()
                first_goal = first_goal[:1].upper() + first_goal[1:] if first_goal else label_text
                table[item["key"]] = f"{first_goal} ({item['scope']} scope)."
            else:
                table[item["key"]] = f"Controls {leaf} within {item['scope']} scope."
        elif slot == "default_reason":
            basis = str(entry.get("default_reason_basis") or "").strip()
            table[item["key"]] = basis if basis else f"Default value for {leaf}."
        elif slot == "answer":
            table[item["key"]] = f"Current {leaf} setting for {item['scope']} scope."
        else:
            table[item["key"]] = label_text
    return table


def export_settings_copy_manifest(
    catalogue: Mapping[str, Any],
    copy_table: Mapping[str, str],
    *,
    source_pin: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], bytes, str]:
    """Export a deterministic `communication-content-manifest/1` for ETL ingestion.

    Returns `(manifest, canonical_bytes, manifest_sha256)`. Two exports of the same
    catalogue and copy table are byte-identical (`CK-G2`).
    """
    key_rows = catalogue_copy_keys(catalogue)
    items: list[dict[str, Any]] = []
    for row in key_rows:
        key = row["key"]
        raw = copy_table.get(key)
        if isinstance(raw, str) and raw.strip():
            source_string: str | None = raw.strip()
            digest: str | None = _sha256_bytes(source_string.encode("utf-8"))
        else:
            source_string = None
            digest = None
        items.append({
            "key": key,
            "copy_ref": row["copy_ref"],
            "setting_key": row["setting_key"],
            "slot": row["slot"],
            "scope": row["scope"],
            "topic": row["topic"],
            "source_string": source_string,
            "digest": digest,
        })

    manifest_body: dict[str, Any] = {
        "format": MANIFEST_FORMAT,
        "authority": str(catalogue.get("authority", "")),
        "registry_edition": str(catalogue.get("registry_edition", "")),
        "entry_count": len(catalogue.get("entries", [])),
        "key_count": len(items),
        "items": items,
    }
    if source_pin is not None:
        manifest_body["source_pin"] = dict(source_pin)

    canonical_bytes = _canonical_json_bytes(manifest_body)
    manifest_sha256 = _sha256_bytes(canonical_bytes)
    manifest = dict(manifest_body)
    manifest["manifest_sha256"] = manifest_sha256
    full_bytes = _canonical_json_bytes(manifest)
    return manifest, full_bytes, _sha256_bytes(full_bytes)


def settings_copy_manifest_smells(
    catalogue: Mapping[str, Any],
    manifest: Mapping[str, Any],
    *,
    brand_token: str | None = None,
    retired_names: Iterable[str] = (),
    forbidden_terms: Iterable[str] = (),
    forbidden_origins: Iterable[str] = (),
    allowlist_origins: Iterable[str] = (),
    route: str = "settings-copy-manifest",
) -> tuple[Smell, ...]:
    """Check CK-G1 (0 unresolved copy_ref), CK-G2 (digest integrity) and CK-G4 (0 literals/LB5/origins)."""
    smells: list[Smell] = []
    if not isinstance(manifest, Mapping) or manifest.get("format") != MANIFEST_FORMAT:
        return (Smell("settings-copy-invalid-manifest", route, f"expected format {MANIFEST_FORMAT}"),)

    items = manifest.get("items")
    if not isinstance(items, Sequence) or isinstance(items, (str, bytes)):
        return (Smell("settings-copy-invalid-manifest", route, "manifest items must be a sequence"),)

    by_key: dict[str, Mapping[str, Any]] = {}
    for item in items:
        if not isinstance(item, Mapping) or not isinstance(item.get("key"), str):
            smells.append(Smell("settings-copy-invalid-manifest", route, "manifest item missing string key"))
            continue
        key = item["key"]
        if key in by_key:
            smells.append(Smell("settings-copy-duplicate-key", route, f"duplicate key {key}"))
        by_key[key] = item

    # Verify manifest_sha256 matches canonical body if present
    declared_sha = manifest.get("manifest_sha256")
    if declared_sha is not None:
        body_without_sha = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
        expected_sha = _sha256_bytes(_canonical_json_bytes(body_without_sha))
        if declared_sha != expected_sha:
            smells.append(
                Smell(
                    "settings-copy-digest-mismatch",
                    route,
                    f"manifest_sha256 {declared_sha} differs from canonical {expected_sha}",
                )
            )

    # CK-G1: Every required catalogue copy key resolves with non-empty source string and valid digest
    required_rows = catalogue_copy_keys(catalogue)
    for row in required_rows:
        key = row["key"]
        item = by_key.get(key)
        if item is None:
            smells.append(Smell("settings-copy-unresolved", route, f"missing manifest key {key}"))
            continue
        source_string = item.get("source_string")
        digest = item.get("digest")
        if not isinstance(source_string, str) or not source_string.strip():
            smells.append(Smell("settings-copy-unresolved", route, f"empty source_string for {key}"))
            continue
        expected_item_sha = _sha256_bytes(source_string.encode("utf-8"))
        if digest != expected_item_sha:
            smells.append(
                Smell(
                    "settings-copy-digest-mismatch",
                    route,
                    f"item digest mismatch for {key}: {digest!r} != {expected_item_sha!r}",
                )
            )

    # CK-G4: 0 product-name literals, 0 retired/LB5 terms, 0 customer slugs or origins
    brand_patterns = [_whole_word_pattern(brand_token)] if brand_token and brand_token.strip() else []
    retired_patterns = [_whole_word_pattern(name) for name in retired_names if name and name.strip()]
    lb5_patterns = [re.compile(pat, re.IGNORECASE) for pat in DEFAULT_LB5_PATTERNS]
    lb5_patterns.extend(_whole_word_pattern(term) for term in forbidden_terms if term and term.strip())
    origin_patterns = [_whole_word_pattern(orig) for orig in forbidden_origins if orig and orig.strip()]
    allowed_origins = {o.casefold() for o in allowlist_origins}

    for key in sorted(by_key):
        text = by_key[key].get("source_string")
        if not isinstance(text, str) or not text:
            continue
        for pat in brand_patterns:
            if pat.search(text):
                smells.append(
                    Smell("settings-copy-brand-literal", route, f"{key} embeds brand literal {brand_token!r}")
                )
        for pat in retired_patterns:
            match = pat.search(text)
            if match:
                smells.append(
                    Smell("settings-copy-retired-name", route, f"{key} contains retired name {match.group(0)!r}")
                )
        for pat in lb5_patterns:
            match = pat.search(text)
            if match:
                smells.append(
                    Smell("settings-copy-lb5-term", route, f"{key} contains forbidden term {match.group(0)!r}")
                )
        for match in _ORIGIN_RE.finditer(text):
            found = match.group(0)
            if found.casefold() not in allowed_origins:
                smells.append(Smell("settings-copy-origin-literal", route, f"{key} contains origin {found!r}"))
        for pat in origin_patterns:
            match = pat.search(text)
            if match:
                smells.append(
                    Smell("settings-copy-origin-literal", route, f"{key} contains customer slug/origin {match.group(0)!r}")
                )

    return ordered(smells)


def settings_component_literal_smells(
    sources: Mapping[str, str],
) -> tuple[Smell, ...]:
    """Static scan (CK-G3): flag user-facing settings strings rendered outside `copy_ref` lookups."""
    smells: list[Smell] = []
    for relpath in sorted(sources):
        code = sources[relpath]
        if not isinstance(code, str):
            continue
        for match in _JSX_ATTR_LITERAL_RE.finditer(code):
            val = next(g for g in (match.group("dq"), match.group("sq"), match.group("bdq"), match.group("bsq")) if g is not None)
            if not _WHITESPACE_OR_PUNCT_RE.fullmatch(val):
                smells.append(
                    Smell(
                        "settings-component-literal-string",
                        relpath,
                        f"attribute {match.group('attr')} renders literal {val!r} outside copy_ref",
                    )
                )
        for match in _JSX_TEXT_NODE_RE.finditer(code):
            text = match.group(1).strip()
            if not text or _WHITESPACE_OR_PUNCT_RE.fullmatch(text):
                continue
            if _COPY_REF_CALL_RE.search(text):
                continue
            smells.append(
                Smell(
                    "settings-component-literal-string",
                    relpath,
                    f"text node renders literal {text!r} outside copy_ref",
                )
            )
    return ordered(smells)


def demand_payload_smells(
    payload: Mapping[str, Any],
    *,
    allowed_categories: Iterable[str] | None = None,
    route: str = "a4-demand",
) -> tuple[Smell, ...]:
    """Validate an A4 'not offered' demand payload carries at most a category and never free text (OR-S9)."""
    if not isinstance(payload, Mapping):
        return (Smell("settings-demand-invalid", route, "demand payload must be a mapping"),)
    smells: list[Smell] = []
    category = payload.get("category")
    if not isinstance(category, str) or not category.strip():
        smells.append(Smell("settings-demand-missing-category", route, "demand payload requires a non-empty category"))
    elif allowed_categories is not None and category not in set(allowed_categories):
        smells.append(Smell("settings-demand-unknown-category", route, f"unknown demand category {category!r}"))

    for key in sorted(payload.keys()):
        if key in _FORBIDDEN_DEMAND_TEXT_KEYS or key not in _ALLOWED_DEMAND_KEYS:
            smells.append(
                Smell("settings-demand-free-text", route, f"forbidden/free-text property {key!r} in A4 demand payload")
            )
    return ordered(smells)
