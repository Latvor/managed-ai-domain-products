"""Tests for governed single-artifact semantic ingestion CLI and real P1/P2 B3 evaluators."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from secrets import token_hex

import pytest
from managed_ai_domain_sdk.types import DomainSdkError
from managed_ai_information.store.domain_api import native_record
from tools import graph_publication as pub

from products_b3 import evaluate
from products_incidence import is_forbidden_basis_target, is_forbidden_stub_locator
from signals.products_b3_receiver import AuthenticatedProductsB3Receiver, NAMESPACE, SEMANTIC_INDEX
from signals.products_hypergraph_standup import (
    build_p_journey_documents,
    build_promise_obligation_graph,
    build_surface_fiber_graph,
    build_trajectory_discovery_model,
    build_ux_ergonomics_graph,
)
from signals.products_semantic_ingestion import (
    ASSERTION_PREFIX,
    TOPOLOGY_PREFIX,
    ingest_semantic_artifact,
    main as cli_main,
    validate_artifact_payload,
)
from test_products_b3_receiver import BASE_COMMIT, _MemoryStore, _make_fixture
from test_products_incidence import membus

ROOT = Path(__file__).resolve().parents[1]
NOW = "2027-01-02T08:00:00+00:00"
NOW_DT = datetime(2027, 1, 2, 8, 0, 0, tzinfo=timezone.utc)
DEFECTS = {
    "study_defects_by_ns": {"oulipoly-study-a": {"unmet": ["u1"]}},
    "ux_defect_summary": {"unmet_count": 4, "conditions": 25, "unsettled_forecasts": 11},
    "latvor_defect_summary": {"open_rows": ["J5", "J7"]},
}


def _sample_cru() -> dict:
    return {
        "format": "capability-release-unit/1",
        "cru_id": "0123456789abcdef",
        "product": "latvor",
        "capability_id": "workspace.limit-stop",
        "origin": {
            "product": "latvor",
            "capability_id": "workspace.limit-stop",
            "from_edition_sha256": "a" * 64,
            "to_edition_sha256": "b" * 64,
        },
        "attachment_sha256": "c" * 64,
        "change": "expanded",
        "outcome_sentence": "Workspace preserves draft words across limit refusal and owner return.",
        "modality": "demonstrated",
        "evidence": [
            {
                "namespace": "latvor-product",
                "record_id": "obligation-latvor-limit-stop-and-way-back-owner-return-20261225",
                "edition": "rev-1",
                "sha256": "d" * 64,
            }
        ],
        "route": "/workspace/",
        "canvas_anchor": {"neighborhood_ids": ["workspace-limit"], "station": "whats-changed"},
        "before_after": {"before_frame": None, "after_frame": None, "kind": "measured"},
        "try_it": None,
        "relevance_keys": {"neighborhood_ids": ["workspace-limit"], "intent_kinds": ["keep"], "settings_keys": ["limit"]},
        "chips": [],
        "magnitude": {"capability_score": 0.85, "tier": "A"},
        "published_at": "2027-01-02T08:00:00Z",
        "new_until": None,
        "push": False,
    }


def test_validate_artifact_payload_supports_all_six_constituent_hypergraph_schemas():
    edition_ref = "managed-ai-domain-products@" + ("a" * 40)
    samples = [
        ("oulipoly-landing-journey", next(iter(build_p_journey_documents().values())), "P_Journey", "products.travels/1"),
        ("latvor-landing-promises", build_promise_obligation_graph(edition_ref, DEFECTS["latvor_defect_summary"]), "P_Promise_Obligation", "products.promises/1"),
        ("latvor-landing-fibers", build_surface_fiber_graph(edition_ref), "P_Surface", "products.promises/1"),
        ("latvor-release-unit", _sample_cru(), "P_Release", "products.realizes/1"),
        ("latvor-trajectory", build_trajectory_discovery_model(**DEFECTS), "P_Trajectory_Discovery", "products.qualifies/1"),
        ("ux-ergonomics", build_ux_ergonomics_graph(edition_ref, DEFECTS["ux_defect_summary"]), "P_UX_Ergonomics", "products.qualifies/1"),
    ]
    for slug, payload, expected_hg, expected_pred in samples:
        report = validate_artifact_payload(payload, slug=slug)
        assert report["valid"] is True
        assert report["hypergraph"] == expected_hg
        assert report["predicate_edition"] == expected_pred
        assert report["topology_record_id"] == f"{TOPOLOGY_PREFIX}{slug}"
        assert report["assertion_owner_id"] == f"{ASSERTION_PREFIX}{slug}-v1"
        assert report["option_b_foreign_writes"] == 0


def test_validate_rejects_stub_locators_and_standup_basis_targets(tmp_path, capsys):
    journey = next(iter(build_p_journey_documents().values()))
    artifact_file = tmp_path / "oulipoly-landing-journey.json"
    artifact_file.write_text(json.dumps(journey), encoding="utf-8")

    # Valid CLI --validate succeeds and emits structured JSON.
    rc = cli_main(["--validate", "--input", str(artifact_file), "--slug", "oulipoly-landing-hero"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["valid"] is True and out["topology_record_id"] == "products-topology-oulipoly-landing-hero"

    # Rejects tightened stub locators (/content/path, /content/artifact_id, /content/title).
    for bad_loc in ("/content/path", "/content/artifact_id", "/content/title", "/content/author"):
        assert is_forbidden_stub_locator(bad_loc) is True
        with pytest.raises(DomainSdkError, match="forbidden stub locator"):
            validate_artifact_payload(
                journey,
                slug="oulipoly-landing-hero",
                extra_basis=[{"namespace": "oulipoly-products", "id": "00-start-here", "locator": bad_loc}],
            )

    # Rejects standup targets in basis or slug.
    for bad_id in ("products-hypergraph-standup", "products-graph-standup", "landing-standup-v1"):
        assert is_forbidden_basis_target(bad_id) is True
        with pytest.raises(DomainSdkError, match="forbidden basis target"):
            validate_artifact_payload(
                journey,
                slug="oulipoly-landing-hero",
                extra_basis=[{"namespace": NAMESPACE, "id": bad_id, "locator": "/content/graphs"}],
            )
    with pytest.raises(DomainSdkError, match="forbidden"):
        validate_artifact_payload(journey, slug="landing-standup")


def test_disposable_membus_governed_ingestion_and_real_p1_p2_b3_evaluation(tmp_path):
    """Ingest external landing journey + promise-obligation artifacts under SelectedWrites & verify real P1/P2 B3."""
    admin_token, writer_token = token_hex(32), token_hex(32)
    auth = {
        "mode": "SelectedWrites",
        "protected_namespaces": [NAMESPACE, "oulipoly-landing"],
        "tokens": [
            {
                "token": admin_token,
                "principal": {
                    "id": "fixture-admin",
                    "grants": [
                        {"namespace_pattern": ns, "key_prefix": [], "permissions": ["Write"]}
                        for ns in (NAMESPACE, "oulipoly-landing")
                    ],
                },
            },
            {
                "token": writer_token,
                "principal": {
                    "id": "products-incidence-writer",
                    "grants": [
                        {"namespace_pattern": NAMESPACE, "key_prefix": list(p.encode("ascii")), "permissions": ["Write"]}
                        for p in (
                            "products-incidence/v1/",
                            "records/products-topology-",
                            "records/products-assertion-",
                            "records/codegraph-",
                            "graph-projection-source/membership",
                        )
                    ] + [
                        {
                            "namespace_pattern": NAMESPACE,
                            "key_prefix": list(idx.encode("ascii")),
                            "permissions": ["WriteGraphEdges"],
                        }
                        for idx in ("managed-ai-footprint-v1", SEMANTIC_INDEX)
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
        # Seed a read-only external landing record that MUST NOT be written to by the Products writer.
        ext_head = {
            "id": "oulipoly-landing-hero-copy",
            "kind": "landing-surface",
            "content": {"in_short": "Oulipoly public landing hero"},
            "basis": [],
            "relations": [],
        }
        pub.publish_graph_heads(
            admin, "oulipoly-landing",
            pub.head_changes(admin, "oulipoly-landing", [ext_head], updated_at=NOW),
            emit_receipt=False,
        )

        # 1. Ingest a P_Journey artifact from oulipoly-landing (with cross-namespace Option-B basis pin).
        journey = next(iter(build_p_journey_documents().values()))
        res1 = ingest_semantic_artifact(
            writer,
            journey,
            commit=BASE_COMMIT,
            slug="oulipoly-landing-journey",
            source_label="oulipoly-landing",
            extra_basis=[{"namespace": "oulipoly-landing", "id": "oulipoly-landing-hero-copy", "locator": "/content/in_short"}],
            now_iso=NOW,
        )
        assert res1["ingested"] is True
        assert res1["topology_record_id"] == "products-topology-oulipoly-landing-journey"
        assert res1["assertion_owner_id"] == "products-assertion-oulipoly-landing-journey-v1"
        assert res1["owners_count"] == 1
        assert res1["foreign_writes"] == 0

        # 2. Incrementally ingest a P_Promise_Obligation artifact from latvor-landing (preserves owner #1!).
        edition_ref = f"managed-ai-domain-products@{BASE_COMMIT}"
        po_doc = build_promise_obligation_graph(edition_ref, {"open_rows": ["J5"]})
        res2 = ingest_semantic_artifact(
            writer,
            po_doc,
            commit=BASE_COMMIT,
            slug="latvor-landing-promises",
            source_label="latvor-landing",
            now_iso=NOW,
        )
        assert res2["owners_count"] == 2
        assert res2["projected_edges"] > res1["projected_edges"]

        # 3. Verify REAL P1 and P2 B3 evaluators against live ingested products-incidence/v1!
        mem = _MemoryStore(scoped=True, token=writer_token)
        content, _sources, declaration = _make_fixture(mem)
        m_doc = native_record(mem.records[(NAMESPACE, "records/codegraph-main-manifest")].value)
        m_entry, = pub.publish_graph_heads(
            writer, NAMESPACE,
            pub.head_changes(writer, NAMESPACE, [dict(
                id="codegraph-main-manifest", kind=m_doc["kind"], content=m_doc["content"], relations=[],
            )], updated_at=NOW),
            emit_receipt=False,
        )
        sources = {(NAMESPACE, m_entry.key): (m_entry.version, m_entry.value)}
        b3 = AuthenticatedProductsB3Receiver(origin, writer, ROOT, now=NOW_DT)
        out = evaluate(b3.inputs(content, sources, declaration), authenticate=b3.authenticate, certify=b3.certify)
        statuses = {k: v["status"] for k, v in out["signals"].items()}

        # P1: B/C/J/T honestly PASS on real ingested promise-obligation graph; P1-V stays honestly HOLD (unmeasured human comprehension + open obligations)!
        assert statuses["b3-P1-B"] == "PASS"
        assert statuses["b3-P1-C"] == "PASS"
        assert statuses["b3-P1-J"] == "PASS"
        assert statuses["b3-P1-T"] == "PASS"
        assert statuses["b3-P1-V"] == "HOLD"

        # P2: B/C/J/T honestly PASS on real ingested profiled journey graph; P2-V honestly FAILS on real Wave-276A/297A/UX defects!
        assert statuses["b3-P2-B"] == "PASS"
        assert statuses["b3-P2-C"] == "PASS"
        assert statuses["b3-P2-J"] == "PASS"
        assert statuses["b3-P2-T"] == "PASS"
        assert statuses["b3-P2-V"] == "FAIL"

        # When Wave-276A/297A and UX are genuinely clean, P2-V honestly flips to PASS!
        clean_content = json.loads(json.dumps(content))
        clean_content["tertiary"]["Wave-276A"]["outcomes"] = {f"J{i}": "met" for i in range(1, 8)}
        clean_content["tertiary"]["Wave-297A"].update(drift=[], open=[])
        clean_content["operational"]["oulipoly-products-ux"].update(verdict="met", unmet=[], owner_adverse=False)
        out_clean = evaluate(b3.inputs(clean_content, sources, declaration), authenticate=b3.authenticate, certify=b3.certify)
        assert out_clean["signals"]["b3-P2-V"]["status"] == "PASS"


def test_p1_p2_b3_evaluators_fail_closed_on_planted_adverse_faults():
    # 1. Invalid agency_remit in promise_obligation_graph -> b3-P1-J FAIL; unmet surface obligation -> b3-P1-V FAIL!
    store = _MemoryStore(scoped=True, token="secret")
    content, sources, declaration = _make_fixture(store, predicates=("products.promises/1",))
    ent = store.get_record(NAMESPACE, "records/products-assertion-main-qualifies-v1")
    doc = native_record(ent.value)
    bad_po = build_promise_obligation_graph(f"managed-ai-domain-products@{BASE_COMMIT}", {"open_rows": []})
    bad_po["promises"][0]["agency_remit"] = {"user_choice": "none", "ai_remit": "recommend", "outcome_authority": "ai"}
    bad_po["surface_obligations"][0]["standing"] = "unmet"
    doc["content"]["assertions"][0]["extensions"] = {"promise_obligation_graph": bad_po}
    from test_products_b3_receiver import _seal
    store.records[(NAMESPACE, ent.key)] = _seal(
        doc["id"], doc["kind"], doc["content"], basis=doc["basis"], relations=doc["relations"], version=ent.version,
    )
    # Re-pin inventory occurrence sha to updated record.
    from managed_ai_domain_sdk.incidence import encode, occurrence
    from managed_ai_information.store import domain_api
    store.put(NAMESPACE, "products-incidence/v1/inventory", encode([occurrence(store.records[(NAMESPACE, ent.key)], domain_api)]), 111)

    rcv = AuthenticatedProductsB3Receiver("http://127.0.0.1:1", store, ROOT, now=NOW_DT)
    out = evaluate(rcv.inputs(content, sources, declaration), authenticate=rcv.authenticate, certify=rcv.certify)
    assert out["signals"]["b3-P1-B"]["status"] == "FAIL"
    assert out["signals"]["b3-P1-J"]["status"] == "FAIL"
    assert out["signals"]["b3-P1-V"]["status"] == "FAIL"

    # 2. Expired effective_interval on P2 assertion -> b3-P2-T FAIL!
    store2 = _MemoryStore(scoped=True, token="secret")
    content2, sources2, decl2 = _make_fixture(store2, predicates=("products.travels/1",))
    ent2 = store2.get_record(NAMESPACE, "records/products-assertion-main-qualifies-v1")
    doc2 = native_record(ent2.value)
    doc2["content"]["assertions"][0]["effective_interval"] = {
        "from": "2026-01-01T00:00:00+00:00",
        "until": "2026-06-01T00:00:00+00:00",
    }
    store2.records[(NAMESPACE, ent2.key)] = _seal(
        doc2["id"], doc2["kind"], doc2["content"], basis=doc2["basis"], relations=doc2["relations"], version=ent2.version,
    )
    store2.put(NAMESPACE, "products-incidence/v1/inventory", encode([occurrence(store2.records[(NAMESPACE, ent2.key)], domain_api)]), 111)

    rcv2 = AuthenticatedProductsB3Receiver("http://127.0.0.1:1", store2, ROOT, now=NOW_DT)
    out2 = evaluate(rcv2.inputs(content2, sources2, decl2), authenticate=rcv2.authenticate, certify=rcv2.certify)
    assert out2["signals"]["b3-P2-T"]["status"] == "FAIL"


def test_validate_promise_obligation_enforces_wave392a_agency_remit_and_bindings():
    edition_ref = "managed-ai-domain-products@" + ("a" * 40)
    base_po = build_promise_obligation_graph(edition_ref, {"open_rows": []})

    # Valid Wave-392A non-user accountable team remit (no AI remit, no remaining user choice) is accepted.
    team_po = json.loads(json.dumps(base_po))
    team_po["promises"][0]["agency_remit"] = {
        "user_choice": "none",
        "ai_remit": "none",
        "outcome_authority": "team",
    }
    assert validate_artifact_payload(team_po, slug="team-remit-ok")["valid"] is True

    # Legacy drifted values (shared/draft/joint) and cross-field Wave-392A violations are rejected at ingestion.
    bad_remits = [
        {"user_choice": "shared", "ai_remit": "recommend", "outcome_authority": "joint"},
        {"user_choice": "reserved", "ai_remit": "draft", "outcome_authority": "user"},
        {"user_choice": "none", "ai_remit": "act", "outcome_authority": "user"},
        {"user_choice": "none", "ai_remit": "recommend", "outcome_authority": "ai"},
    ]
    for bad in bad_remits:
        mut = json.loads(json.dumps(base_po))
        mut["promises"][0]["agency_remit"] = bad
        with pytest.raises((DomainSdkError, ValueError)):
            validate_artifact_payload(mut, slug="bad-remit")

    # Dangling surface_obligation promise_id is rejected at ingestion.
    dangling = json.loads(json.dumps(base_po))
    dangling["surface_obligations"][0]["promise_id"] = "nonexistent-promise-id"
    with pytest.raises(DomainSdkError, match="dangling surface_obligation"):
        validate_artifact_payload(dangling, slug="dangling-obl")

    # Unbound promise_id is rejected at ingestion.
    unbound = json.loads(json.dumps(base_po))
    unbound["surface_obligations"] = [
        o for o in unbound["surface_obligations"]
        if o["promise_id"] != unbound["promises"][0]["promise_id"]
    ]
    with pytest.raises(DomainSdkError, match="unbound in surface_obligations"):
        validate_artifact_payload(unbound, slug="unbound-promise")
