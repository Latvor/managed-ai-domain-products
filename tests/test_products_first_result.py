import copy
import json
import unittest
from pathlib import Path

from oulipoly_tenant import OULIPOLY

from products_first_result import (
    exercise_digest,
    first_result_report,
    first_result_smells,
)

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "landing-competence"
EXERCISE_BYTES = (EXAMPLES / "first-result-exercise.json").read_bytes()
EXERCISE = json.loads(EXERCISE_BYTES)
TRIAL = json.loads((EXAMPLES / "first-result-trial.json").read_text(encoding="utf-8"))


def codes(exercise, **options):
    return sorted({s.code for s in first_result_smells(exercise, **options)})


def edited(**changes):
    exercise = copy.deepcopy(EXERCISE)
    for path, value in changes.items():
        *parents, leaf = path.split("__")
        node = exercise
        for key in parents:
            node = node[key]
        if value is None:
            del node[leaf]
        else:
            node[leaf] = value
    return exercise


def repinned(exercise):
    data = json.dumps(exercise).encode("utf-8")
    return data, {**TRIAL, "exercise_sha256": exercise_digest(data)}


class ExerciseContractTest(unittest.TestCase):
    def test_example_exercise_passes(self):
        self.assertEqual(first_result_smells(EXERCISE), ())
        self.assertEqual(first_result_smells(EXERCISE, context=OULIPOLY), ())

    def test_the_input_is_the_buyers(self):
        self.assertEqual(codes(edited(input__controlled_by="seller")), ["exercise-input-not-buyer"])
        self.assertEqual(codes(edited(input__meaning=None)), ["exercise-part-missing"])

    def test_every_part_is_stated(self):
        for part in ("starting_conditions", "action", "expected_output", "changed_input_check"):
            with self.subTest(part=part):
                self.assertEqual(codes(edited(**{part: None})), ["exercise-part-missing"])
        self.assertEqual(codes(edited(action=["  "])), ["exercise-part-missing"])
        self.assertEqual(codes(edited(sample_label="")), ["exercise-sample-unlabelled"])

    def test_output_fields_vary_or_stay_invariant(self):
        self.assertEqual(codes(edited(expected_output__invariant=["format"])), ["exercise-output-unpartitioned"])
        self.assertEqual(codes(edited(expected_output__invariant=["format", "max_words", "headline"])), ["exercise-output-unpartitioned"])
        unowned = edited(expected_output__varies_with_input=[], expected_output__invariant=["headline", "item_count", "format", "max_words"])
        self.assertIn("exercise-output-unpartitioned", codes(unowned))

    def test_the_changed_input_check_moves_exactly_the_declared_varying_fields(self):
        self.assertEqual(codes(edited(changed_input_check__input=EXERCISE["input"]["sample"])), ["exercise-check-unchanged"])
        self.assertEqual(codes(edited(changed_input_check__changes=["headline"])), ["exercise-check-inconsistent"])
        self.assertEqual(codes(edited(changed_input_check__output__format="plain")), ["exercise-check-inconsistent"])
        self.assertEqual(codes(edited(changed_input_check__output=EXERCISE["expected_output"]["sample"])), ["exercise-check-inconsistent"])
        self.assertEqual(codes(edited(changed_input_check__output__extra=1)), ["exercise-check-inconsistent"])

    def test_the_exercise_is_portable(self):
        # A drive-rooted path, assembled from parts so a repository path scan finds real paths only.
        drive = "Q" + ":" + "\\" + "work"
        for line in (
            "Open http://localhost:3000/digests.", f"Run it from {drive}.", "Copy ~/notes.txt first.",
            "Use the staging box at 10.0.4.12.", "Open https://build.internal/digests.", "Open file:///tmp/notes.",
        ):
            with self.subTest(line=line):
                self.assertEqual(codes(edited(action=[line])), ["exercise-not-portable"])
        self.assertEqual(codes(edited(action=["Open https://digest.example/new."])), [])

    def test_tenant_internal_copy_is_refused_with_a_context(self):
        phrase = " ".join(OULIPOLY.internal_vocabulary[0])
        line = f"Ask for the {phrase} before you start."
        self.assertEqual(codes(edited(starting_conditions=[line])), [])
        self.assertEqual(codes(edited(starting_conditions=[line]), context=OULIPOLY), ["exercise-internal-copy"])

    def test_shape(self):
        self.assertEqual(codes({"format": "other"}), ["exercise-invalid"])
        with self.assertRaises(TypeError):
            first_result_smells([])


class ReproductionTrialTest(unittest.TestCase):
    def test_new_readers_reproduce_and_identify_the_difference(self):
        report = first_result_report(EXERCISE_BYTES, TRIAL)
        self.assertEqual(report.smells, ())
        self.assertEqual([a.reader for a in report.owned], ["new-01", "new-02", "new-03"])
        self.assertEqual((report.reproduced_share, report.identified_share), (1.0, 1.0))

    def test_a_reader_who_misnames_the_difference_is_counted(self):
        trial = copy.deepcopy(TRIAL)
        trial["attempts"][2]["named_differences"] = ["headline", "item_count"]
        report = first_result_report(EXERCISE_BYTES, trial)
        self.assertEqual([s.code for s in report.smells], ["difference-not-identified"])
        self.assertAlmostEqual(report.identified_share, 2 / 3)
        self.assertEqual([s.code for s in first_result_report(EXERCISE_BYTES, trial, min_share=0.6).smells], [])

    def test_a_result_that_moves_an_invariant_or_ignores_the_input_is_not_reproduced(self):
        trial = copy.deepcopy(TRIAL)
        trial["attempts"][0]["output"]["format"] = "plain"
        trial["attempts"][1]["output"] = copy.deepcopy(EXERCISE["expected_output"]["sample"])
        trial["attempts"][1]["named_differences"] = []
        report = first_result_report(EXERCISE_BYTES, trial)
        self.assertEqual([a.reproduced for a in report.attempts], [False, False, True])
        self.assertIn("exercise-not-reproduced", {s.code for s in report.smells})

    def test_only_new_readers_with_their_own_input_count(self):
        trial = copy.deepcopy(TRIAL)
        trial["attempts"][0]["new_reader"] = False
        trial["attempts"][1]["input"] = EXERCISE["input"]["sample"]
        trial["attempts"][1]["output"] = copy.deepcopy(EXERCISE["expected_output"]["sample"])
        trial["attempts"][1]["named_differences"] = []
        trial["attempts"].append(copy.deepcopy(trial["attempts"][2]))
        report = first_result_report(EXERCISE_BYTES, trial)
        self.assertEqual(sorted(s.code for s in report.smells), ["attempt-not-owned", "reader-not-new", "reader-not-new"])
        self.assertEqual([a.reader for a in report.owned], ["new-03"])
        trial["attempts"] = trial["attempts"][1:2]
        self.assertIn("exercise-not-reproduced", {s.code for s in first_result_report(EXERCISE_BYTES, trial).smells})

    def test_the_trial_runs_the_pinned_passing_exercise(self):
        self.assertEqual([s.code for s in first_result_report(EXERCISE_BYTES + b" ", TRIAL).smells], ["trial-exercise-mismatch"])
        data, trial = repinned(edited(input__controlled_by="seller"))
        self.assertEqual([s.code for s in first_result_report(data, trial).smells], ["exercise-input-not-buyer", "trial-invalid"])
        self.assertEqual([s.code for s in first_result_report(EXERCISE_BYTES, {"format": "x"}).smells], ["trial-invalid"])
        trial = copy.deepcopy(TRIAL)
        trial["attempts"][0]["ms"] = "fast"
        self.assertIn("trial-invalid", {s.code for s in first_result_report(EXERCISE_BYTES, trial).smells})


if __name__ == "__main__":
    unittest.main()
