"""Transpose a pinned Research node into a Products hypothesis and check it against gate outputs.

``transpose_research_node`` reads one exactly pinned research record and returns a
``products-research-hypothesis/2`` document that carries the pin unchanged, the research kind,
the record's own words and its qualified relations, plus the Products lens, routes and prediction
rows the caller supplies. ``compare_hypothesis`` checks that document against the Smell, Finding,
resume-motif and coverage observations of one named build and reports ``drift``, ``held`` or
``insufficient-evidence`` for every prediction row and overall.

Both functions are pure. They read no file, clock, network or store: the caller fetches the
source bytes, names the namespaces it trusts and publishes the report. Every refusal is a
``ValueError`` with a stable message.
"""

import json
from collections.abc import Collection, Mapping
from hashlib import sha256
from typing import Any

from managed_ai_information.core.storage import MAX_BYTES, strict_json_loads
from managed_ai_information.store.protocol.edition_pins import native_record

__all__ = (
    "HYPOTHESIS_FORMAT", "REPORT_FORMAT", "RESEARCH_KINDS", "LENSES", "ROW_SOURCES",
    "DRIFT", "HELD", "INSUFFICIENT", "canonical_bytes", "transpose_research_node",
    "compare_hypothesis",
)

HYPOTHESIS_FORMAT = "products-research-hypothesis/2"
REPORT_FORMAT = "products-research-hypothesis-report/1"
NATIVE_FORMAT = "g60-agent-system/0.1"
PIN_KEYS = ("edition", "namespace", "record_id", "sha256")
RESEARCH_KINDS = frozenset({
    "hypothesis", "argument", "observation", "evidence", "assumption", "counterargument",
    "falsifier", "open_question", "conclusion",
})
LENSES = frozenset({
    "onboarding-activation", "journey-continuity-recovery", "sibling-flow-symmetry",
    "cognitive-optical-load", "copy-claim-honesty", "compounding-action-cost",
})
ROW_SOURCES = frozenset({"smell", "finding", "resume", "coverage"})
ROW_KEYS = ("source", "code", "route", "expect")
DOCUMENT_KEYS = frozenset({
    "format", "source", "kind", "title", "statement", "question", "relations", "lens", "routes",
    "predicts", "sha256",
})
OBSERVATION_KEYS = frozenset({"build", "covered_routes", "smells", "findings", "resume", "observed"})

DRIFT = "drift"
HELD = "held"
INSUFFICIENT = "insufficient-evidence"
EXPECT_ABSENT = "absent"
EXPECT_OBSERVED = "observed"
FINDING_VERDICTS = frozenset({DRIFT, INSUFFICIENT})

# The resume-motif report contract: its format and how each motif verdict reads here.
RESUME_REPORT_FORMAT = "products-journey-resume-motif/1"
RESUME_VERDICTS = {"RESUME_DRIFT": DRIFT, "NO_DRIFT": HELD, "UNKNOWN": INSUFFICIENT}
RESUME_RELEASE_KEYS = ("build_id", "flag_edition", "role_edition")


def canonical_bytes(value: Any) -> bytes:
    """Return the canonical UTF-8 JSON of a document or report: sorted keys, two-space indent."""
    try:
        text = json.dumps(value, sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False)
    except (TypeError, ValueError):
        raise ValueError("value is not canonical JSON") from None
    return (text + "\n").encode("utf-8")


def _digest(document: Mapping[str, Any]) -> str:
    return sha256(canonical_bytes({k: v for k, v in document.items() if k != "sha256"})).hexdigest()


def _texts(value: Any, message: str) -> list[str]:
    """Read a caller collection of text; one string is not a collection of names."""
    if isinstance(value, (str, bytes, Mapping)) or not isinstance(value, Collection):
        raise ValueError(message)
    items = list(value)
    if not all(isinstance(item, str) for item in items):
        raise ValueError(message)
    return items


def _tuples(value: Any, width: int, message: str) -> list[tuple[str, ...]]:
    if isinstance(value, (str, bytes, Mapping)) or not isinstance(value, Collection):
        raise ValueError(message)
    rows = []
    for item in value:
        if not isinstance(item, (tuple, list)) or len(item) != width:
            raise ValueError(message)
        if not all(isinstance(part, str) for part in item):
            raise ValueError(message)
        rows.append(tuple(item))
    return rows


def _qualify_target(target: str, namespace: str) -> str:
    local = target.removeprefix("record:")
    if 1 <= len(local) <= 120 and all(
        ch.isascii() and (ch.isalnum() or ch in "_-") for ch in local
    ):
        return f"graph:{namespace}:{local}"
    return target


def _relations(value: Any, namespace: str) -> list[list[str]]:
    if not isinstance(value, list):
        raise ValueError("research relations are malformed")
    pairs = []
    for item in value:
        if not isinstance(item, dict):
            raise ValueError("research relations are malformed")
        relation, target = item.get("relation"), item.get("target")
        if not isinstance(relation, str) or not isinstance(target, str):
            raise ValueError("research relations are malformed")
        pairs.append([relation, _qualify_target(target, namespace)])
    return pairs


def _predicts(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, (list, tuple)) or not value:
        raise ValueError("predicts must be a non-empty list of rows")
    rows = []
    for item in value:
        if not isinstance(item, Mapping) or set(item) != set(ROW_KEYS):
            raise ValueError("a prediction row has exactly source, code, route and expect")
        if not all(isinstance(item[key], str) for key in ROW_KEYS):
            raise ValueError("prediction row fields must be text")
        if item["source"] not in ROW_SOURCES:
            raise ValueError("unknown prediction row source")
        if item["source"] in ("smell", "finding") and item["expect"] != EXPECT_ABSENT:
            raise ValueError("prediction row expectation is not comparable")
        if item["source"] == "coverage" and item["expect"] != EXPECT_OBSERVED:
            raise ValueError("prediction row expectation is not comparable")
        if item["source"] == "resume" and item["expect"] not in ("NO_DRIFT", "RESUME_DRIFT"):
            raise ValueError("prediction row expectation is not comparable")
        rows.append({key: item[key] for key in ROW_KEYS})
    return rows


def transpose_research_node(
    source: dict, source_bytes: bytes, *, allowed_namespaces: Collection[str], lens: str,
    routes: list[str], predicts: list[Mapping[str, str]],
) -> dict[str, Any]:
    """Return the Products hypothesis for one pinned research record, without persisting it."""
    if not isinstance(source, dict) or set(source) != set(PIN_KEYS):
        raise ValueError("research source requires an exact pin")
    if not all(isinstance(source[key], str) for key in PIN_KEYS):
        raise ValueError("research source requires an exact pin")
    namespaces = _texts(allowed_namespaces, "allowed_namespaces must be a collection of names")
    if not namespaces:
        raise ValueError("allowed_namespaces must not be empty")
    if source["namespace"] not in namespaces:
        raise ValueError("research source namespace is not allowed")
    if not isinstance(source_bytes, bytes) or len(source_bytes) > MAX_BYTES:
        raise ValueError("research source requires bounded original bytes")
    if sha256(source_bytes).hexdigest() != source["sha256"]:
        raise ValueError("research source bytes differ from the pin")

    try:
        payload = strict_json_loads(source_bytes, "research source", require_object=True)
    except ValueError:
        raise ValueError("research source is not a strict JSON object") from None
    if payload.get("format") != NATIVE_FORMAT:
        raise ValueError("research source is not a native g60 record")
    try:
        record = native_record(source_bytes)
    except ValueError:
        raise ValueError("research record envelope does not verify") from None
    if (source["record_id"], source["edition"]) != (record.get("id"), str(record.get("revision"))):
        raise ValueError("research source identity differs from the pinned edition")
    if record.get("active") is not True:
        raise ValueError("research record is not active")
    kind = record.get("kind")
    if not isinstance(kind, str) or kind not in RESEARCH_KINDS:
        raise ValueError("research kind is not transposable")
    relations = _relations(record.get("relations"), source["namespace"])

    if not isinstance(lens, str) or lens not in LENSES:
        raise ValueError("unknown Products lens")
    if not isinstance(routes, (list, tuple)):
        raise ValueError("routes must be a list of text")
    route_list = _texts(routes, "routes must be a list of text")
    rows = _predicts(predicts)

    content = record.get("content")
    words = content if isinstance(content, dict) else {}
    document = {
        "format": HYPOTHESIS_FORMAT,
        "source": {key: source[key] for key in PIN_KEYS},
        "kind": kind,
        "title": words.get("title"),
        "statement": words.get("statement"),
        "question": words.get("question"),
        "relations": relations,
        "lens": lens,
        "routes": route_list,
        "predicts": rows,
    }
    document["sha256"] = _digest(document)
    return document


def _hypothesis(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != DOCUMENT_KEYS:
        raise ValueError("compare requires a transposed hypothesis")
    if value["format"] != HYPOTHESIS_FORMAT:
        raise ValueError("compare requires a transposed hypothesis")
    if value["sha256"] != _digest(value):
        raise ValueError("hypothesis digest does not verify")
    source = value["source"]
    if not isinstance(source, dict) or set(source) != set(PIN_KEYS):
        raise ValueError("compare requires a transposed hypothesis")
    _predicts(value["predicts"])
    return value


def _check_resume_release_pin(report: Mapping[str, Any], build: Any) -> None:
    pins = report.get("pins")
    release = pins.get("release") if isinstance(pins, Mapping) else None
    if isinstance(build, Mapping):
        required = {key: build[key] for key in RESUME_RELEASE_KEYS if key in build}
        if required and (
            not isinstance(release, Mapping)
            or any(release.get(key) != expected for key, expected in required.items())
        ):
            raise ValueError("resume motif report release pin does not match observed build")
    elif isinstance(build, str) and build:
        if isinstance(release, Mapping) and "build_id" in release and release.get("build_id") != build:
            raise ValueError("resume motif report release pin does not match observed build")


class _Observations:
    __slots__ = ("build", "covered", "smells", "findings", "resume", "observed")

    def __init__(self, value: Any):
        if not isinstance(value, Mapping) or set(value) != OBSERVATION_KEYS:
            raise ValueError(
                "observations require build, covered_routes, smells, findings, resume and observed"
            )
        build = value["build"]
        copied = json.loads(canonical_bytes(build))
        if copied != build or type(copied) is not type(build):
            raise ValueError("observations build pin must be JSON")
        self.build = copied
        self.covered = frozenset(_texts(value["covered_routes"], "covered_routes must be text"))
        smells = _tuples(value["smells"], 3, "smells must be (code, route, detail) text rows")
        self.smells = frozenset((code, route) for code, route, _detail in smells)
        findings: dict[tuple[str, str], set[str]] = {}
        for verdict, code, route in _tuples(
            value["findings"], 3, "findings must be (verdict, code, route) text rows"
        ):
            if verdict not in FINDING_VERDICTS:
                raise ValueError("unknown finding verdict")
            findings.setdefault((code, route), set()).add(verdict)
        self.findings = findings
        reports = value["resume"]
        if isinstance(reports, (str, bytes, Mapping)) or not isinstance(reports, Collection):
            raise ValueError("resume must be a list of motif reports")
        resume: dict[str, set[str]] = {}
        for report in reports:
            if not isinstance(report, Mapping):
                raise ValueError("resume must be a list of motif reports")
            if report.get("format") != RESUME_REPORT_FORMAT or not isinstance(report.get("motif"), str):
                continue
            verdict = report.get("verdict")
            if not isinstance(verdict, str) or verdict not in RESUME_VERDICTS:
                raise ValueError("unknown resume motif verdict")
            _check_resume_release_pin(report, self.build)
            resume.setdefault(report["motif"], set()).add(verdict)
        self.resume = resume
        self.observed = frozenset(_tuples(value["observed"], 2, "observed must be (code, route) text rows"))


def _strongest(verdicts: Collection[str]) -> str:
    if DRIFT in verdicts:
        return DRIFT
    if INSUFFICIENT in verdicts:
        return INSUFFICIENT
    return HELD


def _row_verdict(row: Mapping[str, str], seen: _Observations) -> str:
    if row["route"] not in seen.covered:
        return INSUFFICIENT
    key = (row["code"], row["route"])
    source = row["source"]
    if source == "smell":
        return DRIFT if key in seen.smells else HELD
    if source == "finding":
        return _strongest(seen.findings.get(key, ()))
    if source == "resume":
        observed_verdicts = seen.resume.get(row["code"])
        if not observed_verdicts:
            return INSUFFICIENT
        mapped = {
            INSUFFICIENT if v == "UNKNOWN" else (HELD if v == row["expect"] else DRIFT)
            for v in observed_verdicts
        }
        return _strongest(mapped)
    return HELD if key in seen.observed else INSUFFICIENT


def compare_hypothesis(hypothesis: dict[str, Any], observations: Mapping[str, Any]) -> dict[str, Any]:
    """Check each prediction row against one build's observations; persist nothing."""
    document = _hypothesis(hypothesis)
    seen = _Observations(observations)
    rows = [{**row, "verdict": _row_verdict(row, seen)} for row in _predicts(document["predicts"])]
    return {
        "format": REPORT_FORMAT,
        "hypothesis_sha256": document["sha256"],
        "source": {key: document["source"][key] for key in PIN_KEYS},
        "build": seen.build,
        "rows": rows,
        "verdict": _strongest({row["verdict"] for row in rows}),
    }
