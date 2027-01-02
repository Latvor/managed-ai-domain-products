"""Tests for Effort Kinematics motion telemetry hooks in Products semantic ingestion."""

from __future__ import annotations

from pathlib import Path

import pytest
from coord_ecosystem.effort_motion import EffortMotionEmitter, load_jsonl_spool
from managed_ai_domain_sdk.types import DomainSdkError

from signals import products_semantic_ingestion as psi
from signals.products_hypergraph_standup import build_p_journey_documents


def test_products_validate_emits_pass_and_stub_reject(tmp_path: Path) -> None:
    spool = tmp_path / "products-motion.jsonl"
    journey = next(iter(build_p_journey_documents().values()))
    emitter = EffortMotionEmitter(spool_path=spool)
    try:
        report = psi.validate_artifact_payload(
            journey,
            slug="oulipoly-landing-journey",
            motion_emitter=emitter,
        )
        assert report["valid"] is True

        with pytest.raises(DomainSdkError):
            psi.validate_artifact_payload(
                journey,
                slug="oulipoly-landing-journey",
                extra_basis=[
                    {"namespace": "oulipoly-landing", "id": "home-page", "locator": "/content/path"}
                ],
                motion_emitter=emitter,
            )
        assert emitter.flush(timeout=2.0)
    finally:
        emitter.close()

    events = load_jsonl_spool(spool)
    assert [e.event_verb for e in events] == [
        "hit_barrier",
        "barrier_pass",
        "hit_barrier",
        "barrier_reject",
    ]
    assert events[0].domain_id == psi.NAMESPACE
    assert events[0].barrier_id == "schema_and_anti_stub"
    assert events[1].rq1_residual_after == 0
    assert events[3].reason_code == "forbidden_stub_locator"


def test_products_ingest_emits_option_b_reject_and_tolerates_missing_coord(tmp_path: Path) -> None:
    spool = tmp_path / "products-ingest.jsonl"
    journey = next(iter(build_p_journey_documents().values()))

    class _ForeignStore:
        publication_namespaces = frozenset({"foreign-ns"})

    emitter = EffortMotionEmitter(spool_path=spool)
    try:
        with pytest.raises(DomainSdkError):
            psi.ingest_semantic_artifact(
                _ForeignStore(),
                journey,
                commit="a" * 40,
                slug="foreign-check",
                motion_emitter=emitter,
            )
        assert emitter.flush(timeout=2.0)
    finally:
        emitter.close()

    events = load_jsonl_spool(spool)
    assert [e.event_verb for e in events] == ["enter_node", "hit_barrier", "barrier_reject"]
    assert events[1].barrier_id == "option_b_home_scope"
    assert events[2].reason_code == "option_b_foreign_write"

    prev_mod = psi._MOTION_MODULE
    psi.reset_products_motion_emitter()
    try:
        psi._MOTION_MODULE = None
        report = psi.validate_artifact_payload(journey, slug="no-coord-check")
        assert report["valid"] is True
    finally:
        psi._MOTION_MODULE = prev_mod
