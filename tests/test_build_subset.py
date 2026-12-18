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
        edited = {r["file"] for r in self.manifest["document_removed_passages"] + self.manifest["document_rewritten_sentences"]}
        for rel in out:
            if rel not in ("README.md", "catalogue.json", "pyproject.toml", "requirements.txt", "SUBSET.json", "SUBSET.txt", *edited) and not rel.startswith("reference/"):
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

    def test_the_readme_names_nothing_only_an_omitted_module_defines(self):
        names = build_subset.omitted_only_names(build_subset.plan())
        self.assertTrue(names)
        text = _tree(self.first)["README.md"].decode("utf-8")
        section = ""
        for block in build_subset._readme_blocks(text):
            if block["kind"] == "heading":
                section = block["lines"][0].lstrip("# ").strip()
                continue
            if section in build_subset.GENERATED_HEADINGS or block["kind"] == "blank":
                continue
            with self.subTest(section=section, begins=block["lines"][0][:60]):
                self.assertEqual(build_subset._tokens(block["lines"]) & names, set())

    def test_every_removed_passage_is_listed_and_gone(self):
        removed = self.manifest["readme_removed_passages"]
        self.assertTrue(removed)
        text = _tree(self.first)["README.md"].decode("utf-8")
        upstream = (ROOT / "README.md").read_text(encoding="utf-8")
        for row in removed:
            with self.subTest(section=row["section"], begins=row["begins"]):
                self.assertTrue({"section", "begins", "lines", "names"} <= set(row))
                if row["begins"].startswith("(the whole section"):
                    self.assertIn(f"## {row['section']}", upstream)
                    self.assertNotIn(f"## {row['section']}", text)
                elif not row["begins"].startswith("(heading"):
                    self.assertIn(row["begins"], upstream)
                    self.assertNotIn(row["begins"], text)
        for row in self.manifest["readme_rewritten_sentences"]:
            self.assertIn(row["old"], upstream)
            self.assertIn(row["new"], text)
            if row["old"] not in row["new"]:
                self.assertNotIn(row["old"], text)

    def test_pruning_removes_what_names_an_omitted_name_and_the_sections_it_empties(self):
        sample = (
            "# Title\n\nIntro.\n\n"
            "## Only omitted\n\nCall `gone_function(x)` first.\n\nThen it returns.\n\n"
            "## Mixed\n\n- `kept_function(a)` does one thing.\n- `gone_function(b)` does another.\n\n"
            "## Mixed two\n\n### Sub\n\n- `gone_function(c)` item.\n\n### Other\n\n- `kept_function(d)` item.\n\n"
            "## Nothing about code\n\nPlain words.\n"
        )
        text, removed, _ = build_subset.prune_readme(sample, {"gone_function"}, {"kept_function"})
        self.assertIn("kept_function", text)
        self.assertNotIn("gone_function", text)
        self.assertNotIn("## Only omitted", text)
        self.assertNotIn("Then it returns", text)
        self.assertNotIn("### Sub", text)
        self.assertIn("### Other", text)
        self.assertIn("## Mixed", text)
        self.assertIn("Plain words.", text)
        self.assertIn("Intro.", text)
        self.assertEqual({r["section"] for r in removed}, {"Only omitted", "Mixed", "Mixed two", "Sub"})

    def test_a_cache_the_repository_ignores_does_not_enter_the_edition(self):
        listed = set(build_subset._all_files())
        self.assertTrue(listed)
        self.assertFalse([name for name in listed if ".ruff_cache" in name or "__pycache__" in name or ".pytest_cache" in name])
        self.assertFalse([name for name in _tree(self.first) if ".ruff_cache" in name or "egg-info" in name])

    def test_a_folder_that_is_not_a_checkout_lists_its_own_files_even_inside_another_repository(self):
        """An extracted archive may sit inside some other git repository: that repository's files are not its files."""
        import shutil
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "src"
            copy.mkdir()
            (copy / "a.py").write_text("x = 1\n", encoding="utf-8")
            (copy / "__pycache__").mkdir()
            (copy / "__pycache__" / "a.pyc").write_bytes(b"")
            (copy / "sub").mkdir()
            (copy / "sub" / "b.md").write_text("# b\n", encoding="utf-8")
            with mock.patch.object(build_subset, "ROOT", copy):
                self.assertEqual(build_subset._all_files(), ["a.py", "sub/b.md"])
            shutil.rmtree(copy)

    def test_every_relative_markdown_link_in_the_edition_reaches_a_shipped_file(self):
        tree = _tree(self.first)
        checked = 0
        for rel, raw in tree.items():
            if not rel.endswith(".md"):
                continue
            for target in build_subset.LINK.findall(raw.decode("utf-8")):
                if "://" in target or target.startswith("mailto:"):
                    continue
                resolved = (Path(rel).parent / target).as_posix()
                resolved = Path(__import__("os").path.normpath(resolved)).as_posix()
                checked += 1
                with self.subTest(file=rel, target=target):
                    self.assertTrue(resolved in tree or any(k.startswith(resolved.rstrip("/") + "/") for k in tree))
        self.assertGreater(checked, 10)

    def test_no_shipped_document_outside_the_readme_names_code_only_an_omitted_module_defines(self):
        names = build_subset.omitted_only_names(build_subset.plan())
        for rel, raw in _tree(self.first).items():
            if rel.endswith(".md") and rel != "README.md":
                with self.subTest(file=rel):
                    self.assertEqual(build_subset._tokens(raw.decode("utf-8").split("\n")) & names, set())
        self.assertEqual(build_subset.edition_problems(_tree(self.first), names), [])

    def test_the_journey_practice_document_loses_its_profiler_section_and_the_manifest_says_so(self):
        rel = "practices/continuous-journey-probing-and-cost-profiling.md"
        text = _tree(self.first)[rel].decode("utf-8")
        upstream = (ROOT / rel).read_text(encoding="utf-8")
        self.assertIn("products_journey_profiler", upstream)
        self.assertNotIn("products_journey_profiler", text)
        self.assertIn("## Four-stage continuous graph-coupled probing loop", text)
        rows = [r for r in self.manifest["document_removed_passages"] if r["file"] == rel]
        self.assertEqual([r["section"] for r in rows], ["Structural journey-graph and compounding-cost profiler"])
        for row in self.manifest["document_rewritten_sentences"]:
            self.assertIn(row["old"], (ROOT / row["file"]).read_text(encoding="utf-8"))
            self.assertIn(row["new"], _tree(self.first)[row["file"]].decode("utf-8"))

    def test_the_edition_check_reports_a_dangling_link_and_an_omitted_name_and_the_build_refuses_it(self):
        content = {
            "README.md": b"# T\n\nSee [x](gone.py).\n",
            "practices/a.md": b"# A\n\nRun `gone_function()` and see [y](../missing.json) and [z](b.md) and [w](https://example.org/q).\n",
            "practices/b.md": b"# B\n",
        }
        problems = build_subset.edition_problems(content, {"gone_function"})
        self.assertEqual(
            sorted((p["file"], p["problem"].split()[0]) for p in problems),
            [("README.md", "link"), ("practices/a.md", "link"), ("practices/a.md", "names")],
        )
        self.assertEqual(build_subset.edition_problems({"README.md": b"# T\n\nSee [x](practices/b.md).\n", "practices/b.md": b"# B\n"}, {"gone_function"}), [])

    def test_the_catalogue_describes_the_edition_not_the_full_domain(self):
        out = _tree(self.first)
        catalogue = json.loads(out["catalogue.json"])
        self.assertEqual(catalogue["summary"], build_subset.STANDALONE_SUMMARY)
        readme_row = next(r for r in catalogue["sources"] if r["path"] == "README.md")
        self.assertEqual(readme_row["summary"], out["README.md"].decode("utf-8").split("\n\n")[1].replace("\n", " ").strip())
        # the full package's descriptors keep their own summaries
        self.assertNotEqual(json.loads((ROOT / "catalogue.json").read_bytes())["summary"], catalogue["summary"])


if __name__ == "__main__":
    unittest.main()
