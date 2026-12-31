"""Compile a frozen Products surface oracle and assess common scores by context.

Inputs to build_goal are independently obtained, authenticated record pins. Their
exact JSON bytes are checked before use. The receiver supplies the inventory and
intent before exposure, and supplies the independently witnessed capture cells
after exposure. No inventory, terminal or answer key is inferred from a capture.

Wire documents (standalone or native record content):
* products-surface-inventory/1: edition, items (item, target, cells, facts,
  optionally recognition), terminals (id, facts), cells (cell IDs).
* products-surface-intent/1: edition, inventory_sha256, required, first,
  optional, goal, answer, unit, unit_budget, limits, cells.
* products-surface-cell/1: edition, inventory_sha256, cell, first_complete,
  inventory_complete, slots. Each slot has the normalized offer fields except
  witness is a receipt ID; painted and facts are additional typed evidence.
Facts and recognition are nonempty maps of exact scalar predicates (not
language rules). Facts can be omitted/null in observations, never in policy.
The receiver authenticates producer and receipt custody before calling this
module; a digest proves byte identity, not the truth of the observation.

build_goal returns (oracle, bindings). Feed oracle, bindings["offers"] and
bindings["complete"] (merge with other producer completeness flags) to the
common trial evaluator. Slot IDs are qualified by cell to preserve distinct
surface slots; omitted cells leave coverage incomplete, not zero. Use distinct
item IDs for obligations that must hold independently in different cells (for
example, separate viewport obligations); multiple cells on one item represent
alternative paths to that same obligation. The bound
terminal predicates are independent of response tokens and can be checked
with matches_terminal. Nothing here reads a store, executes or writes files.

The context overlay consumes the common score *without changing it*, including
its original replay checks and verdict. A typed surface-context-profile/1
identifies a version of a context-specific decision policy. Mandatory coverage
floors cannot be traded against path, time or load; additional floors may be
declared. Weighted utility is the signed, scaled, weighted mean of selected
objectives; Pareto comparison uses their individual directions, not that mean.
Compare scores only from matched cohort cells under the same frozen profile.
"""

from collections.abc import Mapping, Sequence, Set
from dataclasses import dataclass
from hashlib import sha256
import json
import math
import re
from typing import Any

INVENTORY_FORMAT = "products-surface-inventory/1"
INTENT_FORMAT = "products-surface-intent/1"
CELL_FORMAT = "products-surface-cell/1"
PROFILE_FORMAT = "surface-context-profile/1"

MAXIMIZE = frozenset({"discoverability", "recall", "precision", "min_hierarchy_contrast"})
MINIMIZE = frozenset({
    "steps_to_goal", "context_switches", "cognitive_load", "decision_latency_ms",
    "decision_turns", "time_to_understanding_ms", "interpretation_time_ms",
    "symbol_resolution_cost_ms", "token_processing_ms", "wait_ms", "token_cognitive_load",
    "symbol_lookup_depth", "resolution_hops", "distinct_symbols", "opaque_symbol_density",
    "word_or_token_peak", "units_per_area", "peak_glyphs", "peak_labels",
    "undefined_terms", "peak_legend_dependencies",
})
METRICS = MAXIMIZE | MINIMIZE
MANDATORY_FLOORS = frozenset({"discoverability", "recall", "precision"})
_SHA256 = re.compile(r"[0-9a-f]{64}")


class SurfaceOracleError(ValueError):
    """Invalid independent policy or incompatible evidence; never a score."""


def _require(condition: bool, reason: str) -> None:
    if not condition:
        raise SurfaceOracleError(reason)


def _fields(value: Any, required: Set[str], optional: Set[str] = frozenset()) -> Mapping:
    _require(isinstance(value, Mapping) and required <= value.keys() <= required | optional,
             "invalid document fields")
    return value


def _id(value: Any) -> str:
    _require(isinstance(value, str) and bool(value.strip()), "invalid identifier")
    return value


def _ids(value: Any, *, nonempty: bool = False) -> tuple[str, ...]:
    _require(isinstance(value, (tuple, list)), "invalid identifiers")
    result = tuple(_id(item) for item in value)
    _require(len(set(result)) == len(result) and (bool(result) or not nonempty),
             "empty or duplicate identifiers")
    return result


def _number(value: Any, *, positive: bool = False) -> float:
    _require(type(value) in (int, float) and 0 <= value and value <= 1.7976931348623157e308
             and (not positive or value > 0), "invalid metric number")
    return float(value)


def _flag(value: Any, *, nullable: bool = False) -> bool | None:
    _require(type(value) is bool or (nullable and value is None), "invalid evidence flag")
    return value


def _digest(value: Any) -> str:
    _require(isinstance(value, str) and bool(_SHA256.fullmatch(value)), "invalid SHA-256")
    return value


def _unique_json(pairs: list[tuple[str, Any]]) -> dict:
    result = {}
    for key, value in pairs:
        _require(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def _constant(value: str):
    raise SurfaceOracleError(f"nonfinite JSON number: {value}")


def _native_envelope_digest(body: bytes) -> str | None:
    try:
        doc = json.loads(body, object_pairs_hook=_unique_json, parse_constant=_constant)
    except (ValueError, UnicodeError, SurfaceOracleError):
        return None
    if not isinstance(doc, dict) or doc.get("format") != "g60-agent-system/0.1" or "content" not in doc:
        return None
    inner = {k: v for k, v in doc.items() if k != "sha256"}
    canonical = (json.dumps(inner, sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    sealed = sha256(canonical).hexdigest()
    return sealed if doc.get("sha256") == sealed else None


@dataclass(frozen=True, slots=True)
class RecordPin:
    """Exact bytes and the independently selected record occurrence."""

    namespace: str
    record_id: str
    revision: int
    sha256: str
    body: bytes

    def __post_init__(self) -> None:
        _id(self.namespace)
        _id(self.record_id)
        _require(type(self.revision) is int and self.revision > 0, "invalid revision")
        expected = _digest(self.sha256)
        _require(isinstance(self.body, bytes), "changed record bytes")
        # Read a sealed bytes subclass through its buffer before hashing or decoding.
        if type(self.body) is not bytes:
            object.__setattr__(self, "body", memoryview(self.body).tobytes())
        if sha256(self.body).hexdigest() != expected:
            _require(_native_envelope_digest(self.body) == expected, "changed record bytes")

    def reference(self) -> dict:
        return {"namespace": self.namespace, "record_id": self.record_id,
                "revision": self.revision, "sha256": self.sha256}

    def read(self, format_id: str) -> Mapping:
        try:
            doc = json.loads(self.body, object_pairs_hook=_unique_json, parse_constant=_constant)
        except (ValueError, UnicodeError) as exc:
            raise SurfaceOracleError("invalid record JSON") from exc
        _require(isinstance(doc, dict), "invalid record document")
        if doc.get("format") != format_id and "content" in doc:
            _require(doc.get("id") == self.record_id and doc.get("revision") == self.revision
                     and doc.get("active") is True, "wrong record occurrence")
            doc = doc["content"]
        _require(isinstance(doc, dict) and doc.get("format") == format_id, "unknown record format")
        return doc


@dataclass(frozen=True, slots=True)
class Limit:
    metric: str
    op: str
    value: float

    def __post_init__(self) -> None:
        _require(_id(self.metric) in METRICS and self.op in ("le", "ge"), "invalid limit")
        _number(self.value)

    @classmethod
    def read(cls, row: Mapping) -> "Limit":
        return cls(**_fields(row, {"metric", "op", "value"}))

    def wire(self) -> dict:
        return {"metric": self.metric, "op": self.op, "value": self.value}


def _limits(rows: Any) -> tuple[Limit, ...]:
    _require(isinstance(rows, (tuple, list)) and bool(rows), "missing limits")
    result = tuple(Limit.read(row) for row in rows)
    _require(len(set(result)) == len(result), "duplicate limits")
    return result


def _facts(value: Any, *, observed: bool = False) -> Mapping:
    _require(isinstance(value, Mapping) and (observed or bool(value)), "invalid facts")
    for key, fact in value.items():
        _id(key)
        _require(type(fact) in (str, bool, int) or
                 (type(fact) is float and math.isfinite(fact)) or (observed and fact is None),
                 "invalid scalar fact")
    return value


def _same_fact(got: object, want: object) -> bool:
    if isinstance(got, bool) or isinstance(want, bool):
        return type(got) is type(want) and got == want
    if isinstance(got, (int, float)) and isinstance(want, (int, float)):
        return got == want
    return type(got) is type(want) and got == want


def _match(expected: Mapping, observed: Mapping) -> bool | None:
    """Mismatch dominates missing evidence; numeric value equality while separating bool from int."""
    unknown = False
    for key, want in expected.items():
        got = observed.get(key)
        if got is None:
            unknown = True
        elif not _same_fact(got, want):
            return False
    return None if unknown else True


def _rows_by(rows: Any, key: str) -> dict:
    _require(isinstance(rows, list), "invalid rows")
    result = {}
    for row in rows:
        _require(isinstance(row, Mapping), "invalid row")
        name = _id(row.get(key))
        _require(name not in result, "duplicate " + key)
        result[name] = row
    return result


def _read_inventory(edition: RecordPin) -> tuple[Mapping, dict, dict]:
    doc = _fields(edition.read(INVENTORY_FORMAT), {"format", "edition", "items", "terminals", "cells"})
    _id(doc["edition"])
    _ids(doc["cells"], nonempty=True)
    items = _rows_by(doc["items"], "item")
    for row in items.values():
        _fields(row, {"item", "target", "cells", "facts"}, {"recognition"})
        _id(row["target"])
        _require(set(_ids(row["cells"], nonempty=True)) <= set(doc["cells"]), "unknown item cell")
        _facts(row["facts"])
        if "recognition" in row:
            _facts(row["recognition"])
    terminals = _rows_by(doc["terminals"], "id")
    for row in terminals.values():
        _fields(row, {"id", "facts"})
        _facts(row["facts"])
    return doc, items, terminals


def _check_edition(doc: Mapping, edition: RecordPin, edition_id: str) -> None:
    _require(doc["edition"] == edition_id and doc["inventory_sha256"] == edition.sha256,
             "unknown inventory edition")


def _scope(intent: Mapping, inventory: Mapping, items: Mapping, terminals: Mapping) -> tuple:
    required = _ids(intent["required"], nonempty=True)
    first = _ids(intent["first"], nonempty=True)
    optional = _ids(intent["optional"])
    _require(set(first) <= set(required), "first-set outside required")
    _require(not set(required) & set(optional) and set(required + optional) <= items.keys(),
             "unbound required or optional item")
    goal, answer = _id(intent["goal"]), _id(intent["answer"])
    _require(goal in terminals and answer in terminals, "unbound terminal")
    cells = _ids(intent["cells"], nonempty=True)
    _require(set(cells) <= set(inventory["cells"]), "unknown inventory cell")
    _require(all(set(items[item]["cells"]) & set(cells) for item in required + optional),
             "item outside intent cells")
    _require(intent["unit"] in ("words", "input_tokens"), "invalid unit")
    _number(intent["unit_budget"], positive=True)
    limits = _limits(intent["limits"])
    return required, first, optional, cells, limits


def _offer(row: Mapping, policy: Mapping | None, cell: str) -> tuple[dict | None, bool]:
    _fields(row, {"slot", "item", "first", "recognizable", "target", "edition_ok",
                  "reachable", "http", "witness", "painted", "facts"})
    for key in ("slot", "item", "witness"):
        _id(row[key])
    if row["target"] is not None:
        _id(row["target"])
    for key in ("first", "recognizable", "painted"):
        _flag(row[key])
    for key in ("edition_ok", "reachable"):
        _flag(row[key], nullable=True)
    http = row["http"]
    _require(http is None or type(http) is int and 100 <= http <= 599, "invalid HTTP status")
    facts = _facts(row["facts"], observed=True)
    if not row["painted"]:
        return None, True
    result = {k: v for k, v in row.items() if k not in ("painted", "facts")}
    if http is not None and http >= 400:
        result["reachable"] = False
    # Injective cell+slot encoding: the slot remains distinct across entry states.
    result["slot"] = json.dumps([cell, row["slot"]], ensure_ascii=False, separators=(",", ":"))
    result["witness"] = json.dumps([cell, row["witness"]], ensure_ascii=False, separators=(",", ":"))
    first_known = True
    if policy is not None:
        if cell not in policy["cells"]:
            result["recognizable"] = False
            result["reachable"] = False
            return result, True
        if "recognition" in policy:
            recognition = _match(policy["recognition"], facts)
            result["recognizable"] = row["recognizable"] and recognition is True
            first_known = not (row["first"] and row["recognizable"] and recognition is None)
        matched = _match(policy["facts"], facts)
        if matched is False:
            result["reachable"] = False
        elif matched is None and result["reachable"] is not False:
            # Do not turn a known wrong target or HTTP failure into an unknown.
            result["reachable"] = None
    return result, first_known


def _bind_cells(cells: Sequence[RecordPin], edition: RecordPin, edition_id: str,
                expected: tuple[str, ...], allowed: Mapping, intent: RecordPin) -> dict:
    observed = {}
    offers, slots = [], {}
    first_complete = inventory_complete = True
    for pin in cells:
        _require(pin.reference() not in (edition.reference(), intent.reference()),
                 "capture is not independent of policy")
        doc = _fields(pin.read(CELL_FORMAT), {"format", "edition", "inventory_sha256",
                                               "cell", "first_complete", "inventory_complete", "slots"})
        _check_edition(doc, edition, edition_id)
        cell = _id(doc["cell"])
        _require(cell in expected and cell not in observed, "unknown or duplicate cell")
        observed[cell] = pin.reference()
        first_complete = _flag(doc["first_complete"]) and first_complete
        inventory_complete = _flag(doc["inventory_complete"]) and inventory_complete
        for row in _rows_by(doc["slots"], "slot").values():
            item = _id(row.get("item"))
            offer, first_known = _offer(row, allowed.get(item), cell)
            first_complete = first_complete and first_known
            if offer is not None:
                offers.append(offer)
                slots[offer["slot"]] = {"cell": cell, "capture": pin.reference(),
                                        "witness": row["witness"], "item": item,
                                        "policy": edition.reference() if item in allowed else None}
    missing = [cell for cell in expected if cell not in observed]
    return {"cells": observed, "missing_cells": missing, "slots": slots, "offers": offers,
            "complete": {"first": first_complete and not missing,
                         "inventory": inventory_complete and not missing}}


def build_goal(edition: RecordPin, intent: RecordPin, cells: Sequence[RecordPin]) -> tuple[dict, dict]:
    """Return schema-compatible oracle and independent witness/coverage bindings.

    The allowed map is fixed by the required and explicitly permitted optional
    scope in intent, even when the associated slots are absent. Unexpected
    offers stay in the precision denominator. No capture can add an allowed
    item. Omitted expected cells return false completeness flags.
    """
    _require(isinstance(edition, RecordPin) and isinstance(intent, RecordPin)
             and isinstance(cells, Sequence) and all(isinstance(p, RecordPin) for p in cells),
             "expected pinned records")
    inventory, items, terminals = _read_inventory(edition)
    doc = _fields(intent.read(INTENT_FORMAT), {"format", "edition", "inventory_sha256",
                  "required", "first", "optional", "goal", "answer", "unit", "unit_budget",
                  "limits", "cells"})
    _check_edition(doc, edition, inventory["edition"])
    required, first, optional, expected, limits = _scope(doc, inventory, items, terminals)
    allowed = {item: items[item] for item in required + optional}
    oracle = {"required": list(required), "first": list(first),
              "allowed": {item: policy["target"] for item, policy in allowed.items()},
              "goal": doc["goal"], "answer": doc["answer"], "unit": doc["unit"],
              "unit_budget": doc["unit_budget"], "limits": [limit.wire() for limit in limits]}
    bindings = _bind_cells(cells, edition, inventory["edition"], expected, allowed, intent)
    bindings.update({
        "edition": inventory["edition"], "inventory": edition.reference(), "intent": intent.reference(),
        "items": allowed,
        "terminals": {"goal": terminals[doc["goal"]], "understanding": terminals[doc["answer"]]},
    })
    return oracle, bindings


def matches_terminal(bindings: Mapping, kind: str, facts: Mapping) -> bool | None:
    """Judge independently authenticated terminal/answer facts; None is unresolved."""
    _require(kind in ("goal", "understanding"), "invalid probe kind")
    return _match(bindings["terminals"][kind]["facts"], _facts(facts, observed=True))


@dataclass(frozen=True, slots=True)
class Objective:
    metric: str
    weight: float
    scale: float

    def __post_init__(self) -> None:
        _require(_id(self.metric) in METRICS, "unknown objective metric")
        _number(self.weight, positive=True)
        _number(self.scale, positive=True)

    @classmethod
    def read(cls, row: Mapping) -> "Objective":
        return cls(**_fields(row, {"metric", "weight", "scale"}))

    def coordinate(self, value: float) -> float:
        return (1 if self.metric in MAXIMIZE else -1) * value / self.scale


@dataclass(frozen=True, slots=True)
class ContextProfile:
    """Named, versioned policy; objectives are positive weights and explicit scales.

    All required first-look obligations, all required inventory items and all
    offered slots must be correct. In particular no broken 404 can be offset
    by reduced load or faster steps. Profiles can strengthen, not weaken, floors.
    """

    profile_id: str
    version: int
    hard_floors: tuple[Limit, ...]
    objectives: tuple[Objective, ...]
    format: str = PROFILE_FORMAT

    def __post_init__(self) -> None:
        _id(self.profile_id)
        _require(self.format == PROFILE_FORMAT and type(self.version) is int and self.version > 0,
                 "unknown context profile version")
        _require(isinstance(self.hard_floors, tuple) and all(isinstance(x, Limit) for x in self.hard_floors),
                 "invalid hard floors")
        _require(isinstance(self.objectives, tuple) and bool(self.objectives)
                 and all(isinstance(x, Objective) for x in self.objectives), "missing objectives")
        floors = {row.metric: row for row in self.hard_floors}
        _require(len(floors) == len(self.hard_floors), "duplicate hard floor")
        _require(MANDATORY_FLOORS <= floors.keys(), "missing mandatory coverage floor")
        for metric in MANDATORY_FLOORS:
            _require(floors[metric].op == "ge" and floors[metric].value == 1,
                     "coverage floors cannot be weakened")
        _require(all(row.op == ("ge" if row.metric in MAXIMIZE else "le") for row in self.hard_floors),
                 "reversed hard floor")
        _require(len({o.metric for o in self.objectives}) == len(self.objectives),
                 "duplicate objective")

    @classmethod
    def read(cls, doc: Mapping) -> "ContextProfile":
        _fields(doc, {"format", "profile_id", "version", "hard_floors", "objectives"})
        _require(isinstance(doc["objectives"], list), "invalid objectives")
        return cls(doc["profile_id"], doc["version"], _limits(doc["hard_floors"]),
                   tuple(Objective.read(row) for row in doc["objectives"]), doc["format"])

    def wire(self) -> dict:
        return {"format": self.format, "profile_id": self.profile_id, "version": self.version,
                "hard_floors": [x.wire() for x in self.hard_floors],
                "objectives": [{"metric": x.metric, "weight": x.weight, "scale": x.scale}
                               for x in self.objectives]}


def _metric(score: Mapping, key: str) -> float | None:
    metrics = score["metrics"]
    _require(key in metrics, "missing score metric")
    value = metrics[key]
    if value is None:
        return None
    value = _number(value)
    if key in MANDATORY_FLOORS or key == "opaque_symbol_density":
        _require(value <= 1, "invalid ratio")
    return value


def _validate_score(score: Any) -> None:
    _require(isinstance(score, Mapping), "invalid score")
    _require(isinstance(score.get("metrics"), Mapping), "missing score metrics")
    censor = score.get("censor")
    _require(isinstance(censor, Mapping), "missing score censor")
    for key in ("goal_event", "understanding_event"):
        _require(key in censor, f"missing censor.{key}")
        _flag(censor[key])
    for fk in ("goal_followup_ms", "understanding_followup_ms"):
        if fk in censor and censor[fk] is not None:
            _number(censor[fk])
    if "checks" in score:
        checks = score["checks"]
        _require(isinstance(checks, list) and all(isinstance(c, Mapping) for c in checks), "invalid score checks")


def _floor_check(score: Mapping, limit: Limit) -> dict:
    value = _metric(score, limit.metric)
    status = "unknown"
    if value is not None:
        passed = value >= limit.value if limit.op == "ge" else value <= limit.value
        status = "pass" if passed else "fail"
    else:
        if limit.op == "le":
            # Followup times are exact lower bounds even when no endpoint occurred.
            followup_key = {"decision_latency_ms": "goal_followup_ms",
                            "time_to_understanding_ms": "understanding_followup_ms"}.get(limit.metric)
            if followup_key is not None and followup_key in score["censor"] and score["censor"][followup_key] is not None:
                if _number(score["censor"][followup_key]) > limit.value:
                    status = "fail"
        # Reuse a matching failing reference check for any null metric (both ge and le).
        for check in score.get("checks", ()):
            if all(check.get(k) == v for k, v in limit.wire().items()) and check.get("status") == "fail":
                status = "fail"
    return {**limit.wire(), "status": status}


def _utility(profile: ContextProfile, coordinates: Mapping[str, float]) -> float:
    # Normalizing before accumulation avoids overflow in the weight sum.
    largest = max(o.weight for o in profile.objectives)
    weights = [o.weight / largest for o in profile.objectives]
    total = math.fsum(weights)
    value = math.fsum(w / total * coordinates[o.metric] for w, o in zip(weights, profile.objectives))
    _require(math.isfinite(value), "nonfinite utility")
    return value


def evaluate_context(score: Mapping, profile: ContextProfile) -> dict:
    """Annotate a reference score; unknown selected evidence or censoring holds."""
    _validate_score(score)
    _require(isinstance(profile, ContextProfile), "invalid profile")
    checks = [_floor_check(score, limit) for limit in profile.hard_floors]
    values = {o.metric: _metric(score, o.metric) for o in profile.objectives}
    missing = [metric for metric, value in values.items() if value is None]
    censor = score["censor"]
    flags = [_flag(censor[key]) for key in ("goal_event", "understanding_event")]
    observed = all(flags)
    status = ("fail" if any(c["status"] == "fail" for c in checks) else
              "unknown" if missing or not observed or any(c["status"] == "unknown" for c in checks)
              else "pass")
    coordinates = {o.metric: o.coordinate(values[o.metric]) for o in profile.objectives
                   if values[o.metric] is not None}
    _require(all(math.isfinite(v) for v in coordinates.values()), "nonfinite objective coordinate")
    return {"profile": profile.wire(), "hard_floors": checks, "status": status,
            "missing_objectives": missing, "censored": not observed, "coordinates": coordinates,
            "utility": _utility(profile, coordinates) if status == "pass" else None}


def compare_context(baseline: Mapping, candidate: Mapping, profile: ContextProfile) -> dict:
    """Compare on a single profile's feasible Pareto set, then report utility.

    Failed floors disqualify, missing evidence holds, and a utility preference
    among tradeoffs is explicitly not a dominance claim.
    """
    before, after = evaluate_context(baseline, profile), evaluate_context(candidate, profile)
    preferred = None
    if "unknown" in (before["status"], after["status"]):
        relation = "held"
    elif before["status"] == after["status"] == "fail":
        relation = "neither_feasible"
    elif before["status"] == "fail":
        relation, preferred = "candidate_only_feasible", "candidate"
    elif after["status"] == "fail":
        relation, preferred = "baseline_only_feasible", "baseline"
    else:
        # Compare raw directional values rather than rounded scalar utility.
        deltas = []
        for objective in profile.objectives:
            a, b = _metric(candidate, objective.metric), _metric(baseline, objective.metric)
            delta = (a > b) - (a < b)
            deltas.append(delta if objective.metric in MAXIMIZE else -delta)
        if all(d == 0 for d in deltas):
            relation, preferred = "equivalent", "tie"
        elif all(d >= 0 for d in deltas):
            relation, preferred = "candidate_dominates", "candidate"
        elif all(d <= 0 for d in deltas):
            relation, preferred = "baseline_dominates", "baseline"
        else:
            relation = "tradeoff"
            preferred = ("candidate" if after["utility"] > before["utility"] else
                         "baseline" if before["utility"] > after["utility"] else "tie")
    return {"baseline": before, "candidate": after, "relation": relation, "preferred": preferred}
