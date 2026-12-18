"""Build the standalone edition of this package: only code that imports no sibling package.

    python build_subset.py <output-dir> [--source-tree <id>] [--name <distribution>] [--version <version>]
    python build_subset.py --identify <dir>

The edition is produced from the files beside this script, deterministically: the same source
gives the same bytes in the same order. It holds every module and test module that the edition
record (public-edition.json) shows needs no sibling package, with its test helpers, and every
non-code file except the upstream tooling. It is a library and a set of examples, not a domain:
the active domain.json and bindings/binding.json are not shipped, the full descriptors are kept
as inert reference copies that no loader looks for, the source catalogue lists shipped content
only, and the README is rewritten to say how to install and test it and that full-domain usage
is unavailable. It adds a pyproject.toml, a requirements.txt, and SUBSET.json and SUBSET.txt that
list each omission with its reason and each shipped file with its size and SHA-256. Nothing in it
imports, or names in an import skip, a sibling package. The full package, with its complete test
suite, stays as it is; this tool never changes it.

--identify prints the identity of a built tree from its bytes alone: the git tree id (regular files,
mode 100644, no line-ending or attribute filter) and the SHA-256 of the sorted per-file listing.
It does not read any git setting, so the same bytes give the same identity everywhere.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import public_edition as pe

ROOT = pe.ROOT
# Upstream tooling and its own tests: they describe and build the full package, so they are not shipped.
TOOLING = frozenset({
    "build_subset.py", "public_edition.py", "public-edition.json", "pyproject.toml", "requirements.txt",
    "tests/test_build_subset.py", "tests/test_public_edition_partition.py", "tests/test_pyproject.py",
})
SKIP_PARTS = {"__pycache__", ".git", ".pytest_cache"}

# The active descriptors are not shipped: a loader that finds them would treat the tree as a mountable
# domain, whose entry points are among the omitted modules. The tests that read them read these inert
# reference copies instead, under names no loader looks for.
REFERENCE_DIR = "reference/full-domain"
DESCRIPTORS = {
    "domain.json": f"{REFERENCE_DIR}/domain.reference.json",
    "bindings/binding.json": f"{REFERENCE_DIR}/binding.reference.json",
}
REFERENCE_NOTICE = f"{REFERENCE_DIR}/NOTICE.txt"
README_UNAVAILABLE = "Mount and resolve"
README_PROVENANCE = "Running without the sibling packages"


def _all_files() -> list[str]:
    """Every file of the package a reader of the repository would see: tracked files and untracked files the
    repository does not ignore. A cache an editor, linter or test runner left in the working tree is not part
    of the package and must not change the edition. In a folder that is not itself a git checkout (an
    extracted archive, which may sit inside another repository), every file outside SKIP_PARTS."""
    try:
        if not (ROOT / ".git").exists():
            raise OSError("not a checkout")
        listed = subprocess.run(
            ["git", "-C", str(ROOT), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            capture_output=True, check=True, creationflags=0x08000000 if os.name == "nt" else 0,
        ).stdout.decode("utf-8").split("\0")
        return sorted({name for name in listed if name and (ROOT / name).is_file() and not (SKIP_PARTS & set(Path(name).parts))})
    except (OSError, subprocess.CalledProcessError):
        found = []
        for path in sorted(ROOT.rglob("*")):
            parts = path.relative_to(ROOT).parts
            if path.is_file() and not (SKIP_PARTS & set(parts)):
                found.append(path.relative_to(ROOT).as_posix())
        return found


def _module_path(name: str) -> str:
    return name.replace(".", "/") + ".py"


def _helper_closure(tests: list[str], index: dict[str, Path]) -> set[str]:
    """Test helper modules (under tests/) that the kept tests import, directly or through each other."""
    keep: set[str] = set()
    queue = list(tests)
    while queue:
        rel = queue.pop()
        for name in pe._imports(ROOT / rel):
            for candidate in (name, name.split(".")[0]):
                target = index.get(candidate)
                if target is not None and target.parent == ROOT / "tests":
                    helper = target.relative_to(ROOT).as_posix()
                    if helper not in keep and helper not in tests:
                        keep.add(helper)
                        queue.append(helper)
                    break
    return keep


def plan() -> dict:
    record = pe.compute()
    index = pe._local_index()
    code_in = {}
    omitted = {}
    for name, needs in record["production_modules"].items():
        rel = _module_path(name)
        if needs:
            omitted[rel] = {"reason": "needs sibling packages", "needs": needs}
        else:
            code_in[rel] = None
    tests_in = []
    for rel, row in record["test_modules"].items():
        if rel in TOOLING:
            continue
        if row["needs"] or row["skips_without"]:
            omitted[rel] = {"reason": "needs sibling packages", "needs": sorted(set(row["needs"]) | set(row["skips_without"])),
                            "declared_tests": row["declared_tests"]}
        else:
            tests_in.append(rel)
    helpers = _helper_closure(tests_in, index)
    helper_files = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "tests").glob("*.py") if not p.name.startswith("test_"))
    for rel in helper_files:
        if rel not in helpers and rel not in TOOLING:
            omitted[rel] = {"reason": "test helper used only by omitted tests"}
    all_files = _all_files()
    shipped = []
    for rel in all_files:
        if rel in TOOLING or rel in omitted:
            continue
        if rel in DESCRIPTORS:
            omitted[rel] = {"reason": "active domain descriptor, not shipped: the edition is not a mountable domain",
                            "reference_copy": DESCRIPTORS[rel]}
            continue
        if rel.endswith(".py"):
            if rel in code_in or rel in tests_in or rel in helpers:
                shipped.append(rel)
            else:
                omitted[rel] = {"reason": "not part of the sibling-free set"}
        else:
            shipped.append(rel)
    for rel in sorted(TOOLING & set(all_files)):
        omitted[rel] = {"reason": "upstream tooling, replaced or not shipped"}
    return {"shipped": sorted(shipped), "omitted": dict(sorted(omitted.items())), "tests": sorted(tests_in)}


def _pyproject(shipped: list[str], name: str, version: str) -> str:
    import json as _json

    top = sorted(Path(r).stem for r in shipped if r.endswith(".py") and "/" not in r)
    packages = [p for p in ("bindings", "capture") if f"{p}/__init__.py" in shipped]
    modules = ",\n".join(f'    "{m}"' for m in top)
    testpaths = [p for p in ("tests", "bindings/conformance") if any(r.startswith(p + "/") and Path(r).name.startswith("test_") for r in shipped)]
    return f'''[build-system]
requires = ["setuptools==84.2.1"]
build-backend = "setuptools.build_meta"

[project]
name = "{name}"
version = "{version}"
description = "Products practices, checks and examples as a standalone library: no sibling packages, not a mountable domain."
readme = "README.md"
requires-python = ">=3.12"
license = "MIT"
license-files = ["LICENSE"]
dependencies = []

[project.optional-dependencies]
test = ["pytest==9.2.0"]

# This edition holds the Python modules and tests that need no sibling package. It ships no
# domain.json and no bindings/binding.json, so it cannot be mounted as a domain: see SUBSET.txt.
[tool.setuptools]
packages = {_json.dumps(packages)}
py-modules = [
{modules},
]

[tool.pytest.ini_options]
testpaths = {_json.dumps(testpaths)}
'''


FIRST_READ = """## Read this first: the standalone edition

This tree is the standalone edition of the Products package: a library of checks and an example set. It
holds the Python modules and tests that import no sibling package, and every non-code file the package
ships. It is not a domain you can mount, and it is not offered for mounting: it has no `domain.json` and no
`bindings/binding.json`, and it has no implementation of the four binding ports (intake, propose, evidence
and publish). Full-domain usage (mounting, materializing a store, running the ports) is unavailable here.

Install and test. Python 3.12 or later; nothing else is needed at run time.

    python -m pip install ".[test]"      # or: python -m pip install -r requirements.txt
    python -m pytest

`pyproject.toml` pins the build backend and the test runner. `SUBSET.txt` says what the edition leaves out and
`SUBSET.json` lists every omitted file with its reason and every shipped file with its size and SHA-256.
Every README passage that described a function of an omitted module has been removed from this file, and
`SUBSET.json` lists each removed passage. The descriptors of the full domain are kept as reference copies in `reference/full-domain/`, under names no
loader looks for; the tests that check them read them there.
"""

UNAVAILABLE = """## Mount and resolve (unavailable in this edition)

The full package is mounted as a domain through its descriptor and its binding. This edition ships neither
at the paths a loader reads, so it cannot be mounted or materialized into a store, and the four binding
ports are not implemented here. That use is available only in the full package.
"""

PROVENANCE = """## About this edition

Part of the full package imports sibling packages that are not published to an index. This edition holds the
part that imports none, so it installs and tests with the Python standard library and the pinned test runner
alone. It is built from the full package by a tool that is not shipped here. The build is deterministic.
`SUBSET.json` names every omitted file with its reason and the sibling import modules it needs.
"""


def _sections(text: str) -> list[tuple[str, str]]:
    """Split Markdown into (heading, text) pieces at second-level headings; the first piece has an empty heading."""
    parts = re.split(r"(?m)^(?=## )", text)
    pieces = []
    for part in parts:
        match = re.match(r"## (.*)\n", part)
        pieces.append((match.group(1).strip() if match else "", part))
    return pieces


def subset_readme(text: str, names: set[str] | None = None, shipped: set[str] | None = None) -> tuple[str, list[dict], list[dict]]:
    """The README of the standalone edition: first-read guidance, no mounting guidance, no tool names, and no
    passage that names something only an omitted module defines. Returns the text and the removed passages."""
    pieces = _sections(text)
    headings = [h for h, _ in pieces]
    for needed in (README_UNAVAILABLE, README_PROVENANCE):
        if headings.count(needed) != 1:
            raise SystemExit(f"README has no single section {needed!r}: the standalone README cannot be derived")
    out = []
    for heading, part in pieces:
        if heading == "":
            # The title and the introduction, then the first-read section.
            out.append(part if part.endswith("\n\n") else part.rstrip("\n") + "\n\n")
            out.append(FIRST_READ + "\n")
        elif heading == README_UNAVAILABLE:
            out.append(UNAVAILABLE + "\n")
        elif heading == README_PROVENANCE:
            out.append(PROVENANCE + "\n")
        else:
            out.append(part)
    return prune_readme("".join(out), names or set(), shipped)


STANDALONE_SUMMARY = (
    "Standalone edition of the Products package: practices, schemas, checks and validators that need no "
    "sibling package. It is not a mountable domain; see README.md."
)
GENERATED_HEADINGS = ("Read this first: the standalone edition", "Mount and resolve (unavailable in this edition)", "About this edition")
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_ITEM = re.compile(r"^\s*([-*]|\d+\.)\s")


def _top_names(path: Path) -> set[str]:
    """Public top-level names a module defines (functions, classes, assigned constants), and its own module name."""
    names = set() if path.parent.name == "bindings" else {path.stem}  # a port module's name (intake, evidence) is an ordinary word
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return {n for n in names if not n.startswith("_")}


def shipped_names(plan_: dict) -> set[str]:
    """Names defined by the shipped production modules."""
    found: set[str] = set()
    for rel in plan_["shipped"]:
        if rel.endswith(".py") and not rel.startswith("tests/") and "/conformance/" not in rel and rel not in TOOLING:
            found |= _top_names(ROOT / rel)
    return found


def omitted_only_names(plan_: dict) -> set[str]:
    """Names defined by the omitted production modules and by no shipped one: what the edition cannot provide."""
    def production(rel: str) -> bool:
        return rel.endswith(".py") and not rel.startswith("tests/") and "/conformance/" not in rel and rel not in TOOLING

    shipped: set[str] = set()
    for rel in plan_["shipped"]:
        if production(rel):
            shipped |= _top_names(ROOT / rel)
    omitted: set[str] = set()
    for rel, row in plan_["omitted"].items():
        if production(rel) and row.get("reason") == "needs sibling packages":
            omitted |= _top_names(ROOT / rel)
    return omitted - shipped


def _readme_blocks(text: str) -> list[dict]:
    """Split Markdown into headings, fenced blocks, list items and paragraphs, keeping every line."""
    lines = text.split("\n")
    blocks: list[dict] = []
    current: list[str] = []
    kind = "text"
    fence = False

    def flush(kind_: str = "text"):
        nonlocal current
        if current:
            blocks.append({"kind": kind, "lines": current})
            current = []

    for line in lines:
        if line.strip().startswith("```"):
            if not fence:
                flush()
                kind = "fence"
            current.append(line)
            fence = not fence
            if not fence:
                flush()
                kind = "text"
            continue
        if fence:
            current.append(line)
            continue
        if line.strip() == "":
            flush()
            blocks.append({"kind": "blank", "lines": [line]})
            kind = "text"
        elif line.startswith("#"):
            flush()
            blocks.append({"kind": "heading", "lines": [line], "level": len(line) - len(line.lstrip("#"))})
        elif _ITEM.match(line):
            flush()
            kind = "text"
            current.append(line)
        else:
            current.append(line)
    flush()
    return blocks


def _tokens(block_lines: list[str]) -> set[str]:
    """Names a block refers to: inside backticks, in a link target, or written with an underscore."""
    text = "\n".join(block_lines)
    spans = re.findall(r"`([^`]+)`", text) + re.findall(r"\]\(([^)]+)\)", text) + re.findall(r"\b\w+_\w+\b", text)
    return {word for span in spans for word in _NAME.findall(span)}


README_REWRITES = (
    ("Nine gates read captured markup or a published receipt", "These gates read captured markup or a published receipt"),
    ("the shared `profiling.py sensor-discovery` engine", "the shared `profiling.py sensor-discovery` engine, which this edition does not ship"),
)


def prune_readme(text: str, names: set[str], shipped: set[str] | None = None) -> tuple[str, list[dict], list[dict]]:
    """Remove from a README what describes functions only an omitted module provides.

    A second-level section whose references to code are all to omitted names is removed whole. In a section
    that also refers to shipped code, each paragraph, list item and code block that refers to an omitted name
    is removed. A heading left with nothing under it goes too. Generated sections are kept. Returns the text,
    a record of each removed passage and a record of each sentence rewritten to stay true after the removal."""
    shipped = shipped or set()
    blocks = _readme_blocks(text)
    removed: list[dict] = []
    keep = [True] * len(blocks)
    # sections: index ranges of second-level headings
    starts = [i for i, b in enumerate(blocks) if b["kind"] == "heading" and b["level"] == 2]
    ends = starts[1:] + [len(blocks)]
    for start, end in zip(starts, ends):
        heading = blocks[start]["lines"][0].lstrip("# ").strip()
        if heading in GENERATED_HEADINGS:
            continue
        body = range(start + 1, end)
        omitted_hits = {i: sorted(_tokens(blocks[i]["lines"]) & names) for i in body if blocks[i]["kind"] not in ("blank", "heading")}
        refers_omitted = any(omitted_hits.values())
        # An ordinary word that some shipped module also defines (route, window) does not show the section is about shipped code.
        specific = {n for n in shipped if "_" in n or n[:1].isupper()}
        refers_shipped = any(_tokens(blocks[i]["lines"]) & specific for i in body if blocks[i]["kind"] not in ("blank", "heading") and not omitted_hits[i])
        if refers_omitted and not refers_shipped:
            for i in range(start, end):
                keep[i] = False
            removed.append({"section": heading, "begins": "(the whole section: every reference to code is to an omitted module)",
                            "lines": sum(len(blocks[i]["lines"]) for i in range(start, end)), "names": sorted({n for h in omitted_hits.values() for n in h})[:6]})
            continue
        for i, hit in omitted_hits.items():
            if hit:
                keep[i] = False
                removed.append({"section": heading, "begins": blocks[i]["lines"][0].strip()[:90], "lines": len(blocks[i]["lines"]), "names": hit[:6]})
    # a heading with no kept content before the next heading of its own or a higher level goes too
    for i, block in enumerate(blocks):
        if block["kind"] != "heading" or not keep[i] or block["lines"][0].lstrip("# ").strip() in GENERATED_HEADINGS or i == 0:
            continue
        has_content = False
        for j in range(i + 1, len(blocks)):
            other = blocks[j]
            if other["kind"] == "heading" and other["level"] <= block["level"]:
                break
            if keep[j] and other["kind"] not in ("blank", "heading"):
                has_content = True
                break
        if not has_content:
            keep[i] = False
            removed.append({"section": block["lines"][0].lstrip("# ").strip(), "begins": "(heading with nothing left under it)", "lines": 1, "names": []})
    out_lines: list[str] = []
    previous_blank = False
    for i, block in enumerate(blocks):
        if not keep[i]:
            continue
        if block["kind"] == "blank":
            if previous_blank:
                continue
            previous_blank = True
        else:
            previous_blank = False
        out_lines.extend(block["lines"])
    pruned = "\n".join(out_lines).rstrip("\n") + "\n"
    rewritten = []
    for old, new in README_REWRITES:
        if old in pruned:
            pruned = pruned.replace(old, new)
            rewritten.append({"old": old, "new": new})
    return pruned, removed, rewritten



LINK = re.compile(r"\]\(([^)\s#]+)(?:#[^)]*)?\)")
CHECKED_TEXT = (".md", ".txt")
GENERATED_TEXT = ("SUBSET.txt", REFERENCE_NOTICE)


def prune_documents(content: dict[str, bytes], names: set[str], shipped: set[str]) -> tuple[list[dict], list[dict]]:
    """Apply the README rule to every other shipped Markdown document, in place. Returns the removed passages
    and the rewritten sentences."""
    removed: list[dict] = []
    rewritten: list[dict] = []
    for rel in sorted(content):
        if not rel.endswith(".md") or rel == "README.md":
            continue
        text = content[rel].decode("utf-8")
        pruned, passages, rewrites = prune_readme(text, names, shipped)
        if pruned != text:
            content[rel] = pruned.encode("utf-8")
        removed.extend({"file": rel, **passage} for passage in passages)
        rewritten.extend({"file": rel, **rewrite} for rewrite in rewrites)
    return removed, rewritten


def edition_problems(content: dict[str, bytes], names: set[str]) -> list[dict]:
    """What a reader of the edition would trip over: a relative Markdown link to a file the edition does not
    hold, and, outside the README (which is pruned and recorded on its own), a reference to code that only an
    omitted module defines. An empty list is the check passing."""
    problems: list[dict] = []
    for rel, raw in sorted(content.items()):
        if not rel.endswith(CHECKED_TEXT) or rel in GENERATED_TEXT:
            continue
        text = raw.decode("utf-8")
        if rel.endswith(".md"):
            base = Path(rel).parent
            for target in LINK.findall(text):
                if "://" in target or target.startswith("mailto:"):
                    continue
                resolved = (base / target).as_posix()
                resolved = str(Path(os.path.normpath(resolved))).replace("\\", "/")
                if resolved not in content and not any(k.startswith(resolved.rstrip("/") + "/") for k in content):
                    problems.append({"file": rel, "problem": "link to a file the edition does not hold", "target": target})
        if rel != "README.md":
            hit = sorted(_tokens(text.split("\n")) & names)
            if hit:
                problems.append({"file": rel, "problem": "names code only an omitted module defines", "names": hit[:6]})
    return problems


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _json_text(value) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


def regenerated_catalogue(upstream: str, content: dict[str, bytes], readme_summary: str | None = None) -> tuple[str, list[str]]:
    """The source catalogue for shipped content only: a row whose path is not shipped is dropped, and
    each remaining row gets the byte count and SHA-256 of the bytes shipped. Returns the text and the dropped ids."""
    catalogue = json.loads(upstream)
    kept, dropped = [], []
    for row in catalogue["sources"]:
        raw = content.get(row["path"])
        if raw is None:
            dropped.append(row["id"])
            continue
        refreshed = {**row, "bytes": len(raw), "sha256": _sha(raw)}
        if readme_summary is not None and row["path"] == "README.md":
            refreshed["summary"] = readme_summary
        kept.append(refreshed)
    catalogue["sources"] = kept
    if readme_summary is not None:
        catalogue["summary"] = STANDALONE_SUMMARY
    return _json_text(catalogue), dropped


def reference_domain(upstream: str, catalogue_before: str, catalogue_after: str) -> str:
    """The full domain descriptor as a reference copy: only its catalogue digest is refreshed, to the catalogue shipped here."""
    old, new = _sha(catalogue_before.encode("utf-8")), _sha(catalogue_after.encode("utf-8"))
    if upstream.count(old) != 1:
        raise SystemExit("domain.json does not carry the catalogue digest exactly once")
    return upstream.replace(old, new)


def _blob_id(raw: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(raw) + raw).hexdigest()


def _tree_id(directory: Path) -> str | None:
    entries = []
    for child in directory.iterdir():
        if child.is_dir():
            sub = _tree_id(child)
            if sub is not None:
                entries.append((child.name + "/", b"40000", child.name, sub))
        else:
            entries.append((child.name, b"100644", child.name, _blob_id(child.read_bytes())))
    if not entries:
        return None
    entries.sort(key=lambda e: e[0].encode("utf-8"))
    body = b"".join(mode + b" " + name.encode("utf-8") + b"\0" + bytes.fromhex(oid) for _, mode, name, oid in entries)
    return hashlib.sha1(b"tree %d\0" % len(body) + body).hexdigest()


def identify(directory: Path) -> dict:
    """The identity of a tree from its bytes alone, independent of any git setting."""
    listing = []
    for path in sorted(directory.rglob("*"), key=lambda p: p.relative_to(directory).as_posix().encode("utf-8")):
        if path.is_file():
            raw = path.read_bytes()
            listing.append(f"{_sha(raw)}  {len(raw)}  {path.relative_to(directory).as_posix()}\n")
    return {
        "tree": _tree_id(directory),
        "files": len(listing),
        "listing_sha256": _sha("".join(listing).encode("utf-8")),
        "basis": "regular files only, mode 100644, bytes as stored, no line-ending or attribute filter",
    }


def build(out: Path, source_tree: str | None, name: str | None = None, version: str | None = None) -> dict:
    plan_ = plan()
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} is not empty")
    out.mkdir(parents=True, exist_ok=True)
    upstream_domain = json.loads((ROOT / "domain.json").read_text(encoding="utf-8"))
    name = name or "managed-ai-domain-products"
    version = version or upstream_domain["version"]

    content: dict[str, bytes] = {rel: (ROOT / rel).read_bytes() for rel in plan_["shipped"]}
    readme_text, readme_removed, readme_rewritten = subset_readme((ROOT / "README.md").read_text(encoding="utf-8"), omitted_only_names(plan_), shipped_names(plan_))
    content["README.md"] = readme_text.encode("utf-8")
    document_removed, document_rewritten = prune_documents(content, omitted_only_names(plan_), shipped_names(plan_))
    upstream_catalogue = (ROOT / "catalogue.json").read_text(encoding="utf-8")
    intro = readme_text.split("\n\n")[1].replace("\n", " ").strip()
    catalogue_text, dropped_rows = regenerated_catalogue(upstream_catalogue, content, intro)
    content["catalogue.json"] = catalogue_text.encode("utf-8")
    domain_upstream = (ROOT / "domain.json").read_text(encoding="utf-8")
    binding_upstream = (ROOT / "bindings" / "binding.json").read_bytes()
    content[DESCRIPTORS["domain.json"]] = reference_domain(domain_upstream, upstream_catalogue, catalogue_text).encode("utf-8")
    content[DESCRIPTORS["bindings/binding.json"]] = binding_upstream
    content[REFERENCE_NOTICE] = (
        "INERT REFERENCE COPIES OF THE FULL DOMAIN'S DESCRIPTORS\n\n"
        "These files are not loaded by anything in this edition and are not a domain you can mount.\n"
        "Tests that check the descriptors against the files shipped here read them from this folder.\n\n"
        "binding.reference.json is byte-identical to bindings/binding.json of the full package.\n"
        "domain.reference.json is domain.json of the full package with one change: the SHA-256 of the\n"
        "source catalogue it names is the SHA-256 of the catalogue shipped here, which lists shipped\n"
        "content only. Its other paths (the catalogue, the binding) are those of the full package.\n"
        f"SHA-256 of the full package's domain.json: {_sha(domain_upstream.encode('utf-8'))}\n"
        f"SHA-256 of the full package's catalogue.json: {_sha(upstream_catalogue.encode('utf-8'))}\n"
    ).encode("utf-8")

    generated_text = {
        "pyproject.toml": _pyproject(plan_["shipped"], name, version),
        "requirements.txt": "# The edition needs no sibling package. The test runner, pinned (same pin as the test extra in pyproject.toml):\npytest==9.2.0\n",
    }
    omitted = plan_["omitted"]
    by_module: dict[str, int] = {}
    for row in omitted.values():
        for module in row.get("needs", []):
            by_module[module] = by_module.get(module, 0) + 1
    n_omitted_tests = sum(1 for r in omitted.values() if "declared_tests" in r)
    n_py = len([r for r in plan_["shipped"] if r.endswith(".py")])
    generated_text["SUBSET.txt"] = (
        "STANDALONE EDITION OF THE PRODUCTS PACKAGE\n\n"
        "This tree holds the modules and tests of the full package that import no sibling package, plus\n"
        "every non-code file except the tooling that builds this edition. It is built from the full package\n"
        "by build_subset.py, which is not shipped; the full package keeps its complete test suite.\n\n"
        "It is a library and a set of examples. It is not a mountable domain and is not offered for mounting:\n"
        "there is no domain.json and no bindings/binding.json, and the four binding ports are not\n"
        "implemented here. Full-domain usage is unavailable.\n\n"
        f"Shipped: {n_py} Python files, {len(plan_['tests'])} test modules.\n"
        f"Omitted Python files: {len([r for r in omitted if r.endswith('.py')])}, of which {n_omitted_tests} are test modules. SUBSET.json lists each omitted file with\n"
        "its reason and the sibling import modules it needs. The sibling packages are not published to an index.\n"
        "private_dependencies in SUBSET.json counts the omitted files per sibling import module and names\n"
        "the packages a sibling loads in turn, which no file here imports: coord_ecosystem loads managed_ai_node.\n\n"
        "Install and test:\n\n    python -m pip install \".[test]\"\n    python -m pytest\n\n"
        f"The full domain's descriptors are kept as inert reference copies in {REFERENCE_DIR}/ (see NOTICE.txt there).\n"
        "catalogue.json lists the shipped content only, with the byte count and SHA-256 of each file as shipped.\n"
        "README.md is the full package's README with a first-read section, its mounting and sibling-package\n"
        "sections replaced, and every passage that named something only an omitted module defines removed;\n"
        "SUBSET.json lists the removed passages. Other files that omitted code reads are shipped unchanged.\n\n"
        "Identity: SUBSET.json lists every other file with its size and SHA-256. The tree id of the exact bytes\n"
        "(regular files, mode 100644, no line-ending or attribute filter) is printed by build_subset.py --identify.\n"
    )
    for rel, text in generated_text.items():
        content[rel] = text.encode("utf-8")
    problems = edition_problems(content, omitted_only_names(plan_))
    if problems:
        raise SystemExit("the edition would not stand on its own:\n" + json.dumps(problems, indent=1))
    manifest = {
        "format": "products-subset/2",
        "source_tree": source_tree,
        "license": "MIT",
        "distribution": {"name": name, "version": version},
        "mountable": False,
        "full_domain_usage": "unavailable",
        "sibling_imports": 0,
        "dependencies": {"runtime": [], "test": ["pytest==9.2.0"], "python": ">=3.12"},
        "shipped_python": [r for r in plan_["shipped"] if r.endswith(".py")],
        "shipped_tests": plan_["tests"],
        "omitted": omitted,
        "omitted_because_of": dict(sorted(by_module.items())),
        "private_dependencies": {
            module: {"omitted_files": count, "loads_in_turn": list(pe.LOADS_IN_TURN.get(module, ()))}
            for module, count in sorted(by_module.items())
        },
        "reference_descriptors": {
            "folder": REFERENCE_DIR,
            "domain": {"path": DESCRIPTORS["domain.json"], "full_package_sha256": _sha(domain_upstream.encode("utf-8")),
                       "catalogue_digest_refreshed_to": _sha(catalogue_text.encode("utf-8"))},
            "binding": {"path": DESCRIPTORS["bindings/binding.json"], "sha256": _sha(binding_upstream)},
        },
        "readme_removed_passages": readme_removed,
        "readme_rewritten_sentences": readme_rewritten,
        "document_removed_passages": document_removed,
        "document_rewritten_sentences": document_rewritten,
        "edition_checks": {"relative_markdown_links_resolve": True, "no_omitted_only_code_named_outside_readme": True},
        "catalogue": {"sources": len(json.loads(catalogue_text)["sources"]), "dropped_rows": dropped_rows,
                      "full_package_sha256": _sha(upstream_catalogue.encode("utf-8"))},
        "generated": sorted([*generated_text, "SUBSET.json", f"{REFERENCE_NOTICE}"]),
        "files": {rel: {"bytes": len(raw), "sha256": _sha(raw)} for rel, raw in sorted(content.items())},
    }
    content["SUBSET.json"] = (json.dumps(manifest, indent=1, sort_keys=True) + "\n").encode("utf-8")
    for rel, raw in sorted(content.items()):
        target = out / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
    return manifest


def main(argv: list[str]) -> int:
    if not argv or (argv[0].startswith("-") and argv[0] != "--identify"):
        print(__doc__)
        return 2
    if argv[0] == "--identify":
        if len(argv) != 2:
            print(__doc__)
            return 2
        print(json.dumps(identify(Path(argv[1])), indent=1))
        return 0

    def option(flag: str) -> str | None:
        return argv[argv.index(flag) + 1] if flag in argv else None

    manifest = build(Path(argv[0]), option("--source-tree"), option("--name"), option("--version"))
    print(f"shipped {len(manifest['shipped_python'])} Python files, omitted {len(manifest['omitted'])}")
    print(json.dumps(identify(Path(argv[0])), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
