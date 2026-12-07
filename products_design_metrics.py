"""Design-metric discovery on product captures: promoted hard gates apart from candidate metrics.

Design quality is profiled on the real product first. Every product capture in a capture manifest
(`products_capture_fidelity`) is measured against every metric in a `design-metric-registry/1`,
but only metrics that have been empirically validated gate a release. The rest are observed, so
new metrics can be measured on every capture and promoted once the evidence holds.

A registry lists `metrics`, each with a `metric_id`, the `measure` that computes it, a `status`
(`candidate` or `promoted`), a `direction` (`at-least` or `at-most`) and a `threshold`. A
candidate's threshold is a proposal and is optional. A promoted metric needs both, and a
`validation`: the number of `samples` it was validated on, its `agreement` with the judged outcome
(0 to 1) and the pinned `sources` of that study (`namespace`, `record_id`, `revision`, `sha256`).
The registry's `promotion` object may raise the bar from the defaults of 20 samples and 0.7
agreement. A promoted metric short of the bar is a registry smell and gates nothing until fixed.

Measures computed from a verified capture:

- `movement-clutter-ratio`: over the capture's recorded animations, the mean share of the
  scene's nodes that move; how much of the canvas is in motion at once.
- `transition-continuity`: over the animations, the mean share of touched nodes that move rather
  than enter or exit; how much of the view survives the transition.
- `goal-frontier-radius`: the smallest frontier radius of the capture's goals (0 at the centre,
  1 on the frame edge).
- `observed`: a value measured outside the capture, such as a trial's smell-spotting clarity,
  supplied per capture and metric id in `observations`.

`design_metric_report` returns the gate smells (registry smells, and promoted metrics that fail or
cannot be measured on a capture), every reading split into promoted and candidate, and a summary
per metric across captures. Candidates never produce a gate smell. Nothing here fetches, opens a
store or starts a process.
"""

import json
import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from statistics import median

from products_capture_fidelity import (
    ProductCapture,
    ProductCaptureManifest,
    Scene,
    frontier_radius,
)
from products_page_reading import Smell, ordered

__all__ = (
    "MEASURES",
    "REGISTRY_FORMAT",
    "DesignMetric",
    "DesignMetricError",
    "DesignMetricReport",
    "MetricReading",
    "MetricSummary",
    "design_metric_report",
    "read_registry",
)
REGISTRY_FORMAT = "design-metric-registry/1"
STATUSES = ("candidate", "promoted")
DIRECTIONS = ("at-least", "at-most")
OBSERVED = "observed"
DEFAULT_MIN_SAMPLES = 20
DEFAULT_MIN_AGREEMENT = 0.7
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _movement_clutter(capture: ProductCapture, scene: Scene) -> float | None:
    if not scene.nodes:
        return None
    return _mean([len(a.moved) / len(scene.nodes) for a in capture.animations])


def _continuity(capture: ProductCapture, scene: Scene) -> float | None:
    touched = [(len(a.moved), len(a.moved) + len(a.entered) + len(a.exited)) for a in capture.animations]
    return _mean([moved / total for moved, total in touched if total])


def _goal_radius(capture: ProductCapture, scene: Scene) -> float | None:
    radii = [frontier_radius(scene, g) for g in scene.goals]
    return min(radii) if radii else None


Measure = Callable[[ProductCapture, Scene], float | None]
MEASURES: Mapping[str, Measure] = {
    "movement-clutter-ratio": _movement_clutter,
    "transition-continuity": _continuity,
    "goal-frontier-radius": _goal_radius,
}


@dataclass(frozen=True, slots=True)
class DesignMetric:
    metric_id: str
    measure: str
    status: str
    direction: str | None
    threshold: float | None
    validated: bool

    @property
    def gating(self) -> bool:
        """Only a promoted metric whose validation holds gates a capture."""
        return self.status == "promoted" and self.validated


@dataclass(frozen=True, slots=True)
class MetricReading:
    """One metric measured on one capture; `outcome` is `pass`, `fail` or `unmeasured`.

    A candidate's outcome is judged against its proposed threshold for discovery only, and is
    `unmeasured` without one.
    """

    metric_id: str
    capture_id: str
    status: str
    gating: bool
    value: float | None
    threshold: float | None
    direction: str | None
    outcome: str


@dataclass(frozen=True, slots=True)
class MetricSummary:
    metric_id: str
    status: str
    measured: int
    unmeasured: int
    minimum: float | None
    median: float | None
    maximum: float | None
    failing: int


@dataclass(frozen=True, slots=True)
class DesignMetricReport:
    gates: tuple[Smell, ...]
    promoted: tuple[MetricReading, ...]
    candidates: tuple[MetricReading, ...]
    summaries: tuple[MetricSummary, ...]

    @property
    def qualified(self) -> bool:
        return not self.gates


class DesignMetricError(ValueError):
    pass


def _reject_constant(token: str) -> object:
    raise ValueError(f"non-finite JSON constant {token!r}")


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _bar(content: Mapping) -> tuple[int, float]:
    promotion = content.get("promotion", {})
    if not isinstance(promotion, Mapping):
        raise DesignMetricError("promotion must be an object")
    samples = promotion.get("min_samples", DEFAULT_MIN_SAMPLES)
    agreement = promotion.get("min_agreement", DEFAULT_MIN_AGREEMENT)
    if type(samples) is not int or samples < 1 or not _number(agreement) or not 0 < agreement <= 1:
        raise DesignMetricError("promotion needs min_samples >= 1 and min_agreement in (0, 1]")
    return samples, float(agreement)


def _pinned(source: object) -> bool:
    return (
        isinstance(source, Mapping)
        and all(isinstance(source.get(k), str) and source[k].strip() for k in ("namespace", "record_id", "revision"))
        and bool(_SHA256.match(str(source.get("sha256", ""))))
    )


def _validation_gaps(row: Mapping, bar: tuple[int, float]) -> list[str]:
    """Why a promoted metric's evidence does not yet carry its promotion."""
    gaps = []
    if row.get("direction") not in DIRECTIONS or not _number(row.get("threshold")):
        gaps.append("no direction and threshold to enforce")
    validation = row.get("validation")
    if not isinstance(validation, Mapping):
        return [*gaps, "no validation"]
    samples, agreement, sources = validation.get("samples"), validation.get("agreement"), validation.get("sources")
    if type(samples) is not int or samples < bar[0]:
        gaps.append(f"validated on {samples!r} samples, fewer than {bar[0]}")
    if not _number(agreement) or not bar[1] <= agreement <= 1:
        gaps.append(f"agreement {agreement!r} is below {bar[1]}")
    if not isinstance(sources, list) or not sources or not all(_pinned(s) for s in sources):
        gaps.append("its validation study is not pinned by namespace, record id, revision and SHA-256")
    return gaps


def _metric(row: object, bar: tuple[int, float]) -> tuple[DesignMetric, list[str]]:
    if not isinstance(row, Mapping) or not isinstance(row.get("metric_id"), str) or not row["metric_id"].strip():
        raise DesignMetricError("each metric has a metric_id")
    metric_id = row["metric_id"]
    if row.get("status") not in STATUSES:
        raise DesignMetricError(f"{metric_id}: status is one of {', '.join(STATUSES)}")
    if row.get("measure") not in (*MEASURES, OBSERVED):
        raise DesignMetricError(f"{metric_id}: measure {row.get('measure')!r} is not known")
    direction, threshold = row.get("direction"), row.get("threshold")
    if direction is not None and direction not in DIRECTIONS:
        raise DesignMetricError(f"{metric_id}: direction is one of {', '.join(DIRECTIONS)}")
    if threshold is not None and not _number(threshold):
        raise DesignMetricError(f"{metric_id}: threshold is a number")
    gaps = _validation_gaps(row, bar) if row["status"] == "promoted" else []
    metric = DesignMetric(
        metric_id=metric_id, measure=row["measure"], status=row["status"], direction=direction,
        threshold=None if threshold is None else float(threshold), validated=not gaps,
    )
    return metric, gaps


def read_registry(data: bytes) -> tuple[tuple[DesignMetric, ...], tuple[Smell, ...]]:
    """Read a `design-metric-registry/1`: its metrics and the smells of promotions not yet earned.

    Raises `DesignMetricError` when the bytes are not a registry.
    """
    try:
        content = json.loads(data.decode("utf-8"), parse_constant=_reject_constant)
    except (AttributeError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise DesignMetricError("the registry is not JSON bytes") from exc
    if not isinstance(content, Mapping) or content.get("format") != REGISTRY_FORMAT or not isinstance(content.get("metrics"), list):
        raise DesignMetricError(f"format must be {REGISTRY_FORMAT} with a list of metrics")
    bar = _bar(content)
    metrics, smells = [], []
    for row in content["metrics"]:
        metric, gaps = _metric(row, bar)
        if any(m.metric_id == metric.metric_id for m in metrics):
            raise DesignMetricError(f"{metric.metric_id} is registered twice")
        metrics.append(metric)
        smells += [Smell("metric-promoted-unvalidated", f"metric:{metric.metric_id}", gap) for gap in gaps]
    return tuple(metrics), ordered(smells)


def _value(metric: DesignMetric, capture: ProductCapture, scene: Scene | None, observations: Mapping[str, Mapping[str, float]]) -> float | None:
    if metric.measure == OBSERVED:
        value = observations.get(capture.capture_id, {}).get(metric.metric_id)
        return float(value) if _number(value) else None
    return None if scene is None else MEASURES[metric.measure](capture, scene)


def _outcome(metric: DesignMetric, value: float | None) -> str:
    if value is None or metric.threshold is None or metric.direction is None:
        return "unmeasured"
    meets = value >= metric.threshold if metric.direction == "at-least" else value <= metric.threshold
    return "pass" if meets else "fail"


def _gate(reading: MetricReading) -> Smell | None:
    route = f"capture:{reading.capture_id}"
    if reading.outcome == "unmeasured":
        return Smell("metric-unmeasured", route, f"promoted metric {reading.metric_id!r} could not be measured on this capture")
    if reading.outcome == "fail":
        bound = "at least" if reading.direction == "at-least" else "at most"
        return Smell("metric-gate-failed", route, f"promoted metric {reading.metric_id!r} is {reading.value:.3g}; it must be {bound} {reading.threshold:g}")
    return None


def _summary(metric: DesignMetric, readings: list[MetricReading]) -> MetricSummary:
    values = sorted(r.value for r in readings if r.value is not None)
    return MetricSummary(
        metric_id=metric.metric_id, status=metric.status, measured=len(values),
        unmeasured=len(readings) - len(values), minimum=values[0] if values else None,
        median=median(values) if values else None, maximum=values[-1] if values else None,
        failing=sum(r.outcome == "fail" for r in readings),
    )


def design_metric_report(
    registry: bytes, manifest: ProductCaptureManifest, scenes: Mapping[str, Scene],
    observations: Mapping[str, Mapping[str, float]] | None = None,
) -> DesignMetricReport:
    """Measure every registered metric on every capture of `manifest`.

    `scenes` holds the verified scene of each capture by capture id (`verified_captures`); a
    capture without one is unmeasured by every computed measure. `observations` maps a capture id
    to the values of its `observed` metrics. Gate smells come only from registry smells and
    promoted, validated metrics; a candidate is reported and never gates.
    """
    try:
        metrics, smells = read_registry(registry)
    except DesignMetricError as exc:
        return DesignMetricReport((Smell("registry-malformed", "registry", str(exc)),), (), (), ())
    observations = observations or {}
    gates, promoted, candidates, summaries = list(smells), [], [], []
    for metric in metrics:
        readings = []
        for capture in manifest.captures:
            value = _value(metric, capture, scenes.get(capture.capture_id), observations)
            readings.append(MetricReading(
                metric.metric_id, capture.capture_id, metric.status, metric.gating, value,
                metric.threshold, metric.direction, _outcome(metric, value),
            ))
        (promoted if metric.gating else candidates).extend(readings)
        gates += [s for r in readings if metric.gating and (s := _gate(r)) is not None]
        summaries.append(_summary(metric, readings))
    return DesignMetricReport(ordered(gates), tuple(promoted), tuple(candidates), tuple(summaries))
