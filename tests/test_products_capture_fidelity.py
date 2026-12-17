import copy
import json
import unittest

from windrow_tenant import WINDROW
from product_capture_fixture import COMMIT, World, context, encode, load, scene_node

from products_capture_fidelity import (
    CaptureManifestError,
    capture_fidelity_smells,
    horizon_radius,
    read_manifest,
    read_scene,
    structure_digest,
)


def smells(world=None, *, served=COMMIT, tenant=None, **limits):
    manifest, custody, oracle = (world or World()).encoded()
    return capture_fidelity_smells(manifest, custody, oracle, context=tenant or context(), served_commit=served, **limits)


def codes(world=None, **options):
    return {s.code for s in smells(world, **options)}


def routed(world=None, **options):
    return {(s.code, s.route) for s in smells(world, **options)}


class ManifestTest(unittest.TestCase):
    def test_example_manifest_reads_as_typed_records(self):
        manifest = read_manifest((World().encoded())[0])
        self.assertEqual(manifest.product_id, "example-product")
        self.assertEqual(manifest.edition_commit, COMMIT)
        self.assertEqual([c.capture_id for c in manifest.captures], ["information-graph", "job-graph"])
        landing = manifest.scenes[0]
        self.assertEqual((landing.route, landing.capture_id, landing.elided), ("/", "information-graph", ("health",)))
        animation = manifest.capture("information-graph").animation("info-to-task")
        self.assertEqual((animation.from_view, animation.to_view, animation.duration_ms), ("information-graph", "job-graph", 600.0))
        self.assertEqual(animation.exited, ("health",))

    def test_structure_digest_ignores_layout_and_frame(self):
        world = World()
        captured = read_scene(encode(world.scene("capture-job-graph")))
        public = read_scene(encode(world.scene("public-product-tour")))
        self.assertNotEqual((captured.width, captured.nodes[0].box), (public.width, public.nodes[0].box))
        self.assertEqual(structure_digest(captured), structure_digest(public))
        scene_node(world.scene("public-product-tour"), "run")["maturity"] = "revised"
        self.assertNotEqual(structure_digest(read_scene(encode(world.scene("public-product-tour")))), structure_digest(captured))

    def test_frontier_radius_is_zero_at_the_centre_and_one_on_the_edge(self):
        scene = read_scene(encode(World().scene("capture-information-graph")))
        self.assertAlmostEqual(horizon_radius(scene, scene.node("core")), 0.0)
        self.assertAlmostEqual(horizon_radius(scene, scene.node("apex")), 0.875)

    def test_documents_are_read_strictly(self):
        cases = {
            "not json": b"{",
            "wrong format": encode({"format": "product-capture-manifest/0"}),
            "short commit": encode({**load("manifest.json"), "edition": {"commit": "5f0c"}}),
            "duplicate capture": encode({**load("manifest.json"), "captures": load("manifest.json")["captures"] * 2}),
        }
        for name, data in cases.items():
            with self.subTest(name), self.assertRaises(CaptureManifestError):
                read_manifest(data)
        scene = World().scene("capture-information-graph")
        for name, change in {
            "unknown maturity": lambda s: scene_node(s, "core").update(maturity="ripe"),
            "two apex goals": lambda s: scene_node(s, "ship").update(apex=True),
            "apex on a neighborhood": lambda s: (scene_node(s, "apex").pop("apex"), scene_node(s, "core").update(apex=True)),
            "edge to nowhere": lambda s: s["edges"].append(["core", "elsewhere"]),
            "empty box": lambda s: scene_node(s, "core").update(box=[0, 0, 0, 10]),
        }.items():
            broken = json.loads(json.dumps(scene))
            change(broken)
            with self.subTest(name), self.assertRaises(CaptureManifestError):
                read_scene(encode(broken))

    def test_a_malformed_manifest_fails_closed(self):
        world = World()
        world.manifest["captures"].append(dict(world.manifest["captures"][0]))
        world.pinned.add("information-graph")
        self.assertEqual(codes(world), {"manifest-malformed"})

    def test_limits_are_checked(self):
        with self.assertRaises(ValueError):
            smells(centre_radius=0.7, frontier=0.6)
        with self.assertRaises(ValueError):
            smells(layout_tolerance=1.0)


class ProvenanceTest(unittest.TestCase):
    def test_the_example_scenes_replay_verified_product_captures(self):
        self.assertEqual(smells(), ())

    def test_a_scene_without_a_capture_is_unprovenanced(self):
        for capture_id in (None, "marketing-mock"):
            world = World()
            world.scene_entry("landing-hero")["capture_id"] = capture_id
            with self.subTest(capture_id=capture_id):
                self.assertEqual(routed(world), {("scene-unprovenanced", "/")})

    def test_an_unattested_capture_leaves_its_scenes_unprovenanced(self):
        world = World()
        world.oracle_edits["information-graph"] = None
        self.assertEqual(routed(world), {
            ("capture-unattested", "capture:information-graph"), ("scene-unprovenanced", "/"),
        })

    def test_a_synthetic_capture_is_refused(self):
        for method in ("render", "fixture", "mock", None):
            world = World()
            world.oracle_edits["job-graph"] = {"method": method}
            with self.subTest(method=method):
                self.assertEqual(routed(world), {
                    ("synthetic-capture", "capture:job-graph"), ("scene-unprovenanced", "/product/"),
                })

    def test_an_oracle_that_observed_other_bytes_does_not_attest(self):
        world = World()
        world.oracle_edits["job-graph"] = {"capture_sha256": "0" * 64}
        self.assertIn("capture-unattested", codes(world))

    def test_a_stale_capture_is_refused(self):
        world = World()
        world.capture("job-graph")["commit"] = "9" * 40
        self.assertEqual(routed(world), {("stale-capture", "capture:job-graph"), ("scene-unprovenanced", "/product/")})

    def test_the_manifest_must_show_the_served_edition(self):
        self.assertEqual(codes(served="1" * 40), {"stale-manifest"})
        self.assertEqual(codes(served=None), {"served-edition-unknown"})
        self.assertEqual(smells(served=COMMIT[:7]), ())

    def test_the_oracle_must_agree_with_the_capture(self):
        for name, edit in {
            "commit": {"commit": "8" * 40},
            "structure": {"structure_sha256": "7" * 64},
            "view": {"view": "job-graph"},
        }.items():
            world = World()
            world.oracle_edits["information-graph"] = edit
            with self.subTest(name):
                self.assertEqual(codes(world), {"oracle-disagrees", "scene-unprovenanced"})

    def test_every_recorded_animation_was_seen_playing(self):
        world = World()
        world.oracle_edits["information-graph"] = {"animation_frames": []}
        self.assertEqual(codes(world), {"animation-unattested", "scene-unprovenanced"})

    def test_capture_bytes_must_be_in_custody_unchanged(self):
        world = World()
        world.capture("job-graph")["scene_sha256"] = "6" * 64
        world.pinned.add("job-graph")
        self.assertIn(("capture-missing", "capture:job-graph"), routed(world))
        manifest, custody, oracle = World().encoded()
        target = read_manifest(manifest).capture("job-graph").scene_sha256

        def tampered(key):
            data = custody(key)
            return data + b" " if key == target else data

        found = {s.code for s in capture_fidelity_smells(manifest, tampered, oracle, context=context(), served_commit=COMMIT)}
        self.assertIn("capture-changed", found)
        self.assertIn("scene-unprovenanced", found)

    def test_the_product_must_be_one_of_the_tenants_living_products(self):
        world = World()
        world.manifest["product_id"] = "someone-elses-product"
        self.assertEqual(codes(world), {"product-not-living"})
        self.assertEqual(codes(tenant=WINDROW), {"product-not-living"})


class DriftTest(unittest.TestCase):
    def test_a_public_scene_that_diverges_from_its_capture_fails(self):
        changes = {
            "invented node": lambda s: s["nodes"].append({"id": "magic", "kind": "win", "box": [600, 600, 80, 40]}),
            "dropped node": lambda s: (s["nodes"].remove(scene_node(s, "search-win")), s.update(edges=[e for e in s["edges"] if "search-win" not in e])),
            "restyled maturity": lambda s: scene_node(s, "search").update(maturity="established"),
            "restyled kind": lambda s: scene_node(s, "ingest-hotspot").update(kind="win"),
            "invented edge": lambda s: s["edges"].append(["ingest", "search"]),
            "other view": lambda s: s.update(view="job-graph"),
        }
        for name, change in changes.items():
            world = World()
            change(world.scene("public-landing-hero"))
            with self.subTest(name):
                self.assertIn(("scene-diverges", "/"), routed(world))

    def test_elisions_are_declared_and_real(self):
        world = World()
        world.scene_entry("landing-hero")["elided"] = []
        self.assertEqual(codes(world), {"scene-diverges"})
        world = World()
        world.scene_entry("landing-hero")["elided"] = ["health", "phantom"]
        self.assertEqual(codes(world), {"scene-diverges"})

    def test_a_rearranged_layout_diverges(self):
        world = World()
        scene_node(world.scene("public-landing-hero"), "search")["box"] = [1100, 600, 180, 135]
        self.assertEqual(routed(world), {("layout-diverges", "/")})
        self.assertEqual(codes(world, layout_tolerance=0.5), set())

    def test_a_scene_plays_only_animations_its_capture_recorded(self):
        world = World()
        world.scene_entry("product-tour")["animations"].append("info-to-task")
        self.assertEqual(routed(world), {("animation-unprovenanced", "/product/")})

    def test_animations_start_from_the_captured_view_and_touch_its_nodes(self):
        world = World()
        world.capture("job-graph")["animations"][0]["from_view"] = "information-graph"
        self.assertIn("animation-off-view", codes(world))
        world = World()
        world.capture("job-graph")["animations"][0]["moved"] = ["ghost"]
        self.assertIn("animation-off-scene", codes(world))


class GoalPlacementTest(unittest.TestCase):
    def test_a_public_scene_that_pins_the_apex_goal_at_the_centre_fails(self):
        world = World()
        scene_node(world.scene("public-landing-hero"), "apex")["box"] = [652.5, 416.25, 135, 67.5]
        found = routed(world)
        self.assertIn(("objective-center-pinned", "/"), found)
        self.assertIn(("layout-diverges", "/"), found)

    def test_a_faithful_replay_of_a_centre_pinned_product_still_fails(self):
        world = World()
        scene_node(world.scene("capture-job-graph"), "apex")["box"] = [590, 370, 100, 60]
        scene_node(world.scene("public-product-tour"), "apex")["box"] = [472, 296, 80, 48]
        self.assertEqual(routed(world), {
            ("objective-center-pinned", "capture:job-graph"), ("objective-center-pinned", "/product/"),
        })

    def test_goals_live_on_the_outer_frontier_beyond_the_work(self):
        cases = {
            "between centre and frontier": ([400, 160, 100, 60], "objective-not-on-frontier"),
            "inside the work": ([1000, 600, 100, 60], "objective-inside-work"),
            "off the frame": ([1300, 40, 100, 60], "objective-offscreen"),
        }
        for name, (box, code) in cases.items():
            world = World()
            scene_node(world.scene("capture-information-graph"), "ship")["box"] = box
            if name == "inside the work":
                scene_node(world.scene("capture-information-graph"), "search")["box"] = [1120, 680, 160, 120]
            with self.subTest(name):
                self.assertIn((code, "capture:information-graph"), routed(world))

    def test_hiding_the_apex_goal_is_refused(self):
        world = World()
        hero = world.scene("public-landing-hero")
        hero["nodes"].remove(scene_node(hero, "apex"))
        hero["edges"] = [e for e in hero["edges"] if "apex" not in e]
        world.scene_entry("landing-hero")["elided"].append("apex")
        self.assertEqual(routed(world), {("objective-elided", "/")})

    def test_the_frontier_is_the_callers(self):
        world = World()
        scene_node(world.scene("capture-information-graph"), "ship")["box"] = [400, 160, 100, 60]
        self.assertIn("objective-not-on-frontier", codes(world))
        self.assertNotIn("objective-not-on-frontier", codes(world, frontier=0.35))

    def test_nonfinite_geometry_unhashable_edge_duplicate_animation_and_commit_prefix_are_refused(self):
        # 1) Non-finite scene box must raise CaptureManifestError (never fail open).
        world = World()
        raw_scene = encode(world.scene("capture-information-graph")).replace(b"1150", b"NaN", 1)
        with self.assertRaises(CaptureManifestError):
            read_scene(raw_scene)

        # 2) Unhashable edge must raise CaptureManifestError, not TypeError.
        bad_edge_scene = copy.deepcopy(world.scene("capture-information-graph"))
        bad_edge_scene["edges"].append([{"id": "a"}, ["b"]])
        with self.assertRaises(CaptureManifestError):
            read_scene(encode(bad_edge_scene))

        # 3) Duplicate animation_id across captures must raise CaptureManifestError regardless of order.
        dup_manifest = copy.deepcopy(world.manifest)
        dup_anim = copy.deepcopy(dup_manifest["captures"][0]["animations"][0])
        dup_manifest["captures"][1]["animations"].append(dup_anim)
        with self.assertRaises(CaptureManifestError) as caught:
            read_manifest(encode(dup_manifest))
        self.assertEqual(caught.exception.reason, "duplicate-id")

        # 4) Short 7-hex edition prefix must not hide a capture whose commit differs from served_commit.
        w = World()
        cap_commit = w.manifest["captures"][0]["commit"]
        prefix = cap_commit[:7]
        w.manifest["edition"]["commit"] = prefix
        other_served = prefix + ("0" * (len(cap_commit) - len(prefix)))
        if other_served == cap_commit:
            other_served = prefix + ("1" * (len(cap_commit) - len(prefix)))
        self.assertIn("stale-capture", codes(w, served=other_served))


if __name__ == "__main__":
    unittest.main()
