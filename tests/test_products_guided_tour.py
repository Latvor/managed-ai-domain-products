import copy
import unittest

from product_capture_fixture import World, digest, encode, load

from products_capture_fidelity import read_manifest
from products_guided_tour import (
    GuidedTourError,
    read_tour,
    tour_session_smells,
    tour_smells,
)

MANIFEST = read_manifest(World().encoded()[0])


def tour_codes(tour, **options):
    return {s.code for s in tour_smells(encode(tour), MANIFEST, **options)}


def session_for(tour=None):
    session = load("tour-session.json")
    session["tour_sha256"] = digest(encode(tour or load("guided-tour.json")))
    return session


def run(session=None, *, tour=None, observation=None, **options):
    """Session smells with an honest browser observation unless one is given (None removes it)."""
    tour = tour or load("guided-tour.json")
    session = session or session_for(tour)
    data = encode(session)
    honest = {"format": "tour-session-observation/1", "capture_sha256": digest(data), "method": "browser",
              "run": session.get("run"), "yielded": True, "resumed": True}
    observed = {} if observation is None else observation
    oracle = {} if observation is False else {digest(data): {**honest, **observed}}
    return tour_session_smells([data], encode(tour), MANIFEST, oracle.get, **options)


def session_codes(session=None, **options):
    return {s.code for s in run(session, **options)}


def events(session, *changes):
    """Apply (index, field updates) to the session's events; an index past the end appends."""
    for index, update in changes:
        if update is None:
            session["events"].pop(index)
        elif index >= len(session["events"]):
            session["events"].append(update)
        else:
            session["events"][index].update(update)
    return session


class TourTreeTest(unittest.TestCase):
    def test_the_example_tour_is_binary_and_reaches_every_target_quickly(self):
        self.assertEqual(tour_smells(encode(load("guided-tour.json")), MANIFEST), ())
        tour = read_tour(encode(load("guided-tour.json")))
        self.assertEqual((tour.root, tour.start_view, tour.targets), ("start", "information-graph", ("task-graph", "hotspots", "wins")))
        self.assertEqual(tour.nodes["start"].choices[0].transition, "info-to-task")

    def test_every_node_offers_exactly_two_choices(self):
        tour = load("guided-tour.json")
        tour["nodes"]["work"]["choices"].append({"label": "Something else", "view": "task-graph"})
        self.assertEqual(tour_codes(tour), {"choice-not-binary"})
        tour["nodes"]["work"]["choices"] = tour["nodes"]["work"]["choices"][:1]
        self.assertEqual(tour_codes(tour), {"choice-not-binary"})

    def test_targets_are_reached_within_three_choices(self):
        tour = load("guided-tour.json")
        stay = {"label": "Stay", "view": "task-graph"}
        tour["nodes"]["work"]["choices"][0] = {"label": "Go on", "next": "deeper"}
        tour["nodes"]["deeper"] = {"prompt": "Further?", "choices": [{"label": "Go on", "next": "deepest"}, stay]}
        tour["nodes"]["deepest"] = {"prompt": "Last one", "choices": [
            {"label": "What shipped", "view": "wins", "transition": "task-to-wins"}, stay]}
        found = tour_smells(encode(tour), MANIFEST)
        self.assertEqual({s.code for s in found}, {"target-too-deep"})
        self.assertIn("'wins' takes 4 choices", found[0].detail)
        self.assertEqual(tour_codes(tour, max_choices=4), set())

    def test_the_tree_leads_somewhere_without_loops(self):
        cases = {
            "unreachable target": (lambda t: t["targets"].append("architecture"), "target-unreachable"),
            "orphan node": (lambda t: t["nodes"].update(lost={"prompt": "?", "choices": [
                {"label": "a", "view": "task-graph"}, {"label": "b", "view": "task-graph"}]}), "tour-orphan"),
            "dangling next": (lambda t: t["nodes"]["work"]["choices"][1].update(next="nowhere"), "tour-dangling"),
            "dead end": (lambda t: t["nodes"]["work"]["choices"][1].pop("view"), "choice-dead-end"),
            "cycle": (lambda t: t["nodes"]["work"]["choices"][1].update(next="start"), "tour-cycle"),
        }
        for name, (change, code) in cases.items():
            tour = load("guided-tour.json")
            change(tour)
            with self.subTest(name):
                self.assertIn(code, tour_codes(tour))

    def test_view_changes_play_captured_transitions(self):
        cases = {
            "uncaptured": ({"transition": "fade-to-wins"}, "transition-uncaptured"),
            "missing": ({"transition": None}, "transition-missing"),
            "from the wrong view": ({"transition": "info-to-task"}, "transition-mismatched"),
        }
        for name, (update, code) in cases.items():
            tour = load("guided-tour.json")
            choice = tour["nodes"]["work"]["choices"][0]
            choice.update(update)
            if choice["transition"] is None:
                choice.pop("transition")
            with self.subTest(name):
                self.assertEqual(tour_codes(tour), {code})

    def test_malformed_tours_fail_closed(self):
        for name, tour in {
            "no root": {**load("guided-tour.json"), "root": "missing"},
            "no targets": {**load("guided-tour.json"), "targets": []},
            "no prompt": {**load("guided-tour.json"), "nodes": {"start": {"choices": []}}},
        }.items():
            with self.subTest(name):
                self.assertEqual(tour_codes(tour), {"tour-malformed"})
                with self.assertRaises(GuidedTourError):
                    read_tour(encode(tour))


class InterruptTest(unittest.TestCase):
    def test_the_example_session_yields_and_resumes_where_it_paused(self):
        self.assertEqual(run(), ())

    def test_a_tour_that_keeps_going_over_the_visitor_does_not_yield(self):
        session = events(session_for(), (4, {"t_ms": 1200}))
        self.assertEqual(session_codes(session), {"tour-not-yielding"})
        self.assertEqual(session_codes(session, yield_ms=500), set())

    def test_a_running_transition_eases_to_a_stop_when_the_visitor_acts(self):
        session = events(session_for(), (2, {"end_ms": 1500}))
        self.assertEqual(session_codes(session), {"transition-not-interruptible"})

    def test_resuming_somewhere_else_loses_the_position(self):
        session = events(session_for(), (5, {"node": "start"}))
        self.assertIn("tour-position-lost", session_codes(session))
        session = events(session_for(), (4, {"node": "start"}))
        self.assertIn("tour-position-lost", session_codes(session))

    def test_a_paused_tour_neither_chooses_nor_animates(self):
        session = events(session_for(), (5, {"t_ms": 2700}))
        self.assertEqual(session_codes(session), {"tour-fights-user"})

    def test_the_session_must_exercise_an_interrupt_and_a_resume(self):
        session = events(session_for(), (3, None), (3, None), (3, None))
        self.assertEqual(session_codes(session), {"interrupt-unexercised"})
        session = events(session_for(), (5, None), (5, None), (5, None), (5, None))
        self.assertEqual(session_codes(session), {"resume-unexercised"})

    def test_the_session_follows_the_tree_and_its_captured_transitions(self):
        self.assertIn("session-off-tree", session_codes(events(session_for(), (1, {"choice": 5}))))
        self.assertIn("session-off-tree", session_codes(events(session_for(), (0, {"node": "work"}))))
        self.assertIn("session-off-tree", session_codes(events(session_for(), (2, {"animation": "info-to-hotspots"}))))
        self.assertIn("transition-uncaptured", session_codes(events(session_for(), (2, {"animation": "invented-swoosh"}))))
        self.assertEqual(session_codes(events(session_for(), (7, None))), {"transition-missing"})

    def test_session_documents_are_read_strictly(self):
        broken = events(session_for(), (2, {"end_ms": 10}))
        self.assertEqual(session_codes(broken), {"session-malformed"})
        broken = events(session_for(), (3, {"input": "telepathy"}))
        self.assertEqual(session_codes(broken), {"session-malformed"})


class OverlayTest(unittest.TestCase):
    def test_the_overlay_does_not_cover_primary_landmarks(self):
        for landmark in ("core", "apex", "ingest-hotspot", "search-win"):
            session = session_for()
            box = next(lm["box"] for lm in session["landmarks"] if lm["id"] == landmark)
            session["overlay"]["intent_bar"] = [box[0] + 10, box[1] + 10, 80, 30]
            with self.subTest(landmark):
                found = run(session)
                self.assertEqual({s.code for s in found}, {"overlay-occludes-landmark"})
                self.assertIn(repr(landmark), found[0].detail)

    def test_occlusion_tolerance_and_landmark_kinds_are_the_callers(self):
        session = session_for()
        session["overlay"]["tour"] = [540, 320, 40, 40]
        self.assertEqual(session_codes(session), {"overlay-occludes-landmark"})
        self.assertEqual(session_codes(session, max_occlusion=0.1), set())
        self.assertEqual(session_codes(session, landmark_kinds=frozenset({"goal"})), set())

    def test_the_overlay_carries_the_tour_and_the_intent_bar_in_view(self):
        session = session_for()
        del session["overlay"]["intent_bar"]
        self.assertEqual(session_codes(session), {"intent-bar-missing"})
        session = session_for()
        session["overlay"]["tour"] = [1100, 600, 260, 110]
        self.assertEqual(session_codes(session), {"overlay-offscreen"})
        session = session_for()
        session["landmarks"] = []
        self.assertEqual(session_codes(session), {"landmarks-unmeasured"})


class AttestationTest(unittest.TestCase):
    def test_the_oracle_must_have_watched_the_same_bytes_in_a_browser(self):
        self.assertEqual(session_codes(observation=False), {"session-unattested"})
        self.assertEqual(session_codes(observation={"method": "fixture"}), {"premarked-only-proof"})
        self.assertEqual(session_codes(observation={"yielded": False}), {"oracle-disagrees"})
        self.assertEqual(session_codes(observation={"run": "another-run"}), {"oracle-disagrees"})

    def test_a_session_of_another_tour_or_no_session_fails(self):
        session = session_for()
        session["tour_sha256"] = "0" * 64
        self.assertEqual(session_codes(session), {"session-other-tour"})
        empty = tour_session_smells([], encode(load("guided-tour.json")), MANIFEST, {}.get)
        self.assertEqual({s.code for s in empty}, {"session-missing"})

    def test_session_limits_are_checked(self):
        with self.assertRaises(ValueError):
            run(max_occlusion=1.0)
        with self.assertRaises(ValueError):
            run(yield_ms=-1)

    def test_the_example_files_agree(self):
        tour = load("guided-tour.json")
        self.assertEqual(load("tour-session.json")["tour_sha256"], digest(encode(tour)))
        observed = load("tour-session-observations.json")[0]
        self.assertEqual(observed["capture_sha256"], digest(encode(load("tour-session.json"))))
        self.assertEqual(copy.deepcopy(load("tour-session.json")), session_for())

    def test_replay_checks_owed_transitions_views_interrupt_timing_and_box_area(self):
        # 1) Dropping the first choice's transition before the second choice must emit transition-missing.
        skipped_first = session_for()
        skipped_first["events"] = [
            e for e in skipped_first["events"] if not (e["type"] == "transition" and e["animation"] == "info-to-task")
        ]
        self.assertIn("transition-missing", session_codes(skipped_first))

        # 2) State reporting wrong view must emit session-off-tree.
        bad_view = session_for()
        bad_view["events"][0]["view"] = "hotspots"
        self.assertIn("session-off-tree", session_codes(bad_view))

        # 3) Canvas input after tour finished must not satisfy interrupt requirement.
        late_interrupt = session_for()
        late_interrupt["events"] = [e for e in late_interrupt["events"] if e["type"] != "canvas-input"]
        late_interrupt["events"].append({"t_ms": 3400, "type": "canvas-input", "input": "pointer", "target": "core"})
        self.assertIn("interrupt-unexercised", session_codes(late_interrupt))

        # 4) Zero-area landmark or overlay box must be rejected as session-malformed.
        zero_lm = session_for()
        zero_lm["landmarks"][0]["box"] = [10, 10, 0, 0]
        self.assertIn("session-malformed", session_codes(zero_lm))

        # 5) Non-finite box value must be rejected as session-malformed.
        nan_bytes = encode(session_for()).replace(b"260", b"NaN", 1)
        nan_smells = tour_session_smells([nan_bytes], encode(load("guided-tour.json")), MANIFEST, {}.get)
        self.assertEqual({s.code for s in nan_smells}, {"session-malformed"})

        # 6) Choice naming a transition without a view gets a static smell.
        bad_tour = load("guided-tour.json")
        bad_tour["nodes"]["start"]["choices"][1]["transition"] = "info-to-task"
        bad_tour["nodes"]["start"]["choices"][1].pop("view", None)
        self.assertIn("transition-mismatched", {s.code for s in tour_smells(encode(bad_tour), MANIFEST)})


if __name__ == "__main__":
    unittest.main()
