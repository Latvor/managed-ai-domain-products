"""The subset builder: deterministic, free of sibling imports, and accounting for every file."""

import ast
import hashlib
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
        for rel in out:
            if rel not in ("README.md", "catalogue.json", "pyproject.toml", "requirements.txt", "SUBSET.json", "SUBSET.txt") and not rel.startswith("reference/"):
                with self.subTest(file=rel):
                    self.assertEqual(out[rel], (ROOT / rel).read_bytes())
        for tool in build_subset.TOOLING:
            self.assertNotIn(tool, out if tool not in ("pyproject.toml", "requirements.txt") else {})

    def test_the_active_descriptors_are_not_shipped_and_the_full_ones_are_inert_references(self):
        out = _tree(self.first)
        self.assertNotIn("domain.json", out)
        self.assertNotIn("bindings/binding.json", out)
        self.assertFalse({"domain.json", "binding.json"} & {Path(rel).name for rel in out})
        folder = build_subset.REFERENCE_DIR
        self.assertEqual(out[f"{folder}/binding.reference.json"], (ROOT / "bindings" / "binding.json").read_bytes())
        self.assertIn(f"{folder}/NOTICE.txt", out)
        self.assertIs(self.manifest["mountable"], False)
        self.assertEqual(self.manifest["full_domain_usage"], "unavailable")
        for rel in ("domain.json", "bindings/binding.json"):
            self.assertIn("reference_copy", self.manifest["omitted"][rel])
        # Only the catalogue digest differs from the full descriptor, and it names the catalogue shipped here.
        full = json.loads((ROOT / "domain.json").read_bytes())
        ref = json.loads(out[f"{folder}/domain.reference.json"])
        self.assertEqual(ref["catalogue"]["sha256"], hashlib.sha256(out["catalogue.json"]).hexdigest())
        full["catalogue"]["sha256"] = ref["catalogue"]["sha256"]
        self.assertEqual(ref, full)

    def test_the_catalogue_lists_shipped_content_with_the_bytes_and_hashes_shipped(self):
        import products_sensor_discovery_binding as binding

        out = _tree(self.first)
        folder = build_subset.REFERENCE_DIR
        summary = binding.check_products_catalogue(self.first / "catalogue.json", self.first / folder / "domain.reference.json")
        self.assertTrue(summary["valid"])
        rows = json.loads(out["catalogue.json"])["sources"]
        self.assertEqual(self.manifest["catalogue"]["dropped_rows"], [])
        self.assertEqual(self.manifest["catalogue"]["sources"], len(rows))
        for row in rows:
            self.assertIn(row["path"], out)
        upstream = {r["path"]: r for r in json.loads((ROOT / "catalogue.json").read_bytes())["sources"]}
        readme = next(r for r in rows if r["path"] == "README.md")
        self.assertEqual(readme["sha256"], hashlib.sha256(out["README.md"]).hexdigest())
        self.assertNotEqual(readme["sha256"], upstream["README.md"]["sha256"])

    def test_a_row_for_content_that_is_not_shipped_is_dropped(self):
        upstream = (ROOT / "catalogue.json").read_text(encoding="utf-8")
        content = {row["path"]: b"x" for row in json.loads(upstream)["sources"] if row["path"] != "workflow_records.json"}
        text, dropped = build_subset.regenerated_catalogue(upstream, content)
        self.assertEqual(dropped, [row["id"] for row in json.loads(upstream)["sources"] if row["path"] == "workflow_records.json"])
        self.assertNotIn("workflow_records.json", {r["path"] for r in json.loads(text)["sources"]})

    def test_the_readme_opens_with_install_and_test_and_marks_full_domain_usage_unavailable(self):
        text = _tree(self.first)["README.md"].decode("utf-8")
        first = text.index("## Read this first")
        self.assertLess(first, text.index("## Practices"))
        head = text[first:text.index("## Practices")]
        for needle in ('python -m pip install ".[test]"', "python -m pytest", "unavailable", "not a domain you can mount"):
            self.assertIn(needle, head)
        for gone in ("materialize_domain_store", "adopt_workflows", "public_edition.py", "build_subset.py", "](domain.json)"):
            self.assertNotIn(gone, text)
        self.assertEqual(text.count("## Mount and resolve"), 1)
        self.assertIn("unavailable in this edition", text)

    def test_the_identity_comes_from_the_bytes_alone(self):
        self.assertEqual(build_subset.identify(self.first), build_subset.identify(self.second))
        files = {rel: row for rel, row in self.manifest["files"].items()}
        out = _tree(self.first)
        self.assertEqual(set(files), set(out) - {"SUBSET.json"})
        for rel, row in files.items():
            self.assertEqual((row["bytes"], row["sha256"]), (len(out[rel]), hashlib.sha256(out[rel]).hexdigest()))
        listing = "".join(
            f"{hashlib.sha256(out[rel]).hexdigest()}  {len(out[rel])}  {rel}\n" for rel in sorted(out, key=lambda r: r.encode("utf-8"))
        )
        self.assertEqual(build_subset.identify(self.first)["listing_sha256"], hashlib.sha256(listing.encode("utf-8")).hexdigest())

    def test_the_tree_id_matches_git_for_a_known_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "sub").mkdir()
            (root / "a.txt").write_bytes(b"hello\n")
            (root / "sub" / "empty.txt").write_bytes(b"")
            (root / "sub" / "b.txt").write_bytes(b"x")
            # The id git gives these three files with core.autocrlf off, mode 100644.
            self.assertEqual(build_subset.identify(root)["tree"], "f5ee2b3a2a8b823bf7b9861db4842e9fe9bcf06a")
            # Line endings are bytes like any others: converting them changes the identity, not a setting.
            (root / "a.txt").write_bytes(b"hello\r\n")
            self.assertNotEqual(build_subset.identify(root)["tree"], "f5ee2b3a2a8b823bf7b9861db4842e9fe9bcf06a")


if __name__ == "__main__":
    unittest.main()
