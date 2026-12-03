"""Golden and replay checks for candidate-only capability release derivation."""

import json
import os
import random
import subprocess
import sys
import unittest
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal, localcontext
from hashlib import sha256
from pathlib import Path
from unittest.mock import PropertyMock, patch

from products_capability_release import (
    BeforeAfter,
    ChangeMeasure,
    EvidencePin,
    FrameRef,
    HeldChange,
    LandingMeasures,
    MeasureChip,
    OutcomeBinding,
    ReleaseOrigin,
    Relevance,
    TryIt,
    derive_release_candidates,
)
from products_identity import IdentityPin, IdentityRelease, ResolvedClaim

OLD_SHA = "1" * 64
NEW_SHA = "2" * 64
ATTACHMENT = "3" * 64
PROMOTION = EvidencePin("fixture-proof", "promotion", "2", "4" * 64)
HISTORICAL = EvidencePin("fixture-proof", "archived", "1", "5" * 64)
MEASURE = EvidencePin("fixture-measures", "landing-counts", "2", "6" * 64)
BEFORE = FrameRef(HISTORICAL, "prior", "7" * 64)
AFTER = FrameRef(PROMOTION, "current", "8" * 64)
TRY = TryIt({"kind": "focus", "target": "north"}, "read", "sample.read")
ROUTE = "/updates/"
CAP_IDS = (
    "sample.attributed", "sample.expand", "sample.inspect", "sample.no-op", "sample.retire",
    "sample.revise", "sample.unannounced",
)


@dataclass(frozen=True)
class FixtureBinding:
    product: str
    from_edition_sha256: str
    to_edition_sha256: str
    prior_claims: dict
    current_claims: dict
    entries: tuple
    published_at: datetime


@dataclass(frozen=True)
class FixturePair:
    previous: IdentityRelease
    current: IdentityRelease
    binding: FixtureBinding
    input_sha256: str = ATTACHMENT


def claim(key, *, text=None, modality="demonstrated", path=ROUTE, evidence=None):
    if evidence is None:
        evidence = (("fixture", key, "a" * 64), ("fixture", "shared", "b" * 64))
    return ResolvedClaim(key, path, modality, text or f"Review {key}.", evidence)


def fake_pair(seed=0, clock=None):
    rng = random.Random(seed)

    def shuffled(values):
        values = tuple(values)
        return tuple(rng.sample(values, len(values)))

    before_bindings = {
        "sample.expand": ("claim.k", "claim.b", "claim.upgrade"),
        "sample.no-op": ("claim.same",), "sample.retire": ("claim.old",),
        "sample.revise": ("claim.evidence",), "sample.unannounced": (),
    }
    after_bindings = {
        "sample.attributed": ("claim.reported",),
        "sample.expand": ("claim.k", "claim.b", "claim.upgrade", "claim.extra"),
        "sample.inspect": ("claim.inspect",), "sample.no-op": ("claim.same",),
        "sample.revise": ("claim.evidence",), "sample.unannounced": ("claim.attributed-only",),
    }
    previous_claims = (
        claim("claim.k"), claim("claim.b"), claim("claim.same"), claim("claim.evidence"),
        claim("claim.old", path="/removed/"),
        claim("claim.upgrade", modality="planned", evidence=()),
    )
    current_claims = (
        claim("claim.k", text="Review a new section."), claim("claim.b", text="Review each branch."),
        claim("claim.same", path="/different/"), claim("claim.extra"), claim("claim.upgrade"),
        claim("claim.inspect"), claim("claim.reported", modality="attributed"),
        claim("claim.attributed-only", modality="attributed"),
        claim("claim.evidence", evidence=(("fixture", "claim.evidence", "c" * 64),
                                        ("fixture", "shared", "b" * 64))),
    )
    landing = LandingMeasures(3, 1, 2, 9, 9, "d" * 40, MEASURE)
    measured_change = ChangeMeasure(Decimal("0.9995"), MEASURE)

    def release(number, digest, bindings, claims):
        return IdentityRelease(
            IdentityPin("sample", number, digest), ("e" if number == 1 else "f") * 64, {},
            tuple(sorted({ROUTE, *(c.path for c in claims)})),
            shuffled(replace(c, evidence=shuffled(c.evidence)) for c in claims),
            (), shuffled(bindings), (),
        )

    def outcome(capability, change, key, text, **overrides):
        fields = {
            "evidence": shuffled((PROMOTION, HISTORICAL)),
            "neighborhood_ids": shuffled(("south", "north", "north")),
            "before_after": BeforeAfter(BEFORE, AFTER, "measured"),
            "measure": landing,
            "try_it": TRY,
            "relevance": Relevance(shuffled(("south", "north")),
                                   shuffled(("focus", "preview")), shuffled(("view", "sort"))),
            "chips": shuffled((
                MeasureChip(Decimal("9.00"), "checks", "9/9 checks", MEASURE),
                MeasureChip(Decimal("3"), "contracts", "3 contracts unblocked", MEASURE),
                MeasureChip(Decimal("2.0"), "neighborhoods", "2 neighborhoods", MEASURE),
            )),
        }
        fields.update(overrides)
        return OutcomeBinding(capability, change, key, text, ROUTE, **fields)

    entries = (
        outcome("sample.attributed", "introduced", "claim.reported", "You can read Café’s findings.",
                attribution="Café testing group"),
        outcome("sample.expand", "expanded", "claim.extra", "You can inspect an extra panel.",
                disclosure="You can review each branch in the new panel."),
        outcome("sample.inspect", "introduced", "claim.inspect", "You can inspect any row."),
        outcome("sample.retire", "retired", "claim.old", "You can read the retirement notice.",
                disclosure="You can find prior inspections in the archive.",
                before_after=BeforeAfter(BEFORE, None, "historical"), chips=(),
                measure=ChangeMeasure(Decimal("0.5005"), MEASURE)),
        outcome("sample.revise", "changed-behaviour", "claim.evidence", "You can replay the check.",
                measure=measured_change, try_it=None),
    )
    return FixturePair(
        release(1, OLD_SHA, before_bindings, previous_claims),
        release(2, NEW_SHA, after_bindings, current_claims),
        FixtureBinding(
            "sample", OLD_SHA, NEW_SHA,
            {key: shuffled(before_bindings[key]) for key in shuffled(before_bindings)},
            {key: shuffled(after_bindings[key]) for key in shuffled(after_bindings)},
            shuffled(entries), (clock or datetime).fromisoformat("2028-02-15T19:00:00-05:00"),
        ),
    )


def canonical(value):
    """Independent wire oracle for the golden values."""
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
            + "\n").encode("utf-8")


def goldens():
    archived = {"namespace": "fixture-proof", "record_id": "archived", "edition": "1",
                "sha256": "5" * 64}
    promoted = {"namespace": "fixture-proof", "record_id": "promotion", "edition": "2",
                "sha256": "4" * 64}
    measure = {"namespace": "fixture-measures", "record_id": "landing-counts", "edition": "2",
               "sha256": "6" * 64}
    before = {"bundle_pin": archived, "frame_id": "prior", "frame_sha256": "7" * 64}
    chips = [
        {"value": "9", "unit": "checks", "label": "9/9 checks", "measure_pin": measure},
        {"value": "3", "unit": "contracts", "label": "3 contracts unblocked", "measure_pin": measure},
        {"value": "2", "unit": "neighborhoods", "label": "2 neighborhoods", "measure_pin": measure},
    ]
    rows = []
    for capability, change, copy, overrides in (
        ("sample.attributed", "introduced", "You can read Café’s findings.",
         {"attribution": "Café testing group", "modality": "attributed", "push": False}),
        ("sample.expand", "expanded", "You can inspect an extra panel.",
         {"changed_claim_ids": ["claim.b", "claim.k"],
          "disclosure": "You can review each branch in the new panel."}),
        ("sample.inspect", "introduced", "You can inspect any row.", {}),
        ("sample.retire", "retired", "You can read the retirement notice.",
         {"disclosure": "You can find prior inspections in the archive.",
          "before_after": {"before_frame": before, "after_frame": None, "kind": "historical"},
          "chips": [], "push": False, "try_it": None,
          "magnitude": {"capability_score": 0.5, "tier": "B"}}),
        ("sample.revise", "changed-behaviour", "You can replay the check.",
         {"changed_claim_ids": ["claim.evidence"], "push": False, "try_it": None,
          "magnitude": {"capability_score": 1.0, "tier": "B"}}),
    ):
        identity = f"sample|{capability}|{'1' * 64}|{'2' * 64}".encode("utf-8")
        row = {
            "format": "capability-release-unit/1", "cru_id": sha256(identity).hexdigest()[:16],
            "product": "sample", "capability_id": capability, "attachment_sha256": "3" * 64,
            "origin": {"product": "sample", "capability_id": capability,
                       "from_edition_sha256": "1" * 64, "to_edition_sha256": "2" * 64},
            "change": change, "outcome_sentence": copy, "modality": "demonstrated",
            "evidence": [archived, promoted], "route": "/updates/",
            "canvas_anchor": {"neighborhood_ids": ["north", "south"], "station": "whats-changed"},
            "before_after": {"before_frame": before, "kind": "measured",
                             "after_frame": {"bundle_pin": promoted, "frame_id": "current",
                                             "frame_sha256": "8" * 64}},
            "try_it": {"intent": {"kind": "focus", "target": "north"},
                       "action_class": "read", "requires_capability": "sample.read"},
            "relevance_keys": {"neighborhood_ids": ["north", "south"],
                               "intent_kinds": ["focus", "preview"], "settings_keys": ["sort", "view"]},
            "chips": chips, "magnitude": {"capability_score": 1.749, "tier": "A"},
            "published_at": "2028-02-16T00:00:00Z", "new_until": "2028-03-17T00:00:00Z",
            "push": True,
        }
        rows.append(canonical({**row, **overrides}))
    return tuple(rows)


def alter(pair, capability, **changes):
    entries = tuple(replace(e, **changes) if e.capability_id == capability else e
                    for e in pair.binding.entries)
    return replace(pair, binding=replace(pair.binding, entries=entries))


class ProductsCapabilityReleaseTests(unittest.TestCase):
    def test_every_class_matches_golden_and_independent_hash(self):
        batch = derive_release_candidates(fake_pair())
        self.assertEqual((), batch.held)
        self.assertEqual(goldens(), tuple(c.body for c in batch.candidates))
        for candidate in batch.candidates:
            self.assertEqual(candidate.cru_id, json.loads(candidate.body)["cru_id"])
            self.assertEqual(sha256(candidate.body).hexdigest(), candidate.sha256)
        self.assertEqual("05bef08b5d9c4386", batch.candidates[2].cru_id)
        self.assertNotIn("sample.no-op", [row.origin.capability_id for row in batch.candidates])
        self.assertNotIn("sample.unannounced", [row.origin.capability_id for row in batch.candidates])

    def test_100_independent_permutations_keep_rows_and_holds(self):
        expected = goldens()
        for seed in range(100):
            with self.subTest(seed=seed):
                pair = alter(fake_pair(seed), "sample.attributed", attribution=None)
                batch = derive_release_candidates(pair)
                self.assertEqual(expected[1:], tuple(c.body for c in batch.candidates))
                self.assertEqual((HeldChange("sample.attributed", "cru-attribution-required"),),
                                 batch.held)

    def test_fresh_processes_use_attested_release_time_with_stable_bytes(self):
        path = Path(__file__).resolve()
        expected = b"".join(goldens())
        for seed, now in ((21, "2040-01-01T00:00:00+00:00"), (72, "2080-01-01T02:00:00+00:00")):
            with self.subTest(seed=seed, now=now):
                env = dict(os.environ, PYTHONHASHSEED=str(seed))
                env["PYTHONPATH"] = os.pathsep.join(
                    filter(None, (str(path.parent.parent), env.get("PYTHONPATH")))
                )
                actual = subprocess.check_output(
                    [sys.executable, "-B", str(path), "replay", str(seed), now],
                    cwd=path.parent.parent, env=env,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
                self.assertEqual(expected, actual)

    def test_current_removal_and_downgrade_require_approved_disclosure(self):
        pair = fake_pair()
        for current in (None, claim("claim.evidence", modality="attributed")):
            with self.subTest(current=current):
                new_claims = tuple(c for c in pair.current.claims if c.claim_id != "claim.evidence")
                mapping = dict(pair.binding.current_claims)
                if current is None:
                    mapping["sample.revise"] = ()
                else:
                    new_claims += (current,)
                changed = alter(
                    replace(pair, current=replace(pair.current, claims=new_claims),
                            binding=replace(pair.binding, current_claims=mapping)),
                    "sample.revise", claim_id=None,
                )
                held = derive_release_candidates(changed)
                self.assertEqual(goldens()[:-1], tuple(c.body for c in held.candidates))
                self.assertEqual((HeldChange("sample.revise", "cru-disclosure-required"),), held.held)
                disclosed = derive_release_candidates(alter(changed, "sample.revise",
                                                            disclosure="You can read the change."))
                self.assertEqual((), disclosed.held)
                row = json.loads(disclosed.candidates[-1].body)
                self.assertEqual("changed-behaviour", row["change"])
                self.assertEqual(["claim.evidence"], row["changed_claim_ids"])

    def test_demo_upgrade_is_expansion_without_a_second_row(self):
        pair = fake_pair()
        mapped = {**pair.binding.current_claims,
                  "sample.expand": pair.binding.prior_claims["sample.expand"]}
        old_claims = {c.claim_id: c for c in pair.previous.claims}
        current = replace(pair.current, claims=tuple(
            old_claims.get(c.claim_id, c) if c.claim_id in ("claim.k", "claim.b") else c
            for c in pair.current.claims
        ))
        pair = replace(pair, current=current, binding=replace(pair.binding, current_claims=mapped))
        batch = derive_release_candidates(alter(pair, "sample.expand", claim_id="claim.upgrade",
                                                disclosure=None))
        self.assertEqual((), batch.held)
        self.assertEqual(5, len(batch.candidates))
        row = json.loads(batch.candidates[1].body)
        self.assertEqual("expanded", row["change"])
        self.assertNotIn("changed_claim_ids", row)

    def test_binding_errors_hold_a_row_or_the_whole_pair(self):
        pair = fake_pair()
        same = next(e for e in pair.binding.entries if e.capability_id == "sample.inspect")
        doubled = replace(pair, binding=replace(pair.binding, entries=(*pair.binding.entries, same)))
        batch = derive_release_candidates(doubled)
        self.assertEqual((HeldChange("sample.inspect", "cru-outcome-binding-ambiguous"),), batch.held)
        self.assertEqual(goldens()[:2] + goldens()[3:], tuple(c.body for c in batch.candidates))
        for untrusted, code in (
            (replace(pair, binding=replace(pair.binding, product="other")), "cru-pair-invalid"),
            (replace(pair, binding=replace(pair.binding, current_claims={})), "cru-pair-binding-invalid"),
        ):
            with self.subTest(code=code):
                batch = derive_release_candidates(untrusted)
                self.assertEqual((), batch.candidates)
                self.assertEqual((HeldChange(None, code),), batch.held)

    def test_retired_identity_uses_old_binding(self):
        pair = alter(fake_pair(), "sample.retire", claim_id="claim.inspect")
        batch = derive_release_candidates(pair)
        self.assertEqual((HeldChange("sample.retire", "cru-claim-unbound"),), batch.held)

    def test_score_context_thresholds_ties_and_unverified_measure(self):
        pair = fake_pair()
        tests = (
            (LandingMeasures(1, 1, 1, 1, 1, "d" * 40, MEASURE), {"capability_score": 1.0, "tier": "A"}),
            (LandingMeasures(1, 1, 1, 1, 1, "d" * 40, MEASURE, True),
             {"capability_score": 1.0, "tier": "S"}),
            (ChangeMeasure(Decimal("0.4999"), MEASURE), {"capability_score": 0.5, "tier": "C"}),
            (ChangeMeasure(Decimal("0.5005"), MEASURE), {"capability_score": 0.5, "tier": "B"}),
            (ChangeMeasure(Decimal("0.5015"), MEASURE), {"capability_score": 0.502, "tier": "B"}),
        )
        for measure, expected in tests:
            with self.subTest(measure=measure), localcontext() as ambient:
                ambient.prec = 2
                batch = derive_release_candidates(alter(pair, "sample.inspect", measure=measure))
                self.assertEqual(expected, json.loads(batch.candidates[2].body)["magnitude"])
        for measure in (None, ChangeMeasure(Decimal("-1"), MEASURE),
                        LandingMeasures(3, 1, 2, 8, 9, "d" * 40, MEASURE)):
            with self.subTest(measure=measure):
                batch = derive_release_candidates(alter(pair, "sample.inspect", measure=measure))
                self.assertEqual((HeldChange("sample.inspect", "cru-magnitude-unknown"),), batch.held)

    def test_full_origin_distinguishes_editions_and_stops_short_id_collision(self):
        origin = ReleaseOrigin("sample", "sample.inspect", OLD_SHA, NEW_SHA)
        self.assertNotEqual(origin.cru_id, replace(origin, to_edition_sha256="f" * 64).cru_id)
        with self.assertRaises(ValueError):
            replace(origin, capability_id="sample|inspect").cru_id
        with patch.object(ReleaseOrigin, "cru_id", new_callable=PropertyMock, return_value="0" * 16):
            batch = derive_release_candidates(fake_pair())
        self.assertEqual((), batch.candidates)
        self.assertEqual((HeldChange(None, "cru-id-collision"),), batch.held)


if __name__ == "__main__" and sys.argv[1:2] == ["replay"]:
    import products_capability_release

    now = datetime.fromisoformat(sys.argv[3])

    class ReplayClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz is not None else now.replace(tzinfo=None)

    with patch.object(products_capability_release, "datetime", ReplayClock):
        replay = derive_release_candidates(fake_pair(int(sys.argv[2]), clock=ReplayClock))
    assert not replay.held
    sys.stdout.buffer.write(b"".join(candidate.body for candidate in replay.candidates))
