"""Unit, adversarial, and disposable-Membus tests for AuthenticatedProductsB3Receiver."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from managed_ai_domain_sdk.incidence import EDITION, digest, encode, occurrence
from managed_ai_domain_sdk.types import DomainSdkError, sha256_bytes
from managed_ai_information.core.backend_types import BackendRecord
from managed_ai_information.store import domain_api
from tools import graph_publication as pub

from products_b3 import DUTIES, STRUCTURE, evaluate
from products_incidence import (
    DECODER,
    PREFIX,
    WIRE,
    _pair,
    is_forbidden_basis_target,
    put_derived_incidence,
)
from signals.products_b3_receiver import (
    MANIFEST,
    NAMESPACE,
    SEMANTIC_INDEX,
    AuthenticatedProductsB3Receiver,
)
from signals.products_health import ROUTES

ROOT = Path(__file__).resolve().parents[1]
BASE_COMMIT = "a" * 40
NOW = datetime(2027, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def _seal(
    ident: str,
    kind: str,
    content: dict,
    *,
    basis=None,
    relations=None,
    active: bool = True,
    version: int = 10,
) -> BackendRecord:
    from managed_ai_information.store.protocol.edition_pins import STORE_FORMAT

    body = {
        "format": STORE_FORMAT,
        "id": ident,
        "kind": kind,
        "active": active,
        "revision": 1,
        "previous_object": None,
        "content": content,
        "basis": list(basis or []),
        "relations": list(relations or []),
        "retention": {"policy": "append-history"},
        "updated_at": NOW.isoformat(),
    }
    doc = dict(body, sha256=sha256_bytes(encode(body)))
    return BackendRecord(NAMESPACE, f"records/{ident}", encode(doc), version)


class _MemoryStore:
    def __init__(self, *, scoped: bool = True, token: str | None = "secret-token"):
        self.publication_namespaces = frozenset({NAMESPACE}) if scoped else frozenset()
        self._token = token
        self.records: dict[tuple[str, str], BackendRecord] = {}

    def put(self, namespace: str, key: str, value: bytes, version: int) -> BackendRecord:
        rec = BackendRecord(namespace, key, value, version)
        self.records[(namespace, key)] = rec
        return rec

    def get_record(self, namespace: str, key: str):
        return self.records.get((namespace, key))

    def prefix_page(self, namespace: str, prefix: str, *, after=None, limit: int = 128):
        rows = [
            SimpleNamespace(key=key.encode("utf-8"), value=rec.value, meta={"version": rec.version})
            for (ns, key), rec in sorted(self.records.items())
            if ns == namespace and key.startswith(prefix)
        ]
        return SimpleNamespace(records=rows[:limit], truncated=False, cursor=None)


def _make_fixture(
    store: _MemoryStore,
    *,
    stale_intent: bool = False,
    stale_basis: bool = False,
    empty_inventory: bool = False,
    assertion_active: bool = True,
    basis_target_id: str = "oulipoly-product-claim-v1",
    basis_target_kind: str = "product-claim",
    predicates: tuple[str, ...] = ("products.qualifies/1",),
):
    manifest_rec = _seal(
        MANIFEST,
        "codegraph-manifest",
        {
            "commit": BASE_COMMIT,
            "tree": "b" * 40,
            "scope": "main",
            "repo_name": "managed-ai-domain-products",
            "pending": [],
            "file_count": 42,
            "invariants": {
                "dangling": 0,
                "duplicate_pairs": 0,
                "reverse_pairs": 0,
                "lint": 0,
                "sccs": 0,
                "min_hub_reach": 1.0,
                "two_hop_reach": 1.0,
            },
        },
        version=100,
    )
    store.records[(NAMESPACE, manifest_rec.key)] = manifest_rec

    claim_source = _seal(
        basis_target_id,
        basis_target_kind,
        {"claim_id": "peak-throughput", "population": "latvor-main"},
        version=95,
    )
    store.records[(NAMESPACE, claim_source.key)] = claim_source

    source_occ = occurrence(claim_source, domain_api)
    basis_pin = dict(zip(EDITION, source_occ))
    if stale_basis:
        basis_pin["version"] = source_occ[2] - 1
    basis = [{
        **basis_pin,
        "role": "display_claim",
        "ordinal": 0,
        "locator": "/content/claim_id",
    }]
    active_assertion_rec = _seal(
        "products-assertion-main-qualifies-v1",
        "products-assertion",
        {
            "format": "products-assertion/1",
            "assertions": [
                {
                    "predicate_edition": pred,
                    "modality": "declared",
                    "effective_interval": {"from": "2027-01-01T00:00:00+00:00", "until": None},
                    "supersession_or_retraction": None,
                    "typed_parameters": {"unresolved": []},
                }
                for pred in predicates
            ],
            "groups": [],
        },
        basis=basis,
        active=True,
        version=110,
    )
    owner_occ = occurrence(active_assertion_rec, domain_api)
    if assertion_active:
        store.records[(NAMESPACE, active_assertion_rec.key)] = active_assertion_rec
    else:
        store.records[(NAMESPACE, active_assertion_rec.key)] = _seal(
            "products-assertion-main-qualifies-v1",
            "products-assertion",
            domain_api.native_record(active_assertion_rec.value)["content"],
            basis=basis,
            active=False,
            version=111,
        )

    registry = {
        "edition": 1,
        "entries": [{
            "index_id": SEMANTIC_INDEX,
            "owner_namespaces": [NAMESPACE],
            "shards": [NAMESPACE],
            "wire": WIRE,
            "decoder": DECODER,
        }],
    }
    reg_digest = digest(registry)
    store.put(NAMESPACE, f"{PREFIX}registry/{reg_digest}", encode(registry), 105)

    intent_ref = (
        f"managed-ai-domain-products@{'c' * 40}"
        if stale_intent else f"managed-ai-domain-products@{BASE_COMMIT}"
    )
    store.put(
        NAMESPACE,
        PREFIX + "intent",
        encode({"edition_ref": intent_ref, "intent": "products-assertion-main-qualifies-v1", "scope": "products/main"}),
        106,
    )
    store.put(NAMESPACE, PREFIX + "inventory", encode([] if empty_inventory else [owner_occ]), 111)

    p_src = store.put(NAMESPACE, f"{PREFIX}cut/nonce1/sources/0", b"sources-page", 112)
    p_own = store.put(NAMESPACE, f"{PREFIX}cut/nonce1/owners/0", b"owners-page", 113)
    p_dir = store.put(NAMESPACE, f"{PREFIX}cut/nonce1/directory/0", b"dir-page", 114)
    wm = {
        "state": "READY",
        "mode": "DUAL",
        "source_cut": 111,
        "registry_digest": reg_digest,
        "policy_digest": "d" * 64,
        "parity_digest": "e" * 64,
        "store_generation": "1",
        "index_cuts": {SEMANTIC_INDEX: {"position": 111, "complete_through": 111, "generation": "1"}},
        "uncovered": [],
        "source_inventory_root": {"count": 1, "digest": "1" * 64, "pages": [[p_src.key, p_src.version, sha256_bytes(p_src.value)]]},
        "owner_map_root": {"count": 1, "digest": "2" * 64, "pages": [[p_own.key, p_own.version, sha256_bytes(p_own.value)]]},
        "directory_root": {"count": 1, "digest": "3" * 64, "pages": [[p_dir.key, p_dir.version, sha256_bytes(p_dir.value)]]},
    }
    store.put(NAMESPACE, f"{PREFIX}watermark/scope-main", encode(wm), 115)

    declaration = json.loads((ROOT / "signals/graph-flow-signals.json").read_bytes())
    sources = {(NAMESPACE, manifest_rec.key): (manifest_rec.version, manifest_rec.value)}
    routes = {
        f"{a}-to-{b}": {
            "publication": True,
            "evidence": True,
            "offered": True,
            "receivers": 1,
            "reconciled": True,
            **({"ready": True} if "code-workflows" in (a, b) else {}),
        }
        for a, b, _, _ in ROUTES
    }
    content = {
        "format": "products-claim-health/1",
        "namespace": NAMESPACE,
        "reference": "main",
        "base": BASE_COMMIT,
        "cut_epoch": 54,
        "peer_editions": {p: f"{i:064x}" for i, p in enumerate(
            ("business", "media", "writing", "research", "presentation", "code-workflows"), start=1
        )},
        "qualified": {
            "claims": 3,
            "evidence_pinned": True,
            "findings": 0,
            "outcome": "supports",
            "publication_sha256": "1" * 64,
            "register_sha256": "2" * 64,
            "target": "qualified-claim-register",
        },
        "challenged": {
            "claims": 3,
            "evidence_pinned": True,
            "findings": 7,
            "outcome": "contradicts",
            "publication_sha256": "3" * 64,
            "register_sha256": "4" * 64,
            "target": "claim-wording-findings",
        },
        "conservation": {
            "ids": ["peak-throughput", "projected-week", "gate-check"],
            "preserved": True,
            "register": "2" * 64,
        },
        "reconciliation": {
            "verdict": "held",
            "reason": "agreement",
            "conflict": False,
            "matches_register": True,
            "pins": [{"id": "mod-1"}, {"id": "file-1"}],
        },
        "trial_findings": [],
        "routes": routes,
        "rendered": {
            "commit": "f" * 40,
            "verified": True,
            "source": {"id": "media-rendered-readback"},
            "manifest": {"id": MANIFEST},
            "emission": {"version": 500, "sha256": "5" * 64},
            "frames": [
                {"shot": "a", "matched": True, "native": "6" * 64, "retained": "6" * 64},
                {"shot": "b", "matched": True, "native": "7" * 64, "retained": "7" * 64},
            ],
        },
        "dev_handoff": {
            "carrier": "obligation-latvor-dev-handoff-outcomes-and-room-privacy-20261225",
            "linked": True,
            "owners": [
                {"owner": "repo-managed-ai-cloud", "linked": True, "status": "requested"},
                {"owner": "repo-managed-ai-coordination", "linked": True, "status": "requested"},
            ],
            "return_status": "partial",
            "receiver_status": "open",
        },
        "studies": {
            "discovered": 17,
            "covered": 17,
            "conditions": 644,
            "met": 441,
            "unmet": 203,
            "unmeasured": 0,
            "red": ["oulipoly-study-a"],
            "unknown": [],
            "verdict": "not met",
        },
        "operational": {
            "oulipoly-products": {
                "linked": True,
                "postings": 242,
                "postings_match": True,
                "handoffs": ["h1", "h2", "h3"],
                "drift": [],
            },
            "latvor-product": {
                "counts_match": True,
                "unlinked": [],
                "observation_linked": True,
                "postings": 42,
                "postings_match": True,
            },
            "oulipoly-products-ux": {
                "verdict": "not met",
                "conditions": 12,
                "met": 10,
                "unmet": ["ux-1"],
                "unmeasured": [],
                "owner_adverse": True,
            },
        },
        "research": {
            "Wave-392A": {
                "study": "oulipoly-research-studies:records/study-w392a@1",
                "challenge": "oulipoly-research-studies:records/challenge-w392a@2",
                "limits": ["Human evidence is absent here."],
            },
        },
        "tertiary": {
            "Wave-392A": {
                "accepts_advice": True,
                "accepts_delegation": True,
                "rejects_overreach": True,
                "rejects_reversal": True,
                "reader_comprehension": "unmeasured",
            },
            "Wave-276A": {
                "outcomes": {
                    "J1": "not met",
                    "J2": "not met",
                    "J3": "not known",
                    "J4": "not known",
                    "J5": "not known",
                    "J6": "met",
                    "J7": "not known",
                },
            },
            "Wave-297A": {
                "covered": 7,
                "drift": ["J1", "J2", "J3", "J4", "J5", "J6", "J7"],
                "open": ["J1", "J2", "J3", "J4", "J5", "J7"],
            },
        },
    }
    return content, sources, declaration


def test_unauthenticated_store_fails_closed():
    for store in (
        _MemoryStore(scoped=False, token="secret"),
        _MemoryStore(scoped=True, token=None),
        SimpleNamespace(publication_namespaces=frozenset({"repo-foreign"})),
    ):
        mem = _MemoryStore(scoped=True, token="secret")
        content, sources, declaration = _make_fixture(mem)
        receiver = AuthenticatedProductsB3Receiver("http://127.0.0.1:1", store, ROOT, now=NOW)
        assert receiver.authenticated is False
        inputs = receiver.inputs(content, sources, declaration)
        result = evaluate(inputs, authenticate=receiver.authenticate, certify=receiver.certify)
        assert result["use_status"] == "HOLD"
        assert all(row["status"] == "HOLD" for row in result["signals"].values())


def test_empty_or_deactivated_inventory_keeps_p1_to_p4_honestly_hold():
    for kwargs in ({"empty_inventory": True}, {"assertion_active": False}):
        store = _MemoryStore(scoped=True, token="secret")
        content, sources, declaration = _make_fixture(store, **kwargs)
        receiver = AuthenticatedProductsB3Receiver("http://127.0.0.1:1", store, ROOT, now=NOW)
        result = evaluate(
            receiver.inputs(content, sources, declaration),
            authenticate=receiver.authenticate,
            certify=receiver.certify,
        )
        statuses = {k: v["status"] for k, v in result["signals"].items()}
        assert statuses[STRUCTURE] == "PASS", kwargs
        for signal in DUTIES:
            assert statuses[signal] == "HOLD", (kwargs, signal, statuses[signal])
        assert result["use_status"] == "HOLD", kwargs


@pytest.mark.parametrize(
    "bad_id,bad_kind",
    [
        ("products-claim-health", "products-claim-health"),
        ("products-claim-health-v2", "products-claim-health-v2"),
        ("code-graph-health-witness-v2", "code-graph-health-witness-v2"),
        ("graph-flow-barriers", "graph-flow-barriers"),
        ("codegraph-main-manifest", "codegraph-manifest"),
        ("products-incidence-premise-v1", "synthetic-premise"),
        ("products-incidence-operand-v1", "synthetic-operand"),
        ("innocent-name", "products-claim-health"),
        ("innocent-name", "graph-health-witness"),
    ],
)
def test_forbidden_basis_targets_fail_closed_in_incidence_and_receiver(bad_id, bad_kind):
    assert is_forbidden_basis_target(bad_id, bad_kind) is True

    store = _MemoryStore(scoped=True, token="secret")
    content, sources, declaration = _make_fixture(
        store, basis_target_id=bad_id, basis_target_kind=bad_kind
    )

    # 1. products_incidence._pair rejects compiling any assertion wrapping a forbidden target.
    rec = store.get_record(NAMESPACE, f"records/{bad_id}")
    occ = occurrence(rec, domain_api)
    pin = {**dict(zip(EDITION, occ)), "role": "display_claim", "ordinal": 0, "locator": "/content/claim_id"}
    with pytest.raises(DomainSdkError, match="forbidden assertion basis target"):
        _pair(pin, store.get_record, domain_api)

    # 2. AuthenticatedProductsB3Receiver rejects it fail-closed (never graduates P4 to PASS!).
    receiver = AuthenticatedProductsB3Receiver("http://127.0.0.1:1", store, ROOT, now=NOW)
    out = evaluate(
        receiver.inputs(content, sources, declaration),
        authenticate=receiver.authenticate,
        certify=receiver.certify,
    )
    assert out["signals"]["b3-incidence-parity"]["status"] == "FAIL"
    for dim in "BCJVT":
        assert out["signals"][f"b3-P4-{dim}"]["status"] == "FAIL"
    assert out["use_status"] == "FAIL"


def test_honest_pass_fail_hold_partition_with_genuine_non_witness_assertions():
    # Only P4 (products.qualifies/1) has a genuine non-witness product claim assertion ingested;
    # P1, P2, and P3 have none and MUST all stay honestly HOLD.
    store = _MemoryStore(scoped=True, token="secret")
    content, sources, declaration = _make_fixture(store, predicates=("products.qualifies/1",))
    receiver = AuthenticatedProductsB3Receiver("http://127.0.0.1:1", store, ROOT, now=NOW)
    assert receiver.authenticated is True

    inputs = receiver.inputs(content, sources, declaration)
    result = evaluate(inputs, authenticate=receiver.authenticate, certify=receiver.certify)
    statuses = {k: v["status"] for k, v in result["signals"].items()}

    expected_pass = {
        STRUCTURE,
        "b3-incidence-parity",
        "b3-currency",
        "b3-P4-B",
        "b3-P4-C",
        "b3-P4-J",
        "b3-P4-T",
    }
    expected_fail = {"b3-P4-V"}
    expected_hold = set((*DUTIES, STRUCTURE)) - expected_pass - expected_fail

    assert {k for k, s in statuses.items() if s == "PASS"} == expected_pass
    assert {k for k, s in statuses.items() if s == "FAIL"} == expected_fail
    assert {k for k, s in statuses.items() if s == "HOLD"} == expected_hold
    assert result["use_status"] == "FAIL"
    assert "scope-main" in result["indexes"]
    assert receiver.guards, "receiver must record ReadVersion guards for live store reads"


def test_stale_incidence_intent_and_basis_hold_currency_never_fail():
    for kwargs in ({"stale_intent": True}, {"stale_basis": True}):
        store = _MemoryStore(scoped=True, token="secret")
        content, sources, declaration = _make_fixture(store, **kwargs)
        receiver = AuthenticatedProductsB3Receiver("http://127.0.0.1:1", store, ROOT, now=NOW)
        result = evaluate(
            receiver.inputs(content, sources, declaration),
            authenticate=receiver.authenticate,
            certify=receiver.certify,
        )
        assert result["signals"]["b3-currency"]["status"] == "HOLD", kwargs
        assert result["signals"]["b3-P4-T"]["status"] == "HOLD", kwargs
        assert result["signals"]["b3-incidence-parity"]["status"] == "PASS", kwargs


def test_planted_adverse_faults_fail_closed():
    # 1. Broken reconciliation -> b3_structure and b3-P4-B FAIL
    store = _MemoryStore()
    content, sources, declaration = _make_fixture(store)
    content["reconciliation"]["conflict"] = True
    receiver = AuthenticatedProductsB3Receiver("http://127.0.0.1:1", store, ROOT, now=NOW)
    out = evaluate(receiver.inputs(content, sources, declaration),
                   authenticate=receiver.authenticate, certify=receiver.certify)
    assert out["signals"][STRUCTURE]["status"] == "FAIL"
    assert out["signals"]["b3-P4-B"]["status"] == "FAIL"

    # 2. P1 assertion without real P_Promise_Obligation holds (never false green on toy dicts);
    #    real P_Promise_Obligation with agency_remit violation or unpinned Wave-392A challenge FAILS!
    store = _MemoryStore()
    content, sources, declaration = _make_fixture(store, predicates=("products.promises/1",))
    receiver = AuthenticatedProductsB3Receiver("http://127.0.0.1:1", store, ROOT, now=NOW)
    out_unmeasured = evaluate(receiver.inputs(content, sources, declaration),
                              authenticate=receiver.authenticate, certify=receiver.certify)
    assert out_unmeasured["signals"]["b3-P1-B"]["status"] == "HOLD"

    content["research"]["Wave-392A"]["challenge"] = ""
    out = evaluate(receiver.inputs(content, sources, declaration),
                   authenticate=receiver.authenticate, certify=receiver.certify)
    assert out["signals"]["b3-P1-B"]["status"] == "FAIL"

    # 3. Broken dev_handoff lineage when P3 assertion is ingested -> b3-portal-return and b3-P3-B FAIL
    store = _MemoryStore()
    content, sources, declaration = _make_fixture(store, predicates=("products.realizes/1",))
    content["dev_handoff"]["linked"] = False
    receiver = AuthenticatedProductsB3Receiver("http://127.0.0.1:1", store, ROOT, now=NOW)
    out = evaluate(receiver.inputs(content, sources, declaration),
                   authenticate=receiver.authenticate, certify=receiver.certify)
    assert out["signals"]["b3-portal-return"]["status"] == "FAIL"
    assert out["signals"]["b3-P3-B"]["status"] == "FAIL"

    # 4. Tampered cut page -> b3-incidence-parity FAIL
    store = _MemoryStore()
    content, sources, declaration = _make_fixture(store)
    store.put(NAMESPACE, f"{PREFIX}cut/nonce1/sources/0", b"tampered-bytes", 112)
    receiver = AuthenticatedProductsB3Receiver("http://127.0.0.1:1", store, ROOT, now=NOW)
    out = evaluate(receiver.inputs(content, sources, declaration),
                   authenticate=receiver.authenticate, certify=receiver.certify)
    assert out["signals"]["b3-incidence-parity"]["status"] == "FAIL"

    # 5. Settled studies + UX + Wave-276A/297A with P3+P4 assertions -> P4-V & P3-V turn PASS!
    store = _MemoryStore()
    content, sources, declaration = _make_fixture(
        store, predicates=("products.realizes/1", "products.qualifies/1")
    )
    content["studies"].update(verdict="met", red=[], unmet=0)
    content["operational"]["oulipoly-products-ux"].update(verdict="met", unmet=[], owner_adverse=False)
    content["tertiary"]["Wave-276A"]["outcomes"] = {f"J{i}": "met" for i in range(1, 8)}
    content["tertiary"]["Wave-297A"].update(drift=[], open=[])
    content["dev_handoff"].update(return_status="complete", receiver_status="closed")
    receiver = AuthenticatedProductsB3Receiver("http://127.0.0.1:1", store, ROOT, now=NOW)
    out = evaluate(receiver.inputs(content, sources, declaration),
                   authenticate=receiver.authenticate, certify=receiver.certify)
    assert out["signals"]["b3-P4-V"]["status"] == "PASS"
    assert out["signals"]["b3-P3-V"]["status"] == "PASS"
    assert out["signals"]["b3-P3-C"]["status"] == "PASS"
    assert out["signals"]["b3-P3-T"]["status"] == "PASS"
    assert out["signals"]["b3-portal-return"]["status"] == "PASS"
    assert out["use_status"] == "HOLD"


def test_disposable_membus_selected_writes_roundtrip_zero_tantivy_leak(tmp_path):
    """End-to-end SelectedWrites Membus round-trip verifying search-free derived incidence writes."""
    from secrets import token_hex
    from test_products_incidence import membus

    writer_token = token_hex(32)
    auth = {
        "mode": "SelectedWrites",
        "protected_namespaces": [NAMESPACE],
        "tokens": [{
            "token": writer_token,
            "principal": {
                "id": "products-incidence-writer",
                "grants": [{
                    "namespace_pattern": NAMESPACE,
                    "key_prefix": [],
                    "permissions": ["Write"],
                }],
            },
        }],
    }
    mem = _MemoryStore(scoped=True, token=writer_token)
    content, _sources, declaration = _make_fixture(mem)

    with (
        membus(tmp_path, auth) as origin,
        pub.MembusV2Backend(origin, token=writer_token, publication_namespaces=frozenset({NAMESPACE})) as writer,
        pub.MembusV2Backend(origin, publication_namespaces=frozenset({NAMESPACE})) as unauthed,
    ):
        m_doc = domain_api.native_record(mem.records[(NAMESPACE, f"records/{MANIFEST}")].value)
        m_entry, = pub.publish_graph_heads(
            writer, NAMESPACE,
            pub.head_changes(writer, NAMESPACE, [dict(
                id=MANIFEST, kind=m_doc["kind"], content=m_doc["content"], relations=[],
            )], updated_at=NOW.isoformat()),
        )
        # Publish a genuine non-witness product claim entity (NOT codegraph-main-manifest or witness).
        claim_entry, = pub.publish_graph_heads(
            writer, NAMESPACE,
            pub.head_changes(writer, NAMESPACE, [dict(
                id="oulipoly-product-claim-v1", kind="product-claim",
                content={"claim_id": "peak-throughput", "population": "latvor-main"}, relations=[],
            )], updated_at=NOW.isoformat()),
        )
        claim_occ = occurrence(claim_entry, domain_api)
        a_doc = domain_api.native_record(
            mem.records[(NAMESPACE, "records/products-assertion-main-qualifies-v1")].value
        )
        basis = [{
            **dict(zip(EDITION, claim_occ)),
            "role": "display_claim", "ordinal": 0, "locator": "/content/claim_id",
        }]
        a_entry, = pub.publish_graph_heads(
            writer, NAMESPACE,
            pub.head_changes(writer, NAMESPACE, [dict(
                id="products-assertion-main-qualifies-v1", kind="products-assertion",
                content=a_doc["content"], basis=basis, relations=[],
            )], updated_at=NOW.isoformat()),
        )
        a_occ = occurrence(a_entry, domain_api)
        registry = {
            "edition": 1,
            "entries": [{
                "index_id": SEMANTIC_INDEX,
                "owner_namespaces": [NAMESPACE],
                "shards": [NAMESPACE],
                "wire": WIRE,
                "decoder": DECODER,
            }],
        }
        reg_digest = digest(registry)
        # Write ALL products-incidence/v1/* metadata search-free via put_derived_incidence (0 Tantivy leak).
        assert put_derived_incidence(writer, NAMESPACE, [
            (f"{PREFIX}registry/{reg_digest}", encode(registry), 0),
            (PREFIX + "intent", encode({
                "edition_ref": f"managed-ai-domain-products@{BASE_COMMIT}",
                "intent": "products-assertion-main-qualifies-v1",
                "scope": "products/main",
            }), 0),
            (PREFIX + "inventory", encode([a_occ]), 0),
            (f"{PREFIX}cut/live1/sources/0", b"sources-live", 0),
            (f"{PREFIX}cut/live1/owners/0", b"owners-live", 0),
            (f"{PREFIX}cut/live1/directory/0", b"dir-live", 0),
        ])
        inv_entry = writer.get_record(NAMESPACE, PREFIX + "inventory")
        p_src = writer.get_record(NAMESPACE, f"{PREFIX}cut/live1/sources/0")
        p_own = writer.get_record(NAMESPACE, f"{PREFIX}cut/live1/owners/0")
        p_dir = writer.get_record(NAMESPACE, f"{PREFIX}cut/live1/directory/0")
        wm = {
            "state": "READY",
            "mode": "DUAL",
            "source_cut": inv_entry.version,
            "registry_digest": reg_digest,
            "policy_digest": "d" * 64,
            "parity_digest": "e" * 64,
            "store_generation": "1",
            "index_cuts": {SEMANTIC_INDEX: {"position": inv_entry.version, "complete_through": inv_entry.version, "generation": "1"}},
            "uncovered": [],
            "source_inventory_root": {"count": 1, "digest": "1" * 64, "pages": [[p_src.key, p_src.version, sha256_bytes(p_src.value)]]},
            "owner_map_root": {"count": 1, "digest": "2" * 64, "pages": [[p_own.key, p_own.version, sha256_bytes(p_own.value)]]},
            "directory_root": {"count": 1, "digest": "3" * 64, "pages": [[p_dir.key, p_dir.version, sha256_bytes(p_dir.value)]]},
        }
        assert put_derived_incidence(writer, NAMESPACE, [(f"{PREFIX}watermark/live-scope", encode(wm), 0)])

        # Zero Tantivy derived leak: products-incidence/v1/{intent,inventory,...} must NOT be indexed!
        hits = writer.search("products-assertion-main-qualifies", namespace=NAMESPACE, limit=20)
        assert all(not h.doc_id.startswith(PREFIX) for h in hits), [h.doc_id for h in hits]
        assert writer.search("products-incidence", namespace=NAMESPACE, limit=20) == []

        sources = {(NAMESPACE, m_entry.key): (m_entry.version, m_entry.value)}
        authed_rcv = AuthenticatedProductsB3Receiver(origin, writer, ROOT, now=NOW)
        assert authed_rcv.authenticated is True
        res = evaluate(
            authed_rcv.inputs(content, sources, declaration),
            authenticate=authed_rcv.authenticate,
            certify=authed_rcv.certify,
        )
        assert res["signals"][STRUCTURE]["status"] == "PASS"
        assert res["signals"]["b3-incidence-parity"]["status"] == "PASS"
        assert res["signals"]["b3-currency"]["status"] == "PASS"
        assert res["signals"]["b3-P4-T"]["status"] == "PASS"
        assert res["signals"]["b3-P4-V"]["status"] == "FAIL"
        assert res["signals"]["b3-P1-B"]["status"] == "HOLD"
        assert res["signals"]["b3-P2-B"]["status"] == "HOLD"
        assert res["signals"]["b3-P3-B"]["status"] == "HOLD"
        assert "live-scope" in res["indexes"]

        unauthed_rcv = AuthenticatedProductsB3Receiver(origin, unauthed, ROOT, now=NOW)
        assert unauthed_rcv.authenticated is False
        held = evaluate(
            unauthed_rcv.inputs(content, sources, declaration),
            authenticate=unauthed_rcv.authenticate,
            certify=unauthed_rcv.certify,
        )
        assert held["use_status"] == "HOLD"
        assert all(s["status"] == "HOLD" for s in held["signals"].values())


def test_open_authenticated_writer_uses_two_arg_selected_writes(monkeypatch):
    import sys
    from signals.products_b3_receiver import open_authenticated_writer

    calls = []
    fake_writer = SimpleNamespace(base_url="http://127.0.0.1:18421", close=lambda: None)

    def _open(domain, role):
        calls.append((domain, role))
        return fake_writer

    monkeypatch.setitem(sys.modules, "selected_writes", SimpleNamespace(open_receiver=_open))
    assert open_authenticated_writer("http://127.0.0.1:18421") is fake_writer
    assert calls == [("products", "writer")]


def test_cross_namespace_domain_entity_assertion_publishes_with_zero_foreign_writes(tmp_path):
    """Option-B SelectedWrites: foreign oulipoly-products basis pins emit 0 foreign relations."""
    from secrets import token_hex
    from products_incidence import Receiver
    from test_products_incidence import membus

    foreign_ns = "test-oulipoly-products"
    admin_token, writer_token = token_hex(32), token_hex(32)
    auth = {
        "mode": "SelectedWrites",
        "protected_namespaces": [NAMESPACE, foreign_ns],
        "tokens": [
            {
                "token": admin_token,
                "principal": {
                    "id": "fixture-admin",
                    "grants": [
                        {"namespace_pattern": ns, "key_prefix": [], "permissions": ["Write"]}
                        for ns in (NAMESPACE, foreign_ns)
                    ],
                },
            },
            {
                "token": writer_token,
                "principal": {
                    "id": "products-writer",
                    "grants": [
                        {"namespace_pattern": NAMESPACE, "key_prefix": [], "permissions": ["Write"]},
                        {
                            "namespace_pattern": NAMESPACE,
                            "key_prefix": list(SEMANTIC_INDEX.encode("ascii")),
                            "permissions": ["WriteGraphEdges"],
                        },
                    ],
                },
            },
        ],
    }

    with (
        membus(tmp_path, auth) as origin,
        pub.MembusV2Backend(origin, token=admin_token) as admin,
        pub.MembusV2Backend(origin, token=writer_token, publication_namespaces=frozenset({NAMESPACE})) as writer,
    ):
        # Publish genuine non-witness product portfolio & obligation records in foreign operational namespace.
        src_heads = pub.publish_graph_heads(
            admin, foreign_ns,
            pub.head_changes(admin, foreign_ns, [
                dict(id="product-portfolio-1", kind="product-portfolio",
                     content={"summary": "Latvor flagship", "standing": "queued", "scope": "wave-1"}, relations=[]),
                dict(id="copy-truth-rule-1", kind="signpost",
                     content={"words": "no unsubstantiated claims", "owner": "Products"}, relations=[]),
                dict(id="demand-intake-1", kind="obligation",
                     content={"distinguishing_evidence": "separate demand from copy", "return_condition": "recorded"}, relations=[]),
            ], updated_at=NOW.isoformat()),
        )
        p_occ, c_occ, d_occ = [occurrence(r, domain_api) for r in src_heads]
        roles_list = [
            ("display_claim", "in", c_occ, "/content/words"),
            ("promise", "in", p_occ, "/content/summary"),
            ("served_variant", "in", p_occ, "/content/scope"),
            ("audience", "context", c_occ, "/content/owner"),
            ("evidence_opportunity", "context", d_occ, "/content/distinguishing_evidence"),
            ("criterion", "context", c_occ, "/content/words"),
            ("comparator", "context", d_occ, "/content/return_condition"),
            ("decision", "out", p_occ, "/content/standing"),
        ]
        slots_preview = [
            {
                "direction": direction,
                "guard": "products-home-only-cut",
                "multiplicity_unit": "occurrence",
                "ordinal": 0,
                "polarity": "required",
                "qualifiers": {"source_namespace": foreign_ns},
                "role": role,
                "selector": {"cite": i},
            }
            for i, (role, direction, _occ, _loc) in enumerate(roles_list)
        ]
        roles_spec = {
            role: [{
                "pin": {**dict(zip(EDITION, occ)), "locator": loc},
                "kind": "evidence",
                "metadata": {
                    "guard": "products-home-only-cut",
                    "multiplicity_unit": "occurrence",
                    "polarity": "required",
                    "qualifiers": {"source_namespace": foreign_ns},
                },
            }]
            for role, _dir, occ, loc in roles_list
        }
        registry = {
            "edition": 1,
            "provenance": "products-live-step3/1",
            "entries": [{
                "index_id": SEMANTIC_INDEX,
                "edition": 1,
                "owner_namespaces": [NAMESPACE],
                "shards": [NAMESPACE],
                "wire": WIRE,
                "decoder": DECODER,
                "semantics": "products-qualification",
                "access_policy": "9" * 64,
                "coverage": {"authority": NAMESPACE, "scope": "products/main"},
                "required_uses": ["joint"],
                "predecessor": None,
                "retirement": None,
            }],
        }
        reg_digest = digest(registry)
        owner_spec = {
            "id": "products-assertion-real-qualifies-1",
            "header": {"edition_ref": f"managed-ai-domain-products@{BASE_COMMIT}", "issuer": "products", "use": "joint"},
            "recipes": [{
                "assertion": {
                    "assertion_occurrence": "products-qualifies-real-slice/1",
                    "predicate_edition": "products.qualifies/1",
                    "modality": "declared",
                    "effective_interval": {"from": "2027-01-01T00:00:00+00:00", "until": None},
                    "support_class": "static",
                    "issuer_and_permitted_use": {"issuer": "products", "use": "joint"},
                    "registration_and_causal_context": {
                        "registration": DECODER, "context": "real-domain-entities", "alternative": "hold",
                    },
                    "scope_and_coverage": {
                        "scope": "products/main", "inventory": "real-entities", "boundary": "qualification",
                    },
                    "typed_parameters": {
                        "due_stage": "integration", "episode": "slice-1", "loss_ref": "products-loss/1",
                        "origin": "products", "purpose": "qualification", "receiver": "products",
                        "expected_bag_digest": digest(slots_preview),
                    },
                    "supersession_or_retraction": None,
                },
                "roles": roles_spec,
            }],
        }
        selection = {
            "namespace": NAMESPACE,
            "edition": 1,
            "registry": reg_digest,
            "policy": "9" * 64,
            "coverage": {"authority": NAMESPACE, "scope": "products/main"},
            "predecessor": None,
            "use": "joint",
            "required_indexes": [SEMANTIC_INDEX],
            "owners": {"products-assertion-real-qualifies-1": owner_spec},
        }
        rcv = Receiver(pub, selection, registry, verify_selection=lambda s, r: True)
        assert put_derived_incidence(writer, NAMESPACE, [
            (f"{PREFIX}registry/{reg_digest}", encode(registry), 0),
            (PREFIX + "intent", encode({"edition_ref": f"managed-ai-domain-products@{BASE_COMMIT}",
                                        "intent": "products-assertion-real-qualifies-1", "scope": "products/main"}), 0),
        ])
        intent_rec = writer.get_record(NAMESPACE, PREFIX + "intent")
        ig = pub.ReadVersion(NAMESPACE, intent_rec.key, intent_rec.version)
        saved = rcv.publish(
            writer, "products-assertion-real-qualifies-1", writer.get_record,
            intent=intent_rec,
            authorize=lambda ns, spec, it, sel: {
                "exclusive": True, "intent_guard": ig, "guards": [ig],
                "payload": digest(spec), "predecessor": 0,
            },
            now=NOW.isoformat(),
        )
        saved_doc = domain_api.native_record(saved.value)
        # Zero foreign relations emitted; all 8 foreign domain entity pins live in basis!
        assert saved_doc["relations"] == []
        assert len(saved_doc["basis"]) == 8
        assert all(p["namespace"] == foreign_ns for p in saved_doc["basis"])
        # Zero Tantivy derived leak!
        assert writer.search("products-incidence", namespace=NAMESPACE, limit=20) == []


def test_p3_b_accepts_media_v2_witness_and_rejects_unknown_source():
    """b3-P3-B and live-rendered-readback accept Option-A media-rendered-readback-v2 and reject unknown IDs."""
    from signals.graph_barriers import observations as barrier_observations

    store = _MemoryStore()
    content, _sources, _decl = _make_fixture(store, predicates=("products.realizes/1",))
    content["dev_handoff"]["steps"] = {"all": 1}
    content["dev_handoff"]["code"] = {"id": "code-graph-health-witness-v2"}
    content["rendered"]["source"] = {"id": "media-rendered-readback-v2"}
    assert barrier_observations(content)["live-rendered-readback"] is True

    rcv = AuthenticatedProductsB3Receiver("http://127.0.0.1:18421", store, authenticated=True, now=NOW)
    p3 = rcv._eval_p3(content, rcv._inspect_incidence(BASE_COMMIT))
    assert p3["b3-P3-B"]["rendered-delivery-binding"]["adverse"] == []

    bad = json.loads(json.dumps(content))
    bad["rendered"]["source"] = {"id": "media-fake-witness"}
    assert barrier_observations(bad)["live-rendered-readback"] is False
    p3_bad = rcv._eval_p3(bad, rcv._inspect_incidence(BASE_COMMIT))
    assert p3_bad["b3-P3-B"]["rendered-delivery-binding"]["adverse"] == [
        "Media rendered delivery binding failed"
    ]


def test_p1_b_evaluates_real_p_promise_obligation_and_pins_are_real_membus_keys():
    """b3-P1-B evaluates real P_Promise_Obligation 12-ary conservation & agency_remit; no fake cut@ pins."""
    from signals.products_hypergraph_standup import build_promise_obligation_graph

    store = _MemoryStore(scoped=True, token="secret")
    content, sources, declaration = _make_fixture(store, predicates=("products.promises/1",))
    # Populate real platform-domains cut and declaration records in store/sources.
    cut_rec = store.put(
        "platform-domains", "domain-packs/_cut/active",
        encode({"format": "domain-pack-cut/1", "cut_epoch": 54, "packs": {}}), 5163061,
    )
    decl_rec = store.put(NAMESPACE, "records/graph-flow-signals", encode(declaration), 4643197)
    sources[("platform-domains", "domain-packs/_cut/active")] = (cut_rec.version, cut_rec.value)
    sources[(NAMESPACE, "records/graph-flow-signals")] = (decl_rec.version, decl_rec.value)
    content["reconciliation"]["pins"] = [
        {"namespace": NAMESPACE, "id": "mod-register", "kv_version": 5147260},
        {"namespace": NAMESPACE, "id": "file-register", "kv_version": 5147261},
    ]

    # Attach a real valid P_Promise_Obligation graph with all 10 required products.promises/1 roles.
    ent = store.get_record(NAMESPACE, "records/products-assertion-main-qualifies-v1")
    doc = domain_api.native_record(ent.value)
    po = build_promise_obligation_graph(f"managed-ai-domain-products@{BASE_COMMIT}", {"open_rows": []})
    req_roles = sorted(AuthenticatedProductsB3Receiver._required_roles("products.promises/1"))
    doc["content"]["assertions"][0]["ordered_slots"] = [
        {"role": role, "ordinal": 0, "direction": "in", "selector": {"cite": 0}} for role in req_roles
    ]
    doc["content"]["assertions"][0]["extensions"] = {"promise_obligation_graph": po}
    updated = _seal(doc["id"], doc["kind"], doc["content"], basis=doc["basis"], relations=doc["relations"], version=ent.version)
    store.records[(NAMESPACE, ent.key)] = updated
    store.put(NAMESPACE, PREFIX + "inventory", encode([occurrence(updated, domain_api)]), 111)

    rcv = AuthenticatedProductsB3Receiver("http://127.0.0.1:1", store, ROOT, now=NOW)
    out = evaluate(rcv.inputs(content, sources, declaration), authenticate=rcv.authenticate, certify=rcv.certify)
    assert out["signals"]["b3-P1-B"]["status"] == "PASS"

    # Verify b3-currency, b3-incidence-parity, and b3_structure never emit fake cut@ or reconciliation@ keys!
    for sig_id in ("b3-currency", "b3-incidence-parity", STRUCTURE):
        for duty in out["signals"][sig_id]["duties"].values():
            for item in duty["evidence"]["expected"]:
                pin = item[0]
                assert ":cut@" not in pin, f"non-existent cut@ pin emitted in {sig_id}: {pin}"
                assert ":reconciliation@" not in pin, f"non-existent reconciliation@ pin emitted in {sig_id}: {pin}"
    cur_pins = [
        item[0]
        for duty in out["signals"]["b3-currency"]["duties"].values()
        for item in duty["evidence"]["expected"]
    ]
    assert "platform-domains:domain-packs/_cut/active@5163061" in cur_pins
    assert f"{NAMESPACE}:{PREFIX}intent@106" in cur_pins
    par_pins = [
        item[0]
        for duty in out["signals"]["b3-incidence-parity"]["duties"].values()
        for item in duty["evidence"]["expected"]
    ]
    assert f"{NAMESPACE}:{PREFIX}inventory@111" in par_pins

    # Now plant a real agency_remit violation (user_choice="none", outcome_authority="user") -> b3-P1-B FAILS!
    bad_po = json.loads(json.dumps(po))
    bad_po["promises"][0]["agency_remit"] = {"user_choice": "none", "ai_remit": "act", "outcome_authority": "user"}
    doc["content"]["assertions"][0]["extensions"] = {"promise_obligation_graph": bad_po}
    bad_updated = _seal(doc["id"], doc["kind"], doc["content"], basis=doc["basis"], relations=doc["relations"], version=ent.version)
    store.records[(NAMESPACE, ent.key)] = bad_updated
    store.put(NAMESPACE, PREFIX + "inventory", encode([occurrence(bad_updated, domain_api)]), 111)

    bad_out = evaluate(rcv.inputs(content, sources, declaration), authenticate=rcv.authenticate, certify=rcv.certify)
    assert bad_out["signals"]["b3-P1-B"]["status"] == "FAIL"
    assert any("agency_remit violated" in c for c in bad_out["signals"]["b3-P1-B"]["conflicts"])



