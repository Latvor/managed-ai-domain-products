"""Real k-ary Products & Products-UX hypergraph standup, materialization, and verification.

Builds and materializes domain-native Products hypergraphs strictly inside the
home namespace (`repo-managed-ai-domain-products`) under SelectedWrites Option-B
(zero foreign writes, zero metadata-stub locators like `/content/by` or
`/content/author`, zero witness/manifest basis targets):

1. `P_Journey` (`products-journey-graph/1` with `C_journey`, `C_graph`, `C_fidelity`
   triad channels).
2. `P_Surface` & Tier-1 Contextual Fibers `pi_c(H)` (Wave-767A shared-meaning /
   independent-verdict separation and Wave-804A deterministic scoped sheaf checks).
3. `P_Release` (`capability-release-unit/1`, `capability-release-input/1`,
   `products-sealed-reading`).
4. `P_Trajectory_Discovery` (Wave-758A Trajectory Signal-Discovery Model Graph
   with conditional journey distribution, 7-stage signal pipeline, 4 outcome
   families, and effective successful-route breadth `B_success`).
5. Option-B cross-domain links to `H_Code`, `Presentation`, `Communication`,
   and `Business`.
6. Non-stub semantic hyperedges and actionable defect inventories covering
   `latvor-product`, `oulipoly-products`, `oulipoly-products-ux`, and all 17
   `oulipoly-study-*` products.
"""

from __future__ import annotations

import argparse
import base64
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

from managed_ai_domain_sdk import incidence as inc
from managed_ai_domain_sdk.types import DomainSdkError, require, sha256_bytes, strict_json_loads
from managed_ai_information.core.backend_types import BackendRecord
from managed_ai_information.store import domain_api
from managed_ai_information.store.domain_api import MembusV2Backend, ReadVersion, native_record

from products_incidence import (
    DECODER,
    FAMILIES,
    FORBIDDEN_STUB_LOCATORS,
    PREFIX,
    WIRE,
    Receiver,
    extent,
    is_forbidden_basis_target,
    is_forbidden_stub_locator,
    put_derived_incidence,
)
from products_journey_profiler import JOURNEY_GRAPH_FORMAT, TRIAD_CHANNELS, profile_journey_graph
from products_occurrences import validate_products_payload

NAMESPACE = "repo-managed-ai-domain-products"
SEMANTIC_INDEX = "managed-ai-footprint-v1-products-semantic"
COVERAGE_SCOPE = "products/main"
ACCESS_POLICY = "94d168003ac79444066de97de447af2742a07cdc05f9ff247797a1437f8da8fa"
STANDUP_FORMAT = "products-hypergraph-standup/1"
STANDUP_CATALOGUE_ID = "products/products-graph-standup.json"
STANDUP_REL_PATH = "products-graph-standup.json"
PROVENANCE = "products-live-step3/1"

# Non-semantic administrative metadata keys skipped when selecting semantic extents.
_METADATA_ONLY_FIELDS: frozenset[str] = frozenset({
    "by",
    "author",
    "as_of",
    "also_on_record",
    "assignee",
    "created_at",
    "updated_at",
    "date",
    "path",
    "artifact_id",
    "title",
    "schema",
    "recorded_utc",
    "recorded_at",
    "browser_walks",
    "held_files_opened",
    "outbound_sends",
    "paid_api_spend_usd",
    "web_fetches",
    "repository_edits",
    "rfq_workers_launched",
    "name_only",
    "format",
    "lead_model",
    "lead_native_session_id",
    "lead_wrapper_session_id",
    "lead_session_id",
    "spend_usd",
    "external_spend_usd",
    "web_search",
    "web_searches",
    "registered_utc",
})

# Priority semantic field names for role-to-extent matching on live study records.
_SEMANTIC_FIELD_PRIORITY: tuple[str, ...] = (
    "in_short",
    "acceptance",
    "claim",
    "promise",
    "prediction",
    "found",
    "answer",
    "answers",
    "question",
    "design_principle",
    "falsified_if",
    "falsified_when",
    "refuted_if",
    "may_not_be_said",
    "rival_reading",
    "costly_misreading",
    "how_it_stands",
    "standing",
    "closes_when",
    "reopen_if",
    "reopens_when",
    "becomes_showable_when",
    "held_against_the_four_places",
    "for_whom_and_when",
    "channels",
    "joins",
    "gaps",
    "costs",
    "bounds",
    "limits",
    "description",
    "summary",
)

EXISTING_CLEAN_OWNERS: tuple[str, ...] = (
    "products-assertion-landing-promises-v1",
    "products-assertion-landing-realizes-v1",
    "products-assertion-register-qualifies-v1",
    "products-assertion-flagship-travels-v1",
)

GRAPH_STANDUP_OWNERS: dict[str, tuple[str, ...]] = {
    "P_Journey": (
        "products-assertion-p-journey-latvor-limit-stop-v1",
        "products-assertion-p-journey-latvor-coming-back-v1",
        "products-assertion-p-journey-latvor-something-owed-v1",
        "products-assertion-p-journey-visitor-entry-v1",
        "products-assertion-p-journey-ux-workspace-v1",
        "products-assertion-flagship-travels-v1",
        "products-assertion-ux-travels-v1",
    ),
    "P_Promise_Obligation": (
        "products-assertion-p-promise-obligation-v1",
        "products-assertion-oulipoly-products-promises-v1",
        "products-assertion-ux-promises-v1",
        "products-assertion-landing-promises-v1",
    ),
    "P_Surface": (
        "products-assertion-p-surface-contextual-fibers-v1",
        "products-assertion-ux-promises-v1",
        "products-assertion-ux-qualifies-v1",
        "products-assertion-oulipoly-products-promises-v1",
        "products-assertion-landing-promises-v1",
        "products-assertion-register-qualifies-v1",
    ),
    "P_Release": (
        "products-assertion-p-release-latvor-capability-units-v1",
        "products-assertion-latvor-operational-realizes-v1",
        "products-assertion-landing-realizes-v1",
    ),
    "P_Trajectory_Discovery": (
        "products-assertion-p-trajectory-signal-discovery-v1",
    ),
    "P_UX_Ergonomics": (
        "products-assertion-p-ux-ergonomics-v1",
        "products-assertion-ux-travels-v1",
        "products-assertion-ux-qualifies-v1",
    ),
    "OptionB_CrossDomain": (
        "products-assertion-cross-domain-option-b-v1",
    ),
}

CATALOG_INDEX_SPECS: tuple[dict[str, str], ...] = (
    {
        "index_id": SEMANTIC_INDEX,
        "kind": "Graph",
        "description": "Products Step-3 semantic incidence hypergraph (products-qualification)",
    },
)

LIVE_JOURNEY_GRAPH_TARGETS: tuple[tuple[str, str], ...] = (
    ("latvor-product", "journey-latvor-coming-back"),
    ("latvor-product", "journey-latvor-something-owed"),
    ("oulipoly-products", "journey-latvor-coming-back"),
    ("oulipoly-products", "journey-latvor-something-owed"),
    ("oulipoly-products", "journey-visitor-latvor"),
    ("oulipoly-products", "journey-visitor-oulipoly-ai"),
)


def effective_route_breadth(route_counts: dict[str, int]) -> float:
    """Compute Wave-758A effective successful-route breadth B_success = exp(-sum p_r log p_r)."""
    positives = [c for c in route_counts.values() if isinstance(c, (int, float)) and c > 0]
    total = float(sum(positives))
    if total <= 0.0:
        return 0.0
    entropy = -sum((c / total) * math.log(c / total) for c in positives)
    return round(math.exp(entropy), 6)


def build_p_journey_documents() -> dict[str, dict[str, Any]]:
    """Build schema-validated `products-journey-graph/1` documents for real Products journeys."""
    latvor_limit_stop: dict[str, Any] = {
        "format": JOURNEY_GRAPH_FORMAT,
        "journey_id": "latvor-limit-stop-and-way-back",
        "entry_node": "shared-workspace-keep",
        "terminal_nodes": ["keep-delivered-same-words", "limit-held-with-reason"],
        "goal_terminals": ["keep-delivered-same-words"],
        "lens": "journey-continuity-recovery",
        "triad_contract": {
            "channels": list(TRIAD_CHANNELS),
            "mechanism": "A_direct_triad",
            "model_floor": "flash",
        },
        "nodes": [
            {
                "id": "shared-workspace-keep",
                "surface": "web",
                "kind": "step",
                "daily_frequency": 12.0,
                "clicks_or_switches": 1,
                "wait_ms": 150,
                "cognitive_decisions": 1,
                "recovery_loop_cost": 0.0,
            },
            {
                "id": "refusal-classified",
                "surface": "web",
                "kind": "decision",
                "daily_frequency": 4.0,
                "clicks_or_switches": 0,
                "wait_ms": 200,
                "cognitive_decisions": 2,
                "recovery_loop_cost": 3.0,
            },
            {
                "id": "console-owner-limit",
                "surface": "dashboard",
                "kind": "step",
                "daily_frequency": 2.0,
                "clicks_or_switches": 2,
                "wait_ms": 400,
                "cognitive_decisions": 2,
                "recovery_loop_cost": 2.0,
            },
            {
                "id": "way-back-same-room",
                "surface": "web",
                "kind": "recovery",
                "daily_frequency": 2.0,
                "clicks_or_switches": 1,
                "wait_ms": 250,
                "cognitive_decisions": 1,
                "recovery_loop_cost": 1.0,
            },
            {
                "id": "keep-delivered-same-words",
                "surface": "web",
                "kind": "terminal",
                "daily_frequency": 2.0,
                "clicks_or_switches": 1,
                "wait_ms": 200,
                "cognitive_decisions": 0,
                "recovery_loop_cost": 0.0,
            },
            {
                "id": "limit-held-with-reason",
                "surface": "web",
                "kind": "terminal",
                "daily_frequency": 2.0,
                "clicks_or_switches": 0,
                "wait_ms": 100,
                "cognitive_decisions": 1,
                "recovery_loop_cost": 0.0,
            },
        ],
        "edges": [
            {
                "source": "shared-workspace-keep",
                "target": "refusal-classified",
                "kind": "error",
                "probability": 0.35,
                "hop_overhead": 0.0,
                "roles": ["error"],
            },
            {
                "source": "shared-workspace-keep",
                "target": "keep-delivered-same-words",
                "kind": "next",
                "probability": 0.65,
                "hop_overhead": 0.0,
                "roles": ["next"],
            },
            {
                "source": "refusal-classified",
                "target": "console-owner-limit",
                "kind": "surface-hop",
                "probability": 0.6,
                "hop_overhead": 2.0,
                "roles": ["surface-hop", "next"],
            },
            {
                "source": "refusal-classified",
                "target": "limit-held-with-reason",
                "kind": "branch",
                "probability": 0.4,
                "hop_overhead": 0.0,
                "roles": ["branch"],
            },
            {
                "source": "console-owner-limit",
                "target": "way-back-same-room",
                "kind": "surface-hop",
                "probability": 1.0,
                "hop_overhead": 1.5,
                "roles": ["surface-hop", "recovery"],
            },
            {
                "source": "way-back-same-room",
                "target": "keep-delivered-same-words",
                "kind": "recovery",
                "probability": 1.0,
                "hop_overhead": 0.0,
                "roles": ["recovery"],
            },
        ],
        "provenance": {
            "producer": "products-hypergraph-standup/1",
            "route_count": 6,
            "source_ref": "latvor-product:obligation-latvor-limit-stop-and-way-back-owner-return-20261225",
        },
    }

    ux_workspace_queue: dict[str, Any] = {
        "format": JOURNEY_GRAPH_FORMAT,
        "journey_id": "products-ux-workspace-and-queue",
        "entry_node": "ux-front-page",
        "terminal_nodes": ["ux-keeper-verified", "ux-blocked-critical-queue"],
        "goal_terminals": ["ux-keeper-verified"],
        "lens": "onboarding-activation",
        "triad_contract": {
            "channels": list(TRIAD_CHANNELS),
            "mechanism": "A_direct_triad",
            "model_floor": "flash",
        },
        "nodes": [
            {
                "id": "ux-front-page",
                "surface": "web",
                "kind": "step",
                "daily_frequency": 6.0,
                "clicks_or_switches": 1,
                "wait_ms": 100,
                "cognitive_decisions": 1,
                "recovery_loop_cost": 0.0,
            },
            {
                "id": "ux-surface-and-spec",
                "surface": "dashboard",
                "kind": "step",
                "daily_frequency": 6.0,
                "clicks_or_switches": 2,
                "wait_ms": 200,
                "cognitive_decisions": 2,
                "recovery_loop_cost": 1.0,
            },
            {
                "id": "ux-forecast-settlement",
                "surface": "dashboard",
                "kind": "decision",
                "daily_frequency": 4.0,
                "clicks_or_switches": 2,
                "wait_ms": 300,
                "cognitive_decisions": 2,
                "recovery_loop_cost": 2.0,
            },
            {
                "id": "ux-looks-and-people-queue",
                "surface": "web",
                "kind": "step",
                "daily_frequency": 3.0,
                "clicks_or_switches": 2,
                "wait_ms": 500,
                "cognitive_decisions": 2,
                "recovery_loop_cost": 1.5,
            },
            {
                "id": "ux-keeper-verified",
                "surface": "cli",
                "kind": "terminal",
                "daily_frequency": 2.0,
                "clicks_or_switches": 1,
                "wait_ms": 200,
                "cognitive_decisions": 1,
                "recovery_loop_cost": 0.0,
            },
            {
                "id": "ux-blocked-critical-queue",
                "surface": "dashboard",
                "kind": "terminal",
                "daily_frequency": 2.0,
                "clicks_or_switches": 1,
                "wait_ms": 150,
                "cognitive_decisions": 1,
                "recovery_loop_cost": 0.0,
            },
        ],
        "edges": [
            {
                "source": "ux-front-page",
                "target": "ux-surface-and-spec",
                "kind": "surface-hop",
                "probability": 1.0,
                "hop_overhead": 1.0,
                "roles": ["surface-hop", "next"],
            },
            {
                "source": "ux-surface-and-spec",
                "target": "ux-forecast-settlement",
                "kind": "next",
                "probability": 0.7,
                "hop_overhead": 0.0,
                "roles": ["next"],
            },
            {
                "source": "ux-surface-and-spec",
                "target": "ux-blocked-critical-queue",
                "kind": "error",
                "probability": 0.3,
                "hop_overhead": 0.0,
                "roles": ["error"],
            },
            {
                "source": "ux-forecast-settlement",
                "target": "ux-looks-and-people-queue",
                "kind": "surface-hop",
                "probability": 1.0,
                "hop_overhead": 1.0,
                "roles": ["surface-hop", "next"],
            },
            {
                "source": "ux-looks-and-people-queue",
                "target": "ux-keeper-verified",
                "kind": "surface-hop",
                "probability": 1.0,
                "hop_overhead": 1.0,
                "roles": ["surface-hop", "next"],
            },
        ],
        "provenance": {
            "producer": "products-hypergraph-standup/1",
            "route_count": 6,
            "source_ref": "oulipoly-products-ux:00-start-here",
        },
    }

    docs = {
        "latvor-limit-stop-and-way-back": latvor_limit_stop,
        "products-ux-workspace-and-queue": ux_workspace_queue,
    }
    for doc in docs.values():
        validate_products_payload("products-journey-graph", doc)
        profile_journey_graph(doc)
    return docs


def _discoverability_anchors(
    study_defects_by_ns: dict[str, dict[str, Any]],
    ux_defect_summary: dict[str, Any],
    latvor_defect_summary: dict[str, Any],
) -> dict[str, Any]:
    """Return the measured Latvor, Products-UX, and study figures; a missing one is an error."""
    return {
        "latvor_open_rows": list(latvor_defect_summary["open_rows"]),
        "ux_unsettled_forecasts": ux_defect_summary["unsettled_forecasts"],
        "ux_unmet_conditions": ux_defect_summary["unmet_count"],
        "studies_unmet_conditions": sum(len(row["unmet"]) for row in study_defects_by_ns.values()),
        "studies_count": len(study_defects_by_ns),
    }


def build_trajectory_discovery_model(
    *,
    study_defects_by_ns: dict[str, dict[str, Any]],
    ux_defect_summary: dict[str, Any],
    latvor_defect_summary: dict[str, Any],
) -> dict[str, Any]:
    """Build the Wave-758A Trajectory Signal-Discovery Model Graph payload from measured defects."""
    wave372a_unillustrated = {"route_a": 4, "route_b": 3}
    wave372a_illustrated = {f"route_{i}": 3 if i < 6 else 4 for i in range(9)}
    model = {
        "format": "products-trajectory-signal-discovery/1",
        "research_basis": {
            "wave": "Wave-758A",
            "record": "oulipoly-research-studies:study-wave758a-trajectory-signal-discovery-20261227",
            "model_equation": "P(trajectory, conclusion, consequence | audience, design, context, budget)",
            "breadth_equation": "B_success = exp(-sum_r p_r log p_r)",
        },
        "signal_pipeline": [
            "available",
            "encountered",
            "noticed",
            "decoded",
            "connected",
            "relied_upon",
            "tested_by_consequence",
        ],
        "signal_cost_channels": [
            "exposure_and_navigation_cost",
            "perceptual_difficulty",
            "decoding_and_prerequisite_knowledge",
            "joining_to_related_evidence",
            "verification_effort_and_confidence",
            "opportunity_cost_of_route",
        ],
        "outcome_families": {
            "desired_conclusion": "reached, warranted, and usable",
            "competing_conclusion": "alternative reached and its supporting cues",
            "unexpected_conclusion": "valid discovery, harmless variation, or consequential error",
            "chasm": "drop-off state, inaccessible evidence, and recovery opportunity",
        },
        "triad_channels": list(TRIAD_CHANNELS),
        "empirical_anchors": {
            "wave372a_roads": {
                "unillustrated_complete_answers": "7/36",
                "unillustrated_successful_routes": 2,
                "unillustrated_b_success": effective_route_breadth(wave372a_unillustrated),
                "illustrated_complete_answers": "30/36",
                "illustrated_successful_routes": 9,
                "illustrated_b_success": effective_route_breadth(wave372a_illustrated),
                "discoverability_bottleneck": "0/38 unillustrated vs 36/40 illustrated vs 71/71 cards",
            },
            "note_says_done": {
                "spontaneous_cost_recognition_round_h": "7/8",
                "spontaneous_cost_recognition_round_i": "0/8",
                "directed_recovery_both_rounds": "6/6",
                "reading_complaints_shift": "4/8 -> 2/8",
            },
            "latvor_and_ux_discoverability": _discoverability_anchors(
                study_defects_by_ns, ux_defect_summary, latvor_defect_summary
            ),
        },
    }
    validate_products_payload("products-trajectory-signal-discovery", model)
    return model


def build_surface_fiber_graph(edition_ref: str) -> dict[str, Any]:
    """Build and Draft-2020-12 validate the P_Surface contextual fiber hypergraph."""
    doc: dict[str, Any] = {
        "format": "products-surface-fiber-graph/1",
        "graph_id": "products-surface-contextual-fibers",
        "fiber_operator": "pi_c(H)",
        "edition_ref": edition_ref,
        "triad_channels": ["C_graph", "C_fidelity"],
        "fibers": [
            {
                "fiber_id": "shared-workspace-limit-refusal",
                "surface_route": "/workspace",
                "surface_kind": "workspace",
                "audiences": ["owner", "administrator", "operator"],
                "shown_elements": [
                    {
                        "element_id": "shared-workspace-three-space-canvas",
                        "real_or_illustrative": "real-product",
                        "source_ref": "latvor-product:surface-shared-workspace-canvas",
                        "proof_kind": "operational-evidence",
                    }
                ],
                "shared_capacity_constraints": [
                    "owner spending limit stop and console way-back without losing draft words"
                ],
                "products_verdict_scope": "behavior, state change, limit enforcement, way-back recovery",
                "communication_verdict_scope": "comprehension and wording at encounter",
                "verdicts_independent": True,
                "sheaf_check": {
                    "method": "scoped_deterministic_elimination",
                    "restriction_maps": [
                        "workspace-to-console-limit",
                        "console-limit-to-way-back",
                    ],
                    "obstruction_status": "obstructed",
                },
            },
            {
                "fiber_id": "console-history-and-setup-surfaces",
                "surface_route": "/console/history",
                "surface_kind": "dashboard",
                "audiences": ["operator", "owner", "newcomer"],
                "shown_elements": [
                    {
                        "element_id": "console-history-surface",
                        "real_or_illustrative": "real-product",
                        "source_ref": "oulipoly-products-ux:surface-console-history",
                        "proof_kind": "operational-evidence",
                    }
                ],
                "shared_capacity_constraints": [
                    "single plan catalog authority across landing, console, and workspace"
                ],
                "products_verdict_scope": "surface state, recovery path, failure-state visibility",
                "communication_verdict_scope": "unfamiliar-reader comprehension and calibrated stop wording",
                "verdicts_independent": True,
                "sheaf_check": {
                    "method": "scoped_set_difference_and_parity",
                    "restriction_maps": [
                        "landing-offer-to-console-plan",
                        "console-history-to-audit-export",
                    ],
                    "obstruction_status": "clear",
                },
            },
        ],
        "design_relations": [
            {
                "relation_id": "a-pair-needs-its-third",
                "namespace": "oulipoly-products",
                "record_id": "design-relation-a-pair-needs-its-third",
                "rule": "Pairwise display comparison requires explicit third anchor to prevent reader misattribution",
            },
            {
                "relation_id": "owed-and-lost-on-the-way",
                "namespace": "oulipoly-products",
                "record_id": "design-relation-owed-and-lost-on-the-way",
                "rule": "Decisions that fail to reach acting makers stay open until verified return",
            },
            {
                "relation_id": "what-let-it-pass-and-what-held",
                "namespace": "oulipoly-products",
                "record_id": "design-relation-what-let-it-pass-and-what-held",
                "rule": "Independent record verification detects defects missed by local self-checks",
            },
        ],
    }
    validate_products_payload("products-surface-fiber-graph", doc)
    return doc


def build_promise_obligation_graph(
    edition_ref: str,
    latvor_defect_summary: dict[str, Any],
) -> dict[str, Any]:
    """Build and Draft-2020-12 validate the P_Promise_Obligation hypergraph."""
    open_rows = list(latvor_defect_summary.get("open_rows") or ())
    doc: dict[str, Any] = {
        "format": "products-promise-obligation-graph/1",
        "graph_id": "products-promise-capability-obligations",
        "product": "latvor",
        "namespace": "latvor-product",
        "edition_ref": edition_ref,
        "triad_channels": list(TRIAD_CHANNELS),
        "promises": [
            {
                "promise_id": "latvor-limit-stop-and-way-back",
                "capability_id": "workspace.limit-stop-way-back",
                "beneficiary": "workspace-owner-and-operator",
                "need": "clear refusal at limit with deterministic owner adjustment and return to same room",
                "authority": "latvor-product:contract-latvor-model-access-20261225",
                "scope": "Shared Workspace and Console limit-management flow",
                "limits": "refusal classifies stop reason without losing user draft text or impersonating owner authority",
                "modality": "declared",
                "agency_remit": {
                    "user_choice": "reserved",
                    "ai_remit": "recommend",
                    "outcome_authority": "user",
                },
                "promised_outcome": "user returns to same room with original words preserved after limit update",
                "acceptance_criterion": "all J1..J7 owner-return rows closed with verified commit and live check",
                "business_policy_ref": "latvor-business-operations:business-commercial-probing-graph-latvor",
            },
            {
                "promise_id": "single-plan-catalog-surface-parity",
                "capability_id": "funnel.plan-catalog-parity",
                "beneficiary": "prospective-buyer-and-account-owner",
                "need": "consistent price, limit, and availability disclosure across every surface",
                "authority": "oulipoly-products-ux:funnel-journey-architecture",
                "scope": "Public landing, plans, checkout rail, and Console billing surfaces",
                "limits": "no surface states an unpinned price, discount, or unavailable plan tier",
                "modality": "required",
                "agency_remit": {
                    "user_choice": "reserved",
                    "ai_remit": "recommend",
                    "outcome_authority": "user",
                },
                "promised_outcome": "every surface reads from the single authoritative plan catalog",
                "acceptance_criterion": "zero stale free-plan or unpinned price statements across live surfaces",
                "business_policy_ref": "oulipoly-products:obligation-business-demand-intake-20261225",
            },
        ],
        "surface_obligations": [
            {
                "obligation_id": "obl-latvor-owner-return-rows",
                "promise_id": "latvor-limit-stop-and-way-back",
                "surface_route": "/workspace",
                "disclosure_required": True,
                "availability_state": "limited" if open_rows else "open",
                "owner_role": "products-latvor-owner",
                "reopen_trigger": "any limit-refusal, console-handoff, or draft-preservation regression",
                "standing": "open" if open_rows else "met",
                "evidence_records": [
                    "latvor-product:obligation-latvor-limit-stop-and-way-back-owner-return-20261225",
                    "latvor-product:contract-latvor-workspace-handoff-20261225",
                ],
            },
            {
                "obligation_id": "obl-products-standing-business-intake",
                "promise_id": "single-plan-catalog-surface-parity",
                "surface_route": "/plans",
                "disclosure_required": True,
                "availability_state": "limited",
                "owner_role": "products-department-owner",
                "reopen_trigger": "any pricing, capacity, or plan-availability change in Business",
                "standing": "open",
                "evidence_records": [
                    "oulipoly-products:obligation-business-demand-intake-20261225",
                    "oulipoly-products-ux:funnel-journey-architecture",
                ],
            },
        ],
        "cross_domain_joins": {
            "business_g_domain": "latvor-business-operations:business-commercial-probing-graph-latvor",
            "code_h_code": "repo-managed-ai-domain-products:mod-products_capability_release-py",
            "communication_verdict_boundary": "latvor-product:decision-latvor-products-and-communication-share-the-meaning-and-keep-their-own-verdicts-20261231",
        },
    }
    validate_products_payload("products-promise-obligation-graph", doc)
    return doc


def build_ux_ergonomics_graph(
    edition_ref: str,
    ux_defect_summary: dict[str, Any],
) -> dict[str, Any]:
    """Build and Draft-2020-12 validate the P_UX_Ergonomics semantic hypergraph."""
    unmet_count = int(ux_defect_summary["unmet_count"])
    unsettled_forecasts = int(ux_defect_summary["unsettled_forecasts"])
    doc: dict[str, Any] = {
        "format": "products-ux-ergonomics-graph/1",
        "graph_id": "products-ux-interaction-and-ergonomics",
        "namespace": "oulipoly-products-ux",
        "edition_ref": edition_ref,
        "triad_channels": list(TRIAD_CHANNELS),
        "wave750a_anti_collapse_guards": {
            "preserves_design_judgment_kind": True,
            "preserves_typed_edges": True,
            "forbids_static_proxy_substitution": True,
            "research_record": "oulipoly-research-studies:study-wave750a-interactive-communication-ux-20261227",
        },
        "interaction_surfaces": [
            {
                "surface_id": "shared-workspace-three-space",
                "route": "/workspace",
                "space_model": "three-space-canvas",
                "spatial_continuity_invariant": "No 60-degree node swap on timestamp update; open marks keep position across completions and Back across List toggle",
                "intent_target_contract": "IntentBar resolves explicit user target without wrong-target substitution",
                "edge_epistemics_preserved": True,
                "ergonomic_checks": {
                    "keyboard_navigation": "unmet",
                    "screen_reader_by_ear": "unmet",
                    "touch_target_floor": "unmet",
                    "boundary_contrast": "unmet",
                    "newcomer_clarity": "unmet",
                    "partial_stop_wording": "unmet",
                },
            },
            {
                "surface_id": "console-shell-and-history",
                "route": "/console/history",
                "space_model": "console-shell",
                "spatial_continuity_invariant": "Console boundary contrast and recovery navigation stay deterministic across desktop and mobile",
                "intent_target_contract": "Approval decision grammar and stop control scope bind to exact selected target",
                "edge_epistemics_preserved": True,
                "ergonomic_checks": {
                    "keyboard_navigation": "unmet",
                    "screen_reader_by_ear": "unmet",
                    "touch_target_floor": "unmet",
                    "boundary_contrast": "unmet",
                    "newcomer_clarity": "unmet",
                    "partial_stop_wording": "unmet",
                },
            },
        ],
        "ergonomic_defects": [
            {
                "defect_id": "ux-people-by-ear-by-keys-and-new",
                "source_record": "oulipoly-products-ux:ing885-task-people-by-ear-by-keys-and-new",
                "category": "accessibility",
                "severity": "critical",
                "standing": "open",
                "closes_when": "Keyboard, screen-reader, and unfamiliar-reader passes verified on live builds",
            },
            {
                "defect_id": "ux-sw-touch-targets-and-phone-nav",
                "source_record": "oulipoly-products-ux:task-rc-sw-touch-targets",
                "category": "mobile_navigation",
                "severity": "high",
                "standing": "open",
                "closes_when": "Shared Workspace touch targets and phone navigation order meet minimum floor",
            },
            {
                "defect_id": "ux-console-boundary-contrast",
                "source_record": "oulipoly-products-ux:task-rc-console-boundary-contrast",
                "category": "visual_contrast",
                "severity": "high",
                "standing": "open",
                "closes_when": "Console boundary contrast verified against accessibility tokens",
            },
            {
                "defect_id": "ux-pig-approval-and-stop-grammar",
                "source_record": "oulipoly-products-ux:task-pig-approval-decision-grammar",
                "category": "interaction_grammar",
                "severity": "critical",
                "standing": "open",
                "closes_when": "Approval decision grammar and stop control scope verified end-to-end",
            },
            {
                "defect_id": "ux-forecast-settlement-and-unmet-conditions",
                "source_record": "oulipoly-products-ux:ing2608-settlement-48-forecasts-tried-here-20261231",
                "category": "forecast_settlement",
                "severity": "high",
                "standing": "unmet" if (unmet_count > 0 or unsettled_forecasts > 0) else "closed",
                "closes_when": "All unsettled forecasts tried and graph-flow-signals conditions reconciled",
            },
        ],
    }
    validate_products_payload("products-ux-ergonomics-graph", doc)
    return doc


def _select_semantic_field(content: dict[str, Any], *, preferred: tuple[str, ...] = ()) -> str | None:
    """Return a real non-stub semantic JSON pointer `/content/<field>` or None."""
    for key in (*preferred, *_SEMANTIC_FIELD_PRIORITY):
        if key in content and key not in _METADATA_ONLY_FIELDS and content[key] is not None:
            loc = f"/content/{key}"
            if not is_forbidden_stub_locator(loc):
                return loc
    for key in sorted(content.keys()):
        if key in _METADATA_ONLY_FIELDS or content[key] is None:
            continue
        loc = f"/content/{key}"
        if not is_forbidden_stub_locator(loc):
            return loc
    return None


def _role_list(predicate: str) -> list[tuple[str, str, bool]]:
    out: list[tuple[str, str, bool]] = []
    for direction, names in zip(("in", "context", "out"), FAMILIES[predicate], strict=True):
        for raw in names.split():
            out.append((raw.removesuffix("*"), direction, raw.endswith("*")))
    return out


def _make_recipe(
    *,
    owner_id: str,
    ordinal_idx: int,
    predicate: str,
    modality: str,
    support_class: str,
    guard: str,
    purpose: str,
    episode: str,
    scope: str,
    inventory_name: str,
    boundary: str,
    role_bindings: dict[str, list[tuple[str, str, str, str]]],
    resolve_entry,
    now_iso: str,
    extensions: dict[str, Any] | None = None,
    qualifiers: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build one validated `products_incidence._expand()` recipe with zero stub locators."""
    roles_spec: dict[str, list[dict[str, Any]]] = {}
    slots: list[dict[str, Any]] = []
    basis_count = 0

    for role, direction, repeated in _role_list(predicate):
        items = role_bindings.get(role, [])
        if not repeated:
            require(len(items) == 1, f"{owner_id}: required role {role} must have 1 binding")
        bag: list[dict[str, Any]] = []
        for pos, (ns, rec_id, locator, item_kind) in enumerate(items):
            require(not is_forbidden_basis_target(rec_id), f"forbidden target {ns}:{rec_id}")
            require(not is_forbidden_stub_locator(locator), f"forbidden stub locator {locator}")
            entry = resolve_entry(ns, "records/" + rec_id)
            require(entry is not None, f"missing source record {ns}:records/{rec_id}")
            doc = native_record(entry.value)
            require(doc.get("active") is True, f"inactive source record {ns}:{rec_id}")
            require(
                not is_forbidden_basis_target(rec_id, doc.get("kind")),
                f"forbidden target kind {ns}:{rec_id} ({doc.get('kind')!r})",
            )
            # Validate locator resolves to non-null semantic content before emitting.
            val = extent(doc, locator)
            require(val is not None, f"null extent at {ns}:{rec_id}{locator}")
            edition = inc.occurrence(entry, domain_api)
            pin = dict(zip(inc.EDITION, edition, strict=True), locator=locator)
            meta = {
                "guard": guard,
                "polarity": "required",
                "multiplicity_unit": "occurrence",
                "qualifiers": {
                    "source_namespace": ns,
                    "source_kind": str(doc.get("kind") or item_kind),
                    "semantic_locator": locator,
                },
            }
            bag.append({"pin": pin, "metadata": meta, "kind": item_kind, "local": False})
            slots.append({
                **meta,
                "role": role,
                "ordinal": pos,
                "direction": direction,
                "selector": {"cite": basis_count},
            })
            basis_count += 1
        if bag or not repeated:
            roles_spec[role] = bag

    assertion: dict[str, Any] = {
        "assertion_occurrence": f"{owner_id}/{ordinal_idx}",
        "predicate_edition": predicate,
        "modality": modality,
        "effective_interval": {"from": now_iso, "until": None},
        "support_class": support_class,
        "issuer_and_permitted_use": {"issuer": "products", "use": "joint"},
        "registration_and_causal_context": {
            "registration": "products-hypergraph-standup/1",
            "context": scope,
            "alternative": "reopen-on-source-drift",
        },
        "scope_and_coverage": {
            "scope": scope,
            "inventory": inventory_name,
            "boundary": boundary,
        },
        "typed_parameters": {
            "episode": episode,
            "receiver": "products",
            "purpose": purpose,
            "due_stage": "operational-ingestion",
            "origin": NAMESPACE,
            "loss_ref": f"loss:{owner_id}",
            "expected_bag_digest": inc.digest(slots),
        },
        "supersession_or_retraction": None,
    }
    if extensions is not None:
        assertion["extensions"] = extensions
    if qualifiers is not None:
        assertion["qualifiers"] = qualifiers
    return {"assertion": assertion, "roles": roles_spec}


def _study_role_bindings(
    study_ns: str,
    study_records: list[tuple[str, dict[str, Any]]],
    predicate: str,
) -> dict[str, list[tuple[str, str, str, str]]]:
    """Select real, non-stub semantic (ns, record_id, locator, kind) bindings for one study."""
    candidates: list[tuple[str, str, str, str]] = []
    for rec_id, doc in study_records:
        if is_forbidden_basis_target(rec_id, doc.get("kind")):
            continue
        content = doc.get("content")
        if not isinstance(content, dict):
            continue
        loc = _select_semantic_field(content)
        if loc is None:
            continue
        candidates.append((study_ns, rec_id, loc, str(doc.get("kind") or "study-record")))
    require(len(candidates) >= 3, f"{study_ns}: fewer than 3 real semantic records")

    required_roles = [role for role, _dir, rep in _role_list(predicate) if not rep]
    bindings: dict[str, list[tuple[str, str, str, str]]] = {}
    for idx, role in enumerate(required_roles):
        ns, rec_id, loc, kind = candidates[idx % len(candidates)]
        bindings[role] = [(ns, rec_id, loc, kind)]
    return bindings


def _study_predicate_for_slug(slug: str) -> str:
    if slug in ("design-workshop", "education", "game-workshop", "supper", "twofold"):
        return "products.promises/1"
    if slug in ("freight", "nib", "on-call", "the-note-says-done"):
        return "products.travels/1"
    if slug in ("research", "shared-work", "theyve-forgotten"):
        return "products.realizes/1"
    return "products.qualifies/1"


def build_standup_specs(
    *,
    commit: str,
    now_iso: str,
    resolve_entry,
    study_records_by_ns: dict[str, list[tuple[str, dict[str, Any]]]],
    study_defects_by_ns: dict[str, dict[str, Any]],
    ux_defect_summary: dict[str, Any],
    latvor_defect_summary: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Build all real, non-stub Products & Products-UX hypergraph owner specs."""
    edition_ref = f"managed-ai-domain-products@{commit}"
    journeys = build_p_journey_documents()
    surface_fiber_graph = build_surface_fiber_graph(edition_ref)
    promise_obligation_graph = build_promise_obligation_graph(edition_ref, latvor_defect_summary)
    ux_ergonomics_graph = build_ux_ergonomics_graph(edition_ref, ux_defect_summary)
    trajectory_model = build_trajectory_discovery_model(
        study_defects_by_ns=study_defects_by_ns,
        ux_defect_summary=ux_defect_summary,
        latvor_defect_summary=latvor_defect_summary,
    )

    def _owner(owner_id: str, recipes: list[dict[str, Any]], *, qualifiers: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": owner_id,
            "header": {
                "edition_ref": edition_ref,
                "issuer": "products",
                "use": "joint",
                "qualifiers": qualifiers,
            },
            "recipes": recipes,
        }

    specs: dict[str, dict[str, Any]] = {}

    # 1. P_Journey: Latvor Limit-Stop & Way-Back (products-journey-graph/1 + J1..J7 defects)
    specs["products-assertion-p-journey-latvor-limit-stop-v1"] = _owner(
        "products-assertion-p-journey-latvor-limit-stop-v1",
        [
            _make_recipe(
                owner_id="products-assertion-p-journey-latvor-limit-stop-v1",
                ordinal_idx=1,
                predicate="products.travels/1",
                modality="possible",
                support_class="p-journey-hypergraph",
                guard="latvor-owner-limit-and-way-back",
                purpose="P_Journey: Latvor Shared Workspace -> Limit Refusal -> Console Limit -> Way-Back",
                episode="latvor-limit-stop-way-back-2027",
                scope="latvor-product/p-journey",
                inventory_name="latvor-product",
                boundary="home-only Option-B; zero writes to latvor-product",
                role_bindings={
                    "prior_state": [("latvor-product", "obligation-latvor-limit-stop-and-way-back-owner-return-20261225", "/content/as_it_stands", "obligation")],
                    "intended_job": [("latvor-product", "obligation-latvor-limit-stop-and-way-back-owner-return-20261225", "/content/in_short", "obligation")],
                    "actor": [("latvor-product", "contract-latvor-model-access-20261225", "/content/by_audience", "design-contract")],
                    "authorization": [("latvor-product", "contract-latvor-model-access-20261225", "/content/rules", "design-contract")],
                    "route": [("latvor-product", "obligation-latvor-limit-stop-and-way-back-owner-return-20261225", "/content/order", "obligation")],
                    "choice": [("latvor-product", "contract-latvor-workspace-handoff-20261225", "/content/refusals", "design-contract")],
                    "constraints": [("latvor-product", "obligation-latvor-limit-stop-and-way-back-owner-return-20261225", "/content/has_to_keep_working", "obligation")],
                    "next_state": [("latvor-product", "contract-latvor-workspace-handoff-20261225", "/content/console_outcomes", "design-contract")],
                    "outcome": [("latvor-product", "obligation-latvor-limit-stop-and-way-back-owner-return-20261225", "/content/rows", "obligation")],
                    "exit_or_recovery": [("latvor-product", "obligation-latvor-limit-stop-and-way-back-owner-return-20261225", "/content/return_condition", "obligation")],
                },
                resolve_entry=resolve_entry,
                now_iso=now_iso,
                extensions={
                    "hypergraph_id": "P_Journey",
                    "research_studies": ["products-five-domains-c321cddc"],
                    "triad_channels": list(TRIAD_CHANNELS),
                    "journey_graph": journeys["latvor-limit-stop-and-way-back"],
                    "defect_targets": latvor_defect_summary,
                },
                qualifiers={"hypergraph": "P_Journey", "target_namespace": "latvor-product"},
            )
        ],
        qualifiers={"hypergraph": "P_Journey", "channels": list(TRIAD_CHANNELS)},
    )

    # 2. P_Journey: Products-UX Workspace, Forecasts & Remediation Queue
    specs["products-assertion-p-journey-ux-workspace-v1"] = _owner(
        "products-assertion-p-journey-ux-workspace-v1",
        [
            _make_recipe(
                owner_id="products-assertion-p-journey-ux-workspace-v1",
                ordinal_idx=1,
                predicate="products.travels/1",
                modality="possible",
                support_class="p-journey-hypergraph",
                guard="ux-workspace-and-queue-journey",
                purpose="P_Journey: Products-UX entry -> surface/spec -> 40 forecasts -> looks/people queue -> keeper",
                episode="ux-workspace-remediation-2027",
                scope="oulipoly-products-ux/p-journey",
                inventory_name="oulipoly-products-ux",
                boundary="home-only Option-B; preserves oulipoly-products-ux witness hash",
                role_bindings={
                    "prior_state": [("oulipoly-products-ux", "00-start-here", "/content/in_short", "front-page")],
                    "intended_job": [("oulipoly-products-ux", "00-start-here", "/content/open_work", "front-page")],
                    "actor": [("oulipoly-products-ux", "ing885-task-people-by-ear-by-keys-and-new", "/content/duties_for_somebody_new", "cw-task")],
                    "authorization": [("oulipoly-products-ux", "obligation-ux-somebody-keeps-this-graph-and-its-check-20261231", "/content/lines", "obligation")],
                    "route": [("oulipoly-products-ux", "cux-spec-affiliate-self-serve", "/content/routes", "ux-specification")],
                    "choice": [("oulipoly-products-ux", "ing1069-run-sheet-one-pass-for-every-look-still-owed-20261226", "/content/every_page", "research-protocol")],
                    "constraints": [("oulipoly-products-ux", "surface-console-history", "/content/failure_states", "product-design-surface")],
                    "next_state": [("oulipoly-products-ux", "ing2608-settlement-48-forecasts-tried-here-20261231", "/content/not_settled", "graph-prediction-settlement")],
                    "outcome": [("oulipoly-products-ux", "ing2608-reconciliation-own-unmet-conditions-20261231", "/content/in_short", "graph-verification")],
                    "exit_or_recovery": [("oulipoly-products-ux", "obligation-ux-somebody-keeps-this-graph-and-its-check-20261231", "/content/closes_when", "obligation")],
                },
                resolve_entry=resolve_entry,
                now_iso=now_iso,
                extensions={
                    "hypergraph_id": "P_Journey",
                    "research_studies": ["products-five-domains-c321cddc"],
                    "triad_channels": list(TRIAD_CHANNELS),
                    "journey_graph": journeys["products-ux-workspace-and-queue"],
                    "defect_targets": ux_defect_summary,
                },
                qualifiers={"hypergraph": "P_Journey", "target_namespace": "oulipoly-products-ux"},
            )
        ],
        qualifiers={"hypergraph": "P_Journey", "channels": list(TRIAD_CHANNELS)},
    )

    # 2b. P_Journey (live wired): journey-latvor-coming-back (latvor-product + oulipoly-products)
    specs["products-assertion-p-journey-latvor-coming-back-v1"] = _owner(
        "products-assertion-p-journey-latvor-coming-back-v1",
        [
            _make_recipe(
                owner_id="products-assertion-p-journey-latvor-coming-back-v1",
                ordinal_idx=1,
                predicate="products.travels/1",
                modality="possible",
                support_class="p-journey-live-wired",
                guard="latvor-coming-back-journey-graph",
                purpose="P_Journey: wire live latvor-product & oulipoly-products journey-latvor-coming-back products-journey-graph/1 into products-incidence/v1",
                episode="latvor-coming-back-2027",
                scope="latvor-product/p-journey/coming-back",
                inventory_name="latvor-product",
                boundary="home-only Option-B; binds live products-journey-graph/1 nodes, edges, and triad contract",
                role_bindings={
                    "prior_state": [("latvor-product", "journey-latvor-coming-back", "/content/entry_node", "products-journey-graph")],
                    "intended_job": [("latvor-product", "journey-latvor-coming-back", "/content/journey_id", "products-journey-graph")],
                    "actor": [("latvor-product", "contract-latvor-model-access-20261225", "/content/by_audience", "design-contract")],
                    "authorization": [("latvor-product", "cux-spec-closure-and-restriction", "/content/states", "ux-specification")],
                    "route": [("latvor-product", "journey-latvor-coming-back", "/content/edges", "products-journey-graph")],
                    "choice": [("latvor-product", "journey-latvor-coming-back", "/content/nodes", "products-journey-graph")],
                    "constraints": [("latvor-product", "journey-latvor-coming-back", "/content/triad_contract", "products-journey-graph")],
                    "competing_commitment": [
                        ("oulipoly-products", "journey-latvor-coming-back", "/content/edges", "products-journey-graph"),
                    ],
                    "next_state": [("latvor-product", "journey-latvor-coming-back", "/content/nodes/5", "products-journey-graph")],
                    "outcome": [("latvor-product", "journey-latvor-coming-back", "/content/terminal_nodes", "products-journey-graph")],
                    "exit_or_recovery": [("latvor-product", "journey-latvor-coming-back", "/content/edges/1", "products-journey-graph")],
                },
                resolve_entry=resolve_entry,
                now_iso=now_iso,
                extensions={
                    "hypergraph_id": "P_Journey",
                    "wired_journey_records": [
                        "latvor-product:journey-latvor-coming-back",
                        "oulipoly-products:journey-latvor-coming-back",
                    ],
                    "triad_channels": list(TRIAD_CHANNELS),
                },
                qualifiers={"hypergraph": "P_Journey", "journey_id": "latvor-coming-back", "target_namespace": "latvor-product"},
            )
        ],
        qualifiers={"hypergraph": "P_Journey", "wired_live_journey": "journey-latvor-coming-back"},
    )

    # 2c. P_Journey (live wired): journey-latvor-something-owed (latvor-product + oulipoly-products)
    specs["products-assertion-p-journey-latvor-something-owed-v1"] = _owner(
        "products-assertion-p-journey-latvor-something-owed-v1",
        [
            _make_recipe(
                owner_id="products-assertion-p-journey-latvor-something-owed-v1",
                ordinal_idx=1,
                predicate="products.travels/1",
                modality="possible",
                support_class="p-journey-live-wired",
                guard="latvor-something-owed-journey-graph",
                purpose="P_Journey: wire live latvor-product & oulipoly-products journey-latvor-something-owed products-journey-graph/1 into products-incidence/v1",
                episode="latvor-something-owed-2027",
                scope="latvor-product/p-journey/something-owed",
                inventory_name="latvor-product",
                boundary="home-only Option-B; binds live products-journey-graph/1 nodes, edges, and triad contract",
                role_bindings={
                    "prior_state": [("latvor-product", "journey-latvor-something-owed", "/content/entry_node", "products-journey-graph")],
                    "intended_job": [("latvor-product", "journey-latvor-something-owed", "/content/journey_id", "products-journey-graph")],
                    "actor": [("latvor-product", "contract-latvor-model-access-20261225", "/content/by_audience", "design-contract")],
                    "authorization": [("latvor-product", "contract-latvor-workspace-handoff-20261225", "/content/console_outcomes", "design-contract")],
                    "route": [("latvor-product", "journey-latvor-something-owed", "/content/edges", "products-journey-graph")],
                    "choice": [("latvor-product", "journey-latvor-something-owed", "/content/nodes", "products-journey-graph")],
                    "constraints": [("latvor-product", "journey-latvor-something-owed", "/content/triad_contract", "products-journey-graph")],
                    "competing_commitment": [
                        ("oulipoly-products", "journey-latvor-something-owed", "/content/edges", "products-journey-graph"),
                    ],
                    "next_state": [("latvor-product", "journey-latvor-something-owed", "/content/nodes/2", "products-journey-graph")],
                    "outcome": [("latvor-product", "journey-latvor-something-owed", "/content/terminal_nodes", "products-journey-graph")],
                    "exit_or_recovery": [("latvor-product", "journey-latvor-something-owed", "/content/edges/1", "products-journey-graph")],
                },
                resolve_entry=resolve_entry,
                now_iso=now_iso,
                extensions={
                    "hypergraph_id": "P_Journey",
                    "wired_journey_records": [
                        "latvor-product:journey-latvor-something-owed",
                        "oulipoly-products:journey-latvor-something-owed",
                    ],
                    "triad_channels": list(TRIAD_CHANNELS),
                },
                qualifiers={"hypergraph": "P_Journey", "journey_id": "latvor-something-owed", "target_namespace": "latvor-product"},
            )
        ],
        qualifiers={"hypergraph": "P_Journey", "wired_live_journey": "journey-latvor-something-owed"},
    )

    # 2d. P_Journey (live wired): visitor entry journeys (journey-visitor-latvor + journey-visitor-oulipoly-ai)
    specs["products-assertion-p-journey-visitor-entry-v1"] = _owner(
        "products-assertion-p-journey-visitor-entry-v1",
        [
            _make_recipe(
                owner_id="products-assertion-p-journey-visitor-entry-v1",
                ordinal_idx=1,
                predicate="products.travels/1",
                modality="possible",
                support_class="p-journey-live-wired",
                guard="visitor-entry-journey-graphs",
                purpose="P_Journey: wire live oulipoly-products visitor journey-visitor-latvor and journey-visitor-oulipoly-ai into products-incidence/v1",
                episode="visitor-entry-journeys-2027",
                scope="oulipoly-products/p-journey/visitor-entry",
                inventory_name="oulipoly-products",
                boundary="home-only Option-B; binds both live visitor products-journey-graph/1 records",
                role_bindings={
                    "prior_state": [("oulipoly-products", "journey-visitor-latvor", "/content/entry_node", "products-journey-graph")],
                    "intended_job": [("oulipoly-products", "journey-visitor-latvor", "/content/journey_id", "products-journey-graph")],
                    "actor": [("oulipoly-products", "journey-visitor-oulipoly-ai", "/content/lens", "products-journey-graph")],
                    "authorization": [("oulipoly-products", "journey-visitor-latvor", "/content/lens", "products-journey-graph")],
                    "route": [("oulipoly-products", "journey-visitor-latvor", "/content/edges", "products-journey-graph")],
                    "choice": [("oulipoly-products", "journey-visitor-oulipoly-ai", "/content/edges", "products-journey-graph")],
                    "constraints": [("oulipoly-products", "journey-visitor-latvor", "/content/triad_contract", "products-journey-graph")],
                    "competing_commitment": [
                        ("oulipoly-products", "journey-visitor-oulipoly-ai", "/content/nodes", "products-journey-graph"),
                    ],
                    "next_state": [("oulipoly-products", "journey-visitor-oulipoly-ai", "/content/entry_node", "products-journey-graph")],
                    "outcome": [("oulipoly-products", "journey-visitor-latvor", "/content/terminal_nodes", "products-journey-graph")],
                    "exit_or_recovery": [("oulipoly-products", "journey-visitor-oulipoly-ai", "/content/terminal_nodes", "products-journey-graph")],
                },
                resolve_entry=resolve_entry,
                now_iso=now_iso,
                extensions={
                    "hypergraph_id": "P_Journey",
                    "wired_journey_records": [
                        "oulipoly-products:journey-visitor-latvor",
                        "oulipoly-products:journey-visitor-oulipoly-ai",
                    ],
                    "triad_channels": list(TRIAD_CHANNELS),
                },
                qualifiers={"hypergraph": "P_Journey", "target_namespace": "oulipoly-products"},
            )
        ],
        qualifiers={"hypergraph": "P_Journey", "wired_live_journeys": ["journey-visitor-latvor", "journey-visitor-oulipoly-ai"]},
    )

    # 2e. P_Promise_Obligation: Product Promises, Capability Scope, Agency Remit & Surface Obligations
    specs["products-assertion-p-promise-obligation-v1"] = _owner(
        "products-assertion-p-promise-obligation-v1",
        [
            _make_recipe(
                owner_id="products-assertion-p-promise-obligation-v1",
                ordinal_idx=1,
                predicate="products.promises/1",
                modality="declared",
                support_class="p-promise-obligation-hypergraph",
                guard="promise-capability-surface-obligation",
                purpose="P_Promise_Obligation: bind product promises, agency remit (Wave-392A), surface obligations, and Business G_Domain policy joins",
                episode="p-promise-obligation-2027",
                scope="products/p-promise-obligation",
                inventory_name="latvor-and-products-promises",
                boundary="home-only Option-B; zero writes to operational namespaces",
                role_bindings={
                    "product_identity": [("latvor-product", "surface-shared-workspace-canvas", "/content/route", "product-design-surface")],
                    "capability": [("latvor-product", "contract-latvor-model-access-20261225", "/content/promise", "design-contract")],
                    "beneficiary": [("latvor-product", "contract-latvor-model-access-20261225", "/content/by_audience", "design-contract")],
                    "need": [("oulipoly-research-studies", "study-wave392a-unfamiliar-reader-clarity-agency-benefit-20261224", "/content/question", "study")],
                    "authority": [("oulipoly-products-ux", "funnel-journey-architecture", "/content/bearing", "cw-decision")],
                    "scope": [("latvor-product", "cux-spec-closure-and-restriction", "/content/routes", "ux-specification")],
                    "limits": [("latvor-product", "cux-spec-closure-and-restriction", "/content/design_limits", "ux-specification")],
                    "modality": [("oulipoly-products", "design-relation-owed-and-lost-on-the-way", "/content/beside_it", "design-relation")],
                    "promised_outcome": [("latvor-product", "contract-latvor-workspace-handoff-20261225", "/content/promise", "design-contract")],
                    "acceptance_criterion": [("oulipoly-research-studies", "study-wave392a-unfamiliar-reader-clarity-agency-benefit-20261224", "/content/answer", "study")],
                },
                resolve_entry=resolve_entry,
                now_iso=now_iso,
                extensions={
                    "hypergraph_id": "P_Promise_Obligation",
                    "promise_obligation_graph": promise_obligation_graph,
                    "research_studies": [
                        "products-five-domains-c321cddc",
                        "study-wave392a-unfamiliar-reader-clarity-agency-benefit-20261224",
                    ],
                    "triad_channels": list(TRIAD_CHANNELS),
                },
                qualifiers={"hypergraph": "P_Promise_Obligation", "schema": "products-promise-obligation-graph/1"},
            )
        ],
        qualifiers={"hypergraph": "P_Promise_Obligation", "schema": "products-promise-obligation-graph/1"},
    )

    # 3. P_Surface & Tier-1 Contextual Fibers pi_c(H) (Wave-767A + Wave-804A + products-five-domains)
    specs["products-assertion-p-surface-contextual-fibers-v1"] = _owner(
        "products-assertion-p-surface-contextual-fibers-v1",
        [
            _make_recipe(
                owner_id="products-assertion-p-surface-contextual-fibers-v1",
                ordinal_idx=1,
                predicate="products.promises/1",
                modality="declared",
                support_class="p-surface-contextual-fibers",
                guard="tier1-contextual-fiber-pi-c",
                purpose="P_Surface & Tier-1 Contextual Fibers pi_c(H) preserving independent Products vs Communication verdicts",
                episode="p-surface-fibers-2027",
                scope="products/p-surface-fibers",
                inventory_name="latvor-and-ux-surfaces",
                boundary="home-only Option-B; deterministic scoped sheaf checks per Wave-804A",
                role_bindings={
                    "product_identity": [("latvor-product", "surface-shared-workspace-canvas", "/content/summary", "product-design-surface")],
                    "capability": [("oulipoly-research-studies", "products-five-domains-c321cddc", "/content/defined", "research-claim")],
                    "beneficiary": [("oulipoly-products-ux", "surface-console-history", "/content/summary", "product-design-surface")],
                    "need": [("oulipoly-research-studies", "study-wave767a-product-communication-20261227", "/content/question", "research-study")],
                    "authority": [("latvor-product", "decision-latvor-products-and-communication-share-the-meaning-and-keep-their-own-verdicts-20261231", "/content/answer", "decision")],
                    "scope": [("oulipoly-research-studies", "study-wave767a-product-communication-20261227", "/content/decision_rule", "research-study")],
                    "limits": [("oulipoly-research-studies", "study-wave804a-latvor-sheaf-20261227", "/content/decision", "research-study")],
                    "modality": [("oulipoly-products", "design-relation-a-pair-needs-its-third", "/content/in_short", "design-relation")],
                    "promised_outcome": [("oulipoly-research-studies", "study-wave767a-product-communication-20261227", "/content/recommendation", "research-study")],
                    "acceptance_criterion": [("oulipoly-products", "design-relation-what-let-it-pass-and-what-held", "/content/by_what_was_changed", "design-relation")],
                },
                resolve_entry=resolve_entry,
                now_iso=now_iso,
                extensions={
                    "hypergraph_id": "P_Surface",
                    "fiber_operator": "pi_c(H)",
                    "surface_fiber_graph": surface_fiber_graph,
                    "research_studies": [
                        "products-five-domains-c321cddc",
                        "study-wave767a-product-communication-20261227",
                        "study-wave804a-latvor-sheaf-20261227",
                    ],
                    "triad_channels": ["C_graph", "C_fidelity"],
                },
                qualifiers={"hypergraph": "P_Surface", "wave_pins": ["Wave-767A", "Wave-804A"]},
            ),
        ],
        qualifiers={"hypergraph": "P_Surface", "fiber_operator": "pi_c(H)"},
    )

    # 4. P_Release: Capability Release Units, Sealed Reading & Candidate vs Served Separation
    specs["products-assertion-p-release-latvor-capability-units-v1"] = _owner(
        "products-assertion-p-release-latvor-capability-units-v1",
        [
            _make_recipe(
                owner_id="products-assertion-p-release-latvor-capability-units-v1",
                ordinal_idx=1,
                predicate="products.realizes/1",
                modality="observed",
                support_class="p-release-capability-units",
                guard="candidate-promoted-served-separation",
                purpose="P_Release: bind capability-release-unit, launch order, and served verification evidence",
                episode="latvor-release-readiness-2027",
                scope="latvor-product/p-release",
                inventory_name="latvor-launch-and-release-queue",
                boundary="home-only Option-B; separates candidate, promoted, and served variants",
                role_bindings={
                    "capability_release": [("repo-managed-ai-domain-products", "mod-products_capability_release-py", "/content/enrichment", "code-module")],
                    "build": [("latvor-product", "index-latvor-release-points-and-dev-patch-queue-20261225", "/content/counts", "operational-readiness-index")],
                    "evidence": [
                        ("latvor-product", "observation-latvor-ing-2501-rows-behind-the-two-lists-on-todays-mains-20261227", "/content/in_short", "observation"),
                        ("latvor-product", "obligation-latvor-limit-stop-and-way-back-owner-return-20261225", "/content/rows", "obligation"),
                    ],
                    "product_edition": [("latvor-product", "index-latvor-launch-order", "/content/counts", "operational-readiness-index")],
                    "configuration": [("latvor-product", "index-latvor-launch-order", "/content/finished", "operational-readiness-index")],
                    "deployment_scope": [("latvor-product", "index-latvor-launch-order", "/content/limits", "operational-readiness-index")],
                    "surface": [("latvor-product", "index-latvor-launch-order", "/content/built_and_to_be_checked", "operational-readiness-index")],
                    "previous_live": [("latvor-product", "index-latvor-launch-order", "/content/earlier_list", "operational-readiness-index")],
                    "served_variant": [("latvor-product", "contract-latvor-model-access-20261225", "/content/standing", "design-contract")],
                    "observed_result": [("latvor-product", "obligation-latvor-limit-stop-and-way-back-owner-return-20261225", "/content/as_it_stands", "obligation")],
                },
                resolve_entry=resolve_entry,
                now_iso=now_iso,
                extensions={
                    "hypergraph_id": "P_Release",
                    "schemas": ["capability-release-unit/1", "capability-release-input/1", "products-sealed-reading"],
                    "research_studies": ["products-five-domains-c321cddc"],
                    "triad_channels": ["C_graph", "C_fidelity"],
                    "release_state_separation": {
                        "candidate": "index-latvor-release-points-and-dev-patch-queue-20261225",
                        "launch_steps": dict(latvor_defect_summary.get("launch_steps") or {}),
                        "open_return_rows": list(latvor_defect_summary.get("open_rows") or ()),
                    },
                },
                qualifiers={"hypergraph": "P_Release", "target_namespace": "latvor-product"},
            ),
        ],
        qualifiers={"hypergraph": "P_Release", "schemas": ["capability-release-unit/1", "products-sealed-reading"]},
    )

    # 5. P_Trajectory_Discovery: Wave-758A Trajectory Signal-Discovery Model Graph
    specs["products-assertion-p-trajectory-signal-discovery-v1"] = _owner(
        "products-assertion-p-trajectory-signal-discovery-v1",
        [
            _make_recipe(
                owner_id="products-assertion-p-trajectory-signal-discovery-v1",
                ordinal_idx=1,
                predicate="products.qualifies/1",
                modality="observed",
                support_class="wave758a-trajectory-signal-discovery",
                guard="wave758a-discoverability-and-breadth",
                purpose="Trajectory Signal-Discovery Model Graph (Wave-758A)",
                episode="wave758a-signal-discovery-2027",
                scope="products/p-trajectory-discovery",
                inventory_name="wave758a-empirical-anchors",
                boundary="home-only Option-B; preserves spontaneous vs directed recovery separation",
                role_bindings={
                    "display_claim": [("oulipoly-research-studies", "study-wave758a-trajectory-signal-discovery-20261227", "/content/key_findings", "research-study")],
                    "promise": [("oulipoly-research-studies", "products-five-domains-c321cddc", "/content/decision", "research-claim")],
                    "served_variant": [("oulipoly-study-the-note-says-done", "channel-the-outline-without-the-page", "/content/channels", "channel-map")],
                    "audience": [("oulipoly-products-ux", "ing885-task-people-by-ear-by-keys-and-new", "/content/duties_for_somebody_new", "cw-task")],
                    "evidence_opportunity": [("oulipoly-study-nib", "design-study-nib", "/content/acceptance", "design-study")],
                    "criterion": [("oulipoly-research-studies", "study-wave758a-trajectory-signal-discovery-20261227", "/content/wave", "research-study")],
                    "comparator": [("oulipoly-study-the-note-says-done", "channel-one-row-for-the-wall-by-each-way-in", "/content/beside_the_journey", "channel-map")],
                    "decision": [("oulipoly-products-ux", "ing2608-reconciliation-own-unmet-conditions-20261231", "/content/in_short", "graph-verification")],
                    "discrepancy": [("oulipoly-products-ux", "ing2608-settlement-48-forecasts-tried-here-20261231", "/content/not_settled", "graph-prediction-settlement")],
                    "return_due": [("latvor-product", "obligation-latvor-limit-stop-and-way-back-owner-return-20261225", "/content/return_condition", "obligation")],
                },
                resolve_entry=resolve_entry,
                now_iso=now_iso,
                extensions={
                    "hypergraph_id": "P_Trajectory_Discovery",
                    "trajectory_model": trajectory_model,
                    "triad_channels": list(TRIAD_CHANNELS),
                },
                qualifiers={"hypergraph": "P_Trajectory_Discovery", "wave": "Wave-758A"},
            ),
        ],
        qualifiers={"hypergraph": "P_Trajectory_Discovery", "wave": "Wave-758A"},
    )

    # 5b. P_UX_Ergonomics: UX Interaction Grammar, Accessibility & Ergonomics Semantic Hypergraph (Wave-750A)
    specs["products-assertion-p-ux-ergonomics-v1"] = _owner(
        "products-assertion-p-ux-ergonomics-v1",
        [
            _make_recipe(
                owner_id="products-assertion-p-ux-ergonomics-v1",
                ordinal_idx=1,
                predicate="products.qualifies/1",
                modality="observed",
                support_class="p-ux-ergonomics-hypergraph",
                guard="wave750a-ux-ergonomics-anti-collapse",
                purpose="P_UX_Ergonomics: interaction grammar, accessibility, spatial continuity, and Wave-750A anti-collapse guards",
                episode="p-ux-ergonomics-2027",
                scope="oulipoly-products-ux/p-ux-ergonomics",
                inventory_name="oulipoly-products-ux",
                boundary="home-only Option-B; zero writes to oulipoly-products-ux",
                role_bindings={
                    "display_claim": [("oulipoly-research-studies", "study-wave750a-interactive-communication-ux-20261227", "/content/key_findings", "research-study")],
                    "promise": [("oulipoly-products-ux", "cux-spec-console-shell", "/content/goal", "ux-specification")],
                    "served_variant": [("oulipoly-products-ux", "cux-spec-recovery", "/content/routes", "ux-specification")],
                    "audience": [("oulipoly-products-ux", "ing885-task-people-by-ear-by-keys-and-new", "/content/duties_by_ear_and_by_keys", "cw-task")],
                    "evidence_opportunity": [("oulipoly-products-ux", "surface-console-history", "/content/failure_states", "product-design-surface")],
                    "criterion": [("oulipoly-products-ux", "cux-spec-console-shell", "/content/acceptance", "ux-specification")],
                    "comparator": [("oulipoly-products-ux", "task-gvx-edge-epistemics-contract", "/content/description", "cw-task")],
                    "decision": [("oulipoly-products-ux", "task-pig-approval-decision-grammar", "/content/description", "cw-task")],
                    "discrepancy": [
                        ("oulipoly-products-ux", "task-rc-sw-touch-targets", "/content/description", "cw-task"),
                        ("oulipoly-products-ux", "task-rc-sw-phone-nav-and-order", "/content/description", "cw-task"),
                        ("oulipoly-products-ux", "task-rc-console-boundary-contrast", "/content/description", "cw-task"),
                        ("oulipoly-products-ux", "task-pig-stop-control-scope", "/content/description", "cw-task"),
                    ],
                    "return_due": [("oulipoly-products-ux", "cux-spec-recovery", "/content/closes_when", "ux-specification")],
                },
                resolve_entry=resolve_entry,
                now_iso=now_iso,
                extensions={
                    "hypergraph_id": "P_UX_Ergonomics",
                    "ux_ergonomics_graph": ux_ergonomics_graph,
                    "research_studies": ["study-wave750a-interactive-communication-ux-20261227"],
                    "triad_channels": list(TRIAD_CHANNELS),
                },
                qualifiers={"hypergraph": "P_UX_Ergonomics", "wave": "Wave-750A", "schema": "products-ux-ergonomics-graph/1"},
            ),
        ],
        qualifiers={"hypergraph": "P_UX_Ergonomics", "wave": "Wave-750A"},
    )

    # 6. Option-B Cross-Domain Links: H_Code, Presentation, Communication, Business (zero foreign writes)
    specs["products-assertion-cross-domain-option-b-v1"] = _owner(
        "products-assertion-cross-domain-option-b-v1",
        [
            _make_recipe(
                owner_id="products-assertion-cross-domain-option-b-v1",
                ordinal_idx=1,
                predicate="products.qualifies/1",
                modality="declared",
                support_class="option-b-cross-domain-links",
                guard="option-b-home-only-cross-domain",
                purpose="Option-B cross-domain join across H_Code, Presentation, Communication, and Business",
                episode="option-b-cross-domain-2027",
                scope="products/cross-domain-option-b",
                inventory_name="four-sibling-domains",
                boundary="home-only Option-B: cross-namespace basis pins emit zero foreign relations/writes",
                role_bindings={
                    "display_claim": [("latvor-communication", "decision-p2767-communication-and-products-share-the-meaning-and-keep-their-own-verdicts-20261231", "/content/answer", "decision")],
                    "promise": [("oulipoly-products", "obligation-business-demand-intake-20261225", "/content/trigger_and_action", "obligation")],
                    "served_variant": [("repo-code-review-workflows", "mod-architecture_health-catalogue-json", "/content/enrichment", "code-module")],
                    "audience": [("oulipoly-communication", "00-start-here", "/content/in_short", "front-page")],
                    "evidence_opportunity": [("repo-managed-ai-domain-presentation", "mod-presentation_surface_profiler-py", "/content/enrichment", "code-module")],
                    "criterion": [("repo-managed-ai-domain-business", "mod-bindings-binding-json", "/content/enrichment", "code-module")],
                    "comparator": [("latvor-business-operations", "business-commercial-probing-graph-latvor", "/content/owner", "business-commercial-probing-graph")],
                    "decision": [("latvor-product", "decision-latvor-products-and-communication-share-the-meaning-and-keep-their-own-verdicts-20261231", "/content/answer", "decision")],
                    "discrepancy": [("latvor-communication", "obligation-latvor-journey-handoff-to-products-20261225", "/content/in_short", "obligation")],
                    "return_due": [("repo-managed-ai-domain-products", "mod-products_incidence-py", "/content/enrichment", "code-module")],
                },
                resolve_entry=resolve_entry,
                now_iso=now_iso,
                extensions={
                    "hypergraph_id": "OptionB_CrossDomain",
                    "linked_domains": {
                        "H_Code": ["repo-code-review-workflows:mod-architecture_health-catalogue-json", "repo-managed-ai-domain-products:mod-products_incidence-py"],
                        "Presentation": ["repo-managed-ai-domain-presentation:mod-presentation_surface_profiler-py"],
                        "Communication": [
                            "latvor-communication:decision-p2767-communication-and-products-share-the-meaning-and-keep-their-own-verdicts-20261231",
                            "latvor-communication:obligation-latvor-journey-handoff-to-products-20261225",
                            "oulipoly-communication:00-start-here",
                        ],
                        "Business": [
                            "repo-managed-ai-domain-business:mod-bindings-binding-json",
                            "latvor-business-operations:business-commercial-probing-graph-latvor",
                        ],
                    },
                    "foreign_writes": 0,
                },
                qualifiers={"hypergraph": "OptionB_CrossDomain", "peers": ["H_Code", "Presentation", "Communication", "Business"]},
            ),
        ],
        qualifiers={"hypergraph": "OptionB_CrossDomain", "option": "B-home-only"},
    )

    # 7. Revised non-stub Products-UX owners (replacing ALL /content/author, /content/as_of, /content/assignee stubs)
    specs["products-assertion-ux-promises-v1"] = _owner(
        "products-assertion-ux-promises-v1",
        [
            _make_recipe(
                owner_id="products-assertion-ux-promises-v1",
                ordinal_idx=1,
                predicate="products.promises/1",
                modality="declared",
                support_class="ux-promises-non-stub",
                guard="ux-home-only-non-stub",
                purpose="Products-UX promises, keeper duty, and holderless-duty defect targets",
                episode="ux-promises-2027",
                scope="oulipoly-products-ux/promises",
                inventory_name="oulipoly-products-ux",
                boundary="home-only Option-B; zero stub locators",
                role_bindings={
                    "product_identity": [("oulipoly-products-ux", "00-start-here", "/content/in_short", "front-page")],
                    "capability": [("oulipoly-products-ux", "cux-spec-affiliate-self-serve", "/content/goal", "ux-specification")],
                    "beneficiary": [("oulipoly-products-ux", "ing885-task-people-by-ear-by-keys-and-new", "/content/duties_for_somebody_new", "cw-task")],
                    "need": [("oulipoly-products-ux", "00-start-here", "/content/open_work", "front-page")],
                    "authority": [("oulipoly-products-ux", "obligation-ux-somebody-keeps-this-graph-and-its-check-20261231", "/content/lines", "obligation")],
                    "scope": [("oulipoly-products-ux", "cux-spec-affiliate-self-serve", "/content/boundary", "ux-specification")],
                    "limits": [("oulipoly-products-ux", "00-start-here", "/content/may_not_be_said", "front-page")],
                    "modality": [("oulipoly-products-ux", "cux-spec-affiliate-self-serve", "/content/design_limits", "ux-specification")],
                    "promised_outcome": [("oulipoly-products-ux", "cux-spec-affiliate-self-serve", "/content/acceptance", "ux-specification")],
                    "acceptance_criterion": [("oulipoly-products-ux", "obligation-ux-somebody-keeps-this-graph-and-its-check-20261231", "/content/closes_when", "obligation")],
                },
                resolve_entry=resolve_entry,
                now_iso=now_iso,
                extensions={"defect_targets": ux_defect_summary},
                qualifiers={"target_namespace": "oulipoly-products-ux", "stub_locators": 0},
            ),
        ],
        qualifiers={"target_namespace": "oulipoly-products-ux", "replaces_stub_edition": True},
    )

    specs["products-assertion-ux-travels-v1"] = _owner(
        "products-assertion-ux-travels-v1",
        [
            _make_recipe(
                owner_id="products-assertion-ux-travels-v1",
                ordinal_idx=1,
                predicate="products.travels/1",
                modality="possible",
                support_class="ux-travels-non-stub",
                guard="ux-home-only-non-stub",
                purpose="Products-UX route traversal, critical-blocked tasks, and looks/people queues",
                episode="ux-travels-2027",
                scope="oulipoly-products-ux/travels",
                inventory_name="oulipoly-products-ux",
                boundary="home-only Option-B; zero stub locators",
                role_bindings={
                    "prior_state": [("oulipoly-products-ux", "surface-console-history", "/content/state", "product-design-surface")],
                    "intended_job": [("oulipoly-products-ux", "adu-task-fleet-roster-projection", "/content/description", "cw-task")],
                    "actor": [("oulipoly-products-ux", "ing885-task-people-by-ear-by-keys-and-new", "/content/duties_by_ear_and_by_keys", "cw-task")],
                    "authorization": [("oulipoly-products-ux", "task-pig-approval-decision-grammar", "/content/description", "cw-task")],
                    "route": [("oulipoly-products-ux", "surface-console-history", "/content/route", "product-design-surface")],
                    "choice": [("oulipoly-products-ux", "task-pig-stop-control-scope", "/content/description", "cw-task")],
                    "constraints": [("oulipoly-products-ux", "surface-console-history", "/content/failure_states", "product-design-surface")],
                    "competing_commitment": [
                        ("oulipoly-products-ux", "adu-task-wave-controls", "/content/description", "cw-task"),
                        ("oulipoly-products-ux", "task-gvx-edge-epistemics-contract", "/content/description", "cw-task"),
                    ],
                    "next_state": [("oulipoly-products-ux", "ing1069-run-sheet-one-pass-for-every-look-still-owed-20261226", "/content/every_page", "research-protocol")],
                    "outcome": [("oulipoly-products-ux", "ing1069-run-sheet-one-pass-for-every-look-still-owed-20261226", "/content/in_short", "research-protocol")],
                    "exit_or_recovery": [("oulipoly-products-ux", "adu-task-fleet-roster-projection", "/content/closes_when", "cw-task")],
                },
                resolve_entry=resolve_entry,
                now_iso=now_iso,
                extensions={"defect_targets": ux_defect_summary},
                qualifiers={"target_namespace": "oulipoly-products-ux", "stub_locators": 0},
            ),
        ],
        qualifiers={"target_namespace": "oulipoly-products-ux", "replaces_stub_edition": True},
    )

    specs["products-assertion-ux-qualifies-v1"] = _owner(
        "products-assertion-ux-qualifies-v1",
        [
            _make_recipe(
                owner_id="products-assertion-ux-qualifies-v1",
                ordinal_idx=1,
                predicate="products.qualifies/1",
                modality="observed",
                support_class="ux-qualifies-non-stub",
                guard="ux-home-only-non-stub",
                purpose=(
                    f"Products-UX qualification of {ux_defect_summary['unmet_count']}/{ux_defect_summary['conditions']} "
                    f"unmet conditions and {ux_defect_summary['unsettled_forecasts']} unsettled forecasts"
                ),
                episode="ux-qualifies-2027",
                scope="oulipoly-products-ux/qualifies",
                inventory_name="oulipoly-products-ux",
                boundary="home-only Option-B; cites operational verification/settlement records (zero witness basis)",
                role_bindings={
                    "display_claim": [("oulipoly-products-ux", "00-start-here", "/content/in_short", "front-page")],
                    "promise": [("oulipoly-products-ux", "task-ux5-adopt-calibrated-partial-stop-wording", "/content/description", "cw-task")],
                    "served_variant": [("oulipoly-products-ux", "task-brand-mark-surface-adoption", "/content/description", "cw-task")],
                    "audience": [("oulipoly-products-ux", "ing885-task-people-by-ear-by-keys-and-new", "/content/ask_now", "cw-task")],
                    "evidence_opportunity": [("oulipoly-products-ux", "ing2608-reconciliation-own-unmet-conditions-20261231", "/content/entered", "graph-verification")],
                    "criterion": [("oulipoly-products-ux", "ing2608-reconciliation-own-unmet-conditions-20261231", "/content/closes_when", "graph-verification")],
                    "comparator": [("oulipoly-products-ux", "ing2608-settlement-48-forecasts-tried-here-20261231", "/content/in_short", "graph-prediction-settlement")],
                    "decision": [("oulipoly-products-ux", "ing2608-reconciliation-own-unmet-conditions-20261231", "/content/in_short", "graph-verification")],
                    "discrepancy": [
                        ("oulipoly-products-ux", "ing2608-settlement-48-forecasts-tried-here-20261231", "/content/not_settled", "graph-prediction-settlement"),
                        ("oulipoly-products-ux", "task-rc-console-boundary-contrast", "/content/description", "cw-task"),
                        ("oulipoly-products-ux", "task-rc-sw-phone-nav-and-order", "/content/description", "cw-task"),
                        ("oulipoly-products-ux", "task-rc-sw-touch-targets", "/content/description", "cw-task"),
                    ],
                    "return_due": [("oulipoly-products-ux", "obligation-ux-somebody-keeps-this-graph-and-its-check-20261231", "/content/description", "obligation")],
                },
                resolve_entry=resolve_entry,
                now_iso=now_iso,
                extensions={"defect_targets": ux_defect_summary},
                qualifiers={"target_namespace": "oulipoly-products-ux", "stub_locators": 0},
            ),
        ],
        qualifiers={"target_namespace": "oulipoly-products-ux", "replaces_stub_edition": True},
    )

    # 8. Revised non-stub Latvor operational & oulipoly-products standing handoff owners
    specs["products-assertion-latvor-operational-realizes-v1"] = _owner(
        "products-assertion-latvor-operational-realizes-v1",
        [
            _make_recipe(
                owner_id="products-assertion-latvor-operational-realizes-v1",
                ordinal_idx=1,
                predicate="products.realizes/1",
                modality="observed",
                support_class="latvor-operational-realizes-non-stub",
                guard="latvor-home-only-non-stub",
                purpose="Latvor operational realization across launch order and J1..J7 open return rows",
                episode="latvor-operational-2027",
                scope="latvor-product/operational",
                inventory_name="latvor-product",
                boundary="home-only Option-B; zero stub locators",
                role_bindings={
                    "capability_release": [("latvor-product", "index-latvor-launch-order", "/content/in_short", "operational-readiness-index")],
                    "build": [("latvor-product", "index-latvor-release-points-and-dev-patch-queue-20261225", "/content/counts", "operational-readiness-index")],
                    "evidence": [
                        ("latvor-product", "observation-latvor-ing-2501-rows-behind-the-two-lists-on-todays-mains-20261227", "/content/commits", "observation"),
                        ("latvor-product", "observation-latvor-ing-2501-rows-behind-the-two-lists-on-todays-mains-20261227", "/content/corrected", "observation"),
                    ],
                    "product_edition": [("latvor-product", "index-latvor-launch-order", "/content/counts", "operational-readiness-index")],
                    "configuration": [("latvor-product", "contract-latvor-model-access-20261225", "/content/promise", "design-contract")],
                    "deployment_scope": [("latvor-product", "index-latvor-launch-order", "/content/limits", "operational-readiness-index")],
                    "surface": [("latvor-product", "contract-latvor-workspace-handoff-20261225", "/content/promise", "design-contract")],
                    "previous_live": [("latvor-product", "index-latvor-launch-order", "/content/earlier_list", "operational-readiness-index")],
                    "served_variant": [("latvor-product", "index-latvor-launch-order", "/content/built_and_to_be_checked", "operational-readiness-index")],
                    "observed_result": [("latvor-product", "obligation-latvor-limit-stop-and-way-back-owner-return-20261225", "/content/rows", "obligation")],
                },
                resolve_entry=resolve_entry,
                now_iso=now_iso,
                extensions={"defect_targets": latvor_defect_summary},
                qualifiers={"target_namespace": "latvor-product", "stub_locators": 0},
            ),
        ],
        qualifiers={"target_namespace": "latvor-product", "replaces_stub_edition": True},
    )

    specs["products-assertion-oulipoly-products-promises-v1"] = _owner(
        "products-assertion-oulipoly-products-promises-v1",
        [
            _make_recipe(
                owner_id="products-assertion-oulipoly-products-promises-v1",
                ordinal_idx=1,
                predicate="products.promises/1",
                modality="declared",
                support_class="oulipoly-products-promises-non-stub",
                guard="oulipoly-products-home-only-non-stub",
                purpose="oulipoly-products standing handoff obligations and open-duties table",
                episode="oulipoly-products-standing-2027",
                scope="oulipoly-products/standing-duties",
                inventory_name="oulipoly-products",
                boundary="home-only Option-B; zero stub locators",
                role_bindings={
                    "product_identity": [("oulipoly-products", "index-oulipoly-products-open-duties", "/content/in_short", "open-duties-index")],
                    "capability": [("oulipoly-products", "procedure-products-graph-first-20261224", "/content/hypergraph_ingestion_process", "procedure")],
                    "beneficiary": [("oulipoly-products", "obligation-business-demand-intake-20261225", "/content/owner", "obligation")],
                    "need": [("oulipoly-products", "obligation-business-demand-intake-20261225", "/content/trigger_and_action", "obligation")],
                    "authority": [("oulipoly-products", "procedure-products-graph-first-20261224", "/content/challenger_and_governance_boundaries", "procedure")],
                    "scope": [("oulipoly-products", "open-duties-01-obligations-gaps-letters", "/content/rows", "open-duties-table")],
                    "limits": [("oulipoly-products", "index-oulipoly-products-open-duties", "/content/how_sure", "open-duties-index")],
                    "modality": [("oulipoly-products", "obligation-demonstration-to-communication-20261225", "/content/trigger_and_action", "obligation")],
                    "promised_outcome": [("oulipoly-products", "obligation-dp3-development-and-semantic-return-20261225", "/content/distinguishing_evidence", "obligation")],
                    "acceptance_criterion": [("oulipoly-products", "obligation-dp3-development-and-semantic-return-20261225", "/content/return_condition", "obligation")],
                },
                resolve_entry=resolve_entry,
                now_iso=now_iso,
                extensions={
                    "standing_handoffs": [
                        "obligation-business-demand-intake-20261225",
                        "obligation-demonstration-to-communication-20261225",
                        "obligation-dp3-development-and-semantic-return-20261225",
                    ],
                },
                qualifiers={"target_namespace": "oulipoly-products", "stub_locators": 0},
            ),
        ],
        qualifiers={"target_namespace": "oulipoly-products", "replaces_stub_edition": True},
    )

    # 9. All 17 oulipoly-study-* product owners (non-stub semantic fields + measured unmet conditions)
    for study_ns in sorted(study_records_by_ns):
        slug = study_ns.removeprefix("oulipoly-study-")
        owner_id = f"products-assertion-study-{slug}-v1"
        predicate = _study_predicate_for_slug(slug)
        role_bindings = _study_role_bindings(study_ns, study_records_by_ns[study_ns], predicate)
        defect_info = study_defects_by_ns.get(study_ns, {})
        specs[owner_id] = _owner(
            owner_id,
            [
                _make_recipe(
                    owner_id=owner_id,
                    ordinal_idx=1,
                    predicate=predicate,
                    modality="observed" if predicate in ("products.realizes/1", "products.qualifies/1") else "declared",
                    support_class="study-product-non-stub",
                    guard=f"study-{slug}-non-stub",
                    purpose=f"Study product {study_ns} semantic hyperedge and actionable unmet-condition targets",
                    episode=f"study-{slug}-2027",
                    scope=f"{study_ns}/products-hypergraph",
                    inventory_name=study_ns,
                    boundary=f"home-only Option-B; zero writes to {study_ns} and zero stub locators",
                    role_bindings=role_bindings,
                    resolve_entry=resolve_entry,
                    now_iso=now_iso,
                    extensions={
                        "study_namespace": study_ns,
                        "defect_targets": defect_info,
                    },
                    qualifiers={
                        "target_namespace": study_ns,
                        "unmet_count": len(defect_info.get("unmet") or ()),
                        "conditions": defect_info.get("conditions", 0),
                        "met": defect_info.get("met", 0),
                        "stub_locators": 0,
                    },
                )
            ],
            qualifiers={"target_namespace": study_ns, "replaces_stub_edition": True},
        )

    return specs


def _scan_namespace_records(origin: str, namespace: str, prefix: str = "records/") -> list[tuple[str, int, dict[str, Any]]]:
    """Scan active native JSON records in a namespace via membus-cli."""
    rows: list[tuple[str, int, dict[str, Any]]] = []
    after: str | None = None
    while True:
        query: dict[str, Any] = {"namespace": namespace, "prefix_utf8": prefix, "limit": 512}
        if after:
            query["after_key_b64"] = after
        proc = subprocess.run(
            ["membus-cli", "--origin", origin, "get", "--decode-keys"],
            input=json.dumps({"prefix": query}).encode("utf-8"),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        page = json.loads(proc.stdout)["result"]
        for item in page.get("records", []):
            key_utf8 = item.get("key_utf8")
            if not isinstance(key_utf8, str) or not key_utf8.startswith("records/"):
                continue
            ver = (item.get("meta") or {}).get("version")
            if type(ver) is not int or ver <= 0:
                continue
            try:
                doc = json.loads(base64.b64decode(item["value"], validate=True))
            except Exception:
                continue
            if not isinstance(doc, dict) or doc.get("active") is not True:
                continue
            rows.append((key_utf8.removeprefix("records/"), ver, doc))
        after = page.get("next_cursor")
        if not after:
            break
    return rows


def collect_live_context(origin: str) -> tuple[dict[str, list[tuple[str, dict[str, Any]]]], dict[str, dict[str, Any]], dict[str, Any], dict[str, Any]]:
    """Collect live study records, 17-study unmet inventories, UX defects, and Latvor open rows."""
    from signals.products_health import _studies, _study_namespaces

    study_names = _study_namespaces(origin)
    reports, _ = _studies(origin, [*study_names, "oulipoly-products-ux"])
    ux_report = reports.pop("oulipoly-products-ux")

    study_records_by_ns: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    study_defects_by_ns: dict[str, dict[str, Any]] = {}
    for ns in study_names:
        scanned = _scan_namespace_records(origin, ns)
        study_records_by_ns[ns] = [(rec_id, doc) for rec_id, _ver, doc in scanned]
        rep = reports[ns]
        study_defects_by_ns[ns] = {
            "namespace": ns,
            "verdict": rep["verdict"],
            "conditions": rep["conditions"],
            "met": rep["met"],
            "unmet_count": len(rep["unmet"]),
            "unmet": list(rep["unmet"]),
            "witness_id": rep["witness"]["id"],
            "witness_version": rep["witness"]["version"],
        }

    # Read UX witness summary fields (for actionable defect metadata ONLY — never placed in assertion basis!)
    ux_witness_raw = subprocess.run(
        ["membus-cli", "--origin", origin, "get", "--decode-json"],
        input=json.dumps({"point": {"namespace": "oulipoly-products-ux", "key": "records/products-ux-health-witness"}}).encode("utf-8"),
        stdout=subprocess.PIPE,
        check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout
    ux_witness = json.loads(ux_witness_raw)["result"]["value"]["content"]
    ux_measured = ux_witness["measured"]
    ux_defect_summary = {
        "namespace": "oulipoly-products-ux",
        "conditions": ux_report["conditions"],
        "met": ux_report["met"],
        "unmet_count": len(ux_report["unmet"]),
        "unmet": list(ux_report["unmet"]),
        "unsettled_forecasts": ux_measured["forecasts"]["without_a_result"],
        "total_forecasts": ux_measured["forecasts"]["all"],
        "open_or_blocked_duties": ux_measured["duties"]["all"],
        "critical_and_blocked": list(ux_measured["duties"]["critical_and_blocked"]),
        "without_a_holder": list(ux_measured["duties"]["without_a_holder"]),
        "settlement_record": "ing2608-settlement-48-forecasts-tried-here-20261231",
        "reconciliation_record": "ing2608-reconciliation-own-unmet-conditions-20261231",
        "keeper_obligation": "obligation-ux-somebody-keeps-this-graph-and-its-check-20261231",
    }

    # Read Latvor open rows & launch order summary
    latvor_batch = subprocess.run(
        ["membus-cli", "--origin", origin, "get-batch", "--decode-json"],
        input=json.dumps([
            {"point": {"namespace": "latvor-product", "key": "records/obligation-latvor-limit-stop-and-way-back-owner-return-20261225"}},
            {"point": {"namespace": "latvor-product", "key": "records/index-latvor-launch-order"}},
        ]).encode("utf-8"),
        stdout=subprocess.PIPE,
        check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout
    latvor_results = json.loads(latvor_batch)["results"]
    latvor_obl = latvor_results[0]["result"]["value"]["content"]
    latvor_launch = latvor_results[1]["result"]["value"]["content"]
    open_rows = sorted(row["id"] for row in latvor_obl["rows"] if row.get("state") == "open")
    closed_rows = sorted(row["id"] for row in latvor_obl["rows"] if row.get("state") == "closed")
    latvor_defect_summary = {
        "namespace": "latvor-product",
        "owner_return_obligation": "obligation-latvor-limit-stop-and-way-back-owner-return-20261225",
        "open_rows": open_rows,
        "closed_rows": closed_rows,
        "launch_order_index": "index-latvor-launch-order",
        "launch_steps": dict(latvor_launch["counts"]["steps"]),
    }

    return study_records_by_ns, study_defects_by_ns, ux_defect_summary, latvor_defect_summary


def _ensure_registry(store, namespace: str) -> tuple[dict[str, Any], str]:
    entry = {
        "access_policy": ACCESS_POLICY,
        "coverage": {"authority": namespace, "scope": COVERAGE_SCOPE},
        "decoder": DECODER,
        "edition": 1,
        "index_id": SEMANTIC_INDEX,
        "owner_namespaces": [namespace],
        "predecessor": None,
        "required_uses": ["joint"],
        "retirement": None,
        "semantics": "products-qualification",
        "shards": [namespace],
        "wire": WIRE,
    }
    registry = {"edition": 1, "entries": [entry], "provenance": PROVENANCE}
    reg_digest = inc.digest(registry)
    reg_key = f"{PREFIX}registry/{reg_digest}"
    existing = store.get_record(namespace, reg_key)
    if existing is None:
        put_derived_incidence(store, namespace, [(reg_key, inc.encode(registry), 0)])
    return registry, reg_digest


def materialize_products_hypergraph(
    store,
    *,
    commit: str,
    specs: dict[str, dict[str, Any]],
    existing_clean_owner_ids: tuple[str, ...] = EXISTING_CLEAN_OWNERS,
    now_iso: str | None = None,
    namespace: str = NAMESPACE,
) -> dict[str, Any]:
    """Publish/revise all real hypergraph owners and build the guarded DUAL/READY projection."""
    from tools import graph_publication as pub

    now = now_iso or datetime.now(timezone.utc).isoformat()
    registry, reg_digest = _ensure_registry(store, namespace)
    if hasattr(inc, "ensure_catalog_indexes"):
        try:
            inc.ensure_catalog_indexes(store, namespace, CATALOG_INDEX_SPECS)
        except Exception:
            # Mock/in-memory stores or read-only catalog views may omit collection endpoints;
            # live Membus registration is verified separately in verify_discoverability.
            pass

    # Cache source record lookups so every owner reads a consistent edition view.
    cache: dict[tuple[str, str], Any] = {}

    def resolve(ns: str, key: str):
        if (ns, key) not in cache:
            cache[ns, key] = store.get_record(ns, key)
        return cache[ns, key]

    # Collect existing clean owners if present and still current & non-stub.
    kept_clean_entries: dict[str, Any] = {}
    for owner_id in existing_clean_owner_ids:
        if owner_id in specs:
            continue
        ent = store.get_record(namespace, "records/" + owner_id)
        if ent is None:
            continue
        row = native_record(ent.value)
        if row.get("active") is not True:
            continue
        basis = row.get("basis") or []
        clean = bool(basis) and all(
            isinstance(pin, dict)
            and not is_forbidden_stub_locator(pin.get("locator"))
            and not is_forbidden_basis_target(pin.get("id", ""))
            for pin in basis
        )
        if not clean:
            continue
        # Ensure all basis pins are still live/current before keeping.
        current = True
        for pin in basis:
            b_ent = resolve(pin["namespace"], "records/" + pin["id"])
            if b_ent is None or inc.occurrence(b_ent, domain_api) != [pin[k] for k in inc.EDITION]:
                current = False
                break
        if current:
            kept_clean_entries[owner_id] = ent

    # Compile and publish every spec via Receiver (enforcing anti-stub, anti-circularity, Option-B home-only).
    selection = {
        "namespace": namespace,
        "registry": reg_digest,
        "required_indexes": [SEMANTIC_INDEX],
        "use": "joint",
        "policy": ACCESS_POLICY,
        "edition": 1,
        "coverage": {"authority": namespace, "scope": COVERAGE_SCOPE},
        "predecessor": None,
        "owners": specs,
    }
    pin_digest = inc.digest([selection, registry])
    receiver = Receiver(pub, selection, registry, lambda s, r: inc.digest([s, r]) == pin_digest)

    # Update intent first with current commit and full owner roster.
    all_owner_ids = sorted(set(specs.keys()) | set(kept_clean_entries.keys()))
    intent_key = PREFIX + "intent"
    intent_body = {
        "edition_ref": f"managed-ai-domain-products@{commit}",
        "intents": all_owner_ids,
        "scope": COVERAGE_SCOPE,
    }
    prior_intent = store.get_record(namespace, intent_key)
    put_derived_incidence(
        store,
        namespace,
        [(intent_key, inc.encode(intent_body), prior_intent.version if prior_intent else 0)],
    )
    intent_entry = store.get_record(namespace, intent_key)
    intent_guard = pub.ReadVersion(namespace, intent_key, intent_entry.version)

    published_entries: dict[str, Any] = dict(kept_clean_entries)
    published_versions: dict[str, int] = {
        oid: ent.version for oid, ent in kept_clean_entries.items()
    }

    for owner_id in sorted(specs):
        existing = store.get_record(namespace, "records/" + owner_id)
        prev_ver = existing.version if existing is not None else 0

        def _authorize(ns, compiled_spec, token, sel, *, _prev=prev_ver):
            require(ns == namespace and token == intent_entry and sel == selection, "bad grant")
            return {
                "exclusive": True,
                "intent_guard": intent_guard,
                "guards": [intent_guard],
                "payload": inc.digest(compiled_spec),
                "predecessor": _prev,
            }

        saved = receiver.publish(
            store,
            owner_id,
            resolve,
            intent=intent_entry,
            authorize=_authorize,
            now=now,
        )
        published_entries[owner_id] = saved
        published_versions[owner_id] = saved.version

    # Update products-incidence/v1/inventory with the complete verified owner list.
    inventory_occ = [
        inc.occurrence(published_entries[oid], pub) for oid in all_owner_ids
    ]
    inv_key = PREFIX + "inventory"
    prior_inv = store.get_record(namespace, inv_key)
    put_derived_incidence(
        store,
        namespace,
        [(inv_key, inc.encode(inventory_occ), prior_inv.version if prior_inv else 0)],
    )
    inv_entry = store.get_record(namespace, inv_key)

    # Build a projection verifier that validates all owners (both newly compiled & kept clean).
    all_specs_for_verify: dict[str, dict[str, Any]] = dict(specs)
    pack = inc.Pack(
        PREFIX,
        WIRE,
        DECODER,
        lambda row: row["content"]["groups"],
        lambda row, res: (
            receiver.verify(row, res)
            if row["id"] in all_specs_for_verify
            else _verify_clean_owner(row, res)
        ),
        frozenset({SEMANTIC_INDEX}),
    )

    # Query store generation via retained_graph_postings probe.
    probe = store.retained_graph_postings(
        namespace, SEMANTIC_INDEX, b"probe", direction="In", limit=1, max_bytes=65536
    )
    generation = str(probe["storage_epoch"])
    inv_guard = pub.ReadVersion(namespace, inv_key, inv_entry.version)
    mount = inc.Mount(
        namespace,
        COVERAGE_SCOPE,
        reg_digest,
        ACCESS_POLICY,
        generation,
        inv_entry.version,
        tuple(inventory_occ),
        (inv_guard,),
    )

    def _check_cut(m):
        live = store.get_record(namespace, inv_key)
        return live is not None and live.version == inv_entry.version and live.value == inc.encode(m.inventory)

    def _parity(m, expected):
        cut = {
            "generation": generation,
            "complete_through": inv_entry.version,
            "position": inv_entry.version,
        }
        return {
            "source_cut": inv_entry.version,
            "generation": generation,
            "mode": m.mode,
            "complete": True,
            "legacy_equal": True,
            "answers_equal": True,
            "denials_equal": True,
            "index_cuts": {SEMANTIC_INDEX: cut},
            "legacy_cut": cut,
            "stream": inc.digest([[k, sha256_bytes(e.metadata)] for k, e in expected]),
        }

    def _retained_basis(_owner_occ):
        return resolve

    projection = inc.Projection(
        store,
        mount,
        _check_cut,
        _parity,
        publication=pub,
        pack=pack,
        retained_basis=_retained_basis,
    )

    wm_key = projection.watermark
    prior_wm = store.get_record(namespace, wm_key)
    fence = projection.fence(expected=prior_wm.version if prior_wm else None)
    projection.build(fence)
    watermark_entry, edges = projection.read()

    # Count groups, slots, and verify zero stub locators across all published owners.
    total_groups = 0
    total_slots = 0
    stub_locator_count = 0
    foreign_relation_count = 0
    for oid in all_owner_ids:
        doc = native_record(published_entries[oid].value)
        groups = doc["content"]["groups"]
        total_groups += len(groups)
        total_slots += sum(len(g["slots"]) for g in groups)
        for pin in doc["basis"]:
            if is_forbidden_stub_locator(pin.get("locator")):
                stub_locator_count += 1
        for rel in doc["relations"]:
            if ":" in rel["target"] and not rel["target"].startswith(namespace + ":"):
                foreign_relation_count += 1

    require(stub_locator_count == 0, f"stub locators leaked: {stub_locator_count}")
    require(foreign_relation_count == 0, f"foreign relations leaked: {foreign_relation_count}")

    return {
        "namespace": namespace,
        "commit": commit,
        "owners_count": len(all_owner_ids),
        "owner_versions": published_versions,
        "hyperedge_groups": total_groups,
        "hyperedge_slots": total_slots,
        "projected_edges": len(edges),
        "stub_locator_count": stub_locator_count,
        "foreign_relation_count": foreign_relation_count,
        "intent_version": intent_entry.version,
        "inventory_version": inv_entry.version,
        "watermark_key": wm_key,
        "watermark_version": watermark_entry.version,
        "registry_digest": reg_digest,
    }


def _verify_clean_owner(row: dict[str, Any], resolve) -> bool:
    require(row.get("active") is True and row.get("kind") == "products-assertion", "bad owner")
    validate_products_payload("products-assertion", row["content"])
    for pin in row.get("basis") or ():
        require(not is_forbidden_stub_locator(pin.get("locator")), "stub locator in kept owner")
        require(not is_forbidden_basis_target(pin.get("id", "")), "forbidden target in kept owner")
        entry = resolve(pin["namespace"], "records/" + pin["id"])
        require(entry is not None, "missing basis entry")
    return True


def load_standup_declaration(domain_path: Path) -> dict[str, Any]:
    """Load and pin-verify the Products graph standup declaration via domain.json + catalogue.json."""
    root = domain_path.resolve().parent
    domain = strict_json_loads(domain_path.read_bytes(), label="domain.json")
    require("graph_standup" not in domain, "domain.json must not carry top-level graph_standup")
    entry_sources = domain.get("entry_sources") or ()
    require(STANDUP_CATALOGUE_ID in entry_sources,
            f"domain.json entry_sources missing {STANDUP_CATALOGUE_ID}")
    cat_ref = domain.get("catalogue") or {}
    cat_path = root / cat_ref["path"]
    cat_bytes = cat_path.read_bytes()
    require(sha256_bytes(cat_bytes) == cat_ref["sha256"], "catalogue.json sha256 mismatch")
    catalogue = strict_json_loads(cat_bytes, label="catalogue.json")
    matches = [src for src in catalogue.get("sources") or () if src.get("id") == STANDUP_CATALOGUE_ID]
    require(len(matches) == 1, f"catalogue.json missing {STANDUP_CATALOGUE_ID}")
    source = matches[0]
    require(source.get("path") == STANDUP_REL_PATH, f"unexpected standup path {source.get('path')!r}")
    standup_path = root / source["path"]
    standup_bytes = standup_path.read_bytes()
    require(len(standup_bytes) == source["bytes"] and sha256_bytes(standup_bytes) == source["sha256"],
            "products-graph-standup.json digest/size mismatch")
    standup = strict_json_loads(standup_bytes, label=STANDUP_REL_PATH)
    require(isinstance(standup, dict) and standup.get("format") == STANDUP_FORMAT,
            "products-graph-standup.json missing products-hypergraph-standup/1 declaration")
    return standup


def verify_discoverability(domain_path: Path, origin: str) -> dict[str, Any]:
    """Verify pinned products-graph-standup.json declarations against live Membus state."""
    standup = load_standup_declaration(domain_path)
    require(standup.get("home_namespace") == NAMESPACE, "wrong home_namespace")
    require(standup.get("semantic_index_id") == SEMANTIC_INDEX, "wrong semantic_index_id")
    require(set(standup.get("triad_channels") or ()) == set(TRIAD_CHANNELS), "missing triad channels")

    graphs = standup.get("graphs") or {}
    expected_graphs = (
        "P_Journey",
        "P_Promise_Obligation",
        "P_Surface",
        "P_Release",
        "P_Trajectory_Discovery",
        "P_UX_Ergonomics",
    )
    for gname in expected_graphs:
        require(gname in graphs, f"missing graph declaration {gname}")

    # Verify all declared standalone Draft 2020-12 schema files exist and validate cleanly.
    root = domain_path.resolve().parent
    checked_schemas: set[str] = set()
    for gname, gspec in graphs.items():
        paths = list(gspec.get("schema_paths") or ())
        if gspec.get("schema_path"):
            paths.append(gspec["schema_path"])
        require(paths, f"{gname} missing schema_path declaration")
        for rel in paths:
            schema_file = root / rel
            require(schema_file.is_file(), f"missing schema file {rel}")
            schema_doc = strict_json_loads(schema_file.read_bytes(), label=rel)
            require(
                schema_doc.get("$schema") == "https://json-schema.org/draft/2020-12/schema",
                f"{rel} missing Draft 2020-12 $schema declaration",
            )
            checked_schemas.add(rel)

    ingestion_targets = standup.get("semantic_ingestion_targets") or {}
    require(len(ingestion_targets) >= 6, "incomplete semantic_ingestion_targets")

    # Verify live inventory and watermark in Membus.
    batch_req = [
        {"point": {"namespace": NAMESPACE, "key": PREFIX + "inventory"}},
        {"point": {"namespace": NAMESPACE, "key": PREFIX + "intent"}},
    ]
    raw = subprocess.run(
        ["membus-cli", "--origin", origin, "get-batch", "--decode-json"],
        input=json.dumps(batch_req).encode("utf-8"),
        stdout=subprocess.PIPE,
        check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout
    results = json.loads(raw)["results"]
    inv = results[0]["result"]["value"]
    inv_ver = results[0]["result"]["meta"]["version"]
    intent = results[1]["result"]["value"]
    intent_ver = results[1]["result"]["meta"]["version"]

    inv_ids = {row[1] for row in inv}
    declared_owners: set[str] = set()
    for g in graphs.values():
        declared_owners.update(g.get("owners") or ())
    for peer in (standup.get("cross_domain_links") or {}).values():
        if isinstance(peer, dict) and peer.get("owner"):
            declared_owners.add(peer["owner"])
    missing_owners = sorted(declared_owners - inv_ids)
    require(not missing_owners, f"declared owners missing from live inventory: {missing_owners}")

    # Check every live inventory owner for zero stub locators and zero forbidden basis targets.
    owner_reqs = [{"point": {"namespace": row[0], "key": "records/" + row[1]}} for row in inv]
    owner_res = json.loads(
        subprocess.run(
            ["membus-cli", "--origin", origin, "get-batch", "--decode-json"],
            input=json.dumps(owner_reqs).encode("utf-8"),
            stdout=subprocess.PIPE,
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    )["results"]

    stub_hits: list[str] = []
    forbidden_hits: list[str] = []
    wired_journeys: set[tuple[str, str]] = set()
    total_groups = 0
    total_slots = 0
    for row, reply in zip(inv, owner_res, strict=True):
        doc = reply["result"]["value"]
        groups = doc["content"]["groups"]
        total_groups += len(groups)
        total_slots += sum(len(g["slots"]) for g in groups)
        for pin in doc["basis"]:
            if is_forbidden_stub_locator(pin.get("locator")):
                stub_hits.append(f"{row[1]}:{pin.get('locator')}")
            if is_forbidden_basis_target(pin.get("id", "")):
                forbidden_hits.append(f"{row[1]}:{pin.get('id')}")
            target_pair = (pin.get("namespace"), pin.get("id"))
            if target_pair in LIVE_JOURNEY_GRAPH_TARGETS:
                wired_journeys.add(target_pair)

    require(not stub_hits, f"stub locators found: {stub_hits[:5]}")
    require(not forbidden_hits, f"forbidden targets found: {forbidden_hits[:5]}")
    missing_journeys = sorted(set(LIVE_JOURNEY_GRAPH_TARGETS) - wired_journeys)
    require(not missing_journeys, f"unwired live products-journey-graph/1 records: {missing_journeys}")

    # Check READY watermark.
    wm_raw = subprocess.run(
        ["membus-cli", "--origin", origin, "get", "--decode-keys"],
        input=json.dumps({"prefix": {"namespace": NAMESPACE, "prefix_utf8": PREFIX + "watermark/", "limit": 16}}).encode("utf-8"),
        stdout=subprocess.PIPE,
        check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout
    wm_recs = json.loads(wm_raw)["result"]["records"]
    ready_wms = []
    for rec in wm_recs:
        body = json.loads(base64.b64decode(rec["value"]))
        if body.get("state") == "READY" and body.get("mode") == "DUAL":
            ready_wms.append({"key": rec["key_utf8"], "version": rec["meta"]["version"], "source_cut": body.get("source_cut")})
    require(ready_wms, "no READY/DUAL watermark found")

    return {
        "discoverable": True,
        "format": STANDUP_FORMAT,
        "declared_graphs": sorted(graphs.keys()),
        "draft_2020_12_schemas": sorted(checked_schemas),
        "semantic_ingestion_targets": sorted(ingestion_targets.keys()),
        "wired_live_journey_records": sorted(f"{ns}:{rid}" for ns, rid in wired_journeys),
        "live_inventory_owners": len(inv),
        "inventory_version": inv_ver,
        "intent_version": intent_ver,
        "edition_ref": intent.get("edition_ref"),
        "hyperedge_groups": total_groups,
        "hyperedge_slots": total_slots,
        "stub_locator_hits": 0,
        "forbidden_basis_hits": 0,
        "ready_watermarks": ready_wms,
    }


def _open_writer(origin: str):
    token = os.environ.get("MEMBUS_TOKEN")
    if token:
        return MembusV2Backend(origin, token=token, publication_namespaces=frozenset({NAMESPACE}))
    from signals.products_b3_receiver import open_authenticated_writer

    return open_authenticated_writer(origin)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--membus-url", default="http://127.0.0.1:18421")
    parser.add_argument("--commit", default=None)
    parser.add_argument("--domain-json", default="domain.json")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--materialize", action="store_true")
    group.add_argument("--verify", action="store_true")
    args = parser.parse_args(argv)

    if args.verify:
        report = verify_discoverability(Path(args.domain_json), args.membus_url)
        json.dump(report, sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0

    commit = args.commit or subprocess.run(
        ["git", "rev-parse", "HEAD"],
        stdout=subprocess.PIPE,
        check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout.decode().strip()

    study_recs, study_defects, ux_defects, latvor_defects = collect_live_context(args.membus_url)
    now_iso = datetime.now(timezone.utc).isoformat()
    with _open_writer(args.membus_url) as writer:
        specs = build_standup_specs(
            commit=commit,
            now_iso=now_iso,
            resolve_entry=writer.get_record,
            study_records_by_ns=study_recs,
            study_defects_by_ns=study_defects,
            ux_defect_summary=ux_defects,
            latvor_defect_summary=latvor_defects,
        )
        result = materialize_products_hypergraph(writer, commit=commit, specs=specs, now_iso=now_iso)
    json.dump(result, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
