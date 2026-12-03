"""Parse delivery measures and check their public statistic against the evidence."""

import re
from collections.abc import Mapping
from math import floor, isfinite, log10

from products_claim_wording import PEAK_CUES
from products_delivery_fields import counts, number, prints_counts, text, window, word

STATS = ("p50", "p95", "p99", "mean", "peak", "count")
_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_RATIO = re.compile(rf"(?<![\w.+-])({_NUMBER})\s*([x×%])(?!\w)", re.I)
_SIGNED = re.compile(rf"(?<![\w.])([+\-−]{_NUMBER})\s*([\w%]+)", re.I)
_LOWER = re.compile(r"\b(?:faster|less|fewer|lower)\b", re.I)
_HIGHER = re.compile(r"\b(?:more|higher)\b", re.I)
_STAT_COPY = re.compile(r"\b(p50|p95|p99|median|mean|average|peak)\b", re.I)
_COPY_STAT = {"median": "p50", "average": "mean"}
_COPY_UNIT = re.compile(r"\b(?:ms|ns|µs|us|secs?|seconds?|milliseconds?|bytes?|[kmgt]b|[kmgt]ib|points?)\b", re.I)
_UNIT_LABEL = {"second": "s", "sec": "s", "millisecond": "ms", "byte": "byte", "point": "point", "µs": "us"}
_PROVENANCE = {"measured-before-after": 1.0, "simulated": 0.8, "counterfactual": 0.6, "budget": 0.0}


def checks_reason(measure: Mapping) -> str | None:
    passed, total, remaining = (measure.get(key) for key in ("passed", "total", "remaining"))
    if not counts(passed, total) or not isinstance(remaining, list) or not all(map(text, remaining)):
        return "win-measure-missing"
    if len(set(remaining)) != len(remaining) or passed + len(remaining) != total:
        return "anticipation-scope-unbalanced"
    return None


def _ratio_value(measure: Mapping) -> float:
    before, after = measure["before"], measure["after"]
    return before / after if measure["better"] == "lower" else after / before


def _primary_stat_holds(measure: Mapping) -> bool:
    primary, statistics = measure.get("primary_stat"), measure.get("statistics")
    stat = measure["stat"]
    if "statistics" not in measure:
        return "primary_stat" not in measure or primary == stat
    if not isinstance(statistics, Mapping) or stat not in statistics:
        return False
    ratios = {}
    for key, pair in statistics.items():
        if not (
            word(key, STATS) and isinstance(pair, Mapping) and set(pair) == {"before", "after"}
            and all(number(endpoint) and endpoint > 0 for endpoint in pair.values())
        ):
            return False
        ratios[key] = _ratio_value(dict(pair, better=measure["better"]))
        if not isfinite(ratios[key]) or ratios[key] <= 0:
            return False
    pair = statistics[stat]
    if (pair["before"], pair["after"]) != (measure["before"], measure["after"]):
        return False
    if "primary_stat" in measure:
        return primary == stat
    if {"p50", "p95"} <= ratios.keys():
        return stat in ("p50", "p95") and ratios[stat] == min(ratios["p50"], ratios["p95"])
    return len(ratios) == 1


def _ratio_shape(measure: Mapping) -> bool:
    if not word(measure.get("stat"), STATS) or type(measure.get("deterministic")) is not bool:
        return False
    if not (measure["before"] > 0 and measure["after"] > 0 and window(measure.get("window"))):
        return False
    samples = measure.get("n_before"), measure.get("n_after")
    if not all(type(n) is int and n > 0 for n in samples):
        return False
    point = _ratio_value(measure)
    if not isfinite(point) or point <= 0:
        return False
    if not _primary_stat_holds(measure):
        return False
    if "ci95" not in measure:
        return True
    ci = measure["ci95"]
    return (
        isinstance(ci, list) and len(ci) == 2 and all(map(number, ci))
        and 0 < ci[0] <= point <= ci[1]
    )


def _delta_shape(measure: Mapping) -> bool:
    lo, hi = measure.get("scale_min"), measure.get("scale_max")
    return (
        number(lo) and number(hi) and lo < hi
        and all(lo <= measure[k] <= hi for k in ("before", "after"))
        and isfinite(measure["after"] - measure["before"])
    )


def measure_reason(measure: object) -> str | None:
    """Return the most specific shape finding for a delivered measure."""
    if not isinstance(measure, Mapping) or not word(measure.get("kind"), ("checks", "ratio", "delta")):
        return "win-measure-missing"
    if measure["kind"] == "checks":
        return checks_reason(measure)
    if measure.get("before") is None:
        return "win-before-missing"
    if not (
        all(text(measure.get(key)) for key in ("metric", "unit"))
        and word(measure.get("better"), ("lower", "higher"))
        and all(number(measure.get(key)) for key in ("before", "after"))
    ):
        return "win-measure-missing"
    shape = _ratio_shape if measure["kind"] == "ratio" else _delta_shape
    return None if shape(measure) else "win-measure-missing"


def _round_down(value: float, places: int) -> float:
    # Work around the binary representation immediately below a decimal boundary.
    if value >= 1e15:
        return value
    scale = 10**places
    return floor(value * scale + 1e-10) / scale


def _ratio_prints(copy: str, measure: Mapping, point: float, conservative: float) -> bool:
    wide = conservative < 0.8 * point
    lower = measure["better"] == "lower"
    required, contrary = (_LOWER, _HIGHER) if lower else (_HIGHER, _LOWER)
    matches = list(_RATIO.finditer(copy))
    if not matches:
        return False
    if any(_COPY_STAT.get(stat.casefold(), stat.casefold()) != measure["stat"] for stat in _STAT_COPY.findall(copy)):
        return False
    unit = _unit(measure["unit"])
    if any(_unit(found) != unit for found in _COPY_UNIT.findall(copy)):
        return False
    for match in matches:
        qualified = re.search(r"\bat\s+least\s*$", copy[:match.start()], re.I)
        if wide and not qualified:
            return False
        target = conservative if qualified else point
        phrase = re.split(r"[,;.!?]", copy[match.end():], maxsplit=1)[0]
        if not required.search(phrase) or contrary.search(phrase):
            return False
        printed = float(match[1].replace(",", ""))
        percent = match[2] == "%"
        if percent and target >= 2:
            return False
        value = (target - 1) * 100 if percent else target
        places = int(not percent and target < 10)
        if printed != round(printed, places) or not (_round_down(value, places) <= printed <= value * 1.03):
            return False
    return True


def _unit(unit: str) -> str:
    label = unit.casefold()
    if label in ("seconds", "secs", "milliseconds", "bytes", "points"):
        label = label[:-1]
    return _UNIT_LABEL.get(label, label)


def _sample_copy(copy: str, measure: Mapping) -> bool:
    labels = {"p50": r"(?:p50|median)", "mean": r"(?:mean|average)"}
    stat = labels.get(measure["stat"], measure["stat"])
    if not re.search(rf"\b{stat}\b", copy, re.I):
        return False
    samples = tuple(int(n) for n in re.findall(
        rf"\b(?:n\s*=\s*|{stat}\s+of\s+)(\d{{1,9}})\b", copy, re.I,
    ))
    before, after = measure["n_before"], measure["n_after"]
    return samples == (before, after) or (before == after and samples == (before,))


def magnitude_findings(
    measure: Mapping, claim: str, copy: str, baseline: object,
) -> tuple[tuple[str, ...], float, str]:
    """Return copy/floor findings, confidence and earned tier for a valid measure."""
    kind = measure["kind"]
    if kind == "checks":
        good = prints_counts(claim, measure["passed"], measure["total"])
        return (() if good else ("win-stat-misprinted",)), 1.0, "B"
    if kind == "delta":
        delta = measure["after"] - measure["before"]
        units = {measure["unit"].casefold(), measure["unit"].casefold() + "s"}
        printed = _SIGNED.findall(claim)
        good = bool(printed) and all(
            float(n.replace("−", "-").replace(",", "")) == delta and unit.casefold() in units for n, unit in printed
        )
        gain = delta if measure["better"] == "higher" else -delta
        return _magnitude_codes(good, gain < 5), 1.0, "B"
    point = _ratio_value(measure)
    low = measure["ci95"][0] if "ci95" in measure else point
    deterministic = measure["deterministic"]
    n = min(measure["n_before"], measure["n_after"])
    below = low < (1.02 if deterministic else 1.10)
    if below:
        return ("win-below-floor",), 1.0, "C"
    weighted = not deterministic and "ci95" not in measure and (point < 3 or n < 10)
    good = n >= (1 if deterministic else 5) and _ratio_prints(claim, measure, point, low)
    good = good and (not weighted or _sample_copy(copy, measure))
    findings = _magnitude_codes(good, False)
    if measure["stat"] == "peak" and not PEAK_CUES.search(claim):
        findings += ("win-peak-unmarked",)
    confidence = 0.8 if weighted else 1.0
    provenance = _PROVENANCE.get(baseline, 0.0) if isinstance(baseline, str) else 0.0
    tier = "A" if log10(low) * provenance * confidence >= 1 and (deterministic or n >= 10) else "B"
    return findings, confidence, tier


def _magnitude_codes(printed: bool, below: bool) -> tuple[str, ...]:
    if below:
        return ("win-below-floor",)
    return () if printed else ("win-stat-misprinted",)
