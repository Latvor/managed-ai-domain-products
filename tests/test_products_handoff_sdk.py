"""Live parity of the Products domain-handoff adapter with the domain SDK's own contract classes.

The digests in test_products_handoff_adapter are pinned without the SDK. These two tests also
build the SDK's envelopes and publication intent from the same fixtures and compare. The whole
module is skipped, naming the missing import module, when the SDK cannot be imported.
"""

import importlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

contracts = pytest.importorskip("managed_ai_domain_sdk.contracts")

# The adapter's conformance module lives with the bindings and is not on the import path; load it by path.
_CONFORMANCE = Path(__file__).resolve().parents[1] / "bindings" / "conformance" / "test_products_handoff_adapter.py"
_spec = importlib.util.spec_from_file_location("products_handoff_adapter_conformance", _CONFORMANCE)
_adapter = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _adapter
_spec.loader.exec_module(_adapter)
BINDINGS, EXAMPLES, FIXTURES = _adapter.BINDINGS, _adapter.EXAMPLES, _adapter.FIXTURES
PRESENTATION_ROUTE, TENANT, WORKFLOW = _adapter.PRESENTATION_ROUTE, _adapter.TENANT, _adapter.WORKFLOW
H, d, emit_case, join_case, sha = _adapter.H, _adapter.d, _adapter.emit_case, _adapter.join_case, _adapter.sha


def test_observation_and_intent_match_live_sdk_envelopes():
    store, _, route, delivery = join_case()
    observation = H.receive(delivery, route=route, read=store.read).observation
    sdk_observation = contracts.ObservationEnvelope(
        domain_id=observation["domain_id"],
        source_cut=observation["source_cut"],
        pins=tuple(contracts.ObservationPin.from_dict(pin) for pin in observation["pins"]),
        payload_digest=observation["payload_digest"],
        complete=observation["complete"],
        incomplete_reason=observation["incomplete_reason"],
    ).validate()
    assert sdk_observation.to_dict() == observation
    assert sdk_observation.digest() == H.canonical_digest(observation)

    _, _, intent, _ = emit_case()
    sdk_intent = contracts.PublicationIntent(**{k: v for k, v in intent.items() if k != "contract"}).validate()
    assert sdk_intent.to_dict() == intent
    assert sdk_intent.digest() == H.intent_digest(intent)


def test_real_products_publication_leaves_as_a_pinned_edition():
    """The publish port's own intent for a real conversion register crosses unchanged."""
    alias = "products_binding_handoff_emit"
    spec = importlib.util.spec_from_file_location(
        alias, BINDINGS / "__init__.py", submodule_search_locations=[str(BINDINGS)])
    package = importlib.util.module_from_spec(spec)
    sys.modules[alias] = package
    spec.loader.exec_module(package)
    ports = {name: importlib.import_module(f"{alias}.{name}") for name in ("intake", "propose", "evidence", "publish")}

    recorded = json.loads((FIXTURES / "observation-b.json").read_bytes())
    register = recorded["source_cut"]["register"]
    raw = (EXAMPLES / register["key"]).read_bytes()

    class Records:
        def read_record(self, namespace, key, version):
            return raw if (namespace, key, version) == (register["namespace"], register["key"], 1) else None

    observation = ports["intake"].observe(recorded["source_cut"], Records())
    proposal = ports["propose"].propose(observation, None)
    result = {"format": "products-claim-step-result/1", "proposal_digest": proposal.digest(),
              "step_id": "wording-gate", "status": "ok", "register_text": raw.decode("utf-8")}
    verdict = ports["evidence"].verify(result, proposal, None)
    publication = ports["publish"].project(verdict, None)
    assert isinstance(publication, contracts.PublicationIntent)
    assert publication.digest() == recorded["expected"]["publication"]

    payload = {"format": "products-claim-qualification/1", "verdict": verdict.to_dict(),
               "verdict_digest": verdict.digest()}
    stored = json.dumps(payload, indent=1).encode("utf-8")
    edition = H.commit_edition(
        publication, stored=stored, authority="information:products",
        pin={"namespace": "products-claims", "key": publication.target, "version": 1, "sha256": sha(stored)},
        mode="immutable", schema="products-claim-qualification/1", evidence_grade="graded",
        causal_id=d("causal:landing-claims"), commit_receipt_digest=d("receipt:products-claims@1"))
    assert edition["intent_digest"] == publication.digest() == recorded["expected"]["publication"]
    route = H.OutboundRoute(
        **(vars(PRESENTATION_ROUTE) | {"accepted_schemas": ("products-claim-qualification/1",)}))
    envelope = H.handoff(edition, route, tenant_scope=TENANT, workflow_instance=WORKFLOW)
    assert envelope["inputs"][0]["edition"] == edition
