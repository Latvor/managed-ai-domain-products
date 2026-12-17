"""Exercise the first-visitor validity gates and the observer's release boundary."""

from copy import deepcopy
from hashlib import sha256
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import socket
import ssl
import subprocess
from tempfile import TemporaryDirectory

from synthetic_fixture_data import NON_GLOBAL_IPV6_URL, VISITOR_EMAIL
from threading import Thread
import unittest
from unittest.mock import patch

from products_first_visitor_reading import ReadingError, check_served, coder_packet, validate


ROOT = Path(__file__).resolve().parents[1]
SEALED = "2026-01-01T08:59:00Z"
CONSENT = "2026-01-01T09:00:00Z"
IN_VIEW = "2026-01-01T09:01:00Z"
PRESS = "2026-01-01T09:02:00Z"
CHANGED = "2026-01-01T09:02:01Z"
SAFARI = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 "
          "(KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1")

# Portable excerpt of the procedure. CI can also supply the full reference record.
PROCEDURE = {
    "S1": ("Unguided scroll, the naive exposure, once per person. Prompt verbatim: 'Here is a web page. "
           "Look at it however you would if you came across it, and tell me when you are done.' "
           "No word about pictures, motion, presses or change. The observer is silent. Record the "
           "scroll trace, stops (dwell ≥ 1.5 s), each played picture's in-view, run-requested, "
           "run-playable and pressed times, and spontaneous words verbatim."),
    "S2": ("One played press at real speed, on the first pre-registered played picture that S1 did not "
           "press. Prompt verbatim: 'Please press the words above this picture, and watch.' Then "
           "'What changed?' Then 'Point at what told you.' Nothing else is asked. Record press time, "
           "first changed frame, the time the words are whole, the verbatim answer and where they pointed."),
}


def procedure_prompts(procedure):
    s1 = re.search(r"Prompt verbatim: '([^']+)'", procedure["S1"]).group(1)
    s2 = re.search(r"Prompt verbatim: '([^']+)' Then '([^']+)' Then '([^']+)'", procedure["S2"]).groups()
    return (s1, *s2)


def row(cell_id, condition, *, status="not-run", **fields):
    return {"cell_id": cell_id, "condition": condition, "status": status, "variant": "live",
            "reason": "Participant unavailable" if status != "run" else "", **fields}


def session():
    s1_prompt, press_prompt, question, point_prompt = procedure_prompts(PROCEDURE)
    device = {"model": "Test phone", "os": "iOS 18", "browser": "Safari", "browser_version": "18.0",
              "user_agent": SAFARI, "viewport_css": "390x844", "dpr": 3, "input": "touch", "actual_hardware": True}
    s1 = {"prompt_verbatim": s1_prompt, "duration_s": 27, "scroll": [{"y": 140, "at": IN_VIEW}],
          "stops": [{"y": 140, "dwell_s": 1.5, "at": IN_VIEW}], "spontaneous_words": ["I saw the first panel."],
          "pictures": [{"pic_id": "stage-1", "in_view_at": IN_VIEW, "run_requested_at": IN_VIEW,
                        "run_playable_at": IN_VIEW, "pressed": False, "pressed_at": None}]}
    s2 = {"pic_id": "stage-1", "prompt_verbatim": press_prompt, "question_verbatim": question,
          "point_prompt_verbatim": point_prompt, "press_at": PRESS, "first_changed_frame_at": CHANGED,
          "words_whole_at": CHANGED, "answer_verbatim": "The title appeared.", "pointed_at": "The title above the card."}
    return {
        "format": "first-visitor-reading/1", "session_id": "fixture-session",
        "participant_id": "a2664f2b-94de-4f9d-b22a-cffe4ea72667", "consent_at": CONSENT,
        "screening": {"never_seen": True, "staff": False, "model": False},
        "build": {"label": "candidate", "manifest_sha256": "a" * 64, "served_host_class": "release",
                  "base_url": "https://release.example/story/", "fv1_mismatches": 0},
        "code_key_sha256": "b" * 64, "code_key_sealed_at": SEALED,
        "control": {"index_sha256_before": "c" * 64, "index_sha256_after": "c" * 64},
        "cells": [
            row("C1", "phone", status="run", naive=True, operator_run=False, device=device, s1=s1, s2=s2),
            row("C2", "Safari"), row("C3", "screen reader"), row("C4", "slow line"),
            row("C5", "phone control"), row("C6", "desk control"),
            row("C7", "unobserved arms", arms={
                name: {"status": "not-run", "reason": "Untested"} for name in
                ("seventh picture", "1280x720", "360x800", "motion turned down")
            }),
        ],
        "codes": [{"coder": "coder-1", "cell_id": "C1", "code": "C-APP"},
                  {"coder": "coder-2", "cell_id": "C1", "code": "C-APP"}],
        "kappa": 0.8,
    }


def device_run(record, index, **fields):
    device = deepcopy(record["cells"][0]["device"])
    record["cells"][index].update(status="run", naive=False, operator_run=True, device=device, **fields)
    return record["cells"][index]


class RecordTests(unittest.TestCase):
    def assert_gate(self, expected, record, match=""):
        with self.assertRaisesRegex(ReadingError, f"^{expected}: .*{match}") as error:
            validate(record)
        self.assertEqual(error.exception.gate, expected)

    def test_complete_valid_record_and_uncoded_observation(self):
        record = session()
        self.assertIsNone(validate(record))
        record["codes"], record["kappa"] = [], None
        record["cells"][0]["device"].update(
            os="Android 15", browser="Chrome", browser_version="142.0.0.0",
            user_agent="Mozilla/5.0 (Linux; Android 15) AppleWebKit/537.36 Chrome/142.0.0.0 Mobile Safari/537.36",
        )
        self.assertIsNone(validate(record))

    def test_all_device_rows_can_carry_separate_evidence(self):
        record = session()
        device_run(record, 1)
        device_run(record, 2, sr={"name": "VoiceOver", "version": "18", "on": True})
        line = {"profile": "L1", "measured_down_kbps": 1597, "measured_up_kbps": 742, "measured_rtt_ms": 155}
        l1 = device_run(record, 3, network=line)
        l2 = deepcopy(l1)
        l2["network"].update(profile="L2", measured_down_kbps=392, measured_up_kbps=390, measured_rtt_ms=405)
        record["cells"].insert(4, l2)
        self.assertIsNone(validate(record))

    def test_tv1_phone_plus_safari_do_not_satisfy_two_rows(self):
        record = session()
        record["cells"][0]["condition"] = "phone + Safari"
        del record["cells"][1]
        self.assert_gate("FV4", record, "separate rows")

    def test_tv2_preset_without_measurements(self):
        record = session()
        device_run(record, 3, network={"profile": "Slow 4G"})
        self.assert_gate("FV4", record, "measured down, up and RTT")

    def test_tv3_leading_s1_invalidates_exposure(self):
        record = session()
        record["cells"][0]["s1"]["prompt_verbatim"] += " Please watch the pictures."
        self.assert_gate("FV2", record, "naive exposure")

    def test_tv4_record_with_development_url(self):
        record = session()
        record["build"]["base_url"] = "http://localhost:8080"
        self.assert_gate("FV1", record)

    def test_tv5_c7_missing_one_arm(self):
        record = session()
        del record["cells"][-1]["arms"]["1280x720"]
        self.assert_gate("FV5", record, "all four")

    def test_tv6_packet_with_embedded_build(self):
        record = session()
        record["coder_packet"] = {"responses": [{"nested": {"build": "control"}}]}
        self.assert_gate("FV6", record, "non-blind")

    def test_tv7_participant_email_anywhere_in_record(self):
        record = session()
        record["screening"]["email"] = VISITOR_EMAIL
        self.assert_gate("FV7", record, "identity")
        record = session()
        record["cells"][0]["s2"]["answer_verbatim"] = f"Contact {VISITOR_EMAIL}."
        self.assert_gate("FV7", record, "email address")

    def test_tv8_operator_run_in_first_visitor_tally(self):
        record = session()
        reader = device_run(record, 2, sr={"name": "VoiceOver", "version": "18", "on": True})
        reader["naive"] = True
        self.assert_gate("FV4", record, "operator_run is never a first-visitor reading")

    def test_screening_and_single_naive_exposure(self):
        for key, invalid in (("never_seen", 1), ("staff", True), ("model", True)):
            with self.subTest(key=key):
                record = session()
                record["screening"][key] = invalid
                self.assert_gate("FV2", record)
        record = session()
        record["cells"][1].update({**deepcopy(record["cells"][0]), "cell_id": "C2"})
        self.assert_gate("FV2", record, "single naive exposure")

    def test_recording_requires_unmixed_variant_and_original_frame_rate(self):
        record = session()
        first = record["cells"][0]
        first.update(variant="recording", capture_fps=30, playback_fps=30)
        self.assertIsNone(validate(record))
        first["playback_fps"] = 24
        self.assert_gate("FV3", record, "capture frame rate")
        first["variant"] = ["recording", "live"]
        self.assert_gate("FV3", record)
        record = session()
        alternate = deepcopy(record["cells"][1])
        alternate["variant"] = "recording"
        record["cells"].append(alternate)
        self.assert_gate("FV3", record, "mix")

    def test_imitation_safari_missing_device_and_unmeasured_network(self):
        record = session()
        safari = device_run(record, 1)
        safari["device"]["user_agent"] = SAFARI.replace("Version/18.0", "CriOS/129.1")
        self.assert_gate("FV4", record, "Safari's own user agent")
        safari["device"]["user_agent"] = SAFARI
        safari["device"]["model"] = ""
        self.assert_gate("FV4", record, "device fields")
        record = session()
        line = {"profile": "L2", "measured_down_kbps": 400, "measured_up_kbps": 400, "measured_rtt_ms": True}
        device_run(record, 3, network=line)
        self.assert_gate("FV4", record, "RTT")

    def test_control_mismatch_and_blank_status_reason(self):
        record = session()
        record["control"]["index_sha256_after"] = "d" * 64
        self.assert_gate("FV5", record, "control index digest")
        record = session()
        record["cells"][-1]["arms"]["360x800"]["reason"] = ""
        self.assert_gate("FV5", record, "reason")

    def test_character_exact_prompts_preseal_and_third_coder(self):
        record = session()
        record["cells"][0]["s2"]["question_verbatim"] = "What changed? "
        self.assert_gate("FV6", record, "fixed prompts")
        record = session()
        record["code_key_sealed_at"] = CONSENT
        self.assert_gate("FV6", record, "seal the code key before consent")
        record = session()
        record["kappa"] = 0.79
        self.assert_gate("FV6", record, "third coder")
        record["codes"].append({"coder": "coder-3", "cell_id": "C1", "code": "C-APP"})
        self.assertIsNone(validate(record))

    def test_s2_targets_the_first_unpressed_picture_and_records_time(self):
        record = session()
        s2 = record["cells"][0]["s2"]
        s2["pic_id"] = "stage-2"
        self.assert_gate("FV6", record, "first pre-registered picture")
        s2["pic_id"] = "stage-1"
        s2["first_changed_frame_at"] = IN_VIEW
        self.assert_gate("FV6", record, "out of order")

    def test_packet_has_only_blind_evidence_at_every_depth(self):
        record = session()
        operator = device_run(record, 3, network={"profile": "L1", "measured_down_kbps": 1600,
                                                 "measured_up_kbps": 750, "measured_rtt_ms": 150})
        operator["s2"] = dict(record["cells"][0]["s2"], answer_verbatim="Operator notes.")
        before = deepcopy(record)
        packet = coder_packet(record)
        self.assertEqual(packet, {"responses": [{"pic_id": "stage-1", "answer_verbatim": "The title appeared.",
                                                "pointed_to": "The title above the card."}]})
        self.assertNotRegex(json.dumps(packet), r'"(?:build|cell_id|condition|device|network|s1|at|\w+_at)"\s*:')
        self.assertEqual(record, before)
        record["coder_packet"] = packet
        self.assertIsNone(validate(record))

    def test_sheet_matches_the_protocol_prompt_bytes(self):
        procedure = PROCEDURE
        if reference := os.environ.get("FIRST_VISITOR_PROTOCOL"):
            source = json.loads(Path(reference).read_bytes())
            procedure = {item["step"]: item["what"] for item in source["content"]["procedure"]}
            self.assertEqual({key: procedure[key] for key in PROCEDURE}, PROCEDURE)
        markup = (ROOT / "examples/first-visitor-reading-sheet.html").read_bytes()
        expected = zip(("s1", "s2-press", "s2-question", "s2-point"), procedure_prompts(procedure), strict=True)
        for id_, prompt in expected:
            with self.subTest(prompt=id_):
                found = re.findall(rb'<blockquote data-prompt="' + id_.encode() + rb'">([^<]*)</blockquote>', markup)
                self.assertEqual(found, [prompt.encode("utf-8")])
        self.assertIsNone(validate(session()))


class ServedBytesTests(unittest.TestCase):
    def test_tv4_insecure_and_local_hosts_are_refused_before_io(self):
        for url in ("http://release.example", "http://localhost:8080", "https://localhost:8080",
                    "https://localhost./story", "https://test.localhost", "https://127.1",
                    "https://[::ffff:127.0.0.1]", "https://dev.release.example", "file:///release"):
            with self.subTest(url=url), self.assertRaisesRegex(ReadingError, "^FV1: (use|a local|a named)"):
                check_served("missing-manifest", url)

    def test_invalid_manifest_is_refused_before_fetching_anything(self):
        digest = "0" * 64
        cases = ("", '{"files":{}}', f'{{"files":{{"index.html":"{digest}","index.html":"{digest}"}}}}',
                 f"{digest}  index.html\n{digest}  index.html\n", f"{digest}  ../index.html",
                 f"{digest}  %2e%2e/index.html", f"{digest}  //other.example/index.html", "f  index.html")
        with TemporaryDirectory() as directory, patch("products_first_visitor_reading.build_opener") as opener:
            manifest = Path(directory) / "manifest"
            for raw in cases:
                with self.subTest(raw=raw), self.assertRaisesRegex(ReadingError, "^FV1:"):
                    manifest.write_text(raw, encoding="utf-8")
                    check_served(manifest, "https://release.example/story/")
            opener.assert_not_called()

    @unittest.skipUnless(shutil.which("openssl"), "openssl is needed for the local HTTPS fixture")
    def test_https_local_copy_detects_one_changed_byte_and_refuses_redirects(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            release = root / "story"
            release.mkdir()
            index = release / "index.html"
            index.write_bytes(b"first visitor")
            (release / "media clip.bin").write_bytes(b"\x00\xff\x01")
            pins = {path.name: sha256(path.read_bytes()).hexdigest() for path in release.iterdir()}
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({"files": [{"path": key, "sha256": pin} for key, pin in pins.items()]}),
                                encoding="utf-8")
            manifest_pin = sha256(manifest.read_bytes()).hexdigest()
            cert, key = root / "fixture.cert", root / "fixture.key"
            subprocess.run(
                ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                 "-subj", "/CN=release.example", "-addext", "subjectAltName=DNS:release.example",
                 "-keyout", str(key), "-out", str(cert)],
                check=True, capture_output=True, timeout=15,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            requests = []

            class Handler(SimpleHTTPRequestHandler):
                def __init__(self, *args, **kwargs):
                    super().__init__(*args, directory=directory, **kwargs)

                def do_GET(self):
                    requests.append(self.path)
                    if self.path == "/story/redirect.html":
                        self.send_response(302)
                        self.send_header("Location", "/story/index.html")
                        self.end_headers()
                        return
                    super().do_GET()

                def log_message(self, format, *args):
                    pass

            server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            server_context.load_cert_chain(cert, key)
            trust = ssl.create_default_context(cafile=str(cert))
            real_lookup = socket.getaddrinfo

            def local_dns(host, *args, **kwargs):
                return real_lookup("127.0.0.1" if host == "release.example" else host, *args, **kwargs)

            with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
                server.socket = server_context.wrap_socket(server.socket, server_side=True)
                worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
                worker.start()
                try:
                    with (patch("socket.getaddrinfo", side_effect=local_dns),
                          patch("ssl._create_default_https_context", return_value=trust)):
                        base = f"https://release.example:{server.server_port}/story"
                        # Default check_served refuses a hostname that resolves to loopback.
                        with self.assertRaisesRegex(ReadingError, "non-public address"):
                            check_served(manifest, base, expected_manifest_sha256=manifest_pin)
                        self.assertEqual(requests, [])
                        with self.assertRaisesRegex(ReadingError, "authorized digest"):
                            check_served(manifest, base, expected_manifest_sha256="0" * 64, allow_local_peer=True)
                        self.assertEqual(requests, [])
                        self.assertEqual(
                            check_served(manifest, base, expected_manifest_sha256=manifest_pin, allow_local_peer=True),
                            0,
                        )
                        self.assertCountEqual(requests, ["/story/index.html", "/story/media%20clip.bin"])
                        index.write_bytes(b"first visitoR")
                        self.assertEqual(check_served(manifest, base, allow_local_peer=True), 1)
                        manifest.write_text(f"{sha256(index.read_bytes()).hexdigest()}  redirect.html\n", encoding="utf-8")
                        requests.clear()
                        self.assertEqual(check_served(manifest, base, allow_local_peer=True), 1)
                        self.assertEqual(requests, ["/story/redirect.html"])
                finally:
                    server.shutdown()
                    worker.join()

    def test_fv1_rejects_lan_cgnat_non_global_ipv6_wildcard_dns_and_falsy_c7_s2_presence(self):
        # 1) Non-public IPs, numeric shorthand, and wildcard dev DNS must fail FV1.
        for bad_url in (
            "https://192.168.1.10/story/",
            "https://10.0.0.5/",
            NON_GLOBAL_IPV6_URL,
            "https://100.64.0.1/",
            "https://127.0.0.1.nip.io/story/",
            "https://localtest.me/",
            "https://1/",
        ):
            rec = session()
            rec["build"]["base_url"] = bad_url
            with self.subTest(bad_url=bad_url), self.assertRaises(ReadingError) as caught:
                validate(rec)
            self.assertEqual(caught.exception.gate, "FV1")

        # 2) Falsy non-null s2 on a C7 row or s1={} on an unrun row must raise FV4 (never crash coder_packet).
        for falsy_val in ({}, [], "", 0, False):
            rec = session()
            rec["codes"] = []
            rec["kappa"] = None
            c7 = next(c for c in rec["cells"] if c["cell_id"] == "C7")
            c7["status"] = "run"
            c7["s2"] = falsy_val
            with self.subTest(falsy_val=falsy_val), self.assertRaises(ReadingError) as caught:
                validate(rec)
            self.assertEqual(caught.exception.gate, "FV4")

        unrun_s1 = session()
        c2 = next(c for c in unrun_s1["cells"] if c["cell_id"] == "C2")
        c2["s1"] = {}
        with self.assertRaises(ReadingError) as caught:
            validate(unrun_s1)
        self.assertEqual(caught.exception.gate, "FV4")
