"""Products duty accounting. Only the authenticated receiver computes standing."""

import re
from collections import Counter
from copy import deepcopy

from managed_ai_domain_sdk.incidence import digest, encode, occurrence
from managed_ai_domain_sdk.types import require, strict_json_loads

from products_incidence import extent

WITNESS = "products-claim-health-v2"
DUTIES = tuple(f"b3-P{i}-{d}" for i in range(1, 5) for d in "BCJVT") + (
    "b3-portal-return", "b3-incidence-parity", "b3-currency",
)
STRUCTURE = "b3_structure"
FIELDS = {"non_applicability_pin", "non_applicability_pin_digest", "certificate_verified"}


def declaration(default, *, isolation=None):
    """Only a live independent exclusivity verifier may select a different reader."""
    from managed_ai_domain_sdk.pack_signals import validate_signals

    validate_signals(default)
    doc = strict_json_loads(default, label="Products signals")
    rows = doc["content"]["signals"]
    require([s["id"] for s in rows[-25:]] == [*DUTIES, STRUCTURE, "b3_use"],
            "incomplete Products gates")
    isolated = isolation is not None and isolation(doc["content"]["witness"]) is True
    for row in rows[-25:-1]:
        path = "/content/b3/signals/" + row["id"] + "/"

        def at(field, test):
            return {"at": dict(path=path + field, evaluator=test)}

        gate = {"all": [{"equals": "PASS"}, at("non_applicability_pin", {"exists": False}),
                        at("non_applicability_pin_digest", {"exists": False})]}
        require(row["path"] == path+"status" and encode(row["evaluator"]) == encode(gate),
                "not the default declaration")
        if isolated and row["id"] != STRUCTURE:
            exclusion = {"all": [{"equals": "NOT_APPLICABLE"},
                                 at("non_applicability_pin", {"len_eq": 2}),
                                 at("non_applicability_pin_digest", {"len_eq": 64}),
                                 at("certificate_verified", {"equals": True})]}
            row["evaluator"] = {"any": [gate, exclusion]}
    require(rows[-1] == dict(id="b3_use", path="/content/b3/use_status",
                             evaluator={"equals": "PASS"}), "missing use gate")
    validate_signals(encode(doc))
    return doc


def certificate(raw, binding, resolve, publication, verify):
    """Reopen the original extent before the independent applicability decision."""
    require(set(raw) == FIELDS - {"certificate_verified"}, "untrusted exclusion fields")
    pin = raw["non_applicability_pin"]
    require(type(pin) is dict and pin.keys() == {"O", "locator"}
            and type(pin["O"]) is list and len(pin["O"]) == 6
            and digest(pin) == raw["non_applicability_pin_digest"], "invalid exclusion")
    ns, ident = pin["O"][:2]
    entry = resolve(ns, "records/" + ident)
    require(encode(occurrence(entry, publication)) == encode(pin["O"]), "stale certificate")
    proof = extent(publication.native_record(entry.value), pin["locator"])
    require(verify(binding, pin, proof) is True, "unverified applicability")
    return dict(raw, certificate_verified=True)


def _checked(raw, binding, certify):
    try:
        if not isinstance(raw, dict) or raw.keys() != FIELDS - {"certificate_verified"}:
            return None
        pin = raw["non_applicability_pin"]
        if not isinstance(pin, dict) or pin.keys() != {"O", "locator"}:
            return None
        owner = pin["O"]
        if (type(owner) is not list or len(owner) != 6 or not all(
                isinstance(t, str) and t.strip() for t in owner[:2])
                or not all(type(t) is int and t > 0 for t in owner[2:4])
                or not all(re.fullmatch("[a-f0-9]{64}", t) for t in owner[4:])
                or not re.fullmatch("/content(/.*)?", pin["locator"])
                or raw["non_applicability_pin_digest"] != digest(pin)):
            return None
        result = certify(raw, binding)
        if (type(result) is dict and result.get("certificate_verified") is True
                and result.keys() == FIELDS and encode(result) == encode(dict(raw, certificate_verified=True))):
            return result
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def decide(q, duty, facts, *, certify):
    """Compare complete occurrence preimages from the trusted receiver, preserving repeats."""
    expected, actual = (Counter(digest([q, duty, *item]) for item in facts[k])
                        for k in ("expected", "actual"))
    gaps, adverse = facts["gaps"], facts["adverse"]
    due, closed = facts["due"], facts["closed"] is True
    row = dict(status="HOLD", required=dict(expected), verified=dict(expected & actual),
               missing=dict(expected-actual), extra=dict(actual-expected),
               conflicts=adverse, unresolved=gaps, evidence=facts)
    well_formed = (all(type(facts[k]) is list for k in ("expected", "actual", "gaps", "adverse"))
                   and all(isinstance(v, list) and len(v) == 7 and type(v[2]) is int and v[2] >= 0
                           for v in facts["expected"] + facts["actual"]))
    if adverse or facts.get("certificate_conflict") is True or (closed and due is True and expected != actual):
        row["status"] = "FAIL"
    elif well_formed and closed and not gaps and not FIELDS.intersection(facts):
        if (due is True and "exclusion" not in facts and expected == actual
                and (expected or facts.get("zero_proof") is True)):
            row["status"] = "PASS"
        elif due is False and not expected and not actual and duty[0] != STRUCTURE:
            proof = _checked(facts.get("exclusion"), [q, duty], certify)
            if proof:
                row.update(proof, status="NOT_APPLICABLE")
    return row


def fold(q, signal, roster, facts, *, certify, aggregate=None):
    """An excluded child never supplies positive evidence for a signal."""
    children = {digest([q, [signal, key]]): decide(q, [signal, key], data, certify=certify)
                for key, data in facts.items()}
    states = [r["status"] for r in children.values()]
    row = dict(status="HOLD", duties=children, reason="unresolved duties",
               controls=list(roster), observed_targets=list(facts), wake="recheck owner and receiver")
    for field in ("required", "verified", "missing", "extra"):
        row[field] = dict(sum((Counter(r[field]) for r in children.values()), Counter()))
    for field in ("conflicts", "unresolved"):
        row[field] = [x for r in children.values() for x in r[field]]
    if "FAIL" in states:
        row.update(status="FAIL", reason="adverse evidence")
    elif (roster and len(roster) == len(set(roster)) and set(roster) == facts.keys()
          and "HOLD" not in states):
        if "PASS" in states and aggregate is None:
            row.update(status="PASS", reason="applicable duties verified")
        elif "PASS" not in states and signal != STRUCTURE:
            ordered = [[key, children[digest([q, [signal, key]])]["non_applicability_pin_digest"]]
                       for key in roster]
            proof = _checked(aggregate, [q, signal, ordered], certify)
            if proof:
                row.update(proof, status="NOT_APPLICABLE", reason="certified aggregate")
    return row


def pending(cut, *, indexes=None):
    return dict(cut=cut, obligations={}, indexes=dict(indexes) if indexes else {},
                reviews=[], attempts=[], use_status="HOLD",
                signals={k: dict(status="HOLD", reason="awaiting authenticated inventory",
                                 duties={}, required={}, verified={}, missing={}, extra={},
                                 conflicts=[], unresolved=["roster"], controls=[], observed_targets=[],
                                 wake="receiver evidence") for k in (*DUTIES, STRUCTURE)})


def evaluate(inputs, *, authenticate, certify, isolation=None):
    """Recompute from sealed inputs, never merge statuses supplied by a witness."""
    data = deepcopy(inputs)
    result = pending(data["cut"])
    if authenticate(data) is not True:
        return result
    for key in ("obligations", "indexes", "reviews", "attempts"):
        result[key] = data[key]
    q, obligations, actual = data["cut"]["q"], data["obligations"], data["actual"]
    signals = result["signals"]
    aggregates = data.get("aggregates", {})
    complete = (bool(q) and obligations.keys() == actual.keys() == signals.keys()
                and aggregates.keys() <= set(DUTIES) and data.get("original_safeguards") is True)
    for name in signals:
        signals[name] = fold(q, name, obligations.get(name, []), actual.get(name, {}),
                             certify=certify, aggregate=aggregates.get(name))
    states = {r["status"] for r in signals.values()}
    excluded = any(child["status"] == "NOT_APPLICABLE"
                   for r in signals.values() for child in r["duties"].values())
    if not complete and signals[STRUCTURE]["status"] != "FAIL":
        signals[STRUCTURE].update(status="HOLD", reason="incomplete roster or safeguards")
    if "FAIL" in states:
        result["use_status"] = "FAIL"
    elif (complete and "HOLD" not in states and signals[STRUCTURE]["status"] == "PASS"
          and any(signals[k]["status"] == "PASS" and signals[k]["verified"] for k in DUTIES)
          and (not excluded or (isolation and isolation(WITNESS) is True))):
        result["use_status"] = "PASS"
    return result


def readback(raw, inputs, *, recipient, **verifiers):
    """A receipt must bind the same recomputed wire and receiver at reliance."""
    fresh = evaluate(inputs, **verifiers)
    received = strict_json_loads(raw, label="Products B3")
    require(encode(fresh) == encode(received) and recipient(fresh["cut"], digest(fresh)) is True,
            "unverified receiver return")
    return fresh["use_status"]


def contract_material(entries, publication, root):
    """Bind the authorised three-head selection to one portable source candidate.

    The host authenticates the three required editions and the resulting release
    digest. This comparison cannot activate an incompatible structural reader.
    """
    import json
    from managed_ai_domain_sdk.incidence import EDITION
    from managed_ai_domain_sdk.types import sha256_bytes

    editions = [occurrence(entry, publication) for entry in entries]
    v1, amendment, process = [publication.native_record(entry.value) for entry in entries]
    require(len(process["basis"]) == 2 and all(
        pin["locator"] == "/content" and encode([pin[k] for k in EDITION]) == encode(owner)
        for pin, owner in zip(process["basis"], editions[:2], strict=True)), "wrong process bases")
    base, update, final = (row["content"] for row in (v1, amendment, process))
    parent = update["extends"]
    require(encode([parent["namespace"], parent["key"].removeprefix("records/"),
                    *[parent[k] for k in EDITION[2:]]]) == encode(editions[0]), "wrong base")
    closure = update["closure_2"]
    require(final["domain"] == update["domain"] == "products" and closure["mode"] == "PASS_ONLY"
            and tuple(closure["duty_signal_ids"]) == DUTIES, "different domain or duties")

    def read(name):
        return strict_json_loads((root / name).read_bytes(), label=name)

    domain = read("domain.json")
    for member in ("binding", "catalogue"):
        ref = domain[member]
        require(sha256_bytes((root / ref["path"]).read_bytes()) == ref["sha256"], "release drift")
    require(encode(read("bindings/binding.json")) == encode(final["successor"]["binding"]),
            "incompatible binding")
    standalone = read("schemas/products-assertion.json")
    require(encode(standalone) == encode(update["domain_json_schemas"]["products-assertion"]),
            "assertion schema mismatch")
    embedded = domain["schemas"]["products-assertion"]
    exact = encode(embedded) == encode(standalone)
    if not exact:
        compatible = deepcopy(standalone)
        del compatible["$defs"]["assertion"]["properties"]["provenance_occurrences"]["uniqueItems"]
        require(encode(compatible) == encode(embedded), "unrecognized reader")
    expected = deepcopy(base["b3"]["successor_declaration"])
    rows = expected["content"]["signals"]
    for i, row in enumerate(rows):
        if row["id"] in DUTIES:
            rows[i] = json.loads(json.dumps(closure["default_row"]).replace("<S>", row["id"]))
    rows.extend(closure["always_append"])
    raw = (root / "signals/graph-flow-signals.json").read_bytes()
    require(encode(declaration(raw)) == encode(expected), "incompatible default profile")
    sources = ["domain.json", "catalogue.json", "bindings/binding.json",
               "signals/products_health.py", "signals/graph-flow-signals.json",
               "products_incidence.py", "products_b3.py", "products_occurrences.py",
               "schemas/products-assertion.json", "products_workflow_validation.py"]
    sources.extend(path.relative_to(root).as_posix() for pattern in
                   ("bindings/*.py", "bindings/conformance/*.py", "bindings/conformance/fixtures/*.json")
                   for path in root.glob(pattern))
    return dict(contracts=editions, exact_schema=exact, activation="HOLD",
                sources={p: sha256_bytes((root / p).read_bytes()) for p in sorted(sources)})
