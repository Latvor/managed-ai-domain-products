"""Unit and compatibility tests for extracted pure statistical helpers."""

from __future__ import annotations

import unittest

import products_copy_trial as pct
import stats


class ProductsStatsTests(unittest.TestCase):
    def test_reexports_are_identical_objects(self) -> None:
        self.assertIs(pct.cohens_kappa, stats.cohens_kappa)
        self.assertIs(pct.clopper_pearson_interval, stats.clopper_pearson_interval)
        self.assertIs(pct._percentile, stats.percentile)
        self.assertIs(pct._cell_bootstrap_means, stats.cell_bootstrap_means)
        self.assertIs(pct._kappa_row_passes, stats.kappa_row_passes)

    def test_cohens_kappa_empty_degenerate_prevalence_and_normal(self) -> None:
        empty = stats.cohens_kappa([])
        self.assertEqual(empty, {"kappa": None, "po": None, "prevalence": None, "degenerate": True})
        self.assertFalse(stats.kappa_row_passes(empty))

        all_one = stats.cohens_kappa([(1, 1)] * 10)
        self.assertTrue(all_one["degenerate"])
        self.assertEqual(all_one["po"], 1.0)
        self.assertTrue(stats.kappa_row_passes(all_one))

        high_prev = stats.cohens_kappa([(1, 1)] * 38 + [(1, 0), (0, 1)])
        self.assertEqual(high_prev.get("reason"), "prevalence")

        balanced = stats.cohens_kappa([(1, 1)] * 18 + [(0, 0)] * 18 + [(1, 0), (0, 1)])
        self.assertFalse(balanced["degenerate"])
        self.assertGreater(balanced["kappa"], 0.85)
        self.assertTrue(stats.kappa_row_passes(balanced))

    def test_clopper_pearson_bounds_and_validation(self) -> None:
        self.assertIsNone(stats.clopper_pearson_interval(0, 0))
        zero = stats.clopper_pearson_interval(0, 20)
        assert zero is not None
        self.assertEqual(zero["lo"], 0.0)
        self.assertAlmostEqual(zero["hi"], 0.168433, places=5)

        full = stats.clopper_pearson_interval(20, 20)
        assert full is not None
        self.assertAlmostEqual(full["lo"], 0.831567, places=5)
        self.assertEqual(full["hi"], 1.0)

        mid = stats.clopper_pearson_interval(10, 20)
        assert mid is not None
        self.assertLess(mid["lo"], 0.5)
        self.assertGreater(mid["hi"], 0.5)
        self.assertAlmostEqual(mid["lo"] + mid["hi"], 1.0, places=6)

        with self.assertRaises(ValueError):
            stats.clopper_pearson_interval(5, 4)
        with self.assertRaises(ValueError):
            stats.clopper_pearson_interval(True, 4)  # type: ignore[arg-type]

    def test_percentile_and_seeded_bootstrap_determinism(self) -> None:
        self.assertEqual(stats.percentile([7.5], 50.0), 7.5)
        self.assertAlmostEqual(stats.percentile([1.0, 2.0, 3.0, 4.0], 50.0), 2.5)
        self.assertAlmostEqual(stats.percentile([0.0, 10.0], 25.0), 2.5)
        with self.assertRaises(ValueError):
            stats.percentile([], 50.0)

        a = stats.cell_bootstrap_means([0, 1, 2, 3, 4], 64, "seed-x|A|390x844")
        b = stats.cell_bootstrap_means([0, 1, 2, 3, 4], 64, "seed-x|A|390x844")
        c = stats.cell_bootstrap_means([0, 1, 2, 3, 4], 64, "seed-y|A|390x844")
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)
        with self.assertRaises(ValueError):
            stats.cell_bootstrap_means([], 8, "empty")


if __name__ == "__main__":
    unittest.main()
