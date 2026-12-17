"""Where the sibling packages' source directories come from, for the tests that need them.

Configuration first: `MANAGED_AI_SIBLING_SRC` (a path-separator list of source directories) and
`REPOSITORY_ROOTS` (a JSON map to checkout roots). Failing both, the directories beside this
package are probed for the wanted import packages by what they contain, not by what they are
called. `require` puts what it finds on the import path and skips the importing test module,
naming the import modules that are missing and the setting that supplies them.
"""

import importlib.util
import json
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _holds(directory, wanted):
    return any((directory / name).is_dir() for name in wanted)


def sibling_sources(wanted):
    found = [Path(p) for p in os.environ.get("MANAGED_AI_SIBLING_SRC", "").split(os.pathsep) if p.strip()]
    checkouts = [Path(value) for value in json.loads(os.environ.get("REPOSITORY_ROOTS", "{}")).values()]
    for parent in (ROOT.parent, ROOT.parents[1]):
        checkouts += [child for child in sorted(parent.iterdir()) if child.is_dir()]
    for checkout in checkouts:
        for base in (checkout, checkout / "trunk"):
            found += [base / part for part in ("src", "operations") if _holds(base / part, wanted)]
    return found


def require(*wanted):
    """Make the wanted import packages importable, or skip the importing module naming the gap."""
    sys.path[:0] = [str(ROOT), *dict.fromkeys(str(path) for path in sibling_sources(wanted))]
    missing = [name for name in wanted if importlib.util.find_spec(name) is None]
    if missing:
        raise unittest.SkipTest(
            "needs sibling import modules that are not importable: " + ", ".join(missing)
            + " (set MANAGED_AI_SIBLING_SRC to their source directories)"
        )
