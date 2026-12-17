"""Verify the shared text-list validator at the three domain entry points."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _sibling_sources

_sibling_sources.require("managed_ai_domain_media", "communication", "managed_ai_domain_runtime", "managed_ai_information")

from managed_ai_domain_media import tenant_context as media
from communication import tenant_context as writing
from managed_ai_domain_runtime.wire_values import mapping_text_list
from managed_ai_information.core.wire_values import mapping_text
from managed_ai_information.store.domain_api import decode_domain_record
import products_tenant_context as products
import products_wire


def product_aliases(fields):
    row = {"id": "fixture", "kind": products.LIVING_PRODUCT, "content": {
        "format": f"{products.LIVING_PRODUCT}/1", "product_id": "example",
        "display_name": "Sample work", "status": "retired", **fields,
    }}
    return products.discover_tenant_context([row]).products[0].aliases


def media_brands(fields):
    return media.TenantMediaContext.from_wire(
        {"format": media.CONTEXT_FORMAT, **fields}, "fixture"
    ).retired_brands


def writing_names(fields):
    return writing.TenantCommunicationContext.from_wire({
        "format": writing.CONTEXT_FORMAT, "endorsed_name": "Sample work",
        "display_name": "Sample", "authority_graph": "sample-communication",
        "voice_authority_head": "sample-voice", "design_graphs": ["sample-design"],
        **fields,
    }, "fixture").retired_names


class SharedTextListContract(unittest.TestCase):
    def test_wrapper_normalization_and_public_policy(self):
        # Media binds the shared runtime validator itself. Products and Writing
        # carry their own readers without the sibling dependency, so each must
        # match the shared validator value for value and message for message.
        consumers = (
            (products, "aliases", product_aliases, ("b", "a", "b"), False),
            (media, "retired_brands", media_brands, ("a", "b"), True),
            (writing, "retired_names", writing_names, ("b", "a"), False),
        )
        for module, key, discover, result, binds_shared in consumers:
            with self.subTest(domain=module.__name__):
                if binds_shared:
                    self.assertIs(module.mapping_text_list, mapping_text_list)
                else:
                    self.assertIsNot(getattr(module, "mapping_text_list", None), mapping_text_list)
                    self.assert_matches_shared_validator(module, key)
                self.assertEqual(discover({}), ())
                self.assertEqual(discover({key: []}), ())
                fields = {key: [" b ", "a\t", "b"]}
                self.assertEqual(module._texts(fields, key, "fixture"), ("b", "a", "b"))
                self.assertEqual(discover(fields), result)
                for invalid in ("a", None, [" "], ["b", 7]):
                    with self.subTest(value=invalid), self.assertRaises(module.TenantContextError) as caught:
                        discover({key: invalid})
                    self.assertEqual(caught.exception.reason, "invalid-fact")
                    self.assertEqual(str(caught.exception),
                                     f"invalid-fact: fixture: {key} must be a list of non-empty text")

    def assert_matches_shared_validator(self, module, key):
        samples = ({}, {key: []}, {key: [" b ", "a\t", "b"]}, {key: ["x"]},
                   {key: "a"}, {key: None}, {key: [" "]}, {key: ["b", 7]},
                   {key: ("a",)}, {key: [""]})
        for fields in samples:
            with self.subTest(shared_sample=fields):
                try:
                    expected = mapping_text_list(fields, key)
                except ValueError as shared_error:
                    with self.assertRaises(module.TenantContextError) as caught:
                        module._texts(fields, key, "fixture")
                    self.assertEqual(caught.exception.reason, "invalid-fact")
                    self.assertEqual(str(caught.exception),
                                     f"invalid-fact: fixture: {shared_error}")
                else:
                    self.assertEqual(module._texts(fields, key, "fixture"), expected)


class SharedReadersMatch(unittest.TestCase):
    """Products' own readers agree with the sibling readers for the same job."""

    def test_mapping_text(self):
        for content in ({}, {"k": None}, {"k": "  a b\t"}, {"k": ""}, {"k": " \t\n"}, {"k": 7}, {"k": False}, {"k": []}):
            for optional in (False, True):
                with self.subTest(content=content, optional=optional):
                    outcomes = []
                    for reader in (mapping_text, products_wire.mapping_text):
                        try:
                            outcomes.append(("ok", reader(content, "k", optional=optional, invalid=ValueError)))
                        except ValueError as error:
                            outcomes.append(("error", str(error)))
                    self.assertEqual(outcomes[0], outcomes[1])

    def test_decode_domain_record(self):
        kinds = ("products-copy-rule",)
        inner = {"id": "inner", "kind": "products-copy-rule", "content": {"format": "x"}}
        other = {"id": "o", "kind": "products-other", "content": {}}
        records = (
            inner, other, {"id": "n", "kind": "cw-decision", "content": None},
            {"id": "s", "kind": "cw-decision", "content": 3},
            {"id": "v", "kind": "cw-decision", "content": {"provenance": {"domain_record": inner}}},
            {"id": "u", "kind": "cw-decision", "content": {"provenance": {"domain_record": other}}},
        )
        for record in records:
            with self.subTest(record=record):
                self.assertEqual(decode_domain_record(record, kinds), products_wire.decode_domain_record(record, kinds))

    def test_error_reasons(self):
        with self.assertRaises(ValueError):
            products.TenantContextError("not-a-reason", "x")
        error = products.TenantContextError("invalid-fact", "s: k must be non-empty text")
        self.assertEqual((error.reason, str(error)), ("invalid-fact", "invalid-fact: s: k must be non-empty text"))


if __name__ == "__main__":
    unittest.main()
