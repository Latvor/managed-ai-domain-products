"""Verify that malformed decision envelopes cannot interrupt Products discovery."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from products_tenant_context import COPY_RULE, discover_tenant_context, domain_record


class ProductsDecisionEnvelopeContract(unittest.TestCase):
    def test_scan_continues_through_null_and_scalar_content(self):
        inner = {"id": "inner", "kind": COPY_RULE, "content": {
            "format": f"{COPY_RULE}/1", "rule_id": "fixture", "use": "retired-term",
            "phrases": [["prior", "label"]], "patterns": [],
        }}
        null = {"id": "null", "kind": "cw-decision", "content": None}
        scalar = {"id": "scalar", "kind": "cw-decision", "content": 3}
        valid = {"id": "valid", "kind": "cw-decision", "content": {
            "provenance": {"domain_record": inner},
        }}
        self.assertIsNone(domain_record(null))
        self.assertIsNone(domain_record(scalar))
        self.assertEqual(domain_record(valid), {**inner, "id": "valid"})
        self.assertIs(domain_record(inner), inner)
        context = discover_tenant_context([null, scalar, valid])
        self.assertEqual(context.sources, ("valid",))
        self.assertEqual(context.retired_terms, (("prior", "label"),))


if __name__ == "__main__":
    unittest.main()
