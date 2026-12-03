"""Shared evidence types and invariants for product verification replays.

Bind trial observations to their graph prediction before summarizing them. Replay
tests supply the case, human and device verdicts from their own evidence and can
check the complete report with assert_replay. Use canonical_bytes to emit wire JSON.
"""

import json
import re
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field, fields, is_dataclass, replace
from enum import StrEnum
from operator import attrgetter
from types import MappingProxyType
from typing import TypeVar


class CaseVerdict(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    UNREAD = "unread"
    SKIPPED = "skipped"
    SCOPED = "scoped"
    WITHHELD = "withheld"


class FixtureRole(StrEnum):
    EXPECTED = "expected"
    NEGATIVE_CONTROL = "negative_control"


class ViewportClass(StrEnum):
    PHONE = "phone"
    DESKTOP = "desktop"


class InputDevice(StrEnum):
    POINTER = "pointer"
    KEYBOARD = "keyboard"
    TOUCH = "touch"


class DeviceEvidence(StrEnum):
    ACTUAL_DEVICE = "actual_device"
    SIMULATED = "simulated"
    UNVERIFIED = "unverified"


class CensorReason(StrEnum):
    HORIZON = "horizon"
    WRONG_ANSWER = "wrong_answer"
    MISSING_ANSWER = "missing_answer"


class ObservedSource(StrEnum):
    DOM_MEASURE = "dom_measure"
    EVENT_LOG = "event_log"
    TIMER = "timer"
    ANSWER_KEY = "answer_key"
    DEVICE_LOG = "device_log"


class ExpectedControlVerdict(StrEnum):
    FAIL = "fail"
    WITHHELD = "withheld"


class Result(StrEnum):
    SUPPORTED = "supported"
    FALSIFIED = "falsified"
    INCONCLUSIVE = "inconclusive"


_STRATUM_KEYS = frozenset(
    f"{viewport}|{device}" for viewport in ViewportClass for device in InputDevice
)
T = TypeVar("T")


def _type(value: object, name: str, *allowed: type) -> None:
    if type(value) not in allowed:
        names = " or ".join(kind.__name__ for kind in allowed)
        raise TypeError(f"{name} must be {names}")


def _digest(value: str, digits: int, name: str) -> None:
    _type(value, name, str)
    if not re.fullmatch(rf"[0-9a-f]{{{digits}}}", value):
        raise ValueError(f"INV-10-closed: {name} must be {digits} lowercase hex digits")


def _set_enum(instance, name: str, enum: type[StrEnum]) -> None:
    object.__setattr__(instance, name, enum(getattr(instance, name)))


def _freeze_map(value: Mapping[str, T], name: str, item_type: type[T]) -> Mapping[str, T]:
    if not isinstance(value, Mapping):
        raise TypeError(f"{name} must be a mapping")
    copy = dict(value)
    for key, item in copy.items():
        _type(key, f"{name} key", str)
        _type(item, f"{name}.{key}", item_type)
    return MappingProxyType(copy)


def _checked_items(value: Iterable[T], name: str, item_type: type[T]) -> tuple[T, ...]:
    if isinstance(value, (str, bytes, Mapping)):
        raise TypeError(f"{name} must be a collection of {item_type.__name__}")
    items = tuple(value)
    for item in items:
        _type(item, name, item_type)
    return items


def _check_stratum_key(key: str) -> None:
    if key not in _STRATUM_KEYS:
        raise ValueError(f"INV-2-strata: invalid viewport|input_device key {key!r}")


@dataclass(frozen=True, slots=True)
class ReceiverEdition:
    id: str
    revision: int
    body_sha256: str | None
    commit: str | None

    def __post_init__(self):
        _type(self.id, "receiver_edition.id", str)
        _type(self.revision, "receiver_edition.revision", int)
        if self.body_sha256 is not None:
            _digest(self.body_sha256, 64, "body_sha256")
        if self.commit is not None:
            _digest(self.commit, 40, "commit")


@dataclass(frozen=True, slots=True)
class Viewport:
    class_: ViewportClass = field(metadata={"wire_name": "class"})
    width_css_px: int
    height_css_px: int

    def __post_init__(self):
        _set_enum(self, "class_", ViewportClass)
        _type(self.width_css_px, "width_css_px", int)
        _type(self.height_css_px, "height_css_px", int)


@dataclass(frozen=True, slots=True)
class Stages:
    noticed: bool | None
    located: bool | None
    acted: bool | None
    changed: bool | None

    def __post_init__(self):
        prefix = True
        for name in ("noticed", "located", "acted", "changed"):
            value = getattr(self, name)
            _type(value, f"stages.{name}", bool, type(None))
            if value is True and not prefix:
                raise ValueError(f"INV-8-ladder: {name} requires every earlier stage")
            prefix = prefix and value is True


@dataclass(frozen=True, slots=True)
class ObservedValue:
    value: int | str | bool | None
    unit: str | None
    source: ObservedSource

    def __post_init__(self):
        _type(self.value, "observed value", int, str, bool, type(None))
        _type(self.unit, "unit", str, type(None))
        _set_enum(self, "source", ObservedSource)


@dataclass(frozen=True, slots=True)
class TrialObservation:
    trial_id: str
    prediction_id: str
    criterion_sha256: str
    receiver_edition: ReceiverEdition
    fixture_role: FixtureRole
    mutation_id: str | None
    viewport: Viewport
    input_device: InputDevice
    device_evidence: DeviceEvidence
    focal_target_id: str
    observed_action_id: str | None
    stages: Stages
    elapsed_ms: int | None
    censored: bool
    censor_reason: CensorReason | None
    answer_key_sha256: str | None
    answer_correct: bool | None
    verdict: CaseVerdict
    observed_values: Mapping[str, ObservedValue]

    def __post_init__(self):
        for name in ("trial_id", "prediction_id", "focal_target_id"):
            _type(getattr(self, name), name, str)
        for name in ("mutation_id", "observed_action_id"):
            _type(getattr(self, name), name, str, type(None))
        _digest(self.criterion_sha256, 64, "criterion_sha256")
        _type(self.receiver_edition, "receiver_edition", ReceiverEdition)
        _type(self.viewport, "viewport", Viewport)
        _type(self.stages, "stages", Stages)
        _type(self.elapsed_ms, "elapsed_ms", int, type(None))
        _type(self.censored, "censored", bool)
        _type(self.answer_correct, "answer_correct", bool, type(None))
        _set_enum(self, "fixture_role", FixtureRole)
        _set_enum(self, "input_device", InputDevice)
        _set_enum(self, "device_evidence", DeviceEvidence)
        _set_enum(self, "verdict", CaseVerdict)
        if self.censor_reason is not None:
            _set_enum(self, "censor_reason", CensorReason)
        if self.answer_key_sha256 is not None:
            _digest(self.answer_key_sha256, 64, "answer_key_sha256")
        if (self.mutation_id is not None) != (self.fixture_role is FixtureRole.NEGATIVE_CONTROL):
            raise ValueError("INV-9-fixture-role: only negative controls require mutation_id")
        _validate_censoring(self)
        object.__setattr__(self, "observed_values", _freeze_map(
            self.observed_values, "observed_values", ObservedValue,
        ))

    @property
    def stratum_key(self) -> str:
        return f"{self.viewport.class_}|{self.input_device}"


def _validate_censoring(trial: TrialObservation) -> None:
    reason = trial.censor_reason
    if trial.censored != (reason is not None):
        raise ValueError("INV-1-censor: censored must agree with censor_reason")
    if trial.answer_key_sha256 is None:
        if trial.answer_correct is not None or reason not in {None, CensorReason.HORIZON}:
            raise ValueError("INV-1-censor: an unkeyed trial can only be censored by the horizon")
    elif trial.answer_correct is False and reason is not CensorReason.WRONG_ANSWER:
        raise ValueError("INV-1-censor: an incorrect answer requires wrong_answer")
    elif trial.answer_correct is None and reason not in {CensorReason.MISSING_ANSWER, CensorReason.HORIZON}:
        raise ValueError("INV-1-censor: a missing keyed answer requires missing_answer or horizon")


@dataclass(frozen=True, slots=True)
class ControlResult:
    mutation_id: str
    applicable_assertion: str
    expected_verdict: ExpectedControlVerdict
    verdict: CaseVerdict

    def __post_init__(self):
        _type(self.mutation_id, "mutation_id", str)
        _type(self.applicable_assertion, "applicable_assertion", str)
        _set_enum(self, "expected_verdict", ExpectedControlVerdict)
        _set_enum(self, "verdict", CaseVerdict)


def _validate_counts(counts) -> None:
    for item in fields(counts):
        value = getattr(counts, item.name)
        _type(value, item.name, int)
        if value < 0:
            raise ValueError(f"{item.name} must be nonnegative")


@dataclass(frozen=True, slots=True)
class StratumCounts:
    trials: int
    pass_: int = field(metadata={"wire_name": "pass"})
    fail: int
    censored: int

    def __post_init__(self):
        _validate_counts(self)
        if self.pass_ + self.fail > self.trials or self.censored > self.trials:
            raise ValueError("INV-2-strata: stratum counts exceed trials")


@dataclass(frozen=True, slots=True)
class OutcomeCounts:
    pass_: int = field(metadata={"wire_name": "pass"})
    fail: int
    unread: int
    skipped: int
    scoped: int
    withheld: int

    def __post_init__(self):
        _validate_counts(self)


@dataclass(frozen=True, slots=True)
class Diagnostic:
    invariant: str
    field: str
    expected: str | None
    observed: str | None

    def __post_init__(self):
        _type(self.invariant, "invariant", str)
        _type(self.field, "field", str)
        _type(self.expected, "expected", str, type(None))
        _type(self.observed, "observed", str, type(None))


def _diagnostic_key(item: Diagnostic) -> tuple:
    return (item.invariant, item.field, item.expected is not None, item.expected or "",
            item.observed is not None, item.observed or "")


@dataclass(frozen=True, slots=True)
class PredictionResult:
    prediction_id: str
    criterion_sha256: str
    receiver_edition: ReceiverEdition
    expected_fixture_verdict: CaseVerdict
    controls: tuple[ControlResult, ...]
    observed_values: Mapping[str, ObservedValue]
    strata: Mapping[str, StratumCounts]
    result: Result
    declared_strata: tuple[str, ...]
    outcome_counts: OutcomeCounts
    human_verdict: CaseVerdict
    device_verdict: CaseVerdict
    diagnostics: tuple[Diagnostic, ...]

    def __post_init__(self):
        _type(self.prediction_id, "prediction_id", str)
        _digest(self.criterion_sha256, 64, "criterion_sha256")
        _type(self.receiver_edition, "receiver_edition", ReceiverEdition)
        _type(self.outcome_counts, "outcome_counts", OutcomeCounts)
        for name in ("expected_fixture_verdict", "human_verdict", "device_verdict"):
            _set_enum(self, name, CaseVerdict)
        _set_enum(self, "result", Result)
        controls = _checked_items(self.controls, "controls", ControlResult)
        if not controls:
            raise ValueError("controls must contain at least one negative control")
        diagnostics = _checked_items(self.diagnostics, "diagnostics", Diagnostic)
        declared = _checked_items(self.declared_strata, "declared_strata", str)
        strata = _freeze_map(self.strata, "strata", StratumCounts)
        for key in (*declared, *strata):
            _check_stratum_key(key)
        object.__setattr__(self, "controls", tuple(sorted(controls, key=attrgetter(
            "mutation_id", "applicable_assertion", "expected_verdict", "verdict",
        ))))
        object.__setattr__(self, "declared_strata", tuple(sorted(declared)))
        object.__setattr__(self, "diagnostics", tuple(sorted(diagnostics, key=_diagnostic_key)))
        object.__setattr__(self, "strata", strata)
        object.__setattr__(self, "observed_values", _freeze_map(
            self.observed_values, "observed_values", ObservedValue,
        ))


def _wire(value):
    if isinstance(value, StrEnum):
        return value.value
    if type(value) in (str, int, bool, type(None)):
        return value
    if is_dataclass(value):
        return {item.metadata.get("wire_name", item.name): _wire(getattr(value, item.name))
                for item in fields(value)}
    if isinstance(value, Mapping):
        return {key: _wire(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_wire(item) for item in value]
    raise TypeError(f"unsupported replay wire value: {type(value).__name__}")


def _json(value) -> str:
    return json.dumps(_wire(value), sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False)


def canonical_bytes(value: TrialObservation | ObservedValue | PredictionResult
                    | Iterable[PredictionResult]) -> bytes:
    """Encode one observation or report, or a replay's reports ordered by prediction ID."""
    if not isinstance(value, (TrialObservation, ObservedValue, PredictionResult)):
        results = _checked_items(value, "results", PredictionResult)
        if len({result.prediction_id for result in results}) != len(results):
            raise ValueError("one report per prediction_id is required")
        value = tuple(sorted(results, key=attrgetter("prediction_id")))
    return _json(value).encode("ascii")


def correct_times(trials: Iterable[TrialObservation]) -> tuple[int, ...]:
    """Return elapsed samples eligible for correct-time statistics, in trial order."""
    return tuple(trial.elapsed_ms for trial in trials
                 if not trial.censored and trial.elapsed_ms is not None)


def assert_correct_times(trials: Iterable[TrialObservation], samples: Iterable[int]) -> None:
    if tuple(samples) != correct_times(trials):
        raise AssertionError("INV-1-censor: correct-time samples differ from eligible elapsed times")


def merge_trials(trials: Iterable[TrialObservation]) -> tuple[TrialObservation, ...]:
    """Keep one cell per trial ID and preserve recorded unread and fail observations."""
    cells: dict[str, TrialObservation] = {}
    for trial in trials:
        previous = cells.get(trial.trial_id)
        if previous is None or previous.verdict not in {CaseVerdict.UNREAD, CaseVerdict.FAIL}:
            cells[trial.trial_id] = trial
    return tuple(cells.values())


def summarize_outcomes(trials: Iterable[TrialObservation]) -> OutcomeCounts:
    counts = Counter(trial.verdict for trial in merge_trials(trials))
    return OutcomeCounts(
        pass_=counts[CaseVerdict.PASS], fail=counts[CaseVerdict.FAIL], unread=counts[CaseVerdict.UNREAD],
        skipped=counts[CaseVerdict.SKIPPED], scoped=counts[CaseVerdict.SCOPED],
        withheld=counts[CaseVerdict.WITHHELD],
    )


def assert_outcomes(result: PredictionResult, trials: Iterable[TrialObservation]) -> None:
    if result.outcome_counts != summarize_outcomes(trials):
        raise AssertionError("INV-3-outcomes: counts differ from the verdicts of the trial cells")


def summarize_strata(trials: Iterable[TrialObservation]) -> dict[str, StratumCounts]:
    groups: dict[str, list[TrialObservation]] = {}
    for trial in merge_trials(trials):
        groups.setdefault(trial.stratum_key, []).append(trial)
    return {key: StratumCounts(len(group), sum(t.verdict is CaseVerdict.PASS for t in group),
                              sum(t.verdict is CaseVerdict.FAIL for t in group),
                              sum(t.censored for t in group))
            for key, group in groups.items()}


def _empty_strata(declared_strata: Iterable[str], strata: Mapping[str, StratumCounts]) -> Iterator[str]:
    return (key for key in declared_strata if key not in strata or strata[key].trials == 0)


def strata_diagnostics(declared_strata: Iterable[str], strata: Mapping[str, StratumCounts]
                       ) -> tuple[Diagnostic, ...]:
    return tuple(Diagnostic("INV-2-strata", f"strata.{key}", "nonzero trials", "0")
                 for key in sorted(_empty_strata(declared_strata, strata)))


def assert_strata(result: PredictionResult, trials: Iterable[TrialObservation]) -> None:
    zero = StratumCounts(0, 0, 0, 0)
    counts = summarize_strata(trials)
    for key in result.strata.keys() | counts.keys():
        if result.strata.get(key, zero) != counts.get(key, zero):
            raise AssertionError(f"INV-2-strata: counts differ for strata.{key}")
    for diagnostic in strata_diagnostics(result.declared_strata, result.strata):
        if result.result is not Result.INCONCLUSIVE or not any(
            row.invariant == diagnostic.invariant and row.field == diagnostic.field
            for row in result.diagnostics
        ):
            raise AssertionError(f"INV-2-strata: {diagnostic.field} requires inconclusive and a diagnostic")


def assert_device(result: PredictionResult, trials: Iterable[TrialObservation]) -> None:
    if result.device_verdict is not CaseVerdict.WITHHELD and any(
        trial.device_evidence is not DeviceEvidence.ACTUAL_DEVICE for trial in merge_trials(trials)
    ):
        raise AssertionError("INV-4-device: non-actual device evidence requires withheld")


def binding_diagnostics(observation: TrialObservation | PredictionResult,
                        prediction: Mapping) -> tuple[Diagnostic, ...]:
    """Compare against a graph-prediction record, whose source edition may carry extra metadata."""
    prediction_id = prediction["id"]
    _type(prediction_id, "prediction id", str)
    content = prediction["content"]
    criterion = content["criterion_sha256"]
    _digest(criterion, 64, "prediction criterion_sha256")
    source = content["source_edition"]
    pinned = ReceiverEdition(source["id"], source["revision"], source["body_sha256"], None)
    edition = observation.receiver_edition
    diagnostics = []

    if observation.prediction_id != prediction_id:
        diagnostics.append(Diagnostic("INV-5-binding", "prediction_id", prediction_id, observation.prediction_id))
    if observation.criterion_sha256 != criterion:
        diagnostics.append(Diagnostic("INV-5-binding", "criterion_sha256", criterion,
                                      observation.criterion_sha256))
    if replace(edition, commit=None) != pinned:
        diagnostics.append(Diagnostic("INV-5-binding", "receiver_edition", _json(pinned), _json(edition)))
    elif edition.body_sha256 is None and edition.commit is None:
        diagnostics.append(Diagnostic("INV-5-binding", "receiver_edition", "body_sha256 or commit", None))
    key = content.get("answer_key_sha256")
    if key is not None and isinstance(observation, TrialObservation):
        _digest(key, 64, "prediction answer_key_sha256")
        if observation.answer_key_sha256 != key:
            diagnostics.append(Diagnostic("INV-5-binding", "answer_key_sha256", key,
                                          observation.answer_key_sha256))
    return tuple(sorted(diagnostics, key=_diagnostic_key))


def bind_trial(trial: TrialObservation, prediction: Mapping
               ) -> tuple[TrialObservation, tuple[Diagnostic, ...]]:
    """Withhold mismatched evidence and return the fields that prevented binding."""
    diagnostics = binding_diagnostics(trial, prediction)
    if diagnostics:
        trial = replace(trial, verdict=CaseVerdict.WITHHELD)
    return trial, diagnostics


def assert_binding(result: PredictionResult, trials: Iterable[TrialObservation], prediction: Mapping) -> None:
    mismatches = binding_diagnostics(result, prediction)
    if mismatches:
        raise AssertionError(f"INV-5-binding: report mismatch on {mismatches[0].field}")
    diagnostic_fields = {(row.invariant, row.field) for row in result.diagnostics}
    for trial in trials:
        for row in binding_diagnostics(trial, prediction):
            if trial.verdict is not CaseVerdict.WITHHELD or (row.invariant, row.field) not in diagnostic_fields:
                raise AssertionError(f"INV-5-binding: {row.field} requires withheld and a diagnostic")


def classify_result(expected_fixture_verdict: CaseVerdict, controls: Iterable[ControlResult],
                    declared_strata: Iterable[str], strata: Mapping[str, StratumCounts]) -> Result:
    """Classify even an incomplete run. A report requires at least one control."""
    controls = tuple(controls)
    if not controls or any(row.verdict != row.expected_verdict for row in controls):
        return Result.INCONCLUSIVE
    if next(_empty_strata(declared_strata, strata), None) is not None:
        return Result.INCONCLUSIVE
    return {CaseVerdict.PASS: Result.SUPPORTED, CaseVerdict.FAIL: Result.FALSIFIED}.get(
        expected_fixture_verdict, Result.INCONCLUSIVE,
    )


def assert_result(result: PredictionResult) -> None:
    for control in result.controls:
        if control.verdict is CaseVerdict.PASS:
            raise AssertionError(
                f"INV-6-result: {control.mutation_id} passed {control.applicable_assertion}"
            )
    expected = classify_result(result.expected_fixture_verdict, result.controls,
                               result.declared_strata, result.strata)
    if result.result is not expected:
        raise AssertionError(f"INV-6-result: expected {expected}, observed {result.result}")


def assert_replay(result: PredictionResult, trials: Iterable[TrialObservation], prediction: Mapping) -> None:
    """Audit a report against its trial evidence and authoritative prediction."""
    trials = tuple(trials)
    if any(trial.prediction_id != result.prediction_id for trial in trials):
        raise AssertionError("report contains observations for another prediction_id")
    assert_binding(result, trials, prediction)
    assert_strata(result, trials)
    assert_outcomes(result, trials)
    assert_device(result, trials)
    assert_result(result)
