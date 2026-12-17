"""The subset builder: deterministic, free of sibling imports, and accounting for every file."""

import ast
import json
import tempfile
import unittest
from pathlib import Path

import build_subset
import public_edition as pe

ROOT = Path(__file__).resolve().parents[1]


def _tree(out):
    return {p.relative_to(out).as_posix(): p.read_bytes() for p in sorted(out.rglob("*")) if p.is_file()}


class SubsetBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.first, cls.second = base / "one", base / "two"
        cls.manifest = build_subset.build(cls.first, "source-tree-id")
        build_subset.build(cls.second, "source-tree-id")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_two_builds_are_byte_identical_in_the_same_order(self):
        self.assertEqual(list(_tree(self.first)), list(_tree(self.second)))
        self.assertEqual(_tree(self.first), _tree(self.second))

    def test_no_shipped_python_imports_a_sibling(self):
        """No import statement, no import-skip and no dynamic import of a sibling in a shipped file.

        Guard tests that assert the absence of such imports name the packages as text; that is not an import.
        """
        for rel in self.manifest["shipped_python"]:
            with self.subTest(file=rel):
                path = self.first / rel
                names = set(pe._imports(path)) | pe._optional(path)
                for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                    if isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) in ("import_module", "__import__", "find_spec"):
                        names |= {a.value for a in node.args[:1] if isinstance(a, ast.Constant) and isinstance(a.value, str)}
                self.assertFalse({n.split(".")[0] for n in names} & set(pe.SIBLINGS))

    def test_every_python_file_is_shipped_or_omitted_with_a_reason(self):
        every = {p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*.py") if "__pycache__" not in p.parts and ".git" not in p.parts}
        shipped, omitted = set(self.manifest["shipped_python"]), set(self.manifest["omitted"])
        self.assertEqual(shipped | omitted, every | {r for r in omitted if not r.endswith(".py")})
        self.assertFalse(shipped & omitted)
        for rel, row in self.manifest["omitted"].items():
            with self.subTest(file=rel):
                self.assertTrue(row["reason"])
                if row["reason"] == "needs sibling packages":
                    self.assertTrue(row["needs"])

    def test_every_test_module_is_shipped_omitted_or_tooling(self):
        record = pe.compute()
        for rel in record["test_modules"]:
            with self.subTest(file=rel):
                self.assertIn(rel, set(self.manifest["shipped_tests"]) | set(self.manifest["omitted"]))

    def test_private_dependencies_are_accounted_for_with_what_they_load_in_turn(self):
        deps = self.manifest["private_dependencies"]
        self.assertEqual(set(deps), set(self.manifest["omitted_because_of"]))
        self.assertEqual(deps["coord_ecosystem"]["loads_in_turn"], ["managed_ai_node"])
        for module, row in deps.items():
            self.assertGreater(row["omitted_files"], 0, module)
        self.assertLessEqual(set(sum((r["loads_in_turn"] for r in deps.values()), [])), set(pe.SIBLINGS))

    def test_manifest_and_generated_files(self):
        out = _tree(self.first)
        self.assertEqual(json.loads(out["SUBSET.json"]), self.manifest)
        self.assertEqual(self.manifest["sibling_imports"], 0)
        self.assertEqual(self.manifest["source_tree"], "source-tree-id")
        self.assertEqual(out["LICENSE"], (ROOT / "LICENSE").read_bytes())
        self.assertNotIn(b"public_edition", out["pyproject.toml"])
        self.assertIn(b"pytest==9.2.0", out["requirements.txt"])
        for rel in ("README.md", "domain.json", "catalogue.json"):
            self.assertEqual(out[rel], (ROOT / rel).read_bytes())
        for tool in build_subset.TOOLING:
            self.assertNotIn(tool, out if tool not in ("pyproject.toml", "requirements.txt") else {})


if __name__ == "__main__":
    unittest.main()
