"""Unit and compatibility tests for extracted pure capture geometry primitives."""

from __future__ import annotations

import unittest

import capture.geometry as geom
import products_capture_bundle as pcb


class CaptureGeometryTests(unittest.TestCase):
    def test_reexports_are_identical_objects(self) -> None:
        self.assertIs(pcb.Ellipse, geom.Ellipse)
        self.assertIs(pcb.path_segments, geom.path_segments)
        self.assertIs(pcb.path_points, geom.path_points)
        self.assertIs(pcb.reach, geom.reach)
        self.assertIs(pcb.near, geom.near)
        self.assertIs(pcb._inside, geom.point_in_polygon)

    def test_path_segments_and_points_parse_absolute_commands(self) -> None:
        segs = geom.path_segments("M 0,0 10,20 Q 15,25 30,40 C 1,2 3,4 50,60 A 5 6 0 0 1 70,80 Z")
        self.assertEqual([c for c, _ in segs], ["M", "L", "Q", "C", "A", "Z"])
        self.assertEqual(
            geom.path_points("M 0,0 10,20 Q 15,25 30,40 A 5 6 0 0 1 70,80 Z"),
            ((0.0, 0.0), (10.0, 20.0), (30.0, 40.0), (70.0, 80.0)),
        )

    def test_path_segments_rejects_relative_or_malformed_paths(self) -> None:
        for bad in ("", "L 10,10", "m 0,0 l 10,10", "M 0,0 Z 1", "M 0,0 L 10", "M 0,0 L foo,10"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    geom.path_segments(bad)

    def test_reach_and_near_boundaries(self) -> None:
        e = geom.Ellipse(rx=20.0, ry=10.0)
        centre = (100.0, 50.0)
        self.assertAlmostEqual(geom.reach(centre, centre, e), 0.0)
        self.assertAlmostEqual(geom.reach((120.0, 50.0), centre, e), 1.0)
        self.assertAlmostEqual(geom.reach((100.0, 60.0), centre, e), 1.0)
        self.assertGreater(geom.reach((125.0, 50.0), centre, e), 1.0)
        self.assertTrue(geom.near((10.0, 20.0), (10.125, 19.875), 0.125))
        self.assertFalse(geom.near((10.0, 20.0), (10.15, 20.0), 0.125))

    def test_point_in_polygon_convex_concave_and_degenerate(self) -> None:
        square = ((0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0))
        self.assertTrue(geom.point_in_polygon((5.0, 5.0), square))
        self.assertFalse(geom.point_in_polygon((15.0, 5.0), square))
        # Concave L-shape: cutout quadrant (6..10, 6..10) is outside
        l_shape = ((0.0, 0.0), (10.0, 0.0), (10.0, 5.0), (5.0, 5.0), (5.0, 10.0), (0.0, 10.0))
        self.assertTrue(geom.point_in_polygon((2.0, 8.0), l_shape))
        self.assertFalse(geom.point_in_polygon((8.0, 8.0), l_shape))
        # Degenerate polygons never claim containment
        self.assertFalse(geom.point_in_polygon((0.0, 0.0), ()))
        self.assertFalse(geom.point_in_polygon((0.0, 0.0), ((0.0, 0.0), (1.0, 1.0))))


if __name__ == "__main__":
    unittest.main()
