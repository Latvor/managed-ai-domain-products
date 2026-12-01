import json
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from coord_ecosystem import materialize_domain_store
from managed_ai_information.core.wire_values import encode, sha
from managed_ai_information.store.system import System

from products_observer import install_workflows
from products_proof import project_proof


PACKAGE = Path(__file__).resolve().parents[1]
TIMESTAMP = "2026-01-02T03:04:05Z"
LEGACY = {
    "forecast": {"status": "closed", "matched_prediction": False, "outcome": "Later than expected"},
    "receipt": {"verified_at": "2026-01-01T22:04:05-05:00", "receipt_id": "receipt-example"},
    "undo": {"status": "partial", "undone": ["draft"], "blocked_targets": ["guide"]},
    "promotion": {"status": "promoted", "reviewed_by": "unknown-to-this-view"},
    "export": {"state": "complete", "completed_at": TIMESTAMP, "items": 2},
}
SUMMARIES = {
    "forecast": "The page took too long to load.",
    "receipt": "The guide passed its check.",
    "undo": "We put back the old draft.",
    "promotion": "The new guide is ready to use.",
    "export": "We sent one of the two files.",
}


def sample(family, payload, *, edition="example-1"):
    raw = (json.dumps(payload, indent=1) + "\n").encode()
    source = {
        "namespace": "proof-fixture", "record_id": family + "-example",
        "edition": edition, "sha256": sha256(raw).hexdigest(),
    }
    return source, raw


def enriched(family, previous):
    return {
        **LEGACY[family],
        "proof": {
            "verdict": "partly-held" if family in ("undo", "export") else "held",
            "actor": {"display_name": "Pia", "role": "Guide editor", "kind": "person"},
            "occurred_at": "2026-01-01T22:04:05-05:00",
            "summary_for_people": SUMMARIES[family],
            "consequence": {"action": "wait", "text": "Check the last file."},
            "scope": {"total": 2, "done": 1, "remaining": ["guide"]},
            "approvals": {"required": 1, "given": ["Guide editor"], "declined": []},
            "previous_fingerprint": previous,
        },
    }


class ProductsProofTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        store = Path(temp.name) / "products"
        expected = sha256((PACKAGE / "domain.json").read_bytes()).hexdigest()
        materialize_domain_store(
            PACKAGE, store, expected_domain_sha256=expected, verified_installer=install_workflows
        )
        cls.system = System(store)
        cls.addClassCleanup(cls.system.close)

    def project(self, family, payload, **kwargs):
        return project_proof(self.system, family, *sample(family, payload), **kwargs)

    def test_mount_projects_five_legacy_and_five_enriched_records_without_writes(self):
        before = {row["id"]: self.system.record_store.read(row["id"])[1] for row in self.system.records()}
        self.assertEqual(len(before), 31)
        for family, payload in LEGACY.items():
            with self.subTest(family=family):
                old_pin, original = sample(family, payload)
                legacy = project_proof(self.system, family, old_pin, original)
                old = legacy["projection"]
                self.assertEqual(legacy["warnings"], ())
                self.assertEqual(old["verdict"], "did-not-hold" if family == "forecast" else None)
                self.assertEqual(old["occurred_at"], TIMESTAMP if family == "receipt" else None)
                for field in ("actor", "summary_for_people", "consequence", "scope", "approvals"):
                    self.assertIsNone(old[field])
                self.assertEqual(old["fingerprint"], {"algorithm": "sha256", "value": old_pin["sha256"], "previous": None})

                successor = enriched(family, old_pin["sha256"])
                new_pin, raw = sample(family, successor, edition="example-2")
                new = project_proof(self.system, family, new_pin, raw, writing=True)
                self.assertEqual(new["warnings"], ())
                expected = {k: v for k, v in successor["proof"].items() if k != "previous_fingerprint"}
                expected["occurred_at"] = TIMESTAMP
                self.assertEqual(new["projection"], {
                    "family": family, "source": new_pin, **expected,
                    "fingerprint": {
                        "algorithm": "sha256", "value": sha256(raw).hexdigest(), "previous": sha256(original).hexdigest(),
                    },
                })
                self.assertEqual(project_proof(self.system, family, new_pin, raw), new)
                self.assertEqual(original, sample(family, payload)[1])
        self.assertEqual(
            {row["id"]: self.system.record_store.read(row["id"])[1] for row in self.system.records()},
            before,
        )

    def test_writer_negative_controls_and_read_controls(self):
        forecast = {"state": "closed", "proof": {}}
        receipt = {"proof": {"occurred_at": TIMESTAMP}}
        self.assertEqual(self.project("forecast", forecast, writing=True)["warnings"], ("closed-forecast-without-verdict",))
        self.assertEqual(self.project("receipt", receipt, writing=True)["warnings"], ("receipt-without-actor",))
        self.assertEqual(self.project("forecast", {"state": "open", "proof": {}}, writing=True)["warnings"], ())
        self.assertEqual(self.project("forecast", {"state": "closed", "proof": {"verdict": "pending"}}, writing=True)["warnings"],
                         ("closed-forecast-without-verdict",))
        self.assertEqual(self.project("forecast", forecast)["warnings"], ())
        self.assertEqual(self.project("receipt", receipt)["warnings"], ())

    def test_legacy_ambiguity_keeps_fields_unknown(self):
        result = self.project("receipt", {"verified_at": TIMESTAMP, "measured_at": "2026-01-30T00:00:00Z", "actor_id": "opaque"})
        self.assertIsNone(result["projection"]["occurred_at"])
        self.assertIsNone(result["projection"]["actor"])
        result = self.project("forecast", {"state": "closed", "outcome": "It held up."})
        self.assertIsNone(result["projection"]["verdict"])

    def test_validates_declared_fields_and_refuses_inconsistent_scope_or_copy(self):
        for proof, error in [
            ({"verdict": "success"}, "verdict"),
            ({"actor": {"display_name": "Pia", "role": "Editor", "kind": "unknown"}}, "actor"),
            ({"occurred_at": "2026-01-02T03:04:05"}, "UTC offset"),
            ({"summary_for_people": "The digest is ready."}, "plain-language"),
            ({"summary_for_people": "It passed. It is ready."}, "one plain-language sentence"),
            ({"consequence": {"action": "ship", "text": "Send the guide."}}, "consequence"),
            ({"scope": {"total": 3, "done": 1, "remaining": ["guide"]}}, "remaining target"),
            ({"approvals": {"required": -1, "given": [], "declined": []}}, "approvals"),
            ({"previous_fingerprint": "invented"}, "fingerprint"),
        ]:
            with self.subTest(proof=proof), self.assertRaisesRegex(ValueError, error):
                self.project("promotion", {"proof": proof})

    def test_exact_bytes_and_native_identity_are_checked(self):
        record = {
            "format": "g60-agent-system/0.1", "id": "forecast-example",
            "revision": 3, "content": LEGACY["forecast"],
        }
        record["sha256"] = sha(encode(record))
        source, raw = sample("forecast", record, edition="3")
        self.assertEqual(project_proof(self.system, "forecast", source, raw)["projection"]["verdict"], "did-not-hold")
        with self.assertRaisesRegex(ValueError, "pinned source"):
            project_proof(self.system, "forecast", source, raw + b" ")
        with self.assertRaisesRegex(ValueError, "native edition"):
            project_proof(self.system, "forecast", {**source, "edition": "2"}, raw)
