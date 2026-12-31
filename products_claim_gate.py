"""Peak, projection and check wording: each number on a conversion register says what it is.

A `conversion-register/1` document lists the numbers a landing page prints to convert a buyer.
Each claim is one of three kinds:

- `peak`: the highest value observed in a stated, timed window. It is observed, pinned to its
  sources, and worded as a peak, never as what the work typically or steadily does;
- `projection`: a value computed from observed claims (its `basis`). Nothing was timed for it, it
  is worded as an estimate and never with the verbs of an observation;
- `check`: a pass count over a stated sample of a named verification (`checked`, `sample`,
  `passed`). It prints its sample size and is never worded as a guarantee.

Every claim prints its own number, states the `scope` it covers and lists the workload labels it
`covers`, and no claim promises the reader's own result. `claim_wording_smells` reads one register.

`comprehension_report` scores a blinded trial of two register versions that differ in wording only:
identical source pins, claims, values, kinds and coverage. Each reader sees one version and, for a
claim, answers which number was observed (`observed`: `observed` or `projected`), what was timed
(`timed`: the timed span, or the basis's span for a projection) and whether their workload is
covered (`covered`: `yes` or `no`, scored against the reader's `workload`). The report gives the
accuracy and median time of each question for each version, and the version that leads each
question. Nothing here fetches, opens a store or starts a process.
"""

import json
import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from statistics import median

from products_claim_wording import (
    ALL_CUES, GUARANTEE_CUES, KINDS, OBSERVED_CUES, PEAK_CUES, PROJECTION_CUES, PROMISE_CUES, TYPICAL_CUES,
)
from products_page_reading import Smell, ordered

__all__ = (
    "KINDS",
    "QUESTIONS",
    "REGISTER_FORMAT",
    "TRIAL_FORMAT",
    "ComprehensionReport",
    "QuestionResult",
    "valid_agency_remit",
    "claim_wording_smells",
    "comprehension_report",
    "register_digest",
)
REGISTER_FORMAT = "conversion-register/1"
TRIAL_FORMAT = "claim-comprehension-trial/1"
OBSERVED_KINDS = frozenset({"peak", "check"})
QUESTIONS = ("observed", "timed", "covered")
_STRUCTURAL_SMELLS = frozenset({
    "claim-agency-invalid", "register-invalid", "claim-invalid", "claim-scope-missing", "claim-untimed", "projection-basis-missing",
})
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


_NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")


def _texty(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _count(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _normal(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().strip(".;:,").casefold()


def _pinned(pin: object) -> bool:
    return (
        isinstance(pin, Mapping) and _texty(pin.get("namespace")) and _texty(pin.get("id"))
        and _count(pin.get("revision")) and pin["revision"] >= 1 and bool(_SHA256.match(str(pin.get("sha256", ""))))
    )


def _pin_key(pin: Mapping) -> tuple[str, str, int, str]:
    return (pin["namespace"], pin["id"], pin["revision"], pin["sha256"])


def _window(window: object) -> bool:
    if not isinstance(window, Mapping):
        return False
    try:
        start, end = (datetime.fromisoformat(str(window[k])) for k in ("start", "end"))
    except (KeyError, ValueError):
        return False
    return start.tzinfo is not None and end.tzinfo is not None and start < end


def _prints(text: str, value: float) -> bool:
    return any(math.isclose(float(n.replace(",", "")), value, rel_tol=1e-9, abs_tol=1e-9) for n in _NUMBER.findall(text))


def register_digest(register: bytes) -> str:
    """The SHA-256 digest a trial pins each register version by."""
    return sha256(register).hexdigest()


def _claims(register: Mapping) -> list[Mapping]:
    claims = register.get("claims")
    return [c for c in claims if isinstance(c, Mapping)] if isinstance(claims, list) else []


def _observed_smells(claim: Mapping, cid: str, route: str) -> list[Smell]:
    smells = []
    timed = claim.get("timed")
    if not isinstance(timed, Mapping) or not _texty(timed.get("span")) or not _window(timed.get("window")):
        smells.append(Smell("claim-untimed", route, f"{cid}: an observed claim names its timed span and an offset window"))
    sources = claim.get("sources")
    if not isinstance(sources, list) or not sources or not all(_pinned(s) for s in sources):
        smells.append(Smell("claim-source-unpinned", route, f"{cid}: sources need namespace, id, revision and SHA-256"))
    return smells


def _peak_smells(claim: Mapping, cid: str, text: str, route: str) -> list[Smell]:
    smells = []
    if not PEAK_CUES.search(text):
        smells.append(Smell("peak-unmarked", route, f"{cid}: a peak is not worded as a peak"))
    if hit := TYPICAL_CUES.search(text):
        smells.append(Smell("peak-worded-as-typical", route, f"{cid}: a peak says {hit.group(0)!r}"))
    return smells


def _projection_smells(claim: Mapping, cid: str, text: str, route: str, kinds: Mapping[str, str]) -> list[Smell]:
    smells = []
    if not PROJECTION_CUES.search(text):
        smells.append(Smell("projection-unmarked", route, f"{cid}: a projection is not worded as an estimate"))
    if hit := OBSERVED_CUES.search(text):
        smells.append(Smell("projection-worded-as-observed", route, f"{cid}: a projection says {hit.group(0)!r}"))
    if "timed" in claim or "sources" in claim:
        smells.append(Smell("projection-worded-as-observed", route, f"{cid}: a projection carries its own timing or sources"))
    basis = claim.get("basis")
    if not isinstance(basis, list) or not basis or not all(_texty(b) and kinds.get(b) in OBSERVED_KINDS for b in basis):
        smells.append(Smell("projection-basis-missing", route, f"{cid}: the basis must name observed claims of this register"))
    return smells


def _check_smells(claim: Mapping, cid: str, text: str, route: str) -> list[Smell]:
    sample, passed = claim.get("sample"), claim.get("passed")
    if not _texty(claim.get("checked")) or not _count(sample) or sample < 1 or not _count(passed) or passed > sample:
        return [Smell("claim-invalid", route, f"{cid}: a check names what was checked and passed <= sample >= 1")]
    smells = []
    if not _prints(text, sample):
        smells.append(Smell("check-sample-unstated", route, f"{cid}: the wording does not print the sample of {sample}"))
    if hit := GUARANTEE_CUES.search(text):
        smells.append(Smell("check-worded-as-guarantee", route, f"{cid}: a check says {hit.group(0)!r}"))
    elif passed < sample and (hit := ALL_CUES.search(text)):
        smells.append(Smell("check-overstated", route, f"{cid}: {passed} of {sample} passed but the wording says {hit.group(0)!r}"))
    value = claim["value"]
    share = 100 * passed / sample
    if not (math.isclose(value, passed) or (claim.get("unit") == "%" and abs(value - share) <= 0.5)):
        smells.append(Smell("check-value-mismatch", route, f"{cid}: {value} is neither {passed} passed nor {share:.1f}%"))
    return smells


_AGENCY_FIELDS = ("user_choice", "ai_remit", "outcome_authority")


def valid_agency_remit(claim: Mapping) -> bool:
    """Check who decides one outcome under the Wave-392A role distinction.

    A reserved choice stays with the user. Explicitly declaring no remaining
    choice still requires an accountable actor. Diagnosis and advice confer
    no decision authority. An AI may act within a remit set by someone else.
    This checks the declared roles only. It cannot establish comprehension.
    """
    if not isinstance(claim, Mapping):
        return False
    choice, remit, authority = (claim.get(k) for k in _AGENCY_FIELDS)
    return (
        choice in ("reserved", "none")
        and remit in ("none", "diagnose", "recommend", "act")
        and authority in ("user", "ai", "reviewer", "team")
        and (choice == "reserved") == (authority == "user")
        and (authority != "ai" or remit == "act")
    )


def _claim_smells(claim: Mapping, route: str, kinds: Mapping[str, str]) -> list[Smell]:
    cid = str(claim.get("claim_id"))
    kind, text, value = claim.get("kind"), claim.get("text"), claim.get("value")
    if kind not in KINDS or not _texty(text) or not _number(value) or not _texty(claim.get("unit")):
        return [Smell("claim-invalid", route, f"{cid}: a claim has a kind ({', '.join(KINDS)}), text, value and unit")]
    smells = []
    if any(k in claim for k in _AGENCY_FIELDS) and not valid_agency_remit(claim):
        smells.append(Smell("claim-agency-invalid", route,
                            f"{cid}: specify a consistent user choice, AI remit and outcome authority"))
    if not _prints(text, value):
        smells.append(Smell("claim-number-unstated", route, f"{cid}: the wording does not print {value}"))
    covers = claim.get("covers")
    if not _texty(claim.get("scope")) or not isinstance(covers, list) or not covers or not all(_texty(c) for c in covers):
        smells.append(Smell("claim-scope-missing", route, f"{cid}: a claim states its scope and the workloads it covers"))
    if hit := PROMISE_CUES.search(text):
        smells.append(Smell("claim-scope-overreach", route, f"{cid}: promises the reader's result with {hit.group(0)!r}"))
    if kind in OBSERVED_KINDS:
        smells += _observed_smells(claim, cid, route)
    if kind == "peak":
        smells += _peak_smells(claim, cid, text, route)
    elif kind == "projection":
        smells += _projection_smells(claim, cid, text, route, kinds)
    else:
        smells += _check_smells(claim, cid, text, route)
    return smells


def claim_wording_smells(register: Mapping, *, route: str | None = None) -> tuple[Smell, ...]:
    """Every wording smell in one `conversion-register/1`, reported under `route` (its register id
    unless given). Returns an empty tuple when every claim is worded as the kind it is."""
    if not isinstance(register, Mapping):
        raise TypeError("a register is a JSON object")
    route = route if route is not None else str(register.get("register_id", "register"))
    if register.get("format") != REGISTER_FORMAT:
        return (Smell("register-invalid", route, f"format is {register.get('format')!r}, not {REGISTER_FORMAT}"),)
    claims = _claims(register)
    if not claims or len(claims) != len(register.get("claims", [])):
        return (Smell("register-invalid", route, "a register lists its claims as objects"),)
    smells: list[Smell] = []
    seen_ids: set[str] = set()
    repeated_ids: set[str] = set()
    kinds: dict[str, str] = {}
    for c in claims:
        cid = c.get("claim_id")
        if not _texty(cid):
            smells.append(Smell("register-invalid", route, f"claim id {cid!r} is missing or repeated"))
            continue
        if cid in seen_ids:
            if cid not in repeated_ids:
                repeated_ids.add(cid)
                smells.append(Smell("register-invalid", route, f"claim id {cid!r} is missing or repeated"))
        else:
            seen_ids.add(cid)
        if isinstance(c.get("kind"), str):
            kinds[cid] = c["kind"]
    for claim in claims:
        smells += _claim_smells(claim, route, kinds)
    return ordered(smells)


@dataclass(frozen=True, slots=True)
class QuestionResult:
    """Accuracy and time for one question on one register version."""

    version: str
    question: str
    answered: int
    correct: int
    accuracy: float | None
    median_ms: float | None


@dataclass(frozen=True, slots=True)
class ComprehensionReport:
    results: tuple[QuestionResult, ...]
    # The version that leads each question: higher accuracy, then the lower median time.
    leaders: Mapping[str, str | None]
    smells: tuple[Smell, ...]

    def result(self, version: str, question: str) -> QuestionResult:
        return next(r for r in self.results if r.version == version and r.question == question)


def _window_key(timed: object) -> tuple[str, str] | None:
    if not isinstance(timed, Mapping) or not _window(timed.get("window")):
        return None
    win = timed["window"]
    return (str(win["start"]), str(win["end"]))


def _substance(register: Mapping) -> dict[str, tuple]:
    """What a wording-only comparison must keep equal: every non-wording claim field."""
    out: dict[str, tuple] = {}
    for c in _claims(register):
        timed = c.get("timed")
        span = _normal(timed["span"]) if isinstance(timed, Mapping) and _texty(timed.get("span")) else ""
        covers = c.get("covers")
        basis = c.get("basis")
        out[str(c.get("claim_id"))] = (
            c.get("kind"), c.get("value"), c.get("unit"),
            tuple(sorted(map(str, covers))) if isinstance(covers, list) else (),
            tuple(map(str, basis)) if isinstance(basis, list) else (),
            span, _window_key(timed),
            _normal(c["checked"]) if _texty(c.get("checked")) else None,
            _normal(c["scope"]) if _texty(c.get("scope")) else None,
            c.get("sample"), c.get("passed"),
            tuple(c.get(k) for k in _AGENCY_FIELDS),
        )
    return out


def _pins(register: Mapping) -> frozenset[tuple]:
    return frozenset(
        _pin_key(p)
        for c in _claims(register)
        for p in (c.get("sources") if isinstance(c.get("sources"), list) else ())
        if _pinned(p)
    )


def _timed_span(claim: Mapping, by_id: Mapping[str, Mapping]) -> str | None:
    if claim.get("kind") == "projection":
        basis = claim.get("basis")
        first = basis[0] if isinstance(basis, list) and basis and _texty(basis[0]) else None
        claim = by_id.get(first, {}) if first is not None else {}
    timed = claim.get("timed")
    span = timed.get("span") if isinstance(timed, Mapping) else None
    return _normal(span) if _texty(span) else None


def _score(question: str, answer: object, claim: Mapping, by_id: Mapping[str, Mapping], workload: str) -> bool | None:
    """True or False for a scorable answer, None for one outside the question's answer set."""
    if question == "observed":
        if not isinstance(answer, str) or answer not in ("observed", "projected"):
            return None
        return (answer == "observed") == (claim.get("kind") in OBSERVED_KINDS)
    if question == "timed":
        return _normal(answer) == _timed_span(claim, by_id) if _texty(answer) else None
    if not isinstance(answer, str) or answer not in ("yes", "no"):
        return None
    covers = claim.get("covers")
    if not isinstance(covers, list) or not all(_texty(c) for c in covers):
        return None
    return (answer == "yes") == (workload in covers)


def _load(label: str, data: object, pinned: object, route: str) -> tuple[Mapping | None, list[Smell]]:
    if not isinstance(data, bytes):
        return None, [Smell("trial-register-mismatch", route, f"version {label}: no register bytes were supplied")]
    if pinned != register_digest(data):
        return None, [Smell("trial-register-mismatch", route, f"version {label}: the register bytes are not the pinned version")]
    try:
        register = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None, [Smell("trial-invalid", route, f"version {label}: the register is not JSON")]
    if not isinstance(register, Mapping) or register.get("format") != REGISTER_FORMAT or not _claims(register):
        return None, [Smell("trial-invalid", route, f"version {label}: not a {REGISTER_FORMAT} with claims")]
    if any(s.code in _STRUCTURAL_SMELLS for s in claim_wording_smells(register, route=route)):
        return None, [Smell("trial-invalid", route, f"version {label}: register claims are structurally invalid")]
    return register, []


def _readers(trial: Mapping, versions: Iterable[str], route: str) -> tuple[dict[str, tuple[str, str]], list[Smell]]:
    """Each blinded reader's one version and workload; a reader shown both versions is unblinded."""
    smells, seen = [], {}
    labels = set(versions)
    readers = trial.get("readers")
    for entry in readers if isinstance(readers, list) else ():
        if (
            not isinstance(entry, Mapping) or not _texty(entry.get("reader"))
            or not _texty(entry.get("version")) or entry["version"] not in labels
            or not _texty(entry.get("workload"))
        ):
            smells.append(Smell("trial-invalid", route, "a reader has an id, a trial version and a workload"))
            continue
        rid = entry["reader"]
        if entry.get("blinded") is not True:
            smells.append(Smell("reader-unblinded", route, f"reader {rid} was not blinded to the version"))
        if rid in seen and seen[rid][0] != entry["version"]:
            smells.append(Smell("reader-unblinded", route, f"reader {rid} saw more than one version"))
        seen.setdefault(rid, (entry["version"], entry["workload"]))
    if not seen:
        smells.append(Smell("trial-invalid", route, "the trial has no readers"))
    return seen, smells


def comprehension_report(trial: Mapping, registers: Mapping[str, bytes]) -> ComprehensionReport:
    """Score a `claim-comprehension-trial/1` of two register versions.

    `trial` pins each version label to the SHA-256 of its register (`versions`), lists the blinded
    `readers` (id, version, workload) and their `responses` (`reader`, `claim_id`, `question`,
    `answer`, `ms`). `registers` maps each label to the exact register bytes. The versions must
    share their source pins and their claims' substance, so only the wording is compared.
    """
    if not isinstance(trial, Mapping):
        raise TypeError("a trial is a JSON object")
    route = str(trial.get("trial_id", "trial"))
    versions = trial.get("versions")
    if (
        trial.get("format") != TRIAL_FORMAT or not isinstance(versions, Mapping)
        or len(versions) != 2 or not all(_texty(k) for k in versions)
    ):
        smell = Smell("trial-invalid", route, f"a {TRIAL_FORMAT} pins exactly two register versions")
        return ComprehensionReport((), {q: None for q in QUESTIONS}, (smell,))
    smells: list[Smell] = []
    loaded: dict[str, Mapping] = {}
    for label in sorted(versions):
        register, problems = _load(label, registers.get(label), versions[label], route)
        smells += problems
        if register is not None:
            loaded[label] = register
    if len(loaded) == 2:
        a, b = (loaded[label] for label in sorted(loaded))
        if _pins(a) != _pins(b) or not _pins(a):
            smells.append(Smell("trial-sources-differ", route, "the two versions do not cite identical source pins"))
        if _substance(a) != _substance(b):
            smells.append(Smell("trial-substance-differs", route, "the versions differ in more than wording"))
    # Preserve descriptive scores but withhold a winner for incomparable registers.
    comparable = not smells
    readers, problems = _readers(trial, versions, route)
    smells += problems
    tallies: dict[tuple[str, str], list[tuple[bool, float]]] = {(v, q): [] for v in sorted(versions) for q in QUESTIONS}
    responses = trial.get("responses")
    for index, response in enumerate(responses if isinstance(responses, list) else ()):
        rid = response.get("reader") if isinstance(response, Mapping) else None
        reader = readers.get(rid) if _texty(rid) else None
        register = loaded.get(reader[0]) if reader else None
        if reader is None or register is None:
            smells.append(Smell("trial-response-invalid", route, f"responses[{index}] names no reader of a loaded version"))
            continue
        by_id = {c["claim_id"]: c for c in _claims(register) if _texty(c.get("claim_id"))}
        cid = response.get("claim_id")
        claim = by_id.get(cid) if _texty(cid) else None
        question, ms = response.get("question"), response.get("ms")
        verdict = (
            _score(question, response.get("answer"), claim, by_id, reader[1])
            if claim and isinstance(question, str) and question in QUESTIONS else None
        )
        if verdict is None or not _number(ms) or ms < 0:
            smells.append(Smell("trial-response-invalid", route, f"responses[{index}] is not a scorable answer with a time"))
            continue
        tallies[(reader[0], question)].append((verdict, float(ms)))
    results = []
    for (version, question), marks in tallies.items():
        if not marks:
            smells.append(Smell("trial-question-unanswered", route, f"version {version}: nobody answered {question!r}"))
        correct = sum(1 for ok, _ in marks if ok)
        results.append(QuestionResult(
            version, question, len(marks), correct, correct / len(marks) if marks else None,
            median(ms for _, ms in marks) if marks else None,
        ))
    leaders = {}
    for question in QUESTIONS:
        scored = [r for r in results if r.question == question and r.accuracy is not None]
        ranked = sorted(scored, key=lambda r: (-r.accuracy, r.median_ms, r.version))
        tie = len(ranked) > 1 and (ranked[0].accuracy, ranked[0].median_ms) == (ranked[1].accuracy, ranked[1].median_ms)
        leaders[question] = ranked[0].version if comparable and len(ranked) == 2 and not tie else None
    return ComprehensionReport(tuple(results), leaders, ordered(smells))
