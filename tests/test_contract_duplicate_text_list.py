"""Verify the shared text-list validator at the three domain entry points."""

import importlib.util
import json
import os
from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
# The Media and Writing readers live in sibling packages that are not published to an index. Their
# source directories come from configuration: `MANAGED_AI_SIBLING_SRC` (a path-separator list) and
# `REPOSITORY_ROOTS` (a JSON map to checkout roots). Failing both, the directories next to this one
# are probed for the packages by what they contain, not by what they are called.
WANTED = ("managed_ai_domain_media", "communication", "managed_ai_domain_runtime")
ROOTS = json.loads(os.environ.get("REPOSITORY_ROOTS", "{}"))


def _holds_wanted(directory):
    return any((directory / name).is_dir() for name in WANTED)


def sibling_sources():
    found = [Path(p) for p in os.environ.get("MANAGED_AI_SIBLING_SRC", "").split(os.pathsep) if p.strip()]
    checkouts = [Path(value) for value in ROOTS.values()]
    for parent in (ROOT.parent, ROOT.parents[1]):
        checkouts += [child for child in sorted(parent.iterdir()) if child.is_dir()]
    for checkout in checkouts:
        for base in (checkout, checkout / "trunk"):
            found += [base / part for part in ("src", "operations") if _holds_wanted(base / part)]
    return found


sys.path[:0] = [str(ROOT), *dict.fromkeys(str(path) for path in sibling_sources())]
_missing = [name for name in WANTED if importlib.util.find_spec(name) is None]
if _missing:
    raise unittest.SkipTest(
        "needs sibling import modules that are not importable: " + ", ".join(_missing)
        + " (set MANAGED_AI_SIBLING_SRC to their source directories)"
    )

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
        # Products and Media bind the shared runtime validator itself. Writing
        # carries its own reader without the runtime dependency, so it must
        # match the shared validator value for value and message for message.
        consumers = (
            (products, "aliases", product_aliases, ("b", "a", "b"), True),
            (media, "retired_brands", media_brands, ("a", "b"), True),
            (writing, "retired_names", writing_names, ("b", "a"), False),
        )
        for module, key, discover, result, binds_shared in consumers:
            with self.subTest(domain=module.__name__):
                if binds_shared:
                    self.assertIs(module.mapping_text_list, mapping_text_list)
                else:
                    self.assertIs(getattr(module, "mapping_text_list", mapping_text_list),
                                  mapping_text_list)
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


if __name__ == "__main__":
    unittest.main()
