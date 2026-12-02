"""Optional text normalization and public errors in Products tenant discovery."""

import unittest

from products_tenant_context import TenantContextError, discover_tenant_context


class OptionalTextTest(unittest.TestCase):
    def test_mark_id(self):
        base = {"format": "products-living-product/1", "product_id": "item",
                "display_name": "Item", "status": "retired"}
        cases = (({}, None), ({"mark_id": None}, None), ({"mark_id": "  a b\t"}, "a b"))
        for extra, expected in cases:
            with self.subTest(extra=extra):
                ctx = discover_tenant_context([{"id": "probe", "kind": "products-living-product",
                                                "content": {**base, **extra}}])
                self.assertEqual(ctx.products[0].mark_id, expected)
        for value in ("", " \t\n", 7, False, [], {}):
            with self.subTest(value=value):
                with self.assertRaises(TenantContextError) as caught:
                    discover_tenant_context([{"id": "probe", "kind": "products-living-product",
                                              "content": {**base, "mark_id": value}}])
                self.assertEqual(caught.exception.reason, "invalid-fact")
                self.assertEqual(caught.exception.subject, "probe: mark_id must be non-empty text")
                self.assertEqual(str(caught.exception), "invalid-fact: probe: mark_id must be non-empty text")
