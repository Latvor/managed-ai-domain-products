#!/usr/bin/env python3
"""Structural contract validator and catalogue pin checker for Products sensor bindings.

Validates `products-sensor-binding/1` chunking, batch sizes, Tier 1 resolution, unique
channel IDs, and catalogue/domain manifest SHA-256 parity. Model selection and
calibration remain outside the structural checks.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

sys.dont_write_bytecode = True

BINDING_FORMAT = "products-sensor-binding/1"
DOMAIN_SDK_SENSOR_BINDING_SCHEMA = "domain-sdk-sensor-binding/1"
REGISTRY_FORMAT = "sensor-registry/1"

REQUIRED_CATALOGUE_IDS: tuple[str, ...] = (
    "products/README.md",
    "products/practices/sensor-discovery-and-orthogonal-basis.md",
    "products/practices/continuous-journey-probing-and-cost-profiling.md",
    "products/schemas/products-sensor-binding.json",
    "products/schemas/products-journey-graph.json",
)

PRODUCTS_SENSOR_BASELINE: dict[str, Any] = {
    "max_chunk_bytes": 12288,
    "default_overlap_bytes": 1024,
    "products_max_batch_size": 10,
    "code_max_batch_size": 5,
}

BUILTIN_TIER0_UX_SURFACE_SENSORS: tuple[dict[str, Any], ...] = (
    {
        "sensor_id": "U1_async_error_sink_and_uncancelled_fetch",
        "tier": "deterministic",
        "covered_surfaces": [
            "clipboard_feedback",
            "async_poll_error_sink",
            "effect_abort_lifecycle",
        ],
    },
    {
        "sensor_id": "U4_surface_copy_and_agent_spec_conservation",
        "tier": "deterministic",
        "covered_surfaces": [
            "agent_rule_budget",
            "cross_doc_enum_parity",
            "mcp_config_placeholders",
            "origin_domain_consistency",
            "template_skeleton_hygiene",
        ],
    },
)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _strict_pairs_hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate JSON key: {key!r}")
        out[key] = value
    return out


def _reject_non_finite_constant(token: str) -> Any:
    raise ValueError(f"non-finite JSON constant not allowed: {token!r}")


def strict_json_loads(raw: bytes | str, *, label: str = "JSON") -> dict[str, Any]:
    """Parse strict UTF-8 JSON refusing duplicate keys and NaN/Infinity."""
    if isinstance(raw, bytes):
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError(f"{label}: invalid UTF-8 ({exc})") from exc
    else:
        text = raw
    try:
        parsed = json.loads(
            text,
            object_pairs_hook=_strict_pairs_hook,
            parse_constant=_reject_non_finite_constant,
        )
    except json.JSONDecodeError as exc:
        raise ValueError(f"{label}: invalid JSON ({exc})") from exc
    if not isinstance(parsed, dict):
        raise ValueError(f"{label}: top-level JSON value must be an object")
    return parsed


def read_bounded_file(path: Path, max_bytes: int) -> bytes:
    """Read an ordinary non-symlink file within an explicit byte ceiling."""
    if path.is_symlink():
        raise ValueError(f"symlink refused: {path}")
    if not path.is_file():
        raise FileNotFoundError(f"missing ordinary file: {path}")
    raw = path.read_bytes()
    if len(raw) > max_bytes:
        raise ValueError(f"{path.name}: exceeds max_bytes={max_bytes}")
    return raw


_TOP_LEVEL_KEYS = frozenset({"format", "profiling_engine", "chunking", "transducer_policy", "channels"})
_ENGINE_KEYS = frozenset({"command", "registry_format", "operations"})
_CHUNKING_KEYS = frozenset({"no_middle_truncation", "max_chunk_bytes", "overlap_bytes"})
_TRANSDUCER_KEYS = frozenset({
    "model_floor",
    "mechanism",
    "max_dimensions_per_prompt",
    "products_max_batch_size",
    "code_max_batch_size",
    "scout",
})
_SCOUT_KEYS = frozenset({"scout_tier", "model_id", "effort", "calibration_receipt_sha"})
_TIER1_CHANNELS = frozenset({"observational", "semantic", "tier1", "tier1_semantic", "tier1_transducer"})
_CHANNEL_KEYS = frozenset({"sensor_id", "tier", "q_levels", "open_residual", "covered_surfaces"})


def _check_closed_keys(mapping: Mapping[str, Any], allowed: frozenset[str], label: str) -> None:
    extra = sorted(set(mapping.keys()) - allowed)
    _require(not extra, f"{label} contains unsupported properties: {extra}")


def _validate_engine_and_chunking(doc: Mapping[str, Any]) -> None:
    engine = doc.get("profiling_engine")
    if engine is not None:
        if not isinstance(engine, Mapping):
            raise TypeError("profiling_engine must be an object")
        _check_closed_keys(engine, _ENGINE_KEYS, "profiling_engine")
        cmd = engine.get("command")
        _require(isinstance(cmd, str) and bool(cmd.strip()), "profiling_engine.command must be non-empty")
        reg = engine.get("registry_format")
        if reg is not None:
            _require(isinstance(reg, str) and bool(reg.strip()), "profiling_engine.registry_format must be non-empty")
        ops = engine.get("operations")
        if ops is not None:
            if not isinstance(ops, list):
                raise TypeError("profiling_engine.operations must be a list")
            for op in ops:
                _require(isinstance(op, str) and bool(op.strip()), "profiling_engine.operations entries must be non-empty strings")

    chunking = doc.get("chunking")
    if not isinstance(chunking, Mapping):
        raise TypeError("chunking must be an object")
    _check_closed_keys(chunking, _CHUNKING_KEYS, "chunking")
    _require(
        chunking.get("no_middle_truncation") is True,
        "No-Middle-Truncation Law requires no_middle_truncation=true",
    )
    max_chunk = chunking.get("max_chunk_bytes")
    overlap = chunking.get("overlap_bytes")
    if (
        type(max_chunk) is not int
        or not (64 <= max_chunk <= PRODUCTS_SENSOR_BASELINE["max_chunk_bytes"])
    ):
        raise ValueError(
            f"max_chunk_bytes must be an integer in [64, {PRODUCTS_SENSOR_BASELINE['max_chunk_bytes']}]"
        )
    if type(overlap) is not int or not (0 < overlap < max_chunk):
        raise ValueError(
            "overlap_bytes must be a positive integer smaller than max_chunk_bytes"
        )


def _validate_observer_spec(scout: Any) -> dict[str, str]:
    if not isinstance(scout, Mapping):
        raise TypeError("transducer_policy.scout must be an object")
    _check_closed_keys(scout, _SCOUT_KEYS, "transducer_policy.scout")
    raw_model = scout.get("model_id")
    _require(isinstance(raw_model, str) and bool(raw_model.strip()), "observer model_id must be non-empty")
    assert isinstance(raw_model, str)
    model_id = raw_model.strip()
    raw_effort = scout.get("effort", "")
    _require(isinstance(raw_effort, str), "observer effort must be a string")
    assert isinstance(raw_effort, str)
    effort = raw_effort.strip().lower()
    raw_tier = scout.get("scout_tier", "")
    _require(isinstance(raw_tier, str), "observer scout_tier must be a string")
    assert isinstance(raw_tier, str)
    tier = raw_tier.strip()
    raw_sha = scout.get("calibration_receipt_sha", "")
    _require(isinstance(raw_sha, str), "calibration_receipt_sha must be a string")
    assert isinstance(raw_sha, str)
    sha_hex = raw_sha.strip()
    if sha_hex:
        _require(
            len(sha_hex) == 64 and all(c in "0123456789abcdef" for c in sha_hex),
            "calibration_receipt_sha must be 64 lowercase hex characters when provided",
        )
    out: dict[str, str] = {"model_id": model_id}
    if effort:
        out["effort"] = effort
    if sha_hex:
        out["calibration_receipt_sha"] = sha_hex
    if tier:
        out["scout_tier"] = tier
    return out


def _validate_transducer_policy(doc: Mapping[str, Any]) -> str | None:
    transducer = doc.get("transducer_policy")
    if transducer is None:
        return None
    if not isinstance(transducer, Mapping):
        raise TypeError("transducer_policy must be an object")
    _check_closed_keys(transducer, _TRANSDUCER_KEYS, "transducer_policy")
    model_floor_raw = transducer.get("model_floor")
    model_floor: str | None = None
    if model_floor_raw is not None:
        _require(
            isinstance(model_floor_raw, str) and bool(model_floor_raw.strip()),
            "model_floor must be non-empty when provided",
        )
        assert isinstance(model_floor_raw, str)
        model_floor = model_floor_raw.strip()
    if "scout" in transducer and transducer["scout"] is not None:
        _validate_observer_spec(transducer["scout"])
    mech = transducer.get("mechanism")
    if mech is not None:
        _require(isinstance(mech, str) and bool(mech.strip()), "mechanism must be non-empty when provided")
    max_dims = transducer.get("max_dimensions_per_prompt")
    if max_dims is not None:
        _require(
            type(max_dims) is int and max_dims >= 1,
            "max_dimensions_per_prompt must be a positive integer",
        )
    for field in ("products_max_batch_size", "code_max_batch_size"):
        if field in transducer:
            size = transducer[field]
            limit = PRODUCTS_SENSOR_BASELINE[field]
            _require(
                type(size) is int and 1 <= size <= limit,
                f"{field} must be an integer in [1, {limit}]",
            )
    return model_floor


def _validate_channels(doc: Mapping[str, Any]) -> tuple[int, dict[str, int]]:
    channels = doc.get("channels")
    if not isinstance(channels, list) or len(channels) == 0:
        raise ValueError("channels must be a non-empty list")
    seen_ids: set[str] = set()
    tier_counts: dict[str, int] = {}

    for ch in channels:
        if not isinstance(ch, Mapping):
            raise TypeError("every channel entry must be an object")
        _check_closed_keys(ch, _CHANNEL_KEYS, "channel")
        cid = ch.get("sensor_id")
        tier = ch.get("tier")
        if not isinstance(cid, str) or not cid.strip():
            raise ValueError("channel requires non-empty sensor_id")
        _require(cid not in seen_ids, f"duplicate channel sensor_id {cid!r}")
        seen_ids.add(cid)
        _require(isinstance(tier, str) and bool(tier.strip()), f"channel {cid!r} requires non-empty tier")
        assert isinstance(tier, str)
        tier_key = tier.strip()
        if "q_levels" in ch:
            q_levels = ch["q_levels"]
            _require(
                type(q_levels) is int and q_levels >= 1,
                f"channel {cid!r} q_levels must be a positive integer",
            )
            if tier_key in _TIER1_CHANNELS:
                _require(q_levels <= 4, f"channel {cid!r} Tier 1 q_levels must not exceed 4")
        if "open_residual" in ch:
            _require(
                type(ch["open_residual"]) is bool,
                f"channel {cid!r} open_residual must be a boolean",
            )
        surfaces = ch.get("covered_surfaces")
        if not isinstance(surfaces, list):
            raise TypeError(f"channel {cid!r} requires list covered_surfaces")
        _require(
            all(isinstance(s, str) and bool(s.strip()) for s in surfaces),
            f"channel {cid!r} covered_surfaces must contain non-empty strings",
        )
        tier_counts[tier_key] = tier_counts.get(tier_key, 0) + 1

    return len(channels), dict(sorted(tier_counts.items()))


def validate_sensor_binding(doc: Mapping[str, Any]) -> dict[str, Any]:
    """Validate a products-sensor-binding/1 structural framing contract."""
    _require(isinstance(doc, Mapping), "binding must be a JSON object")
    _check_closed_keys(doc, _TOP_LEVEL_KEYS, "binding")
    _require(doc.get("format") == BINDING_FORMAT, f"expected format {BINDING_FORMAT!r}")
    _validate_engine_and_chunking(doc)
    model_floor = _validate_transducer_policy(doc)
    total, tier_counts = _validate_channels(doc)
    out: dict[str, Any] = {
        "channel_count": total,
        "channel_tiers": tier_counts,
        "format": BINDING_FORMAT,
        "valid": True,
    }
    if model_floor is not None:
        out["model_floor"] = model_floor
    return out


def to_domain_sdk_sensor_binding(
    doc: Mapping[str, Any],
    *,
    calibration_receipt_sha: str | None = None,
    effort: str = "",
) -> dict[str, Any]:
    """Project a validated products-sensor-binding/1 onto domain-sdk-sensor-binding/1."""
    validate_sensor_binding(doc)
    tp = doc.get("transducer_policy") or {}
    raw_scout = tp.get("scout") if isinstance(tp, Mapping) else None
    scout: dict[str, str] | None = None
    if isinstance(raw_scout, Mapping):
        scout = _validate_observer_spec(raw_scout)
    elif isinstance(tp, Mapping) and tp.get("model_floor"):
        candidate: dict[str, Any] = {"model_id": str(tp["model_floor"]).strip()}
        if effort:
            candidate["effort"] = effort
        if calibration_receipt_sha:
            candidate["calibration_receipt_sha"] = calibration_receipt_sha
        scout = _validate_observer_spec(candidate)

    sdk_channels: list[dict[str, Any]] = []
    for ch in doc["channels"]:
        entry: dict[str, Any] = {
            "covered_dimensions": list(ch["covered_surfaces"]),
            "sensor_id": ch["sensor_id"],
            "tier": ch["tier"],
        }
        if "q_levels" in ch:
            entry["q_levels"] = ch["q_levels"]
        if ch.get("open_residual") is True:
            entry["open_residual"] = True
        sdk_channels.append(entry)

    batch_size = tp.get("products_max_batch_size", PRODUCTS_SENSOR_BASELINE["products_max_batch_size"]) if isinstance(tp, Mapping) else PRODUCTS_SENSOR_BASELINE["products_max_batch_size"]
    projected_policy: dict[str, Any] = {
        "batch_policy": {
            "default_size": batch_size,
            "limit": batch_size,
        },
    }
    if scout is not None:
        projected_policy["scout"] = scout
    out: dict[str, Any] = {
        "channels": sdk_channels,
        "chunking": dict(doc["chunking"]),
        "domain_id": "products",
        "schema": DOMAIN_SDK_SENSOR_BINDING_SCHEMA,
        "transducer_policy": projected_policy,
    }
    if doc.get("profiling_engine") is not None:
        engine = dict(doc["profiling_engine"])
        if engine.get("operations") is not None:
            engine["operations"] = list(engine["operations"])
        out["profiling_engine"] = engine
    return out


def check_products_catalogue(
    catalogue_path: Path, domain_path: Path | None = None
) -> dict[str, Any]:
    """Verify Products package catalogue and domain manifest exact byte/SHA-256 parity."""
    package_root = catalogue_path.resolve().parent
    cat_raw = read_bounded_file(catalogue_path, 4 * 1024 * 1024)
    cat = strict_json_loads(cat_raw, label="products catalogue")
    sources = cat.get("sources")
    if not isinstance(sources, list) or len(sources) == 0:
        raise ValueError("catalogue sources must be non-empty")

    by_id: dict[str, Mapping[str, Any]] = {}
    for row in sources:
        if not isinstance(row, Mapping):
            raise TypeError("catalogue source row must be an object")
        sid = row.get("id")
        rel = row.get("path")
        expected_bytes = row.get("bytes")
        expected_sha = row.get("sha256")
        if not isinstance(sid, str) or not sid.strip():
            raise ValueError("source row requires non-empty id")
        _require(sid not in by_id, f"duplicate catalogue source id {sid!r}")
        if not isinstance(rel, str) or not rel.strip():
            raise ValueError(f"source {sid!r} requires path")
        if (
            Path(rel).is_absolute()
            or PurePosixPath(rel).is_absolute()
            or PureWindowsPath(rel).is_absolute()
            or rel.startswith(("/", "\\"))
        ):
            raise ValueError(f"source {sid!r} path must be relative: {rel!r}")
        norm_rel = PurePosixPath(rel.replace("\\", "/"))
        if ".." in norm_rel.parts:
            raise ValueError(f"source {sid!r} path escapes package root: {rel!r}")
        if sid in REQUIRED_CATALOGUE_IDS:
            expected_rel = sid.removeprefix("products/")
            _require(
                norm_rel.as_posix() == expected_rel,
                f"required source {sid!r} must point to {expected_rel!r}, got {rel!r}",
            )
        target = package_root / rel
        resolved_target = target.resolve()
        if not resolved_target.is_relative_to(package_root):
            raise ValueError(f"source {sid!r} path escapes package root: {rel!r}")
        raw = read_bounded_file(target, 8 * 1024 * 1024)
        _require(
            type(expected_bytes) is int and len(raw) == expected_bytes,
            f"byte mismatch for {sid!r}: expected {expected_bytes!r}, actual {len(raw)}",
        )
        actual_sha = _sha256_bytes(raw)
        _require(
            isinstance(expected_sha, str) and actual_sha == expected_sha,
            f"sha256 mismatch for {sid!r}: expected {expected_sha!r}, actual {actual_sha}",
        )
        by_id[sid] = row

    for req_id in REQUIRED_CATALOGUE_IDS:
        _require(req_id in by_id, f"catalogue missing required sensor-discovery source {req_id!r}")

    cat_sha = _sha256_bytes(cat_raw)
    domain_sha: str | None = None
    if domain_path is not None:
        dom_raw = read_bounded_file(domain_path, 8 * 1024 * 1024)
        dom = strict_json_loads(dom_raw, label="products domain manifest")
        cat_ref = dom.get("catalogue")
        if not isinstance(cat_ref, Mapping):
            raise TypeError("domain manifest missing catalogue block")
        _require(
            cat_ref.get("sha256") == cat_sha,
            f"domain catalogue sha256 mismatch: expected {cat_ref.get('sha256')!r}, actual {cat_sha}",
        )
        schemas = dom.get("schemas")
        if not isinstance(schemas, Mapping):
            raise TypeError("domain manifest missing schemas map")
        for schema_key in ("products-sensor-binding", "products-journey-graph"):
            _require(
                schema_key in schemas,
                f"domain manifest schemas missing {schema_key!r}",
            )
            schema_file = package_root / "schemas" / f"{schema_key}.json"
            schema_doc = strict_json_loads(
                read_bounded_file(schema_file, 1024 * 1024),
                label=f"{schema_key} schema",
            )
            _require(
                schemas[schema_key] == schema_doc,
                f"domain.json {schema_key} schema diverges from schemas/{schema_key}.json",
            )
        domain_sha = _sha256_bytes(dom_raw)

    return {
        "catalogue_sha256": cat_sha,
        "domain_sha256": domain_sha,
        "required_sources_verified": list(REQUIRED_CATALOGUE_IDS),
        "source_count": len(by_id),
        "valid": True,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="products_sensor_discovery_binding", description=__doc__
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_cat = sub.add_parser(
        "check-catalogue",
        help="verify Products catalogue and domain manifest byte/SHA-256 parity",
    )
    p_cat.add_argument("--catalogue", required=True, help="path to catalogue.json")
    p_cat.add_argument("--domain", default=None, help="optional path to domain.json")

    p_val = sub.add_parser(
        "validate", help="validate a products-sensor-binding/1 JSON document"
    )
    p_val.add_argument(
        "--binding", required=True, help="path to products-sensor-binding/1 JSON"
    )

    try:
        args = parser.parse_args(argv)
        if args.command == "check-catalogue":
            domain_arg = Path(args.domain) if args.domain else None
            summary = check_products_catalogue(Path(args.catalogue), domain_arg)
        else:
            raw = read_bounded_file(Path(args.binding), 2 * 1024 * 1024)
            doc = strict_json_loads(raw, label="products sensor binding")
            summary = validate_sensor_binding(doc)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    sys.stdout.write(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
