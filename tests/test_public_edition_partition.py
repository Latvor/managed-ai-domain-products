"""The public edition record must match the sources, so no module or test depends on a private
sibling without it being recorded, and none can drop out of the public run unseen."""

import json
import unittest
from pathlib import Path

import public_edition

ROOT = Path(__file__).resolve().parents[1]


class PublicEditionPartition(unittest.TestCase):
    def test_record_matches_sources(self):
        self.assertIsNone(public_edition.drift())

    def test_every_test_module_is_accounted_for(self):
        record = json.loads((ROOT / "public-edition.json").read_text(encoding="utf-8"))
        on_disk = sorted(
            path.relative_to(ROOT).as_posix()
            for folder in public_edition.TEST_ROOTS
            for path in (ROOT / folder).glob("test_*.py")
        )
        self.assertEqual(sorted(record["test_modules"]), on_disk)

    def test_summary_counts_agree_with_the_rows(self):
        record = json.loads((ROOT / "public-edition.json").read_text(encoding="utf-8"))
        summary = record["summary"]
        rows = record["test_modules"]
        self.assertEqual(summary["test_modules"], len(rows))
        self.assertEqual(summary["test_modules_without_siblings"], sum(1 for row in rows.values() if not row["needs"]))
        self.assertEqual(summary["declared_tests"], sum(row["declared_tests"] for row in rows.values()))

    def test_siblings_named_are_the_ones_requirements_lists(self):
        text = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        for module in public_edition.SIBLINGS:
            self.assertIn(module, text)

    def test_license_record_matches_license_file(self):
        record = json.loads((ROOT / "public-edition.json").read_text(encoding="utf-8"))
        self.assertEqual(record["license"], "MIT")
        self.assertTrue((ROOT / "LICENSE").read_text(encoding="utf-8").startswith("MIT License"))
        self.assertIn("Oulipoly LLC", (ROOT / "LICENSE").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
