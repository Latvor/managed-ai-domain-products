"""Public edition accounting: what runs here without the private sibling packages.

Several modules and tests of this package import sibling packages that are not published to an
index (see requirements.txt). This tool makes that dependence explicit instead of leaving it to
import errors:

* `python public_edition.py write` records, for every production module and every test module,
  which sibling import modules it needs, directly or through another module of this package.
  The record is `public-edition.json`, and a test fails when it no longer matches the sources.
  A test that names a sibling only through `importorskip` is recorded as `skips_without`: it
  runs here, and its tests skip with the missing module named in the skip reason.
* `python public_edition.py run` runs, with pytest, every test module whose siblings can be
  imported, and prints each test module it did not run with the sibling import modules that are
  missing. Nothing is skipped silently. `--require-all` makes any skipped module an error, which
  is the route for an environment that does have the siblings.
* `python public_edition.py check` verifies the record against the sources.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RECORD = ROOT / "public-edition.json"

# Import modules of the sibling packages that are not published to an index. The coordination
# runtime itself loads a node package, so that package is listed with it.
SIBLINGS = (
    "coord_ecosystem",
    "communication",
    "managed_ai_domain_media",
    "managed_ai_domain_runtime",
    "managed_ai_domain_sdk",
    "managed_ai_etl",
    "managed_ai_information",
    "managed_ai_node",
)
# A sibling package that another sibling loads in turn. The import analysis cannot see these, because no
# file of this package imports them, so they are stated here and carried into the subset's manifest.
LOADS_IN_TURN = {"coord_ecosystem": ("managed_ai_node",)}
TEST_ROOTS = ("tests", "bindings/conformance")
PRODUCTION_ROOTS = (".", "capture", "bindings")
SKIP_DIRS = {"__pycache__", "tests", "examples", "conformance", "fixtures"}


def _module_name(path: Path) -> str:
    return ".".join(path.relative_to(ROOT).with_suffix("").parts)


def _python_files(root: str, *, tests: bool) -> list[Path]:
    base = ROOT / root
    found = []
    pattern = "test_*.py" if tests else "*.py"
    for path in sorted((base.glob(pattern) if root == "." or tests else base.rglob(pattern))):
        parts = set(path.relative_to(ROOT).parts[:-1])
        if not tests and parts & SKIP_DIRS:
            continue
        found.append(path)
    return found


def _imports(path: Path) -> set[str]:
    """Top-level names imported anywhere in the file, absolute imports only."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module)
    return names


def _optional(path: Path) -> set[str]:
    """Sibling import modules a test names through `importorskip`: its tests skip, visibly, when absent."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if (
            isinstance(node, ast.Call)
            and (getattr(node.func, "attr", None) or getattr(node.func, "id", None)) == "importorskip"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
            and node.args[0].value.split(".")[0] in SIBLINGS
        ):
            names.add(node.args[0].value.split(".")[0])
    return names


def _local_index() -> dict[str, Path]:
    """Every module of this package that tests or other modules may import, by dotted name."""
    index: dict[str, Path] = {}
    for root in PRODUCTION_ROOTS:
        for path in _python_files(root, tests=False):
            index[_module_name(path)] = path
    for path in sorted((ROOT / "tests").glob("*.py")):
        index.setdefault(path.stem, path)
    return index


def _needs(path: Path, index: dict[str, Path], seen: dict[Path, frozenset[str]]) -> frozenset[str]:
    if path in seen:
        return seen[path]
    seen[path] = frozenset()  # cycles contribute nothing new
    needed: set[str] = set()
    for name in _imports(path):
        top = name.split(".")[0]
        if top in SIBLINGS:
            needed.add(top)
        else:
            for candidate in (name, top):
                if candidate in index:
                    needed |= _needs(index[candidate], index, seen)
                    break
    seen[path] = frozenset(needed)
    return seen[path]


def _test_count(path: Path) -> int:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return sum(
        1
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test")
    )


def compute() -> dict:
    index = _local_index()
    seen: dict[Path, frozenset[str]] = {}
    production = {
        _module_name(path): sorted(_needs(path, index, seen))
        for root in PRODUCTION_ROOTS
        for path in _python_files(root, tests=False)
        if path.name != Path(__file__).name
    }
    tests = {}
    for root in TEST_ROOTS:
        for path in _python_files(root, tests=True):
            tests[path.relative_to(ROOT).as_posix()] = {
                "needs": sorted(_needs(path, index, seen)),
                "skips_without": sorted(_optional(path)),
                "declared_tests": _test_count(path),
            }
    free_tests = [name for name, row in tests.items() if not row["needs"]]
    return {
        "format": "public-edition/1",
        "license": "MIT",
        "siblings": list(SIBLINGS),
        "production_modules": production,
        "test_modules": tests,
        "summary": {
            "production_modules": len(production),
            "production_modules_without_siblings": sum(1 for needs in production.values() if not needs),
            "test_modules": len(tests),
            "test_modules_without_siblings": len(free_tests),
            "declared_tests": sum(row["declared_tests"] for row in tests.values()),
            "declared_tests_without_siblings": sum(tests[name]["declared_tests"] for name in free_tests),
        },
    }


def _render(record: dict) -> str:
    return json.dumps(record, indent=2, sort_keys=True) + "\n"


def drift() -> str | None:
    """None when the record matches the sources, else a short description of the difference."""
    current = compute()
    if not RECORD.is_file():
        return f"{RECORD.name} is missing; run: python public_edition.py write"
    recorded = json.loads(RECORD.read_text(encoding="utf-8"))
    if recorded == current:
        return None
    changed = []
    for section in ("production_modules", "test_modules"):
        old, new = recorded.get(section, {}), current[section]
        changed += [f"{section}: {name}" for name in sorted(set(old) | set(new)) if old.get(name) != new.get(name)]
    if recorded.get("siblings") != current["siblings"]:
        changed.append("siblings")
    return "public-edition.json is stale (" + ", ".join(changed or ["summary"]) + "); run: python public_edition.py write"


def available(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def run(args: list[str]) -> int:
    require_all = "--require-all" in args
    extra = [arg for arg in args if arg != "--require-all"]
    problem = drift()
    if problem:
        print(problem, file=sys.stderr)
        return 2
    record = compute()
    env = dict(os.environ)
    paths = [str(ROOT), str(ROOT / "tests")]
    env["PYTHONPATH"] = os.pathsep.join(paths + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
    sys.path[:0] = paths  # so the availability probe sees what the tests will see
    runnable, skipped = [], []
    for name, row in record["test_modules"].items():
        missing = [module for module in row["needs"] if not available(module)]
        (skipped if missing else runnable).append((name, missing, row["declared_tests"]))
    print(f"running {len(runnable)} test modules; {len(skipped)} need sibling packages that are not importable")
    for name, missing, declared in skipped:
        print(f"  NOT RUN {name} ({declared} declared tests): missing {', '.join(missing)}")
    for name, _, _ in runnable:
        gone = [module for module in record["test_modules"][name]["skips_without"] if not available(module)]
        if gone:
            print(f"  RUNS, SOME TESTS SKIP {name}: importorskip {', '.join(gone)} (see -rs for each)")
    code = 0
    if runnable:
        code = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", *extra, *[name for name, _, _ in runnable]], cwd=ROOT, env=env
        ).returncode
    if skipped and require_all:
        print("--require-all: test modules were not run", file=sys.stderr)
        return code or 3
    return code


def main(argv: list[str]) -> int:
    command = argv[0] if argv else "run"
    if command == "write":
        RECORD.write_text(_render(compute()), encoding="utf-8", newline="\n")
        return 0
    if command == "check":
        problem = drift()
        if problem:
            print(problem, file=sys.stderr)
        return 1 if problem else 0
    if command == "run":
        return run(argv[1:])
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
