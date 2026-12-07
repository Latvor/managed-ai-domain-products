"""Observation-aware authentication gate evaluator with row A13 (`auth-unannounced-hop`).

Validates `auth-hop-trace/1` observations against the pre-declared A13 enumeration
(minimum 120 cells), enforces oracle rules H0-H4 and R0-R6 with explicit disjointness
boundaries, and emits keyed findings (`smell`, `row`, `cell_id`, `facet`, `evidence_digest`,
`ci_status`) without altering any existing A1-A12 or `products_auth_gate` behaviour.

Nothing here fetches, opens a store, writes files or starts a process.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import hashlib
import json
import re
from typing import Any

from products_auth_gate import auth_surface_smells

__all__ = (
    "A13_DISJOINTNESS",
    "A13_ENUMERATION_FORMAT",
    "A13_ENVIRONMENTS",
    "A13_FACETS",
    "A13_MIN_CELLS",
    "A13_ORACLE_SHA256",
    "A13_ORACLE_VERSION",
    "A13_PATH_KINDS",
    "A13_POLICY",
    "A13_ROW",
    "A13_SMELL",
    "A13_SURFACES_LEAVE",
    "A13_TRACE_FORMAT",
    "A13_VIEWPORTS",
    "DWELL_MS",
    "DWELL_TOL_MS",
    "evaluate_a13",
    "evaluate_a13_trace",
    "evaluate_auth_observations",
    "materialize_a13_enumeration",
    "validate_hop_trace",
)

A13_ROW = "A13"
A13_SMELL = "auth-unannounced-hop"
A13_TRACE_FORMAT = "auth-hop-trace/1"
A13_ENUMERATION_FORMAT = "a13-enumeration/1"
A13_ORACLE_VERSION = "a13-oracle/1"
A13_ORACLE_SHA256 = "91698570c5f83fe572284e472d40a9dffdbfec2a7e57bc1b8aba2167c7b48da4"
A13_MIN_CELLS = 120

LIVE_OK: tuple[str, ...] = ("polite", "assertive")
DWELL_MS = 8000
DWELL_TOL_MS = 500

HOP_FACETS: tuple[str, ...] = ("leave-cue-missing", "leave-cue-incomplete", "unprompted-hop")
RETURN_FACETS: tuple[str, ...] = ("arrival-unconfirmed", "arrival-incomplete")
A13_FACETS: tuple[str, ...] = (
    "unprompted-hop",
    "leave-cue-missing",
    "leave-cue-incomplete",
    "extra-press",
    "arrival-unconfirmed",
    "arrival-incomplete",
    "arrival-blocking",
    "arrival-dwell",
    "arrival-repeated",
    "false-arrival",
)

A13_SURFACES_LEAVE: tuple[str, ...] = (
    "public dialog",
    "/signin/",
    "private deep link",
    "launcher handoff page",
)
A13_ALL_SURFACES: frozenset[str] = frozenset({
    *A13_SURFACES_LEAVE,
    "device-code entry",
    "recovery-state",
})
A13_ENVIRONMENTS: tuple[str, ...] = (
    "canonical production",
    "prod-local",
    "stage-local",
    "test-local",
    "private-distribution staging",
)
A13_PATH_KINDS: tuple[str, ...] = ("happy", "cancel")
A13_ALL_PATH_KINDS: frozenset[str] = frozenset({"happy", "cancel", "error"})
A13_METHOD_KINDS: frozenset[str] = frozenset({
    "named-source",
    "organization",
    "system-browser",
    "passkey",
    "recovery-action",
})
A13_VIEWPORTS: tuple[tuple[str, int, int, float], ...] = (
    ("1440x900@1", 1440, 900, 1.0),
    ("390x844@1", 390, 844, 1.0),
    ("320x568@2", 320, 568, 2.0),
)
A13_LIVE_VALUES: frozenset[str] = frozenset({"polite", "assertive", "off", "none"})
A13_LANDING_OUTCOMES: frozenset[str] = frozenset({"success", "canceled", "error", "none"})

A13_DISJOINTNESS: tuple[str, ...] = (
    "Handoff code/state residue in URL, history or visible text -> A10 / auth-handoff-token-visible, never A13",
    "Callback landing on a non-begin origin -> A9 / auth-callback-origin, never A13",
    "Blank or line-less callback frame -> A1 / auth-destination-missing, never A13",
    "Two filled primaries on the method frame -> A4, never A13",
)

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_URL_RE = re.compile(r"https?://", re.IGNORECASE)
_TOP_KEYS = frozenset({
    "format",
    "attempt_id",
    "cell_id",
    "release_id",
    "surface",
    "environment_class",
    "is_canonical_origin",
    "expected_class_word",
    "viewport",
    "method_kind",
    "provider_label",
    "path_kind",
    "press",
    "navigation",
    "cue",
    "landing",
    "evidence",
})
_PRESS_KEYS = frozenset({"activation_events_until_offorigin", "first_press_ts_ms"})
_NAV_KEYS = frozenset({"occurred", "off_origin", "initiated_by_press", "start_ts_ms"})
_CUE_BASE_KEYS = frozenset({
    "snapshot_taken",
    "present",
    "live",
    "visible_near_control",
    "names_provider",
    "return_class_word_observed",
    "mutation_ts_ms",
})
_CUE_RETURN_KEYS = frozenset({"names_return_product", "names_return_target", "names_return_" + "lat" + "vor"})
_LANDING_KEYS = frozenset({"applicable", "origin_is_begin", "outcome", "banner"})
_BANNER_KEYS = frozenset({
    "captured",
    "present",
    "names_account",
    "class_word_observed",
    "blocking",
    "visible_ms",
    "dismissed",
    "shown_again_on_reload",
})
_EVIDENCE_KEYS = frozenset({"pre_nav_ax_digest", "banner_timeline_digest"})


def materialize_a13_enumeration(
    *,
    methods: Sequence[str] = ("named-source",),
    surfaces: Sequence[str] = A13_SURFACES_LEAVE,
    environments: Sequence[str] = A13_ENVIRONMENTS,
    viewports: Sequence[str] = tuple(v[0] for v in A13_VIEWPORTS),
    path_kinds: Sequence[str] = A13_PATH_KINDS,
) -> dict[str, Any]:
    """Materialize the pre-declared A13 tuple set and its SHA-256 before capture."""
    cell_ids = sorted(
        {
            f"A13|{surface}|{env}|{viewport}|{method}|{path_kind}"
            for surface in surfaces
            for env in environments
            for viewport in viewports
            for method in methods
            for path_kind in path_kinds
        }
    )
    if len(cell_ids) < A13_MIN_CELLS:
        raise ValueError(f"A13 enumeration requires at least {A13_MIN_CELLS} cells, got {len(cell_ids)}")
    canonical = (json.dumps(cell_ids, separators=(",", ":")) + "\n").encode("utf-8")
    return {
        "format": A13_ENUMERATION_FORMAT,
        "min_cells": A13_MIN_CELLS,
        "cell_count": len(cell_ids),
        "cell_ids": tuple(cell_ids),
        "sha256": hashlib.sha256(canonical).hexdigest(),
    }


A13_DEFAULT_ENUMERATION = materialize_a13_enumeration()

A13_POLICY: Mapping[str, Any] = {
    "format": "auth-observation-policy/1",
    "row": A13_ROW,
    "smell": A13_SMELL,
    "trace_schema": A13_TRACE_FORMAT,
    "oracle_version": A13_ORACLE_VERSION,
    "oracle_sha256": A13_ORACLE_SHA256,
    "enumeration_format": A13_ENUMERATION_FORMAT,
    "enumeration_min_cells": A13_MIN_CELLS,
    "default_enumeration_sha256": A13_DEFAULT_ENUMERATION["sha256"],
    "facets": A13_FACETS,
    "disjointness": A13_DISJOINTNESS,
}


_A13_VIEWPORT_MAP: Mapping[str, tuple[int, int, float]] = {
    label: (w, h, float(z)) for label, w, h, z in A13_VIEWPORTS
}


def _format_viewport(width: int, height: int, zoom: int | float) -> str:
    z = float(zoom)
    z_text = str(int(z)) if z.is_integer() else f"{z:g}"
    return f"{width}x{height}@{z_text}"


def _valid_a13_cell_id(cell_id: str) -> tuple[str, str, str, str, str] | None:
    if not isinstance(cell_id, str):
        return None
    parts = cell_id.split("|")
    if len(parts) != 6 or parts[0] != "A13":
        return None
    surface, env, viewport, method, path_kind = parts[1:]
    if (
        surface not in A13_ALL_SURFACES
        or env not in set(A13_ENVIRONMENTS)
        or viewport not in _A13_VIEWPORT_MAP
        or method not in A13_METHOD_KINDS
        or path_kind not in A13_ALL_PATH_KINDS
    ):
        return None
    return surface, env, viewport, method, path_kind


def _is_num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _cue_names_return(cue: Mapping[str, Any]) -> bool:
    for key in _CUE_RETURN_KEYS:
        if key in cue:
            return bool(cue[key])
    return False


def validate_hop_trace(trace: Mapping[str, Any]) -> None:
    """Validate one observation strictly against `auth-hop-trace/1` and privacy boundaries."""
    if not isinstance(trace, Mapping):
        raise ValueError("trace must be a mapping")
    keys = set(trace.keys())
    if keys != _TOP_KEYS:
        missing = sorted(_TOP_KEYS - keys)
        extra = sorted(keys - _TOP_KEYS)
        raise ValueError(f"auth-hop-trace/1 key mismatch: missing={missing}, extra={extra}")

    if trace["format"] != A13_TRACE_FORMAT:
        raise ValueError(f"expected format {A13_TRACE_FORMAT!r}")
    for field in ("attempt_id", "cell_id", "release_id"):
        val = trace[field]
        if not isinstance(val, str) or not val.strip():
            raise ValueError(f"{field} must be a non-empty string")
    if trace["surface"] not in A13_ALL_SURFACES:
        raise ValueError(f"invalid surface: {trace['surface']!r}")
    if trace["environment_class"] not in set(A13_ENVIRONMENTS):
        raise ValueError(f"invalid environment_class: {trace['environment_class']!r}")
    if not isinstance(trace["is_canonical_origin"], bool):
        raise ValueError("is_canonical_origin must be boolean")
    ecw = trace["expected_class_word"]
    if trace["is_canonical_origin"] and ecw is not None:
        raise ValueError("expected_class_word must be null on canonical origin")
    if not trace["is_canonical_origin"] and (not isinstance(ecw, str) or not ecw.strip()):
        raise ValueError("expected_class_word must be non-empty off canonical origin")

    vp = trace["viewport"]
    if not isinstance(vp, Mapping) or set(vp.keys()) != {"width", "height", "zoom"}:
        raise ValueError("viewport must carry width, height, zoom")
    if not (_is_int(vp["width"]) and _is_int(vp["height"]) and _is_num(vp["zoom"])):
        raise ValueError("viewport dimensions must be numeric")
    if vp["width"] <= 0 or vp["height"] <= 0 or vp["zoom"] <= 0:
        raise ValueError("viewport dimensions and zoom must be positive")

    if trace["method_kind"] not in A13_METHOD_KINDS:
        raise ValueError(f"invalid method_kind: {trace['method_kind']!r}")
    pl = trace["provider_label"]
    if not isinstance(pl, str) or _URL_RE.search(pl):
        raise ValueError("provider_label must be a display string and never a URL")
    if trace["path_kind"] not in A13_ALL_PATH_KINDS:
        raise ValueError(f"invalid path_kind: {trace['path_kind']!r}")
    parsed_cell = _valid_a13_cell_id(trace["cell_id"])
    if parsed_cell is None:
        raise ValueError(f"cell_id violates A13 grammar: {trace['cell_id']!r}")
    expected_cell = (
        trace["surface"],
        trace["environment_class"],
        _format_viewport(vp["width"], vp["height"], vp["zoom"]),
        trace["method_kind"],
        trace["path_kind"],
    )
    if parsed_cell != expected_cell:
        raise ValueError(f"cell_id {trace['cell_id']!r} disagrees with trace dimensions")

    press = trace["press"]
    if not isinstance(press, Mapping) or set(press.keys()) != _PRESS_KEYS:
        raise ValueError("press object schema mismatch")
    acts = press["activation_events_until_offorigin"]
    if acts is not None and (not _is_int(acts) or acts < 0):
        raise ValueError("activation_events_until_offorigin must be non-negative int or null")
    if press["first_press_ts_ms"] is not None and not _is_num(press["first_press_ts_ms"]):
        raise ValueError("first_press_ts_ms must be number or null")

    nav = trace["navigation"]
    if not isinstance(nav, Mapping) or set(nav.keys()) != _NAV_KEYS:
        raise ValueError("navigation object schema mismatch")
    for bkey in ("occurred", "off_origin", "initiated_by_press"):
        if not isinstance(nav[bkey], bool):
            raise ValueError(f"navigation.{bkey} must be boolean")
    if nav["off_origin"] and not nav["occurred"]:
        raise ValueError("navigation.off_origin cannot be true when navigation.occurred is false")
    if nav["start_ts_ms"] is not None and not _is_num(nav["start_ts_ms"]):
        raise ValueError("navigation.start_ts_ms must be number or null")

    cue = trace["cue"]
    if not isinstance(cue, Mapping):
        raise ValueError("cue must be a mapping")
    cue_keys = set(cue.keys())
    return_keys_present = cue_keys & _CUE_RETURN_KEYS
    if len(return_keys_present) != 1 or (cue_keys - return_keys_present) != _CUE_BASE_KEYS:
        raise ValueError("cue object schema mismatch")
    for bkey in ("snapshot_taken", "present", "visible_near_control", "names_provider"):
        if not isinstance(cue[bkey], bool):
            raise ValueError(f"cue.{bkey} must be boolean")
    if not isinstance(cue[next(iter(return_keys_present))], bool):
        raise ValueError("cue return-name witness must be boolean")
    if cue["live"] not in A13_LIVE_VALUES:
        raise ValueError(f"invalid cue.live: {cue['live']!r}")
    if cue["return_class_word_observed"] is not None and not isinstance(cue["return_class_word_observed"], str):
        raise ValueError("cue.return_class_word_observed must be string or null")
    if cue["mutation_ts_ms"] is not None and not _is_num(cue["mutation_ts_ms"]):
        raise ValueError("cue.mutation_ts_ms must be number or null")

    land = trace["landing"]
    if not isinstance(land, Mapping) or set(land.keys()) != _LANDING_KEYS:
        raise ValueError("landing object schema mismatch")
    if not isinstance(land["applicable"], bool) or not isinstance(land["origin_is_begin"], bool):
        raise ValueError("landing.applicable and origin_is_begin must be boolean")
    if land["outcome"] not in A13_LANDING_OUTCOMES:
        raise ValueError(f"invalid landing.outcome: {land['outcome']!r}")

    banner = land["banner"]
    if not isinstance(banner, Mapping) or set(banner.keys()) != _BANNER_KEYS:
        raise ValueError("landing.banner object schema mismatch")
    for bkey in ("captured", "present", "names_account", "blocking", "dismissed", "shown_again_on_reload"):
        if not isinstance(banner[bkey], bool):
            raise ValueError(f"landing.banner.{bkey} must be boolean")
    if banner["class_word_observed"] is not None and not isinstance(banner["class_word_observed"], str):
        raise ValueError("landing.banner.class_word_observed must be string or null")
    if banner["visible_ms"] is not None and not _is_num(banner["visible_ms"]):
        raise ValueError("landing.banner.visible_ms must be number or null")

    ev = trace["evidence"]
    if not isinstance(ev, Mapping) or set(ev.keys()) != _EVIDENCE_KEYS:
        raise ValueError("evidence object schema mismatch")
    for dkey in _EVIDENCE_KEYS:
        dval = ev[dkey]
        if dval is not None and (not isinstance(dval, str) or not _SHA256_RE.fullmatch(dval)):
            raise ValueError(f"evidence.{dkey} must be 64-hex SHA-256 or null")


def _class_ok(trace: Mapping[str, Any], observed: str | None) -> bool:
    if trace["is_canonical_origin"]:
        return observed is None
    return observed == trace["expected_class_word"]


def evaluate_a13_trace(trace: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    """Apply A13 oracle rules H0-H4 and R0-R6 to one validated `auth-hop-trace/1`.

    Returns `(missing_reasons, facets)`. Non-begin landings (`origin_is_begin == False`)
    are handed to A9 and skipped here per the disjointness rules.
    """
    missing: list[str] = []
    facets: list[str] = []
    nav, cue, press = trace["navigation"], trace["cue"], trace["press"]

    if nav["off_origin"]:
        if not cue["snapshot_taken"]:
            missing.append("pre-navigation accessibility snapshot absent")
        elif trace["evidence"].get("pre_nav_ax_digest") is None:
            missing.append("pre-navigation accessibility snapshot digest absent")
        else:
            if not nav["initiated_by_press"]:
                facets.append("unprompted-hop")
            if (
                not cue["present"]
                or cue["live"] not in LIVE_OK
                or cue["mutation_ts_ms"] is None
                or nav["start_ts_ms"] is None
                or cue["mutation_ts_ms"] > nav["start_ts_ms"]
            ):
                facets.append("leave-cue-missing")
            elif not (
                cue["names_provider"]
                and cue["visible_near_control"]
                and _cue_names_return(cue)
                and _class_ok(trace, cue["return_class_word_observed"])
            ):
                facets.append("leave-cue-incomplete")
            if trace["path_kind"] == "happy" and nav["initiated_by_press"]:
                acts = press["activation_events_until_offorigin"]
                if acts is None or acts == 0:
                    missing.append("press activation count unmeasured on happy path")
                elif acts > 1:
                    facets.append("extra-press")

    land = trace["landing"]
    if land["applicable"] and land["origin_is_begin"]:
        banner = land["banner"]
        if not banner["captured"]:
            missing.append("arrival banner timeline absent")
        elif trace["evidence"].get("banner_timeline_digest") is None:
            missing.append("arrival banner timeline digest absent")
        elif land["outcome"] == "success":
            if not banner["present"]:
                facets.append("arrival-unconfirmed")
            else:
                if not (banner["names_account"] and _class_ok(trace, banner["class_word_observed"])):
                    facets.append("arrival-incomplete")
                if banner["blocking"]:
                    facets.append("arrival-blocking")
                if banner["visible_ms"] is None:
                    missing.append("banner visible_ms absent")
                elif banner["dismissed"]:
                    if banner["visible_ms"] > DWELL_MS + DWELL_TOL_MS:
                        facets.append("arrival-dwell")
                elif abs(banner["visible_ms"] - DWELL_MS) > DWELL_TOL_MS:
                    facets.append("arrival-dwell")
                if banner["shown_again_on_reload"]:
                    facets.append("arrival-repeated")
        elif banner["present"]:
            facets.append("false-arrival")

    return missing, facets


def _evidence_digest(trace: Mapping[str, Any], facet: str) -> str | None:
    ev = trace["evidence"]
    if facet in ("unprompted-hop", "leave-cue-missing", "leave-cue-incomplete", "extra-press"):
        return ev.get("pre_nav_ax_digest")
    return ev.get("banner_timeline_digest")


def evaluate_a13(
    expected_cell_ids: Sequence[str],
    traces: Sequence[Mapping[str, Any]],
    *,
    enforce_min_cells: bool = True,
    expected_enumeration_sha256: str | None = None,
) -> dict[str, Any]:
    """Evaluate a trace corpus against a pre-declared A13 enumeration.

    Exit codes:
      - `2`: enumeration under min_cells, schema violation, missing/duplicate/extra cell, or H0/R0
      - `1`: complete corpus with >= 1 A13 finding
      - `0`: complete and clean
    Findings measured on complete cells are always preserved alongside exit 2.
    """
    expected_set = set(expected_cell_ids)
    expected_sorted = sorted(expected_set)
    enum_sha = hashlib.sha256(
        (json.dumps(expected_sorted, separators=(",", ":")) + "\n").encode("utf-8")
    ).hexdigest()

    missing: list[dict[str, str]] = []
    findings: list[dict[str, Any]] = []
    if enforce_min_cells and len(expected_set) < A13_MIN_CELLS:
        missing.append({
            "cell_id": "",
            "reason": f"A13 enumeration has {len(expected_set)} cells; minimum is {A13_MIN_CELLS}",
        })
    if expected_enumeration_sha256 is not None and enum_sha != expected_enumeration_sha256:
        missing.append({
            "cell_id": "",
            "reason": f"A13 enumeration sha256 {enum_sha} differs from declared {expected_enumeration_sha256}",
        })
    for cid in expected_sorted:
        if _valid_a13_cell_id(cid) is None:
            missing.append({
                "cell_id": str(cid),
                "reason": "expected cell_id violates A13 grammar",
            })

    seen: dict[str, Mapping[str, Any]] = {}
    dup: list[str] = []
    for idx, trace in enumerate(traces):
        try:
            validate_hop_trace(trace)
        except ValueError as exc:
            cid = str(trace.get("cell_id", f"trace[{idx}]")) if isinstance(trace, Mapping) else f"trace[{idx}]"
            missing.append({"cell_id": cid, "reason": f"invalid auth-hop-trace/1: {exc}"})
            continue
        cid = trace["cell_id"]
        if cid in seen:
            dup.append(cid)
        seen[cid] = trace

    for cid in sorted(expected_set - set(seen)):
        missing.append({"cell_id": cid, "reason": "expected cell not captured"})
    for cid in dup:
        missing.append({"cell_id": cid, "reason": "duplicate cell"})
    for cid in sorted(set(seen) - expected_set):
        missing.append({"cell_id": cid, "reason": "cell outside the pre-declared enumeration"})

    unannounced = 0
    unconfirmed = 0
    presses: list[int] = []
    dwells_s: list[float] = []

    for cid in sorted(seen):
        trace = seen[cid]
        m_reasons, facets = evaluate_a13_trace(trace)
        for reason in m_reasons:
            missing.append({"cell_id": cid, "reason": reason})
        for facet in facets:
            findings.append({
                "cell_id": cid,
                "row": A13_ROW,
                "smell": A13_SMELL,
                "facet": facet,
                "evidence_digest": _evidence_digest(trace, facet),
            })
        if any(f in HOP_FACETS for f in facets):
            unannounced += 1
        if any(f in RETURN_FACETS for f in facets):
            unconfirmed += 1
        if (
            trace["path_kind"] == "happy"
            and trace["navigation"]["off_origin"]
            and trace["navigation"]["initiated_by_press"]
            and trace["press"]["activation_events_until_offorigin"] is not None
        ):
            presses.append(trace["press"]["activation_events_until_offorigin"])
        land = trace["landing"]
        if (
            land["applicable"]
            and land["origin_is_begin"]
            and land["outcome"] == "success"
            and land["banner"]["captured"]
            and land["banner"]["present"]
            and not land["banner"]["dismissed"]
            and land["banner"]["visible_ms"] is not None
        ):
            dwells_s.append(land["banner"]["visible_ms"] / 1000.0)

    exit_code = 2 if missing else (1 if findings else 0)
    ci_status = "incomplete" if exit_code == 2 else ("fail" if exit_code == 1 else "pass")
    for item in findings:
        item["ci_status"] = ci_status

    metrics = {
        "unannounced_external_hops": unannounced,
        "unconfirmed_returns": unconfirmed,
        "presses_to_leave_for_provider_happy_path_max": max(presses) if presses else None,
        "presses_to_leave_for_provider_happy_path_min": min(presses) if presses else None,
        "arrival_banner_dwell_s_min": min(dwells_s) if dwells_s else None,
        "arrival_banner_dwell_s_max": max(dwells_s) if dwells_s else None,
    }
    return {
        "exit": exit_code,
        "ci_status": ci_status,
        "findings": findings,
        "missing": missing,
        "metrics": metrics,
        "policy": {
            "oracle_version": A13_ORACLE_VERSION,
            "oracle_sha256": A13_ORACLE_SHA256,
            "enumeration_format": A13_ENUMERATION_FORMAT,
            "enumeration_sha256": enum_sha,
            "enumeration_cells": len(expected_set),
            "min_cells": A13_MIN_CELLS,
        },
    }


def evaluate_auth_observations(
    *,
    pages: Mapping[str, str] | None = None,
    origin: str | None = None,
    context: Any = None,
    product: str | None = None,
    auth_gate_options: Mapping[str, Any] | None = None,
    a13_expected_cell_ids: Sequence[str] | None = None,
    a13_traces: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Additive A-row evaluator composing existing `auth_surface_smells` with row A13 traces.

    Existing A1-A12 / `auth_surface_smells` outcomes are preserved verbatim with zero A13 cross-talk.
    """
    surface_findings: list[dict[str, str]] = []
    surface_unresolved = False
    if pages is not None:
        opts = dict(auth_gate_options or {})
        if origin is None or product is None or (context is None and opts.get("mounted") is None):
            raise ValueError("pages evaluation requires origin, product, and context or mounted reader")
        smells = auth_surface_smells(pages, origin=origin, context=context, product=product, **opts)
        for s in smells:
            row = {"smell": s.code, "route": s.route, "detail": s.detail}
            if hasattr(s, "verdict"):
                row["verdict"] = s.verdict
                if s.verdict in ("insufficient-evidence", "unavailable"):
                    surface_unresolved = True
            surface_findings.append(row)

    a13_result: dict[str, Any] | None = None
    if a13_traces is not None:
        if a13_expected_cell_ids is None:
            raise ValueError("a13_traces evaluation requires pre-declared a13_expected_cell_ids")
        a13_result = evaluate_a13(a13_expected_cell_ids, a13_traces)
    elif a13_expected_cell_ids is not None:
        a13_result = evaluate_a13(a13_expected_cell_ids, ())

    a13_exit = a13_result["exit"] if a13_result is not None else 0
    surface_exit = 2 if surface_unresolved else (1 if surface_findings else 0)
    exit_code = 2 if (a13_exit == 2 or surface_exit == 2) else (1 if (a13_exit == 1 or surface_exit == 1) else 0)
    return {
        "exit": exit_code,
        "surface_findings": surface_findings,
        "a13": a13_result,
        "policy": dict(A13_POLICY),
    }
