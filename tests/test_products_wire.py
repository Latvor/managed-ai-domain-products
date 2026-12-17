"""The standard-library readers of Products wire values, with no sibling package."""

import unittest

from products_wire import decode_domain_record, mapping_text, mapping_text_list

KINDS = ("products-copy-rule", "products-brand-mark")


class MappingTextTest(unittest.TestCase):
    def test_returns_stripped_text(self):
        self.assertEqual(mapping_text({"k": "  a b\t"}, "k"), "a b")

    def test_optional_accepts_missing_and_null_only(self):
        self.assertIsNone(mapping_text({}, "k", optional=True))
        self.assertIsNone(mapping_text({"k": None}, "k", optional=True))
        for value in ("", " \t\n", 7, False, [], {}):
            with self.subTest(value=value), self.assertRaises(ValueError) as caught:
                mapping_text({"k": value}, "k", optional=True)
            self.assertEqual(str(caught.exception), "k must be non-empty text")

    def test_required_refuses_missing_and_null(self):
        for content in ({}, {"k": None}, {"k": " "}):
            with self.subTest(content=content), self.assertRaises(ValueError):
                mapping_text(content, "k")

    def test_invalid_builds_the_exception_raised(self):
        class Mine(Exception):
            pass

        with self.assertRaises(Mine) as caught:
            mapping_text({}, "k", invalid=lambda problem: Mine(f"x: {problem}"))
        self.assertEqual(str(caught.exception), "x: k must be non-empty text")


class MappingTextListTest(unittest.TestCase):
    def test_missing_and_empty_are_empty(self):
        self.assertEqual(mapping_text_list({}, "k"), ())
        self.assertEqual(mapping_text_list({"k": []}, "k"), ())

    def test_strips_and_keeps_order_and_repeats(self):
        self.assertEqual(mapping_text_list({"k": [" b ", "a\t", "b"]}, "k"), ("b", "a", "b"))

    def test_refuses_anything_but_a_list_of_non_empty_text(self):
        for value in ("a", None, [" "], [""], ["b", 7], ("a",)):
            with self.subTest(value=value), self.assertRaises(ValueError) as caught:
                mapping_text_list({"k": value}, "k")
            self.assertEqual(str(caught.exception), "k must be a list of non-empty text")


class DecodeDomainRecordTest(unittest.TestCase):
    inner = {"id": "inner", "kind": "products-copy-rule", "content": {"format": "x"}}

    def test_a_listed_kind_is_returned_as_it_is(self):
        self.assertIs(decode_domain_record(self.inner, KINDS), self.inner)

    def test_a_decision_yields_its_typed_record_with_the_decision_id(self):
        decision = {"id": "d", "kind": "cw-decision", "content": {"provenance": {"domain_record": self.inner}}}
        self.assertEqual(decode_domain_record(decision, KINDS), {**self.inner, "id": "d"})

    def test_everything_else_is_none(self):
        other = {"id": "o", "kind": "products-other", "content": {}}
        unlisted = {"id": "u", "kind": "cw-decision", "content": {"provenance": {"domain_record": other}}}
        cases = (
            other, unlisted, "text", None,
            {"id": "n", "kind": "cw-decision", "content": None},
            {"id": "s", "kind": "cw-decision", "content": 3},
            {"id": "p", "kind": "cw-decision", "content": {"provenance": None}},
            {"id": "q", "kind": "cw-decision", "content": {"provenance": {"domain_record": 5}}},
        )
        for case in cases:
            with self.subTest(case=case):
                self.assertIsNone(decode_domain_record(case, KINDS))


if __name__ == "__main__":
    unittest.main()
