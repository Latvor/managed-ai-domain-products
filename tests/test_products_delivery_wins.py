import contextlib
import io
import json
import re
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from capture_bundle_fixture import Export, bundle_document, context, digest, raw, read
from delivery_win_fixture import (
    DOMAIN, WINDOW, attest, delivered, export_with, forecast, landed, proof_context, renamed_context, replay,
)
from managed_ai_information.core.wire_values import encode as wire_encode

from products_bundle_guide import guide_smells
from products_capture_bundle import BUNDLE_FILE, GUIDE_FILE, WORLD_FILE, read_bundle
from products_capture_qualification import main, qualify_export
from products_delivery_wins import delivery_win_smells, qualify_pulse
from products_settings_copy_gate import DEFAULT_LB5_PATTERNS

_FROZEN_SHA = "2ec7ffca316283a5ed1939970ff533e02b21b704d0b146d7ab7ef4f9c1c69dd4"
_ANCHOR_PIN = {"win-anchor-missing", "win-source-unpinned"}
_ORACLE = (
    _ANCHOR_PIN | {"win-measure-missing"},
    _ANCHOR_PIN | {"win-before-missing"},
    _ANCHOR_PIN | {"win-measure-missing"},
    _ANCHOR_PIN | {"win-measure-missing"},
    _ANCHOR_PIN | {"anticipation-uncountable", "anticipation-worded-as-observed"},
    _ANCHOR_PIN | {"anticipation-uncountable"},
)


def codes(result):
    return {smell.code for smell in result.smells}


def ratio(*, before=40, after=20, deterministic=True, stat="p95", n=10, better="lower", **extras):
    return {
        "kind": "ratio", "metric": "load time", "unit": "ms", "better": better, "stat": stat,
        "before": before, "after": after, "n_before": n, "n_after": n, "deterministic": deterministic,
        "window": WINDOW.copy(), **extras,
    }


class PulseRulesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle = read(bundle_document())

    def qualified(self, pulse):
        proof = proof_context()
        attest(pulse, proof)
        if pulse.get("moment", {}).get("state") == "landed" and "verification" in pulse["moment"]:
            attest(pulse, proof, verification=True, ordinal=2)
        return qualify_pulse(self.bundle.marks, pulse, proof)

    def test_the_frozen_bytes_match_all_six_ordered_sets(self):
        data = raw("landing", BUNDLE_FILE)
        self.assertEqual(digest(data), _FROZEN_SHA)
        bundle = read_bundle(data)
        self.assertEqual(len(bundle.content["pulses"]), 6)
        findings = delivery_win_smells(bundle)
        self.assertEqual(findings, tuple(sorted(findings)))
        self.assertEqual(tuple({s.code for s in findings if s.route == f"pulses[{i}]"} for i in range(6)), _ORACLE)

    def test_invented_legacy_twins_are_independent_of_their_names(self):
        bad = [
            {"kind": "shipped_outcome", "chip": "Checks done"},
            {"kind": "shipped_outcome", "chip": "50 ms faster"},
            {"kind": "rising_health_delta", "chip": "+9 points"},
            {"kind": "rising_health_delta", "chip": "-8 points"},
            {"kind": "outer_frontier_anticipation", "chip": "A check left", "modality": "observed"},
            {"kind": "outer_frontier_anticipation", "headline": "Live API limits are in view"},
        ]
        clean = [
            delivered(), delivered(measure=ratio(), chip="2x faster"),
            delivered(measure={"kind": "delta", "metric": "health", "unit": "point", "better": "higher",
                               "before": 60, "after": 69, "scale_min": 0, "scale_max": 100}, chip="+9 points"),
            delivered(measure={"kind": "delta", "metric": "heat", "unit": "point", "better": "lower",
                               "before": 60, "after": 52, "scale_min": 0, "scale_max": 100}, chip="-8 points"),
            forecast(), forecast(),
        ]
        for i, (legacy, repaired, expected) in enumerate(zip(bad, clean, _ORACLE)):
            with self.subTest(case=i):
                for key in ("one", "two"):
                    self.assertEqual(codes(qualify_pulse(self.bundle.marks, dict(legacy, id=key))), expected)
                self.assertEqual(self.qualified(repaired).smells, ())

    def test_each_remaining_legacy_rule_has_a_failing_and_repaired_twin(self):
        pairs = [
            ("win-below-floor", delivered(measure=ratio(before=20.2), chip="1% faster"),
             delivered(measure=ratio(before=22), chip="10% faster")),
            ("win-peak-unmarked", delivered(measure=ratio(stat="peak"), chip="2x faster"),
             delivered(measure=ratio(stat="peak"), chip="2x faster at peak")),
            ("win-stat-misprinted", delivered(measure=ratio(), chip="3x faster"),
             delivered(measure=ratio(), chip="2x faster")),
            ("win-promise", delivered(headline="You will pass the test"), delivered()),
            ("anticipation-countdown", forecast(chip="1 of 3 checks left in 20 seconds"), forecast()),
        ]
        for expected, bad, fixed in pairs:
            with self.subTest(code=expected):
                self.assertEqual(codes(self.qualified(bad)), {expected})
                self.assertEqual(self.qualified(fixed).smells, ())
        bad, fixed = forecast(), forecast()
        bad["measure"]["remaining"] = ["one", "one"]
        proof = proof_context()
        attest(bad, proof, omit_scope=True)
        self.assertEqual(codes(qualify_pulse(self.bundle.marks, bad, proof)), {"anticipation-scope-unbalanced"})
        self.assertEqual(self.qualified(fixed).smells, ())

    def test_moment_twins_have_one_behavioral_finding_each(self):
        verifying = {"origin": "delivery", "state": "verifying", "entry": "static",
                     "status_copy": "1 of 2 checks", "verification": {"status": "pending", "passed": 1, "total": 2}}
        cru = {"origin": "cru", "state": "approaching", "entry": "reveal", "status_copy": "See the update."}
        pairs = [
            ("moment-landed-unverified", landed(delivered()), landed(delivered())),
            ("moment-verify-uncountable", delivered(moment={**verifying, "status_copy": "2 of 2 checks"}),
             delivered(moment=deepcopy(verifying))),
            ("moment-copy-premature", delivered(moment={**verifying, "status_copy": "Live. 1 of 2 checks."}),
             delivered(moment=deepcopy(verifying))),
            ("moment-capability-bursts", delivered(moment={**cru, "entry": "burst"}), delivered(moment=cru)),
        ]
        del pairs[0][1]["moment"]["verification"]
        for expected, bad, fixed in pairs:
            with self.subTest(code=expected):
                self.assertEqual(codes(self.qualified(bad)), {expected})
                self.assertEqual(self.qualified(fixed).smells, ())

    def test_ratio_copy_uses_primary_stat_samples_bounds_rounding_and_direction(self):
        examples = [
            (ratio(before=39, after=20), "2x faster", None),
            (ratio(before=38.6, after=20), "2x faster", "win-stat-misprinted"),
            (ratio(n=4, deterministic=False), "2x faster at p95 (n = 4)", "win-stat-misprinted"),
            (ratio(n=5, deterministic=False), "2x faster at p95 (n = 5)", None),
            (ratio(n=5, deterministic=False), "2x faster", "win-stat-misprinted"),
            (ratio(n=1), "2x faster", None),
            (ratio(better="higher", before=20, after=40), "2x more", None),
            (ratio(better="higher", before=20, after=40), "2x faster", "win-stat-misprinted"),
            (ratio(ci95=[1.4, 2.3]), "At least 40% faster", None),
            (ratio(ci95=[1.4, 2.3]), "2x faster", "win-stat-misprinted"),
            (ratio(ci95=[1.01, 2.3]), "At least 1% faster", "win-below-floor"),
            (ratio(primary_stat="p50"), "2x faster", "win-measure-missing"),
            (ratio(statistics={"p50": {"before": 100, "after": 20}, "p95": {"before": 40, "after": 20}}),
             "2x faster", None),
            (ratio(before=100, stat="p50", statistics={"p50": {"before": 100, "after": 20}, "p95": {"before": 40, "after": 20}}),
             "5x faster", "win-measure-missing"),
            (ratio(before=100, stat="p50", primary_stat="p50",
                   statistics={"p50": {"before": 100, "after": 20}, "p95": {"before": 40, "after": 20}}),
             "5x faster", None),
            (ratio(), "2x faster at p50", "win-stat-misprinted"),
            (ratio(), "2x faster in MB", "win-stat-misprinted"),
            (ratio(), "1x faster, batch 2", "win-stat-misprinted"),
            (ratio(), "2x faster, 4x faster", "win-stat-misprinted"),
        ]
        for measure, chip, expected in examples:
            with self.subTest(measure=measure, chip=chip):
                self.assertEqual(codes(self.qualified(delivered(measure=measure, chip=chip))),
                                 {expected} if expected else set())

    def test_malformed_values_do_not_raise_or_gain_backing(self):
        samples = [
            ({"measure": ratio(before=True)}, "win-measure-missing"),
            ({"measure": ratio(after=float("nan"))}, "win-measure-missing"),
            ({"measure": ratio(window={"start": "2026-01-01", "end": "2026-01-02"})}, "win-measure-missing"),
            ({"measure": {"kind": []}}, "win-measure-missing"),
            ({"source": {"edition": True}}, "win-source-unpinned"),
            ({"chip": []}, "win-copy-malformed"),
            ({"summary_for_people": "A digest is here."}, "win-summary-malformed"),
            ({"anchor": {"view": [], "mark_id": "test"}}, "win-anchor-missing"),
        ]
        for updates, expected in samples:
            with self.subTest(field=tuple(updates)):
                result = qualify_pulse(self.bundle.marks, delivered(**updates))
                self.assertIn(expected, codes(result))
                self.assertFalse(result.backs_guide)
                self.assertIsNone(result.event_bytes)

    def test_kernel_qualifies_with_io_disabled(self):
        proof, pulse = proof_context(), landed(delivered())
        attest(pulse, proof)
        attest(pulse, proof, verification=True, ordinal=2)
        with contextlib.ExitStack() as stack:
            for name in ("builtins.open", "os.open", "pathlib.Path.open", "socket.socket", "subprocess.Popen", "time.time"):
                stack.enter_context(patch(name, side_effect=AssertionError(name)))
            self.assertEqual(qualify_pulse(self.bundle.marks, pulse, proof).smells, ())


class CaptureConsumerTest(unittest.TestCase):
    def report(self, rows, proof, *, scope=None):
        landing, product = export_with(rows, scope).folders()
        tenant = renamed_context(scope) if scope is not None else context()
        result = qualify_export(landing, product, tenant, **replay(landing[GUIDE_FILE], scope=scope), delivery_proof=proof)
        self.assertEqual(result.sections["parity"], ())
        self.assertEqual(result.sections["frontier"], ())
        self.assertEqual(guide_smells(
            landing[GUIDE_FILE], read_bundle(landing[BUNDLE_FILE]), tenant,
            world=json.loads(landing[WORLD_FILE]), delivery_proof=proof,
        ), result.sections["tour"])
        return result, landing, product

    @staticmethod
    def triple(result):
        tour = result.sections["tour"]
        return (
            not any(s.code == "leaf-view-unbacked" for s in tour),
            not any(s.code == "leaf-overlay-unbacked" and "'wins'" in s.detail for s in tour),
            not any(s.code == "leaf-overlay-unbacked" and "'anticipation'" in s.detail for s in tour),
        )

    def test_backing_triples_in_both_identities_and_both_orders(self):
        for scope in (1, 2):
            proof = proof_context(scope)
            clean, ahead = landed(delivered(f"completed-{scope}")), forecast(f"upcoming-{scope}")
            bad = delivered(f"unproved-{scope}")
            for pulse in (clean, ahead):
                attest(pulse, proof)
            attest(clean, proof, verification=True, ordinal=2)
            for rows, expected, bursts in (
                ([bad], (False, False, False), 0),
                ([clean, bad], (True, True, False), 1),
                ([ahead, bad], (True, False, True), 0),
                ([clean, ahead], (True, True, True), 1),
            ):
                for order in (rows, rows[::-1]):
                    with self.subTest(scope=scope, expected=expected):
                        result, landing, _ = self.report(order, proof, scope=scope)
                        self.assertEqual(self.triple(result), expected)
                        self.assertEqual(sum(e["live_claim"] for e in result.delivery.events()), bursts)
                        self.assertEqual(result.delivery.capture_sha256, digest(landing[BUNDLE_FILE]))
                        for event in result.delivery.events():
                            for field in ("headline", "chip", "summary_for_people", "status_copy"):
                                self.assertFalse(any(re.search(pattern, event.get(field) or "", re.I)
                                                     for pattern in DEFAULT_LB5_PATTERNS))
                        if expected == (True, True, True):
                            self.assertTrue(result.passed)
                            self.assertTrue(all(row.smells == () for row in result.delivery_pulses))
                            self.assertEqual(delivery_win_smells(read_bundle(landing[BUNDLE_FILE]), proof), ())

    def test_frozen_specimen_fails_closed_through_the_normal_entry(self):
        landing, product = Export().folders(repin=False)
        result = qualify_export(landing, product, context(), **replay(landing[GUIDE_FILE]))
        self.assertEqual(self.triple(result), (False, False, False))
        self.assertEqual(tuple(map(codes, result.delivery_pulses)), _ORACLE)
        self.assertEqual(digest(landing[BUNDLE_FILE]), _FROZEN_SHA)
        self.assertEqual(result.sections["parity"], ())
        self.assertIsNone(result.delivery)

    def test_unrelated_tampered_unpassed_wrong_edition_anchor_or_window_never_burst(self):
        for control in ("unrelated", "mutated", "unpassed", "edition", "anchor", "window", "late", "uncountable", "missing"):
            with self.subTest(control=control):
                proof, pulse = proof_context(), landed(delivered())
                attest(pulse, proof)
                event = {"event_key": "another-event"} if control == "unrelated" else {}
                source = attest(
                    pulse, proof, verification=True, ordinal=2, event_overrides=event,
                    verdict="pending" if control == "unpassed" else None,
                    occurred_at="2026-01-02T03:30:00Z" if control == "late" else "2026-01-02T01:30:00Z",
                )
                verification = pulse["moment"]["verification"]
                if control == "mutated":
                    proof.receipts[verification["source"]["sha256"]] = source + b" "
                elif control == "edition":
                    verification["source"]["edition"] = 2
                elif control == "anchor":
                    pulse["anchor"] = {"view": "info", "mark_id": "missing-mark"}
                elif control == "window":
                    verification["window"]["end"] = "2026-01-02T03:00:00Z"
                elif control == "uncountable":
                    verification["total"] = True
                elif control == "missing":
                    del proof.receipts[verification["source"]["sha256"]]
                result, _, _ = self.report([pulse], proof)
                self.assertEqual(self.triple(result), (False, False, False))
                self.assertEqual(result.delivery.events(), ())
                self.assertIn("moment-landed-unverified", codes(result.delivery_pulses[0]))

    def test_digest_cru_budget_and_pending_verification_never_burst(self):
        proof = proof_context()
        low = delivered("low", measure=ratio(before=20.2), chip="1% faster")
        budget = delivered("budget", baseline="budget")
        cru = delivered("reveal", moment={
            "origin": "cru", "state": "approaching", "entry": "reveal", "status_copy": "See the update.",
        })
        pending = delivered("pending", moment={
            "origin": "delivery", "state": "verifying", "entry": "static", "status_copy": "Final check running: report",
        })
        for pulse in (low, budget, cru, pending):
            attest(pulse, proof)
        result, _, _ = self.report([low, budget, cru, pending], proof)
        self.assertEqual(self.triple(result), (False, False, False))
        self.assertEqual({e["event_key"]: e["disposition"] for e in result.delivery.events()},
                         {"low": "digest-only", "budget": "digest-only", "reveal": "reveal", "pending": "verifying"})
        self.assertTrue(all(not e["live_claim"] for e in result.delivery.events()))

    def test_projection_requires_exact_bytes_scope_identity_and_parity(self):
        proof, pulse = proof_context(), landed(delivered())
        attest(pulse, proof)
        attest(pulse, proof, verification=True, ordinal=2)
        result, landing, product = self.report([pulse], proof)
        projection = result.delivery
        key, sha = pulse["id"], digest(landing[BUNDLE_FILE])
        event = projection.read(proof.workspace, proof.publication, sha, key)
        self.assertTrue(event["live_claim"])
        self.assertEqual(event["source"]["edition"], "1")
        event["live_claim"] = False
        self.assertTrue(projection.read(proof.workspace, proof.publication, sha, key)["live_claim"])
        self.assertIsNone(projection.read("different", proof.publication, sha, key))
        self.assertIsNone(projection.read(proof.workspace, "different", sha, key))
        self.assertIsNone(projection.read(proof.workspace, proof.publication, digest(landing[BUNDLE_FILE] + b" "), key))
        self.assertIsNone(projection.read(proof.workspace, proof.publication, sha, "different"))
        self.assertIsNone(qualify_export(landing, None, context(), delivery_proof=proof).delivery)
        duplicates, _, _ = self.report([pulse, deepcopy(pulse)], proof)
        self.assertEqual(duplicates.delivery.events(), ())
        self.assertTrue(all("win-identity-duplicate" in codes(row) for row in duplicates.delivery_pulses))

    def test_primary_receipt_bytes_and_native_edition_use_the_same_consumer_gate(self):
        for control in ("clean", "hash", "edition", "namespace", "measure"):
            with self.subTest(control=control):
                proof, pulse = proof_context(), landed(delivered())
                original = attest(pulse, proof)
                attest(pulse, proof, verification=True, ordinal=2)
                source = pulse["source"]
                record = {"format": "g60-agent-system/0.1", "id": source["record_id"],
                          "revision": 2 if control == "edition" else 1, "content": json.loads(original)}
                record["sha256"] = digest(wire_encode(record))
                native = wire_encode(record)
                source["sha256"] = digest(native)
                proof.receipts[source["sha256"]] = native + b" " if control == "hash" else native
                if control == "namespace":
                    source["namespace"] = "unrelated"
                if control == "measure":
                    pulse["measure"]["passed"] = 2
                    pulse["measure"]["remaining"] = ["second report"]
                    pulse["chip"] = "2 of 3 checks passed"
                result, _, _ = self.report([pulse], proof)
                if control == "clean":
                    self.assertTrue(result.delivery.events()[0]["live_claim"])
                else:
                    self.assertEqual(result.delivery.events(), ())
                    self.assertIn("win-source-unpinned", codes(result.delivery_pulses[0]))

    def test_tier_a_timing_needs_ten_samples_per_side(self):
        proof = proof_context()
        high, low = (landed(delivered(
            f"timing-{n}", measure=ratio(before=480, ci95=[20, 25], n=n, deterministic=False), chip="24x faster",
        )) for n in (10, 9))
        for pulse in (high, low):
            attest(pulse, proof)
            attest(pulse, proof, verification=True, ordinal=2)
        result, _, _ = self.report([high, low], proof)
        self.assertEqual([(event["tier"], event["live_claim"]) for event in result.delivery.events()],
                         [("A", True), ("B", True)])

    def test_duplicate_json_fields_fail_closed_before_publication(self):
        proof, pulse = proof_context(), landed(delivered())
        attest(pulse, proof)
        attest(pulse, proof, verification=True, ordinal=2)
        landing, product = export_with([pulse]).folders()
        correct = b'"claim_kind":"check"'
        self.assertIn(correct, landing[BUNDLE_FILE])
        landing[BUNDLE_FILE] = landing[BUNDLE_FILE].replace(correct, correct + b',"claim_kind":"check"', 1)
        result = qualify_export(landing, product, context(), delivery_proof=proof)
        self.assertIn("bundle-malformed", {s.code for s in result.sections["parity"]})
        self.assertIsNone(result.delivery)

    def test_cli_uses_a_closed_set_of_actual_files_and_the_pinned_domain(self):
        proof = proof_context()
        complete, ahead = landed(delivered()), forecast()
        assets = [attest(complete, proof), attest(complete, proof, verification=True, ordinal=2), attest(ahead, proof)]
        landing, product = export_with([complete, ahead]).folders()
        with tempfile.TemporaryDirectory(dir=DOMAIN.parent) as tmp:
            root = Path(tmp)
            args = []
            for role, files in (("landing", landing), ("product", product)):
                folder = root / role
                folder.mkdir()
                for name, data in files.items():
                    (folder / name).write_bytes(data)
                args.extend((f"--{role}", str(folder)))
            args.extend(("--workspace", proof.workspace, "--publication", proof.publication, "--proof-domain", str(DOMAIN),
                         "--proof-domain-sha256", digest(DOMAIN.read_bytes())))
            for i, data in enumerate(assets):
                target = root / f"proof-{i}.json"
                target.write_bytes(data)
                args.extend(("--delivery-proof", str(target)))
            for option, path in (("--tenant-records", "tenant-records.json"), ("--session", "tour-session.json"),
                                 ("--session-observations", "tour-session-observations.json")):
                target = root / path
                target.write_bytes(raw(path))
                args.extend((option, str(target)))
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                self.assertEqual(main(args), 0)
            events = json.loads(stdout.getvalue())["delivery"]["events"]
            self.assertEqual([event["live_claim"] for event in events], [True, False])
