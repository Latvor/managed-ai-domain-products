"""Exercise exact published inputs against separately mounted Products editions."""

import copy
import json
import os
import tempfile
import unittest
from pathlib import Path

from coord_ecosystem import materialize_domain_store
from managed_ai_information.store.domain_api import encode, sha
from managed_ai_information.store.system import System

from products_identity import EDITION_KIND, PUBLICATION_KIND, IdentityContentError, IdentityPin, resolve_identity, seal_document
from products_observer import install_workflows
from products_release_inputs import (
    INPUT_KIND, UNIT_KIND, Occurrence, OccurrenceRead, PairHold, PublicationPin,
    SourcePin, SourceRead, SupplementalAttachment, VerifiedPair, read_release_pair,
)

PACKAGE = Path(__file__).resolve().parents[1]
PRODUCT = "fixture-product-lantern"
WHEN = "2026-01-20T12:00:00Z"
KINDS = {
    "fixture.intro": "introduced", "fixture.expand": "expanded",
    "fixture.change": "changed-behaviour", "fixture.retire": "retired",
}
OUTCOME = "You can now view the result."
PRIOR = {"fixture.expand": ["expand.prior"], "fixture.change": ["change.current"],
         "fixture.retire": ["retire.old"], "fixture.quiet": []}
CURRENT = {"fixture.intro": ["intro.current"], "fixture.expand": ["expand.extra", "expand.prior"],
           "fixture.change": ["change.current"], "fixture.quiet": []}


def mount(package, path):
    expected = sha((package / "domain.json").read_bytes())
    materialize_domain_store(package, path, expected_domain_sha256=expected, verified_installer=install_workflows)
    return System(path)


class Fixture:
    def __init__(self, system):
        self.system = system
        self.editions = {}
        self.publications = {}
        self.members = {}
        self.occurrences = {}
        self.sources = {}
        self.head = None
        self.supplement = None
        self.old = self.make_edition(1, PRIOR)
        self.new = self.make_edition(3, CURRENT, self.old)
        self.old_evidence = self.add_occurrence("original-promotion", b"Original retained publication evidence.")
        self.old_head = self.publish(self.old, "published", self.old_evidence)
        self.candidate_head = self.publish(self.new, "candidate", self.old_evidence)
        self.attachment = {
            "format": INPUT_KIND + "/1", "product": PRODUCT,
            "from_edition_sha256": self.old.sha256, "to_edition_sha256": self.new.sha256,
            "prior_claims": copy.deepcopy(PRIOR), "current_claims": copy.deepcopy(CURRENT),
            "entries": [self.entry(capability, change) for capability, change in KINDS.items()],
            "published_at": WHEN,
        }
        self.seal_current()

    def make_edition(self, number, capability_claims, predecessor=None):
        scope = f"fixture-archive-{number}"
        claims = {claim for ids in capability_claims.values() for claim in ids}
        if number == 3:
            claims.add("retire.disclosure")
        nodes = {claim: "You can view the result." for claim in claims}
        nodes["short"] = OUTCOME
        if number == 3:
            nodes["change.current"] = "You can now sort the result."
        copy_bytes = encode({"format": "products-approved-copy/1", "copy_id": "fixture-copy", "nodes": nodes})
        copy_pin = self.add_occurrence(f"copy-approval-{number}", b"Invented approval.")
        identity = {
            "format": "products-identity-edition/2", "product_id": PRODUCT, "edition": number,
            "predecessor": None if predecessor is None else {"edition": predecessor.edition, "sha256": predecessor.sha256},
            "source": copy_pin, "custody": {"custodian": "product-workspace", "scope": scope},
            "identity": {"display_name": "Fixture Lantern", "first_mention": "Fixture Lantern", "maker": "Fixture Studio",
                         "seller": {"legal_name": "Fixture Studio", "jurisdiction": "Fixture Region", "contact": "Fixture Desk"},
                         "maker_site": "https://example.invalid/"},
            "routes": ["/fixture/"], "assets": [], "capabilities": sorted(capability_claims),
            "display_claims": [
                {"claim_id": claim, "copy_id": "fixture-copy", "node": claim, "path": "/fixture/", "modality": "demonstrated",
                 "evidence": [self.add_occurrence(f"claim-{number}-{claim}", encode({"claim": claim, "observed": nodes[claim]}))]}
                for claim in sorted(claims)
            ],
            "commercial_copy": [{"copy_id": "fixture-copy", "locator": "copy.json", "bytes": len(copy_bytes),
                                 "sha256": sha(copy_bytes), "approval": {"state": "approved", "role": "fixture-copy-owner",
                                                                      "evidence": copy_pin}, "terms": []}],
        }
        raw, fingerprint = seal_document(self.system, EDITION_KIND, identity)
        pin = IdentityPin(PRODUCT, number, fingerprint)
        self.editions[pin] = raw
        self.members[pin, scope, "copy.json"] = copy_bytes
        return pin

    def publish(self, edition, state, evidence, *, sequence=None, predecessor=None, product=PRODUCT):
        sequence = sequence if sequence is not None else len(self.publications) + 1
        if predecessor is None and sequence > 1:
            predecessor = self.head
        raw, fingerprint = seal_document(self.system, PUBLICATION_KIND, {
            "format": "products-identity-publication/1", "product_id": product, "sequence": sequence, "state": state,
            "edition": {"edition": edition.edition, "sha256": edition.sha256},
            "supersedes": None if predecessor is None else {"sequence": predecessor.sequence, "sha256": predecessor.sha256},
            "release_evidence": evidence, "custody": json.loads(self.editions[edition])["custody"],
        })
        self.publications[sequence] = raw
        self.head = PublicationPin(sequence, fingerprint)
        return self.head

    def add_occurrence(self, name, raw):
        fields = {"scope": "fixture-custody", "occurrence": name, "sha256": sha(raw)}
        pin = Occurrence(**fields)
        self.occurrences[pin] = OccurrenceRead(pin, raw)
        return fields

    def add_source(self, name, raw):
        fields = {"namespace": "fixture-archive", "record_id": name, "edition": "1", "sha256": sha(raw)}
        pin = SourcePin(**fields)
        self.sources[pin] = SourceRead(pin, raw)
        return fields

    def entry(self, capability, change):
        current_ids = CURRENT.get(capability, ["retire.disclosure"])
        claim = current_ids[0]
        binding = {
            "product": PRODUCT, "from_edition_sha256": self.old.sha256, "to_edition_sha256": self.new.sha256,
            "capability_id": capability, "claim_id": claim, "change": change,
            "approved_copy": {"copy_id": "fixture-copy", "node": "short"},
            "historical_claim_id": "retire.old" if change == "retired" else None,
        }
        proof = encode({"format": "capability-release-promotion/1", "family": "promotion", "binding": binding,
                        "proof": {"verdict": "held", "occurred_at": WHEN, "summary_for_people": "The result is ready."}})
        approved = "You can now sort the result." if change == "changed-behaviour" else "You can view the result."
        route = self.add_occurrence(f"served-{capability}", encode({
            "format": "capability-release-served-route/1", "product": PRODUCT, "edition_sha256": self.new.sha256,
            "route": "/fixture/", "claim_id": claim, "text": approved,
        }))
        media = self.add_source(f"frame-{capability}", encode({"frame": "fixture-frame"}))
        measure = self.add_source(f"measure-{capability}", encode({"value": "1"}))
        frame = {"bundle_pin": media, "frame_id": "fixture-frame", "frame_sha256": sha(b"Fixture frame.")}
        return {
            **{key: binding[key] for key in ("capability_id", "claim_id", "change", "approved_copy", "historical_claim_id")},
            "promotion_pin": self.add_source(f"proof-{capability}", proof),
            "served_route": route, "route": "/fixture/", "attribution": None, "measure_pins": [measure],
            "canvas_anchor": {"station": "whats-changed", "neighborhood_ids": ["fixture-island"]},
            "before_after": {"kind": "historical" if change == "retired" else "specimen",
                             "before_frame": frame, "after_frame": None if change == "retired" else frame},
            "try_it": None if change == "retired" else {"intent": {"kind": "focus", "target": "fixture-island"},
                                                        "action_class": "read", "requires_capability": capability},
            "relevance_keys": {"neighborhood_ids": ["fixture-island"], "intent_kinds": [], "settings_keys": []},
        }

    def seal_current(self, predecessor=None):
        self.input_evidence = self.add_occurrence("release-input", encode(self.attachment))
        self.publish(self.new, "published", self.input_evidence, sequence=3,
                     predecessor=predecessor or self.candidate_head)

    def current_publication(self, product):
        return self.head if product == PRODUCT else None

    def publication(self, product, sequence):
        return self.publications.get(sequence) if product == PRODUCT else None

    def edition(self, pin):
        return self.editions.get(pin)

    def member(self, pin, scope, locator):
        return self.members.get((pin, scope, locator))

    def occurrence(self, pin):
        return self.occurrences.get(pin)

    def source(self, pin):
        return self.sources.get(pin)

    def supplemental_attachment(self, old, new):
        return self.supplement

    def read(self):
        return read_release_pair(self.system, self.old, self.new, self)


def promotion_fixture(system):
    """Export deterministic source bytes, four-field pins and a digest-mismatch twin."""
    fixture = Fixture(system)
    cases = []
    for entry in fixture.attachment["entries"]:
        pin = entry["promotion_pin"]
        raw = fixture.sources[SourcePin(**pin)].body
        cases.append({"change": entry["change"], "pin": pin, "original_utf8": raw.decode("utf-8")})
    first = cases[0]
    return {"format": "capability-release-promotion-fixture/1", "cases": cases,
            "bad_digest_twin": {**first, "original_utf8": first["original_utf8"].replace("ready.", "set.")}}


class ReleaseInputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.temp = Path(temp.name)
        cls.system = mount(PACKAGE, cls.temp / "current")
        cls.addClassCleanup(cls.system.close)

    def setUp(self):
        self.fixture = Fixture(self.system)

    def assert_hold(self, reason, result=None):
        result = self.fixture.read() if result is None else result
        self.assertIsInstance(result, PairHold)
        self.assertEqual(result.code, reason)

    def test_independent_package_mounts_and_catalogue_integrity(self):
        catalogue_path = PACKAGE / "catalogue.json"
        domain = json.loads((PACKAGE / "domain.json").read_bytes())
        catalogue = json.loads(catalogue_path.read_bytes())
        self.assertEqual(domain["catalogue"]["sha256"], sha(catalogue_path.read_bytes()))
        self.assertEqual(domain["version"], catalogue["version"])
        for source in catalogue["sources"]:
            raw = (PACKAGE / source["path"]).read_bytes()
            self.assertEqual((source["bytes"], source["sha256"]), (len(raw), sha(raw)))
        for kind in (INPUT_KIND, UNIT_KIND):
            path = f"schemas/{kind}.json"
            self.assertIn(path, {record["path"] for record in catalogue["sources"]})
            self.assertEqual(json.loads((PACKAGE / path).read_bytes()), self.system.domain_selection.schemas[kind])
        predecessor_path = os.environ.get("PRODUCTS_RELEASE_PREDECESSOR")
        if predecessor_path is None:
            self.skipTest("Set PRODUCTS_RELEASE_PREDECESSOR to the pinned predecessor package.")
        with mount(Path(predecessor_path), self.temp / "previous") as predecessor:
            self.assertIn(EDITION_KIND, predecessor.domain_selection.schemas)
            self.assertNotIn(INPUT_KIND, predecessor.domain_selection.schemas)
            self.assertNotIn(UNIT_KIND, predecessor.domain_selection.schemas)
            fixture = self.fixture
            resolve_identity(predecessor, fixture.old, fixture.edition(fixture.old), fixture.publications[1],
                             fixture.old_head.sha256, lambda scope, locator: fixture.member(fixture.old, scope, locator))
            self.assert_hold("unmounted-package", read_release_pair(predecessor, fixture.old, fixture.new, fixture))

    def test_candidate_between_published_editions_and_current_identity_stays_strict(self):
        fixture = self.fixture
        result = fixture.read()
        self.assertIsInstance(result, VerifiedPair)
        self.assertEqual((result.previous.pin, result.current.pin), (fixture.old, fixture.new))
        self.assertEqual(result.attachment.body, encode(fixture.attachment))
        self.assertEqual(result.previous.release_evidence.body, b"Original retained publication evidence.")
        self.assertEqual(result.current.publication_bytes, fixture.publications[3])
        self.assertEqual(result.receipt.input_sha256, fixture.input_evidence["sha256"])
        self.assertEqual(result.receipt.old_publication_sha256, fixture.old_head.sha256)
        self.assertEqual(result.receipt.new_publication_sha256, fixture.head.sha256)
        self.assertEqual(result.receipt.package_sha256, sha((PACKAGE / "domain.json").read_bytes()))
        self.assertEqual(result.published_at, WHEN)
        self.assertEqual(set(result.bindings), KINDS.keys())
        self.assertEqual(result.bindings["fixture.retire"].historical_claim.claim_id, "retire.old")
        self.assertEqual(result.bindings["fixture.retire"].outcome_sentence, OUTCOME)
        self.assertEqual(result.current_claims["fixture.quiet"], ())
        with self.assertRaises(TypeError):
            result.bindings["fixture.intro"].entry["claim_id"] = "forged"
        with self.assertRaises(IdentityContentError) as caught:
            resolve_identity(self.system, fixture.old, fixture.edition(fixture.old), fixture.publications[3],
                             fixture.head.sha256, lambda scope, locator: fixture.member(fixture.old, scope, locator))
        self.assertEqual(caught.exception.reason, "stale-edition")

    def test_first_publication_has_no_baseline(self):
        fixture = self.fixture
        fixture.head = fixture.old_head
        self.assert_hold("missing-baseline", read_release_pair(self.system, None, fixture.old, fixture))

    def test_skipped_published_edition(self):
        fixture = self.fixture
        intervening = fixture.make_edition(2, PRIOR, fixture.old)
        alternate = fixture.publish(intervening, "published", fixture.old_evidence, sequence=2, predecessor=fixture.old_head)
        fixture.seal_current(alternate)
        self.assert_hold("nonconsecutive-editions")

    def test_withdrawal_of_either_selected_edition(self):
        for which in ("old", "new"):
            with self.subTest(which=which):
                fixture = self.fixture = Fixture(self.system)
                withdrawal = fixture.publish(getattr(fixture, which), "withdrawn", fixture.old_evidence,
                                             sequence=2, predecessor=fixture.old_head)
                fixture.seal_current(withdrawal)
                self.assert_hold("withdrawn-edition")

    def test_unrelated_withdrawal_and_current_reassertion(self):
        fixture = self.fixture
        candidate = fixture.make_edition(2, PRIOR, fixture.old)
        withdrawal = fixture.publish(candidate, "withdrawn", fixture.old_evidence, sequence=2, predecessor=fixture.old_head)
        fixture.seal_current(withdrawal)
        original = fixture.head
        reassertion = fixture.publish(fixture.new, "published", fixture.input_evidence)
        result = fixture.read()
        self.assertIsInstance(result, VerifiedPair)
        self.assertEqual(result.original_publication, original)
        self.assertEqual(result.current.publication, reassertion)
        self.assertEqual(result.original_publication_bytes, fixture.publications[3])
        fixture.publish(fixture.new, "published", fixture.old_evidence)
        self.assert_hold("replaced-attachment")
        fixture.publish(fixture.new, "published", fixture.input_evidence)
        self.assert_hold("replaced-attachment")

    def test_mixed_products_and_stale_or_unpublished_head(self):
        fixture = self.fixture
        foreign = IdentityPin("fixture-product-other", fixture.old.edition, fixture.old.sha256)
        self.assert_hold("product-mismatch", read_release_pair(self.system, foreign, fixture.new, fixture))
        fixture.head = fixture.candidate_head
        self.assert_hold("stale-head")
        self.assert_hold("stale-head", read_release_pair(self.system, fixture.old, fixture.old, fixture))
        foreign_link = fixture.publish(fixture.new, "candidate", fixture.old_evidence,
                                       sequence=2, predecessor=fixture.old_head, product=foreign.product_id)
        fixture.seal_current(foreign_link)
        self.assert_hold("product-mismatch")

    def test_previous_reassertion_is_the_nearest_publication(self):
        fixture = self.fixture
        previous = fixture.publish(fixture.old, "published", fixture.old_evidence,
                                   sequence=2, predecessor=fixture.old_head)
        fixture.seal_current(previous)
        result = fixture.read()
        self.assertIsInstance(result, VerifiedPair)
        self.assertEqual(result.previous.publication, previous)
        self.assertEqual(result.receipt.old_publication_sha256, previous.sha256)

    def test_valid_byte_hash_with_forged_source_pin_holds(self):
        fixture = self.fixture
        pin = SourcePin(**fixture.attachment["entries"][0]["promotion_pin"])
        body = fixture.sources[pin].body
        forged = SourcePin("forged-namespace", pin.record_id, pin.edition, pin.sha256)
        fixture.sources[pin] = SourceRead(forged, body)
        self.assert_hold("occurrence-mismatch")

    def test_forked_publication_and_broken_link(self):
        fixture = self.fixture
        fixture.publish(fixture.old, "candidate", fixture.old_evidence, sequence=2, predecessor=fixture.old_head)
        fixture.head = PublicationPin(3, sha(fixture.publications[3]))
        self.assert_hold("digest-mismatch")
        fixture.seal_current(fixture.old_head)
        self.assert_hold("broken-lineage")

    def test_a_published_edition_cannot_move_backwards(self):
        fixture = self.fixture
        ahead = fixture.make_edition(4, CURRENT, fixture.new)
        future = fixture.publish(ahead, "published", fixture.old_evidence, sequence=2, predecessor=fixture.old_head)
        fixture.seal_current(future)
        self.assert_hold("reversed-editions")

    def test_moving_head_holds_after_the_read(self):
        fixture = self.fixture
        answers = iter((fixture.head, fixture.candidate_head))
        fixture.current_publication = lambda product: next(answers)
        self.assert_hold("stale-head")

    def test_invalid_mapping_and_duplicate_binding(self):
        for mutation, code in (
            (lambda x: x["prior_claims"]["fixture.expand"].append("expand.prior"), "duplicate-claim"),
            (lambda x: x["prior_claims"]["fixture.expand"].append("extra"), "unknown-claim"),
            (lambda x: x["current_claims"].update({"fixture.ghost": []}), "capability-coverage"),
            (lambda x: x["current_claims"].pop("fixture.quiet"), "capability-coverage"),
            (lambda x: x["entries"].append(x["entries"][0]), "duplicate-binding"),
            (lambda x: x["entries"].pop(0), "missing-binding"),
            (lambda x: x["entries"][0].update(capability_id="fixture.ghost"), "capability-mismatch"),
            (lambda x: x["entries"][0].update(claim_id="expand.extra"), "claim-binding"),
            (lambda x: x["entries"][0].update(extra=True), "invalid-content"),
            (lambda x: x["entries"][0]["promotion_pin"].update(extra=True), "invalid-content"),
            (lambda x: x["entries"][-1].update(historical_claim_id="expand.prior"), "retirement-binding"),
        ):
            with self.subTest(code=code):
                fixture = self.fixture = Fixture(self.system)
                mutation(fixture.attachment)
                fixture.seal_current()
                self.assert_hold(code)

    def test_explicitly_shared_claim_and_permutation(self):
        fixture = self.fixture
        fixture.attachment["current_claims"]["fixture.quiet"] = ["intro.current"]
        fixture.attachment["entries"].reverse()
        fixture.seal_current()
        result = fixture.read()
        self.assertIsInstance(result, VerifiedPair)
        self.assertEqual(result.current_claims["fixture.quiet"], ("intro.current",))
        self.assertEqual(list(result.bindings), sorted(KINDS))

    def test_forged_occurrence_and_missing_historical_copy(self):
        fixture = self.fixture
        pin = Occurrence(**fixture.old_evidence)
        body = fixture.occurrences[pin].body
        fixture.occurrences[pin] = OccurrenceRead(Occurrence(pin.scope, "different", pin.sha256), body)
        self.assert_hold("occurrence-mismatch")
        fixture.occurrences[pin] = OccurrenceRead(pin, body)
        fixture.members.pop((fixture.old, "fixture-archive-1", "copy.json"))
        self.assert_hold("missing-content")

    def test_missing_approved_short_copy_and_served_claim_drift(self):
        fixture = self.fixture
        entry = fixture.attachment["entries"][0]
        entry["approved_copy"]["node"] = "absent"
        fixture.seal_current()
        self.assert_hold("missing-copy")
        entry["approved_copy"]["node"] = "short"
        document = json.loads(fixture.occurrences[Occurrence(**entry["served_route"])].body)
        document["text"] = "You can view something else."
        entry["served_route"] = fixture.add_occurrence("altered-served", encode(document))
        fixture.seal_current()
        self.assert_hold("route-mismatch")

    def test_old_publications_need_an_authorized_exact_supplement(self):
        fixture = self.fixture
        pub = fixture.publish(fixture.new, "published", fixture.old_evidence, sequence=3, predecessor=fixture.candidate_head)
        self.assert_hold("missing-attachment")
        fixture.supplement = SupplementalAttachment(fixture.old_head, fixture.candidate_head, Occurrence(**fixture.input_evidence))
        self.assert_hold("attachment-pair-mismatch")
        fixture.supplement = SupplementalAttachment(fixture.old_head, pub, Occurrence(**fixture.input_evidence))
        self.assertIsInstance(fixture.read(), VerifiedPair)

    def test_exact_four_field_sources_and_bad_digest_twin(self):
        fixture = self.fixture
        generated = promotion_fixture(self.system)
        self.assertEqual(encode(generated), encode(promotion_fixture(self.system)))
        self.assertEqual({case["change"] for case in generated["cases"]}, set(KINDS.values()))
        for case in generated["cases"]:
            self.assertEqual(set(case["pin"]), {"namespace", "record_id", "edition", "sha256"})
            self.assertEqual(sha(case["original_utf8"].encode()), case["pin"]["sha256"])
        twin = generated["bad_digest_twin"]
        pin = SourcePin(**twin["pin"])
        fixture.sources[pin] = SourceRead(pin, twin["original_utf8"].encode())
        self.assert_hold("digest-mismatch")

    def test_valid_digest_with_wrong_source_family_verdict_time_or_binding_holds(self):
        fixture = self.fixture
        entry = fixture.attachment["entries"][0]
        original = fixture.sources[SourcePin(**entry["promotion_pin"])].body
        for mutate in (
            lambda x: x.update(family="receipt"),
            lambda x: x.pop("proof"),
            lambda x: x["proof"].update(verdict="pending"),
            lambda x: x["proof"].update(occurred_at="2026-01-20T12:01:00Z"),
            lambda x: x["binding"].update(capability_id="fixture.quiet"),
        ):
            payload = json.loads(original)
            mutate(payload)
            entry["promotion_pin"] = fixture.add_source("wrong-proof", encode(payload))
            fixture.seal_current()
            self.assert_hold("invalid-promotion")

    def test_unit_wire_rejects_extra_fields_and_planned_modality(self):
        fixture = self.fixture
        entry = fixture.attachment["entries"][0]
        row = {
            "format": UNIT_KIND + "/1", "cru_id": "f" * 16, "product": PRODUCT,
            "capability_id": entry["capability_id"],
            "origin": {"product": PRODUCT, "capability_id": entry["capability_id"],
                       "from_edition_sha256": fixture.old.sha256, "to_edition_sha256": fixture.new.sha256},
            "attachment_sha256": fixture.input_evidence["sha256"],
            "change": entry["change"], "outcome_sentence": OUTCOME, "modality": "demonstrated",
            "evidence": [entry["promotion_pin"]], "route": entry["route"], "canvas_anchor": entry["canvas_anchor"],
            "before_after": entry["before_after"], "try_it": entry["try_it"], "relevance_keys": entry["relevance_keys"],
            "chips": [{"label": "Fixture measure", "value": "1", "unit": "result", "measure_pin": entry["measure_pins"][0]}],
            "magnitude": {"capability_score": 1.749, "tier": "A"}, "published_at": WHEN,
            "new_until": "2026-02-19T12:00:00Z", "push": True,
        }
        def validate(value):
            self.system.domain_selection.validate_record({"kind": UNIT_KIND, "content": value})
        validate(row)
        for wrong in ({**row, "extra": True}, {**row, "modality": "planned"},
                      {**row, "canvas_anchor": {**row["canvas_anchor"], "extra": True}}):
            with self.assertRaises(ValueError):
                validate(wrong)


if __name__ == "__main__":
    unittest.main()
