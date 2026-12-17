"""Acceptance tests for products_copy_trial_session (F1-F6) and examples/copy-trial-session.html."""

from __future__ import annotations

import hashlib
from pathlib import Path
import unittest

from synthetic_fixture_data import SCRUB_SAMPLE_EMAIL, SCRUB_SAMPLE_EMAIL_TWO
import products_copy_trial as ct
import products_copy_trial_session as cts

ROOT = Path(__file__).resolve().parents[1]
FROZEN_DIGEST = hashlib.sha256(b"frozen-hero-copy-fixture-v1").hexdigest()
WRONG_DIGEST = hashlib.sha256(b"mismatched-fixture").hexdigest()


class CopyTrialSessionTests(unittest.TestCase):
    def test_f1_prealloc_small_window_leaves_stratum_index_unchanged(self) -> None:
        harness = cts.SessionHarness("seed-f1", FROZEN_DIGEST)
        self.assertEqual(harness.next_index("1365x768", "yes"), 0)

        passed, session, reason = harness.screen_and_allocate(
            viewport="1365x768",
            inner_width=1280,
            inner_height=700,
            consent=True,
            prior_use="yes",
        )
        self.assertFalse(passed)
        self.assertIsNone(session)
        self.assertEqual(reason, "viewport-too-small")
        self.assertEqual(harness.next_index("1365x768", "yes"), 0)

        # Next eligible arrival still gets index 0
        passed2, session2, reason2 = harness.screen_and_allocate(
            viewport="1365x768",
            inner_width=1365,
            inner_height=768,
            consent=True,
            prior_use="yes",
        )
        self.assertTrue(passed2)
        self.assertIsNotNone(session2)
        self.assertIsNone(reason2)
        self.assertEqual(session2.allocation_index, 0)
        self.assertEqual(harness.next_index("1365x768", "yes"), 1)

    def test_f2_exposure_stall_excludes_row_from_grading(self) -> None:
        harness = cts.SessionHarness("seed-f2", FROZEN_DIGEST)
        passed, session, _ = harness.screen_and_allocate(
            viewport="1365x768",
            inner_width=1440,
            inner_height=900,
            consent=True,
            prior_use="no",
        )
        self.assertTrue(passed)
        assert session is not None
        session.mark_fixture_decoded(FROZEN_DIGEST)
        # Simulated 120 ms main-thread stall -> exposure_ms = 5120 > 5050
        session.start_exposure(1000.0, 6120.0, visibility_ok=True, dpr=2.0)
        session.submit_probes(["runs goals", "agents", "one repo", "a patch"])
        session.submit_reveal(["runs goals", "agents", "one repo", "a patch"])
        row = harness.store(session)

        self.assertFalse(row["valid"])
        self.assertEqual(row["exclusion_reason"], "exposure")
        self.assertGreater(row["exposure_ms"], 5050.0)
        self.assertEqual(harness.grading_queue(), [])
        # Allocation index is never reused for excluded participant
        self.assertEqual(harness.next_index("1365x768", "no"), 1)

    def test_f3_no_redisplay_on_back_reload_and_keys(self) -> None:
        harness = cts.SessionHarness("seed-f3", FROZEN_DIGEST)
        _, session, _ = harness.screen_and_allocate(
            viewport="390x844",
            inner_width=390,
            inner_height=844,
            consent=True,
            prior_use="yes",
        )
        assert session is not None
        session.mark_fixture_decoded(FROZEN_DIGEST)
        session.start_exposure(500.0, 5500.0, visibility_ok=True, dpr=3.0)
        self.assertFalse(session.can_paint_stimulus())
        self.assertFalse(session.stimulus_painted)

        # Back and keydown leave stimulus unpainted and preserve valid=True
        nav_back = session.handle_navigation("back")
        nav_key = session.handle_navigation("keydown")
        self.assertFalse(nav_back["stimulus_painted"])
        self.assertFalse(nav_key["stimulus_painted"])
        self.assertTrue(session.valid)

        # Attempting to re-enter expose fails closed
        with self.assertRaises(ValueError):
            session.start_exposure(6000.0, 11000.0, visibility_ok=True)

        # Reload after expose marks row invalid with reason 'reload' and keeps stimulus unpainted
        nav_reload = session.handle_navigation("reload")
        self.assertFalse(nav_reload["stimulus_painted"])
        self.assertFalse(nav_reload["valid"])
        self.assertEqual(nav_reload["exclusion_reason"], "reload")

        session.submit_probes(["a", "b", "c", "d"])
        row = harness.store(session)
        self.assertFalse(row["valid"])
        self.assertEqual(row["exclusion_reason"], "reload")

    def test_f4_scrub_removes_emails_and_phones_before_storage(self) -> None:
        sample_email = SCRUB_SAMPLE_EMAIL
        raw = f"reach me at {sample_email} or +1 555 0100"
        self.assertEqual(cts.scrub_pii(raw), "reach me at [removed] or [removed]")
        # Plain numbers in normal recall answers are preserved
        normal = "It ran 5 checks across 40 files."
        self.assertEqual(cts.scrub_pii(normal), normal)

        harness = cts.SessionHarness("seed-f4", FROZEN_DIGEST)
        _, session, _ = harness.screen_and_allocate(
            viewport="390x844",
            inner_width=412,
            inner_height=915,
            consent=True,
            prior_use="no",
        )
        assert session is not None
        session.mark_fixture_decoded(FROZEN_DIGEST)
        session.start_exposure(0.0, 5000.0, visibility_ok=True, dpr=2.0)
        session.submit_probes([raw, "contact (555) 123-4567", "normal text", f"email {SCRUB_SAMPLE_EMAIL_TWO}"])
        session.submit_reveal(["clean", "clean", "clean", "call 555-0199"])
        row = harness.store(session)

        self.assertEqual(row["answers"][0], "reach me at [removed] or [removed]")
        self.assertEqual(row["answers"][1], "contact [removed]")
        self.assertEqual(row["answers"][2], "normal text")
        self.assertEqual(row["answers"][3], "email [removed]")
        self.assertEqual(row["post_reveal_answers"][3], "call [removed]")

    def test_f5_exclusion_balance_flags_differential_exclusion(self) -> None:
        # 20 rows per arm: A has 4 excluded (20%), B has 1 excluded (5%), C has 1 excluded (5%) -> gap 15% > 5%
        rows = []
        idx = 0
        for arm, excl_n in (("A", 4), ("B", 1), ("C", 1)):
            for i in range(20):
                idx += 1
                is_valid = i >= excl_n
                rows.append({
                    "participant": f"p-{idx:04d}-anon",
                    "arm": arm,
                    "viewport": "1365x768",
                    "prior_use": "no",
                    "fixture_digest": FROZEN_DIGEST,
                    "exposure_ms": 5000.0 if is_valid else 5200.0,
                    "visibility_ok": True,
                    "dpr": 1.0,
                    "answers": ["a", "b", "c", "d"],
                    "valid": is_valid,
                    "exclusion_reason": None if is_valid else "exposure",
                })
        rep = cts.exclusion_report(rows)
        self.assertAlmostEqual(rep["by_arm"]["A"]["exclusion_rate"], 0.20, places=6)
        self.assertAlmostEqual(rep["by_arm"]["B"]["exclusion_rate"], 0.05, places=6)
        self.assertAlmostEqual(rep["max_gap"], 0.15, places=6)
        self.assertEqual(rep["flags"], [cts.DIFFERENTIAL_EXCLUSION_FLAG])

        # Balanced exclusions (1/20 = 5% each) -> no flag
        balanced = [
            dict(r, valid=(i % 20 != 0), exclusion_reason=(None if i % 20 != 0 else "hidden-tab"))
            for i, r in enumerate(rows)
        ]
        rep_ok = cts.exclusion_report(balanced)
        self.assertEqual(rep_ok["flags"], [])

    def test_f6_stored_rows_validate_against_copy_trial_schema(self) -> None:
        harness = cts.SessionHarness("seed-f6", FROZEN_DIGEST)
        _, session, _ = harness.screen_and_allocate(
            viewport="1365x768",
            inner_width=1365,
            inner_height=768,
            consent=True,
            prior_use="yes",
        )
        assert session is not None
        session.mark_fixture_decoded(FROZEN_DIGEST)
        session.start_exposure(10.0, 5010.0, visibility_ok=True, dpr=1.0)
        session.submit_probes(["g", "w", "s", "o"])
        session.submit_reveal(["g2", "w2", "s2", "o2"])
        row = harness.store(session)

        # Must pass products_copy_trial.validate_response (S6-privacy) with zero identity fields
        validated = ct.validate_response(row)
        self.assertEqual(validated["participant"], row["participant"])
        self.assertEqual(set(validated.keys()) - ct.ALLOWED_RESPONSE_FIELDS, set())
        self.assertTrue(validated["valid"])
        self.assertEqual(len(harness.grading_queue()), 1)

        # Fixture digest mismatch excludes row with 'fixture-digest'
        _, s_bad, _ = harness.screen_and_allocate(
            viewport="1365x768",
            inner_width=1365,
            inner_height=768,
            consent=True,
            prior_use="yes",
        )
        assert s_bad is not None
        s_bad.mark_fixture_decoded(WRONG_DIGEST)
        s_bad.start_exposure(0.0, 5000.0, visibility_ok=True)
        s_bad.submit_probes(["a", "b", "c", "d"])
        bad_row = harness.store(s_bad)
        self.assertFalse(bad_row["valid"])
        self.assertEqual(bad_row["exclusion_reason"], "fixture-digest")

    def test_example_html_harness_present_and_carries_contract_elements(self) -> None:
        html_path = ROOT / "examples" / "copy-trial-session.html"
        self.assertTrue(html_path.is_file())
        html = html_path.read_text(encoding="utf-8")
        for needle in (
            "The page will appear for five seconds. Then we will ask four questions.",
            "Have you used an automation or agent tool in the last 30 days?",
            "What does this product do with a goal?",
            "Who or what does the work?",
            "How much did it cover?",
            "Name one concrete output.",
            "visibilitychange",
            "requestAnimationFrame",
            "[removed]",
            "390x844",
            "1365x768",
        ):
            self.assertIn(needle, html)

    def test_store_refuses_unfinished_or_duplicate_sessions_and_strict_prior_use_and_html_lock(self) -> None:
        harness = cts.SessionHarness("seed-dedupe", FROZEN_DIGEST)
        _, s, _ = harness.screen_and_allocate(
            viewport="1365x768", inner_width=1365, inner_height=768, consent=True, prior_use="no",
        )
        assert s is not None
        with self.assertRaises(ValueError):
            harness.store(s)  # unfinished valid session at step='ready'
        s.mark_fixture_decoded(FROZEN_DIGEST)
        s.start_exposure(0.0, 5000.0, visibility_ok=True)
        s.submit_probes(["a", "b", "c", "d"])
        s.submit_reveal(["e", "f", "g", "h"])
        harness.store(s)
        with self.assertRaises(ValueError):
            harness.store(s)  # duplicate retry

        for bad_prior in ("Yes", 1, "true"):
            with self.subTest(bad_prior=bad_prior), self.assertRaises(ValueError):
                harness.screen_and_allocate(
                    viewport="1365x768", inner_width=1365, inner_height=768, consent=True, prior_use=bad_prior,
                )

        html = (ROOT / "examples" / "copy-trial-session.html").read_text(encoding="utf-8")
        self.assertIn("JSON.stringify", html)
        self.assertIn("sessionStorage.removeItem(SESSION_KEY)", html)
        self.assertIn("if (allocating", html)


if __name__ == "__main__":
    unittest.main()
