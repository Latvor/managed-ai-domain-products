"""A portable first-result exercise: one input the buyer controls and a result they can own.

A `first-result-exercise/1` document tells a new reader how to get their own first result:

- `input`: the one input the buyer controls (`name`, `meaning`, `controlled_by: "buyer"`) and the
  `sample` value the published sample result was made with;
- `starting_conditions`: what must be true before the first step;
- `action`: the steps, in order;
- `expected_output`: the `sample` result (a flat object of fields), the fields that
  `varies_with_input` and the fields that stay `invariant`; together they are every field;
- `changed_input_check`: a second recorded run with a different `input`, its `output` and the
  fields it `changes`. Exactly the declared fields differ from the sample, all of them vary with
  the input, and no invariant field moves;
- `sample_label`: how the sample result is labelled for the reader.

The exercise is portable: no step, condition or label points at a local machine, a private
network address or a local file, and with a tenant context none of its copy carries the tenant's
internal record ids or vocabulary. `first_result_smells` reads one exercise.

`first_result_report` scores a `first-result-trial/1`: each attempt is one new reader following the
exercise with an input of their own. An attempt reproduces the exercise when its output has the
sample's fields, its invariant fields equal the sample's and, for a changed input, a varying field
moved. It identifies the difference when the fields the reader names are exactly the fields where
their result differs from the sample. Nothing here fetches, opens a store or starts a process.
"""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256

from products_page_reading import Smell, ordered, phrase_hits
from products_tenant_context import TenantContext

__all__ = (
    "EXERCISE_FORMAT",
    "TRIAL_FORMAT",
    "Attempt",
    "FirstResultReport",
    "exercise_digest",
    "first_result_report",
    "first_result_smells",
)
EXERCISE_FORMAT = "first-result-exercise/1"
TRIAL_FORMAT = "first-result-trial/1"
_SCALAR = (str, int, float, bool)
# Home-path prefixes of the local machines a portable exercise must not point at. They are this
# detector's vocabulary, not a path of any machine, and are declared in parts, the construction the
# screen owner's turn 29 item 11 disposes of for detector vocabulary in detector source.
_HOME_PREFIXES = ("/" + "home" + "/", "/" + "Users" + "/", "~" + "/")
# Locators only the author's own machine or network can open.
_LOCAL = (
    re.compile(r"\blocalhost\b|\b127(?:\.\d{1,3}){3}\b|\[::1\]|\b0\.0\.0\.0\b", re.IGNORECASE),
    re.compile(r"\b(?:10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2})\b"),
    re.compile(r"\bfile://|(?<![\w/])[A-Za-z]:[\\/]|(?<![\w.])(?:" + "|".join(map(re.escape, _HOME_PREFIXES)) + ")", re.IGNORECASE),
    re.compile(r"\b[\w-]+\.(?:local|internal|lan|corp)\b", re.IGNORECASE),
)


def exercise_digest(exercise: bytes) -> str:
    """The SHA-256 digest a trial pins its exercise by."""
    return sha256(exercise).hexdigest()


def _texty(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _texts(value: object) -> bool:
    return isinstance(value, list) and bool(value) and all(_texty(v) for v in value)


def _flat(value: object) -> bool:
    return isinstance(value, Mapping) and bool(value) and all(
        isinstance(k, str) and isinstance(v, _SCALAR) for k, v in value.items()
    )


def _fields(value: object) -> frozenset[str] | None:
    return frozenset(value) if isinstance(value, list) and all(_texty(v) for v in value) else None


def _differs(sample: Mapping, other: Mapping) -> frozenset[str]:
    return frozenset(k for k in sample if k in other and other[k] != sample[k])


def _strings(value: object, path: str = "") -> list[tuple[str, str]]:
    if isinstance(value, Mapping):
        return [s for k, v in value.items() for s in _strings(v, f"{path}.{k}" if path else str(k))]
    if isinstance(value, list):
        return [s for i, v in enumerate(value) for s in _strings(v, f"{path}[{i}]")]
    return [(path, value)] if isinstance(value, str) else []


def _portability_smells(exercise: Mapping, route: str, context: TenantContext | None) -> list[Smell]:
    smells = []
    for path, text in _strings({k: exercise.get(k) for k in ("starting_conditions", "action", "sample_label", "input")}):
        if any(p.search(text) for p in _LOCAL):
            smells.append(Smell("exercise-not-portable", route, f"{path} points at a local machine, network or file"))
        if context is not None:
            for pattern in context.internal_ids:
                if hit := pattern.search(text):
                    smells.append(Smell("exercise-internal-copy", route, f"{path} cites the internal id {hit.group(0)!r}"))
            for phrase in phrase_hits(text, context.internal_vocabulary):
                smells.append(Smell("exercise-internal-copy", route, f"{path} says {phrase!r}"))
    return smells


def _output_smells(exercise: Mapping, route: str) -> list[Smell]:
    expected = exercise.get("expected_output")
    if not isinstance(expected, Mapping) or not _flat(expected.get("sample")):
        return [Smell("exercise-part-missing", route, "expected_output needs a sample result of named fields")]
    sample = expected["sample"]
    varies, invariant = _fields(expected.get("varies_with_input")), _fields(expected.get("invariant", []))
    smells = []
    if varies is None or invariant is None or varies & invariant or (varies | invariant) != frozenset(sample):
        smells.append(Smell("exercise-output-unpartitioned", route, "every sample field either varies with the input or stays invariant"))
        return smells
    if not varies:
        smells.append(Smell("exercise-output-unpartitioned", route, "no field varies with the input, so no result is the reader's own"))
    check = exercise.get("changed_input_check")
    entry = exercise.get("input")
    sample_input = entry.get("sample") if isinstance(entry, Mapping) else None
    if not isinstance(check, Mapping) or "input" not in check or not _flat(check.get("output")):
        smells.append(Smell("exercise-part-missing", route, "changed_input_check needs an input and its recorded output"))
        return smells
    if check["input"] == sample_input:
        smells.append(Smell("exercise-check-unchanged", route, "the changed-input check uses the sample input"))
    output = check["output"]
    moved = _differs(sample, output)
    declared = _fields(check.get("changes"))
    if frozenset(output) != frozenset(sample):
        smells.append(Smell("exercise-check-inconsistent", route, "the changed output does not have the sample's fields"))
    elif not moved:
        smells.append(Smell("exercise-check-inconsistent", route, "the changed input moves no field"))
    else:
        if moved & invariant:
            smells.append(Smell("exercise-check-inconsistent", route, f"invariant fields {sorted(moved & invariant)} moved"))
        if declared != moved:
            smells.append(Smell("exercise-check-inconsistent", route, f"declares {sorted(declared or ())} changed, {sorted(moved)} did"))
    return smells


def first_result_smells(exercise: Mapping, *, context: TenantContext | None = None, route: str | None = None) -> tuple[Smell, ...]:
    """Every reason one `first-result-exercise/1` is not a portable, reproducible first result.

    Smells are reported under `route` (the exercise id unless given). Pass the tenant `context` to
    refuse the tenant's internal ids and vocabulary in reader copy. Empty when the exercise passes.
    """
    if not isinstance(exercise, Mapping):
        raise TypeError("an exercise is a JSON object")
    route = route if route is not None else str(exercise.get("exercise_id", "exercise"))
    if exercise.get("format") != EXERCISE_FORMAT:
        return (Smell("exercise-invalid", route, f"format is {exercise.get('format')!r}, not {EXERCISE_FORMAT}"),)
    smells = []
    entry = exercise.get("input")
    if not isinstance(entry, Mapping) or not _texty(entry.get("name")) or not _texty(entry.get("meaning")) or not isinstance(entry.get("sample"), _SCALAR):
        smells.append(Smell("exercise-part-missing", route, "input needs a name, its meaning and the sample value"))
    elif entry.get("controlled_by") != "buyer":
        smells.append(Smell("exercise-input-not-buyer", route, f"the input is controlled by {entry.get('controlled_by')!r}, not the buyer"))
    for part in ("starting_conditions", "action"):
        if not _texts(exercise.get(part)):
            smells.append(Smell("exercise-part-missing", route, f"{part} needs at least one stated line"))
    if not _texty(exercise.get("sample_label")):
        smells.append(Smell("exercise-sample-unlabelled", route, "the sample result is not labelled as a sample"))
    smells += _output_smells(exercise, route)
    smells += _portability_smells(exercise, route, context)
    return ordered(smells)


@dataclass(frozen=True, slots=True)
class Attempt:
    reader: str
    owned: bool
    reproduced: bool
    identified: bool
    ms: float


@dataclass(frozen=True, slots=True)
class FirstResultReport:
    attempts: tuple[Attempt, ...]
    smells: tuple[Smell, ...]

    @property
    def owned(self) -> tuple[Attempt, ...]:
        return tuple(a for a in self.attempts if a.owned)

    @property
    def reproduced_share(self) -> float | None:
        owned = self.owned
        return sum(a.reproduced for a in owned) / len(owned) if owned else None

    @property
    def identified_share(self) -> float | None:
        owned = self.owned
        return sum(a.identified for a in owned) / len(owned) if owned else None


def _attempt(entry: object, sample_input: object, expected: Mapping) -> Attempt | None:
    if not isinstance(entry, Mapping) or not _texty(entry.get("reader")) or not isinstance(entry.get("input"), _SCALAR):
        return None
    ms, named = entry.get("ms"), _fields(entry.get("named_differences", []))
    if not isinstance(ms, (int, float)) or isinstance(ms, bool) or ms < 0 or named is None:
        return None
    sample = expected["sample"]
    invariant = frozenset(expected.get("invariant", []))
    output = entry.get("output")
    owned = entry["input"] != sample_input
    reproduced = identified = False
    if _flat(output) and frozenset(output) == frozenset(sample):
        moved = _differs(sample, output)
        reproduced = not (moved & invariant) and (bool(moved) or not owned)
        identified = named == moved
    return Attempt(entry["reader"], owned, reproduced, identified, float(ms))


def first_result_report(exercise: bytes, trial: Mapping, *, min_share: float = 1.0) -> FirstResultReport:
    """Score a `first-result-trial/1` of new readers following one exercise.

    `exercise` is the exact bytes of the exercise; the trial pins them by `exercise_sha256`. Each of
    the trial's `attempts` names the `reader`, whether they are a `new_reader`, the `input` they
    chose, the `output` they got, the `named_differences` they saw from the sample and the `ms`
    they took. Attempts with the sample input are scored but are not the reader's own result.
    Every owned attempt in at least `min_share` must reproduce the exercise and identify the
    difference, or the report carries `exercise-not-reproduced` or `difference-not-identified`.
    """
    if not isinstance(trial, Mapping):
        raise TypeError("a trial is a JSON object")
    route = str(trial.get("trial_id", "trial"))
    if trial.get("format") != TRIAL_FORMAT:
        return FirstResultReport((), (Smell("trial-invalid", route, f"format is {trial.get('format')!r}, not {TRIAL_FORMAT}"),))
    if not isinstance(exercise, bytes) or trial.get("exercise_sha256") != exercise_digest(exercise):
        return FirstResultReport((), (Smell("trial-exercise-mismatch", route, "the exercise bytes are not the pinned exercise"),))
    try:
        document = json.loads(exercise.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return FirstResultReport((), (Smell("trial-invalid", route, "the exercise is not JSON"),))
    problems = list(first_result_smells(document, route=route))
    if problems:
        return FirstResultReport((), ordered([Smell("trial-invalid", route, "the exercise itself does not pass"), *problems]))
    expected, sample_input = document["expected_output"], document["input"]["sample"]
    smells, attempts, readers = [], [], set()
    entries = trial.get("attempts")
    for index, entry in enumerate(entries if isinstance(entries, list) else ()):
        attempt = _attempt(entry, sample_input, expected)
        if attempt is None:
            smells.append(Smell("trial-invalid", route, f"attempts[{index}] needs a reader, an input, named differences and a time"))
            continue
        if entry.get("new_reader") is not True or attempt.reader in readers:
            smells.append(Smell("reader-not-new", route, f"reader {attempt.reader} had seen the exercise before"))
            continue
        readers.add(attempt.reader)
        attempts.append(attempt)
        if not attempt.owned:
            smells.append(Smell("attempt-not-owned", route, f"reader {attempt.reader} used the sample input"))
    owned = [a for a in attempts if a.owned]
    if not owned:
        smells.append(Smell("exercise-not-reproduced", route, "no new reader ran the exercise with their own input"))
    else:
        for field, code in (("reproduced", "exercise-not-reproduced"), ("identified", "difference-not-identified")):
            share = sum(getattr(a, field) for a in owned) / len(owned)
            if share < min_share:
                smells.append(Smell(code, route, f"{share:.0%} of {len(owned)} owned attempt(s) {field}; needs {min_share:.0%}"))
    return FirstResultReport(tuple(attempts), ordered(smells))
