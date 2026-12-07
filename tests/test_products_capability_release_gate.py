"""Conformance tests for products_capability_release_gate and derive_release_units (AC-CRU-GATE-01..08 + MULTI)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

from managed_ai_information.store.domain_api import encode, sha
from managed_ai_information.store.selection.domain_selection import DomainSelection
from product_capture_fixture import World, context as capture_context
import products_capability_release as pcr
from products_capability_release import (
    BeforeAfter,
    EvidencePin,
    FrameRef,
    Held,
    MeasureChip,
    ReleaseObservationPolicy,
    ReleaseUnitBatch,
    Relevance,
    TryIt,
    derive_release_units,
    qualify_release_candidate,
)
from products_capability_release_gate import (
    Candidate,
    FrameEndpoint,
    GateContext,
    PinnedBody,
    capability_release_smells,
)
from products_capture_fidelity import read_manifest
from products_identity import IdentityPin, IdentityRelease, ResolvedClaim

ROOT = Path(__file__).resolve().parents[1]
PRODUCT = "example-product"
CAPABILITY = "sample.inspect"
CLAIM = "show-details"
ROUTE = "/sample/"
COPY = "You can now open your saved views and see more detail for each."
STAMP = "2026-01-02T03:04:05Z"
NEW_UNTIL = "2026-02-01T03:04:05Z"
WINDOW = "this release"
OLD, NEW = "1" * 64, "2" * 64
ATTACH_SHA = "9" * 64
OLD_COMMIT, NEW_COMMIT = "4" * 40, "5" * 40
ANCHOR = "sample-neighborhood"
ACTION = {
    "intent": {"kind": "focus", "target": "sample-view"},
    "action_class": "read",
    "requires_capability": "sample.read",
}
SCOPE = {
    "product": PRODUCT,
    "capability_id": CAPABILITY,
    "from_edition_sha256": OLD,
    "to_edition_sha256": NEW,
}


def payload(name: str, document: dict) -> PinnedBody:
    raw = json.dumps(document, sort_keys=True).encode("utf-8")
    return PinnedBody(
        {"namespace": "invented", "record_id": name, "edition": "1", "sha256": sha256(raw).hexdigest()},
        raw,
    )


def mounted_system(package: Path = ROOT) -> SimpleNamespace:
    manifest = package / "domain.json"
    return SimpleNamespace(
        domain_selection=DomainSelection(
            manifest.parent,
            {"domains": [{"path": "domain.json", "sha256": sha256(manifest.read_bytes()).hexdigest()}]},
        )
    )


def measured_frame(edition: str, commit: str, width_offset: int, side: str):
    world = World()
    world.manifest["edition"]["commit"] = commit
    for capture in world.manifest["captures"]:
        capture["commit"] = commit
    for scene in world.scenes.values():
        scene["frame"]["width"] += width_offset
    raw, custody, oracle = world.encoded()
    capture = read_manifest(raw).capture("task-graph")
    pin = {"namespace": "invented", "record_id": "manifest", "edition": commit, "sha256": sha256(raw).hexdigest()}
    attestation = payload(
        "frame-attestation",
        {
            "format": "capability-release-frame/1",
            "scope": SCOPE,
            "side": side,
            "kind": "measured",
            "edition_sha256": edition,
            "commit": commit,
            "frame_sha256": capture.scene_sha256,
            "capture_id": capture.capture_id,
            "manifest_pin": pin,
        },
    )
    return (
        FrameEndpoint(
            capture.scene_sha256,
            custody(capture.scene_sha256),
            edition,
            commit,
            attachment=attestation,
            capture_id=capture.capture_id,
            manifest=PinnedBody(pin, raw),
        ),
        custody,
        oracle,
    )


def revise(candidate: Candidate, **wire) -> Candidate:
    return replace(candidate, wire={**candidate.wire, **wire})


def with_ctx(candidate: Candidate, **settings) -> Candidate:
    return replace(candidate, context=replace(candidate.context, **settings))


def recopy(candidate: Candidate, sentence: str, verb: str = "open") -> Candidate:
    served = {ROUTE: {CLAIM: sentence}}
    claim = replace(candidate.context.current.claims[0], text=sentence)
    current = replace(candidate.context.current, claims=(claim,))
    return revise(
        with_ctx(candidate, approved_copy=sentence, outcome_verb=verb, served=served, current=current),
        outcome_sentence=sentence,
    )


def repin(candidate: Candidate, **source_fields) -> Candidate:
    source = payload("promotion", {**json.loads(candidate.context.promotion.raw), **source_fields})
    evidence = [source.pin]
    if candidate.context.attribution is not None:
        evidence.append(candidate.context.attribution.pin)
    return revise(with_ctx(candidate, promotion=source), evidence=evidence)


def remeasure(candidate: Candidate, label: str | None = None, **source_fields) -> Candidate:
    measure = payload("measure", {**json.loads(candidate.context.measures[0].raw), **source_fields})
    chip = {**candidate.wire["chips"][0], "measure_pin": measure.pin}
    return revise(with_ctx(candidate, measures=(measure,)), chips=[{**chip, "label": label or chip["label"]}])


def fixture(system, change: str = "introduced", modality: str = "demonstrated") -> Candidate:
    retirement = change == "retired"
    copy = "You can now open the replacement view." if retirement else COPY
    claim = ResolvedClaim(CLAIM, ROUTE, modality, copy, ())
    previous = IdentityRelease(
        IdentityPin(PRODUCT, 1, OLD), "3" * 64, {}, (), (), (), (CAPABILITY,) if retirement else (), ()
    )
    current = IdentityRelease(
        IdentityPin(PRODUCT, 2, NEW), "6" * 64, {}, (ROUTE,), (claim,), (), () if retirement else (CAPABILITY,), ()
    )
    promotion = payload(
        "promotion",
        {
            "family": "promotion",
            "status": "promoted",
            "capability_release": {**SCOPE, "change": change, "claim_id": CLAIM},
            "proof": {"verdict": "held", "occurred_at": STAMP},
        },
    )
    measure = payload(
        "measure",
        {
            "format": "capability-release-measure/1",
            "scope": SCOPE,
            "window": WINDOW,
            "unit": "checks",
            "numerator": 9,
            "denominator": 9,
        },
    )
    before, before_custody, before_oracle = measured_frame(OLD, OLD_COMMIT, 0, "before_frame")
    after, after_custody, after_oracle = measured_frame(NEW, NEW_COMMIT, 10, "after_frame")
    attribution = (
        payload(
            "attribution",
            {
                "format": "capability-attribution/1",
                "scope": SCOPE,
                "claim_id": CLAIM,
                "source_name": "Example reviewer",
            },
        )
        if modality == "attributed"
        else None
    )
    origin = pcr.ReleaseOrigin(PRODUCT, CAPABILITY, OLD, NEW)
    wire = {
        "format": "capability-release-unit/1",
        "cru_id": origin.cru_id,
        "product": PRODUCT,
        "capability_id": CAPABILITY,
        "origin": {
            "product": PRODUCT,
            "capability_id": CAPABILITY,
            "from_edition_sha256": OLD,
            "to_edition_sha256": NEW,
        },
        "attachment_sha256": ATTACH_SHA,
        "change": change,
        "modality": modality,
        "outcome_sentence": copy,
        "route": ROUTE,
        "published_at": STAMP,
        "new_until": None if retirement else NEW_UNTIL,
        "push": (not retirement) and modality == "demonstrated",
        "canvas_anchor": {"station": "whats-changed", "neighborhood_ids": [ANCHOR]},
        "try_it": None if retirement else ACTION,
        "relevance_keys": {"neighborhood_ids": [ANCHOR], "intent_kinds": ["focus"], "settings_keys": []},
        "before_after": {
            "kind": "measured",
            "before_frame": {
                "bundle_pin": before.manifest.pin,
                "frame_id": before.capture_id,
                "frame_sha256": before.frame_sha256,
            },
            "after_frame": {
                "bundle_pin": after.manifest.pin,
                "frame_id": after.capture_id,
                "frame_sha256": after.frame_sha256,
            },
        },
        "evidence": [promotion.pin] if attribution is None else [promotion.pin, attribution.pin],
        "chips": [{"label": "9/9 checks", "value": "1", "unit": "checks", "measure_pin": measure.pin}],
        "magnitude": {"capability_score": 1.749, "tier": "A"},
    }
    if attribution is not None:
        wire["attribution"] = "Example reviewer"
    gate = GateContext(
        system=system,
        previous=previous,
        current=current,
        claim_id=CLAIM,
        approved_copy=copy,
        outcome_verb="open",
        served={ROUTE: {CLAIM: copy}},
        promotion=promotion,
        attribution=attribution,
        measures=(measure,),
        measurement_window=WINDOW,
        topology=frozenset({ANCHOR}),
        allowed_actions=frozenset({("focus", "read", "sample.read", "sample-view")}),
        frames=(before, after),
        example_frames=frozenset(),
        provenance={OLD: OLD_COMMIT, NEW: NEW_COMMIT}.get,
        capture_context=capture_context(),
        read_scene_bytes=lambda digest: after_custody(digest) or before_custody(digest),
        oracle=lambda digest: after_oracle(digest) or before_oracle(digest),
    )
    return Candidate(wire, gate)


def classify(candidate: Candidate) -> tuple[str, ...]:
    return tuple(smell.code for smell in capability_release_smells(candidate))


def specimen(candidate: Candidate) -> Candidate:
    pair = tuple(
        replace(
            item,
            attachment=payload("specimen-frame", {**json.loads(item.attachment.raw), "kind": "specimen"}),
        )
        for item in candidate.context.frames
    )
    return revise(
        with_ctx(
            candidate,
            frames=pair,
            example_frames=frozenset((item.edition_sha256, item.frame_sha256) for item in pair),
        ),
        before_after={**candidate.wire["before_after"], "kind": "specimen"},
    )


class CapabilityReleaseGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.system = mounted_system()
        cls.valid = fixture(cls.system)

    def test_positive_controls_and_mounted_schema_acceptance(self) -> None:
        cases = {
            "demonstrated_measured": self.valid,
            "fourteen_words": recopy(self.valid, COPY[:-1] + " one."),
            "retired_nonpushable": fixture(self.system, change="retired"),
            "supported_attribution": fixture(self.system, modality="attributed"),
            "labeled_specimen": specimen(self.valid),
            "numeric_count": revise(
                remeasure(self.valid, label="9 checks", denominator=None),
                chips=[{**remeasure(self.valid, label="9 checks", denominator=None).wire["chips"][0], "value": "9"}],
            ),
        }
        for key, candidate in cases.items():
            with self.subTest(key=key):
                self.assertEqual(classify(candidate), ())
                batch = derive_release_units([candidate])
                self.assertEqual(len(batch.accepted), 1)
                self.assertEqual(batch.held, ())
                self.assertEqual(json.loads(batch.accepted[0]), candidate.wire)

    def test_ac_cru_gate_01_hype(self) -> None:
        candidate = self.valid
        mutations = (
            revise(candidate, chips=[*candidate.wire["chips"], {"label": "SeAmLeSs"}]),
            recopy(candidate, "You can now open your saved views with powerful detail."),
            recopy(candidate, "You can now open your saved views and see more detail for each!"),
            recopy(candidate, "You can now open your saved views with game\u2011changing detail."),
        )
        for idx, mut in enumerate(mutations):
            with self.subTest(mutation=idx):
                self.assertEqual(classify(mut), ("cru-hype",))
                batch = derive_release_units([mut])
                self.assertEqual(batch.accepted, ())
                self.assertEqual(len(batch.held), 1)

    def test_ac_cru_gate_02_no_try(self) -> None:
        candidate = self.valid
        retired = fixture(self.system, change="retired")
        mutations = (
            revise(candidate, try_it=None),
            revise(candidate, try_it={**ACTION, "action_class": "execute"}),
            revise(candidate, try_it={**ACTION, "intent": {"kind": "focus", "target": "foreign"}}),
            revise(retired, push=True),
            revise(retired, try_it=ACTION),
        )
        for idx, mut in enumerate(mutations):
            with self.subTest(mutation=idx):
                self.assertEqual(classify(mut), ("cru-no-try",))
                self.assertEqual(derive_release_units([mut]).accepted, ())

    def test_ac_cru_gate_03_planned_claim_and_div_03_attributed_override(self) -> None:
        # DIV-CRU-GATE-03-attributed-code: planned, attributed push=true, attributed without pin,
        # and attributed missing wire.attribution MUST emit exactly ('cru-planned-claim',).
        planned = fixture(self.system, modality="planned")
        attr = fixture(self.system, modality="attributed")
        attr_no_wire_name = revise(attr)
        attr_no_wire_name = replace(
            attr_no_wire_name,
            wire={k: v for k, v in attr.wire.items() if k != "attribution"},
        )
        mutations = {
            "planned_claim": planned,
            "attributed_push_true": revise(attr, push=True),
            "attributed_without_pin": with_ctx(attr, attribution=None),
            "attributed_missing_wire_name": attr_no_wire_name,
        }
        for name, mut in mutations.items():
            with self.subTest(case=name):
                self.assertEqual(classify(mut), ("cru-planned-claim",))
                self.assertEqual(derive_release_units([mut]).accepted, ())

        # Control: valid attributed with verified pin and push=False passes
        self.assertEqual(classify(attr), ())
        self.assertEqual(len(derive_release_units([attr]).accepted), 1)

    def test_ac_cru_gate_04_route_mismatch(self) -> None:
        candidate = self.valid
        retired = fixture(self.system, change="retired")
        mutations = (
            with_ctx(candidate, served={}),
            with_ctx(candidate, served={ROUTE: {CLAIM: "Other copy."}}),
            revise(candidate, route="/removed/"),
            with_ctx(retired, served={}),
        )
        for idx, mut in enumerate(mutations):
            with self.subTest(mutation=idx):
                self.assertEqual(classify(mut), ("cru-route-mismatch",))
                self.assertEqual(derive_release_units([mut]).accepted, ())

    def test_ac_cru_gate_05_text_wall(self) -> None:
        candidate = self.valid
        mutations = (
            recopy(candidate, COPY[:-1] + " one time."),  # 15 words
            recopy(candidate, "You can now open it. See details."),  # two sentences
            recopy(candidate, COPY + "\n"),  # multiline
            recopy(candidate, "A view with more details."),  # missing action verb
            revise(candidate, outcome_sentence="You can now open your saved views."),  # differs from approved copy
        )
        for idx, mut in enumerate(mutations):
            with self.subTest(mutation=idx):
                self.assertEqual(classify(mut), ("cru-text-wall",))
                self.assertEqual(derive_release_units([mut]).accepted, ())

    def test_ac_cru_gate_06_unanchored(self) -> None:
        candidate = self.valid
        mutations = (
            with_ctx(candidate, topology=frozenset({"other-anchor"})),
            revise(candidate, canvas_anchor={"station": "elsewhere", "neighborhood_ids": [ANCHOR]}),
            revise(candidate, canvas_anchor={"station": "whats-changed", "neighborhood_ids": []}),
        )
        for idx, mut in enumerate(mutations):
            with self.subTest(mutation=idx):
                self.assertEqual(classify(mut), ("cru-unanchored",))
                self.assertEqual(derive_release_units([mut]).accepted, ())

    def test_ac_cru_gate_07_unmeasured_number(self) -> None:
        candidate = self.valid
        mutations = (
            with_ctx(candidate, measures=()),
            remeasure(candidate, scope={**SCOPE, "capability_id": "other"}),
            remeasure(candidate, scope={**SCOPE, "to_edition_sha256": OLD}),
            remeasure(candidate, unit="seconds"),
            remeasure(candidate, window="last release"),
            with_ctx(candidate, measures=(replace(candidate.context.measures[0], raw=b"{}"),)),
            revise(candidate, chips=[{**candidate.wire["chips"][0], "label": "8/9 checks"}]),
            revise(candidate, chips=[*candidate.wire["chips"], {"label": "12 rows"}]),
        )
        for idx, mut in enumerate(mutations):
            with self.subTest(mutation=idx):
                self.assertEqual(classify(mut), ("cru-unmeasured-number",))
                self.assertEqual(derive_release_units([mut]).accepted, ())

    def test_ac_cru_gate_08_unproven(self) -> None:
        candidate = self.valid
        before, after = candidate.context.frames
        wrong_scope = {**json.loads(candidate.context.promotion.raw)["capability_release"], "capability_id": "other"}
        wrong_unit_att = payload(
            "frame-attestation",
            {**json.loads(after.attachment.raw), "scope": {**SCOPE, "capability_id": "another-capability"}},
        )
        mismatched_claim = replace(candidate.context.current.claims[0], modality="attributed")
        mutations = {
            "missing_promotion": with_ctx(candidate, promotion=None),
            "tampered_promotion": with_ctx(candidate, promotion=replace(candidate.context.promotion, raw=b"{}")),
            "wrong_family": repin(candidate, family="receipt"),
            "wrong_edition": repin(
                candidate, capability_release={**wrong_scope, "capability_id": CAPABILITY, "to_edition_sha256": OLD}
            ),
            "wrong_unit": repin(candidate, capability_release=wrong_scope),
            "legacy_null_verdict": repin(candidate, proof={}),
            "after_frame_wrong_edition": with_ctx(candidate, frames=(before, replace(after, edition_sha256=OLD))),
            "forged_frame_bytes": with_ctx(candidate, frames=(before, replace(after, frame_bytes=b"{}"))),
            "forged_manifest": with_ctx(
                candidate, frames=(before, replace(after, manifest=replace(after.manifest, raw=after.manifest.raw + b" ")))
            ),
            "wrong_historical_commit": with_ctx(candidate, frames=(replace(before, commit=NEW_COMMIT), after)),
            "wrong_capture": with_ctx(candidate, frames=(before, replace(after, capture_id="information-graph"))),
            "wrong_frame_unit": with_ctx(candidate, frames=(before, replace(after, attachment=wrong_unit_att))),
            "oracle_disagrees": with_ctx(candidate, oracle=lambda _: None),
            "specimen_missing_example": with_ctx(specimen(candidate), example_frames=frozenset()),
            "claim_modality_mismatch": with_ctx(
                candidate, current=replace(candidate.context.current, claims=(mismatched_claim,))
            ),
        }
        for name, mut in mutations.items():
            with self.subTest(case=name):
                self.assertEqual(classify(mut), ("cru-unproven",))
                self.assertEqual(derive_release_units([mut]).accepted, ())

    def test_ac_cru_gate_multi_stable_order_and_deduplication(self) -> None:
        candidate = self.valid
        chips = [{"label": "MAGIC"}, {"label": "HUGE"}, {"label": "12 rows"}]
        invalid = revise(
            with_ctx(candidate, promotion=None, topology=frozenset(), served={}),
            try_it=None,
            chips=chips,
        )
        result = classify(invalid)
        self.assertEqual(
            result,
            (
                "cru-hype",
                "cru-no-try",
                "cru-route-mismatch",
                "cru-unanchored",
                "cru-unmeasured-number",
                "cru-unproven",
            ),
        )
        self.assertEqual(result, classify(revise(invalid, chips=list(reversed(chips)))))

    def test_public_producer_validates_mounted_schema_and_holds_invalid_rows(self) -> None:
        retirement = fixture(self.system, change="retired")
        staged = with_ctx(retirement, promotion=None)
        malformed = revise(retirement, format="bad")

        batch = derive_release_units([staged, malformed, retirement])
        self.assertIsInstance(batch, ReleaseUnitBatch)
        self.assertEqual(len(batch.accepted), 1)
        self.assertEqual([h.reason for h in batch.held], ["release-smells", "mounted-release-schema-rejected"])
        self.assertEqual([s.code for s in batch.held[0].smells], ["cru-unproven"])

        row = json.loads(batch.accepted[0])
        self.assertEqual(row, retirement.wire)
        self.assertFalse(row["push"])
        self.assertIsNone(row["try_it"])
        self.assertNotIn("context", row)
        self.assertEqual(batch.accepted[0], qualify_release_candidate(retirement))

    def test_public_producer_reexports_gate_and_handles_missing_schema(self) -> None:
        self.assertIs(pcr.capability_release_smells, capability_release_smells)
        no_schema_sys = SimpleNamespace(domain_selection=SimpleNamespace(schemas={}, validate_record=lambda _: None))
        cand = with_ctx(self.valid, system=no_schema_sys)
        self.assertEqual(qualify_release_candidate(cand), Held(CAPABILITY, "mounted-release-schema-missing"))

    def test_derive_release_units_handles_verified_pair_held_changes_and_policy_plumbing(self) -> None:
        # 1) VerifiedPair branch with held derivation change must not raise AttributeError.
        bad_pair = SimpleNamespace(
            previous=SimpleNamespace(pin=SimpleNamespace(product_id="p", edition=1, sha256="a" * 64)),
            current=SimpleNamespace(pin=SimpleNamespace(product_id="p", edition=1, sha256="a" * 64)),
            binding=SimpleNamespace(
                product="p", from_edition_sha256="a" * 64, to_edition_sha256="a" * 64,
                published_at=None, prior_claims={}, current_claims={}, entries=(),
            ),
            input_sha256="b" * 64,
        )
        batch = derive_release_units(bad_pair)
        self.assertEqual(batch.accepted, ())
        self.assertEqual(batch.held, (Held("", "cru-pair-invalid"),))

        # 2) Policy plumbing allows caller to disable hype check in derive_release_units / qualify_release_candidate.
        hyped = recopy(self.valid, "You can now open your saved views with powerful detail.")
        self.assertIsInstance(qualify_release_candidate(hyped), Held)
        no_hype = ReleaseObservationPolicy(check_hype=False)
        self.assertIsInstance(qualify_release_candidate(hyped, policy=no_hype), bytes)
        self.assertEqual(len(derive_release_units([hyped], policy=no_hype).accepted), 1)


if __name__ == "__main__":
    unittest.main()
