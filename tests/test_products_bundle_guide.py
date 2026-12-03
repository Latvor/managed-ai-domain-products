import copy
import json
import unittest

from capture_bundle_fixture import bundle_document, context, digest, encode, load, raw, read
from delivery_win_fixture import attest, delivered, forecast, proof_context

from products_bundle_guide import GuideError, guide_session_smells, guide_smells, guide_tour, read_guide
from products_capture_bundle import GUIDE_FILE, WORLD_FILE, text_digest

GUIDE = raw("landing", GUIDE_FILE)
WORLD = load("landing", WORLD_FILE)


def guide_codes(change=None, *, bundle_change=None, world=WORLD, records=None, **options):
    guide = json.loads(GUIDE)
    if change is not None:
        change(guide)
    document = bundle_document()
    proof = proof_context()
    document["pulses"] = [delivered(), forecast()]
    for pulse in document["pulses"]:
        attest(pulse, proof)
    if bundle_change is not None:
        bundle_change(document)
    return {s.code for s in guide_smells(
        encode(guide), read(document), context(records), world=world, delivery_proof=proof, **options,
    )}


def session(*changes):
    """The example session with (index, field updates) applied; None removes the event."""
    recorded = load("tour-session.json")
    for index, update in changes:
        if update is None:
            recorded["events"].pop(index)
        else:
            recorded["events"][index].update(update)
    return recorded


def run(recorded=None, *, guide=GUIDE, observation=None, **options):
    """Session smells with an honest browser observation unless one is given (False removes it)."""
    data = encode(recorded if recorded is not None else session())
    honest = {"format": "tour-session-observation/1", "capture_sha256": digest(data), "method": "browser",
              "run": json.loads(data)["run"], "yielded": True, "resumed": True}
    oracle = {} if observation is False else {digest(data): {**honest, **(observation or {})}}
    return guide_session_smells([data], guide, oracle.get, **options)


def session_codes(recorded=None, **options):
    return {s.code for s in run(recorded, **options)}


class TreeTest(unittest.TestCase):
    def test_the_published_guide_is_binary_backed_and_easy_to_leave(self):
        self.assertEqual(guide_codes(), set())
        parsed = read_guide(GUIDE)
        self.assertEqual(set(parsed.trees), {"site", "console"})
        self.assertEqual(parsed.digest, text_digest(GUIDE))
        tour = guide_tour(parsed.trees["site"])
        self.assertEqual((tour.root, len(tour.nodes), len(tour.targets)), ("g0", 7, 8))
        self.assertEqual(tour.nodes["g3"].choices[0].next, "L_info_movement")

    def test_every_question_offers_exactly_two_options(self):
        def third(guide):
            guide["site"]["nodes"]["g0"]["options"].append({"id": "g0_c", "label": "Something else", "next": "L_extra"})
            guide["site"]["leaves"]["L_extra"] = dict(guide["site"]["leaves"]["L_visual_change"])

        self.assertEqual(guide_codes(third), {"choice-not-binary"})
        self.assertEqual(guide_codes(lambda g: g["site"]["nodes"]["g6"]["options"].pop()), {"choice-not-binary", "tour-orphan"})

    def test_every_stop_is_reached_within_three_choices(self):
        def deeper(guide):
            tree = guide["site"]
            tree["nodes"]["g3"]["options"][0]["next"] = "g7"
            tree["nodes"]["g7"] = {"q": "Further?", "options": [
                {"id": "g7_a", "label": "On", "next": "L_info_movement"}, {"id": "g7_b", "label": "Also", "next": "L_more"}]}
            tree["leaves"]["L_more"] = dict(tree["leaves"]["L_info_movement"])

        found = guide_codes(deeper)
        self.assertEqual(found, {"target-too-deep"})
        self.assertEqual(guide_codes(deeper, max_choices=4), set())

    def test_the_tree_leads_somewhere_once_without_loops(self):
        cases = {
            "dangling": (lambda g: g["site"]["nodes"]["g6"]["options"][1].update(next="L_nowhere"), {"tour-dangling", "tour-orphan"}),
            "two parents": (lambda g: g["site"]["nodes"]["g4"]["options"][1].update(next="L_info_movement"), {"tour-back-ambiguous", "tour-orphan"}),
            "cycle": (lambda g: g["site"]["nodes"]["g3"]["options"][1].update(next="g1"), {"tour-cycle", "tour-back-ambiguous", "tour-orphan"}),
            "console tree": (lambda g: g["console"]["nodes"]["c6"]["options"].pop(), {"choice-not-binary", "tour-orphan"}),
        }
        for name, (change, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual(guide_codes(change), expected)


class StopTest(unittest.TestCase):
    def test_every_stop_leads_back_into_the_tour(self):
        self.assertEqual(guide_codes(lambda g: g["site"]["leaves"]["L_visual_change"].update(exits=["ask-intent-bar"])), {"leaf-dead-end"})

    def test_stops_show_only_views_and_overlays_the_bundle_holds(self):
        def leaf(name, **update):
            return lambda g: g["site"]["leaves"][name].update(**update)

        self.assertEqual(guide_codes(leaf("L_zones_influence", view="galaxy")), {"leaf-view-unknown"})
        self.assertEqual(guide_codes(leaf("L_info_movement", overlays=["sparkles"])), {"leaf-overlay-unknown"})
        self.assertEqual(guide_codes(leaf("L_health_hotspots", overlays=["heat:weather"])), {"leaf-overlay-unbacked"})

    def test_a_card_stop_replays_nothing_and_needs_no_backing(self):
        pilot = json.loads(GUIDE)["site"]["leaves"]["L_control_pilot"]
        self.assertEqual((pilot["view"], pilot["overlays"]), ("pilot", []))
        self.assertEqual(guide_codes(), set())

    def test_an_emptier_bundle_leaves_stops_unbacked(self):
        def no_zones(document):
            document["info"]["zones"] = []

        self.assertEqual(guide_codes(bundle_change=no_zones), {"leaf-overlay-unbacked"})

        def no_pulses(document):
            document["pulses"] = []

        self.assertEqual(guide_codes(bundle_change=no_pulses), {"leaf-view-unbacked", "leaf-overlay-unbacked"})
        found = guide_smells(GUIDE, None, context(), world=WORLD)
        self.assertEqual({s.code for s in found}, {"bundle-unread"})


class ChromeTest(unittest.TestCase):
    def test_the_visitor_can_leave_the_tour_and_come_back(self):
        for key in ("dismiss", "keyboard", "reopen", "back"):
            with self.subTest(key):
                self.assertEqual(guide_codes(lambda g, k=key: g["chrome"].update({k: ""})), {"tour-exit-missing"})

    def test_the_intent_bar_sits_beside_the_tour(self):
        self.assertEqual(guide_codes(lambda g: g["intent"].update(quick_prompts=[])), {"intent-bar-missing"})

    def test_the_guide_names_a_living_product_as_the_world_does(self):
        self.assertEqual(guide_codes(records=[]), {"guide-product-unknown"})
        world = copy.deepcopy(WORLD)
        world["names"]["maker"] = "Someone else"
        self.assertEqual(guide_codes(world=world), {"guide-names-differ"})

    def test_malformed_guides_fail_closed(self):
        for name, change in {
            "format": lambda g: g.update(format="guide/1"),
            "spaced format": lambda g: g.update(format="Acme Guide/1"),
            "no trees": lambda g: [g.pop(k) for k in ("site", "console")],
            "root": lambda g: g["site"].update(root="nowhere"),
            "stop is a question": lambda g: g["site"]["leaves"].update(g0=g["site"]["leaves"]["L_info_movement"]),
        }.items():
            with self.subTest(name):
                self.assertEqual(guide_codes(change), {"guide-malformed"})
                guide = json.loads(GUIDE)
                change(guide)
                with self.assertRaises(GuideError):
                    read_guide(encode(guide))
        with self.assertRaises(ValueError):
            guide_codes(max_choices=0)


class SessionTest(unittest.TestCase):
    def test_the_example_session_yields_and_resumes_where_it_paused(self):
        self.assertEqual(run(), ())
        self.assertEqual(session()["tour_sha256"], digest(GUIDE))
        observed = load("tour-session-observations.json")[0]
        self.assertEqual(observed["capture_sha256"], digest(raw("tour-session.json")))

    def test_a_tour_that_reopens_at_its_root_loses_where_the_visitor_left_it(self):
        # Escape or a click on the canvas closes the tour; its reopen control starts again at the root.
        reopened = session((5, {"node": "g0"}))
        self.assertEqual(session_codes(reopened, observation={"resumed": False}), {"tour-position-lost", "oracle-disagrees"})

    def test_the_tour_pauses_within_the_yield_window(self):
        late = session((4, {"t_ms": 2400}))
        self.assertEqual(session_codes(late), {"tour-not-yielding"})
        self.assertEqual(session_codes(late, yield_ms=500), set())

    def test_the_session_exercises_an_interrupt_and_a_resume(self):
        self.assertEqual(session_codes(session((3, None), (3, None), (3, None))), {"interrupt-unexercised"})
        self.assertEqual(session_codes(session((5, None), (5, None), (5, None))), {"resume-unexercised"})

    def test_a_paused_tour_does_not_choose(self):
        self.assertEqual(session_codes(session((6, {"t_ms": 3000}))), {"tour-fights-user"})

    def test_the_session_follows_the_tree(self):
        self.assertEqual(session_codes(session((1, {"choice": 2}))), {"session-off-tree", "tour-position-lost"})
        beyond = session()
        beyond["events"].insert(7, {"t_ms": 4730, "type": "choice", "node": "L_info_movement", "choice": 0})
        self.assertEqual(session_codes(beyond), {"session-off-tree"})
        self.assertEqual(session_codes(session((0, {"node": "g1"}))), {"session-off-tree"})

    def test_the_overlay_keeps_off_the_landmarks(self):
        covered = session()
        box = covered["landmarks"][0]["box"]
        covered["overlay"]["intent_bar"] = [box[0] + 10, box[1] + 10, 80, 30]
        self.assertEqual(session_codes(covered), {"overlay-occludes-landmark"})

    def test_sessions_pin_the_guide_and_are_attested(self):
        self.assertEqual(run(guide=GUIDE.replace(b"\n", b"\r\n")), ())
        other = session()
        other["tour_sha256"] = "0" * 64
        self.assertEqual(session_codes(other), {"session-other-tour"})
        self.assertEqual(session_codes(observation=False), {"session-unattested"})
        self.assertEqual(session_codes(observation={"method": "fixture"}), {"premarked-only-proof"})
        self.assertEqual({s.code for s in guide_session_smells([], GUIDE, {}.get)}, {"session-missing"})
        self.assertEqual(session_codes(tree="kiosk"), {"guide-malformed"})
        self.assertEqual({s.code for s in guide_session_smells([b"{}"], b"[]", {}.get)}, {"guide-malformed"})


if __name__ == "__main__":
    unittest.main()
