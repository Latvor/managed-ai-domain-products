"""Unit and adversarial tests for AuthenticatedProductsB3Receiver (SelectedWrites B3)."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from managed_ai_domain_sdk.incidence import EDITION, digest, encode, occurrence
from managed_ai_domain_sdk.types import sha256_bytes
from managed_ai_information.core.backend_types import BackendRecord
from managed_ai_information.store import domain_api
from tools import graph_publication as pub

from products_b3 import DUTIES, STRUCTURE, WITNESS, evaluate
from products_incidence import DECODER, PREFIX, WIRE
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


def _seal(ident: str, kind: str, content: dict, *, basis=None, relations=None, version: int = 10) -> BackendRecord:
    from managed_ai_information.store.protocol.edition_pins import STORE_FORMAT

    body = {
        "format": STORE_FORMAT,
        "id": ident,
        "kind": kind,
        "active": True,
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


def _make_fixture(store: _MemoryStore, *, stale_intent: bool = False, stale_basis: bool = False):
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

    legacy_rec = _seal("products-claim-health", "products-claim-health", {"ok": True}, version=90)
    store.records[(NAMESPACE, legacy_rec.key)] = legacy_rec

    manifest_occ = occurrence(manifest_rec, domain_api)
    basis_pin = dict(zip(EDITION, manifest_occ))
    if stale_basis:
        basis_pin["version"] = manifest_occ[2] - 1
    basis = [{
        **basis_pin,
        "role": "served_variant",
        "ordinal": 0,
        "locator": "/content/commit",
    }]
    assertion_rec = _seal(
        "products-assertion-main-qualifies-v1",
        "products-assertion",
        {
            "format": "products-assertion/1",
            "assertions": [{
                "predicate_edition": "products.qualifies/1",
                "modality": "declared",
                "effective_interval": {"from": "2027-01-01T00:00:00+00:00", "until": None},
                "supersession_or_retraction": None,
                "typed_parameters": {"unresolved": []},
            }],
            "groups": [],
        },
        basis=basis,
        version=110,
    )
    store.records[(NAMESPACE, assertion_rec.key)] = assertion_rec
    owner_occ = occurrence(assertion_rec, domain_api)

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
    store.put(NAMESPACE, PREFIX + "inventory", encode([owner_occ]), 111)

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
        "cut_epoch": 51,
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


def test_honest_pass_fail_hold_partition():
    store = _MemoryStore(scoped=True, token="secret")
    content, sources, declaration = _make_fixture(store)
    receiver = AuthenticatedProductsB3Receiver("http://127.0.0.1:1", store, ROOT, now=NOW)
    assert receiver.authenticated is True

    inputs = receiver.inputs(content, sources, declaration)
    result = evaluate(inputs, authenticate=receiver.authenticate, certify=receiver.certify)
    statuses = {k: v["status"] for k, v in result["signals"].items()}

    expected_pass = {
        STRUCTURE,
        "b3-incidence-parity",
        "b3-currency",
        "b3-P1-B",
        "b3-P3-B",
        "b3-P4-B",
        "b3-P4-C",
        "b3-P4-J",
        "b3-P4-T",
    }
    expected_fail = {"b3-P3-V", "b3-P4-V"}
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
        # Parity still holds when watermark/pages/inventory match, even if basis lags current commit.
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

    # 2. Broken Wave-392A overreach rejection -> b3-P1-B FAIL
    store = _MemoryStore()
    content, sources, declaration = _make_fixture(store)
    content["tertiary"]["Wave-392A"]["rejects_overreach"] = False
    receiver = AuthenticatedProductsB3Receiver("http://127.0.0.1:1", store, ROOT, now=NOW)
    out = evaluate(receiver.inputs(content, sources, declaration),
                   authenticate=receiver.authenticate, certify=receiver.certify)
    assert out["signals"]["b3-P1-B"]["status"] == "FAIL"

    # 3. Broken dev_handoff lineage -> b3-portal-return and b3-P3-B FAIL
    store = _MemoryStore()
    content, sources, declaration = _make_fixture(store)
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

    # 5. Settled studies + UX + Wave-276A/297A -> P4-V & P3-V turn PASS!
    store = _MemoryStore()
    content, sources, declaration = _make_fixture(store)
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
    # P2 journeys & P1 unmeasured still remain HOLD -> use_status stays HOLD (never false PASS!)
    assert out["use_status"] == "HOLD"


def test_disposable_membus_selected_writes_roundtrip(tmp_path):
    """End-to-end SelectedWrites Membus round-trip verifying prefix_page, guards, and fail-closed auth."""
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
        # Publish manifest & assertion via native graph publication, then write incidence mount records.
        m_doc = domain_api.native_record(mem.records[(NAMESPACE, f"records/{MANIFEST}")].value)
        m_entry, = pub.publish_graph_heads(
            writer, NAMESPACE,
            pub.head_changes(writer, NAMESPACE, [dict(
                id=MANIFEST, kind=m_doc["kind"], content=m_doc["content"], relations=[],
            )], updated_at=NOW.isoformat()),
        )
        m_occ = occurrence(m_entry, domain_api)
        a_doc = domain_api.native_record(
            mem.records[(NAMESPACE, "records/products-assertion-main-qualifies-v1")].value
        )
        basis = [{
            **dict(zip(EDITION, m_occ)),
            "role": "served_variant", "ordinal": 0, "locator": "/content/commit",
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
        writer.put_record(NAMESPACE, f"{PREFIX}registry/{reg_digest}", encode(registry))
        writer.put_record(
            NAMESPACE, PREFIX + "intent",
            encode({"edition_ref": f"managed-ai-domain-products@{BASE_COMMIT}",
                    "intent": "products-assertion-main-qualifies-v1", "scope": "products/main"}),
        )
        inv_entry = writer.put_record(NAMESPACE, PREFIX + "inventory", encode([a_occ]))
        p_src = writer.put_record(NAMESPACE, f"{PREFIX}cut/live1/sources/0", b"sources-live")
        p_own = writer.put_record(NAMESPACE, f"{PREFIX}cut/live1/owners/0", b"owners-live")
        p_dir = writer.put_record(NAMESPACE, f"{PREFIX}cut/live1/directory/0", b"dir-live")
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
        writer.put_record(NAMESPACE, f"{PREFIX}watermark/live-scope", encode(wm))

        sources = {(NAMESPACE, m_entry.key): (m_entry.version, m_entry.value)}
        # 1. Authenticated SelectedWrites writer evaluates live prefix_page + guards cleanly.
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
        assert res["signals"]["b3-P3-V"]["status"] == "FAIL"
        assert res["signals"]["b3-P2-B"]["status"] == "HOLD"
        assert "live-scope" in res["indexes"]

        # 2. Unauthenticated backend (missing token even with publication_namespaces) fails closed!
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

