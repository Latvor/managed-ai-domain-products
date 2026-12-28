"""Read a bounded list of native editions through Products intake and compare scoped answers.

The host supplies read(cut, scope, pin) -> (actual KV version, original bytes) or None,
a namespace grant, and covers(cut, scope, pins) at the same source cut.
Coverage applies only to the declared list or completed query. A page is
never a comparison. No outcome here changes an owner record.
"""

from collections import Counter
from dataclasses import dataclass, replace
from typing import Callable

from managed_ai_information.core.storage import MAX_BYTES
from managed_ai_information.store.protocol.edition_pins import native_record
from managed_ai_information.store.protocol.graph_targets import relation_target

from bindings._common import digest, require
from bindings import intake
from bindings.intake import NATIVE_CUT

STATE_LINKS = {
    "settles": "settlement",
    "contradicts": "challenge",
    "corrects": "correction",
    "finds-mended": "reported-repair",
    "bears-on": "related-evidence",
    "reconciles": "reconciliation",
    "supersedes": "replacement",
}
END_FIELDS = ("closes_when", "close_when", "ends_when", "closure_condition",
              "closing_condition_met", "return_condition", "pass")
REOPEN_FIELDS = ("reopen_if", "reopen_when", "reopens_when")


@dataclass(frozen=True)
class _BoundRecords:
    read_record: Callable[[str, str, int], bytes | None]


class NativeReader:
    """Bind an authorized, cut-specific source to the supported Information verifier."""

    def __init__(self, read, *, allowed_namespaces, covers):
        require(isinstance(allowed_namespaces, (set, frozenset)) and allowed_namespaces
                and all(isinstance(s, str) and s.strip() for s in allowed_namespaces),
                "explicit namespace grant required")
        require(callable(read) and callable(covers), "verified native reader required")
        self.allowed = frozenset(allowed_namespaces)
        self.read = read
        self.covers = covers

    def bind(self, source):
        """Give intake one byte reader confined to this validated request."""
        request = intake.native_request(source)
        pins = request.pins
        index = {(p.namespace, p.key, p.version): p for p in pins}
        allowed, fetch = self.allowed, self.read

        def read_record(namespace, key, version):
            pin = index.get((namespace, key, version))
            if type(version) is not int or pin is None or namespace not in allowed:
                raise PermissionError
            item = fetch(request.cut, request.scope, pin)
            if item is None:
                return None
            actual, raw = item
            require(type(actual) is int and actual == pin.version, "native version moved")
            require(isinstance(raw, bytes) and len(raw) <= MAX_BYTES, "bounded native bytes required")
            native_record(raw)  # Verify the native envelope before releasing the original bytes.
            return raw

        try:
            covered = self.covers(request.cut, request.scope, pins) is True
        except OSError:
            covered = False
        return replace(request, covered=covered), _BoundRecords(read_record)


def observe(source, reader):
    """Bind coverage and verified reads to a single immutable set of editions."""
    request, ports = reader.bind(source)
    return intake.observe(request, ports)


def _identity(pin):
    return pin["namespace"], pin["id"]


def _cites(record, pin):
    ns, key = pin["namespace"], "records/" + pin["id"]
    ref = f"{ns}:{key}@{pin['kv_version']}"
    structured = dict(namespace=ns, key=key, version=pin["kv_version"],
                      sha256=pin["sha256"], revision=pin["revision"])
    return any(item == ref or (isinstance(item, dict) and digest(item) == digest(structured))
               for item in record["basis"])


def _edges(source, target):
    """Preserve the exact label and distinguish an unversioned target from a pinned one."""
    a, b = source["pin"], target["pin"]
    for edge in source.get("record", {}).get("relations", []):
        if not isinstance(edge, dict) or not isinstance(edge.get("target"), str):
            continue
        if relation_target(a["namespace"], edge["target"]) != _identity(b):
            continue
        label = edge.get("relation")
        if not isinstance(label, str) or not label:
            continue
        matches = "target_version" not in edge or (
            type(edge["target_version"]) is int and edge["target_version"] == b["kv_version"]
        )
        yield dict(source=a, target=b, assertion=edge, meaning=STATE_LINKS.get(label, "unmapped"),
                   target_status=target.get("unavailable", "read"), matches_version=matches,
                   explicit_version="target_version" in edge,
                   cited_edition=_cites(source["record"], b))


def _summary(record):
    def fields(names):
        return {k: record[k] for k in names if k in record}

    def stated(names):
        return {k: v for k, v in fields(names).items() if v and
                (not isinstance(v, str) or v.strip())}

    return dict(stated=fields(("id", "owner", "state", "status", "closed_by", "closed_on")),
                end=stated(END_FIELDS), reopening=stated(REOPEN_FIELDS))


def _result(row, subject, other, path):
    """A field match must also have a specific directed link. Never infer closure from success."""
    a, b = subject["pin"], other["pin"]
    record = other.get("record")
    if not record or not path or not isinstance(path[-1], str):
        return None
    if path[-1].partition(", ")[0] != row["id"]:
        return None
    links = [e for e in _edges(other, subject)
             if e["matches_version"] and e["meaning"] == "related-evidence"]
    if not links:
        return None
    try:
        value = field(record["content"], path)
    except (KeyError, IndexError, TypeError):
        return None
    cited = _cites(subject["record"], b)
    closed_by = row.get("closed_by")
    names_result = (isinstance(closed_by, str)
                    and relation_target(a["namespace"], closed_by) == _identity(b))
    if value is None:
        return None
    if b["kv_version"] > a["kv_version"]:
        timing = "subsequent"
    elif names_result and cited:
        timing = "incorporated"
    else:
        timing = "unresolved"
    return dict(pin=b, kind=record["kind"], path=path, evidence=value, timing=timing,
                named_by_row=names_result, cited=cited, links=links)


def inspect_records(source, reader, *, result_paths=()):
    """Return source statements, explicit gaps, links and row evidence without adjudication.

    The first pin is the subject. result_paths supplies (row id, field path)
    pairs selected by the owner. A result key names its row, optionally followed
    by a comma and a variant. An empty list makes no claim of absence.
    """
    require(source.get("format") == NATIVE_CUT, "native source required")
    observation = observe(source, reader)
    payload = observation.unpack()
    require(payload["rows"], "inspect requires a subject")
    subject, *others = payload["rows"]
    sources = [subject, *others]
    report = dict(observation=observation.to_dict(), covered=payload["covered"], records=sources,
                  links=[edge for x in sources for y in sources if x is not y
                         for edge in _edges(x, y)], rows=[])
    if "record" not in subject:
        return report
    content = subject["record"]["content"]
    report["subject"] = _summary(content)
    rows = content.get("rows")
    paths = list(result_paths)
    if isinstance(rows, list):
        counts = Counter(r["id"] for r in rows if isinstance(r, dict)
                         and isinstance(r.get("id"), str))
        for index, row in enumerate(rows):
            if not isinstance(row, dict):
                continue
            ident = row.get("id")
            unique = isinstance(ident, str) and ident and counts[ident] == 1
            selected = [p for key, p in paths if unique and key == ident]
            results = [item for p in selected for other in others
                       if (item := _result(row, subject, other, p)) is not None]
            report["rows"].append(dict(index=index, **_summary(row), results=results,
                                       unique_id=bool(unique)))
    return report


def field(document, path):
    """A path is a nonempty tuple of object keys and zero-based array indices."""
    if not isinstance(path, tuple) or not path:
        raise KeyError(path)
    for part in path:
        if not ((isinstance(document, dict) and isinstance(part, str))
                or (isinstance(document, list) and type(part) is int and part >= 0)):
            raise KeyError(part)
        document = document[part]
    return document


@dataclass(frozen=True)
class Reading:
    """An owner rule extracts a comparable value and identifies the fields supporting it."""

    value: object
    paths: tuple


@dataclass(frozen=True)
class Rule:
    """A trusted rule gives mutually exclusive answers in one canonical representation.

    Return None when scope or meaning is uncertain. A resolution reading must
    give a nonempty mapping that explains how both answers can be retained.
    """

    question: str
    condition: str
    edition: str
    answer: Callable
    resolution: Callable | None = None


def _read(project, row, *args):
    if not project or "record" not in row:
        return None
    content = row["record"]["content"]
    try:
        reading = project(content, *args)
        if not isinstance(reading, Reading) or reading.value is None or not reading.paths:
            return None
        if isinstance(reading.value, (str, list, dict)) and not reading.value:
            return None
        digest(reading.value)
        evidence = []
        for path in reading.paths:
            value = field(content, path)
            if value is None or (isinstance(value, str) and not value.strip()):
                return None
            evidence.append({"path": path, "sha256": digest(value)})
    except (KeyError, IndexError, TypeError, ValueError, ArithmeticError):
        return None
    return dict(pin=row["pin"], kind=row["record"]["kind"], value=reading.value,
                evidence=evidence)


def _applicable(resolution, sides):
    if "record" not in resolution:
        return False
    return all(
        resolution["pin"]["kv_version"] >= side["pin"]["kv_version"]
        and _identity(resolution["pin"]) != _identity(side["pin"])
        and any(edge["meaning"] == "reconciliation" and edge["matches_version"]
                and edge["cited_edition"] for edge in _edges(resolution, side))
        for side in sides
    )


def compare_answers(source, reader, *, question, condition, rule=None, resolution=False,
                    support=0, current=None):
    """Read two answers, optional supporting records, then an optional reconciliation.

    A trusted rule interprets each answer independently. It cannot supply a verdict.
    The caller supplies a cut-bound current(cut, pin) check for a resolution.
    Failure to verify a resolution never erases a demonstrated conflict.
    """
    require(source.get("format") == NATIVE_CUT, "native source required")
    observation = observe(source, reader)
    payload = observation.unpack()
    rows = payload["rows"]
    sides = rows[:2]
    report = dict(question=question, condition=condition, observation=observation.to_dict(),
                  pins=[row["pin"] for row in sides], verdict="insufficient-evidence",
                  reason="no applicable comparison")
    if (not isinstance(rule, Rule) or not all(isinstance(item, str) and item.strip()
                                              for item in (question, condition, rule.edition))
            or (question, condition) != (rule.question, rule.condition)
            or type(support) is not int or support < 0 or type(resolution) is not bool
            or len(rows) != 2 + support + int(resolution) or not payload["covered"]
            or len({_identity(row["pin"]) for row in rows}) != len(rows)
            or any("record" not in row for row in rows[:2 + support])):
        return report
    extra = rows[2:2 + support]
    answers = [_read(rule.answer, side, extra) for side in sides]
    report.update(rule=rule.edition, answers=answers, support=[x["pin"] for x in extra])
    if any(answer is None for answer in answers):
        report["reason"] = "uninterpreted answer"
        return report
    left, right = (answer["value"] for answer in answers)
    if digest(left) == digest(right):
        report.update(verdict="held", reason="agreement", conflict=False)
        return report
    report.update(verdict="drift", reason="opposing answers", conflict=True)
    if resolution:
        third = rows[-1]
        report["proposed_resolution"] = third["pin"]
        try:
            eligible = (_applicable(third, sides) and current is not None
                        and current(payload["cut"], dict(third["pin"])) is True)
        except OSError:
            eligible = False
        if eligible:
            proof = _read(rule.resolution, third, tuple(sorted((left, right), key=digest)))
            if proof and isinstance(proof["value"], dict) and proof["value"]:
                report.update(verdict="held", reason="reconciled", resolution=proof)
    return report
