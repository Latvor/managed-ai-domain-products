"""Build the self-contained subset of this package: only code that imports no sibling package.

    python build_subset.py <output-dir> [--source-tree <id>]

The subset is produced from the files beside this script, deterministically: the same source
gives the same bytes in the same order. It holds every module and test module that the edition
record (public-edition.json) shows needs no sibling package, with its test helpers, and every
non-code file except the upstream tooling. It adds a pyproject.toml, a requirements.txt, and
SUBSET.json and SUBSET.txt that list each omission with its reason. Nothing in it imports, or
names in an import skip, a sibling package. The full package, with its complete test suite,
stays as it is; this tool never changes it.
"""

from __future__ import annotations

import json
import shutil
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


def _all_files() -> list[str]:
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


def _pyproject(shipped: list[str]) -> str:
    import json as _json

    domain = _json.loads((ROOT / "domain.json").read_text(encoding="utf-8"))
    top = sorted(Path(r).stem for r in shipped if r.endswith(".py") and "/" not in r)
    packages = [p for p in ("bindings", "capture") if f"{p}/__init__.py" in shipped]
    modules = ",\n".join(f'    "{m}"' for m in top)
    testpaths = [p for p in ("tests", "bindings/conformance") if any(r.startswith(p + "/") and Path(r).name.startswith("test_") for r in shipped)]
    return f'''[build-system]
requires = ["setuptools==84.2.1"]
build-backend = "setuptools.build_meta"

[project]
name = "managed-ai-domain-products"
version = "{domain["version"]}"
description = "The self-contained subset of the Products practices and checks: no sibling packages."
readme = "README.md"
requires-python = ">=3.12"
license = "MIT"
license-files = ["LICENSE"]
dependencies = []

[project.optional-dependencies]
test = ["pytest==9.2.0"]

# This subset holds the Python modules and tests that need no sibling package. Its domain.json,
# catalogue.json and bindings/binding.json describe the full edition, whose entry points are
# among the omitted modules, so the subset is not mountable as a domain: see SUBSET.txt.
[tool.setuptools]
packages = {_json.dumps(packages)}
py-modules = [
{modules},
]

[tool.pytest.ini_options]
testpaths = {_json.dumps(testpaths)}
'''


def build(out: Path, source_tree: str | None) -> dict:
    plan_ = plan()
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} is not empty")
    out.mkdir(parents=True, exist_ok=True)
    for rel in plan_["shipped"]:
        target = out / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, target)
    generated = {
        "pyproject.toml": _pyproject(plan_["shipped"]),
        "requirements.txt": "# The subset needs no sibling package. The test runner, pinned (same pin as the test extra in pyproject.toml):\npytest==9.2.0\n",
    }
    omitted = plan_["omitted"]
    by_module: dict[str, int] = {}
    for row in omitted.values():
        for module in row.get("needs", []):
            by_module[module] = by_module.get(module, 0) + 1
    manifest = {
        "format": "products-subset/1",
        "source_tree": source_tree,
        "license": "MIT",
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
        "generated": sorted([*generated, "SUBSET.json", "SUBSET.txt"]),
    }
    generated["SUBSET.json"] = json.dumps(manifest, indent=1, sort_keys=True) + "\n"
    n_omitted_tests = sum(1 for r in omitted.values() if "declared_tests" in r)
    generated["SUBSET.txt"] = (
        "SELF-CONTAINED SUBSET OF THE PRODUCTS PACKAGE\n\n"
        "This tree holds the modules and tests of the full package that import no sibling package, plus\n"
        "every non-code file except the tooling that builds this subset. It is built from the full package\n"
        "by build_subset.py, which is not shipped; the full package keeps its complete test suite.\n\n"
        f"Shipped: {len(manifest['shipped_python'])} Python files, {len(manifest['shipped_tests'])} test modules.\n"
        f"Omitted Python files: {len(omitted)}, of which {n_omitted_tests} are test modules. SUBSET.json lists each with its reason\n"
        "and the sibling import modules it needs. The sibling packages are not published to an index.\n"
        "private_dependencies in SUBSET.json counts the omitted files per sibling import module and names\n"
        "the packages a sibling loads in turn, which no file here imports: coord_ecosystem loads managed_ai_node.\n\n"
        "Install and test:\n\n    python -m pip install \".[test]\"\n    python -m pytest\n\n"
        "domain.json, catalogue.json and bindings/binding.json are those of the full package. The entry\n"
        "points that binding.json names are among the omitted modules, so this subset is not mountable as a\n"
        "domain. Files that other omitted code reads are shipped unchanged.\n"
    )
    for rel, text in generated.items():
        (out / rel).write_bytes(text.encode("utf-8"))
    return manifest


def main(argv: list[str]) -> int:
    if not argv or argv[0].startswith("-"):
        print(__doc__)
        return 2
    source_tree = argv[argv.index("--source-tree") + 1] if "--source-tree" in argv else None
    manifest = build(Path(argv[0]), source_tree)
    print(f"shipped {len(manifest['shipped_python'])} Python files, omitted {len(manifest['omitted'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
