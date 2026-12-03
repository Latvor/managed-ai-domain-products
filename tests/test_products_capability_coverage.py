"""Products qualification vectors adapted from Information's edition-cut tests."""

import unittest
from fractions import Fraction
from graphlib import CycleError
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock

from managed_ai_information.core.formats import STORE_FORMAT
from managed_ai_information.core.storage_backend import MembusV2Backend
from managed_ai_information.core.storage_backend_protocol import BackendRecord, ReadVersion
from managed_ai_information.core.wire_values import encode, sha
from managed_ai_information.store.domain_api import EditionCut, EditionPin, LogicalOrigin
from managed_ai_information.store.query.capability_scope import (
    AcceptanceKey,
    capability_rollup_scope,
)

from products_capability_coverage import (
    COVERAGE_PROFILE,
    PROFILE_SHA256,
    SCOPE_KIND,
    decode_capability_scope,
    portfolio_coverage,
)


def unit(name, top, bottom=1, *, supersedes=None, scope="receiver"):
    def key(acceptance):
        return {"owner": "owner", "acceptance": acceptance, "scope": scope}

    return {
        "key": key(name),
        "weight": {"numerator": top, "denominator": bottom},
        "supersedes": key(supersedes) if supersedes else None,
    }


class ProductsCapabilityTests(unittest.TestCase):
    def setUp(self):
        self.rows = {("graph", "grant"): BackendRecord("graph", "grant", b"graph", 1, "Sealed")}
        self.pins = {}
        self.client = Mock(spec=MembusV2Backend)
        self.client.get_record.side_effect = lambda ns, key: self.rows.get((ns, key))
        self.client.health.return_value = {"epoch": 1, "latest_seq": 4, "role_epoch": 1}
        self.grant = ReadVersion("graph", "grant", 1)

    def pin(self, key, *units, requires=(), namespace="graph"):
        origin = LogicalOrigin(namespace, key)
        body = {
            "id": key,
            "kind": SCOPE_KIND,
            "revision": 1,
            "active": True,
            "format": STORE_FORMAT,
            "content": {
                "requires": [
                    {"origin_instance": target.origin_instance, "record_id": target.record_id}
                    for target in requires
                ],
                "units": list(units),
            },
            "relations": [],
        }
        body["sha256"] = sha(encode(body))
        wire = encode(body)
        self.pins[origin] = EditionPin(origin, 1, body["sha256"], sha(wire))
        name = "records/" + key
        self.rows[namespace, name] = BackendRecord(namespace, name, wire, 1)
        return origin

    def cut(self):
        return EditionCut(
            self.client, self.grant, lambda origin, grant: origin.origin_instance.encode() == grant
        )

    def scope(self, *roots):
        return portfolio_coverage(self.cut(), roots, self.pins)

    def test_manifest_pins_the_published_profile(self):
        package = Path(__file__).resolve().parents[1]
        self.assertEqual(sha256((package / "capability-coverage.json").read_bytes()).hexdigest(),
                         PROFILE_SHA256)

    def test_portfolio_diamond_equal_alias_and_legacy_parity(self):
        a = unit("a", 2)
        shared, alias = self.pin("shared", a), self.pin("alias", a)
        left = self.pin("left", unit("b", 1), requires=(shared, alias))
        right = self.pin("right", unit("c", 1), requires=(shared,))
        result = self.scope(right, left, right)
        self.assertEqual(result, self.scope(left, right))
        self.assertEqual([row.key.acceptance for row in result.units], ["a", "b", "c"])
        self.assertEqual(result.denominator, Fraction(4))
        self.assertEqual(result.acceptance_profile, COVERAGE_PROFILE)
        self.assertEqual(len(result.cut.guards), 5)
        legacy = capability_rollup_scope(self.cut(), (left, right), self.pins, decode_capability_scope)
        self.assertEqual((result.units, result.denominator, result.cut),
                         (legacy.units, legacy.denominator, legacy.cut))

    def test_alias_conflicting_weight_or_lineage_fails(self):
        a = self.pin("a", unit("a", 2))
        for conflicting in (unit("a", 1), unit("a", 2, supersedes="parent")):
            with self.subTest(conflicting=conflicting):
                alias = self.pin("alias", conflicting)
                with self.assertRaisesRegex(ValueError, "aliases disagree"):
                    self.scope(a, alias)

    def test_conserving_partition_replaces_parent_and_keeps_scope(self):
        parent = self.pin("parent", unit("a", 2), unit("a", 1, scope="other-receiver"))
        small = self.pin("small", unit("b", 1, 2, supersedes="a"), requires=(parent,))
        large = self.pin("large", unit("c", 3, 2, supersedes="a"), requires=(parent,))
        outcome = self.scope(small, large)
        self.assertEqual(outcome.denominator, Fraction(3))
        self.assertEqual({row.key for row in outcome.units}, {
            AcceptanceKey("owner", "a", "other-receiver"),
            AcceptanceKey("owner", "b", "receiver"),
            AcceptanceKey("owner", "c", "receiver"),
        })
        with self.assertRaisesRegex(ValueError, "weight conservation"):
            self.scope(small)
        wrong_scope = self.pin("wrong", unit("b", 2, supersedes="a", scope="foreign"), requires=(parent,))
        with self.assertRaisesRegex(ValueError, "pinned parent in scope"):
            self.scope(wrong_scope)

    def test_empty_denominator_is_exact_zero_and_retains_guards(self):
        root = self.pin("empty")
        result = self.scope(root)
        self.assertEqual(result.units, ())
        self.assertEqual(result.denominator, Fraction())
        self.assertIs(type(result.denominator), Fraction)
        self.assertEqual(result.cut.editions, (self.pins[root],))
        self.assertEqual(len(result.cut.guards), 2)

    def test_scope_refuses_missing_or_out_of_grant_pins_and_moved_cut(self):
        absent = self.pin("absent")
        root = self.pin("root", requires=(absent,))
        del self.pins[absent]
        with self.assertRaisesRegex(ValueError, "required edition pin"):
            self.scope(root)

        foreign = self.pin("foreign", namespace="other")
        root = self.pin("root", requires=(foreign,))
        with self.assertRaisesRegex(ValueError, "outside the authorized cut"):
            self.scope(root)

        root = self.pin("root")
        self.client.health.side_effect = [
            {"epoch": 1, "latest_seq": 4, "role_epoch": 1},
            {"epoch": 1, "latest_seq": 5, "role_epoch": 1},
        ]
        with self.assertRaisesRegex(ValueError, "cut moved"):
            self.scope(root)

    def test_refuses_cyclic_partition_and_nonpositive_or_inexact_weights(self):
        cycle = self.pin("cycle", unit("a", 1, supersedes="b"), unit("b", 1, supersedes="a"))
        with self.assertRaises(CycleError):
            self.scope(cycle)
        for top, bottom in ((0, 1), (1, 0), (-1, 2), (True, 1), (1.0, 2)):
            with self.subTest(top=top, bottom=bottom):
                invalid = self.pin("invalid", unit("a", top, bottom))
                with self.assertRaisesRegex(ValueError, "positive integers"):
                    self.scope(invalid)
