import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from capture_bundle_fixture import ROOT, Export, bundle_document, context, encode, load, raw, read, scene_document
from delivery_win_fixture import attest, delivered, export_with, forecast, proof_context, replay
from windrow_tenant import REJECTED_PRODUCTS, RETIRED_PRODUCTS

from products_capture_bundle import BUNDLE_FILE, GUIDE_FILE, WORLD_FILE
from products_capture_qualification import REPORT_FORMAT, SECTIONS, main, qualify_export

REPO = Path(__file__).resolve().parents[1]
RUNNER = REPO / "products_capture_qualification.py"
LIBRARY = (
    "products_capture_bundle.py", "products_frontier_goals.py", "products_bundle_guide.py", "products_capture_qualification.py",
    "products_capture_export.py",
    "products_delivery_wins.py", "products_delivery_measure.py", "products_delivery_fields.py",
    "products_delivery_evidence.py", "products_delivery_moment.py", "products_claim_wording.py",
)
UNBACKED = {"leaf-view-unbacked", "leaf-overlay-unbacked"}
# A console child of a process with no console of its own opens a window on Windows; ask for none.
CREATE_NO_WINDOW = 0x08000000


def observed(session: bytes):
    observation = load("tour-session-observations.json")[0]
    return {observation["capture_sha256"]: observation}.get


def example(**options):
    proof = proof_context()
    pulses = [delivered(), forecast()]
    for pulse in pulses:
        attest(pulse, proof)
    landing, product = export_with(pulses).folders()
    return qualify_export(landing, product, context(), delivery_proof=proof, **replay(landing[GUIDE_FILE]), **options)


def section_codes(result):
    return {name: {s.code for s in smells} for name, smells in result.sections.items()}


def arguments(*extra, session=True):
    found = ["--landing", str(ROOT / "landing"), "--product", str(ROOT / "product"), "--tenant-records", str(ROOT / "tenant-records.json")]
    if session:
        found += ["--session", str(ROOT / "tour-session.json"), "--session-observations", str(ROOT / "tour-session-observations.json")]
    return [*found, *extra]


def run_main(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        status = main(argv)
    return status, out.getvalue(), err.getvalue()


class QualifyTest(unittest.TestCase):
    def test_the_published_export_has_parity_but_the_pulses_are_historical(self):
        landing, product = Export().folders(repin=False)
        session = raw("tour-session.json")
        result = qualify_export(landing, product, context(), sessions=[session], oracle=observed(session))
        self.assertFalse(result.passed)
        self.assertEqual(section_codes(result), {"parity": set(), "tour": UNBACKED, "frontier": set()})
        report = result.report()
        self.assertEqual((report["format"], tuple(report["sections"])), (REPORT_FORMAT, SECTIONS))
        self.assertEqual(report["landing_sha256"][BUNDLE_FILE], "561d55f3dc1eacddcb4aa3d6e9ac5392dd0b3f8a7bbc6d7eb0fff476d12dc581")
        self.assertEqual(report["evidence"], {"product_export": True, "tree": "site", "sessions": 1, "renders": 0})
        self.assertTrue(example().passed)

    def test_without_a_recorded_session_the_tour_is_unqualified(self):
        landing, product = Export().folders()
        result = qualify_export(landing, product, context())
        self.assertEqual(section_codes(result), {"parity": set(), "tour": UNBACKED | {"session-missing"}, "frontier": set()})

    def test_measured_renders_join_parity(self):
        bundle = read(bundle_document())
        drawn = [encode(scene_document(bundle, "info")), encode(scene_document(bundle, "task", scale=2))]
        self.assertTrue(example(renders=drawn).passed)
        moved = scene_document(bundle, "info")
        moved["nodes"][0]["box"][0] += 200
        self.assertEqual(section_codes(example(renders=[encode(moved)]))["parity"], {"layout-diverges"})

    def test_every_section_fails_closed_on_an_unreadable_export(self):
        export = Export()
        export.landing[BUNDLE_FILE] = b"not json\n"
        landing, product = export.folders(follow_world=False)
        found = section_codes(qualify_export(landing, product, context(), sessions=[raw("tour-session.json")], oracle=observed(b"")))
        self.assertEqual(found, {"parity": {"bundle-malformed"}, "tour": {"bundle-unread"}, "frontier": {"bundle-unread"}})
        export = Export()
        del export.landing[GUIDE_FILE]
        found = section_codes(qualify_export(*export.folders(), context()))
        self.assertEqual(found, {"parity": {"file-missing"}, "tour": {"guide-malformed"}, "frontier": set()})

    def test_the_sections_report_their_own_failures(self):
        def centre(document):
            document["info"]["goals"][0].update(x=600, y=380)

        landing, product = Export().edit("landing", BUNDLE_FILE, centre).folders()
        session = raw("tour-session.json")
        found = section_codes(qualify_export(landing, product, context(), sessions=[session], oracle=observed(session)))
        self.assertIn("objective-center-pinned", found["frontier"])
        self.assertEqual(found["tour"], UNBACKED)


class RunnerTest(unittest.TestCase):
    def test_the_runner_reports_the_published_exports_unbacked_stops(self):
        status, out, err = run_main(arguments())
        self.assertEqual((status, err), (0, ""))
        report = json.loads(out)
        self.assertFalse(report["passed"])
        self.assertEqual({s["code"] for s in report["sections"]["tour"]["smells"]}, UNBACKED)
        self.assertTrue(report["sections"]["parity"]["passed"])

    def test_the_runner_is_non_gating_by_default_and_supports_opt_in_fail_on_findings(self):
        status, out, _ = run_main(arguments(session=False))
        report = json.loads(out)
        self.assertEqual(status, 0)
        self.assertEqual({s["code"] for s in report["sections"]["tour"]["smells"]}, UNBACKED | {"session-missing"})
        gated_status, _, _ = run_main(arguments("--fail-on-findings", session=False))
        self.assertEqual(gated_status, 1)

    def test_the_runner_writes_the_report_where_asked(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "report.json"
            status, out, _ = run_main(arguments("--output", str(target)))
            self.assertEqual((status, out), (0, ""))
            self.assertFalse(json.loads(target.read_bytes())["passed"])

    def test_the_runner_reads_renders_and_the_landing_tree(self):
        bundle = read(bundle_document())
        with tempfile.TemporaryDirectory() as folder:
            render = Path(folder) / "info.json"
            render.write_bytes(encode(scene_document(bundle, "info")))
            status, out, _ = run_main(arguments("--render", str(render), "--tree", "console"))
        report = json.loads(out)
        self.assertEqual(status, 0)
        self.assertEqual(report["evidence"]["renders"], 1)
        self.assertTrue(report["sections"]["parity"]["passed"])
        self.assertIn("session-off-tree", {s["code"] for s in report["sections"]["tour"]["smells"]})

    def test_unreadable_arguments_exit_two(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stopped:
            main(["--landing", str(ROOT / "landing")])
        self.assertEqual(stopped.exception.code, 2)
        status, _, err = run_main(["--landing", str(ROOT / "missing"), "--tenant-records", str(ROOT / "tenant-records.json")])
        self.assertEqual(status, 2)
        self.assertTrue(err.startswith("error:"))
        with tempfile.TemporaryDirectory() as folder:
            records = Path(folder) / "records.json"
            records.write_text(json.dumps([{"kind": "products-living-product", "content": {"format": "products-living-product/1"}}]))
            status, _, err = run_main(["--landing", str(ROOT / "landing"), "--tenant-records", str(records)])
        self.assertEqual(status, 2)

    def test_the_runner_is_executable_as_a_program(self):
        flags = CREATE_NO_WINDOW if os.name == "nt" else 0
        done = subprocess.run(
            [sys.executable, str(RUNNER), *arguments()], capture_output=True, cwd=REPO, timeout=120,
            creationflags=flags, check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr.decode(errors="replace"))
        self.assertTrue(json.loads(done.stdout)["sections"]["parity"]["passed"])


class TenantAgnosticTest(unittest.TestCase):
    def test_the_library_names_no_tenant(self):
        guide, world = load("landing", GUIDE_FILE), load("landing", WORLD_FILE)
        names = {guide["names"]["product"], guide["names"]["maker"], world["format"].split("-")[0]}
        names |= set(RETIRED_PRODUCTS) | set(REJECTED_PRODUCTS)
        for module in LIBRARY:
            text = (REPO / module).read_text(encoding="utf-8").casefold()
            with self.subTest(module):
                self.assertEqual([n for n in sorted(names) if n.casefold() in text], [])


if __name__ == "__main__":
    unittest.main()
