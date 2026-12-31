"""Measure the Products claim gate and reconcile its published route contracts.

Run python -m signals.products_health --membus-url URL --commit SHA from a
clean Products checkout. Pipe the resulting heads to the native graph publisher.
Refresh on a new cut or peer edition. The register replay measures the gate.
The route comparison measures contract compatibility, not delivery of a payload.
"""

import argparse
import base64
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

from managed_ai_domain_sdk.pack import REGISTRY_NAMESPACE, verify_domain_pack
from managed_ai_domain_sdk.types import sha256_bytes, strict_json_loads
from managed_ai_information.store.protocol.edition_pins import native_record

from bindings import evidence, intake, propose, publish
from bindings._common import GATE_STEP, STEP_RESULT_FORMAT, digest, require
from products_claim_gate import comprehension_report
from products_native_health import NativeReader, Reading, Rule, compare_answers

NAMESPACE = "repo-managed-ai-domain-products"
MANIFEST = "codegraph-main-manifest"
MODULE = "mod-examples-landing-competence-conversion-register-b-json"
PEERS = ("business", "media", "writing")
ROUTES = (
    ("business", "products", "commercial-profile", "verify-offer-claims"),
    ("media", "products", "readback-evidence", "verify-rendered-claims"),
    ("products", "business", "qualified-claim-register", "reconcile-offer"),
    ("products", "writing", "qualified-claim-register", "verify-claim-wording"),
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
    return dict(qualified=reports["b"], challenged=reports["a"],
                trial_findings=[s.code for s in report.smells])


def _flow(binding):
    flow, = (c for c in binding["ports"]["propose"]["capabilities"]
             if c.get("contract") == "graph-flow/v1" and c["boundary"] == "Integration")
    return flow


def route_health(sender, receiver, purpose, wake):
    """Recompute the two pins independently of either copy of the obligation."""
    src, dst = sender["domain"], receiver["domain"]
    name = f"{src}-to-{dst}"
    emissions = [e for e in _flow(sender)["emissions"] if e["route"]["id"] == name]
    receipts = [r for r in _flow(receiver)["receivers"] if r["route"] == name]
    if len(emissions) != 1 or len(receipts) != 1:
        return dict(publication=False, evidence=False, reconciled=False)
    emission, receipt = emissions[0], receipts[0]
    route = emission["route"]
    members = [purpose, purpose + "-evidence"]
    joint = route["obligations"]
    if len(joint) != 1 or len(joint[0]["participants"]) != 2:
        return dict(publication=False, evidence=False, reconciled=False)
    pub, proof = joint[0]["participants"]
    ports = sender["ports"]
    return dict(
        publication=pub == dict(id=purpose, role="publish", value=digest(ports["publish"])),
        evidence=proof == dict(id=members[1], role="evidence", value=digest(ports["evidence"])),
        reconciled=(
            emission["source"] == "prediction" and emission["outcome"] == "Clear"
            and emission["destination"] == "integration" and route["kind"] == "graph-to-graph"
            and route["origin"] == src and route["wake"] == wake
            and route["from"] == dict(graph=src, group="publish", role="producer",
                                     purpose=purpose, members=members)
            and route["to"] == receipt["port"] == dict(
                graph=dst, group="intake", role="receiver", purpose=wake,
                members=[f"{src}-{member}" for member in members])
            and route["projection"] == members and route["omissions"] == []
            and route["sensors"] == ["publication-pin", "evidence-pin"]
            and joint == receipt["obligations"] and joint[0]["id"] == f"preserve-{purpose}"
            and joint[0]["direction"] == "in"
            and joint[0]["guard"] == members[1] and joint[0]["alternative"] == "return-for-revision"
        ),
    )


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


def _batch(url, keys):
    requests = [dict(point=dict(namespace=ns, key=key)) for ns, key in keys]
    raw = _run("membus-cli", "--origin", url, "get-batch", data=json.dumps(requests).encode())
    result = {}
    for i, (address, reply) in enumerate(zip(keys, json.loads(raw)["results"], strict=True)):
        row = reply["result"]
        require(reply["position"] == i and base64.b64decode(row["key"]).decode() == address[1],
                "wrong claim input")
        result[address] = row["meta"]["version"], base64.b64decode(row["value"], validate=True)
    return result


def publication_inputs(url, commit):
    root = Path.cwd()
    require(_run("git", "rev-parse", "HEAD").decode().strip() == commit, "wrong Products commit")
    _run("git", "diff", "--quiet", "HEAD", "--")
    active = {p: (REGISTRY_NAMESPACE, f"domain-packs/{p}/active") for p in PEERS}
    manifest, module = [(NAMESPACE, "records/" + name) for name in (MANIFEST, MODULE)]
    first = _batch(url, [manifest, module, *active.values()])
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
    editions = {}
    for peer, address in active.items():
        ptr = strict_json_loads(first[address][1], label=peer)
        require(ptr["format"] == "domain-pack/1" and ptr["domain"] == peer
                and ptr["owner"] == "official", "wrong active route owner")
        editions[peer] = ptr["edition_sha256"]
    paths = ("pack.json", "domain.json", "catalogue.json", "bindings/binding.json",
             "signals/graph-flow-signals.json", "seed/records.ndjson")
    files = {p: {k: (REGISTRY_NAMESPACE, f"domains/official/{p}/editions/{ed}/{k}")
                 for k in paths} for p, ed in editions.items()}
    second = _batch(url, [file_key, *(key for pack in files.values() for key in pack.values())])
    file_head = native_record(second[file_key][1])
    require(file_head["id"] == target and file_head["kind"] == "codegraph-file"
            and file_head["content"]["module_id"] == MODULE and owner["kind"] == "code-module",
            "wrong register graph pair")
    bindings = {"products": json.loads((root / "bindings/binding.json").read_bytes())}
    for peer, keys in files.items():
        pack = {k: second[key][1] for k, key in keys.items()}
        doc = verify_domain_pack(pack)
        require(doc["edition_sha256"] == editions[peer] and doc["domain"] == peer,
                "wrong route edition")
        bindings[peer] = json.loads(pack["bindings/binding.json"])
    routes = {f"{a}-to-{b}": route_health(bindings[a], bindings[b], purpose, wake)
              for a, b, purpose, wake in ROUTES}
    blob = _run("git", "rev-parse", f"{commit}:examples/landing-competence/conversion-register-b.json")
    report = reconcile([first[module], second[file_key]], blob.decode().strip())
    content = dict(format="products-claim-health/1", namespace=NAMESPACE, reference="main",
                   base=commit, peer_editions=editions, routes=routes, reconciliation=report,
                   **claim_replay(root))
    declaration = json.loads(Path(__file__).with_name("graph-flow-signals.json").read_bytes())
    require(declaration["content"]["witness"] == "products-claim-health", "wrong witness owner")
    sources = {**first, file_key: second[file_key]}
    require(_batch(url, list(sources)) == sources, "claim inputs moved during measurement")
    require(_run("git", "rev-parse", "HEAD").decode().strip() == commit, "Products commit moved")
    witness = dict(id=declaration["content"]["witness"], kind="products-claim-health", content=content,
                   basis=[f"{ns}:{key}@{version}" for (ns, key), (version, _) in sources.items()],
                   relations=[dict(relation="derived-from", target=n) for n in (MANIFEST, MODULE, target)])
    return [witness, declaration]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--membus-url", required=True)
    parser.add_argument("--commit", required=True)
    args = parser.parse_args()
    json.dump(publication_inputs(args.membus_url, args.commit), sys.stdout)
