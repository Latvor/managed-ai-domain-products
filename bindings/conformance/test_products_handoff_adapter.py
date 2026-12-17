"""Conformance vectors for the Products ``domain-handoff/1`` adapter (both directions).

Receive: a pinned Business opportunity edition and a pinned Research graded
finding are delivered as ``domain-handoff/1`` envelopes and admitted into
Products intake with their causal ids, edition pins and upstream lineage kept.
Floating, mutable, tampered, mis-addressed, under-graded or unverified inputs are
refused; unreadable editions and open joins are held with a wake.

Emit: a Products ``publication-intent/1`` is bound to its committed edition and
fanned out to Business and Presentation routes with deterministic digests.

``GOLDEN`` holds digests computed independently by the SDK's ``domain-handoff/1``
contract (``CommittedEditionRef``, ``HandoffRoute``, ``CrossDomainHandoffEnvelope``,
``ObservationEnvelope``, ``PublicationIntent``) over these exact fixtures, so the
stdlib-only adapter is pinned to the SDK wire byte for byte. When the SDK is
importable, envelope parity is also re-checked live.
"""

from __future__ import annotations

import ast
import copy
import hashlib
import importlib
import importlib.util
import json
from pathlib import Path
import re
import sys

import pytest

BINDINGS = Path(__file__).resolve().parents[1]
ROOT = BINDINGS.parent
ADAPTER_PATH = BINDINGS / "handoff_adapter.py"
EXAMPLES = ROOT / "examples"
FIXTURES = Path(__file__).with_name("fixtures")


def load_adapter(alias):
    spec = importlib.util.spec_from_file_location(alias, ADAPTER_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[alias] = module
    spec.loader.exec_module(module)
    return module


H = load_adapter("products_handoff_adapter_under_test")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def d(label):
    """A deterministic stand-in digest for an opaque upstream fact."""
    return sha(label.encode("utf-8"))


RECEIVER_BINDING = d("domain-binding:products@1")
CAUSAL_OPPORTUNITY = d("causal:acme-opportunity-stream")
CAUSAL_FINDING = d("causal:audit-export-inquiry-stream")
TENANT, WORKFLOW = "tenant-acme", "wf-spec-0007"


class Store:
    """Read-only edition store: serves exactly the stored bytes at an exact version."""

    def __init__(self):
        self.records = {}
        self.reads = []

    def put(self, namespace, key, version, raw):
        self.records[(namespace, key, version)] = raw
        return {"namespace": namespace, "key": key, "version": version, "sha256": sha(raw)}

    def read(self, namespace, key, version):
        self.reads.append((namespace, key, version))
        return self.records.get((namespace, key, version))


def upstream_pin(namespace, key, version):
    return {"namespace": namespace, "key": key, "version": version, "sha256": d(f"{namespace}/{key}@{version}")}


def opportunity_payload(**changes):
    payload = {
        "schema": "business-opportunity/1",
        "opportunity_id": "opp-0017",
        "owner": "business:pipeline-desk",
        "customer_constraint": "procurement requires an on-premise audit export",
        "evidence_pins": [
            upstream_pin("business-evidence", "interviews/acme-2026-11", 3),
            upstream_pin("business-evidence", "crm/acme-renewal", 12),
        ],
        "pricing_notes": "private to Business; not in the granted projection",
    }
    return payload | changes


def finding_payload(**changes):
    payload = {
        "schema": "research-graded-finding/1",
        "finding_id": "fnd-0042",
        "assumption": "buyers accept a 24 hour audit export delay",
        "grade": "moderate",
        "polarity": "supports",
        "lineage": [
            upstream_pin("research-receipts", "discovery/audit-export", 2),
            upstream_pin("research-grading", "graded/audit-export", 1),
        ],
        "reviewer_notes": "private to Research",
    }
    return payload | changes


def committed(store, producer, payload, *, namespace, key, version, schema, grade, authority,
              causal, target, mode="immutable", raw=None):
    """A ``committed-edition-ref/1`` wire for `payload`, stored as non-canonical bytes."""
    raw = json.dumps(payload, indent=2).encode("utf-8") if raw is None else raw
    pin = store.put(namespace, key, version, raw)
    payload_digest = H.canonical_digest(payload)
    intent = {
        "contract": "publication-intent/1",
        "domain_id": producer,
        "expected_version": None,
        "labels": {},
        "payload_digest": payload_digest,
        "target": target,
        "verdict_digest": d(f"verdict:{key}"),
    }
    return {
        "authority": authority,
        "causal_id": causal,
        "commit_receipt_digest": d(f"receipt:{namespace}/{key}@{version}"),
        "contract": "committed-edition-ref/1",
        "evidence_grade": grade,
        "intent_digest": H.canonical_digest(intent),
        "mode": mode,
        "payload_digest": payload_digest,
        "pin": pin,
        "producer_domain_id": producer,
        "revision": None,
        "schema": schema,
        "target": target,
    }


def opportunity_edition(store, payload=None, **changes):
    options = dict(namespace="business-opportunities", key="opp-0017", version=5,
                   schema="business-opportunity/1", grade="graded", authority="information:business",
                   causal=CAUSAL_OPPORTUNITY, target="opportunity-register")
    options |= changes
    producer = options.pop("producer", "business")
    return committed(store, producer, payload or opportunity_payload(), **options)


def finding_edition(store, payload=None, **changes):
    options = dict(namespace="research-findings", key="fnd-0042", version=2,
                   schema="research-graded-finding/1", grade="graded",
                   authority="information:research", causal=CAUSAL_FINDING,
                   target="graded-findings")
    options |= changes
    producer = options.pop("producer", "research")
    return committed(store, producer, payload or finding_payload(), **options)


OPPORTUNITY_ROLE = H.InboundRole(
    role="opportunity",
    producers=("business",),
    accepted_schemas=("business-opportunity/1",),
    required_grade="graded",
    authorities=("information:business",),
    fields=("opportunity_id", "owner", "customer_constraint", "evidence_pins"),
    lineage_field="evidence_pins",
)
FINDING_ROLE = H.InboundRole(
    role="finding",
    producers=("research",),
    accepted_schemas=("research-graded-finding/1",),
    required_grade="graded",
    authorities=("information:research",),
    fields=("finding_id", "assumption", "grade", "polarity", "lineage"),
    lineage_field="lineage",
)


def opportunity_route(**changes):
    options = dict(route_id="business-opportunity-to-products", roles=(OPPORTUNITY_ROLE,),
                   receiver_binding=RECEIVER_BINDING)
    return H.InboundRoute(**(options | changes))


def finding_route(**changes):
    options = dict(route_id="research-finding-to-products", roles=(FINDING_ROLE,),
                   receiver_binding=RECEIVER_BINDING)
    return H.InboundRoute(**(options | changes))


def join_route(**changes):
    options = dict(route_id="spec-assumption-join", roles=(OPPORTUNITY_ROLE, FINDING_ROLE),
                   receiver_binding=RECEIVER_BINDING)
    return H.InboundRoute(**(options | changes))


def deliver(route, *inputs, **changes):
    """A ``domain-handoff/1`` wire on `route` carrying ``(role, edition[, adapter])`` inputs."""
    rows = sorted(
        ({"adapter": item[2] if len(item) > 2 else None, "edition": item[1], "role": item[0]}
         for item in inputs),
        key=lambda row: row["role"],
    )
    wire = {
        "causal_ids": sorted({row["edition"]["causal_id"] for row in rows}),
        "consumer_domain_id": "products",
        "contract": "domain-handoff/1",
        "inputs": rows,
        "projection_digest": route.projection_digest,
        "receiver_binding": route.receiver_binding,
        "route_id": route.route_id,
        "tenant_scope": TENANT,
        "workflow_instance": WORKFLOW,
    }
    return wire | changes


def opportunity_case():
    store = Store()
    edition = opportunity_edition(store)
    route = opportunity_route()
    return store, edition, route, deliver(route, ("opportunity", edition))


def finding_case():
    store = Store()
    edition = finding_edition(store)
    route = finding_route()
    return store, edition, route, deliver(route, ("finding", edition))


def join_case():
    store = Store()
    route = join_route()
    opportunity, finding = opportunity_edition(store), finding_edition(store)
    return store, (opportunity, finding), route, deliver(
        route, ("opportunity", opportunity), ("finding", finding))


# --- emit fixtures ---------------------------------------------------------

def spec_payload(opportunity_edition_pin):
    return {
        "format": "products-spec/1",
        "spec_id": "spec-0007",
        "opportunity": opportunity_edition_pin,
        "criteria": ["audit export is available on-premise", "export completes within 24 hours"],
        "assumptions": [{"id": "a1", "text": "buyers accept a 24 hour audit export delay"}],
    }


def spec_intent(payload, **changes):
    options = dict(target="product-spec", payload=payload, verdict_digest=d("verdict:spec-0007"),
                   expected_version=3, labels={"predicate": "spec-criteria", "outcome": "supports"})
    return H.publication_intent(**(options | changes))


def spec_commit(intent, stored, **changes):
    options = dict(
        stored=stored,
        authority="information:products",
        pin={"namespace": "products-specs", "key": "spec-0007", "version": 4, "sha256": sha(stored)},
        mode="immutable",
        schema="products-spec/1",
        evidence_grade="graded",
        causal_id=CAUSAL_OPPORTUNITY,
        commit_receipt_digest=d("receipt:products-specs/spec-0007@4"),
        revision=None,
    )
    return H.commit_edition(intent, **(options | changes))


BUSINESS_ROUTE = H.OutboundRoute(
    route_id="products-spec-to-business",
    consumer_domain_id="business",
    role="spec",
    accepted_schemas=("products-spec/1",),
    required_grade="graded",
    authorities=("information:products",),
    projection_digest=d("projection:business/spec-fields@1"),
    receiver_binding=d("domain-binding:business@1"),
)
PRESENTATION_ROUTE = H.OutboundRoute(
    route_id="products-spec-to-presentation",
    consumer_domain_id="presentation",
    role="release_spec",
    accepted_schemas=("products-spec/1", "products-spec/2"),
    required_grade="ungraded",
    authorities=("information:products",),
    projection_digest=d("projection:presentation/release-copy@1"),
    receiver_binding=d("domain-binding:presentation@1"),
)


def emit_case():
    store, opportunity, _, delivery = opportunity_case()
    payload = spec_payload(opportunity["pin"])
    stored = json.dumps(payload, indent=2).encode("utf-8")
    intent = spec_intent(payload)
    edition = spec_commit(intent, stored)
    return payload, stored, intent, edition


GOLDEN = {
    "emit.business.delivery_identity": "8c7132be146d050222be3a222dac437c35252602b05381f47f327a3ee07e7ddb",
    "emit.business.envelope": "53083399f078e9381c1ddf4ee207ecb9ca8d86b67f80b524902e0e63352877a2",
    "emit.business.route": "7c38b93f96444bba17f2f48a5aac664fb61f807667cf2efbeef35e0bf88162ca",
    "emit.edition": "ea68492c805602f929a2af1bdbfa6766f048f3a857de0e95912791e588474d7c",
    "emit.intent": "0bd2ea245e47602fc697380fe8920319a298070123911cf8ed17502c7410519a",
    "emit.presentation.delivery_identity": "e25f9e0823eb3a91e3d214c171d8b0d1de8d46326da0cdf2cd1c0d261ac3dcec",
    "emit.presentation.envelope": "a6ebcd3a34814d67a1aa71c6c4074b1490bc96dcb0d51b966871457521da7ed7",
    "emit.presentation.route": "4ffa2ff7f5f4810f159da50e62a2e6627a569140c4d399edc0012cc8ae2e470d",
    "finding.delivery_identity": "ceacc97f783a346385083efcb183a5b0db4f97d990374e7c7b110b93aa385939",
    "finding.editions": ["c1185fce32563686de32fa320646ce84c8e002c8119b5e5049ecb4fe90f0727e"],
    "finding.envelope": "51db12b2d0f17bd8d75745f2cb357a58d36ae34202cc2663bdaad6b133129916",
    "finding.intake": "7518859c443d1c405e363fdc2d4ef7395fe4856f5279fa12956432b8f6b843ee",
    "finding.observation": "4b22e0805cb0d17f29ff34f22d37c2f94d5cb10ffb9152a17e661193d1ab5de9",
    "finding.route": "e77dcd810454730f1705fc78408feaeb22b9e037419b3baa36a4a0a3e345322b",
    "join.delivery_identity": "cd4d22135d7ef6b780bd403b26f26341ce5faeb58f0cb662a1a502d7ff1ddcc5",
    "join.editions": [
        "c1185fce32563686de32fa320646ce84c8e002c8119b5e5049ecb4fe90f0727e",
        "bc631f8523feea4756c581c41e5ee34cc87e1f419a5f28f7be91ccecc4c4aa08",
    ],
    "join.envelope": "8d5b7f43009bcb2ba15bc21e62cd81512d8c99103e074342a321f6134b606f43",
    "join.intake": "1bdcf0d2003ab792d98e4c95e2ff2821eb17a425777906dfd0b747483fa2c7c2",
    "join.observation": "5fb1e1968767a060062b8acf69a1f82a3103047682b543a01e2accc41b543e47",
    "join.route": "4d37948f8e81b01fa53a93827c80f590c3a41bec9412c349e6cdb75c054e3bfd",
    "opportunity.delivery_identity": "5c5a0740598b5955ebfa8629a17a9c6b95127230d32661e5610929dd9ed0e594",
    "opportunity.editions": ["bc631f8523feea4756c581c41e5ee34cc87e1f419a5f28f7be91ccecc4c4aa08"],
    "opportunity.envelope": "212371e86bf89cf906bfd08abc5103122a9220c44af00715e860caa312dab46b",
    "opportunity.intake": "310f2950e48528c43864941a1c50c8d6d2b0a4bbd18afc060ea58e339c4ef3f4",
    "opportunity.observation": "01ae827176f989757eaebd40596a0160708c34124867a0d8848414272c846f1c",
    "opportunity.route": "44e46b3e9c93934f650a53a02cfac9c60713e537f802d4021b60cd2dd302f2b4",
}


# ---------------------------------------------------------------------------
# receive: Business or Research -> Products


def test_business_opportunity_is_admitted_with_causal_id_pins_and_lineage():
    store, edition, route, delivery = opportunity_case()
    result = H.receive(delivery, route=route, read=store.read)

    assert result.disposition == H.ADMITTED and result.admitted
    assert result.causal_ids == (CAUSAL_OPPORTUNITY,)
    intake = result.intake
    assert intake["format"] == "products-handoff-intake/1"
    assert intake["consumer_domain_id"] == "products"
    assert intake["causal_ids"] == [CAUSAL_OPPORTUNITY]
    assert intake["delivery_identity"] == result.delivery_identity
    assert intake["route"]["projection_digest"] == route.projection_digest
    (row,) = intake["inputs"]
    assert row["role"] == "opportunity"
    assert row["edition"] == edition
    assert row["edition"]["causal_id"] == CAUSAL_OPPORTUNITY
    assert row["projection"] == {k: opportunity_payload()[k] for k in sorted(OPPORTUNITY_ROLE.fields)}
    assert "pricing_notes" not in row["projection"]
    assert row["lineage"] == sorted(opportunity_payload()["evidence_pins"],
                                    key=lambda p: (p["namespace"], p["key"], p["version"], p["sha256"]))
    assert store.reads == [("business-opportunities", "opp-0017", 5)]

    observation = result.observation
    assert observation["contract"] == "observation-envelope/1"
    assert observation["domain_id"] == "products"
    assert observation["complete"] is True and observation["incomplete_reason"] == ""
    assert observation["pins"] == [edition["pin"]]
    assert observation["source_cut"] == f"domain-handoff/1:{result.delivery_identity}"
    assert observation["payload_digest"] == H.canonical_digest(intake)
    # Products projects different bytes, so the two payload digests differ.
    assert observation["payload_digest"] != edition["payload_digest"]


def test_research_graded_finding_is_admitted():
    store, edition, route, delivery = finding_case()
    result = H.receive(delivery, route=route, read=store.read)
    assert result.admitted
    (row,) = result.intake["inputs"]
    assert row["projection"]["polarity"] == "supports"
    assert "reviewer_notes" not in row["projection"]
    assert [pin["namespace"] for pin in row["lineage"]] == ["research-grading", "research-receipts"]
    assert result.causal_ids == (CAUSAL_FINDING,)
    assert result.observation["pins"] == [edition["pin"]]


def test_join_preserves_every_causal_id_and_pins_in_role_order():
    store, (opportunity, finding), route, delivery = join_case()
    result = H.receive(delivery, route=route, read=store.read)
    assert result.admitted
    assert result.causal_ids == tuple(sorted({CAUSAL_OPPORTUNITY, CAUSAL_FINDING}))
    assert [row["role"] for row in result.intake["inputs"]] == ["finding", "opportunity"]
    assert result.observation["pins"] == [finding["pin"], opportunity["pin"]]


def test_identical_delivery_replays_byte_equal_and_reloads_identically():
    fresh = load_adapter("products_handoff_adapter_replay")
    outputs = []
    for module in (H, H, fresh):
        store, _, _, delivery = join_case()
        route = module.InboundRoute(route_id="spec-assumption-join",
                                    roles=tuple(module.InboundRole(**vars(r)) for r in
                                                (OPPORTUNITY_ROLE, FINDING_ROLE)),
                                    receiver_binding=RECEIVER_BINDING)
        result = module.receive(copy.deepcopy(delivery), route=route, read=store.read)
        outputs.append((module.canonical_bytes(result.intake), module.canonical_bytes(result.observation)))
    assert outputs[0] == outputs[1] == outputs[2]


def test_two_distinct_real_inputs_yield_distinct_deliveries():
    a = opportunity_case()
    b_store = Store()
    b_edition = opportunity_edition(
        b_store, opportunity_payload(opportunity_id="opp-0018", customer_constraint="SAML only"),
        key="opp-0018", version=1, causal=d("causal:globex-opportunity-stream"))
    b = (b_store, b_edition, a[2], deliver(a[2], ("opportunity", b_edition)))
    results = [H.receive(case[3], route=case[2], read=case[0].read) for case in (a, b)]
    assert all(r.admitted for r in results)
    assert len({r.delivery_identity for r in results}) == 2
    assert len({r.observation["payload_digest"] for r in results}) == 2
    assert len({r.causal_ids for r in results}) == 2


def test_sdk_objects_with_to_dict_are_accepted_like_wire():
    store, _, route, delivery = opportunity_case()

    class Envelope:
        def to_dict(self):
            return copy.deepcopy(delivery)

    assert H.receive(Envelope(), route=route, read=store.read).intake == \
        H.receive(delivery, route=route, read=store.read).intake


@pytest.mark.parametrize("mode", ["head", "cursor", "latest", "mutable", None])
def test_floating_or_mutable_editions_are_refused(mode):
    store = Store()
    edition = opportunity_edition(store, mode=mode)
    route = opportunity_route()
    result = H.receive(deliver(route, ("opportunity", edition)), route=route, read=store.read)
    assert (result.disposition, result.code) == (H.REFUSED, "mutable-edition")
    assert result.intake is None and result.observation is None
    assert store.reads == []


@pytest.mark.parametrize("pin_change", [
    {"version": 0}, {"version": -1}, {"version": True}, {"version": "5"}, {"version": None},
    {"sha256": ""}, {"sha256": "A" * 64}, {"sha256": "latest"}, {"key": " "}, {"namespace": ""},
])
def test_unpinned_editions_are_refused(pin_change):
    store, edition, route, _ = opportunity_case()
    edition = edition | {"pin": edition["pin"] | pin_change}
    result = H.receive(deliver(route, ("opportunity", edition)), route=route, read=store.read)
    assert (result.disposition, result.code) == (H.REFUSED, "unpinned-edition")
    assert store.reads == []


def test_pin_with_missing_or_extra_fields_is_refused():
    store, edition, route, _ = opportunity_case()
    floating = edition | {"pin": {k: v for k, v in edition["pin"].items() if k != "version"}}
    extra = edition | {"pin": edition["pin"] | {"head": True}}
    for bad in (floating, extra):
        result = H.receive(deliver(route, ("opportunity", bad)), route=route, read=store.read)
        assert result.disposition == H.REFUSED and result.code == "contract"


def test_tampered_stored_bytes_are_refused():
    store, edition, route, delivery = opportunity_case()
    pin = edition["pin"]
    store.records[(pin["namespace"], pin["key"], pin["version"])] = json.dumps(
        opportunity_payload(customer_constraint="cloud is fine")).encode()
    result = H.receive(delivery, route=route, read=store.read)
    assert (result.disposition, result.code) == (H.REFUSED, "edition-digest")
    assert result.intake is None and result.observation is None


def test_newer_bytes_under_the_same_key_cannot_satisfy_the_pin():
    store, edition, route, delivery = opportunity_case()
    newer = json.dumps(opportunity_payload(owner="someone-else")).encode()
    store.put("business-opportunities", "opp-0017", 6, newer)
    del store.records[("business-opportunities", "opp-0017", 5)]
    result = H.receive(delivery, route=route, read=store.read)
    assert (result.disposition, result.code) == (H.HELD, "edition-unavailable")
    assert store.reads == [("business-opportunities", "opp-0017", 5)]


def test_edition_payload_digest_must_match_the_reread_payload():
    store, edition, route, _ = opportunity_case()
    forged = edition | {"payload_digest": H.canonical_digest(opportunity_payload(owner="x"))}
    result = H.receive(deliver(route, ("opportunity", forged)), route=route, read=store.read)
    assert (result.disposition, result.code) == (H.REFUSED, "payload-digest")


@pytest.mark.parametrize("raw", [b"not json", b'{"a": 1, "a": 2}', b'{"a": NaN}', b"\xff\xfe"])
def test_undecodable_editions_are_refused(raw):
    store = Store()
    route = opportunity_route()
    edition = opportunity_edition(store, raw=raw)
    result = H.receive(deliver(route, ("opportunity", edition)), route=route, read=store.read)
    assert (result.disposition, result.code) == (H.REFUSED, "edition-undecodable")


def test_unreadable_edition_is_held_with_a_wake_and_an_incomplete_observation():
    store, edition, route, delivery = opportunity_case()
    store.records.clear()
    result = H.receive(delivery, route=route, read=store.read)
    assert (result.disposition, result.code) == (H.HELD, "edition-unavailable")
    assert edition["pin"]["sha256"] in result.wake
    assert result.intake is None
    assert result.observation["complete"] is False
    assert result.observation["incomplete_reason"]
    assert result.observation["domain_id"] == "products"
    assert result.observation["pins"] == [edition["pin"]]
    assert result.causal_ids == (CAUSAL_OPPORTUNITY,)


def test_tamper_is_refused_even_when_another_role_is_unreadable():
    store, (opportunity, finding), route, delivery = join_case()
    del store.records[tuple(finding["pin"][k] for k in ("namespace", "key", "version"))]
    pin = opportunity["pin"]
    store.records[(pin["namespace"], pin["key"], pin["version"])] = b"{}"
    result = H.receive(delivery, route=route, read=store.read)
    assert (result.disposition, result.code) == (H.REFUSED, "edition-digest")


def test_open_join_is_held_naming_the_missing_role():
    store, (opportunity, _), route, _ = join_case()
    result = H.receive(deliver(route, ("opportunity", opportunity)), route=route, read=store.read)
    assert (result.disposition, result.code) == (H.HELD, "join-incomplete")
    assert "finding" in result.wake
    assert result.observation["complete"] is False
    assert result.intake is None


@pytest.mark.parametrize("causal_ids", [
    [], [CAUSAL_FINDING], [CAUSAL_OPPORTUNITY, CAUSAL_FINDING, d("invented")],
    sorted([CAUSAL_OPPORTUNITY, CAUSAL_FINDING], reverse=True), ["not-a-digest"],
])
def test_causal_ids_must_be_exactly_preserved(causal_ids):
    store, _, route, delivery = join_case()
    result = H.receive(delivery | {"causal_ids": causal_ids}, route=route, read=store.read)
    assert (result.disposition, result.code) == (H.REFUSED, "causal-id")


def test_edition_without_a_causal_id_is_refused():
    store, edition, route, _ = opportunity_case()
    result = H.receive(deliver(route, ("opportunity", edition | {"causal_id": ""}),
                               causal_ids=[d("x")]), route=route, read=store.read)
    assert (result.disposition, result.code) == (H.REFUSED, "causal-id")


@pytest.mark.parametrize("change", [
    {"consumer_domain_id": "presentation"},
    {"route_id": "some-other-route"},
    {"projection_digest": d("a wider field selection")},
    {"receiver_binding": d("domain-binding:products@0")},
])
def test_misaddressed_deliveries_are_refused(change):
    store, _, route, delivery = opportunity_case()
    result = H.receive(delivery | change, route=route, read=store.read)
    assert (result.disposition, result.code) == (H.REFUSED, "route-mismatch")


def test_field_selection_is_bound_into_the_route_projection_digest():
    wider = H.InboundRole(**(vars(OPPORTUNITY_ROLE) | {"fields": OPPORTUNITY_ROLE.fields + ("pricing_notes",)}))
    assert opportunity_route(roles=(wider,)).projection_digest != opportunity_route().projection_digest
    store, _, route, delivery = opportunity_case()
    result = H.receive(delivery, route=opportunity_route(roles=(wider,)), read=store.read)
    assert (result.disposition, result.code) == (H.REFUSED, "route-mismatch")


def test_unaccepted_producer_domain_is_refused():
    store = Store()
    route = opportunity_route()
    edition = opportunity_edition(store, producer="media")
    result = H.receive(deliver(route, ("opportunity", edition)), route=route, read=store.read)
    assert (result.disposition, result.code) == (H.REFUSED, "route-mismatch")


def test_unaccepted_authority_is_refused():
    store = Store()
    route = opportunity_route()
    edition = opportunity_edition(store, authority="information:shadow")
    result = H.receive(deliver(route, ("opportunity", edition)), route=route, read=store.read)
    assert (result.disposition, result.code) == (H.REFUSED, "authority")


def test_unaccepted_schema_edition_is_refused():
    store = Store()
    route = opportunity_route()
    edition = opportunity_edition(store, schema="business-opportunity/0")
    result = H.receive(deliver(route, ("opportunity", edition)), route=route, read=store.read)
    assert (result.disposition, result.code) == (H.REFUSED, "schema-edition")


def test_ungraded_discovery_receipt_cannot_pose_as_a_graded_finding():
    store = Store()
    route = finding_route()
    edition = finding_edition(store, grade="ungraded")
    result = H.receive(deliver(route, ("finding", edition)), route=route, read=store.read)
    assert (result.disposition, result.code) == (H.REFUSED, "evidence-grade")


def test_wire_shape_and_contract_edition_are_strict():
    store, _, route, delivery = opportunity_case()
    for bad, code in (
        (delivery | {"contract": "domain-handoff/0"}, "contract"),
        (delivery | {"extra": 1}, "contract"),
        ({k: v for k, v in delivery.items() if k != "tenant_scope"}, "contract"),
        (delivery | {"inputs": []}, "contract"),
        (delivery | {"tenant_scope": " padded "}, "contract"),
        ("not an envelope", "contract"),
    ):
        result = H.receive(bad, route=route, read=store.read)
        assert (result.disposition, result.code) == (H.REFUSED, code)
    stale = delivery | {"inputs": [delivery["inputs"][0] | {
        "edition": delivery["inputs"][0]["edition"] | {"contract": "committed-edition-ref/0"}}]}
    assert H.receive(stale, route=route, read=store.read).code == "contract"


def test_role_structure_is_strict():
    store, (opportunity, finding), route, delivery = join_case()
    unsorted = delivery | {"inputs": list(reversed(delivery["inputs"]))}
    assert H.receive(unsorted, route=route, read=store.read).code == "contract"
    duplicate = deliver(route, ("finding", finding), ("finding", finding))
    assert H.receive(duplicate, route=route, read=store.read).code == "duplicate-role"
    extra = deliver(route, ("finding", finding), ("opportunity", opportunity), ("rogue", finding))
    assert H.receive(extra, route=route, read=store.read).code == "route-mismatch"


def test_projection_requires_every_selected_field():
    store = Store()
    route = opportunity_route()
    payload = {k: v for k, v in opportunity_payload().items() if k != "owner"}
    edition = opportunity_edition(store, payload)
    result = H.receive(deliver(route, ("opportunity", edition)), route=route, read=store.read)
    assert (result.disposition, result.code) == (H.REFUSED, "projection")


@pytest.mark.parametrize("lineage", [
    [{"namespace": "business-evidence", "key": "crm/acme", "version": 0, "sha256": d("x")}],
    [{"namespace": "business-evidence", "key": "crm/acme", "version": 2}],
    [{"namespace": "business-evidence", "key": "crm/acme", "version": 2, "sha256": "head"}],
    "business-evidence/crm/acme@latest",
])
def test_floating_upstream_lineage_is_refused(lineage):
    store = Store()
    route = opportunity_route()
    edition = opportunity_edition(store, opportunity_payload(evidence_pins=lineage))
    result = H.receive(deliver(route, ("opportunity", edition)), route=route, read=store.read)
    assert result.disposition == H.REFUSED
    assert result.code in {"unpinned-edition", "contract"}


ADAPTER = H.AdapterRef(
    adapter_id="products.research-finding-adapter-v1",
    edition="1",
    manifest_digest=d("adapter-manifest"),
    from_schema="research-graded-finding/0",
    to_schema="research-graded-finding/1",
    from_grade="graded",
    to_grade="graded",
    verification_digest=d("adapter-verification"),
)


def _upgrade(edition, payload):
    return {**payload, "schema": "research-graded-finding/1", "polarity": payload["stance"]}


def adapter_case(implementation=_upgrade, verified=(ADAPTER,), adapter=ADAPTER):
    store = Store()
    payload = {k: v for k, v in finding_payload(schema="research-graded-finding/0").items()
               if k != "polarity"} | {"stance": "supports"}
    edition = finding_edition(store, payload, schema="research-graded-finding/0")
    implementations = {ADAPTER.digest(): implementation} if implementation else {}
    route = finding_route(verified_adapters=verified,
                          adapters=implementations if verified else {})
    return store, route, deliver(route, ("finding", edition, adapter.to_wire()))


def test_verified_adapter_bridges_a_schema_gap_deterministically():
    store, route, delivery = adapter_case()
    result = H.receive(delivery, route=route, read=store.read)
    assert result.admitted
    (row,) = result.intake["inputs"]
    assert row["adapter"] == ADAPTER.to_wire()
    assert row["projection"]["polarity"] == "supports"
    assert row["adapted_payload_digest"] == H.canonical_digest(
        _upgrade(None, json.loads(store.read(*next(iter(store.records))))))


def test_unverified_or_missing_adapters_are_refused():
    store, route, delivery = adapter_case(verified=())
    assert H.receive(delivery, route=route, read=store.read).code == "unverified-adapter"
    store, route, delivery = adapter_case(implementation=None)
    assert H.receive(delivery, route=route, read=store.read).code == "unverified-adapter"
    with pytest.raises(H.HandoffRefused, match="unverified-adapter"):
        finding_route(adapters={d("unlisted"): _upgrade}).validate()


def test_nondeterministic_or_mutating_adapters_are_refused():
    calls = []

    def drifting(edition, payload):
        calls.append(1)
        return _upgrade(edition, payload) | {"call": len(calls)}

    def mutating(edition, payload):
        payload["stance"] = "contradicts"
        return _upgrade(edition, payload)

    for implementation in (drifting, mutating):
        store, route, delivery = adapter_case(implementation=implementation)
        result = H.receive(delivery, route=route, read=store.read)
        assert (result.disposition, result.code) == (H.REFUSED, "adapter-nondeterministic")


def test_redelivery_is_a_replay_and_changed_content_is_a_conflict():
    store, edition, route, delivery = opportunity_case()
    assert H.reconcile_redelivery(delivery, copy.deepcopy(delivery)) == "replay"
    other_workflow = delivery | {"workflow_instance": "wf-spec-0008"}
    assert H.reconcile_redelivery(delivery, other_workflow) == "distinct"
    changed = deliver(route, ("opportunity", edition | {"commit_receipt_digest": d("other receipt")}))
    with pytest.raises(H.HandoffRefused) as refused:
        H.reconcile_redelivery(delivery, changed)
    assert refused.value.code == "replay-conflict"


def test_route_definitions_are_validated():
    with pytest.raises(H.HandoffRefused, match="route-mismatch"):
        opportunity_route(roles=(H.InboundRole(**(vars(OPPORTUNITY_ROLE) | {"producers": ("code",)})),)).validate()
    with pytest.raises(H.HandoffRefused, match="projection"):
        opportunity_route(roles=(H.InboundRole(**(vars(OPPORTUNITY_ROLE) | {"lineage_field": "x"})),)).validate()
    with pytest.raises(H.HandoffRefused, match="duplicate-role"):
        opportunity_route(roles=(OPPORTUNITY_ROLE, OPPORTUNITY_ROLE)).validate()
    with pytest.raises(H.HandoffRefused, match="route-mismatch"):
        opportunity_route(receiver_binding="binding.json").validate()
    store, _, route, delivery = opportunity_case()
    result = H.receive(delivery, route=opportunity_route(receiver_binding="x"), read=store.read)
    assert result.disposition == H.REFUSED and result.causal_ids == ()


def test_route_can_pin_the_real_products_binding_edition():
    binding = sha((BINDINGS / "binding.json").read_bytes())
    route = opportunity_route(receiver_binding=binding).validate()
    store = Store()
    edition = opportunity_edition(store)
    result = H.receive(deliver(route, ("opportunity", edition)), route=route, read=store.read)
    assert result.admitted and result.intake["route"]["receiver_binding"] == binding


# ---------------------------------------------------------------------------
# emit: Products -> Business or Presentation


def test_products_intent_is_pinned_and_canonical():
    payload, stored, intent, edition = emit_case()
    assert intent["domain_id"] == "products"
    assert intent["contract"] == "publication-intent/1"
    assert intent["payload_digest"] == H.canonical_digest(payload)
    assert list(intent["labels"]) == sorted(intent["labels"])
    assert H.intent_digest(intent) == H.canonical_digest(intent)

    assert edition["producer_domain_id"] == "products"
    assert edition["intent_digest"] == H.intent_digest(intent)
    assert edition["payload_digest"] == intent["payload_digest"]
    assert edition["pin"] == {"namespace": "products-specs", "key": "spec-0007", "version": 4,
                              "sha256": sha(stored)}
    assert edition["causal_id"] == CAUSAL_OPPORTUNITY
    assert edition["mode"] == "immutable"
    # Stored bytes and canonical payload are separately pinned.
    assert edition["pin"]["sha256"] != edition["payload_digest"]


def test_emit_is_deterministic_across_calls_and_reloads():
    fresh = load_adapter("products_handoff_adapter_emit_replay")
    first, second = emit_case(), emit_case()
    assert H.canonical_bytes(first[3]) == H.canonical_bytes(second[3])
    reloaded = fresh.commit_edition(
        fresh.publication_intent(target="product-spec", payload=first[0],
                                 verdict_digest=d("verdict:spec-0007"), expected_version=3,
                                 labels={"outcome": "supports", "predicate": "spec-criteria"}),
        stored=first[1], authority="information:products",
        pin={"namespace": "products-specs", "key": "spec-0007", "version": 4, "sha256": sha(first[1])},
        mode="immutable", schema="products-spec/1", evidence_grade="graded",
        causal_id=CAUSAL_OPPORTUNITY, commit_receipt_digest=d("receipt:products-specs/spec-0007@4"))
    assert fresh.canonical_bytes(reloaded) == H.canonical_bytes(first[3])
    fan = [H.fan_out(e[3], [PRESENTATION_ROUTE, BUSINESS_ROUTE], tenant_scope=TENANT,
                     workflow_instance=WORKFLOW) for e in (first, second)]
    assert [H.canonical_bytes(v) for v in fan[0].values()] == [H.canonical_bytes(v) for v in fan[1].values()]


@pytest.mark.parametrize("change, code", [
    ({"pin": {"namespace": "products-specs", "key": "spec-0007", "version": 0, "sha256": "0" * 64}},
     "unpinned-edition"),
    ({"pin": {"namespace": "products-specs", "key": "spec-0007", "version": 4}}, "contract"),
    ({"mode": "head"}, "mutable-edition"),
    ({"causal_id": ""}, "causal-id"),
    ({"evidence_grade": "proven"}, "evidence-grade"),
    ({"authority": ""}, "authority"),
    ({"commit_receipt_digest": "pending"}, "contract"),
    ({"stored": b"{}"}, "edition-digest"),
])
def test_commit_edition_fails_closed(change, code):
    payload, stored, intent, _ = emit_case()
    change = dict(change)
    committed_bytes = change.pop("stored", stored)
    change.setdefault("pin", {"namespace": "products-specs", "key": "spec-0007", "version": 4,
                              "sha256": sha(stored)})
    with pytest.raises(H.HandoffRefused) as refused:
        spec_commit(intent, committed_bytes, **change)
    assert refused.value.code == code


def test_committed_bytes_must_decode_to_the_intent_payload():
    payload, stored, intent, _ = emit_case()
    other = json.dumps(payload | {"spec_id": "spec-0008"}).encode()
    with pytest.raises(H.HandoffRefused) as refused:
        spec_commit(intent, other, pin={"namespace": "products-specs", "key": "spec-0007",
                                        "version": 4, "sha256": sha(other)})
    assert refused.value.code == "payload-digest"


def test_commit_must_follow_the_guarded_expected_version():
    payload, stored, intent, _ = emit_case()
    with pytest.raises(H.HandoffRefused) as refused:
        spec_commit(intent, stored, pin={"namespace": "products-specs", "key": "spec-0007",
                                         "version": 3, "sha256": sha(stored)})
    assert refused.value.code == "intent-mismatch"


def test_only_products_intents_and_editions_leave_through_the_adapter():
    payload, stored, intent, edition = emit_case()
    with pytest.raises(H.HandoffRefused) as refused:
        spec_commit(intent | {"domain_id": "business"}, stored)
    assert refused.value.code == "intent-mismatch"
    with pytest.raises(H.HandoffRefused) as refused:
        H.handoff(edition | {"producer_domain_id": "research"}, BUSINESS_ROUTE,
                  tenant_scope=TENANT, workflow_instance=WORKFLOW)
    assert refused.value.code == "intent-mismatch"
    with pytest.raises(H.HandoffRefused, match="contract"):
        H.publication_intent(target="product-spec", payload={"x": float("nan")},
                             verdict_digest=d("v"))
    with pytest.raises(H.HandoffRefused, match="contract"):
        spec_commit(intent | {"contract": "publication-intent/0"}, stored)


def test_fan_out_reaches_business_and_presentation_with_causal_id_preserved():
    payload, stored, intent, edition = emit_case()
    results = H.fan_out(edition, [PRESENTATION_ROUTE, BUSINESS_ROUTE], tenant_scope=TENANT,
                        workflow_instance=WORKFLOW)
    assert list(results) == ["products-spec-to-business", "products-spec-to-presentation"]
    for route in (BUSINESS_ROUTE, PRESENTATION_ROUTE):
        envelope = results[route.route_id]
        assert envelope["contract"] == "domain-handoff/1"
        assert envelope["consumer_domain_id"] == route.consumer_domain_id
        assert envelope["causal_ids"] == [CAUSAL_OPPORTUNITY]
        assert envelope["inputs"] == [{"adapter": None, "edition": edition, "role": route.role}]
        assert envelope["projection_digest"] == route.projection_digest
        assert envelope["receiver_binding"] == route.receiver_binding
        assert H.envelope_digest(envelope) == H.canonical_digest(envelope)
    identities = {H.delivery_identity(results[r.route_id]) for r in (BUSINESS_ROUTE, PRESENTATION_ROUTE)}
    assert len(identities) == 2


def test_fan_out_parks_an_incompatible_route_and_delivers_the_rest():
    payload, stored, intent, edition = emit_case()
    strict = H.OutboundRoute(**(vars(BUSINESS_ROUTE) | {"route_id": "products-spec-to-business-v2",
                                                         "accepted_schemas": ("products-spec/2",)}))
    verified_only = H.OutboundRoute(**(vars(PRESENTATION_ROUTE) | {"route_id": "verified-only",
                                                                   "required_grade": "verified"}))
    results = H.fan_out(edition, [strict, BUSINESS_ROUTE, verified_only],
                        tenant_scope=TENANT, workflow_instance=WORKFLOW)
    assert isinstance(results["products-spec-to-business"], dict)
    assert results["products-spec-to-business-v2"].code == "schema-edition"
    assert results["verified-only"].code == "evidence-grade"
    with pytest.raises(H.HandoffRefused, match="route-mismatch"):
        H.fan_out(edition, [BUSINESS_ROUTE, BUSINESS_ROUTE], tenant_scope=TENANT, workflow_instance=WORKFLOW)
    other_consumer = H.OutboundRoute(**(vars(BUSINESS_ROUTE) | {"route_id": "to-code",
                                                                 "consumer_domain_id": "code"}))
    assert H.fan_out(edition, [other_consumer], tenant_scope=TENANT,
                     workflow_instance=WORKFLOW)["to-code"].code == "route-mismatch"
    foreign = H.OutboundRoute(**(vars(BUSINESS_ROUTE) | {"authorities": ("information:shadow",)}))
    with pytest.raises(H.HandoffRefused, match="authority"):
        H.handoff(edition, foreign, tenant_scope=TENANT, workflow_instance=WORKFLOW)


def test_business_to_products_to_presentation_keeps_one_causal_stream():
    store, opportunity, route, delivery = opportunity_case()
    admitted = H.receive(delivery, route=route, read=store.read)
    assert admitted.admitted
    (causal,) = admitted.causal_ids
    (row,) = admitted.intake["inputs"]
    payload = spec_payload(row["edition"]["pin"])
    stored = json.dumps(payload).encode()
    edition = spec_commit(spec_intent(payload), stored, causal_id=causal,
                          pin={"namespace": "products-specs", "key": "spec-0007", "version": 4,
                               "sha256": sha(stored)})
    envelope = H.handoff(edition, PRESENTATION_ROUTE, tenant_scope=TENANT, workflow_instance=WORKFLOW)
    assert envelope["causal_ids"] == [CAUSAL_OPPORTUNITY] == list(delivery["causal_ids"])
    assert envelope["inputs"][0]["edition"]["pin"]["sha256"] == sha(stored)


# ---------------------------------------------------------------------------
# parity with the SDK domain-handoff/1 contract


def golden_values():
    """Digests this adapter computes over the fixtures, keyed like ``GOLDEN``."""
    values = {}
    for name, case in (("opportunity", opportunity_case), ("finding", finding_case), ("join", join_case)):
        store, _, route, delivery = case()
        result = H.receive(delivery, route=route, read=store.read)
        values[f"{name}.route"] = route.digest()
        values[f"{name}.envelope"] = H.envelope_digest(delivery)
        values[f"{name}.delivery_identity"] = result.delivery_identity
        values[f"{name}.observation"] = H.canonical_digest(result.observation)
        values[f"{name}.intake"] = result.observation["payload_digest"]
        values[f"{name}.editions"] = [H.canonical_digest(row["edition"]) for row in delivery["inputs"]]
    payload, stored, intent, edition = emit_case()
    values["emit.intent"] = H.intent_digest(intent)
    values["emit.edition"] = H.canonical_digest(edition)
    for route in (BUSINESS_ROUTE, PRESENTATION_ROUTE):
        envelope = H.handoff(edition, route, tenant_scope=TENANT, workflow_instance=WORKFLOW)
        values[f"emit.{route.consumer_domain_id}.route"] = route.digest()
        values[f"emit.{route.consumer_domain_id}.envelope"] = H.envelope_digest(envelope)
        values[f"emit.{route.consumer_domain_id}.delivery_identity"] = H.delivery_identity(envelope)
    return values


def test_digests_match_the_sdk_domain_handoff_contract():
    assert golden_values() == GOLDEN


def test_observation_and_intent_match_live_sdk_envelopes():
    contracts = pytest.importorskip("managed_ai_domain_sdk.contracts")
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
    contracts = pytest.importorskip("managed_ai_domain_sdk.contracts")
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


# ---------------------------------------------------------------------------
# isolation


def _adapter_tree():
    return ast.parse(ADAPTER_PATH.read_text(encoding="utf-8"), filename=ADAPTER_PATH.name)


def test_adapter_imports_only_the_standard_library():
    stdlib = set(sys.stdlib_module_names) - {"site", "runpy", "importlib", "subprocess", "os",
                                              "pathlib", "socket", "urllib", "http", "ctypes"}
    imported = []
    for node in ast.walk(_adapter_tree()):
        if isinstance(node, ast.Import):
            imported += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "relative imports reach other binding modules"
            imported.append(node.module or "")
    assert imported
    assert {name.split(".", 1)[0] for name in imported} <= stdlib | {"__future__"}


def test_adapter_neither_mutates_the_import_path_nor_loads_code_dynamically():
    # Kept in parts so this scan does not match its own source: the test file is itself one of the sources it reads.
    path_variable = "".join(("PYTHON", "PATH"))
    for node in ast.walk(_adapter_tree()):
        if isinstance(node, ast.Attribute):
            assert not (node.attr == "path" and isinstance(node.value, ast.Name) and node.value.id == "sys")
            assert node.attr not in {"modules", "meta_path", "path_hooks"}
        if isinstance(node, ast.Name):
            assert node.id not in {"__import__", "eval", "exec", "compile", "open", "globals"}
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            assert path_variable not in node.value


def test_adapter_source_names_no_machine_location_or_vertical_module():
    text = ADAPTER_PATH.read_text(encoding="utf-8")
    machine = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/]{1,2}[A-Za-z]|[\\/](?:Users|home)[\\/][A-Za-z]")
    assert not machine.search(text)
    for vertical in ("managed_ai_domain_business", "managed_ai_domain_research",
                     "managed_ai_domain_presentation", "managed_ai_domain_runtime",
                     "managed_ai_information", "coord_ecosystem", "products_"):
        assert f"import {vertical}" not in text and f"from {vertical}" not in text
