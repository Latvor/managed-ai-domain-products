import json
import unittest

from capture_bundle_fixture import Export, bundle_document, encode, read, scene_document

from products_capture_bundle import (
    BUNDLE_FILE,
    GUIDE_FILE,
    PINS_FILE,
    WORLD_FILE,
    CaptureBundleError,
    anchor_smells,
    landing_render_smells,
    parity_smells,
    path_points,
    read_bundle,
    read_pins,
    text_digest,
)


def codes(landing, product, **options):
    return {s.code for s in parity_smells(landing, product, **options)}


def anchor_codes(change):
    document = bundle_document()
    change(document)
    return {s.code for s in anchor_smells(read(document))}


def node(document, node_id):
    return next(n for n in document["info"]["nodes"] if n["id"] == node_id)


class PinsTest(unittest.TestCase):
    def test_the_published_export_replays_the_products_own_capture(self):
        landing, product = Export().folders(repin=False)
        self.assertEqual(parity_smells(landing, product), ())
        self.assertEqual(Export().folders()[0][PINS_FILE], landing[PINS_FILE])
        self.assertEqual(read_bundle(landing[BUNDLE_FILE]).world_sha256, text_digest(landing[WORLD_FILE]))
        self.assertEqual(set(read_pins(landing[PINS_FILE])), {BUNDLE_FILE, WORLD_FILE, GUIDE_FILE})

    def test_pins_read_text_with_lf_line_endings(self):
        landing, product = Export().folders(repin=False)
        landing[WORLD_FILE] = landing[WORLD_FILE].replace(b"\n", b"\r\n")
        product[GUIDE_FILE] = product[GUIDE_FILE].replace(b"\n", b"\r\n")
        self.assertEqual(parity_smells(landing, product), ())

    def test_a_changed_byte_breaks_its_pin_and_the_copy(self):
        landing, product = Export().folders(repin=False)
        landing[GUIDE_FILE] = landing[GUIDE_FILE].replace(b"Explore freely", b"Explore wildly", 1)
        self.assertEqual(codes(landing, product), {"pin-mismatch", "copy-diverges"})

    def test_missing_files_and_pins_fail_closed(self):
        cases = {
            "no pins": (lambda f: f.pop(PINS_FILE), {"pin-missing"}),
            "unreadable pins": (lambda f: f.update({PINS_FILE: b"not a pin line\n"}), {"pin-missing"}),
            "unpinned world": (lambda f: f.update({PINS_FILE: b"".join(line for line in f[PINS_FILE].splitlines(True) if WORLD_FILE.encode() not in line)}), {"pin-missing"}),
            "no guide": (lambda f: f.pop(GUIDE_FILE), {"file-missing"}),
        }
        for name, (change, expected) in cases.items():
            landing, product = Export().folders(repin=False)
            change(landing)
            with self.subTest(name):
                self.assertEqual(codes(landing, product), expected)

    def test_the_landing_copies_are_the_products(self):
        export = Export().edit("product", WORLD_FILE, lambda w: w.update(title="A different layout"))
        self.assertEqual(codes(*export.folders()), {"copy-diverges"})
        export = Export()
        export.product[BUNDLE_FILE] = export.landing[BUNDLE_FILE]
        self.assertEqual(codes(*export.folders()), set())
        export.edit("product", BUNDLE_FILE, lambda b: b["viewport"].update(w=1280))
        self.assertEqual(codes(*export.folders()), {"copy-diverges"})

    def test_without_the_product_export_parity_fails_closed(self):
        landing, _ = Export().folders()
        self.assertEqual(codes(landing, None), {"product-export-missing"})

    def test_the_bundle_is_laid_out_from_the_world_the_landing_holds(self):
        export = Export().edit("landing", BUNDLE_FILE, lambda b: b["world"].update(sha256="0" * 64))
        self.assertEqual(codes(*export.folders(follow_world=False)), {"bundle-other-world"})
        export = Export().edit_world(lambda w: w.update(as_of="2026-12-03T00:00:00Z"))
        self.assertEqual(codes(*export.folders()), {"bundle-world-disagrees"})

    def test_world_as_of_rejects_matched_missing_null_naive_and_malformed_timestamps(self):
        def set_both_as_of(value, *, remove=False):
            export = Export()
            if remove:
                export.edit_world(lambda w: w.pop("as_of", None))
                export.edit("landing", BUNDLE_FILE, lambda b: b["world"].pop("as_of", None))
            else:
                export.edit_world(lambda w: w.update(as_of=value))
                export.edit("landing", BUNDLE_FILE, lambda b: b["world"].update(as_of=value))
            return export

        for label, export in (
            ("omitted", set_both_as_of(None, remove=True)),
            ("null", set_both_as_of(None)),
            ("empty", set_both_as_of("")),
            ("naive", set_both_as_of("2026-12-02T03:24:41")),
            ("date-only", set_both_as_of("2026-12-02")),
            ("malformed", set_both_as_of("not-a-timestamp")),
        ):
            with self.subTest(case=label):
                self.assertEqual(codes(*export.folders()), {"bundle-world-disagrees"})

        # Explicit UTC Z and numeric timezone offsets are accepted when matched.
        for valid in ("2026-12-02T03:24:41Z", "2026-12-02T03:24:41.123+00:00"):
            with self.subTest(valid=valid):
                self.assertEqual(codes(*set_both_as_of(valid).folders()), set())

    def test_an_unreadable_bundle_fails_closed(self):
        export = Export()
        export.landing[BUNDLE_FILE] = b"{\"format\": \"product-mock/1\"}\n"
        self.assertEqual(codes(*export.folders(follow_world=False)), {"bundle-malformed"})


class WorldParityTest(unittest.TestCase):
    def test_the_bundle_draws_no_record_the_world_lacks(self):
        def invent(bundle):
            record = dict(node(bundle, "ledger-settlement/ledger-append-invariant"), id="ledger-settlement/invented")
            bundle["info"]["nodes"].append(record)

        self.assertEqual(codes(*Export().edit("landing", BUNDLE_FILE, invent).folders()), {"bundle-invents"})

    def test_the_bundle_leaves_out_no_record_the_world_holds(self):
        def add(world):
            neighborhood = world["neighborhoods"][0]
            neighborhood["nodes"].append(dict(neighborhood["nodes"][0], id=f"{neighborhood['key']}/held", key="held"))

        self.assertEqual(codes(*Export().edit_world(add).folders()), {"bundle-drops"})

    def test_the_bundle_restates_records_and_copy_as_the_world_holds_them(self):
        def restate(**facets):
            return lambda b: node(b, "ledger-settlement/ledger-append-invariant").update(**facets)

        self.assertEqual(codes(*Export().edit("landing", BUNDLE_FILE, restate(label="Ledger, retold")).folders()), {"bundle-restyles"})
        matured = Export().edit("landing", BUNDLE_FILE, restate(maturity="predicted")).folders()
        self.assertEqual(codes(*matured), {"bundle-restyles", "view-diverges"})
        for section, change in {
            "pulse": lambda b: b["pulses"][0].update(headline="Everything shipped"),
            "change": lambda b: b["change"].update(title="A tidier change"),
            "goal": lambda b: b["info"]["goals"][0]["compass"].update(forecast="Tomorrow"),
            "agents": lambda b: b["info"]["agents"].pop(),
        }.items():
            with self.subTest(section):
                self.assertEqual(codes(*Export().edit("landing", BUNDLE_FILE, change).folders()), {"bundle-restyles"})

    def test_the_bundle_draws_the_worlds_links(self):
        def link(world):
            records = [n["id"] for n in world["neighborhoods"][0]["nodes"]]
            world["neighborhoods"][0]["edges"].append([records[0], records[-1]])

        self.assertEqual(codes(*Export().edit_world(link).folders()), {"bundle-relinks"})
        unlinked = Export().edit_world(lambda w: w["neighborhoods"][0]["edges"].pop())
        self.assertEqual(codes(*unlinked.folders()), {"bundle-relinks"})

        def retype(bundle):
            next(e for e in bundle["info"]["edges"] if e["kind"] == "bridge").update(type="invented-binding")

        self.assertEqual(codes(*Export().edit("landing", BUNDLE_FILE, retype).folders()), {"bundle-restyles"})

    def test_an_unreadable_world_fails_closed(self):
        export = Export()
        export.landing[WORLD_FILE] = export.product[WORLD_FILE] = b"[]\n"
        self.assertEqual(codes(*export.folders()), {"world-malformed"})


class AnchorTest(unittest.TestCase):
    def test_the_published_bundle_is_anchored(self):
        self.assertEqual(anchor_smells(read(bundle_document())), ())

    def test_paths_run_between_the_marks_they_join(self):
        moved = anchor_codes(lambda b: node(b, "ledger-settlement/ledger-append-invariant").update(x=470))
        self.assertIn("path-detached", moved)
        self.assertEqual(anchor_codes(lambda b: b["task"]["links"][0].update(d="M0,0Q1,1 2,2")), {"path-detached"})
        self.assertEqual(anchor_codes(lambda b: b["task"]["links"][0].update(to="nowhere")), {"path-detached"})

    def test_records_and_agents_stay_in_their_neighborhood(self):
        self.assertIn("mark-astray", anchor_codes(lambda b: node(b, "ledger-settlement/ledger-append-invariant").update(x=900)))
        self.assertEqual(anchor_codes(lambda b: b["info"]["agents"][0].update(x=1000, y=700)), {"mark-astray"})

    def test_a_hop_follows_a_bridge_out_of_its_home(self):
        def hop(bridge_id):
            def change(bundle):
                bridge = next(e for e in bundle["info"]["edges"] if e.get("id") == bridge_id)
                agent = next(a for a in bundle["info"]["agents"] if a["hop"])
                agent["hop"].update(bridge=bridge_id, d=bridge["d"])
            return change

        self.assertEqual(anchor_codes(hop("bridge-4")), {"mark-astray"})
        self.assertEqual(anchor_codes(lambda b: next(a for a in b["info"]["agents"] if a["hop"])["hop"].update(bridge="bridge-9")), {"path-detached"})
        self.assertEqual(anchor_codes(lambda b: next(a for a in b["info"]["agents"] if a["hop"])["hop"].update(d="M0,0L10,10")), {"path-detached"})

    def test_heat_sits_on_its_records(self):
        self.assertEqual(anchor_codes(lambda b: b["heat"]["debt"]["info"][0].update(x=10)), {"heat-detached"})
        self.assertEqual(anchor_codes(lambda b: b["heat"]["debt"]["task"][0].update(x=1190, y=10)), {"heat-detached"})
        self.assertEqual(anchor_codes(lambda b: b["heat"]["debt"]["info"][0].update(at="nowhere/record")), {"heat-detached", "view-diverges"})

    def test_the_task_view_lights_the_information_views_heat(self):
        def invert(bundle):
            for spot in bundle["heat"]["activity"]["task"]:
                spot["level"] = "cool" if spot["level"] == "hot" else "hot"

        def invent(bundle):
            task = next(t for t in bundle["task"]["tasks"] if t["advances"] not in {s["at"] for s in bundle["heat"]["activity"]["info"]})
            bundle["heat"]["activity"]["task"].append({"at": task["advances"], "level": "hot", "r": 54, "x": task["x"], "y": task["y"]})

        def elsewhere(bundle):
            spot = bundle["heat"]["activity"]["task"][0]
            worked = next(t["objective"] for t in bundle["task"]["tasks"] if t["advances"] == spot["at"])
            other = next(o for o in bundle["task"]["objectives"] if o["id"] != worked)
            spot.update(x=other["x"], y=other["y"])

        self.assertEqual(anchor_codes(invert), {"view-diverges"})
        self.assertEqual(anchor_codes(lambda b: b["heat"]["activity"].update(task=[])), {"view-diverges"})
        self.assertEqual(anchor_codes(invent), {"view-diverges"})
        self.assertEqual(anchor_codes(elsewhere), {"heat-detached", "view-diverges"})

    def test_the_bundle_draws_each_edge_and_zone_once(self):
        def edge_twice(bundle):
            bundle["info"]["edges"].append(dict(next(e for e in bundle["info"]["edges"] if e["kind"] == "internal")))

        def internal_under_bridge(bundle):
            bridge = next(e for e in bundle["info"]["edges"] if e["kind"] == "bridge")
            bundle["info"]["edges"].insert(0, {"from": bridge["from"], "to": bridge["to"], "kind": "internal", "d": bridge["d"]})

        self.assertEqual(codes(*Export().edit("landing", BUNDLE_FILE, edge_twice).folders()), {"bundle-relinks"})
        self.assertEqual(codes(*Export().edit("landing", BUNDLE_FILE, internal_under_bridge).folders()), {"bundle-relinks"})
        zone_twice = Export().edit("landing", BUNDLE_FILE, lambda b: b["info"]["zones"].append(dict(b["info"]["zones"][0])))
        self.assertEqual(codes(*zone_twice.folders()), {"bundle-invents"})

    def test_the_task_view_shows_the_records_as_they_are(self):
        self.assertEqual(anchor_codes(lambda b: b["task"]["tasks"][0].update(maturity="revised")), {"view-diverges"})
        self.assertEqual(anchor_codes(lambda b: b["task"]["tasks"][0].update(objective="elsewhere")), {"view-diverges"})
        self.assertEqual(anchor_codes(lambda b: b["task"]["shared"][0].update(bridge="bridge-4")), {"view-diverges"})

    def test_zones_stand_for_drawn_edges_inside_their_spans(self):
        def invent(bundle):
            zone = bundle["info"]["zones"][0]
            zone["edges"].append([zone["members"][-1], zone["members"][-2]])

        self.assertEqual(anchor_codes(invent), {"zone-invents-edge"})
        stray = next(n["id"] for n in bundle_document()["info"]["nodes"] if n["neighborhood"] == "pricing-packaging-evidence")
        self.assertEqual(anchor_codes(lambda b: b["info"]["zones"][0]["members"].append(stray)), {"zone-detached"})

    def test_every_neighborhood_has_a_camera_and_the_replay_names_what_it_moves(self):
        self.assertEqual(anchor_codes(lambda b: b["info"]["cameras"].pop("ledger-settlement")), {"camera-missing"})
        self.assertEqual(anchor_codes(lambda b: node(b, "ledger-settlement/ledger-append-invariant").update(merged=True)), {"replay-detached"})
        self.assertEqual(anchor_codes(lambda b: b["replay"].update(merge=None)), {"replay-detached"})
        self.assertEqual(anchor_codes(lambda b: b["replay"]["split"].update(**{"from": "nowhere"})), {"replay-detached"})


class ReadTest(unittest.TestCase):
    def test_bundles_are_read_strictly(self):
        for name, change in {
            "relative path": lambda b: b["info"]["edges"][0].update(d="m0,0l10,10"),
            "maturity": lambda b: b["info"]["nodes"][0].update(maturity="ripe"),
            "viewport": lambda b: b["viewport"].update(w=0),
            "world digest": lambda b: b["world"].update(sha256="abc"),
            "two marks one id": lambda b: b["info"]["goals"][0].update(id=b["info"]["nodes"][0]["id"]),
            "heat level": lambda b: b["heat"]["debt"]["info"][0].update(level="warm"),
        }.items():
            document = bundle_document()
            change(document)
            with self.subTest(name), self.assertRaises(CaptureBundleError):
                read(document)
        with self.assertRaises(CaptureBundleError):
            read_bundle(b"not json")

    def test_paths_are_read_as_the_points_they_pass(self):
        self.assertEqual(path_points("M1,2Q3,4 5,6L7,8A9,9 0 1 0 10,11Z"), ((1, 2), (5, 6), (7, 8), (10, 11)))
        self.assertEqual(path_points("M0,0 1,1 2,2"), ((0, 0), (1, 1), (2, 2)))
        for bad in ("L0,0", "M0,0 l1,1", "M0,0Q1,1", "M0,0 x"):
            with self.subTest(bad), self.assertRaises(ValueError):
                path_points(bad)


class RenderTest(unittest.TestCase):
    def setUp(self):
        self.bundle = read(bundle_document())

    def render(self, view="info", change=None, **options):
        document = scene_document(self.bundle, view, **options)
        if change:
            change(document)
        return {s.code for s in landing_render_smells(self.bundle, [encode(document)])}

    def test_a_landing_that_draws_the_bundle_matches_it_at_any_scale(self):
        self.assertEqual(self.render("info"), set())
        self.assertEqual(self.render("task"), set())
        self.assertEqual(self.render("info", scale=1.6), set())

    def test_a_landing_that_moves_drops_or_restyles_marks_diverges(self):
        goal = self.bundle.goals[0].goal_id

        def move(document):
            next(n for n in document["nodes"] if n["id"] == goal)["box"][0] = 600

        self.assertEqual(self.render(change=move), {"layout-diverges"})
        self.assertEqual(self.render(change=lambda d: d["nodes"].pop()), {"scene-diverges"})
        self.assertEqual(self.render(change=lambda d: d["nodes"][5].update(maturity="revised")), {"scene-diverges"})

    def test_renders_are_read_strictly(self):
        self.assertEqual(self.render(change=lambda d: d.update(view="change")), {"render-view-unknown"})
        self.assertEqual({s.code for s in landing_render_smells(self.bundle, [b"{}"])}, {"render-malformed"})
        export = Export()
        landing, product = export.folders()
        drawn = encode(scene_document(self.bundle, "task"))
        self.assertEqual(codes(landing, product, renders=[drawn]), set())
        self.assertEqual(json.loads(drawn)["view"], "task")

    def test_bundle_scene_carries_apex_goal_and_checks_render_parity(self):
        doc = bundle_document()
        doc["info"]["goals"][0]["apex"] = True
        apex_bundle = read(doc)
        apex_id = apex_bundle.goals[0].goal_id
        other_id = apex_bundle.goals[1].goal_id
        matching = scene_document(apex_bundle, "info")
        self.assertTrue(next(n for n in matching["nodes"] if n["id"] == apex_id).get("apex"))
        self.assertEqual({s.code for s in landing_render_smells(apex_bundle, [encode(matching)])}, set())

        # Marking a non-apex goal as apex fails parity.
        wrong_apex = scene_document(apex_bundle, "info")
        for node in wrong_apex["nodes"]:
            if node["id"] == apex_id:
                node.pop("apex", None)
            elif node["id"] == other_id:
                node["apex"] = True
        self.assertEqual({s.code for s in landing_render_smells(apex_bundle, [encode(wrong_apex)])}, {"scene-diverges"})

    def test_published_specimen_avoids_stale_static_spec_labels(self):
        import re

        landing, product = Export().folders(repin=False)
        for label, raw in (
            ("landing/world.json", landing[WORLD_FILE]),
            ("product/world.json", product[WORLD_FILE]),
            ("landing/capture-bundle.json", landing[BUNDLE_FILE]),
        ):
            text = raw.decode("utf-8")
            self.assertIsNone(re.search(r"\bspec\b", text, re.IGNORECASE), label)
        receipt_node = node(bundle_document(), "surface-design-and-receipts/receipt-hash-binding")
        self.assertEqual(receipt_node["label"], "Cryptographic receipt binding contract")


if __name__ == "__main__":
    unittest.main()
