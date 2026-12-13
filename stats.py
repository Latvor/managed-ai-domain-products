"""Pure stdlib statistical helpers for Products trials.

Provides binary Cohen's kappa with degenerate/prevalence diagnostics, exact two-sided
Clopper-Pearson binomial confidence intervals via regularized incomplete beta inversion,
linearly interpolated percentiles, and SHA-256-seeded participant bootstrap means.
Nothing here reads files, fetches, opens a store, or starts a process.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import hashlib
import math
import random
from typing import Any

__all__ = (
    "DEFAULT_BOOTSTRAP_B",
    "DEFAULT_KAPPA_THRESHOLD",
    "DEFAULT_PO_PREVALENCE_THRESHOLD",
    "DEFAULT_PREVALENCE_THRESHOLD",
    "cell_bootstrap_means",
    "clopper_pearson_interval",
    "cohens_kappa",
    "kappa_row_passes",
    "percentile",
)

DEFAULT_KAPPA_THRESHOLD = 0.70
DEFAULT_PREVALENCE_THRESHOLD = 0.90
DEFAULT_PO_PREVALENCE_THRESHOLD = 0.95
DEFAULT_BOOTSTRAP_B = 10000


def _check_binary(value: Any, label: str) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int) and value in (0, 1):
        return value
    raise ValueError(f"{label} must be 0 or 1")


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


def kappa_row_passes(row: Mapping[str, Any], threshold: float = DEFAULT_KAPPA_THRESHOLD) -> bool:
    """Whether a kappa summary dict meets the blind-grading agreement gate."""
    if row["degenerate"]:
        return row["po"] == 1.0
    return row["kappa"] is not None and row["kappa"] >= threshold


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


def percentile(sorted_vals: Sequence[float], pct: float) -> float:
    """Linearly interpolated percentile over a non-empty sorted sequence."""
    n = len(sorted_vals)
    if n == 0:
        raise ValueError("sorted_vals must be non-empty")
    if n == 1:
        return sorted_vals[0]
    pos = (pct / 100.0) * (n - 1)
    lo_idx = int(math.floor(pos))
    hi_idx = int(math.ceil(pos))
    if lo_idx == hi_idx:
        return sorted_vals[lo_idx]
    weight = pos - lo_idx
    return sorted_vals[lo_idx] * (1.0 - weight) + sorted_vals[hi_idx] * weight


def cell_bootstrap_means(values: Sequence[float], b_reps: int, seed_label: str) -> list[float]:
    """Deterministic SHA-256-seeded bootstrap resample means for a non-empty cell."""
    n = len(values)
    if n == 0:
        raise ValueError("values must be non-empty")
    rng = random.Random(hashlib.sha256(seed_label.encode("utf-8")).digest())
    inv_n = 1.0 / n
    choices = rng.choices
    total = sum
    return [total(choices(values, k=n)) * inv_n for _ in range(b_reps)]
