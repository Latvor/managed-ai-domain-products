"""Verify the shared text-list validator at the three domain entry points."""

import json
import os
from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
ROOTS = json.loads(os.environ.get("REPOSITORY_ROOTS", "{}"))


def checkout(repo):
    if repo in ROOTS:
        return Path(ROOTS[repo])
    return next((p for p in (ROOT.parent / repo, ROOT.parents[1] / repo / "trunk")
                 if p.is_dir()), ROOT.parent / repo)


sys.path[:0] = [
    str(ROOT),
    str(checkout("managed-ai-domain-media") / "src"),
    str(checkout("managed-ai-domain-writing") / "operations"),
]

from managed_ai_domain_media import tenant_context as media
from communication import tenant_context as writing
from managed_ai_domain_runtime.wire_values import mapping_text_list
import products_tenant_context as products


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
        consumers = (
            (products, "aliases", product_aliases, ("b", "a", "b")),
            (media, "retired_brands", media_brands, ("a", "b")),
            (writing, "retired_names", writing_names, ("b", "a")),
        )
        for module, key, discover, result in consumers:
            with self.subTest(domain=module.__name__):
                self.assertIs(module.mapping_text_list, mapping_text_list)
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


if __name__ == "__main__":
    unittest.main()
