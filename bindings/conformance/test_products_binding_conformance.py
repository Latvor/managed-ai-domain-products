"""Conformance vectors for the Products domain-binding/1 ports.

The ports are resolved from ``binding.json`` by file location under a private
package alias. Two real conversion registers from ``examples/landing-competence``
are observed through a read-only record handle that serves only the pinned
bytes. The vectors cover the SDK's ``validate-binding`` check, both real
observations, stale-schema refusal, identical replay and the import boundary.
"""

from __future__ import annotations

import ast
import hashlib
import importlib
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys

import pytest

from managed_ai_domain_sdk import contracts as sdk_contracts
from managed_ai_domain_sdk import ports as sdk_ports

BINDINGS = Path(__file__).resolve().parents[1]
ROOT = BINDINGS.parent
EXAMPLES = ROOT / "examples"
FIXTURES = Path(__file__).with_name("fixtures")
OBSERVATIONS = ("observation-a", "observation-b")
FORBIDDEN_ROOTS = ("coord_ecosystem", "managed_ai_information", "managed_ai_etl")


def load_binding(alias):
    """Resolve every port entry named by binding.json under a private package alias."""
    spec = importlib.util.spec_from_file_location(
        alias, BINDINGS / "__init__.py", submodule_search_locations=[str(BINDINGS)])
    package = importlib.util.module_from_spec(spec)
    sys.modules[alias] = package
    spec.loader.exec_module(package)
    manifest = json.loads((BINDINGS / "binding.json").read_bytes())
    entries = {}
    for name, port in manifest["ports"].items():
        path, symbol = sdk_contracts.parse_entry(port["entry"])
        module = importlib.import_module(".".join((alias, *Path(path).with_suffix("").parts[1:])))
        entries[name] = (module, getattr(module, symbol))
    common = importlib.import_module(alias + "._common")
    return manifest, entries, common


MANIFEST, PORTS, COMMON = load_binding("products_binding_conformance")


def fixture(name):
    return json.loads((FIXTURES / (name + ".json")).read_bytes())


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


class PinnedRecords:
    """Read-only record handle serving example files at version 1, plus explicit overrides."""

    def __init__(self, namespace, overrides=None):
        self.namespace = namespace
        self.overrides = dict(overrides or {})

    def read_record(self, namespace, key, version):
        if (namespace, key, version) in self.overrides:
            return self.overrides[(namespace, key, version)]
        if namespace != self.namespace or version != 1:
            return None
        path = (EXAMPLES / key).resolve()
        if EXAMPLES.resolve() not in path.parents or not path.is_file():
            return None
        return path.read_bytes()


def records_for(recorded, overrides=None):
    return PinnedRecords(recorded["source_cut"]["register"]["namespace"], overrides)


def step_result(recorded, proposal, **changes):
    register = recorded["source_cut"]["register"]
    text = (EXAMPLES / register["key"]).read_bytes().decode("utf-8")
    result = {
        "format": "products-claim-step-result/1",
        "proposal_digest": proposal.digest(),
        "step_id": "wording-gate",
        "status": "ok",
        "register_text": text,
    }
    return result | changes


def run_chain(recorded, ports=PORTS):
    observation = ports["intake"][1](recorded["source_cut"], records_for(recorded))
    proposal = ports["propose"][1](observation, None)
    verdict = ports["evidence"][1](step_result(recorded, proposal), proposal, None)
    publication = ports["publish"][1](verdict, None)
    return observation, proposal, verdict, publication


def test_sdk_validate_binding_passes_for_this_repository():
    report = sdk_ports.validate_binding(ROOT)
    assert report["errors"] == []
    assert report["passed"] is True
    assert report["pinned_by_domain_json"] is True
    assert report["domain"] == "products"
    domain_doc = json.loads((ROOT / "domain.json").read_bytes())
    assert domain_doc["binding"] == {
        "path": "bindings/binding.json",
        "sha256": hashlib.sha256((BINDINGS / "binding.json").read_bytes()).hexdigest(),
    }
    assert {name: port["status"] for name, port in report["ports"].items()} == dict.fromkeys(
        sdk_contracts.PORT_NAMES, "supported")
    assert sdk_contracts.validate_binding_document(MANIFEST)["ports"]["propose"]["compiler_backend"] \
        == "profiling-wrapper/1"

    completed = subprocess.run(
        [sys.executable, "-m", "managed_ai_domain_sdk", "validate-binding", str(ROOT)],
        capture_output=True, text=True, encoding="utf-8", check=False)
    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout)["passed"] is True


def test_manifest_agrees_with_the_port_modules():
    assert MANIFEST["domain"] == COMMON.DOMAIN
    assert MANIFEST["edition"] == COMMON.EDITION
    assert MANIFEST["conformance"] == "bindings/conformance/"
    assert tuple(MANIFEST["ports"]) == sdk_contracts.PORT_NAMES
    for name, port in MANIFEST["ports"].items():
        module, entry = PORTS[name]
        assert callable(entry)
        assert port["contract"] == sdk_contracts.PORT_CONTRACTS[name] == module.CONTRACT
    propose = MANIFEST["ports"]["propose"]
    assert propose["compiler"] == COMMON.COMPILER
    first, second, flow, assess = propose["capabilities"]
    operations = [first, second, assess]
    assert operations == list(PORTS["propose"][0].CAPABILITIES)
    check_integration(flow, MANIFEST["ports"])
    assert MANIFEST["ports"]["evidence"]["predicates"] == list(PORTS["evidence"][0].PREDICATES)
    assert MANIFEST["ports"]["publish"]["targets"] == [
        *PORTS["publish"][0].TARGETS.values(), "products-assertion"
    ]


@pytest.mark.parametrize("name", OBSERVATIONS)
def test_real_observation_reproduces_pinned_envelopes(name):
    recorded = fixture(name)
    register = recorded["source_cut"]["register"]
    raw = (EXAMPLES / register["key"]).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == register["sha256"]

    observation, proposal, verdict, publication = run_chain(recorded)
    expected = recorded["expected"]
    assert observation.complete is True
    assert observation.digest() == expected["observation"]
    assert proposal.digest() == expected["proposal"]
    assert proposal.plan.plan_digest() == expected["plan"]
    assert (verdict.outcome, verdict.digest()) == (expected["outcome"], expected["verdict"])
    assert (publication.target, publication.digest()) == (expected["target"], expected["publication"])

    assert proposal.observation_digest == observation.digest()
    assert proposal.compiler == MANIFEST["ports"]["propose"]["compiler"]
    assert [step.id for step in proposal.plan.steps] == ["read-register", "wording-gate"]
    assert proposal.plan.families() == {"tool:"}
    assert verdict.proposal_digest == proposal.digest()
    assert verdict.evidence_refs[0] == f"{observation.pins[0].ref}#{register['sha256']}"
    assert publication.verdict_digest == verdict.digest()


def test_two_real_observations_yield_distinct_envelopes():
    chains = [run_chain(fixture(name)) for name in OBSERVATIONS]
    for index in range(4):
        assert len({chain[index].digest() for chain in chains}) == 2
    assert len({chain[1].plan.plan_digest() for chain in chains}) == 2
    assert [chain[2].outcome for chain in chains] == ["contradicts", "supports"]
    assert [chain[3].target for chain in chains] == ["claim-wording-findings", "qualified-claim-register"]


def test_identical_input_replays_byte_equal():
    _, fresh, _ = load_binding("products_binding_conformance_replay")
    for name in OBSERVATIONS:
        first = run_chain(fixture(name))
        again = run_chain(fixture(name))
        reloaded = run_chain(fixture(name), fresh)
        wire = [[canonical(envelope.to_dict()) for envelope in chain] for chain in (first, again, reloaded)]
        assert wire[0] == wire[1] == wire[2]


def test_wire_forms_are_accepted_like_envelopes():
    recorded = fixture("observation-b")
    observation, proposal, verdict, publication = run_chain(recorded)
    propose, verify, project = PORTS["propose"][1], PORTS["evidence"][1], PORTS["publish"][1]
    assert propose(observation.to_dict()).digest() == proposal.digest()
    assert verify(step_result(recorded, proposal), proposal.to_dict()).digest() == verdict.digest()
    assert project(verdict.to_dict()).digest() == publication.digest()


def test_stale_schemas_are_refused():
    recorded = fixture("observation-a")
    observe, propose = PORTS["intake"][1], PORTS["propose"][1]
    verify, project = PORTS["evidence"][1], PORTS["publish"][1]
    source = recorded["source_cut"]
    stale = COMMON.StaleSchema

    with pytest.raises(stale):
        observe(source | {"format": "products-claim-register-cut/0"}, records_for(recorded))
    register = json.loads((EXAMPLES / source["register"]["key"]).read_bytes())
    old_bytes = json.dumps(register | {"format": "conversion-register/0"}).encode()
    old_pin = source["register"] | {"sha256": hashlib.sha256(old_bytes).hexdigest()}
    old_key = (old_pin["namespace"], old_pin["key"], old_pin["version"])
    with pytest.raises(stale):
        observe(source | {"register": old_pin}, records_for(recorded, {old_key: old_bytes}))

    observation, proposal, verdict, _ = run_chain(recorded)
    with pytest.raises(stale):
        propose(observation.to_dict() | {"contract": "observation-envelope/0"})
    old_plan = proposal.to_dict()
    old_plan["plan"] = old_plan["plan"] | {"edition": "managed-ai-plan-ir/0"}
    with pytest.raises(stale):
        verify(step_result(recorded, proposal), old_plan)
    with pytest.raises(stale):
        verify(step_result(recorded, proposal), proposal.to_dict() | {"contract": "plan-proposal/0"})
    with pytest.raises(stale):
        verify(step_result(recorded, proposal, format="products-claim-step-result/0"), proposal)
    with pytest.raises(stale):
        project(verdict.to_dict() | {"contract": "evidence-verdict/0"})

    errors, _ = sdk_contracts.binding_errors(MANIFEST | {"format": "domain-binding/0"})
    assert errors and "format must be 'domain-binding/1'" in errors


def test_unreadable_tampered_or_unanswered_inputs_are_refused():
    recorded = fixture("observation-a")
    observe, propose = PORTS["intake"][1], PORTS["propose"][1]
    verify, project = PORTS["evidence"][1], PORTS["publish"][1]
    source = recorded["source_cut"]
    refusal = COMMON.BindingRefusal

    missing = observe(source | {"register": source["register"] | {"version": 2}}, records_for(recorded))
    assert missing.complete is False and missing.incomplete_reason
    with pytest.raises(refusal, match="incomplete observation"):
        propose(missing)
    with pytest.raises(refusal, match="read_record"):
        observe(source, None)
    key = tuple(source["register"][field] for field in ("namespace", "key", "version"))
    with pytest.raises(refusal, match="differ from their pin"):
        observe(source, records_for(recorded, {key: b"{}"}))

    _, proposal, _, _ = run_chain(recorded)
    with pytest.raises(refusal, match="another proposal"):
        verify(step_result(recorded, proposal, proposal_digest="0" * 64), proposal)
    with pytest.raises(refusal, match="differs from the pinned input"):
        verify(step_result(recorded, proposal, register_text="{}"), proposal)
    with pytest.raises(refusal, match="wording-gate"):
        verify(step_result(recorded, proposal, step_id="read-register"), proposal)
    failed = verify(step_result(recorded, proposal, status="failed"), proposal)
    assert failed.outcome == "insufficient" and failed.evidence_refs == ()
    with pytest.raises(refusal, match="not publishable"):
        project(failed)


def test_intake_propose_evidence_returns_verdict_for_unhashable_claim_id_and_basis():
    recorded = fixture("observation-b")
    observe, propose, verify = PORTS["intake"][1], PORTS["propose"][1], PORTS["evidence"][1]
    base_reg = json.loads((EXAMPLES / recorded["source_cut"]["register"]["key"]).read_bytes())

    for label, mutate, expected_code in (
        ("list-claim-id", lambda d: d["claims"][0].__setitem__("claim_id", ["peak-throughput"]), "register-invalid"),
        ("list-basis", lambda d: d["claims"][1].__setitem__("basis", [["peak-throughput"]]), "projection-basis-missing"),
    ):
        reg = json.loads(json.dumps(base_reg))
        mutate(reg)
        raw = canonical(reg)
        pin = recorded["source_cut"]["register"] | {"sha256": hashlib.sha256(raw).hexdigest()}
        key = (pin["namespace"], pin["key"], pin["version"])
        source = recorded["source_cut"] | {"register": pin}
        obs = observe(source, records_for(recorded, {key: raw}))
        assert obs.complete is True, label
        prop = propose(obs, None)
        verdict = verify(step_result(recorded, prop, register_text=raw.decode("utf-8")), prop, None)
        assert verdict.outcome == "contradicts", label
        assert any(ref.startswith(f"smell:{expected_code}:") for ref in verdict.evidence_refs), label


def test_evidence_refuses_foreign_proposals_and_non_register_pins():
    recorded = fixture("observation-b")
    _, proposal, _, _ = run_chain(recorded)
    verify = PORTS["evidence"][1]
    refusal, stale = COMMON.BindingRefusal, COMMON.StaleSchema

    # Foreign compiler / scope / registration_ref / steps must be refused.
    foreign_compiler = proposal.to_dict() | {"compiler": "other-wrapper/1@schema-0000000000000000"}
    with pytest.raises(refusal, match="unexpected compiler"):
        verify(step_result(recorded, proposal), foreign_compiler)

    bad_scope_plan = {k: v for k, v in proposal.to_dict()["plan"].items() if k != "replay_key"} | {"scope": "other_scope"}
    bad_scope_ir = sdk_contracts.PlanIR.from_dict(bad_scope_plan)
    bad_scope_prop = sdk_contracts.PlanProposal(
        domain_id=proposal.domain_id,
        compiler=proposal.compiler,
        plan=bad_scope_ir,
        observation_digest=proposal.observation_digest,
    ).validate()
    with pytest.raises(refusal, match="scope"):
        verify(step_result(recorded, bad_scope_prop), bad_scope_prop)

    bad_reg_plan = {k: v for k, v in proposal.to_dict()["plan"].items() if k != "replay_key"} | {"registration_ref": "domain-binding:products@99"}
    bad_reg_ir = sdk_contracts.PlanIR.from_dict(bad_reg_plan)
    bad_reg_prop = sdk_contracts.PlanProposal(
        domain_id=proposal.domain_id,
        compiler=proposal.compiler,
        plan=bad_reg_ir,
        observation_digest=proposal.observation_digest,
    ).validate()
    with pytest.raises(refusal, match="registration_ref"):
        verify(step_result(recorded, bad_reg_prop), bad_reg_prop)

    # Non-register / stale-format pin must raise StaleSchema rather than emit contradicts findings.
    non_register_raw = canonical({"format": "other-document/1", "claims": []})
    non_reg_pin = recorded["source_cut"]["register"] | {
        "sha256": hashlib.sha256(non_register_raw).hexdigest(),
    }
    non_reg_plan_dict = {k: v for k, v in proposal.to_dict()["plan"].items() if k != "replay_key"} | {"inputs": [non_reg_pin]}
    non_reg_plan = sdk_contracts.PlanIR.from_dict(non_reg_plan_dict)
    non_reg_prop = sdk_contracts.PlanProposal(
        domain_id=proposal.domain_id,
        compiler=proposal.compiler,
        plan=non_reg_plan,
        observation_digest=proposal.observation_digest,
    ).validate()
    with pytest.raises(stale, match="register format"):
        verify(
            step_result(recorded, non_reg_prop, register_text=non_register_raw.decode("utf-8")),
            non_reg_prop,
        )


def test_publish_admission_invariants_and_qualification_payload():
    publish_mod, project = PORTS["publish"]
    refusal = COMMON.BindingRefusal

    for name in OBSERVATIONS:
        _, _, verdict, publication = run_chain(fixture(name))
        payload = publish_mod.qualification_payload(verdict)
        assert payload["format"] == COMMON.QUALIFICATION_FORMAT
        assert payload["verdict_digest"] == verdict.digest()
        assert COMMON.digest(payload) == publication.payload_digest

    _, _, supports_verdict, _ = run_chain(fixture("observation-b"))
    _, _, contradicts_verdict, _ = run_chain(fixture("observation-a"))
    pin_ref = supports_verdict.evidence_refs[0]

    with pytest.raises(refusal, match="wording-gate"):
        project(supports_verdict.to_dict() | {"step_id": "read-register"})
    with pytest.raises(refusal, match="must cite evidence"):
        project(supports_verdict.to_dict() | {"evidence_refs": []})
    with pytest.raises(refusal, match="evidence_refs"):
        project(supports_verdict.to_dict() | {"evidence_refs": ["not-a-pin-ref"]})
    with pytest.raises(refusal, match="no wording smells"):
        project(supports_verdict.to_dict() | {"evidence_refs": [pin_ref, "smell:bad:detail"]})
    with pytest.raises(refusal, match="at least one wording smell"):
        project(contradicts_verdict.to_dict() | {"evidence_refs": [pin_ref]})
    with pytest.raises(refusal, match="smell records"):
        project(contradicts_verdict.to_dict() | {"evidence_refs": [pin_ref, "note:not-a-smell"]})


def test_binding_declarations_are_immutable():
    propose_module = PORTS["propose"][0]
    publish_module = PORTS["publish"][0]
    for cap in propose_module.CAPABILITIES:
        with pytest.raises(TypeError):
            cap["op"] = "tool:mutated"
    with pytest.raises(TypeError):
        publish_module.TARGETS["supports"] = "mutated-target"


def test_typed_envelopes_snapshot_iterators_and_mutable_containers():
    recorded = fixture("observation-a")
    observation, proposal, verdict, publication = run_chain(recorded)
    project = PORTS["publish"][1]
    qualification_payload = PORTS["publish"][0].qualification_payload
    refusal = COMMON.BindingRefusal

    # Typed EvidenceVerdict carrying a one-shot iterator must be snapshotted to a tuple
    # once before validation, yielding identical qualification payload and PublicationIntent.
    iter_verdict = sdk_contracts.EvidenceVerdict(
        domain_id=verdict.domain_id,
        proposal_digest=verdict.proposal_digest,
        step_id=verdict.step_id,
        predicate=verdict.predicate,
        outcome=verdict.outcome,
        evidence_refs=iter(verdict.evidence_refs),
    )
    snapshotted = COMMON.as_verdict(iter_verdict)
    assert isinstance(snapshotted.evidence_refs, tuple)
    assert snapshotted.evidence_refs == verdict.evidence_refs
    assert qualification_payload(snapshotted) == qualification_payload(verdict)
    assert project(snapshotted, None).digest() == publication.digest()

    # Directly passing a fresh iterator verdict into project() succeeds with identical digest.
    fresh_iter_verdict = sdk_contracts.EvidenceVerdict(
        domain_id=verdict.domain_id,
        proposal_digest=verdict.proposal_digest,
        step_id=verdict.step_id,
        predicate=verdict.predicate,
        outcome=verdict.outcome,
        evidence_refs=iter(verdict.evidence_refs),
    )
    assert project(fresh_iter_verdict, None).digest() == publication.digest()

    # Typed EvidenceVerdict carrying a mutable list is isolated from post-coercion mutation.
    caller_refs = list(verdict.evidence_refs)
    list_verdict = sdk_contracts.EvidenceVerdict(
        domain_id=verdict.domain_id,
        proposal_digest=verdict.proposal_digest,
        step_id=verdict.step_id,
        predicate=verdict.predicate,
        outcome=verdict.outcome,
        evidence_refs=caller_refs,
    )
    coerced_list = COMMON.as_verdict(list_verdict)
    caller_refs.clear()
    assert coerced_list.evidence_refs == verdict.evidence_refs
    assert project(coerced_list, None).digest() == publication.digest()

    # Bare string evidence_refs must fail closed instead of iterating single characters.
    with pytest.raises(refusal, match="sequence or iterable"):
        COMMON.as_verdict(verdict.to_dict() | {"evidence_refs": verdict.evidence_refs[0]})
    with pytest.raises(refusal, match="sequence or iterable"):
        COMMON.as_verdict(
            sdk_contracts.EvidenceVerdict(
                domain_id=verdict.domain_id,
                proposal_digest=verdict.proposal_digest,
                step_id=verdict.step_id,
                predicate=verdict.predicate,
                outcome=verdict.outcome,
                evidence_refs=verdict.evidence_refs[0],
            )
        )

    # Typed ObservationEnvelope carrying a one-shot pins iterator snapshots cleanly.
    iter_obs = sdk_contracts.ObservationEnvelope(
        domain_id=observation.domain_id,
        source_cut=observation.source_cut,
        pins=iter(observation.pins),
        payload_digest=observation.payload_digest,
        complete=observation.complete,
        incomplete_reason=observation.incomplete_reason,
    )
    coerced_obs = COMMON.as_observation(iter_obs)
    assert isinstance(coerced_obs.pins, tuple)
    assert coerced_obs.pins == observation.pins
    assert PORTS["propose"][1](coerced_obs, None).digest() == proposal.digest()


def _repo_module(name):
    path = ROOT / (name + ".py")
    return path if path.is_file() else None


def _imports(path):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=path.name)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node, alias.name
        elif isinstance(node, ast.ImportFrom) and not node.level:
            yield node, node.module or ""
    yield from ((node, None) for node in ast.walk(tree))


def test_bindings_reach_no_platform_internals_or_import_paths():
    """Walk bindings/ and every repository module it imports, transitively."""
    stdlib = set(sys.stdlib_module_names) - {"site", "runpy"}
    # Kept in parts so this scan does not match its own source: the test file is itself one of the sources it reads.
    path_variable = "".join(("PYTHON", "PATH"))
    sources = sorted(path for path in BINDINGS.rglob("*.py") if "__pycache__" not in path.parts)
    queue, seen, violations, repo_modules = list(sources), set(), [], set()
    while queue:
        path = queue.pop()
        if path in seen:
            continue
        seen.add(path)
        relative = path.relative_to(ROOT).as_posix()
        in_conformance = path.parent.name == "conformance"
        for node, name in _imports(path):
            if name is None:
                if (isinstance(node, ast.Attribute) and node.attr == "path"
                        and isinstance(node.value, ast.Name) and node.value.id == "sys"):
                    violations.append(f"{relative}:{node.lineno} reads or mutates the import path")
                if isinstance(node, ast.Constant) and node.value == path_variable:
                    violations.append(f"{relative}:{node.lineno} names the import path variable")
                continue
            top = name.split(".", 1)[0]
            if top in FORBIDDEN_ROOTS:
                violations.append(f"{relative}:{node.lineno} imports {name}")
            elif top == "managed_ai_domain_sdk":
                continue
            elif top in stdlib or (in_conformance and top in {"pytest", "bindings"}):
                continue
            elif (module := _repo_module(top)) is not None:
                repo_modules.add(top)
                queue.append(module)
            else:
                violations.append(f"{relative}:{node.lineno} imports unknown module {name}")
    assert violations == []
    assert repo_modules == {"products_claim_gate", "products_claim_wording", "products_page_reading"}


def test_binding_files_name_no_machine_location():
    machine = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/]{1,2}[A-Za-z]|[\\/](?:Users|home)[\\/][A-Za-z]")
    for path in sorted(BINDINGS.rglob("*")):
        if path.is_file() and path.suffix in {".py", ".json"} and "__pycache__" not in path.parts:
            assert not machine.search(path.read_text(encoding="utf-8")), path.relative_to(ROOT)


def check_integration(flow, ports):
    """Each receiver owns a separate mount with one graph-to-graph route."""
    assert (flow["contract"], flow["boundary"]) == ("graph-flow/v1", "Integration")
    destinations = {
        "business": "reconcile-offer",
        "writing": "verify-claim-wording",
        "research": "investigate-residual",
        "presentation": "verify-presentation-claims",
        "code-workflows": "assess-product-claims",
    }
    sources = {
        "business": ("commercial-profile", "verify-offer-claims"),
        "media": ("readback-evidence", "verify-rendered-claims"),
        "research": ("study-lineage", "verify-product-claims"),
        "presentation": ("presentation-probe-finding", "verify-product-claims"),
        "writing": ("writing-composition-proof", "verify-product-claims"),
        "code-workflows": ("code-multigraph-observation", "verify-product-claims"),
    }
    assert [e["route"]["to"]["graph"] for e in flow["emissions"]] == list(destinations)
    assert [r["route"] for r in flow["receivers"]] == [f"{src}-to-products" for src in sources]
    for emission in flow["emissions"]:
        assert (emission["source"], emission["outcome"], emission["destination"]) == (
            "prediction", "Clear", "integration")
        route = emission["route"]
        assert (route["kind"], route["ordinal"]) == ("graph-to-graph", 0)
        assert route["from"]["graph"] == route["origin"] == "products"
        destination = route["to"]["graph"]
        assert route["id"] == f"products-to-{destination}"
        assert route["to"]["purpose"] == route["wake"] == destinations[destination]
        assert route["to"]["members"] == [
            "products-qualified-claim-register", "products-qualified-claim-register-evidence"]
        assert route["forecaster"] != route["origin"]
        assert route["from"]["purpose"] in ports["publish"]["targets"]
        assert route["projection"] == route["from"]["members"] and not route["omissions"]
        joint, = route["obligations"]
        assert [p["id"] for p in joint["participants"]] == route["projection"]
        for member, role in zip(joint["participants"], ("publish", "evidence"), strict=True):
            # Existing graph routes bind only the original claim branch.
            native = dict(ports[role])
            if role == "publish":
                assert native["targets"][-1:] == ["products-assertion"]
                native["targets"] = native["targets"][:-1]
            else:
                assert native["predicates"][1:] == list(PORTS["evidence"][0].PREDICATES[1:])
                native["predicates"] = native["predicates"][:1]
            raw = json.dumps(native, sort_keys=True, separators=(",", ":")).encode()
            assert member["role"] == role and member["value"] == hashlib.sha256(raw).hexdigest()
    for receiver in flow["receivers"]:
        source = receiver["route"].removesuffix("-to-products")
        target, purpose = sources[source]
        port = receiver["port"]
        assert port["purpose"] == purpose
        assert port["members"] == [f"{source}-{target}", f"{source}-{target}-evidence"]
        assert (port["graph"], port["group"], port["role"]) == ("products", "intake", "receiver")
        joint, = receiver["obligations"]
        publication, evidence = joint["participants"]
        assert joint["id"] == f"preserve-{target}"
        assert (publication["id"], evidence["id"]) == (target, f"{target}-evidence")
        assert (publication["role"], evidence["role"]) == ("publish", "evidence")
        assert all(re.fullmatch("[0-9a-f]{64}", p["value"]) for p in (publication, evidence))
        assert joint["direction"] == "in" and joint["guard"] == evidence["id"]
        assert joint["alternative"] == "return-for-revision"
