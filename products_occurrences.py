"""Products evidence is occurrence-scoped. Structural routes do not establish use."""

from collections import Counter
from copy import deepcopy
from pathlib import Path

from managed_ai_information.core.payload_schema import validate_payload, validate_schema
from managed_ai_domain_sdk.incidence import digest, occurrence
from managed_ai_domain_sdk.types import require, strict_json_loads

from products_journey_profiler import profile_journey_graph


def validate_products_payload(name, value):
    raw = (Path(__file__).parent / "schemas" / (name + ".json")).read_bytes()
    document = strict_json_loads(raw, label=name)
    if name == "products-assertion":
        # The structural reader lacks uniqueItems. Enforce the standalone
        # schema's sole uniqueness constraint separately before admission.
        fields = document["$defs"]["assertion"]["properties"]
        require(fields["provenance_occurrences"].pop("uniqueItems") is True,
                "wrong provenance schema")
    validate_schema(document)
    validate_payload(value, document)
    if name == "products-assertion":
        for a in value["assertions"]:
            indices = a["provenance_occurrences"]
            require(len(indices) == len(set(indices)), "duplicate provenance")


def expand_journey(entry, publication, *, actor, job, episode, release, choices):
    """Expand an owner graph, retaining the original array coordinates and units.

    choices is the independently delivered route context keyed by edge position.
    Lack of a handler, guard, terminal or recovery remains visible to the receiver.
    """
    owner = occurrence(entry, publication)
    row = publication.native_record(entry.value)
    require(row["kind"] == "products-journey-graph", "wrong journey owner")
    doc = row["content"]
    validate_products_payload("products-journey-graph", doc)
    profile_journey_graph(doc)
    require(all((actor, job, episode, release)), "missing route scope")
    route = [owner, "/content/journey_id", doc["journey_id"], doc["lens"], actor, job, episode, release]
    nodes = {n["id"]: i for i, n in enumerate(doc["nodes"])}
    require(len(nodes) == len(doc["nodes"]) and all(
        type(i) is int and 0 <= i < len(doc["edges"]) for i in choices), "ambiguous route")
    reached = {doc["entry_node"]}
    outgoing = {}
    edges = []
    for i, edge in enumerate(doc["edges"]):
        before, after = edge["source"], edge["target"]
        outgoing.setdefault(before, []).append(after)
        locator = f"/content/edges/{i}"
        facts = choices.get(i, {})
        missing = [k for k in ("guard", "action", "capacity", "outcome", "exit_or_recovery")
                   if k not in facts or facts[k] is None]
        edges.append(dict(assertion_occurrence=digest([route, locator]), locator=locator,
                          prior_state=f"/content/nodes/{nodes[before]}",
                          next_state=f"/content/nodes/{nodes[after]}",
                          surface=doc["nodes"][nodes[before]]["surface"], edge=edge,
                          modality="possible", context=facts, unresolved=missing))
    todo = list(reached)
    while todo:
        for target in outgoing.get(todo.pop(), ()):
            if target not in reached:
                reached.add(target)
                todo.append(target)
    terminals = set(doc["terminal_nodes"])
    goals = set(doc.get("goal_terminals", terminals))
    return deepcopy(dict(route=route, source=doc, edges=edges, unreachable=sorted(nodes.keys()-reached),
                         missing_terminals=sorted(terminals-reached), missing_goals=sorted(goals-reached),
                         dead_ends=sorted(nodes.keys()-outgoing.keys()-terminals),
                         channels={k: "unobserved" for k in doc["triad_contract"]["channels"]}))


# Each comparison needs the study and its challenge or later narrowing together.
TRANSFERS = {
    "Wave-316A": (("P1", "P4"), "surface",
                  ("shown", "real_or_illustrative", "source", "authorship", "artifact", "proof",
                   "missing_works", "competing_cues"), "surface attribution only"),
    "Wave-437A": (("P2", "P3"), "encounter",
                  ("invitation", "delivered", "grounds", "next_decision", "withdrawal",
                   "hidden_disclosure_cost"), "recorded encounter only"),
    "Wave-438A": (("P2", "P4"), "revision",
                  ("dependence", "fresh_work", "unchanged", "recipient", "matched_costs",
                   "searchable_source", "aligned_still", "efficiency", "accuracy", "prediction",
                   "outcome"), "matched revision only"),
    "play-and-consequence": (("P2",), "consequential_choice",
                             ("clock", "window", "commitment", "reversal", "feedback",
                              "repetition", "clearance_or_time_change"), "conditional agency only"),
    "eleven-grid": (("P3", "P4"), "timed_audio_due",
                    ("media_take", "cut", "donor", "event_clock", "timing", "pitch", "clipping",
                     "uncertainty", "remount_gap"), "take and cut feasibility only"),
}


def transfer(name, family, context, evidence, pair, *, verify_pair):
    families, condition, fields, limit = TRANSFERS[name]
    require(family in families and context.get(condition) is True, "transfer outside its purpose")
    require(len(pair) == 2 and pair[0] != pair[1]
            and verify_pair(name, pair, context, evidence) is True, "unverified study or challenge")
    missing = [key for key in fields if evidence.get(key) is None]
    return dict(family=family, standing=limit, pair=pair, evidence=deepcopy(evidence),
                unresolved=missing, credit=False)


def judgment(origin, question, duties, decisions, *, verify, compatible):
    """Keep both principals' findings even when their episode cannot be joined."""
    jid = digest([origin[k] for k in ("duty", "occurrence", "party", "purpose", "episode",
                                      "surface", "alternative")])
    expected = [digest([jid, question, d]) for d in duties]
    keys = [digest([jid, question, r["duty"]]) for r in decisions]
    principals = {d["principal"] for d in duties}
    closed = ({"Products", "Communication"} <= principals and len(expected) == len(set(expected))
              and Counter(keys) == Counter(expected))
    statuses = []
    for key, row in zip(keys, decisions):
        known = (key in expected and row.get("jid") == jid and
                 all(row.get(k) for k in ("O", "locator", "loss", "cut", "build", "validity", "wake"))
                 and verify(question, row) is True)
        status = row.get("status") if known else "HOLD"
        if status == "PASS" and not (row.get("receipt") and row.get("returned") is True):
            status = "HOLD"
        statuses.append(status)
    joint = "HOLD"
    if "FAIL" in statuses:
        joint = "FAIL"
    elif (closed and all(s == "PASS" for s in statuses)
          and len({r["witness"] for r in decisions}) == len(decisions)
          and compatible(jid, question, decisions) is True):
        joint = "PASS"
    return dict(jid=jid, decisions=deepcopy(decisions), standing=statuses, joint=joint)
