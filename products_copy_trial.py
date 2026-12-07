"""Hero copy five-second recall trial: allocation, blind grading kappa gate, bootstrap and adoption rule.

Pure, deterministic, tenant-agnostic implementation of the five-second hero copy trial protocol
and decide contract. Nothing here fetches, opens a store, writes files or starts a process.

- `assign(seed, stratum, k)` assigns arms (`A`, `B`, `C`) in permuted blocks of size 3 using
  SHA-256 so every stratum stays balanced within 1 per arm after every arrival and results match
  across processes.
- `validate_response(row)` enforces the privacy-safe stored response schema and rejects any
  identity or unknown fields.
- `cohens_kappa(pairs)` computes two-grader Cohen's kappa with explicit degenerate (`pe == 1`)
  and high-prevalence diagnostics.
- `clopper_pearson_interval(x, n)` computes exact two-sided 95% Clopper-Pearson binomial bounds
  in pure standard-library Python.
- `summarize_estimates(responses, ...)` computes per-viewport and unweighted-pooled recall means
  and participant-bootstrap intervals (`None` for any empty arm or block, never `0`), plus exact
  false-recall upper bounds.
- `decide(responses, ...)` runs status checks in fixed order:
  1. `fixture-mismatch` (no estimates returned)
  2. `insufficient-sample` (every `(viewport, arm)` cell needs at least `min_per_cell` valid rows)
  3. `agreement-below-gate` (Cohen's kappa >= 0.70 per proposition and false-recall flag on first 40)
  4. `decided` (adoption decision + separate prediction verdict and registered falsifiers hit).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import hashlib
import itertools
import math
import random
import re
from typing import Any

__all__ = (
    "ARMS",
    "ALLOWED_RESPONSE_FIELDS",
    "DEFAULT_BOOTSTRAP_B",
    "DEFAULT_FALSE_RECALL_CEILING",
    "DEFAULT_KAPPA_THRESHOLD",
    "DEFAULT_KAPPA_WINDOW",
    "DEFAULT_MIN_PER_CELL",
    "DEFAULT_VIEWPORT_FLOOR",
    "DEFAULT_VIEWPORTS",
    "FALSIFIER_A_B_LOWER",
    "FALSIFIER_A_FALSE_RECALL",
    "FALSIFIER_C_GE_A_GOAL",
    "FALSIFIER_VIEWPORT_REGRESSION",
    "PROBES",
    "PROPOSITIONS",
    "assign",
    "clopper_pearson_interval",
    "cohens_kappa",
    "decide",
    "summarize_estimates",
    "validate_response",
)

ARMS: tuple[str, ...] = ("A", "B", "C")
DEFAULT_VIEWPORTS: tuple[str, ...] = ("390x844", "1365x768")
PROPOSITIONS: tuple[str, ...] = ("goal", "delegated", "scope", "output")
PROBES: tuple[str, ...] = (
    "What does this product do with a goal?",
    "Who or what does the work?",
    "How much did it cover?",
    "Name one concrete output.",
)

DEFAULT_MIN_PER_CELL = 40
DEFAULT_KAPPA_WINDOW = 40
DEFAULT_KAPPA_THRESHOLD = 0.70
DEFAULT_PREVALENCE_THRESHOLD = 0.90
DEFAULT_PO_PREVALENCE_THRESHOLD = 0.95
DEFAULT_FALSE_RECALL_CEILING = 0.20
DEFAULT_VIEWPORT_FLOOR = -0.25
DEFAULT_BOOTSTRAP_B = 10000

FALSIFIER_A_B_LOWER = "A - B pooled lower bound <= 0"
FALSIFIER_A_FALSE_RECALL = "A false-recall upper bound > 20%"
FALSIFIER_C_GE_A_GOAL = "C >= A on goal recall (point estimate)"
FALSIFIER_VIEWPORT_REGRESSION = "either viewport has A - B < -0.25"

ALLOWED_RESPONSE_FIELDS: frozenset[str] = frozenset({
    "participant",
    "arm",
    "viewport",
    "prior_use",
    "fixture_digest",
    "exposure_ms",
    "visibility_ok",
    "dpr",
    "answers",
    "grades",
    "adjudicated",
    "false_recall",
    "false_recall_grades",
    "post_reveal_answers",
    "post_reveal_grades",
    "valid",
    "exclusion_reason",
})

_FORBIDDEN_IDENTITY_KEYS: frozenset[str] = frozenset({
    "name",
    "full_name",
    "first_name",
    "last_name",
    "participant_name",
    "email",
    "email_address",
    "phone",
    "phone_number",
    "ip",
    "ip_address",
    "user_agent",
    "username",
    "handle",
    "address",
})

_PERMUTATIONS: tuple[tuple[str, str, str], ...] = tuple(itertools.permutations(ARMS))
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_OPAQUE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{3,127}$")


def _normalize_prior_use(value: Any) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, str) and value in {"yes", "no"}:
        return value
    raise ValueError("prior_use must be a bool or 'yes'/'no'")


def _normalize_stratum(stratum: str | tuple[str, Any]) -> str:
    if isinstance(stratum, str):
        text = stratum.strip()
        if not text:
            raise ValueError("stratum must be non-empty")
        return text
    if isinstance(stratum, tuple) and len(stratum) == 2:
        viewport, prior_use = stratum
        if not isinstance(viewport, str) or not viewport.strip():
            raise ValueError("stratum viewport must be a non-empty string")
        return f"{viewport.strip()}|{_normalize_prior_use(prior_use)}"
    raise ValueError("stratum must be a non-empty string or (viewport, prior_use) tuple")


def assign(seed: str | int, stratum: str | tuple[str, Any], k: int) -> str:
    """Assign an arm (`'A'`, `'B'`, or `'C'`) deterministically in permuted blocks of size 3.

    `k` is the 0-based arrival index inside `stratum`. Within each block `floor(k / 3)` the
    three arms appear once in a permutation seeded by `sha256(seed | stratum | block)`.
    """
    if isinstance(seed, bool) or not isinstance(seed, (str, int)):
        raise ValueError("seed must be a string or integer")
    seed_str = str(seed)
    if not seed_str:
        raise ValueError("seed must be non-empty")
    if isinstance(k, bool) or not isinstance(k, int) or k < 0:
        raise ValueError("k must be a non-negative integer")

    stratum_key = _normalize_stratum(stratum)
    block_index = k // 3
    offset = k % 3
    digest = hashlib.sha256(f"{seed_str}|{stratum_key}|{block_index}".encode("utf-8")).digest()
    perm_index = int.from_bytes(digest[:8], "big") % len(_PERMUTATIONS)
    return _PERMUTATIONS[perm_index][offset]


def _check_binary(value: Any, label: str) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int) and value in (0, 1):
        return value
    raise ValueError(f"{label} must be 0 or 1")


def _parse_adjudicated(value: Any) -> tuple[int, int, int, int]:
    if isinstance(value, Mapping):
        if set(value.keys()) != set(PROPOSITIONS):
            raise ValueError("adjudicated mapping must contain exactly the four propositions")
        return tuple(_check_binary(value[p], f"adjudicated[{p}]") for p in PROPOSITIONS)  # type: ignore[return-value]
    if isinstance(value, (list, tuple)) and len(value) == 4:
        return tuple(_check_binary(v, f"adjudicated[{i}]") for i, v in enumerate(value))  # type: ignore[return-value]
    raise ValueError("adjudicated must be a 4-item sequence or proposition mapping of 0/1")


def _parse_grades(value: Any) -> tuple[tuple[int, int], tuple[int, int], tuple[int, int], tuple[int, int]]:
    if isinstance(value, Mapping):
        if set(value.keys()) != set(PROPOSITIONS):
            raise ValueError("grades mapping must contain exactly the four propositions")
        items = [value[p] for p in PROPOSITIONS]
    elif isinstance(value, (list, tuple)) and len(value) == 4:
        items = list(value)
    else:
        raise ValueError("grades must be a 4-item sequence or proposition mapping of [g1, g2] pairs")

    pairs: list[tuple[int, int]] = []
    for idx, pair in enumerate(items):
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError(f"grades[{idx}] must be a 2-item [g1, g2] pair")
        pairs.append((_check_binary(pair[0], f"grades[{idx}][0]"), _check_binary(pair[1], f"grades[{idx}][1]")))
    return tuple(pairs)  # type: ignore[return-value]


def validate_response(
    row: Mapping[str, Any],
    *,
    viewports: Sequence[str] = DEFAULT_VIEWPORTS,
) -> dict[str, Any]:
    """Validate one stored participant response against the privacy-safe schema (S6-privacy).

    Rejects any identity or unknown field (strict allowlist) and returns a normalized copy.
    """
    if not isinstance(row, Mapping):
        raise ValueError("response row must be a mapping")

    keys = set(row.keys())
    forbidden = sorted(keys & _FORBIDDEN_IDENTITY_KEYS)
    if forbidden:
        raise ValueError(f"identity field rejected by response schema: {', '.join(forbidden)}")
    extra = sorted(keys - ALLOWED_RESPONSE_FIELDS)
    if extra:
        raise ValueError(f"unknown field rejected by response schema: {', '.join(extra)}")

    for required in ("participant", "arm", "viewport", "prior_use", "fixture_digest"):
        if required not in row:
            raise ValueError(f"missing required field: {required}")

    participant = row["participant"]
    if not isinstance(participant, str) or not _OPAQUE_ID_RE.fullmatch(participant):
        raise ValueError("participant must be an opaque random identifier (UUID or token, no spaces or email)")

    arm = row["arm"]
    if arm not in ARMS:
        raise ValueError(f"arm must be one of {ARMS}")

    viewport = row["viewport"]
    if not isinstance(viewport, str) or viewport not in set(viewports):
        raise ValueError(f"viewport must be one of {tuple(viewports)}")

    prior_use = _normalize_prior_use(row["prior_use"])

    fixture_digest = row["fixture_digest"]
    if not isinstance(fixture_digest, str) or not _SHA256_RE.fullmatch(fixture_digest):
        raise ValueError("fixture_digest must be a 64-character lowercase hex SHA-256")

    valid = row.get("valid", True)
    if not isinstance(valid, bool):
        raise ValueError("valid must be a boolean")

    exclusion_reason = row.get("exclusion_reason")
    if exclusion_reason is not None and (not isinstance(exclusion_reason, str) or not exclusion_reason.strip()):
        raise ValueError("exclusion_reason must be None or a non-empty string")
    if not valid and exclusion_reason is None:
        raise ValueError("invalid response must carry a non-empty exclusion_reason")

    if "exposure_ms" in row and row["exposure_ms"] is not None:
        exp = row["exposure_ms"]
        if isinstance(exp, bool) or not isinstance(exp, (int, float)) or not math.isfinite(exp) or exp < 0:
            raise ValueError("exposure_ms must be a finite non-negative number")

    if "visibility_ok" in row and row["visibility_ok"] is not None:
        if not isinstance(row["visibility_ok"], bool):
            raise ValueError("visibility_ok must be a boolean")

    if "dpr" in row and row["dpr"] is not None:
        dpr = row["dpr"]
        if isinstance(dpr, bool) or not isinstance(dpr, (int, float)) or not math.isfinite(dpr) or dpr <= 0:
            raise ValueError("dpr must be a finite positive number")

    for ans_field in ("answers", "post_reveal_answers"):
        if ans_field in row and row[ans_field] is not None:
            ans = row[ans_field]
            if not isinstance(ans, (list, tuple)) or len(ans) != 4 or not all(isinstance(s, str) for s in ans):
                raise ValueError(f"{ans_field} must be a 4-item sequence of strings")

    if "grades" in row and row["grades"] is not None:
        _parse_grades(row["grades"])

    if "adjudicated" in row and row["adjudicated"] is not None:
        _parse_adjudicated(row["adjudicated"])

    if "false_recall" in row and row["false_recall"] is not None:
        _check_binary(row["false_recall"], "false_recall")

    if "false_recall_grades" in row and row["false_recall_grades"] is not None:
        frg = row["false_recall_grades"]
        if not isinstance(frg, (list, tuple)) or len(frg) != 2:
            raise ValueError("false_recall_grades must be a 2-item [g1, g2] pair")
        _check_binary(frg[0], "false_recall_grades[0]")
        _check_binary(frg[1], "false_recall_grades[1]")

    if "post_reveal_grades" in row and row["post_reveal_grades"] is not None:
        prg = row["post_reveal_grades"]
        if isinstance(prg, (list, tuple)) and len(prg) == 4:
            for i, v in enumerate(prg):
                _check_binary(v, f"post_reveal_grades[{i}]")
        else:
            raise ValueError("post_reveal_grades must be a 4-item sequence of 0/1")

    normalized = dict(row)
    normalized["prior_use"] = prior_use
    normalized["valid"] = valid
    return normalized


def cohens_kappa(
    pairs: Sequence[tuple[int, int]],
    *,
    threshold: float = DEFAULT_KAPPA_THRESHOLD,
    prevalence_threshold: float = DEFAULT_PREVALENCE_THRESHOLD,
    po_threshold: float = DEFAULT_PO_PREVALENCE_THRESHOLD,
) -> dict[str, Any]:
    """Compute binary Cohen's kappa with explicit degenerate (`pe == 1`) and prevalence reporting."""
    n = len(pairs)
    if n == 0:
        return {"kappa": None, "po": None, "prevalence": None, "degenerate": True}

    norm = [(_check_binary(a, "g1"), _check_binary(b, "g2")) for a, b in pairs]
    agree = sum(1 for a, b in norm if a == b)
    po = agree / n
    p1 = sum(1 for a, _ in norm if a == 1) / n
    p2 = sum(1 for _, b in norm if b == 1) / n
    pe = p1 * p2 + (1.0 - p1) * (1.0 - p2)
    p_bar = 0.5 * (p1 + p2)
    prevalence = max(p_bar, 1.0 - p_bar)

    if pe >= 1.0:
        return {
            "kappa": None,
            "po": po,
            "prevalence": prevalence,
            "degenerate": True,
        }

    kappa = (po - pe) / (1.0 - pe)
    if abs(kappa) < 1e-15:
        kappa = 0.0
    result: dict[str, Any] = {
        "kappa": kappa,
        "po": po,
        "prevalence": prevalence,
        "degenerate": False,
    }
    if kappa < threshold and prevalence > prevalence_threshold and po >= po_threshold:
        result["reason"] = "prevalence"
    return result


def _kappa_row_passes(row: Mapping[str, Any], threshold: float = DEFAULT_KAPPA_THRESHOLD) -> bool:
    if row["degenerate"]:
        return row["po"] == 1.0
    return row["kappa"] is not None and row["kappa"] >= threshold


# --- Exact Clopper-Pearson binomial CI via stdlib regularized incomplete beta ---

def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction for regularized incomplete beta (modified Lentz's method)."""
    max_iter = 200
    eps = 3.0e-12
    fpmin = 1.0e-300
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def _regularized_incomplete_beta(x: float, a: float, b: float) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    log_bt = (
        math.lgamma(a + b)
        - math.lgamma(a)
        - math.lgamma(b)
        + a * math.log(x)
        + b * math.log(1.0 - x)
    )
    bt = math.exp(log_bt)
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def _beta_ppf(q: float, a: float, b: float) -> float:
    if q <= 0.0:
        return 0.0
    if q >= 1.0:
        return 1.0
    lo, hi = 0.0, 1.0
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if _regularized_incomplete_beta(mid, a, b) < q:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-12:
            break
    return 0.5 * (lo + hi)


def clopper_pearson_interval(x: int, n: int, *, alpha: float = 0.05) -> dict[str, Any] | None:
    """Exact two-sided (1 - alpha) Clopper-Pearson confidence interval for x / n.

    Returns None when n == 0 (never 0).
    """
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        raise ValueError("n must be a non-negative integer")
    if isinstance(x, bool) or not isinstance(x, int) or x < 0 or x > n:
        raise ValueError("x must be an integer in [0, n]")
    if n == 0:
        return None
    lo = 0.0 if x == 0 else _beta_ppf(alpha / 2.0, float(x), float(n - x + 1))
    hi = 1.0 if x == n else _beta_ppf(1.0 - alpha / 2.0, float(x + 1), float(n - x))
    return {"x": x, "n": n, "lo": lo, "hi": hi}


def _percentile(sorted_vals: Sequence[float], pct: float) -> float:
    n = len(sorted_vals)
    if n == 1:
        return sorted_vals[0]
    pos = (pct / 100.0) * (n - 1)
    lo_idx = int(math.floor(pos))
    hi_idx = int(math.ceil(pos))
    if lo_idx == hi_idx:
        return sorted_vals[lo_idx]
    weight = pos - lo_idx
    return sorted_vals[lo_idx] * (1.0 - weight) + sorted_vals[hi_idx] * weight


def _cell_bootstrap_means(values: Sequence[float], b_reps: int, seed_label: str) -> list[float]:
    n = len(values)
    rng = random.Random(hashlib.sha256(seed_label.encode("utf-8")).digest())
    inv_n = 1.0 / n
    choices = rng.choices
    total = sum
    return [total(choices(values, k=n)) * inv_n for _ in range(b_reps)]


def _recall_score(row: Mapping[str, Any]) -> int:
    return sum(_parse_adjudicated(row["adjudicated"]))


def summarize_estimates(
    responses: Sequence[Mapping[str, Any]],
    *,
    viewports: Sequence[str] = DEFAULT_VIEWPORTS,
    bootstrap_b: int = DEFAULT_BOOTSTRAP_B,
    bootstrap_seed: int | str = 0,
) -> dict[str, Any]:
    """Compute per-arm recall estimates, unweighted viewport pooling, contrasts and false-recall CIs.

    Empty arms or empty viewport blocks produce `None` (never `0`).
    """
    if type(bootstrap_b) is not int or bootstrap_b < 1:
        raise ValueError("bootstrap_b must be an integer >= 1")
    valid_rows = [validate_response(r, viewports=viewports) for r in responses if r.get("valid", True)]
    vp_list = tuple(viewports)
    n_vp = len(vp_list)
    if n_vp == 0:
        raise ValueError("viewports must be non-empty")

    cells: dict[tuple[str, str], list[int]] = {
        (arm, vp): [] for arm in ARMS for vp in vp_list
    }
    prop_cells: dict[tuple[str, str, str], list[int]] = {
        (arm, vp, prop): [] for arm in ARMS for vp in vp_list for prop in PROPOSITIONS
    }
    false_recalls: dict[str, list[int]] = {arm: [] for arm in ARMS}

    for row in valid_rows:
        if row.get("adjudicated") is None or row.get("false_recall") is None:
            raise ValueError(f"row for participant {row['participant']!r} is ungraded")
        arm = row["arm"]
        vp = row["viewport"]
        adj = _parse_adjudicated(row["adjudicated"])
        cells[(arm, vp)].append(sum(adj))
        for prop, val in zip(PROPOSITIONS, adj):
            prop_cells[(arm, vp, prop)].append(val)
        false_recalls[arm].append(_check_binary(row["false_recall"], "false_recall"))

    cell_boots: dict[tuple[str, str], list[float] | None] = {}
    estimates: dict[str, Any] = {}

    for arm in ARMS:
        by_vp: dict[str, dict[str, float] | None] = {}
        for vp in vp_list:
            vals = cells[(arm, vp)]
            if not vals:
                by_vp[vp] = None
                cell_boots[(arm, vp)] = None
            else:
                mean_val = sum(vals) / len(vals)
                boots = _cell_bootstrap_means(vals, bootstrap_b, f"{bootstrap_seed}|{arm}|{vp}")
                cell_boots[(arm, vp)] = boots
                sorted_b = sorted(boots)
                by_vp[vp] = {
                    "mean": mean_val,
                    "lo": _percentile(sorted_b, 2.5),
                    "hi": _percentile(sorted_b, 97.5),
                }

        if any(by_vp[vp] is None for vp in vp_list):
            pooled = None
        else:
            pooled_mean = sum(by_vp[vp]["mean"] for vp in vp_list) / n_vp  # type: ignore[index]
            pooled_boots = sorted(
                sum(cell_boots[(arm, vp)][i] for vp in vp_list) / n_vp  # type: ignore[index]
                for i in range(bootstrap_b)
            )
            pooled = {
                "mean": pooled_mean,
                "lo": _percentile(pooled_boots, 2.5),
                "hi": _percentile(pooled_boots, 97.5),
            }

        fr_vals = false_recalls[arm]
        fr_ci = clopper_pearson_interval(sum(fr_vals), len(fr_vals)) if fr_vals else None

        estimates[arm] = {
            "pooled": pooled,
            "by_viewport": by_vp,
            "false_recall": fr_ci,
        }

    # Contrasts: A - B, C - B, A - C (pooled unweighted across viewports + per-viewport point diffs)
    contrasts: dict[str, Any] = {}
    for left, right in (("A", "B"), ("C", "B"), ("A", "C")):
        key = f"{left}-{right}"
        by_vp_diff: dict[str, float | None] = {}
        for vp in vp_list:
            lv = estimates[left]["by_viewport"][vp]
            rv = estimates[right]["by_viewport"][vp]
            by_vp_diff[vp] = None if (lv is None or rv is None) else (lv["mean"] - rv["mean"])
        if any(cell_boots[(left, vp)] is None or cell_boots[(right, vp)] is None for vp in vp_list):
            contrasts[key] = {"pooled": None, "by_viewport": by_vp_diff}
        else:
            pooled_diff_mean = sum(by_vp_diff[vp] for vp in vp_list) / n_vp  # type: ignore[misc]
            diff_boots = sorted(
                sum(
                    cell_boots[(left, vp)][i] - cell_boots[(right, vp)][i]  # type: ignore[index]
                    for vp in vp_list
                )
                / n_vp
                for i in range(bootstrap_b)
            )
            contrasts[key] = {
                "pooled": {
                    "mean": pooled_diff_mean,
                    "lo": _percentile(diff_boots, 2.5),
                    "hi": _percentile(diff_boots, 97.5),
                },
                "by_viewport": by_vp_diff,
            }

    # Unweighted pooled proposition means per arm (for prediction expected_relationship / falsifiers)
    proposition_means: dict[str, dict[str, float | None]] = {}
    for arm in ARMS:
        proposition_means[arm] = {}
        for prop in PROPOSITIONS:
            vp_means: list[float] = []
            missing = False
            for vp in vp_list:
                vals = prop_cells[(arm, vp, prop)]
                if not vals:
                    missing = True
                    break
                vp_means.append(sum(vals) / len(vals))
            proposition_means[arm][prop] = None if missing else (sum(vp_means) / n_vp)

    return {
        "estimates": estimates,
        "contrasts": contrasts,
        "proposition_means": proposition_means,
        "bootstrap": {"B": bootstrap_b, "seed": bootstrap_seed},
    }


def decide(
    responses: Sequence[Mapping[str, Any]],
    *,
    expected_fixture_digest: str,
    viewports: Sequence[str] = DEFAULT_VIEWPORTS,
    min_per_cell: int = DEFAULT_MIN_PER_CELL,
    kappa_window: int = DEFAULT_KAPPA_WINDOW,
    kappa_threshold: float = DEFAULT_KAPPA_THRESHOLD,
    false_recall_ceiling: float = DEFAULT_FALSE_RECALL_CEILING,
    viewport_floor: float = DEFAULT_VIEWPORT_FLOOR,
    bootstrap_b: int = DEFAULT_BOOTSTRAP_B,
    bootstrap_seed: int | str = 0,
    premise_ok: bool = True,
    exclusion_gap_limit: float = 0.05,
    exclusion_flags: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Run the full copy trial decision pipeline in strict status order.

    Status order:
      1. `fixture-mismatch`
      2. `differential-exclusion`
      3. `insufficient-sample`
      4. `ungraded`
      5. `agreement-below-gate`
      6. `decided`
    """
    if not isinstance(expected_fixture_digest, str) or not _SHA256_RE.fullmatch(expected_fixture_digest):
        raise ValueError("expected_fixture_digest must be a 64-character lowercase hex SHA-256")
    if type(min_per_cell) is not int or min_per_cell < 1:
        raise ValueError("min_per_cell must be an integer >= 1")
    if type(kappa_window) is not int or kappa_window < 1:
        raise ValueError("kappa_window must be an integer >= 1")
    if type(bootstrap_b) is not int or bootstrap_b < 1:
        raise ValueError("bootstrap_b must be an integer >= 1")
    if not isinstance(exclusion_gap_limit, (int, float)) or isinstance(exclusion_gap_limit, bool) or exclusion_gap_limit < 0:
        raise ValueError("exclusion_gap_limit must be a non-negative number")

    validated = [validate_response(r, viewports=viewports) for r in responses]
    valid_rows = [r for r in validated if r["valid"]]

    # 1. Fixture digest check across ALL validated rows (valid and producer-excluded alike)
    seen_digests = sorted({r["fixture_digest"] for r in validated})
    if any(d != expected_fixture_digest for d in seen_digests):
        return {
            "status": "fixture-mismatch",
            "expected": expected_fixture_digest,
            "seen": seen_digests,
        }

    # 2. Exclusion balance gate (R5 / F5)
    rates: list[float] = []
    by_arm_excl: dict[str, dict[str, Any]] = {}
    for arm in ARMS:
        arm_rows = [r for r in validated if r["arm"] == arm]
        allocated = len(arm_rows)
        excluded_count = sum(1 for r in arm_rows if not r["valid"])
        rate = (excluded_count / allocated) if allocated > 0 else None
        if rate is not None:
            rates.append(rate)
        by_arm_excl[arm] = {"allocated": allocated, "excluded": excluded_count, "exclusion_rate": rate}
    max_gap = (max(rates) - min(rates)) if len(rates) >= 2 else 0.0
    flagged = bool(exclusion_flags and "differential-exclusion" in exclusion_flags)
    if flagged or max_gap > exclusion_gap_limit:
        return {
            "status": "differential-exclusion",
            "max_gap": max_gap,
            "gap_limit": exclusion_gap_limit,
            "by_arm": by_arm_excl,
        }

    # 3. Sample sufficiency check per (viewport, arm)
    vp_list = tuple(viewports)
    counts: dict[str, dict[str, int]] = {
        vp: {arm: 0 for arm in ARMS} for vp in vp_list
    }
    for r in valid_rows:
        counts[r["viewport"]][r["arm"]] += 1

    if any(counts[vp][arm] < min_per_cell for vp in vp_list for arm in ARMS):
        return {
            "status": "insufficient-sample",
            "counts": counts,
        }

    # 4. Graded-row completeness check (refuse ungraded rows and omitted false-recall grades cleanly)
    calibration = valid_rows[:kappa_window]
    ungraded_participants: list[str] = []
    for r in valid_rows:
        if r.get("adjudicated") is None or r.get("false_recall") is None:
            ungraded_participants.append(r["participant"])
    for r in calibration:
        if r.get("grades") is None or r.get("false_recall_grades") is None:
            if r["participant"] not in ungraded_participants:
                ungraded_participants.append(r["participant"])
    if ungraded_participants:
        return {
            "status": "ungraded",
            "ungraded_participants": ungraded_participants,
        }

    # 5. Two-grader Cohen's kappa gate over the first `kappa_window` valid responses in grading order
    kappa_report: dict[str, dict[str, Any]] = {}
    for idx, prop in enumerate(PROPOSITIONS):
        pairs = [_parse_grades(r["grades"])[idx] for r in calibration]
        kappa_report[prop] = cohens_kappa(pairs, threshold=kappa_threshold)

    fr_pairs = [
        (_check_binary(r["false_recall_grades"][0], "g1"), _check_binary(r["false_recall_grades"][1], "g2"))
        for r in calibration
    ]
    kappa_report["false_recall"] = cohens_kappa(fr_pairs, threshold=kappa_threshold)

    if not all(_kappa_row_passes(row, threshold=kappa_threshold) for row in kappa_report.values()):
        return {
            "status": "agreement-below-gate",
            "kappa": kappa_report,
        }

    # 4. Estimates, adoption rule, and separate prediction verdict
    summary = summarize_estimates(
        valid_rows,
        viewports=vp_list,
        bootstrap_b=bootstrap_b,
        bootstrap_seed=bootstrap_seed,
    )
    estimates = summary["estimates"]
    contrasts = summary["contrasts"]
    prop_means = summary["proposition_means"]

    def _qualifies(arm: str) -> bool:
        diff = contrasts[f"{arm}-B"]
        fr = estimates[arm]["false_recall"]
        if diff["pooled"] is None or fr is None:
            return False
        if diff["pooled"]["lo"] <= 0.0:
            return False
        if fr["hi"] > false_recall_ceiling:
            return False
        for vp in vp_list:
            vp_diff = diff["by_viewport"][vp]
            if vp_diff is None or vp_diff < viewport_floor:
                return False
        return True

    qual_a = _qualifies("A")
    qual_c = _qualifies("C")

    if qual_a and qual_c:
        ac_ci = contrasts["A-C"]["pooled"]
        if ac_ci["lo"] <= 0.0 <= ac_ci["hi"]:
            fr_a = estimates["A"]["false_recall"]["x"] / estimates["A"]["false_recall"]["n"]
            fr_c = estimates["C"]["false_recall"]["x"] / estimates["C"]["false_recall"]["n"]
            if fr_a < fr_c:
                adoption = "A"
            elif fr_c < fr_a:
                adoption = "C"
            else:
                adoption = "A" if estimates["A"]["pooled"]["mean"] >= estimates["C"]["pooled"]["mean"] else "C"
        else:
            adoption = "A" if estimates["A"]["pooled"]["mean"] >= estimates["C"]["pooled"]["mean"] else "C"
        adoption_basis = "qualified"
    elif qual_a:
        adoption = "A"
        adoption_basis = "qualified"
    elif qual_c:
        adoption = "C"
        adoption_basis = "qualified"
    else:
        adoption = "keep-B"
        adoption_basis = "inconclusive"

    # Separate prediction verdict against r41-w19-pred-atlas-workshop-hero-copy-recall
    falsifiers_hit: list[str] = []
    ab_pooled = contrasts["A-B"]["pooled"]
    a_fr = estimates["A"]["false_recall"]

    if ab_pooled["lo"] <= 0.0:
        falsifiers_hit.append(FALSIFIER_A_B_LOWER)
    if a_fr["hi"] > false_recall_ceiling:
        falsifiers_hit.append(FALSIFIER_A_FALSE_RECALL)
    if prop_means["C"]["goal"] >= prop_means["A"]["goal"]:
        falsifiers_hit.append(FALSIFIER_C_GE_A_GOAL)
    if any(contrasts["A-B"]["by_viewport"][vp] < viewport_floor for vp in vp_list):
        falsifiers_hit.append(FALSIFIER_VIEWPORT_REGRESSION)

    if not premise_ok:
        prediction_verdict = "inconclusive"
    elif falsifiers_hit:
        prediction_verdict = "refuted"
    else:
        expected_ok = (
            ab_pooled["lo"] > 0.0
            and a_fr["hi"] <= false_recall_ceiling
            and prop_means["A"]["goal"] > prop_means["C"]["goal"]
            and prop_means["A"]["delegated"] > prop_means["C"]["delegated"]
            and prop_means["C"]["output"] > prop_means["A"]["output"]
        )
        prediction_verdict = "supported" if expected_ok else "refuted"

    return {
        "status": "decided",
        "adoption": adoption,
        "adoption_basis": adoption_basis,
        "prediction_verdict": prediction_verdict,
        "falsifiers_hit": falsifiers_hit,
        "estimates": estimates,
        "contrasts": contrasts,
        "kappa": kappa_report,
        "bootstrap": summary["bootstrap"],
    }
