"""Acceptance tests for products_copy_trial (S1-S9 and S1b/S2b/S3b)."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import subprocess
import sys
import unittest

import products_copy_trial as ct

ROOT = Path(__file__).resolve().parents[1]
FROZEN_DIGEST = hashlib.sha256(b"frozen-hero-copy-fixture-v1").hexdigest()
ALT_DIGEST = hashlib.sha256(b"tampered-hero-copy-fixture-v1").hexdigest()
VIEWPORTS = ("390x844", "1365x768")
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def _score_to_adjudicated(score: int, *, prefer_goal: bool = True, prefer_output: bool = False) -> list[int]:
    """Deterministic 4-proposition vector summing to `score` in [0, 4]."""
    if score < 0 or score > 4:
        raise ValueError("score must be 0..4")
    if prefer_output:
        order = (3, 2, 1, 0)
    elif prefer_goal:
        order = (0, 1, 2, 3)
    else:
        order = (2, 3, 1, 0)
    vec = [0, 0, 0, 0]
    for idx in order[:score]:
        vec[idx] = 1
    return vec


def _make_cell_scores(n: int, mean_target: float, spread: int = 1) -> list[int]:
    """Construct n integer scores in [0, 4] whose exact mean matches `mean_target` (when feasible)."""
    total = round(mean_target * n)
    base = total // n
    rem = total % n
    scores = [base + (1 if i < rem else 0) for i in range(n)]
    if spread > 0:
        # Add balanced +/-1 variance around the mean while keeping scores in [0, 4] and exact mean
        lo_idx, hi_idx = 0, n - 1
        swaps = n // 4
        done = 0
        while done < swaps and lo_idx < hi_idx:
            if scores[lo_idx] - 1 >= 0 and scores[hi_idx] + 1 <= 4:
                scores[lo_idx] -= 1
                scores[hi_idx] += 1
                done += 1
            lo_idx += 1
            hi_idx -= 1
    return scores


def _build_trial_rows(
    cell_means: dict[tuple[str, str], float],
    false_recalls: dict[str, int],
    *,
    n_per_cell: int = 40,
    fixture_digest: str = FROZEN_DIGEST,
    spread: int = 1,
    arm_prefs: dict[str, tuple[bool, bool]] | None = None,
) -> list[dict]:
    """Build a synthetic 240-row graded dataset with perfect agreement (kappa=1.0)."""
    prefs = arm_prefs or {"A": (True, False), "B": (True, False), "C": (False, True)}
    rows: list[dict] = []
    # Track remaining false-recall flags per arm across viewports
    fr_left = dict(false_recalls)
    idx = 0
    # Interleave across arms/viewports so first 40 responses span all classes cleanly
    cell_score_lists = {
        (arm, vp): _make_cell_scores(n_per_cell, cell_means[(arm, vp)], spread=spread)
        for arm in ct.ARMS
        for vp in VIEWPORTS
    }
    for i in range(n_per_cell):
        for vp in VIEWPORTS:
            for arm in ct.ARMS:
                score = cell_score_lists[(arm, vp)][i]
                prefer_goal, prefer_output = prefs[arm]
                adj = _score_to_adjudicated(score, prefer_goal=prefer_goal, prefer_output=prefer_output)
                grades = [[v, v] for v in adj]
                fr = 1 if fr_left.get(arm, 0) > 0 else 0
                if fr:
                    fr_left[arm] -= 1
                idx += 1
                rows.append({
                    "participant": f"p-{idx:04d}-anon",
                    "arm": arm,
                    "viewport": vp,
                    "prior_use": "yes" if (i % 2 == 0) else "no",
                    "fixture_digest": fixture_digest,
                    "exposure_ms": 5000.0,
                    "visibility_ok": True,
                    "dpr": 2.0,
                    "answers": ["a", "b", "c", "d"],
                    "grades": grades,
                    "adjudicated": adj,
                    "false_recall": fr,
                    "false_recall_grades": [fr, fr],
                    "valid": True,
                    "exclusion_reason": None,
                })
    return rows


class CopyTrialTests(unittest.TestCase):
    def test_s1_alloc_and_s1b_block3_balance_and_cross_process(self) -> None:
        strata = [(vp, pu) for vp in VIEWPORTS for pu in ("yes", "no")]
        # Any arrival order across 240 arrivals: arm counts per stratum never differ by > 1
        arrival_order = [strata[(i * 7 + (i // 5)) % len(strata)] for i in range(240)]
        counts = {s: {a: 0 for a in ct.ARMS} for s in strata}
        next_k = {s: 0 for s in strata}
        assigned_first: list[str] = []

        for s in arrival_order:
            k = next_k[s]
            arm = ct.assign("trial-seed-41", s, k)
            next_k[s] = k + 1
            counts[s][arm] += 1
            assigned_first.append(arm)
            self.assertLessEqual(
                max(counts[s].values()) - min(counts[s].values()),
                1,
                f"imbalance in stratum {s} at k={k}: {counts[s]}",
            )

        # Same seed gives exact same allocation
        next_k2 = {s: 0 for s in strata}
        assigned_second = []
        for s in arrival_order:
            k = next_k2[s]
            assigned_second.append(ct.assign("trial-seed-41", s, k))
            next_k2[s] = k + 1
        self.assertEqual(assigned_first, assigned_second)

        # Identical across two separate Python processes (with differing PYTHONHASHSEED)
        script = (
            "import json, products_copy_trial as ct; "
            "print(json.dumps([ct.assign('trial-seed-41', ('390x844', 'yes'), k) for k in range(30)]))"
        )
        env1 = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONHASHSEED": "11"}
        env2 = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONHASHSEED": "99991"}
        out1 = subprocess.check_output(
            [sys.executable, "-c", script], env=env1, text=True, creationflags=CREATE_NO_WINDOW
        ).strip()
        out2 = subprocess.check_output(
            [sys.executable, "-c", script], env=env2, text=True, creationflags=CREATE_NO_WINDOW
        ).strip()
        self.assertEqual(out1, out2)

    def test_s2_kappa_gate_blocks_at_065_and_passes_at_080(self) -> None:
        # 40 pairs with 50/50 split: 33/40 agree -> po=0.825, pe=0.5 -> kappa = 0.65
        pairs_065 = (
            [(1, 1)] * 16 + [(0, 0)] * 17 + [(1, 0)] * 4 + [(0, 1)] * 3
        )
        k65 = ct.cohens_kappa(pairs_065)
        self.assertAlmostEqual(k65["kappa"], 0.65, places=2)

        # 40 pairs with 50/50 split: 36/40 agree -> po=0.90, pe=0.5 -> kappa = 0.80
        pairs_080 = (
            [(1, 1)] * 18 + [(0, 0)] * 18 + [(1, 0)] * 2 + [(0, 1)] * 2
        )
        k80 = ct.cohens_kappa(pairs_080)
        self.assertAlmostEqual(k80["kappa"], 0.80, places=2)

        rows = _build_trial_rows(
            {
                ("A", "390x844"): 2.6, ("A", "1365x768"): 2.6,
                ("B", "390x844"): 2.0, ("B", "1365x768"): 2.0,
                ("C", "390x844"): 2.0, ("C", "1365x768"): 2.0,
            },
            {"A": 4, "B": 4, "C": 4},
        )
        # Inject kappa=0.65 on proposition 0 ('goal') in first 40 responses
        rows_low = [dict(r, grades=[list(p) for p in r["grades"]]) for r in rows]
        for i in range(40):
            rows_low[i]["grades"][0] = list(pairs_065[i])
        res_low = ct.decide(rows_low, expected_fixture_digest=FROZEN_DIGEST, bootstrap_b=1000, bootstrap_seed=7)
        self.assertEqual(res_low["status"], "agreement-below-gate")
        self.assertAlmostEqual(res_low["kappa"]["goal"]["kappa"], 0.65, places=2)

        # Inject kappa=0.80 on proposition 0 ('goal') in first 40 responses -> proceeds
        rows_ok = [dict(r, grades=[list(p) for p in r["grades"]]) for r in rows]
        for i in range(40):
            rows_ok[i]["grades"][0] = list(pairs_080[i])
        res_ok = ct.decide(rows_ok, expected_fixture_digest=FROZEN_DIGEST, bootstrap_b=1000, bootstrap_seed=7)
        self.assertEqual(res_ok["status"], "decided")

    def test_s2b_degenerate_kappa_and_prevalence_reason(self) -> None:
        all_ones = [(1, 1)] * 40
        k_deg = ct.cohens_kappa(all_ones)
        self.assertIsNone(k_deg["kappa"])
        self.assertTrue(k_deg["degenerate"])
        self.assertEqual(k_deg["po"], 1.0)

        one_zero = [(1, 1)] * 39 + [(1, 0)]
        k_prev = ct.cohens_kappa(one_zero)
        self.assertEqual(k_prev["kappa"], 0.0)
        self.assertFalse(k_prev["degenerate"])
        self.assertEqual(k_prev["reason"], "prevalence")

        # Full decide() verification for both cases
        rows = _build_trial_rows(
            {
                ("A", "390x844"): 2.6, ("A", "1365x768"): 2.6,
                ("B", "390x844"): 2.0, ("B", "1365x768"): 2.0,
                ("C", "390x844"): 2.0, ("C", "1365x768"): 2.0,
            },
            {"A": 4, "B": 4, "C": 4},
        )
        rows_deg = [dict(r, grades=[list(p) for p in r["grades"]]) for r in rows]
        for i in range(40):
            rows_deg[i]["grades"][0] = [1, 1]
        res_deg = ct.decide(rows_deg, expected_fixture_digest=FROZEN_DIGEST, bootstrap_b=1000, bootstrap_seed=3)
        self.assertEqual(res_deg["status"], "decided")
        self.assertIsNone(res_deg["kappa"]["goal"]["kappa"])
        self.assertTrue(res_deg["kappa"]["goal"]["degenerate"])

        rows_prev = [dict(r, grades=[list(p) for p in r["grades"]]) for r in rows]
        for i in range(40):
            rows_prev[i]["grades"][0] = [1, 1] if i < 39 else [1, 0]
        res_prev = ct.decide(rows_prev, expected_fixture_digest=FROZEN_DIGEST, bootstrap_b=1000, bootstrap_seed=3)
        self.assertEqual(res_prev["status"], "agreement-below-gate")
        self.assertEqual(res_prev["kappa"]["goal"]["kappa"], 0.0)
        self.assertEqual(res_prev["kappa"]["goal"]["reason"], "prevalence")

    def test_s3_rule_positive_and_s3b_ceiling_edge(self) -> None:
        means = {
            ("A", "390x844"): 2.6, ("A", "1365x768"): 2.6,
            ("B", "390x844"): 2.0, ("B", "1365x768"): 2.0,
            ("C", "390x844"): 2.0, ("C", "1365x768"): 2.0,
        }
        # 8/80 = 10% false recall (Clopper-Pearson upper ~18.8% <= 20%) -> adopt A
        rows_8 = _build_trial_rows(means, {"A": 8, "B": 4, "C": 4})
        res_8 = ct.decide(rows_8, expected_fixture_digest=FROZEN_DIGEST, bootstrap_b=2000, bootstrap_seed=11)
        self.assertEqual(res_8["status"], "decided")
        self.assertEqual(res_8["adoption"], "A")
        self.assertEqual(res_8["adoption_basis"], "qualified")
        self.assertAlmostEqual(res_8["estimates"]["A"]["false_recall"]["hi"], 0.1876, places=3)

        # 9/80 false recall (Clopper-Pearson upper ~20.3% > 20%) -> keep-B
        rows_9 = _build_trial_rows(means, {"A": 9, "B": 4, "C": 4})
        res_9 = ct.decide(rows_9, expected_fixture_digest=FROZEN_DIGEST, bootstrap_b=2000, bootstrap_seed=11)
        self.assertEqual(res_9["status"], "decided")
        self.assertEqual(res_9["adoption"], "keep-B")
        self.assertEqual(res_9["adoption_basis"], "inconclusive")
        self.assertGreater(res_9["estimates"]["A"]["false_recall"]["hi"], 0.20)
        self.assertIn(ct.FALSIFIER_A_FALSE_RECALL, res_9["falsifiers_hit"])

    def test_s4_rule_negatives(self) -> None:
        # 1) A=+0.6 with 30% false recall (24/80) -> keep-B
        rows_fr = _build_trial_rows(
            {
                ("A", "390x844"): 2.6, ("A", "1365x768"): 2.6,
                ("B", "390x844"): 2.0, ("B", "1365x768"): 2.0,
                ("C", "390x844"): 2.0, ("C", "1365x768"): 2.0,
            },
            {"A": 24, "B": 4, "C": 4},
        )
        res_fr = ct.decide(rows_fr, expected_fixture_digest=FROZEN_DIGEST, bootstrap_b=2000, bootstrap_seed=5)
        self.assertEqual(res_fr["adoption"], "keep-B")
        self.assertEqual(res_fr["adoption_basis"], "inconclusive")

        # 2) Pooled A win (+0.6) with one viewport at -0.4 (mobile 1.6 vs 2.0, desktop 3.6 vs 2.0) -> keep-B
        rows_vp = _build_trial_rows(
            {
                ("A", "390x844"): 1.6, ("A", "1365x768"): 3.6,
                ("B", "390x844"): 2.0, ("B", "1365x768"): 2.0,
                ("C", "390x844"): 2.0, ("C", "1365x768"): 2.0,
            },
            {"A": 4, "B": 4, "C": 4},
        )
        res_vp = ct.decide(rows_vp, expected_fixture_digest=FROZEN_DIGEST, bootstrap_b=2000, bootstrap_seed=5)
        self.assertGreater(res_vp["contrasts"]["A-B"]["pooled"]["lo"], 0.0)
        self.assertAlmostEqual(res_vp["contrasts"]["A-B"]["by_viewport"]["390x844"], -0.4, places=4)
        self.assertEqual(res_vp["adoption"], "keep-B")
        self.assertIn(ct.FALSIFIER_VIEWPORT_REGRESSION, res_vp["falsifiers_hit"])

        # 3) A and C both qualify with overlapping A - C interval -> lower false-recall arm wins (C)
        rows_tie = _build_trial_rows(
            {
                ("A", "390x844"): 2.7, ("A", "1365x768"): 2.7,
                ("B", "390x844"): 2.0, ("B", "1365x768"): 2.0,
                ("C", "390x844"): 2.65, ("C", "1365x768"): 2.65,
            },
            {"A": 7, "B": 4, "C": 2},
        )
        res_tie = ct.decide(rows_tie, expected_fixture_digest=FROZEN_DIGEST, bootstrap_b=2000, bootstrap_seed=5)
        ac_ci = res_tie["contrasts"]["A-C"]["pooled"]
        self.assertLessEqual(ac_ci["lo"], 0.0)
        self.assertGreaterEqual(ac_ci["hi"], 0.0)
        self.assertEqual(res_tie["adoption"], "C")
        self.assertEqual(res_tie["adoption_basis"], "qualified")

    def test_s5_null_for_empty_arm_or_block(self) -> None:
        # Remove all rows for arm C and for (A, 1365x768)
        rows = _build_trial_rows(
            {
                ("A", "390x844"): 2.6, ("A", "1365x768"): 2.6,
                ("B", "390x844"): 2.0, ("B", "1365x768"): 2.0,
                ("C", "390x844"): 2.0, ("C", "1365x768"): 2.0,
            },
            {"A": 2, "B": 2, "C": 2},
            n_per_cell=10,
        )
        partial = [
            r for r in rows
            if r["arm"] != "C" and not (r["arm"] == "A" and r["viewport"] == "1365x768")
        ]
        summary = ct.summarize_estimates(partial, bootstrap_b=500, bootstrap_seed=1)
        self.assertIsNone(summary["estimates"]["C"]["pooled"])
        self.assertIsNone(summary["estimates"]["C"]["by_viewport"]["390x844"])
        self.assertIsNone(summary["estimates"]["C"]["false_recall"])
        self.assertIsNone(summary["estimates"]["A"]["by_viewport"]["1365x768"])
        self.assertIsNone(summary["estimates"]["A"]["pooled"])
        self.assertIsNotNone(summary["estimates"]["A"]["by_viewport"]["390x844"])
        self.assertIsNone(summary["contrasts"]["A-B"]["pooled"])

        # And decide() reports insufficient-sample
        dec = ct.decide(partial, expected_fixture_digest=FROZEN_DIGEST, bootstrap_b=200)
        self.assertEqual(dec["status"], "insufficient-sample")
        self.assertEqual(dec["counts"]["1365x768"]["A"], 0)
        self.assertEqual(dec["counts"]["390x844"]["C"], 0)

    def test_s6_privacy_rejects_identity_fields(self) -> None:
        base = {
            "participant": "p-0001-anon",
            "arm": "A",
            "viewport": "390x844",
            "prior_use": "no",
            "fixture_digest": FROZEN_DIGEST,
            "answers": ["a", "b", "c", "d"],
            "valid": True,
            "exclusion_reason": None,
        }
        self.assertEqual(ct.validate_response(base)["arm"], "A")
        for forbidden in ("name", "full_name", "email", "phone", "ip", "user_agent", "participant_name"):
            bad = {**base, forbidden: "redacted"}
            with self.assertRaises(ValueError):
                ct.validate_response(bad)
        # Name-like participant string with space is also rejected
        with self.assertRaises(ValueError):
            ct.validate_response({**base, "participant": "Alex Example"})

    def test_s7_verdicts_keep_b_inconclusive_with_refuted_prediction(self) -> None:
        # Pooled A - B ~ +0.25 with SD ~ 1.0 per arm so 95% CI spans 0 (approx [-0.05, +0.55]),
        # 6/80 false recall, A > C on goal recall, neither viewport < -0.25 ->
        # keep-B / inconclusive, prediction_verdict == 'refuted',
        # falsifiers_hit == ['A - B pooled lower bound <= 0'].
        rows = _build_trial_rows(
            {
                ("A", "390x844"): 2.25, ("A", "1365x768"): 2.25,
                ("B", "390x844"): 2.0, ("B", "1365x768"): 2.0,
                ("C", "390x844"): 2.0, ("C", "1365x768"): 2.0,
            },
            {"A": 6, "B": 4, "C": 4},
            spread=0,
        )
        # Assign exact SD ~ 1.2 distributions with exact means 2.25 (A) and 2.0 (B)
        # per 40-row cell: A has 10x1, 10x2, 10x3, 10x3? Better: 10x1, 10x1, 10x3, 10x4 -> mean 2.25, SD 1.3
        # B has 10x0, 10x2, 10x2, 10x4 -> mean 2.0, SD 1.4
        a_dist = [1] * 10 + [2] * 10 + [2] * 10 + [4] * 10  # sum=90 -> mean 2.25, SD 1.09
        b_dist = [0] * 10 + [2] * 10 + [2] * 10 + [4] * 10  # sum=80 -> mean 2.00, SD 1.41
        for vp in VIEWPORTS:
            a_cell = [r for r in rows if r["arm"] == "A" and r["viewport"] == vp]
            b_cell = [r for r in rows if r["arm"] == "B" and r["viewport"] == vp]
            for r, score in zip(a_cell, a_dist):
                vec = _score_to_adjudicated(score, prefer_goal=True)
                r["adjudicated"] = vec
                r["grades"] = [[x, x] for x in vec]
            for r, score in zip(b_cell, b_dist):
                vec = _score_to_adjudicated(score, prefer_goal=True)
                r["adjudicated"] = vec
                r["grades"] = [[x, x] for x in vec]

        res = ct.decide(rows, expected_fixture_digest=FROZEN_DIGEST, bootstrap_b=4000, bootstrap_seed=19)
        self.assertEqual(res["status"], "decided")
        ab = res["contrasts"]["A-B"]["pooled"]
        self.assertLessEqual(ab["lo"], 0.0)
        self.assertGreater(ab["hi"], 0.4)
        self.assertEqual(res["adoption"], "keep-B")
        self.assertEqual(res["adoption_basis"], "inconclusive")
        self.assertEqual(res["prediction_verdict"], "refuted")
        self.assertEqual(res["falsifiers_hit"], [ct.FALSIFIER_A_B_LOWER])

    def test_supported_prediction_and_false_recall_kappa(self) -> None:
        # A beats B by +0.8, A > C on goal & delegated, C > A on output, false_recall A = 4/80
        rows = _build_trial_rows(
            {
                ("A", "390x844"): 2.8, ("A", "1365x768"): 2.8,
                ("B", "390x844"): 2.0, ("B", "1365x768"): 2.0,
                ("C", "390x844"): 2.0, ("C", "1365x768"): 2.0,
            },
            {"A": 4, "B": 4, "C": 4},
            arm_prefs={"A": (True, False), "B": (True, False), "C": (False, True)},
        )
        # Ensure C > A on output (index 3) while A > C on goal (0) and delegated (1)
        for r in rows:
            if r["arm"] == "A":
                r["adjudicated"] = [1, 1, 1, 0]
                r["grades"] = [[v, v] for v in r["adjudicated"]]
            elif r["arm"] == "C":
                r["adjudicated"] = [0, 0, 1, 1]
                r["grades"] = [[v, v] for v in r["adjudicated"]]
            r["false_recall_grades"] = [r["false_recall"], r["false_recall"]]

        res = ct.decide(rows, expected_fixture_digest=FROZEN_DIGEST, bootstrap_b=2000, bootstrap_seed=13)
        self.assertEqual(res["status"], "decided")
        self.assertEqual(res["adoption"], "A")
        self.assertEqual(res["prediction_verdict"], "supported")
        self.assertEqual(res["falsifiers_hit"], [])
        self.assertIn("false_recall", res["kappa"])

    def test_s8_unweighted_viewport_pooling(self) -> None:
        # Mobile (n=40): A mean 2.8, B mean 2.0 -> diff +0.8
        # Desktop (n=80): A mean 2.2, B mean 2.0 -> diff +0.2
        # Unweighted pooled diff must be +0.5 (not n-weighted +0.4)
        rows_mob = _build_trial_rows(
            {
                ("A", "390x844"): 2.8, ("A", "1365x768"): 2.2,
                ("B", "390x844"): 2.0, ("B", "1365x768"): 2.0,
                ("C", "390x844"): 2.0, ("C", "1365x768"): 2.0,
            },
            {"A": 2, "B": 2, "C": 2},
            n_per_cell=40,
            spread=0,
        )
        # Add 40 more desktop rows per arm at mean 2.2 (A) and 2.0 (B, C)
        extra_desk = [
            dict(r, participant=f"{r['participant']}-x2")
            for r in rows_mob
            if r["viewport"] == "1365x768"
        ]
        combined = rows_mob + extra_desk
        summary = ct.summarize_estimates(combined, bootstrap_b=1000, bootstrap_seed=2)
        self.assertAlmostEqual(summary["contrasts"]["A-B"]["by_viewport"]["390x844"], 0.8, places=6)
        self.assertAlmostEqual(summary["contrasts"]["A-B"]["by_viewport"]["1365x768"], 0.2, places=6)
        self.assertAlmostEqual(summary["contrasts"]["A-B"]["pooled"]["mean"], 0.5, places=6)

    def test_s9_fixture_mismatch_blocks_with_no_estimates(self) -> None:
        rows = _build_trial_rows(
            {
                ("A", "390x844"): 2.6, ("A", "1365x768"): 2.6,
                ("B", "390x844"): 2.0, ("B", "1365x768"): 2.0,
                ("C", "390x844"): 2.0, ("C", "1365x768"): 2.0,
            },
            {"A": 4, "B": 4, "C": 4},
        )
        rows[17]["fixture_digest"] = ALT_DIGEST
        res = ct.decide(rows, expected_fixture_digest=FROZEN_DIGEST, bootstrap_b=500)
        self.assertEqual(res["status"], "fixture-mismatch")
        self.assertEqual(res["expected"], FROZEN_DIGEST)
        self.assertIn(ALT_DIGEST, res["seen"])
        self.assertNotIn("estimates", res)

    def test_excluded_fixture_mismatch_differential_exclusion_ungraded_and_false_recall_gate(self) -> None:
        base_means = {
            ("A", "390x844"): 2.8, ("A", "1365x768"): 2.8,
            ("B", "390x844"): 2.0, ("B", "1365x768"): 2.0,
            ("C", "390x844"): 2.0, ("C", "1365x768"): 2.0,
        }
        # 1) Producer-excluded row with foreign fixture_digest still triggers fixture-mismatch.
        rows = _build_trial_rows(base_means, {"A": 4, "B": 4, "C": 4})
        rows.append(dict(rows[0], participant="p-excl-1", valid=False, exclusion_reason="fixture-digest", fixture_digest=ALT_DIGEST))
        self.assertEqual(ct.decide(rows, expected_fixture_digest=FROZEN_DIGEST, bootstrap_b=200)["status"], "fixture-mismatch")

        # 2) Differential exclusion across arms blocks decision with status='differential-exclusion'.
        rows_excl = _build_trial_rows(base_means, {"A": 4, "B": 4, "C": 4})
        for i in range(15):
            rows_excl.append(dict(rows_excl[0], participant=f"p-a-excl-{i}", arm="A", valid=False, exclusion_reason="exposure"))
        self.assertEqual(ct.decide(rows_excl, expected_fixture_digest=FROZEN_DIGEST, bootstrap_b=200)["status"], "differential-exclusion")

        # 3) Ungraded row or omitted false_recall_grades returns typed 'ungraded' status (never KeyError or silent pass).
        rows_ungraded = _build_trial_rows(base_means, {"A": 4, "B": 4, "C": 4})
        rows_ungraded[0]["adjudicated"] = None
        self.assertEqual(ct.decide(rows_ungraded, expected_fixture_digest=FROZEN_DIGEST, bootstrap_b=200)["status"], "ungraded")

        rows_no_fr_grades = _build_trial_rows(base_means, {"A": 4, "B": 4, "C": 4})
        rows_no_fr_grades[0].pop("false_recall_grades")
        self.assertEqual(ct.decide(rows_no_fr_grades, expected_fixture_digest=FROZEN_DIGEST, bootstrap_b=200)["status"], "ungraded")

        # 4) Failed expected_relationship clause with premise_ok=True yields 'refuted' (not 'inconclusive').
        rows_rel = _build_trial_rows(base_means, {"A": 4, "B": 4, "C": 4})
        for r in rows_rel:
            if r["arm"] == "A":
                r["adjudicated"] = [1, 0, 1, 1]
                r["grades"] = [[v, v] for v in r["adjudicated"]]
            elif r["arm"] == "C":
                r["adjudicated"] = [0, 1, 1, 0]
                r["grades"] = [[v, v] for v in r["adjudicated"]]
        res_rel = ct.decide(rows_rel, expected_fixture_digest=FROZEN_DIGEST, bootstrap_b=500, bootstrap_seed=7)
        self.assertEqual(res_rel["status"], "decided")
        self.assertEqual(res_rel["prediction_verdict"], "refuted")

        # 5) Invalid parameters raise ValueError.
        for bad_kwargs in ({"min_per_cell": 0}, {"kappa_window": 0}, {"bootstrap_b": 0}):
            with self.subTest(bad_kwargs=bad_kwargs), self.assertRaises(ValueError):
                ct.decide(rows_rel, expected_fixture_digest=FROZEN_DIGEST, **bad_kwargs)


if __name__ == "__main__":
    unittest.main()
