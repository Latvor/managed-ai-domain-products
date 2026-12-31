"""Measure Products duties, launch steps and the conditions declared by operational studies."""

from collections import Counter
import re

from managed_ai_domain_sdk.types import canonical_json_bytes
from managed_ai_information.store.protocol.graph_targets import relation_target

from bindings._common import require

PRODUCTS = "oulipoly-products"
UX = "oulipoly-products-ux"
UX_WITNESS = "products-ux-health-witness"
LATVOR = "latvor-product"
RESEARCH = "oulipoly-research-studies"

INDEX = "index-oulipoly-products-open-duties"
TABLE = "open-duties-01-obligations-gaps-letters"
HANDOFFS = (
    "obligation-business-demand-intake-20261225",
    "obligation-demonstration-to-communication-20261225",
    "obligation-dp3-development-and-semantic-return-20261225",
)
LAUNCH = "index-latvor-launch-order"
DUTY = "obligation-latvor-limit-stop-and-way-back-owner-return-20261225"
OBSERVATION = "observation-latvor-ing-2501-rows-behind-the-two-lists-on-todays-mains-20261227"
WAVES = {
    "Wave-276A": ("study-wave276a-tertiary-signals-vs-prose-judge-busywork-20261222",
                  "challenge-wave276a-tertiary-signals-vs-prose-judge-busywork-20261222"),
    "Wave-297A": ("study-wave297a-signals-and-duties-composition-20261222",
                  "challenge-wave297a-signals-and-duties-2135773-20261222"),
}
AGENCY = "wave392a-unfamiliar-reader-clarity-agency-benefit-20261224"
AGENCY_STUDY, AGENCY_CHALLENGE = "study-" + AGENCY, "challenge-" + AGENCY
SOURCES = {
    PRODUCTS: {INDEX: "open-duties-index", TABLE: "open-duties-table",
               **dict.fromkeys(HANDOFFS, "obligation")},
    LATVOR: {LAUNCH: "operational-readiness-index", DUTY: "obligation", OBSERVATION: "observation"},
    RESEARCH: {ident: kind for pair in (*WAVES.values(), (AGENCY_STUDY, AGENCY_CHALLENGE))
               for ident, kind in zip(pair, ("study", "challenge"), strict=True)},
}


def _targets(head, relation):
    return {r["target"] for r in head["relations"] if r.get("relation") == relation}


def _index(rows, field):
    result = {row[field]: row for row in rows}
    require(result and len(result) == len(rows) and all(result), f"missing or duplicate {field}")
    return result


def products_duties(heads, versions):
    """Read the three standing handoffs back from their owners, independently of the table."""
    index, table = heads[INDEX], heads[TABLE]
    parts = _index(index["content"]["tables"], "record")
    data = table["content"]
    rows = _index(data["rows"], "id")
    linked = (parts.keys() == _targets(index, "has-part")
              and INDEX in _targets(table, "part-of")
              and parts[TABLE]["rows"] == data["how_many"] == len(rows)
              and rows.keys() == _targets(table, "says-where-it-stands"))
    drift = []
    for ident in HANDOFFS:
        source = heads[ident]["content"]
        row = rows.get(ident, {})
        if not (row.get("number") == versions[ident] and row.get("kind") == "obligation"
                and row.get("asks") == source["title"] and row.get("owner") == source["owner"]
                and row.get("own_state") == "status=" + source["status"]
                and row.get("state") == "open" and source["status"] == "standing"
                and all(source.get(k) for k in ("trigger_and_action", "distinguishing_evidence",
                                                "return_condition", "owner", "title"))):
            drift.append(ident)
    return dict(index=INDEX, tables=len(parts), table=TABLE, rows=len(rows), linked=linked,
                handoffs=list(HANDOFFS), drift=drift)


def launch_order(head):
    """Recount disjoint steps and follow the launch order's link to the recorded run."""
    data = head["content"]
    steps, built, done = data["steps"], data["built_and_to_be_checked"], data["finished"]
    rows = _index(steps + built + done, "id")
    counts = Counter(row["kind"] for row in steps)
    counts.update({"all": len(rows), "left": len(steps),
                   "built, a check is left": len(built), "finished": len(done)})
    carriers = {row["carried_by"] for row in rows.values()}
    targets = _targets(head, "tracks-open-obligation") | _targets(head, "waits-on")
    return dict(index=LAUNCH, steps=dict(counts), counts_match=dict(counts) == data["counts"]["steps"],
                carriers=sorted(carriers), unlinked=sorted(carriers - targets),
                observation_linked=OBSERVATION in _targets(head, "evidenced-by"), limits=data["limits"])


def carrier_keys(order):
    """Follow only local and Products references in the launch order."""
    keys = []
    for name in order["carriers"]:
        target = relation_target(LATVOR, name)
        require(target and target[0] in (LATVOR, PRODUCTS), "unexpected launch duty source")
        keys.append((target[0], "records/" + target[1]))
    return keys


def _study_check(measured, signal):
    """Replay the study predicates. Missing inputs and unfamiliar operators stay unknown."""
    pending = [(signal["path"], signal["evaluator"])]
    verdict = True
    while pending:
        path, expr = pending.pop()
        (op, expected), = expr.items()
        if op == "at":
            pending.append((expected["path"], expected["evaluator"]))
        elif op == "all" and expected:
            pending.extend((path, child) for child in expected)
        else:
            result = _operand(measured, path, op, expected)
            if result is False:
                return False
            if result is None:
                verdict = None
    return verdict


def _operand(measured, path, op, expected):
    """Only a path under the declared measurement can supply a condition."""
    if not path.startswith("/content/measured/"):
        return None
    value = measured
    for part in path.removeprefix("/content/measured/").split("/"):
        key = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(value, dict) or key not in value:
            return None
        value = value[key]
    if op == "equals":
        # JSON booleans and numbers are distinct, even inside arrays and objects.
        return canonical_json_bytes(value) == canonical_json_bytes(expected)
    if type(value) is int and 0 <= value < 2**64:
        if op == "uint_at_least":
            return value >= expected
        if op == "uint_at_most":
            return value <= expected
    return None


def study_health(namespace, declaration, witness):
    """Measure the selected edition without turning the presence of a witness into a pass."""
    measured = witness["measured"]
    require(declaration.get("namespace_prefix", "") == ""
            and all(declaration[key] == "/content/measured/" + key
                    for key in ("namespace", "reference", "base"))
            and measured["namespace"] == namespace
            and declaration["target"] == measured["reference"] == "current"
            and isinstance(measured["base"], str) and re.fullmatch("[0-9a-f]{64}", measured["base"]),
            f"wrong study scope for {namespace}")
    results = {s["id"]: _study_check(measured, s) for s in declaration["signals"]}
    require(results and len(results) == len(declaration["signals"]), "empty or duplicate conditions")
    failed = sorted(k for k, v in results.items() if v is False)
    unknown = sorted(k for k, v in results.items() if v is None)
    # Studies report failures as mappings, names, pairs or rows of explanations.
    # An explicit refusal survives even if all the replayed predicates pass.
    adverse = (witness.get("verdict", "met") != "met"
               or any(witness[k] not in ([], {}) for k in ("not_met", "unmet") if k in witness))
    verdict = "not met" if failed or adverse else "unknown" if unknown else "met"
    return dict(base=measured["base"], reference=measured["reference"], verdict=verdict,
                conditions=len(results), met=sum(v is True for v in results.values()),
                unmet=failed, unmeasured=unknown, owner_adverse=adverse)


def study_summary(names, reports):
    """Distinguish complete coverage of the directory from satisfaction of the conditions."""
    require(names and len(names) == len(reports) and set(names) == reports.keys(),
            "incomplete study inventory")
    red = sorted(ns for ns, row in reports.items() if row["verdict"] == "not met")
    unknown = sorted(ns for ns, row in reports.items() if row["verdict"] == "unknown")
    return dict(discovered=len(names), covered=len(reports), red=red, unknown=unknown,
                verdict="not met" if red else "unknown" if unknown else "met",
                conditions=sum(row["conditions"] for row in reports.values()),
                met=sum(row["met"] for row in reports.values()),
                unmet=sum(len(row["unmet"]) for row in reports.values()),
                unmeasured=sum(len(row["unmeasured"]) for row in reports.values()))


def agency_basis(heads, versions):
    """This Challenge names the study occurrence in target_record and its challenges edge."""
    study = heads[AGENCY_STUDY]["content"]
    review = heads[AGENCY_CHALLENGE]
    reply = review["content"]
    target = f"{AGENCY_STUDY}@{versions[AGENCY_STUDY]}"
    limits = study["receiving_use"]["Remaining uncertainty"]
    require(study["wave"] == reply["wave"] == "Wave-392A" and study["disposition"]
            and reply["target_record"] == target and reply["verbatim_challenge"]
            and _targets(review, "challenges") == {AGENCY_STUDY}
            and reply["verdict_summary"] and limits, "missing or stale Wave-392A challenge")
    return dict(study=f"{RESEARCH}:records/{target}",
                challenge=f"{RESEARCH}:records/{AGENCY_CHALLENGE}@{versions[AGENCY_CHALLENGE]}",
                standing=study["disposition"], limits=[limits], challenge_verdict=reply["verdict_summary"])


def research_basis(heads, versions):
    result = {}
    for wave, (study, challenge) in WAVES.items():
        source, review = heads[study]["content"], heads[challenge]
        pin = f"{RESEARCH}:records/{study}@{versions[study]}"
        require(source["wave"] == wave and source["limits"] and source["disposition"]
                and review["content"]["wave"].removeprefix("Wave-") == wave.removeprefix("Wave-")
                and review["content"]["verbatim_return"] and pin in review["basis"],
                f"missing or stale study challenge for {wave}")
        result[wave] = dict(study=pin, challenge=f"{RESEARCH}:records/{challenge}@{versions[challenge]}",
                            standing=source["disposition"], limits=source["limits"])
    return result


def tertiary_signals(duty, observation):
    """Keep the run's three outcomes separate from the duty owner's closure decisions."""
    source = observation["content"]
    require(DUTY in _targets(observation, "measures") and OBSERVATION in _targets(duty, "measured-by"),
            "disconnected duty and observation")
    matches = [r for r in source["rows"] if r["duty"] == DUTY]
    require(len(matches) == 1 and source["limits"], "missing, ambiguous or unqualified observation")
    run = matches[0]
    require(run["program"] and run["on"] and duty["content"]["claim_boundary"],
            "missing observation scope")
    outcomes = {}
    for field, state in (("holds", "met"), ("fails", "not met"), ("no_program", "not known")):
        checks = run.get(field, [])
        require(isinstance(checks, list), "invalid observation group")
        for check in checks:
            require(check not in outcomes, "conflicting observation")
            outcomes[check] = state
    rows = _index(duty["content"]["rows"], "id")
    require(outcomes.keys() == rows.keys(), "incomplete duty coverage")
    drift = []
    for check, state in outcomes.items():
        row = rows[check]
        last = row["last_run"]
        if state == "not known":
            consistent = (not last.get("record") and row["state"] == "open"
                          and last["result"].startswith("Never run"))
        else:
            expected = ("Holds", "closed") if state == "met" else ("Fails", "open")
            editions = re.findall(r"([\w-]+)@([0-9a-f]{8,40})", last.get("on", ""))
            consistent = (last.get("record") == OBSERVATION and editions
                          and all(f"{repo} {commit[:8]}" in run["on"] for repo, commit in editions)
                          and (last["result"], row["state"]) == expected)
        if not consistent or not all(row.get(k) for k in ("by", "do", "pass", "fails_if")):
            drift.append(check)
    return {
        "Wave-276A": dict(observation=OBSERVATION, program=run["program"], on=run["on"],
                          measured=sum(v != "not known" for v in outcomes.values()),
                          outcomes=outcomes, limits=source["limits"]),
        "Wave-297A": dict(duty=DUTY, covered=len(rows), drift=sorted(drift),
                          open=sorted(k for k, row in rows.items() if row["state"] == "open"),
                          claim_boundary=duty["content"]["claim_boundary"]),
    }
