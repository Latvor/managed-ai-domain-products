"""Tests for real k-ary Products & Products-UX hypergraph standup, anti-stub guard, and discovery."""

from __future__ import annotations

import json
from pathlib import Path
from secrets import token_hex

import pytest
from managed_ai_domain_sdk import incidence as inc
from managed_ai_domain_sdk.types import DomainSdkError
from managed_ai_information.store.domain_api import native_record
from tools import graph_publication as pub

from products_incidence import (
    FORBIDDEN_STUB_LOCATORS,
    PREFIX,
    Receiver,
    is_forbidden_stub_locator,
)
from products_journey_profiler import TRIAD_CHANNELS, profile_journey_graph
from products_occurrences import validate_products_payload
from signals.products_b3_receiver import AuthenticatedProductsB3Receiver, NAMESPACE, SEMANTIC_INDEX
from signals.products_hypergraph_standup import (
    CATALOG_INDEX_SPECS,
    LIVE_JOURNEY_GRAPH_TARGETS,
    STANDUP_CATALOGUE_ID,
    STANDUP_FORMAT,
    build_p_journey_documents,
    build_promise_obligation_graph,
    build_standup_specs,
    build_surface_fiber_graph,
    build_trajectory_discovery_model,
    build_ux_ergonomics_graph,
    effective_route_breadth,
    load_standup_declaration,
    materialize_products_hypergraph,
)
from test_products_incidence import fixture, membus, receiver

ROOT = Path(__file__).resolve().parents[1]
NOW = "2027-01-01T21:00:00+00:00"
DEFECTS = {
    "study_defects_by_ns": {
        "oulipoly-study-a": {"unmet": ["one", "two"]},
        "oulipoly-study-b": {"unmet": ["three"]},
        "oulipoly-study-c": {"unmet": []},
    },
    "ux_defect_summary": {"unmet_count": 4, "conditions": 25, "unsettled_forecasts": 11},
    "latvor_defect_summary": {"open_rows": ["J2", "J7"]},
}


def test_anti_stub_locator_guard_blocks_metadata_pointers():
    from products_incidence import is_forbidden_basis_target

    for bad in (
        "/content/by",
        "/content/author",
        "/content/as_of",
        "/content/also_on_record",
        "/content/assignee",
        "/content/path",
        "/content/artifact_id",
        "/content/title",
    ):
        assert bad in FORBIDDEN_STUB_LOCATORS
        assert is_forbidden_stub_locator(bad) is True
    assert is_forbidden_stub_locator("") is True
    assert is_forbidden_stub_locator(None) is True
    for good in ("/content/rows", "/content/promise", "/content/routes", "/content/key_findings", "/content/not_settled"):
        assert is_forbidden_stub_locator(good) is False
    for bad_target in ("products-hypergraph-standup", "products-graph-standup", "custom-standup-v1"):
        assert is_forbidden_basis_target(bad_target) is True


def test_domain_json_declares_discoverable_products_hypergraphs():
    from managed_ai_information.core.wire_values import sha
    from managed_ai_information.store.selection.domain_selection import DomainSelection

    domain_bytes = (ROOT / "domain.json").read_bytes()
    domain = json.loads(domain_bytes.decode("utf-8"))
    assert "graph_standup" not in domain
    assert STANDUP_CATALOGUE_ID in domain["entry_sources"]
    # Manifest loader must accept domain.json cleanly without unknown top-level keys.
    DomainSelection(ROOT, {"domains": [{"path": "domain.json", "sha256": sha(domain_bytes)}]})
    standup = load_standup_declaration(ROOT / "domain.json")
    assert isinstance(standup, dict)
    assert standup["format"] == STANDUP_FORMAT
    assert standup["home_namespace"] == NAMESPACE
    assert standup["semantic_index_id"] == SEMANTIC_INDEX
    assert set(standup["triad_channels"]) == set(TRIAD_CHANNELS)
    assert set(standup["graphs"].keys()) == {
        "P_Journey",
        "P_Promise_Obligation",
        "P_Surface",
        "P_Release",
        "P_Trajectory_Discovery",
        "P_UX_Ergonomics",
    }
    for gname, gspec in standup["graphs"].items():
        assert gspec["schema_dialect"] == "https://json-schema.org/draft/2020-12/schema", gname
        paths = list(gspec.get("schema_paths") or ())
        if gspec.get("schema_path"):
            paths.append(gspec["schema_path"])
        assert paths, gname
        for rel in paths:
            schema_doc = json.loads((ROOT / rel).read_bytes().decode("utf-8"))
            assert schema_doc["$schema"] == "https://json-schema.org/draft/2020-12/schema", rel

    assert set(standup["semantic_ingestion_targets"].keys()) == {
        "user-journey-ingestion",
        "promise-capability-obligation-ingestion",
        "surface-contextual-fiber-ingestion",
        "capability-release-ingestion",
        "trajectory-signal-discovery-ingestion",
        "ux-ergonomics-ingestion",
    }
    assert set(standup["graphs"]["P_Journey"]["wired_live_journey_records"]) == {
        f"{ns}:{rid}" for ns, rid in LIVE_JOURNEY_GRAPH_TARGETS
    }
    assert standup["catalog_indexes"] == list(CATALOG_INDEX_SPECS)

    # Verify declared_indexes round-trips cleanly through managed-ai-domain-sdk build_domain_pack.
    from managed_ai_domain_sdk.pack import build_domain_pack, declared_indexes_from_pack

    packed = build_domain_pack(ROOT, "a" * 40)
    assert declared_indexes_from_pack(packed) == list(CATALOG_INDEX_SPECS)
    assert set(standup["cross_domain_links"].keys()) == {
        "H_Code",
        "Presentation",
        "Communication",
        "Business",
    }
    for peer in standup["cross_domain_links"].values():
        assert peer["mode"] == "option-b-home-only"
    assert set(standup["defect_targets"].keys()) == {
        "latvor-product",
        "oulipoly-products",
        "oulipoly-products-ux",
        "oulipoly-study-*",
    }
    assert standup["defect_targets"]["oulipoly-study-*"]["study_count"] == 17


def test_p_journey_documents_and_wave758a_trajectory_model_validate():
    docs = build_p_journey_documents()
    assert set(docs.keys()) == {"latvor-limit-stop-and-way-back", "products-ux-workspace-and-queue"}
    for doc in docs.values():
        validate_products_payload("products-journey-graph", doc)
        profile = profile_journey_graph(doc)
        assert isinstance(profile, dict) and profile["journey_id"] == doc["journey_id"]
        assert set(doc["triad_contract"]["channels"]) == set(TRIAD_CHANNELS)

    model = build_trajectory_discovery_model(**DEFECTS)
    validate_products_payload("products-trajectory-signal-discovery", model)
    assert model["format"] == "products-trajectory-signal-discovery/1"
    assert len(model["signal_pipeline"]) == 7
    assert set(model["outcome_families"].keys()) == {
        "desired_conclusion",
        "competing_conclusion",
        "unexpected_conclusion",
        "chasm",
    }
    assert effective_route_breadth({"a": 5, "b": 5}) == pytest.approx(2.0, rel=1e-5)
    assert model["empirical_anchors"]["wave372a_roads"]["illustrated_b_success"] > (
        model["empirical_anchors"]["wave372a_roads"]["unillustrated_b_success"]
    )

    # Validate the new Draft 2020-12 P_Surface, P_Promise_Obligation, and P_UX_Ergonomics builders.
    edition_ref = "managed-ai-domain-products@" + ("a" * 40)
    sf = build_surface_fiber_graph(edition_ref)
    validate_products_payload("products-surface-fiber-graph", sf)
    assert sf["fiber_operator"] == "pi_c(H)"
    assert all(f["verdicts_independent"] is True for f in sf["fibers"])

    po = build_promise_obligation_graph(edition_ref, DEFECTS["latvor_defect_summary"])
    validate_products_payload("products-promise-obligation-graph", po)
    assert len(po["promises"]) >= 2 and len(po["surface_obligations"]) >= 2

    ux = build_ux_ergonomics_graph(edition_ref, DEFECTS["ux_defect_summary"])
    validate_products_payload("products-ux-ergonomics-graph", ux)
    assert ux["wave750a_anti_collapse_guards"]["forbids_static_proxy_substitution"] is True


def test_trajectory_model_reports_the_defects_it_was_given():
    model = build_trajectory_discovery_model(**DEFECTS)
    assert model["empirical_anchors"]["latvor_and_ux_discoverability"] == {
        "latvor_open_rows": ["J2", "J7"],
        "ux_unsettled_forecasts": 11,
        "ux_unmet_conditions": 4,
        "studies_unmet_conditions": 3,
        "studies_count": 3,
    }


@pytest.mark.parametrize("missing", ["unmet_count", "unsettled_forecasts"])
def test_trajectory_model_refuses_an_unmeasured_figure(missing):
    summary = {key: value for key, value in DEFECTS["ux_defect_summary"].items() if key != missing}
    with pytest.raises(KeyError, match=missing):
        build_trajectory_discovery_model(**{**DEFECTS, "ux_defect_summary": summary})


def test_receiver_rejects_stub_locator_in_assertion_recipe(tmp_path):
    with membus(tmp_path) as origin, pub.MembusV2Backend(origin) as store:
        target, selection, registry, _slots = fixture(store, "products.promises/1")
        # Re-publish facts with an 'author' field and attempt to point a slot at /content/author.
        head = dict(id="stubbed-facts", kind="products-evidence", content={"author": "agent", "promise": "real"}, basis=[], relations=[])
        changes = pub.head_changes(store, "test-products", [head], updated_at=NOW)
        saved, = pub.publish_graph_heads(store, "test-products", changes, emit_receipt=False)
        edition = inc.occurrence(saved, pub)
        recipe = selection["owners"]["companion"]["recipes"][0]
        recipe["roles"]["product_identity"][0]["pin"] = dict(zip(inc.EDITION, edition), locator="/content/author")
        product = receiver(selection, registry)
        with pytest.raises(DomainSdkError, match="forbidden metadata stub locator"):
            product.companion("companion", store.get_record)


def test_disposable_membus_full_hypergraph_standup_option_b_and_zero_stubs(tmp_path):
    """End-to-end standup on disposable SelectedWrites Membus with zero foreign writes and zero stubs."""
    admin_token, writer_token = token_hex(32), token_hex(32)
    foreign_namespaces = (
        "latvor-product",
        "oulipoly-products",
        "oulipoly-products-ux",
        "oulipoly-research-studies",
        "latvor-communication",
        "oulipoly-communication",
        "latvor-business-operations",
        "repo-code-review-workflows",
        "repo-managed-ai-domain-presentation",
        "repo-managed-ai-domain-business",
        "oulipoly-study-the-note-says-done",
        "oulipoly-study-nib",
    )
    auth = {
        "mode": "SelectedWrites",
        "protected_namespaces": [NAMESPACE, *foreign_namespaces],
        "tokens": [
            {
                "token": admin_token,
                "principal": {
                    "id": "fixture-admin",
                    "grants": [
                        {"namespace_pattern": ns, "key_prefix": [], "permissions": ["Write"]}
                        for ns in (NAMESPACE, *foreign_namespaces)
                    ],
                },
            },
            {
                "token": writer_token,
                "principal": {
                    "id": "products-incidence-writer",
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
        def seed(ns: str, rec_id: str, kind: str, content: dict):
            head = {"id": rec_id, "kind": kind, "content": content, "basis": [], "relations": []}
            changes = pub.head_changes(admin, ns, [head], updated_at=NOW)
            pub.publish_graph_heads(admin, ns, changes, emit_receipt=False)

        # Seed realistic non-witness records across home and foreign namespaces.
        seed(NAMESPACE, "mod-products_incidence-py", "code-module", {"enrichment": {"blob": "a" * 40, "state": "indexed"}})
        seed(NAMESPACE, "mod-products_capability_release-py", "code-module", {"enrichment": {"blob": "b" * 40, "state": "indexed"}})
        seed("repo-code-review-workflows", "mod-architecture_health-catalogue-json", "code-module", {"enrichment": {"blob": "c" * 40, "state": "indexed"}})
        seed("repo-managed-ai-domain-presentation", "mod-presentation_surface_profiler-py", "code-module", {"enrichment": {"blob": "d" * 40, "state": "indexed"}})
        seed("repo-managed-ai-domain-business", "mod-bindings-binding-json", "code-module", {"enrichment": {"blob": "e" * 40, "state": "indexed"}})
        seed("latvor-business-operations", "business-commercial-probing-graph-latvor", "business-commercial-probing-graph", {"owner": "business"})
        seed("latvor-communication", "decision-p2767-communication-and-products-share-the-meaning-and-keep-their-own-verdicts-20261231", "decision", {"answer": "share meaning, keep independent verdicts"})
        seed("latvor-communication", "obligation-latvor-journey-handoff-to-products-20261225", "obligation", {"in_short": "journey handoff"})
        seed("oulipoly-communication", "00-start-here", "front-page", {"in_short": "communication home"})
        seed("oulipoly-research-studies", "products-five-domains-c321cddc", "research-claim", {"decision": "attainable promised result", "defined": "P1-P4 incidence"})
        seed("oulipoly-research-studies", "study-wave758a-trajectory-signal-discovery-20261227", "research-study", {"wave": "Wave-758A", "key_findings": {"discoverability_gap": "0/38 vs 36/40"}})
        seed("oulipoly-research-studies", "study-wave750a-interactive-communication-ux-20261227", "research-study", {"wave": "Wave-750A", "key_findings": {"design_judgment_misclassification": "101/101"}})
        seed("oulipoly-research-studies", "study-wave392a-unfamiliar-reader-clarity-agency-benefit-20261224", "study", {"question": "does remit stay clear?", "answer": "keep advice vs delegation separate"})
        seed("oulipoly-research-studies", "study-wave767a-product-communication-20261227", "research-study", {"question": "fold?", "decision_rule": "preserve both", "recommendation": "Option B"})
        seed("oulipoly-research-studies", "study-wave804a-latvor-sheaf-20261227", "research-study", {"answer": "scoped deterministic checks", "decision": "retain source occurrences"})
        seed("latvor-product", "surface-shared-workspace-canvas", "product-design-surface", {"title": "Shared Workspace three-space canvas", "summary": "three spaces", "route": "/workspace"})
        seed("latvor-product", "cux-spec-closure-and-restriction", "ux-specification", {"states": ["open", "restricted"], "routes": ["/workspace"], "design_limits": ["no silent drop"]})
        journey_sample = {
            "format": "products-journey-graph/1",
            "journey_id": "sample",
            "entry_node": "n0",
            "terminal_nodes": ["n5"],
            "lens": "journey-continuity-recovery",
            "triad_contract": {"channels": ["C_journey", "C_graph", "C_fidelity"], "mechanism": "A_direct_triad", "model_floor": "flash"},
            "nodes": [{"id": f"n{i}", "kind": "step", "surface": "web", "daily_frequency": 1.0, "cognitive_decisions": 1, "clicks_or_switches": 1, "wait_ms": 100, "recovery_loop_cost": 0.0} for i in range(6)],
            "edges": [{"source": "n0", "target": "n1", "kind": "error"}, {"source": "n1", "target": "n5", "kind": "recovery"}],
        }
        for ns, jid in LIVE_JOURNEY_GRAPH_TARGETS:
            seed(ns, jid, "products-journey-graph", dict(journey_sample, journey_id=jid))
        seed("oulipoly-products", "design-relation-a-pair-needs-its-third", "design-relation", {"in_short": "pair needs third"})
        seed("oulipoly-products", "design-relation-owed-and-lost-on-the-way", "design-relation", {"beside_it": {"note": "reach acting maker"}})
        seed("oulipoly-products", "design-relation-what-let-it-pass-and-what-held", "design-relation", {"by_what_was_changed": {"check": "independent check"}})
        seed("oulipoly-products-ux", "funnel-journey-architecture", "cw-decision", {"bearing": "single plan catalog"})
        seed("oulipoly-products-ux", "cux-spec-console-shell", "ux-specification", {"goal": "console shell", "acceptance": "verified"})
        seed("oulipoly-products-ux", "cux-spec-recovery", "ux-specification", {"routes": ["/recovery"], "closes_when": "verified"})
        seed("latvor-product", "obligation-latvor-limit-stop-and-way-back-owner-return-20261225", "obligation", {
            "as_it_stands": {"says": "6 open"}, "in_short": "limit stop and way back", "order": ["J1", "J2"],
            "has_to_keep_working": ["no words lost"], "rows": [{"id": "J1", "state": "open"}],
            "return_condition": "pinned commit",
        })
        seed("latvor-product", "contract-latvor-model-access-20261225", "design-contract", {"by_audience": {"owner": "sets limit"}, "rules": ["R1"], "promise": "clear refusal", "standing": "active"})
        seed("latvor-product", "contract-latvor-workspace-handoff-20261225", "design-contract", {"refusals": ["402", "409"], "console_outcomes": ["way-back"], "promise": "same room"})
        seed("latvor-product", "index-latvor-launch-order", "operational-readiness-index", {
            "in_short": "launch order", "counts": {"steps": {"all": 43, "left": 34}},
            "finished": ["usage-limit"], "limits": {"scope": "five groups"},
            "built_and_to_be_checked": ["waiting-approvals"], "earlier_list": "dec-26",
        })
        seed("latvor-product", "index-latvor-release-points-and-dev-patch-queue-20261225", "operational-readiness-index", {"counts": {"patches": 10}})
        seed("latvor-product", "observation-latvor-ing-2501-rows-behind-the-two-lists-on-todays-mains-20261227", "observation", {"in_short": "baseline run", "commits": ["abc"], "corrected": ["J6"]})
        seed("latvor-product", "decision-latvor-products-and-communication-share-the-meaning-and-keep-their-own-verdicts-20261231", "decision", {"answer": "independent verdicts"})
        seed("oulipoly-products", "index-oulipoly-products-open-duties", "open-duties-index", {"in_short": "open duties", "how_sure": "measured"})
        seed("oulipoly-products", "open-duties-01-obligations-gaps-letters", "open-duties-table", {"rows": [{"id": "ob1"}]})
        seed("oulipoly-products", "procedure-products-graph-first-20261224", "procedure", {"hypergraph_ingestion_process": "graph-first", "challenger_and_governance_boundaries": "independent"})
        seed("oulipoly-products", "obligation-business-demand-intake-20261225", "obligation", {"title": "demand intake", "owner": "products", "trigger_and_action": "intake"})
        seed("oulipoly-products", "obligation-demonstration-to-communication-20261225", "obligation", {"trigger_and_action": "handoff"})
        seed("oulipoly-products", "obligation-dp3-development-and-semantic-return-20261225", "obligation", {"distinguishing_evidence": "receipt", "return_condition": "verified"})
        seed("oulipoly-products-ux", "00-start-here", "front-page", {"in_short": "ux home", "open_work": ["9 unmet"], "may_not_be_said": ["healthy"]})
        seed("oulipoly-products-ux", "obligation-ux-somebody-keeps-this-graph-and-its-check-20261231", "obligation", {"lines": ["K1", "K2", "K3"], "closes_when": "keeper named", "description": "keep graph"})
        seed("oulipoly-products-ux", "ing2608-reconciliation-own-unmet-conditions-20261231", "graph-verification", {"in_short": "16/25 met", "entered": ["rows"], "closes_when": "all met"})
        seed("oulipoly-products-ux", "ing2608-settlement-48-forecasts-tried-here-20261231", "graph-prediction-settlement", {"in_short": "48 settled", "not_settled": ["f1", "f2"]})
        seed("oulipoly-products-ux", "cux-spec-affiliate-self-serve", "ux-specification", {"routes": ["/aff"], "goal": "self-serve", "boundary": "auth", "design_limits": "no bypass", "acceptance": "verified"})
        seed("oulipoly-products-ux", "surface-console-history", "product-design-surface", {"route": "/history", "state": "open", "failure_states": ["empty"], "summary": "history surface"})
        seed("oulipoly-products-ux", "ing1069-run-sheet-one-pass-for-every-look-still-owed-20261226", "research-protocol", {"every_page": ["home"], "in_short": "looks owed"})
        seed("oulipoly-products-ux", "ing885-task-people-by-ear-by-keys-and-new", "cw-task", {"duties_for_somebody_new": ["walk"], "duties_by_ear_and_by_keys": ["a11y"], "ask_now": ["newcomer"]})
        for tid in (
            "adu-task-fleet-roster-projection", "adu-task-wave-controls",
            "task-gvx-edge-epistemics-contract", "task-pig-approval-decision-grammar",
            "task-pig-stop-control-scope", "task-ux5-adopt-calibrated-partial-stop-wording",
            "task-brand-mark-surface-adoption", "task-rc-console-boundary-contrast",
            "task-rc-sw-phone-nav-and-order", "task-rc-sw-touch-targets",
        ):
            seed("oulipoly-products-ux", tid, "cw-task", {"description": f"repair {tid}", "closes_when": "verified"})
        seed("oulipoly-study-the-note-says-done", "channel-the-outline-without-the-page", "channel-map", {"channels": ["C_journey", "C_graph"]})
        seed("oulipoly-study-the-note-says-done", "channel-one-row-for-the-wall-by-each-way-in", "channel-map", {"beside_the_journey": "wait cost"})
        seed("oulipoly-study-the-note-says-done", "beneath-the-sessions-and-the-day", "thing-beneath", {"marks_and_what_is_there": "notes"})
        seed("oulipoly-study-nib", "design-study-nib", "design-study", {"acceptance": "earned ride"})
        seed("oulipoly-study-nib", "nib-access-cap-stays-on-the-words-when-nothing-may-move", "design-judgment", {"for_whom_and_when": "player"})
        seed("oulipoly-study-nib", "nib-access-count-is-gone-where-somebody-promises", "design-judgment", {"for_whom_and_when": "newcomer"})

        study_recs = {
            "oulipoly-study-the-note-says-done": [
                ("channel-the-outline-without-the-page", {"kind": "channel-map", "content": {"channels": ["C_journey", "C_graph"]}}),
                ("channel-one-row-for-the-wall-by-each-way-in", {"kind": "channel-map", "content": {"beside_the_journey": "wait cost"}}),
                ("beneath-the-sessions-and-the-day", {"kind": "thing-beneath", "content": {"marks_and_what_is_there": "notes"}}),
            ],
            "oulipoly-study-nib": [
                ("design-study-nib", {"kind": "design-study", "content": {"acceptance": "earned ride"}}),
                ("nib-access-cap-stays-on-the-words-when-nothing-may-move", {"kind": "design-judgment", "content": {"for_whom_and_when": "player"}}),
                ("nib-access-count-is-gone-where-somebody-promises", {"kind": "design-judgment", "content": {"for_whom_and_when": "newcomer"}}),
            ],
        }
        study_defects = {
            "oulipoly-study-the-note-says-done": {"unmet": ["forecasts-answered"], "conditions": 51, "met": 35},
            "oulipoly-study-nib": {"unmet": ["an-edition-has-a-mend"], "conditions": 29, "met": 19},
        }
        commit = "a" * 40
        specs = build_standup_specs(
            commit=commit,
            now_iso=NOW,
            resolve_entry=writer.get_record,
            study_records_by_ns=study_recs,
            study_defects_by_ns=study_defects,
            ux_defect_summary={"unmet_count": 4, "conditions": 25, "unsettled_forecasts": 11},
            latvor_defect_summary={"open_rows": ["J1", "J2", "J3", "J4", "J5", "J7"]},
        )

        ux_recipe = json.dumps(specs["products-assertion-ux-qualifies-v1"], default=str)
        assert "Products-UX qualification of 4/25 unmet conditions and 11 unsettled forecasts" in ux_recipe

        # Writer ONLY holds grants on NAMESPACE: any foreign write would fail with HTTP 401!
        result = materialize_products_hypergraph(
            writer,
            commit=commit,
            specs=specs,
            existing_clean_owner_ids=(),
            now_iso=NOW,
        )
        assert result["owners_count"] == 18
        assert result["stub_locator_count"] == 0
        assert result["foreign_relation_count"] == 0
        assert result["hyperedge_groups"] == 18
        assert result["projected_edges"] == result["hyperedge_slots"]
        assert result["projected_edges"] > 150

        # Verify AuthenticatedProductsB3Receiver reads back READY parity + currency with 0 forbidden hits!
        b3 = AuthenticatedProductsB3Receiver(origin, writer, root=ROOT)
        inc_state = b3._inspect_incidence(commit)
        assert inc_state["parity_adverse"] == []
        assert inc_state["parity_gaps"] == []
        assert inc_state["currency_gaps"] == []
        assert inc_state["forbidden_basis"] == []
        assert len(inc_state["owners"]) == 18
        wired_journeys = set()
        for _key, (_ent, doc) in inc_state["owners"].items():
            for pin in doc["basis"]:
                pair = (pin["namespace"], pin["id"])
                if pair in LIVE_JOURNEY_GRAPH_TARGETS:
                    wired_journeys.add(pair)
        assert wired_journeys == set(LIVE_JOURNEY_GRAPH_TARGETS)
        for pred in ("products.promises/1", "products.travels/1", "products.realizes/1", "products.qualifies/1"):
            assert len(inc_state["assertions_by_predicate"].get(pred) or ()) >= 1
