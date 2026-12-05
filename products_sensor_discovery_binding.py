#!/usr/bin/env python3
"""Contract validator and profiling.py sensor-discovery binding for Products.

Enforces Products orthogonal signal-basis invariants against the shared
`profiling.py sensor-discovery` engine (`sensor-registry/1`, `plan-delta`,
`nyquist-gate`, `harvest-collisions`, `register-sensor`):
- Refuses collinearity-blind monolithic checklists (>10 dimensions per prompt).
- Enforces No-Middle-Truncation (>12 KB contiguous overlapping chunks).
- Enforces Corollary 8.1 Nyquist resolution (q <= 4) and flash Mechanism A floor
  (prohibiting solo flash_lite attestation).
- Requires an open_residual (`C_fidelity`) channel for Stage-3 collision harvesting.
- Verifies Products package catalogue and domain manifest byte/SHA-256 parity.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

BINDING_FORMAT = "products-sensor-binding/1"
DOMAIN_SDK_SENSOR_BINDING_SCHEMA = "domain-sdk-sensor-binding/1"
CALIBRATED_SCOUT_TIER = "tier2_calibrated_scout"
ALLOWED_SCOUT_EFFORTS: frozenset[str] = frozenset({"low", "medium", "high"})
REGISTRY_FORMAT = "sensor-registry/1"
CREATE_NO_WINDOW = (
    getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0
)

PROHIBITED_SOLO_MODELS: frozenset[str] = frozenset(
    {
        "flash_lite",
        "flash-lite",
        "gemini-2.0-flash-lite",
        "gemini-2.5-flash-lite",
    }
)
REQUIRED_PROFILING_OPERATIONS: tuple[str, ...] = (
    "plan-delta",
    "nyquist-gate",
    "harvest-collisions",
    "register-sensor",
)
ALLOWED_MECHANISMS: frozenset[str] = frozenset(
    {
        "A_direct_triad",
        "A_direct_triad_with_repo_invariants",
        "mechanism_a",
    }
)
ALLOWED_TIERS: frozenset[str] = frozenset(
    {"tier0_deterministic", "tier1_transducer"}
)
REQUIRED_CATALOGUE_IDS: tuple[str, ...] = (
    "products/README.md",
    "products/practices/sensor-discovery-and-orthogonal-basis.md",
    "products/practices/continuous-journey-probing-and-cost-profiling.md",
    "products/schemas/products-sensor-binding.json",
    "products/schemas/products-journey-graph.json",
)

PRODUCTS_SENSOR_BASELINE: dict[str, Any] = {
    "max_monolithic_checklist_items": 10,
    "max_chunk_bytes": 12288,
    "default_overlap_bytes": 1024,
    "max_nyquist_q": 4,
    "products_max_batch_size": 10,
    "code_max_batch_size": 5,
    "sigma_q4_max": 0.125,
    "sigma_prune_min": 0.25,
    "collinear_r_max": 0.85,
}

BUILTIN_TIER0_UX_SURFACE_SENSORS: tuple[dict[str, Any], ...] = (
    {
        "sensor_id": "U1_async_error_sink_and_uncancelled_fetch",
        "tier": "tier0_deterministic",
        "q_levels": 2,
        "covered_surfaces": [
            "clipboard_feedback",
            "async_poll_error_sink",
            "effect_abort_lifecycle",
        ],
    },
    {
        "sensor_id": "U4_surface_copy_and_agent_spec_conservation",
        "tier": "tier0_deterministic",
        "q_levels": 2,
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
        _require(key not in out, f"duplicate JSON key {key!r}")
        out[key] = value
    return out


def _reject_constant(token: str) -> Any:
    raise ValueError(f"non-standard JSON constant {token!r} rejected")


def strict_json_loads(raw: str | bytes, *, label: str) -> dict[str, Any]:
    """Decode a strict JSON object rejecting duplicate keys and NaN/Infinity."""
    text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
    try:
        parsed = json.loads(
            text,
            object_pairs_hook=_strict_pairs_hook,
            parse_constant=_reject_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid JSON in {label}: {exc}") from exc
    if not isinstance(parsed, dict):
        raise TypeError(f"{label} must be a JSON object")
    return parsed


def read_bounded_file(path: Path, max_bytes: int) -> bytes:
    """Read an ordinary file up to ``max_bytes`` without following symlinks."""
    _require(path.exists() and not path.is_symlink(), f"missing ordinary file: {path}")
    _require(path.is_file(), f"expected ordinary file: {path}")
    size = path.stat().st_size
    _require(size <= max_bytes, f"file exceeds {max_bytes} bytes: {path}")
    return path.read_bytes()


def classify_nyquist_disposition(
    sigma: float, kappa_w: float, max_abs_r: float = 0.0
) -> str:
    """Classify a calibrated Tier-1 channel per Corollary 8.1 and collinearity guards."""
    for name, val in (("sigma", sigma), ("kappa_w", kappa_w), ("max_abs_r", max_abs_r)):
        _require(
            not isinstance(val, bool)
            and isinstance(val, (int, float))
            and math.isfinite(val),
            f"{name} must be a finite number",
        )
    _require(sigma >= 0.0, "sigma must be non-negative")
    _require(-1.0 <= kappa_w <= 1.0, "kappa_w must be in [-1.0, 1.0]")
    _require(0.0 <= max_abs_r <= 1.0, "max_abs_r must be in [0.0, 1.0]")

    if sigma == 0.0 and kappa_w == 1.0:
        return "compile_to_tier0"
    if sigma > PRODUCTS_SENSOR_BASELINE["sigma_prune_min"] or max_abs_r > PRODUCTS_SENSOR_BASELINE["collinear_r_max"]:
        return "prune_noisy_collinear"
    if sigma <= PRODUCTS_SENSOR_BASELINE["sigma_q4_max"]:
        return "retain_q4"
    return "cap_q3_or_split"


def _validate_engine_and_chunking(doc: Mapping[str, Any]) -> None:
    engine = doc.get("profiling_engine")
    if not isinstance(engine, Mapping):
        raise TypeError("profiling_engine must be a JSON object")
    _require(
        engine.get("command") == "sensor-discovery",
        "profiling_engine.command must be 'sensor-discovery'",
    )
    _require(
        engine.get("registry_format") == REGISTRY_FORMAT,
        f"registry_format must be {REGISTRY_FORMAT!r}",
    )
    ops = engine.get("operations")
    if not isinstance(ops, list):
        raise TypeError("profiling_engine.operations must be a list")
    missing = [op for op in REQUIRED_PROFILING_OPERATIONS if op not in ops]
    _require(not missing, f"missing required sensor-discovery operations: {missing}")

    chunking = doc.get("chunking")
    if not isinstance(chunking, Mapping):
        raise TypeError("chunking policy must be an object")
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


def _validate_scout(scout: Any) -> dict[str, str]:
    if not isinstance(scout, Mapping):
        raise TypeError("transducer_policy.scout must be an object")
    tier = scout.get("scout_tier")
    _require(
        tier == CALIBRATED_SCOUT_TIER,
        f"scout_tier must be {CALIBRATED_SCOUT_TIER!r}",
    )
    model_id = str(scout.get("model_id", "")).strip()
    low_model = model_id.lower()
    _require(
        bool(model_id)
        and low_model not in PROHIBITED_SOLO_MODELS
        and "flash_lite" not in low_model
        and "flash-lite" not in low_model,
        f"prohibited scout model_id {model_id!r}",
    )
    effort = str(scout.get("effort", "")).strip().lower()
    _require(
        effort in ALLOWED_SCOUT_EFFORTS,
        f"scout effort must be one of {sorted(ALLOWED_SCOUT_EFFORTS)}",
    )
    sha_hex = str(scout.get("calibration_receipt_sha", "")).strip()
    _require(
        len(sha_hex) == 64 and all(c in "0123456789abcdef" for c in sha_hex),
        "scout calibration_receipt_sha must be 64 lowercase hex characters",
    )
    return {
        "calibration_receipt_sha": sha_hex,
        "effort": effort,
        "model_id": model_id,
        "scout_tier": CALIBRATED_SCOUT_TIER,
    }


def _validate_transducer_policy(doc: Mapping[str, Any]) -> str:
    transducer = doc.get("transducer_policy")
    if not isinstance(transducer, Mapping):
        raise TypeError("transducer_policy must be an object")
    model_floor = str(transducer.get("model_floor", "")).strip().lower()
    _require(
        bool(model_floor)
        and model_floor not in PROHIBITED_SOLO_MODELS
        and "flash_lite" not in model_floor
        and "flash-lite" not in model_floor,
        f"prohibited solo model_floor {model_floor!r}; minimum validated floor is calibrated tier2 scout",
    )
    if "scout" in transducer and transducer["scout"] is not None:
        _validate_scout(transducer["scout"])
    _require(
        transducer.get("mechanism") in ALLOWED_MECHANISMS,
        f"mechanism must be an allowed Mechanism A contract: {sorted(ALLOWED_MECHANISMS)}",
    )
    max_items = transducer.get("max_dimensions_per_prompt")
    _require(
        type(max_items) is int
        and 1 <= max_items <= PRODUCTS_SENSOR_BASELINE["max_monolithic_checklist_items"],
        f"collinearity-blind monolithic checklist refused: max_dimensions_per_prompt={max_items!r} "
        f"exceeds {PRODUCTS_SENSOR_BASELINE['max_monolithic_checklist_items']}",
    )
    prod_batch = transducer.get("products_max_batch_size")
    code_batch = transducer.get("code_max_batch_size")
    _require(
        type(prod_batch) is int
        and 1 <= prod_batch <= PRODUCTS_SENSOR_BASELINE["products_max_batch_size"],
        "products_max_batch_size must be in [1, 10]",
    )
    _require(
        type(code_batch) is int
        and 1 <= code_batch <= PRODUCTS_SENSOR_BASELINE["code_max_batch_size"],
        "code_max_batch_size must be in [1, 5]",
    )
    return model_floor


def _validate_channels(doc: Mapping[str, Any]) -> tuple[int, int, int, bool]:
    channels = doc.get("channels")
    if not isinstance(channels, list) or len(channels) == 0:
        raise ValueError("channels must be a non-empty list")
    seen_ids: set[str] = set()
    tier0_n = 0
    tier1_n = 0
    has_open_residual = False
    max_q = PRODUCTS_SENSOR_BASELINE["max_nyquist_q"]
    max_bundle = PRODUCTS_SENSOR_BASELINE["max_monolithic_checklist_items"]

    for ch in channels:
        if not isinstance(ch, Mapping):
            raise TypeError("every channel entry must be an object")
        cid = ch.get("sensor_id")
        tier = ch.get("tier")
        if not isinstance(cid, str) or not cid.strip():
            raise ValueError("channel requires non-empty sensor_id")
        _require(cid not in seen_ids, f"duplicate channel sensor_id {cid!r}")
        seen_ids.add(cid)
        _require(tier in ALLOWED_TIERS, f"invalid tier {tier!r} for {cid!r}")
        surfaces = ch.get("covered_surfaces")
        if not isinstance(surfaces, list):
            raise TypeError(f"channel {cid!r} requires list covered_surfaces")
        _require(
            all(isinstance(s, str) and bool(s.strip()) for s in surfaces),
            f"channel {cid!r} covered_surfaces must contain non-empty strings",
        )
        if tier == "tier0_deterministic":
            tier0_n += 1
        else:
            tier1_n += 1
            q_val = ch.get("q_levels")
            _require(
                type(q_val) is int and 2 <= q_val <= max_q,
                f"channel {cid!r} q_levels={q_val!r} violates Corollary 8.1 Nyquist ceiling [2, {max_q}]",
            )
            _require(
                len(surfaces) <= max_bundle,
                f"channel {cid!r} bundles too many surfaces into one Tier-1 prompt (max {max_bundle})",
            )
            if ch.get("open_residual") is True:
                has_open_residual = True

    _require(
        has_open_residual,
        "channel bank must include an open_residual (C_fidelity) channel for Stage-3 harvesting",
    )
    return len(channels), tier0_n, tier1_n, has_open_residual


def validate_sensor_binding(doc: Mapping[str, Any]) -> dict[str, Any]:
    """Validate a products-sensor-binding/1 contract against Nyquist, chunking, and orthogonality laws."""
    _require(isinstance(doc, Mapping), "binding must be a JSON object")
    _require(doc.get("format") == BINDING_FORMAT, f"expected format {BINDING_FORMAT!r}")
    _validate_engine_and_chunking(doc)
    model_floor = _validate_transducer_policy(doc)
    total, tier0_n, tier1_n, has_open_residual = _validate_channels(doc)
    return {
        "channel_count": total,
        "format": BINDING_FORMAT,
        "has_open_residual": has_open_residual,
        "model_floor": model_floor,
        "tier0_count": tier0_n,
        "tier1_count": tier1_n,
        "valid": True,
    }


def to_domain_sdk_sensor_binding(
    doc: Mapping[str, Any],
    *,
    calibration_receipt_sha: str | None = None,
    effort: str = "low",
) -> dict[str, Any]:
    """Project a validated products-sensor-binding/1 onto domain-sdk-sensor-binding/1."""
    validate_sensor_binding(doc)
    tp = doc["transducer_policy"]
    raw_scout = tp.get("scout")
    if isinstance(raw_scout, Mapping):
        scout = _validate_scout(raw_scout)
    else:
        _require(
            calibration_receipt_sha is not None,
            "calibration_receipt_sha is required when transducer_policy.scout is omitted",
        )
        scout = _validate_scout(
            {
                "calibration_receipt_sha": calibration_receipt_sha,
                "effort": effort,
                "model_id": str(tp["model_floor"]).strip(),
                "scout_tier": CALIBRATED_SCOUT_TIER,
            }
        )
    sdk_channels: list[dict[str, Any]] = []
    for ch in doc["channels"]:
        entry: dict[str, Any] = {
            "covered_dimensions": list(ch["covered_surfaces"]),
            "q_levels": ch["q_levels"],
            "sensor_id": ch["sensor_id"],
            "tier": ch["tier"],
        }
        if ch.get("open_residual") is True:
            entry["open_residual"] = True
        sdk_channels.append(entry)
    return {
        "channels": sdk_channels,
        "chunking": dict(doc["chunking"]),
        "domain_id": "products",
        "profiling_engine": dict(doc["profiling_engine"]),
        "schema": DOMAIN_SDK_SENSOR_BINDING_SCHEMA,
        "transducer_policy": {
            "batch_policy": {
                "default_size": tp["products_max_batch_size"],
                "limit": tp["products_max_batch_size"],
            },
            "code_max_batch_size": tp["code_max_batch_size"],
            "max_dimensions_per_prompt": tp["max_dimensions_per_prompt"],
            "mechanism": tp["mechanism"],
            "scout": scout,
        },
    }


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
        target = package_root / rel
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


def locate_profiling_cli(domain_root: Path | None = None) -> Path | None:
    """Locate sibling profiling/trunk/profiling.py via env override or workspace parent scan."""
    env_cli = os.environ.get("PROFILING_CLI")
    if env_cli:
        cand = Path(env_cli).expanduser()
        if cand.is_file():
            return cand
    anchor = (domain_root or Path(__file__).resolve().parent).resolve()
    for ancestor in anchor.parents[:4]:
        cand = ancestor / "profiling" / "trunk" / "profiling.py"
        if cand.is_file():
            return cand
    return None


def run_profiling_sensor_discovery(
    operation: str,
    extra_args: Sequence[str] = (),
    *,
    profiling_cli: Path | None = None,
) -> dict[str, Any]:
    """Invoke `profiling.py sensor-discovery <operation>` with CREATE_NO_WINDOW and strict JSON parsing."""
    valid_ops = (*REQUIRED_PROFILING_OPERATIONS, "self-check")
    _require(operation in valid_ops, f"unsupported sensor-discovery operation {operation!r}")
    cli_path = profiling_cli or locate_profiling_cli()
    _require(
        cli_path is not None and cli_path.is_file(),
        "profiling.py CLI not found; set PROFILING_CLI",
    )
    proc = subprocess.run(
        [sys.executable, "-B", str(cli_path), "sensor-discovery", operation, *extra_args],
        capture_output=True,
        text=True,
        check=False,
        creationflags=CREATE_NO_WINDOW,
    )
    _require(
        proc.returncode == 0,
        f"profiling.py sensor-discovery {operation} failed (exit {proc.returncode}): {proc.stderr.strip()}",
    )
    return strict_json_loads(proc.stdout, label=f"sensor-discovery {operation}")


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
