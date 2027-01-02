"""Measure Products claim qualification, peer routes and live duty evidence.

Run python -m signals.products_health --membus-url URL --commit SHA from a
clean Products checkout to preview the heads. Use --publish-witness for guarded
publication of the witness. Publish the declaration under its owner's authority.
Refresh on source, operational or peer changes. The register replay measures the gate.
The route comparison measures contract compatibility, not delivery of a payload.
"""

import argparse
import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from urllib.request import urlopen

from managed_ai_domain_sdk.incidence import occurrence
from managed_ai_domain_sdk.pack import REGISTRY_NAMESPACE, verify_domain_pack
from managed_ai_domain_sdk.pack_signals import validate_signals
from managed_ai_domain_sdk.types import sha256_bytes, strict_json_loads
from managed_ai_information.core.backend_types import BackendRecord
from managed_ai_information.store import domain_api
from managed_ai_information.store.domain_api import MembusV2Backend, ReadVersion, native_record
from managed_ai_information.store.protocol.graph_targets import relation_target
from managed_ai_information.store.protocol.reverse_footprint import INDEX_EDITION, owner_projection

from bindings import evidence, intake, propose, publish
from bindings._common import GATE_STEP, STEP_RESULT_FORMAT, digest, require
from products_b3 import WITNESS, evaluate, pending
from products_claim_gate import comprehension_report, valid_agency_remit
from products_native_health import NativeReader, Reading, Rule, compare_answers
from products_occurrences import validate_products_payload
from signals.handoff import (
    CODE, CUT, HANDOFF, REQUEST, address, bind_sources, development_sources, peer_source, read_source,
)
from signals.operational import (
    DUTY, LATVOR, LAUNCH, OBSERVATION, PRODUCTS, RESEARCH, SOURCES,
    UX, UX_WITNESS, agency_basis, carrier_keys, launch_order, products_duties, research_basis,
    study_health, study_summary,
    tertiary_signals,
)

NAMESPACE = "repo-managed-ai-domain-products"
MANIFEST = "codegraph-main-manifest"
MODULE = "mod-examples-landing-competence-conversion-register-b-json"
PEERS = ("business", "media", "writing", "research", "presentation", CODE)
ROUTES = (
    ("products", CODE, "qualified-claim-register", "assess-product-claims"),
    (CODE, "products", "code-multigraph-observation", "verify-product-claims"),
    ("business", "products", "commercial-profile", "verify-offer-claims"),
    ("media", "products", "readback-evidence", "verify-rendered-claims"),
    ("research", "products", "study-lineage", "verify-product-claims"),
    ("presentation", "products", "presentation-probe-finding", "verify-product-claims"),
    ("writing", "products", "writing-composition-proof", "verify-product-claims"),
    ("products", "research", "qualified-claim-register", "investigate-residual"),
    ("products", "business", "qualified-claim-register", "reconcile-offer"),
    ("products", "writing", "qualified-claim-register", "verify-claim-wording"),
    ("products", "presentation", "qualified-claim-register", "verify-presentation-claims"),
)


def claim_result(source, raw):
    """Run the binding through publication intent without committing a claim."""
    pin = source["register"]
    records = {(pin["namespace"], pin["key"], pin["version"]): raw}
    reader = SimpleNamespace(read_record=lambda *key: records.get(key))
    observation = intake.observe(source, reader)
    proposal = propose.propose(observation)
    result = dict(format=STEP_RESULT_FORMAT, proposal_digest=proposal.digest(),
                  step_id=GATE_STEP, status="ok", register_text=raw.decode("utf-8"))
    verdict = evidence.verify(result, proposal)
    intent = publish.project(verdict)
    expected = f"{observation.pins[0].ref}#{sha256_bytes(raw)}"
    return dict(register_sha256=pin["sha256"], claims=len(json.loads(raw)["claims"]),
                outcome=verdict.outcome, findings=len(verdict.evidence_refs) - 1,
                evidence_pinned=(verdict.evidence_refs[0] == expected
                                 and intent.verdict_digest == verdict.digest()
                                 and intent.payload_digest == digest(publish.qualification_payload(verdict))),
                target=intent.target, publication_sha256=intent.digest())


def claim_replay(root):
    registers, reports = {}, {}
    for version in ("a", "b"):
        vector = root / "bindings/conformance/fixtures" / f"observation-{version}.json"
        source = json.loads(vector.read_bytes())["source_cut"]
        key = f"landing-competence/conversion-register-{version}.json"
        require(source["register"]["key"] == key, "wrong register for the claim trial")
        registers[version] = (root / "examples" / key).read_bytes()
        reports[version] = claim_result(source, registers[version])
    trial = root / "examples/landing-competence/claim-comprehension-trial.json"
    report = comprehension_report(json.loads(trial.read_bytes()), registers)
    ids = [[c["claim_id"] for c in json.loads(registers[v])["claims"]] for v in ("a", "b")]
    preserved = (bool(ids[1]) and all(ids[1]) and len(set(ids[1])) == len(ids[1])
                 and sorted(ids[0]) == sorted(ids[1]) and not report.smells)
    return dict(qualified=reports["b"], challenged=reports["a"],
                conservation=dict(ids=ids[1], preserved=preserved),
                trial_findings=[s.code for s in report.smells])


def _flow(binding):
    flow, = (c for c in binding["ports"]["propose"]["capabilities"]
             if isinstance(c, dict) and c.get("contract") == "graph-flow/v1"
             and c["boundary"] == "Integration")
    return flow


def route_health(sender, receiver, purpose, wake):
    """Recompute the two pins independently of either copy of the obligation."""
    src, dst = sender["domain"], receiver["domain"]
    name = f"{src}-to-{dst}"
    emissions = [e for e in _flow(sender)["emissions"] if e["route"]["id"] == name]
    receipts = [r for r in _flow(receiver)["receivers"] if r["route"] == name]
    invalid = dict(publication=False, evidence=False, offered=False,
                   receivers=len(receipts), reconciled=False)
    if len(emissions) != 1:
        return invalid
    emission = emissions[0]
    route = emission["route"]
    members = [purpose, purpose + "-evidence"]
    joint = route["obligations"]
    if len(joint) != 1 or len(joint[0]["participants"]) != 2:
        return invalid
    pub, proof = joint[0]["participants"]
    ports = sender["ports"]
    pub_expected = dict(id=purpose, role="publish", value=digest(ports["publish"]))
    proof_expected = dict(id=members[1], role="evidence", value=digest(ports["evidence"]))
    publication = pub == pub_expected
    evidence_ok = proof == proof_expected
    if (not (publication and evidence_ok)) and sender.get("edition") == f"{src}-constituents-1":
        # Legacy pre-sync peer packs still bind the pre-constituent sensor branches.
        if src == "products":
            if (ports["publish"]["targets"] != [*publish.TARGETS.values(), "products-assertion"]
                    or ports["evidence"]["predicates"] != list(evidence.PREDICATES)):
                return invalid
            legacy_ports = dict(
                ports,
                publish=dict(ports["publish"], targets=list(publish.TARGETS.values())),
                evidence=dict(ports["evidence"], predicates=[evidence.PREDICATE]),
            )
        else:
            legacy_ports = dict(
                ports,
                publish=dict(
                    ports["publish"],
                    targets=[t for t in ports["publish"]["targets"] if t != f"{src}-assertion"],
                ),
                evidence=dict(
                    ports["evidence"],
                    predicates=[
                        p for p in ports["evidence"]["predicates"]
                        if not (p.startswith(f"{src}.") and p.endswith("/1"))
                    ],
                ),
            )
        publication = pub == dict(id=purpose, role="publish", value=digest(legacy_ports["publish"]))
        evidence_ok = proof == dict(id=members[1], role="evidence", value=digest(legacy_ports["evidence"]))
    offered = (
        publication and evidence_ok and purpose in ports["publish"]["targets"]
        and emission["source"] == "prediction" and emission["outcome"] == "Clear"
        and emission["destination"] == "integration" and route["kind"] == "graph-to-graph"
        and route["ordinal"] == 0 and route["origin"] == src and route["wake"] == wake
        and route["from"] == dict(graph=src, group="publish", role="producer",
                                 purpose=purpose, members=members)
        and route["to"] == dict(graph=dst, group="intake", role="receiver", purpose=wake,
                               members=[f"{src}-{member}" for member in members])
        and route["projection"] == members and route["omissions"] == []
        and route["sensors"] == ["publication-pin", "evidence-pin"]
        and joint[0]["id"] == f"preserve-{purpose}" and joint[0]["direction"] == "in"
        and joint[0]["guard"] == members[1] and joint[0]["alternative"] == "return-for-revision"
    )
    matched = (len(receipts) == 1 and receipts[0]["port"] == route["to"]
               and receipts[0]["obligations"] == joint)
    return dict(publication=publication, evidence=evidence_ok, offered=offered,
                receivers=len(receipts), reconciled=offered and matched)


def _reading(content, support):
    blob = "git_blob" if "git_blob" in content else "git_object_id"
    keys = ("repo_name", "path", "canonical_occurrence_id", blob)
    return Reading([content[k] for k in keys], tuple((k,) for k in keys))


def reconcile(rows, blob):
    """Compare the explicit module/file pair and bind the answer to the qualified blob."""
    pins, data = [], {}
    for version, raw in rows:
        head = native_record(raw)
        pins.append(dict(namespace=NAMESPACE, id=head["id"], kv_version=version,
                         raw_sha256=sha256_bytes(raw), revision=head["revision"], sha256=head["sha256"]))
        data[NAMESPACE, "records/" + head["id"], version] = (version, raw)
    cut = max(p["kv_version"] for p in pins)
    reader = NativeReader(
        lambda c, s, p: data.get((p.namespace, p.key, p.version)),
        allowed_namespaces={NAMESPACE},
        covers=lambda c, s, ps: c == cut and s == "explicit" and len(data) == len(ps) == 2,
    )
    rule = Rule("Qualified register identity", "Products main", "claim-register/1", _reading)
    source = dict(format=intake.NATIVE_CUT, cut=cut, scope="explicit", records=pins)
    report = compare_answers(source, reader, question=rule.question, condition=rule.condition, rule=rule)
    answers = report.get("answers", [])
    matches = len(answers) == 2 and all(a and a["value"][:2] == [
        NAMESPACE.removeprefix("repo-"), "examples/landing-competence/conversion-register-b.json"
    ] and a["value"][-1] == blob for a in answers)
    return dict(verdict=report["verdict"], reason=report["reason"], conflict=report.get("conflict"),
                pins=report["pins"], matches_register=bool(matches))


def _run(*cmd, data=None):
    return subprocess.run(cmd, input=data, stdout=subprocess.PIPE, check=True,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout


def _batch(url, keys, *, optional=()):
    requests = [dict(point=dict(namespace=ns, key=key)) for ns, key in keys]
    raw = _run("membus-cli", "--origin", url, "get-batch", data=json.dumps(requests).encode())
    result = {}
    for i, (address, reply) in enumerate(zip(keys, json.loads(raw)["results"], strict=True)):
        if (address in optional and reply.get("ok") is True and reply["position"] == i
                and reply.get("miss") is True and reply["status"] == 404):
            continue
        require(reply.get("ok") is True and not reply.get("miss") and reply["position"] == i,
                f"missing or misplaced input {address}")
        row = reply["result"]
        version = row["meta"]["version"]
        require(base64.b64decode(row["key"], validate=True).decode() == address[1]
                and type(version) is int and version > 0, f"wrong input {address}")
        result[address] = version, base64.b64decode(row["value"], validate=True)
    return result


def _postings(url, namespace, owners):
    """Check the store's actual adjacency against the sealed sources at both operational roots."""
    expected = set()
    frontier = []
    for key, raw in owners:
        _, edges = owner_projection(namespace, key, raw, (INDEX_EDITION,))
        require(edges, f"disconnected {key}")
        frontier.append(dict(utf8=edges[0].source.decode()))
        expected.update((key.encode(), e.source, e.relation, e.target, e.metadata) for e in edges)
    query = dict(namespace=namespace, index_id=INDEX_EDITION, frontier=frontier,
                 direction="Out", limit=512)
    response = json.loads(_run("membus-cli", "--origin", url, "batch-neighbors",
                               data=json.dumps(query).encode()))
    page = response["result"]
    require(response["ok"] and not page["truncated"] and not page["next_cursor"]
            and not page["denied_frontier"] and not page["redacted_views"],
            f"incomplete {namespace} footprint")
    actual = {tuple(bytes(e[k]) for k in ("owner_key", "src_id", "rel_label", "dst_id", "meta"))
              for e in page["edges"] if e["in_indexed"] and e["out_indexed"]}
    return dict(postings=len(actual), postings_match=actual == expected
                and len(actual) == len(page["edges"]))


def _study_namespaces(url):
    # Directory metadata has its own endpoint. All graph heads go through the native batch reader.
    with urlopen(url.rstrip("/") + "/v2/namespaces", timeout=15) as response:
        directory = strict_json_loads(response.read(), label="namespace directory")
    names = directory["namespaces"]
    require(isinstance(names, list) and all(isinstance(ns, str) for ns in names),
            "invalid namespace directory")
    prefix = "oulipoly-study-"
    studies = sorted(ns for ns in names if ns.startswith(prefix))
    require(studies and prefix not in studies and len(set(studies)) == len(studies),
            "empty or ambiguous study inventory")
    return studies


def _ux_edition(url):
    """Reproduce the UX owner's digest on a single pinned inventory of local heads."""
    query = dict(namespace=UX, prefix_utf8="records/", limit=1024, max_bytes=4194304, pin=True)
    rows = {}
    while True:
        raw = _run("membus-cli", "--origin", url, "get", "--select", "id",
                   data=json.dumps(dict(prefix=query)).encode())
        page = json.loads(raw)["result"]
        for row in page["records"]:
            ident, version = row["value"], row["meta"]["version"]
            require(base64.b64decode(row["key"], validate=True).decode() == "records/" + ident
                    and ident not in rows and type(version) is int and version > 0,
                    "invalid UX inventory")
            rows[ident] = version
        if not page["truncated"]:
            break
        require(page["next_cursor"] and page["next_cursor"] != query.get("after_key_b64"),
                "incomplete UX inventory")
        query.update(after_key_b64=page["next_cursor"], snapshot_seq=page["snapshot_seq"],
                     snapshot_pin=page["snapshot_pin"])
    for ident in ("graph-flow-signals", UX_WITNESS):
        require(rows.pop(ident, None), "missing UX measurement")
    require(rows, "empty UX inventory")
    return sha256_bytes("\n".join(f"{i}@{rows[i]}" for i in sorted(rows)).encode())


def _studies(url, names):
    declaration = "graph-flow-signals"
    sources = _batch(url, [address((ns, declaration)) for ns in names])
    bindings = {}
    for ns in names:
        source = ns, declaration
        head, pin = read_source(sources, source, declaration)
        validate_signals(sources[address(source)][1])
        bindings[ns] = head["content"], pin
    sources.update(_batch(url, [address((ns, spec["witness"])) for ns, (spec, _) in bindings.items()]))
    reports = {}
    for ns, (spec, pin) in bindings.items():
        if ns == UX:
            require(spec["witness"] == UX_WITNESS, "wrong UX witness")
        kind = "graph-health-witness" if ns == UX else "health-witness"
        head, occurrence = read_source(sources, (ns, spec["witness"]), kind)
        reports[ns] = dict(declaration=pin, witness=occurrence,
                           **study_health(ns, spec, head["content"]))
    return reports, sources


def _recheck(url, sources, names):
    ux = address((UX, UX_WITNESS))
    if ux in sources:
        measured = native_record(sources[ux][1])["content"]["measured"]
        require(_ux_edition(url) == measured["base"], "stale UX measurement")
    require(_batch(url, list(sources)) == sources, "claim inputs moved during measurement")
    require(_study_namespaces(url) == names, "study inventory moved during measurement")


def _live_promise_assertions(url):
    """Read active products-assertion-* records carrying P_Promise_Obligation graphs."""
    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
        return []
    prefix = "records/products-assertion-"
    query = dict(namespace=NAMESPACE, prefix_utf8=prefix, limit=128, max_bytes=4194304, pin=True)
    rows = []
    while True:
        try:
            raw = _run("membus-cli", "--origin", url, "get", "--decode-keys",
                       data=json.dumps(dict(prefix=query)).encode())
            reply = json.loads(raw)
        except (OSError, subprocess.SubprocessError, ValueError):
            return []
        if reply.get("ok") is not True:
            return []
        page = reply.get("result", {})
        for item in page.get("records", []):
            key = item.get("key_utf8")
            version = item.get("meta", {}).get("version")
            if not isinstance(key, str) or not key.startswith(prefix) or type(version) is not int or version < 1:
                continue
            try:
                head = native_record(base64.b64decode(item["value"], validate=True))
            except Exception:
                continue
            if head.get("active") is not True or head.get("kind") != "products-assertion":
                continue
            rows.append((head["id"], version, head))
        if not page.get("truncated"):
            break
        cursor = page.get("next_cursor")
        if not cursor or cursor == query.get("after_key_b64"):
            break
        query.update(after_key_b64=cursor, snapshot_seq=page["snapshot_seq"],
                     snapshot_pin=page["snapshot_pin"])
    return rows


def agency_replay(url=None, *, assertions=None):
    """Audit Wave-392A agency-remit conservation on real P_Promise_Obligation records.

    Never synthesizes passing cases in memory; returns unmeasured when no real
    P_Promise_Obligation records are available.
    """
    records = list(assertions) if assertions is not None else _live_promise_assertions(url)
    evaluated_records = []
    graphs_checked = 0
    promises_checked = 0
    valid_promises = 0
    violations = []
    for ident, version, head in records:
        ref = f"{NAMESPACE}:records/{ident}@{version}"
        for assertion in (head.get("content") or {}).get("assertions") or ():
            if not isinstance(assertion, dict) or assertion.get("predicate_edition") != "products.promises/1":
                continue
            po_graph = (assertion.get("extensions") or {}).get("promise_obligation_graph")
            if po_graph is None:
                continue
            graphs_checked += 1
            if ref not in evaluated_records:
                evaluated_records.append(ref)
            try:
                validate_products_payload("products-promise-obligation-graph", po_graph)
            except Exception as exc:
                violations.append(dict(record=ref, promise_id=None, reason=f"schema_invalid: {exc}"))
                continue
            promises = po_graph.get("promises") or ()
            obligations = po_graph.get("surface_obligations") or ()
            promise_ids = {p.get("promise_id") for p in promises if isinstance(p, dict)}
            bound_ids = {o.get("promise_id") for o in obligations if isinstance(o, dict)}
            for obl in obligations:
                pid = obl.get("promise_id")
                if pid not in promise_ids:
                    violations.append(dict(
                        record=ref, promise_id=pid,
                        reason=f"dangling_surface_obligation:{obl.get('obligation_id')}",
                    ))
            for item in promises:
                promises_checked += 1
                pid = item.get("promise_id")
                remit = item.get("agency_remit")
                remit_ok = valid_agency_remit(remit)
                bound_ok = pid in bound_ids
                if remit_ok and bound_ok:
                    valid_promises += 1
                else:
                    reasons = []
                    if not remit_ok:
                        reasons.append("invalid_agency_remit")
                    if not bound_ok:
                        reasons.append("missing_surface_obligation_binding")
                    violations.append(dict(
                        record=ref, promise_id=pid, agency_remit=remit,
                        reason=";".join(reasons),
                    ))
    return dict(
        status="measured" if graphs_checked > 0 else "unmeasured",
        evaluated_records=evaluated_records,
        graphs_checked=graphs_checked,
        promises_checked=promises_checked,
        valid_promises=valid_promises,
        violations=violations,
        all_valid=graphs_checked > 0 and promises_checked > 0 and not violations,
        reader_comprehension="unmeasured",
    )


def live_health(url, inputs, order, carriers):
    heads, versions, graphs = {}, {}, {}
    for namespace, kinds in SOURCES.items():
        owners = []
        heads[namespace], versions[namespace] = {}, {}
        for ident, kind in kinds.items():
            key = "records/" + ident
            version, raw = inputs[namespace, key]
            head = native_record(raw)
            require(head["active"] is True and head["id"] == ident and head["kind"] == kind,
                    f"wrong or inactive {namespace} source {ident}")
            heads[namespace][ident] = head
            versions[namespace][ident] = version
            owners.append((key, raw))
        if namespace != RESEARCH:
            graphs[namespace] = _postings(url, namespace, owners)
    graphs[PRODUCTS].update(products_duties(heads[PRODUCTS], versions[PRODUCTS]))
    for address in carriers:
        carrier = native_record(inputs[address][1])
        require(carrier["active"] is True and "records/" + carrier["id"] == address[1]
                and carrier["kind"] in ("obligation", "cw-task"), f"invalid launch duty {address}")
    graphs[LATVOR].update(order)
    research = research_basis(heads[RESEARCH], versions[RESEARCH])
    research["Wave-392A"] = agency_basis(heads[RESEARCH], versions[RESEARCH])
    tertiary = tertiary_signals(heads[LATVOR][DUTY], heads[LATVOR][OBSERVATION])
    tertiary["Wave-392A"] = agency_replay(url)
    return dict(operational=graphs, research=research, tertiary=tertiary)


def _peer_files(first, active):
    """Resolve immutable pack addresses only from the active official pointers."""
    cut = strict_json_loads(first[REGISTRY_NAMESPACE, CUT][1], label="domain pack cut")
    require(cut["format"] == "domain-pack-cut/1" and type(cut["cut_epoch"]) is int
            and cut["cut_epoch"] > 0, "invalid joint cut")
    editions = {}
    for peer, address in active.items():
        ptr = strict_json_loads(first[address][1], label=peer)
        require(ptr == cut["packs"][peer] and ptr["format"] == "domain-pack/1"
                and ptr["domain"] == peer
                and ptr["owner"] == "official", "wrong active route owner")
        editions[peer] = ptr["edition_sha256"]
    paths = ("pack.json", "domain.json", "catalogue.json", "bindings/binding.json",
             "signals/graph-flow-signals.json", "seed/records.ndjson")
    files = {p: {k: (REGISTRY_NAMESPACE, f"domains/official/{p}/editions/{ed}/{k}")
                 for k in paths} for p, ed in editions.items()}
    return cut, editions, files


def code_contract(bindings, routes):
    """Report local readiness separately from an absent or mismatched peer."""
    ports = bindings[CODE]["ports"]
    name, back = "products-to-" + CODE, CODE + "-to-products"
    target = "code-multigraph-observation"
    members = [target, target + "-evidence"]
    port = dict(graph="products", group="intake", role="receiver", purpose="verify-product-claims",
                members=[CODE + "-" + m for m in members])
    participants = [dict(id=m, role=r, value=digest(ports[r]))
                    for m, r in zip(members, ("publish", "evidence"), strict=True)]
    joint = dict(id="preserve-" + target, participants=participants, direction="in",
                 guard=members[1], alternative="return-for-revision")
    receipts = [r for r in _flow(bindings["products"])["receivers"] if r["route"] == back]
    inbound = (target in ports["publish"]["targets"]
               and receipts == [dict(route=back, port=port, obligations=[joint])])
    senders = sum(e["route"]["id"] == back for e in _flow(bindings[CODE])["emissions"])
    routes[back].update(senders=senders, intake=inbound)
    routes[name]["ready"] = routes[name]["offered"] and (
        routes[name]["receivers"] == 0 or routes[name]["reconciled"])
    routes[back]["ready"] = inbound and (senders == 0 or routes[back]["reconciled"])


def _witness_head(content, sources, file_id):
    # Keep each previously linked foreign dependency as an exact Research occurrence.
    observed = [occurrence(BackendRecord(ns, key, raw, version), domain_api)
                for (ns, key), (version, raw) in sorted(sources.items())
                if ns != NAMESPACE and key.startswith("records/")]
    return dict(id=WITNESS, kind=WITNESS, content=dict(content, observed_targets=observed),
                basis=[f"{ns}:{key}@{version}" for (ns, key), (version, _) in sources.items()],
                retention=dict(policy="append-history"),
                relations=[dict(relation="derived-from", target=name)
                           for name in (MANIFEST, MODULE, file_id)])


def publish_witness(backend, witness, *, updated_at, revise=False):
    """Publish under the Products writer, with read guards on every foreign observation."""
    from tools.graph_publication import head_changes, publish_graph_heads

    require(backend.publication_namespaces == frozenset({NAMESPACE}), "expected Products writer scope")
    require(witness["id"] == witness["kind"] == WITNESS and witness.get("active", True) is True
            and witness["retention"] == {"policy": "append-history"}, "wrong Products witness")
    for edge in witness["relations"]:
        target = relation_target(NAMESPACE, edge["target"])
        require(target is not None and target[0] == NAMESPACE, "foreign Products witness relation")
    guards = []
    for pin in witness["content"]["observed_targets"]:
        ns, ident, version, *_ = pin
        key = "records/" + ident
        require(ns != NAMESPACE and occurrence(backend.get_record(ns, key), domain_api) == pin,
                f"Products observation moved at {ns}:{key}")
        guards.append(ReadVersion(ns, key, version))
    changes = head_changes(backend, NAMESPACE, [witness], updated_at=updated_at, revise=revise)
    entry, = publish_graph_heads(backend, NAMESPACE, changes, read_versions=guards)
    return entry


def _routes(root, cut, editions, files, second, url):
    """Resolve each verified pack's witness against the selected repository commit."""
    bindings = {"products": json.loads((root / "bindings/binding.json").read_bytes())}
    specs = {}
    for peer, keys in files.items():
        pack = {k: second[key][1] for k, key in keys.items()}
        doc = verify_domain_pack(pack)
        require(doc["edition_sha256"] == editions[peer] and doc["domain"] == peer,
                "wrong route edition")
        bindings[peer] = json.loads(pack["bindings/binding.json"])
        specs[peer] = (cut["packs"][peer]["namespace"],
                       json.loads(pack["signals/graph-flow-signals.json"]), doc["commit"])
    live = _batch(url, [(ns, "records/" + spec["content"]["witness"])
                        for ns, spec, _ in specs.values()])
    peers = {p: peer_source(live, *spec) for p, spec in specs.items()}
    routes = {f"{a}-to-{b}": route_health(bindings[a], bindings[b], purpose, wake)
              for a, b, purpose, wake in ROUTES}
    code_contract(bindings, routes)
    return routes, peers, live


def live_incidence_indexes(url):
    """Read live home-scoped products-incidence/v1/ READY watermarks without faking B3."""
    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
        return {}
    prefix = "products-incidence/v1/watermark/"
    query = dict(prefix=dict(namespace=NAMESPACE, prefix_utf8=prefix, limit=64))
    try:
        raw = _run("membus-cli", "--origin", url, "get", "--decode-keys",
                   data=json.dumps(query).encode())
        reply = json.loads(raw)
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}
    if reply.get("ok") is not True:
        return {}
    records = reply.get("result", {}).get("records", [])
    indexes = {}
    for item in records:
        key = item.get("key_utf8")
        if not isinstance(key, str) or not key.startswith(prefix):
            continue
        version = item.get("meta", {}).get("version")
        if type(version) is not int or version < 1:
            continue
        try:
            body_bytes = base64.b64decode(item["value"], validate=True)
            body = json.loads(body_bytes)
        except (KeyError, TypeError, ValueError):
            continue
        if not isinstance(body, dict) or body.get("state") != "READY":
            continue
        scope_id = key.removeprefix(prefix)
        indexes[scope_id] = {
            "key": key,
            "version": version,
            "sha256": sha256_bytes(body_bytes),
            "state": body["state"],
            "mode": body.get("mode"),
            "source_cut": body.get("source_cut"),
            "registry_digest": body.get("registry_digest"),
            "policy_digest": body.get("policy_digest"),
            "parity_digest": body.get("parity_digest"),
            "store_generation": body.get("store_generation"),
            "index_cuts": body.get("index_cuts", {}),
            "uncovered": body.get("uncovered", []),
        }
    return indexes


def publication_inputs(url, commit, *, receiver=None):
    root = Path.cwd()
    require(_run("git", "rev-parse", "HEAD").decode().strip() == commit, "wrong Products commit")
    _run("git", "diff", "--quiet", "HEAD", "--")
    active = {p: (REGISTRY_NAMESPACE, f"domain-packs/{p}/active") for p in PEERS}
    manifest, module = [(NAMESPACE, "records/" + name) for name in (MANIFEST, MODULE)]
    live = [(ns, "records/" + ident) for ns, kinds in SOURCES.items() for ident in kinds]
    cut_key = REGISTRY_NAMESPACE, CUT
    live.extend(address(k) for k in HANDOFF if address(k) not in live)
    first = _batch(url, [manifest, module, cut_key, *active.values(), *live])
    graph = native_record(first[manifest][1])
    owner = native_record(first[module][1])
    cg = graph["content"]
    require(graph["id"] == MANIFEST and graph["active"] and cg["commit"] == commit
            and cg["tree"] == _run("git", "rev-parse", "HEAD^{tree}").decode().strip()
            and cg["scope"] == "main" and "repo-" + cg["repo_name"] == NAMESPACE
            and cg["pending"] == [] and owner["id"] == MODULE and owner["active"],
            "stale Products graph")
    invariants = cg["invariants"]
    require(cg["file_count"] > 0 and all(invariants[k] == 0 for k in (
        "dangling", "duplicate_pairs", "reverse_pairs", "lint", "sccs"))
        and invariants["min_hub_reach"] == invariants["two_hop_reach"] == 1,
        "unhealthy Products source graph")
    target, = (e["target"] for e in owner["relations"] if e["relation"] == "realized-by")
    file_key = NAMESPACE, "records/" + target
    cut, editions, files = _peer_files(first, active)
    order = launch_order(native_record(first[LATVOR, "records/" + LAUNCH][1]))
    carriers = carrier_keys(order)
    dev = development_sources(native_record(first[address(REQUEST)][1]))
    second = _batch(url, [file_key, *carriers, *(address(k) for k in dev),
                          *(key for pack in files.values() for key in pack.values())])
    file_head = native_record(second[file_key][1])
    require(file_head["id"] == target and file_head["kind"] == "codegraph-file"
            and file_head["content"]["module_id"] == MODULE and owner["kind"] == "code-module",
            "wrong register graph pair")
    blob = _run("git", "rev-parse", f"{commit}:examples/landing-competence/conversion-register-b.json")
    report = reconcile([first[module], second[file_key]], blob.decode().strip())
    routes, peers, witnesses = _routes(root, cut, editions, files, second, url)
    names = _study_namespaces(url)
    reports, studies = _studies(url, [*names, UX])
    sources = {**first, **second, **witnesses, **studies}
    content = dict(format="products-claim-health/1", namespace=NAMESPACE, reference="main",
                   base=commit, peer_editions=editions, reconciliation=report,
                   routes=routes, cut_epoch=cut["cut_epoch"],
                   **claim_replay(root), **live_health(url, sources, order, carriers))
    content["operational"][UX] = reports.pop(UX)
    content["studies"] = study_summary(names, reports)
    content["operational"].update(reports)
    content.update(bind_sources(sources, peers, routes, content))
    conservation = content["conservation"]
    conservation.update(pins=report["pins"], register=content["qualified"]["register_sha256"])
    conservation["preserved"] &= (report["matches_register"] and report["reason"] == "agreement"
                                  and content["qualified"]["claims"] == len(conservation["ids"]))
    raw_declaration = Path(__file__).with_name("graph-flow-signals.json").read_bytes()
    validate_signals(raw_declaration)
    declaration = json.loads(raw_declaration)
    require(declaration["content"]["witness"] == WITNESS, "wrong witness owner")
    if receiver is None:
        content["b3"] = pending(
            dict(base=commit, epoch=cut["cut_epoch"]),
            indexes=live_incidence_indexes(url),
        )
    else:
        inputs = receiver.inputs(content, sources, declaration)
        require(inputs["cut"]["base"] == commit and inputs["cut"]["epoch"] == cut["cut_epoch"],
                "different Products cut")
        content["b3"] = evaluate(inputs, authenticate=receiver.authenticate,
                                 certify=receiver.certify)
    _recheck(url, sources, names)
    require(_run("git", "rev-parse", "HEAD").decode().strip() == commit, "Products commit moved")
    return [_witness_head(content, sources, target), declaration]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--membus-url", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--authenticated-b3", action="store_true",
                        help="evaluate Products B3 signals under authenticated SelectedWrites writer scope")
    parser.add_argument("--publish-witness", action="store_true")
    parser.add_argument("--revise", action="store_true", help="guard a revision of the successor witness")
    args = parser.parse_args()
    if args.revise and not args.publish_witness:
        parser.error("--revise requires --publish-witness")

    def _open_writer():
        token = os.environ.get("MEMBUS_TOKEN")
        if token:
            return MembusV2Backend(args.membus_url, token=token,
                                   publication_namespaces=frozenset({NAMESPACE}))
        from signals.products_b3_receiver import open_authenticated_writer

        return open_authenticated_writer(args.membus_url)

    if args.authenticated_b3:
        from signals.products_b3_receiver import AuthenticatedProductsB3Receiver

        with _open_writer() as writer:
            receiver = AuthenticatedProductsB3Receiver(args.membus_url, writer, Path.cwd())
            heads = publication_inputs(args.membus_url, args.commit, receiver=receiver)
            if args.publish_witness:
                entry = publish_witness(writer, heads[0], updated_at=datetime.now(timezone.utc).isoformat(),
                                        revise=args.revise)
                json.dump(dict(id=WITNESS, version=entry.version, sha256=sha256_bytes(entry.value)), sys.stdout)
            else:
                json.dump(heads, sys.stdout)
    else:
        heads = publication_inputs(args.membus_url, args.commit)
        if args.publish_witness:
            with _open_writer() as writer:
                entry = publish_witness(writer, heads[0], updated_at=datetime.now(timezone.utc).isoformat(),
                                        revise=args.revise)
            json.dump(dict(id=WITNESS, version=entry.version, sha256=sha256_bytes(entry.value)), sys.stdout)
        else:
            json.dump(heads, sys.stdout)
