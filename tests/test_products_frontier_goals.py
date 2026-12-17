import math
import unittest

from capture_bundle_fixture import bundle_document, on_band, put_goal, read

from products_frontier_goals import horizon_smells


def found(change=None, **options):
    document = bundle_document()
    if change is not None:
        change(document)
    return horizon_smells(read(document), **options)


def codes(change=None, **options):
    return {s.code for s in found(change, **options)}


def at_reach(document, index, share):
    """Put goal `index` on its own angle at `share` of the band's inner edge."""
    goal, inner, centre = document["info"]["goals"][index], document["frontier"]["inner"], document["centre"]
    a = math.radians(goal["angle"])
    put_goal(document, index, round(centre["x"] + inner["rx"] * share * math.cos(a), 1), round(centre["y"] + inner["ry"] * share * math.sin(a), 1))


def scale_outline(document, key, factor):
    neighborhood = next(n for n in document["info"]["neighborhoods"] if n["key"] == key)
    cx, cy = neighborhood["x"], neighborhood["y"]
    points = [p.split(",") for p in neighborhood["outline"].rstrip("Z").lstrip("M").split("L")]
    scaled = [f"{cx + (float(x) - cx) * factor:.1f},{cy + (float(y) - cy) * factor:.1f}" for x, y in points]
    neighborhood["outline"] = "M" + "L".join(scaled) + "Z"


class PlacementTest(unittest.TestCase):
    def test_the_published_goals_sit_on_the_outer_frontier(self):
        self.assertEqual(found(), ())

    def test_a_goal_at_the_centre_is_pinned_not_placed(self):
        pinned = codes(lambda d: at_reach(d, 0, 0.1))
        self.assertIn("objective-center-pinned", pinned)
        self.assertNotIn("objective-not-on-frontier", pinned)
        self.assertIn("objective-center-pinned", codes(lambda d: at_reach(d, 0, 0.1), centre_share=0.2))
        self.assertNotIn("objective-center-pinned", codes(lambda d: at_reach(d, 0, 0.1), centre_share=0.05))

    def test_a_goal_inside_the_band_is_off_the_frontier(self):
        self.assertEqual(codes(lambda d: at_reach(d, 0, 0.8)), {"objective-not-on-frontier", "objective-placement-misstated"})

    def test_a_goal_beyond_the_band_is_off_the_frontier(self):
        def beyond(document):
            put_goal(document, 0, *on_band(document, document["info"]["goals"][0]["angle"], 1.5))

        self.assertEqual(codes(beyond), {"objective-beyond-frontier", "objective-placement-misstated"})

    def test_goals_sit_where_their_angle_and_band_say(self):
        self.assertEqual(codes(lambda d: d["info"]["goals"][1].update(angle=d["info"]["goals"][1]["angle"] + 12)), {"objective-placement-misstated"})
        self.assertEqual(codes(lambda d: d["info"]["goals"][1].update(band=1.4)), {"objective-placement-misstated"})

        def restated(document):
            goal = document["info"]["goals"][1]
            put_goal(document, 1, *on_band(document, goal["angle"], 0.9))
            goal["band"] = 0.9

        self.assertEqual(codes(restated), set())

    def test_goals_and_their_labels_stay_in_the_viewport(self):
        self.assertEqual(codes(lambda d: d["info"]["goals"][0]["label"].update(x=-20)), {"objective-offscreen"})

    def test_goals_keep_apart_around_the_frontier(self):
        def crowd(document):
            angle = document["info"]["goals"][0]["angle"] + 12
            put_goal(document, 1, *on_band(document, angle, 0.5))
            document["info"]["goals"][1]["angle"] = angle

        self.assertEqual(codes(crowd), {"goals-crowded"})
        self.assertEqual(codes(crowd, min_goal_gap_deg=10), set())


class WorkTest(unittest.TestCase):
    def test_no_neighborhood_reaches_into_the_band(self):
        grown = codes(lambda d: scale_outline(d, "pricing-packaging-evidence", 2.6))
        self.assertIn("neighborhood-in-frontier", grown)

    def test_a_goal_is_out_beyond_the_work_it_pulls(self):
        depended = {r for g in bundle_document()["info"]["goals"] for r in g["compass"]["depends_on"]}

        def far(document):
            record = next(n for n in document["info"]["nodes"] if n["id"] not in depended and n["x"] > 700)
            record.update(x=1150, y=380)

        self.assertEqual(codes(far), {"objective-inside-work"})


class TrajectoryTest(unittest.TestCase):
    def test_a_trajectory_runs_from_the_checkpoints_records_through_it_to_the_goal(self):
        self.assertEqual(codes(lambda d: d["info"]["goals"][0].update(trajectory="M526.9,414.3Q398.6,516.7 237.8,549.8L171,590")), {"trajectory-detached"})
        self.assertEqual(codes(lambda d: d["info"]["goals"][0].update(trajectory="M526.9,414.3L170.1,581.7")), {"trajectory-detached"})
        self.assertEqual(codes(lambda d: d["info"]["goals"][0].update(trajectory="M500,400Q398.6,516.7 237.8,549.8L170.1,581.7")), {"trajectory-detached"})
        self.assertEqual(codes(lambda d: d["info"]["goals"][0]["compass"].update(depends_on=["nowhere/record"])), {"trajectory-detached"})

    def test_the_checkpoint_sits_inside_the_band_on_the_way_out(self):
        def outward(document):
            goal = document["info"]["goals"][0]
            x, y = on_band(document, goal["angle"], 0.1)
            goal["compass"].update(x=x, y=y)
            goal["trajectory"] = f"M526.9,414.3Q398.6,516.7 {x:g},{y:g}L170.1,581.7"

        self.assertEqual(codes(outward), {"compass-misplaced"})


class BandTest(unittest.TestCase):
    def test_the_band_is_drawn_as_stated(self):
        self.assertEqual(codes(lambda d: d["frontier"].update(band=d["frontier"]["band"].replace("A568,362", "A540,362"))), {"horizon-misdrawn"})
        self.assertEqual(codes(lambda d: d["frontier"]["inner"].update(rx=600)), {"horizon-misdrawn"})

    def test_the_band_stays_in_the_viewport(self):
        self.assertIn("horizon-offscreen", codes(lambda d: d["frontier"]["outer"].update(rx=640)))

    def test_a_canvas_without_goals_has_nothing_on_its_frontier(self):
        def no_goals(document):
            document["info"]["goals"] = []

        self.assertEqual(codes(no_goals), {"objective-missing"})

    def test_limits_are_checked(self):
        for options in ({"centre_share": 0}, {"centre_share": 1}, {"min_goal_gap_deg": 180}, {"tolerance": -1}):
            with self.subTest(options), self.assertRaises(ValueError):
                found(**options)


if __name__ == "__main__":
    unittest.main()
