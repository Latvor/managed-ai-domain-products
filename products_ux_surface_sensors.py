#!/usr/bin/env python3
"""Deterministic Tier-0 UX surface, async error-sink, and agent-spec sensors (U1 & U4).

Implements two domain-agnostic, zero-LLM-cost deterministic sensors bound to
``products-sensor-binding/1``:
- ``U1_async_error_sink_and_uncancelled_fetch``:
  - ``U1a_unhandled_clipboard_promise``: ``navigator.clipboard.writeText(...).then(...)``
    without a rejection handler (``.catch(...)`` or second ``.then(ok, err)`` callback).
  - ``U1b_silent_promise_catch_swallow``: ``.catch(() => undefined)`` or
    ``.catch(() => {})`` swallowing async fetch/poll failures inside UI components,
    excluding best-effort logout/sign-out calls followed by a navigation redirect.
  - ``U1c_effect_bool_guard_without_abort_controller``: ``useEffect`` async query
    relying solely on a mutable boolean flag without ``AbortController``/``AbortSignal``.
- ``U4_surface_copy_and_agent_spec_conservation``:
  - ``U4a_always_apply_rule_bloat``: ``.mdc`` agent rule with ``alwaysApply: true``
    exceeding 1024 UTF-8 bytes.
  - ``U4b_cross_surface_enum_count_drift`` & ``U4b_overclaimed_metric_count``:
    cross-document bulleted ``snake_case`` enum set drift or numeric overclaims.
  - ``U4c_hardcoded_placeholder_api_key_in_mcp_json`` &
    ``U4c_split_brand_origin_sprawl``: hardcoded literal placeholders in MCP JSON
    configs and non-vendor product route sprawl across multiple domains.
  - ``U4d_template_skeleton_copy_leak``: literal template placeholder copy leaked
    into public surfaces.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from products_sensor_discovery_binding import (
    BINDING_FORMAT,
    BUILTIN_TIER0_UX_SURFACE_SENSORS,
)

sys.dont_write_bytecode = True

SCAN_FORMAT = "products-ux-surface-scan/1"
U1_SENSOR_ID = "U1_async_error_sink_and_uncancelled_fetch"
U4_SENSOR_ID = "U4_surface_copy_and_agent_spec_conservation"

MAX_ALWAYS_APPLY_RULE_BYTES = 1024
MIN_ENUM_ITEMS = 10
ENUM_JACCARD_MIN = 0.40
ENUM_JACCARD_MAX = 0.98

SKIP_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        "node_modules",
        ".next",
        "target",
        "dist",
        "build",
        ".venv",
        ".venv2",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        "coverage",
        "vendor",
        "out",
        ".turbo",
        "storybook-static",
        "testdata",
        "fixtures",
        "tests",
        "test",
    }
)

WELL_KNOWN_EXTERNAL_DOMAINS: frozenset[str] = frozenset(
    {
        "github.com",
        "githubusercontent.com",
        "npmjs.com",
        "npmjs.org",
        "nodejs.org",
        "anthropic.com",
        "openai.com",
        "google.com",
        "googleapis.com",
        "microsoft.com",
        "w3.org",
        "mozilla.org",
        "reactjs.org",
        "react.dev",
        "nextjs.org",
        "vercel.com",
        "tailwindcss.com",
        "radix-ui.com",
        "lucide.dev",
        "cloudflare.com",
        "stripe.com",
        "datadoghq.com",
        "sentry.io",
        "postgresql.org",
        "docker.com",
        "kubernetes.io",
        "json-schema.org",
        "semver.org",
        "spdx.org",
        "ietf.org",
        "rfc-editor.org",
        "example.com",
        "example.org",
        "localhost",
        "127.0.0.1",
        "openrouter.ai",
        "cursor.com",
        "cursor.sh",
        "anthropic.dev",
        "claude.ai",
        "chatgpt.com",
        "x.com",
        "twitter.com",
        "linkedin.com",
        "youtube.com",
        "discord.gg",
        "discord.com",
        "slack.com",
        "youtube-nocookie.com",
        "fonts.googleapis.com",
        "fonts.gstatic.com",
        "cdn.jsdelivr.net",
        "unpkg.com",
        "esm.sh",
        "pypi.org",
        "crates.io",
        "docs.rs",
        "pkg.go.dev",
        "golang.org",
        "go.dev",
        "python.org",
        "rust-lang.org",
    }
)

_CLIPBOARD_THEN_RE = re.compile(
    r"navigator\.clipboard\.writeText\s*\([^)]*\)\s*\.then\s*\("
)
_SILENT_CATCH_RE = re.compile(
    r"\.catch\s*\(\s*\(\s*\)\s*=>\s*(?:undefined|\{\s*\})\s*\)"
)
_ASYNC_FETCH_CTX_RE = re.compile(
    r"\b(fetch|api\.|dataSource\.|list\(|get\(|load\(|poll|status\()"
)
_LOGOUT_CALL_RE = re.compile(r"\b(?:logout|logOut|signOut|signout)\s*\(")
_REDIRECT_AFTER_RE = re.compile(
    r"\b(?:router\.(?:replace|push)|navigate\s*\(|(?:window\.)?location\.(?:assign|replace|href))\b"
)
_USE_EFFECT_RE = re.compile(r"useEffect\s*\(\s*\(\s*\)\s*=>\s*\{")
_BOOL_GUARD_RE = re.compile(
    r"\blet\s+(isCurrent|cancelled|canceled|active|mounted|alive)\s*=\s*(true|false)\b"
)
_EFFECT_ASYNC_RE = re.compile(
    r"\b(fetch\s*\(|load\s*\(|api\.\w+\.\w+\s*\(|dataSource\.\w+\s*\()"
)
_CLEANUP_FLIP_RE = re.compile(
    r"return\s*\(\s*\)\s*=>\s*\{[^}]*(isCurrent|cancelled|canceled|active|mounted|alive)\s*=\s*(true|false)",
    re.S,
)
_ABORT_SIGNAL_RE = re.compile(r"\b(AbortController|AbortSignal|\.abort\s*\(|signal\b)")
_ALWAYS_APPLY_RE = re.compile(r"(?m)^alwaysApply\s*:\s*true\s*$")
_PLACEHOLDER_KEY_RE = re.compile(
    r'"(?:X-API-Key|Authorization|api_key|apiKey)"\s*:\s*"(YOUR_[A-Z0-9_]+|REPLACE_[A-Z0-9_]+)"'
)
_SKELETON_LEAK_RE = re.compile(
    r"(Skeleton group placeholder|Lorem ipsum dolor sit amet)", re.I
)
_UNCONDITIONAL_BADGE_OK_RE = re.compile(
    r"<[a-zA-Z0-9]+\b[^>]*\bclass(?:Name)?\s*=\s*[\"'][^\"']*\bbadge-ok\b[^\"']*[\"'][^>]*>"
    r"\s*([A-Z][A-Za-z0-9 /\-]{1,40})\s*</[a-zA-Z0-9]+>",
)
_STATIC_STATE_CLAIM_RE = re.compile(
    r"(?:>|[\"'])\s*("
    r"All scopes currently run at default"
    r"|confirmed from the shared wiring authority"
    r"|Release provenance unavailable"
    r")\s*(?:<|[\"'])",
    re.I,
)
_CONDITIONAL_GUARD_RE = re.compile(r"(\?\s*$|\&\&\s*$|\bif\s*\([^)]*\)\s*\{?\s*$)")
_BULLET_ENUM_RE = re.compile(r"(?m)^\s*[-*]\s+`([a-z][a-z0-9]*(?:_[a-z0-9]+)+)`")
_METRIC_CLAIM_RE = re.compile(r"\b(\d+)\+\s+(?:other\s+)?metrics\b", re.I)
_ROUTE_URL_RE = re.compile(
    r"https://([a-z0-9.-]+)(/(?:start|mcp|sign-up|pricing|docs)\b)", re.I
)


def _line_number(text: str, offset: int) -> int:
    return text[:offset].count("\n") + 1


def _scan_balanced(text: str, start: int, open_ch: str, close_ch: str) -> tuple[int, bool]:
    """Return closing index of balanced delimiter and whether a top-level comma appeared."""
    depth = 0
    has_top_comma = False
    idx = start
    limit = len(text)
    while idx < limit:
        ch = text[idx]
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return idx, has_top_comma
        elif ch == "," and depth == 1:
            has_top_comma = True
        idx += 1
    return limit - 1, has_top_comma


def _detect_u1a_clipboard(text: str) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    for match in _CLIPBOARD_THEN_RE.finditer(text):
        end_idx, has_second_cb = _scan_balanced(text, match.end() - 1, "(", ")")
        tail = text[end_idx + 1 : end_idx + 40].lstrip()
        if not has_second_cb and not tail.startswith(".catch("):
            hits.append(
                {
                    "detail": "navigator.clipboard.writeText(...).then(...) lacks .catch() error handler",
                    "line": _line_number(text, match.start()),
                    "sensor": U1_SENSOR_ID,
                    "sub": "U1a_unhandled_clipboard_promise",
                }
            )
    return hits


def _is_best_effort_logout_redirect(text: str, start: int, end: int) -> bool:
    before = text[max(0, start - 160) : start]
    after = text[end : min(len(text), end + 240)]
    return bool(_LOGOUT_CALL_RE.search(before) and _REDIRECT_AFTER_RE.search(after))


def _detect_u1b_silent_catch(text: str, rel: str) -> list[dict[str, Any]]:
    if not rel.endswith((".tsx", ".jsx")):
        return []
    hits: list[dict[str, Any]] = []
    for match in _SILENT_CATCH_RE.finditer(text):
        if _is_best_effort_logout_redirect(text, match.start(), match.end()):
            continue
        ctx_before = text[max(0, match.start() - 260) : match.start()]
        if _ASYNC_FETCH_CTX_RE.search(ctx_before):
            hits.append(
                {
                    "detail": "async fetch/poll promise silently swallowed via .catch(() => undefined/{})",
                    "line": _line_number(text, match.start()),
                    "sensor": U1_SENSOR_ID,
                    "sub": "U1b_silent_promise_catch_swallow",
                }
            )
    return hits


def _detect_u1c_uncancelled_effect(text: str) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    for match in _USE_EFFECT_RE.finditer(text):
        end_idx, _ = _scan_balanced(text, match.end() - 1, "{", "}")
        eff = text[match.end() - 1 : end_idx + 1]
        if (
            _BOOL_GUARD_RE.search(eff)
            and _EFFECT_ASYNC_RE.search(eff)
            and _CLEANUP_FLIP_RE.search(eff)
            and not _ABORT_SIGNAL_RE.search(eff)
        ):
            hits.append(
                {
                    "detail": "useEffect async query uses stale-boolean cleanup without AbortController/AbortSignal",
                    "line": _line_number(text, match.start()),
                    "sensor": U1_SENSOR_ID,
                    "sub": "U1c_effect_bool_guard_without_abort_controller",
                }
            )
    return hits


def detect_u1(text: str, rel: str) -> list[dict[str, Any]]:
    """Run U1 deterministic checks on one JS/TS source file."""
    if not rel.endswith((".ts", ".tsx", ".js", ".jsx")):
        return []
    return (
        _detect_u1a_clipboard(text)
        + _detect_u1b_silent_catch(text, rel)
        + _detect_u1c_uncancelled_effect(text)
    )


def detect_u4_file(text: str, rel: str) -> list[dict[str, Any]]:
    """Run single-file U4 deterministic checks (rule bloat, placeholder key, skeleton leak)."""
    hits: list[dict[str, Any]] = []
    if rel.endswith(".mdc"):
        byte_len = len(text.encode("utf-8"))
        if _ALWAYS_APPLY_RE.search(text) and byte_len > MAX_ALWAYS_APPLY_RULE_BYTES:
            hits.append(
                {
                    "detail": f"alwaysApply: true rule injects {byte_len} bytes into every unrelated turn",
                    "line": 1,
                    "sensor": U4_SENSOR_ID,
                    "sub": "U4a_always_apply_rule_bloat",
                }
            )
    if rel.endswith(".json") and "mcp" in rel.lower():
        km = _PLACEHOLDER_KEY_RE.search(text)
        if km:
            hits.append(
                {
                    "detail": f"MCP config hardcodes literal placeholder {km.group(1)} instead of environment interpolation",
                    "line": _line_number(text, km.start()),
                    "sensor": U4_SENSOR_ID,
                    "sub": "U4c_hardcoded_placeholder_api_key_in_mcp_json",
                }
            )
    if rel.endswith((".md", ".mdx", ".html", ".tsx", ".txt")):
        sm = _SKELETON_LEAK_RE.search(text)
        if sm:
            hits.append(
                {
                    "detail": f"literal template placeholder `{sm.group(1)}` leaked into public surface",
                    "line": _line_number(text, sm.start()),
                    "sensor": U4_SENSOR_ID,
                    "sub": "U4d_template_skeleton_copy_leak",
                }
            )
    if rel.endswith((".tsx", ".jsx", ".html")):
        hits.extend(_detect_u4e_unconditional_state_claims(text))
    return hits


def _detect_u4e_unconditional_state_claims(text: str) -> list[dict[str, Any]]:
    """Flag hardcoded success badges or static state claims rendered without a data predicate."""
    hits: list[dict[str, Any]] = []
    for bm in _UNCONDITIONAL_BADGE_OK_RE.finditer(text):
        label = bm.group(1).strip()
        if "{" in label or "}" in label:
            continue
        before = text[max(0, bm.start() - 120) : bm.start()].rstrip()
        if _CONDITIONAL_GUARD_RE.search(before):
            continue
        hits.append(
            {
                "detail": f"unconditional badge-ok literal `{label}` rendered without a backing data predicate",
                "line": _line_number(text, bm.start()),
                "sensor": U4_SENSOR_ID,
                "sub": "U4e_unconditional_state_badge_claim",
            }
        )
    for cm in _STATIC_STATE_CLAIM_RE.finditer(text):
        before = text[max(0, cm.start() - 120) : cm.start()].rstrip()
        if _CONDITIONAL_GUARD_RE.search(before):
            continue
        hits.append(
            {
                "detail": f"unconditional static state claim `{cm.group(1)}` rendered without a backing data predicate",
                "line": _line_number(text, cm.start()),
                "sensor": U4_SENSOR_ID,
                "sub": "U4e_unconditional_state_badge_claim",
            }
        )
    return hits


def _detect_u4_enum_drift(files_map: Mapping[str, str]) -> list[dict[str, Any]]:
    doc_enums: dict[str, set[str]] = {}
    doc_claims: list[tuple[str, int, str]] = []
    for rel, txt in sorted(files_map.items()):
        if not rel.endswith((".md", ".mdc", ".json")):
            continue
        items = set(_BULLET_ENUM_RE.findall(txt))
        if len(items) >= MIN_ENUM_ITEMS:
            doc_enums[rel] = items
        for cm in _METRIC_CLAIM_RE.finditer(txt):
            doc_claims.append((rel, int(cm.group(1)), cm.group(0)))

    if len(doc_enums) < 2:
        return []
    hits: list[dict[str, Any]] = []
    rels = sorted(doc_enums.keys())
    max_enum_n = max(len(vals) for vals in doc_enums.values())
    for i, left_rel in enumerate(rels):
        left = doc_enums[left_rel]
        for right_rel in rels[i + 1 :]:
            right = doc_enums[right_rel]
            jacc = len(left & right) / max(1, len(left | right))
            if ENUM_JACCARD_MIN <= jacc < ENUM_JACCARD_MAX and len(left) != len(right):
                hits.append(
                    {
                        "detail": f"enum list drift: {left_rel} ({len(left)} items) vs {right_rel} ({len(right)} items, jaccard={jacc:.2f})",
                        "line": 1,
                        "path": left_rel,
                        "sensor": U4_SENSOR_ID,
                        "sub": "U4b_cross_surface_enum_count_drift",
                    }
                )
    for rel, claimed_n, raw_claim in doc_claims:
        if claimed_n > max_enum_n:
            hits.append(
                {
                    "detail": f"claims `{raw_claim}` but max enumerated count across package docs is {max_enum_n}",
                    "line": 1,
                    "path": rel,
                    "sensor": U4_SENSOR_ID,
                    "sub": "U4b_overclaimed_metric_count",
                }
            )
    return hits


def _detect_u4_origin_sprawl(files_map: Mapping[str, str]) -> list[dict[str, Any]]:
    route_domains: dict[str, dict[str, set[str]]] = {}
    for rel, txt in sorted(files_map.items()):
        if not rel.endswith((".md", ".mdc", ".json", ".ts", ".tsx", ".sh", ".html", ".txt")):
            continue
        for um in _ROUTE_URL_RE.finditer(txt):
            host = um.group(1).lower()
            route = um.group(2).lower()
            parts = host.split(".")
            if len(parts) < 2:
                continue
            sld = ".".join(parts[-2:])
            if sld in WELL_KNOWN_EXTERNAL_DOMAINS:
                continue
            route_domains.setdefault(route, {}).setdefault(sld, set()).add(rel)

    hits: list[dict[str, Any]] = []
    for route, dom_map in sorted(route_domains.items()):
        if len(dom_map) >= 2:
            doms = sorted(dom_map.keys())
            sample_file = sorted(dom_map[doms[0]])[0]
            hits.append(
                {
                    "detail": f"route `{route}` split across {len(doms)} distinct product domains: {doms}",
                    "line": 1,
                    "path": sample_file,
                    "sensor": U4_SENSOR_ID,
                    "sub": "U4c_split_brand_origin_sprawl",
                }
            )
    return hits


def detect_u4_package_cross_file(files_map: Mapping[str, str]) -> list[dict[str, Any]]:
    """Run package-level cross-file U4 conservation checks (enum drift and origin sprawl)."""
    return _detect_u4_enum_drift(files_map) + _detect_u4_origin_sprawl(files_map)


def is_scannable_product_file(rel_posix: str, *, include_sh: bool = False) -> bool:
    """Return True for non-test web/doc/agent-spec surface files outside ignored folders."""
    parts = rel_posix.split("/")
    if any(part in SKIP_DIRS for part in parts[:-1]):
        return False
    name = parts[-1]
    low = name.lower()
    if name == ".mcp.json":
        return True
    if any(tok in low for tok in (".test.", ".spec.", ".stories.", "_test.")):
        return False
    exts = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".md", ".mdx", ".mdc", ".html", ".json")
    if include_sh:
        return low.endswith(exts + (".sh",))
    return low.endswith(exts)


def _collect_files(root: Path, *, include_sh: bool = False) -> dict[str, str]:
    files_map: dict[str, str] = {}
    for rd, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        for fn in sorted(files):
            fp = Path(rd) / fn
            if fp.is_symlink() or not fp.is_file():
                continue
            rel = fp.relative_to(root).as_posix()
            if is_scannable_product_file(rel, include_sh=include_sh):
                files_map[rel] = fp.read_text(encoding="utf-8", errors="replace")
    return files_map


def scan_products_ux_surfaces(
    root: Path, *, include_sh: bool = False
) -> dict[str, Any]:
    """Scan a directory tree with Tier-0 U1 and U4 deterministic sensors."""
    if not root.exists() or not root.is_dir():
        raise ValueError(f"scan root is not an existing directory: {root}")
    files_map = _collect_files(root, include_sh=include_sh)
    sensor_ids = (U1_SENSOR_ID, U4_SENSOR_ID)
    hits_by_sensor: dict[str, list[dict[str, Any]]] = {sid: [] for sid in sensor_ids}

    for rel, txt in sorted(files_map.items()):
        for hit in detect_u1(txt, rel) + detect_u4_file(txt, rel):
            hits_by_sensor[hit["sensor"]].append({"path": rel, **hit})
    for hit in detect_u4_package_cross_file(files_map):
        hits_by_sensor[hit["sensor"]].append(hit)

    all_hits = [h for sid in sensor_ids for h in hits_by_sensor[sid]]
    doc: dict[str, Any] = {
        "binding_format": BINDING_FORMAT,
        "files_scanned": len(files_map),
        "format": SCAN_FORMAT,
        "hits": all_hits,
        "passed": len(all_hits) == 0,
        "per_sensor": {
            sid: {
                "flagged_files": len({h["path"] for h in hits_by_sensor[sid]}),
                "total_hits": len(hits_by_sensor[sid]),
            }
            for sid in sensor_ids
        },
        "total_hits": len(all_hits),
    }
    canonical = json.dumps(doc, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    doc["content_sha256"] = hashlib.sha256(canonical).hexdigest()
    return doc


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="products_ux_surface_sensors",
        description="Deterministic Tier-0 U1/U4 UX and agent-spec surface sensors.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p_scan = sub.add_parser("scan", help="scan a directory tree with U1 and U4 sensors")
    p_scan.add_argument("--root", required=True, help="directory to scan")
    p_scan.add_argument("--include-sh", action="store_true", help="also scan .sh install scripts")
    p_scan.add_argument("--out", default=None, help="optional JSON output path")
    sub.add_parser("list-sensors", help="list built-in Tier-0 U1/U4 sensor specs")

    try:
        args = parser.parse_args(argv)
        if args.command == "list-sensors":
            out: dict[str, Any] = {
                "binding_format": BINDING_FORMAT,
                "sensors": list(BUILTIN_TIER0_UX_SURFACE_SENSORS),
            }
        else:
            out = scan_products_ux_surfaces(Path(args.root), include_sh=bool(args.include_sh))
    except (ValueError, OSError, TypeError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2

    payload = json.dumps(out, indent=2, sort_keys=True) + "\n"
    if args.command == "scan" and args.out:
        Path(args.out).write_text(payload, encoding="utf-8")
    else:
        sys.stdout.write(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
