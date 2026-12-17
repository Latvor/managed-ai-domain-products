"""AST port-boundary guard for Products domain-binding/1 ports.

Enforces the declared effect separation in ``bindings/binding.json``:
- ``intake`` (``effects: ["read"]``): may only read via injected ``ports.read_record``.
- ``propose`` / ``evidence`` (``effects: ["pure"]``): pure, zero ``ports`` usage or I/O.
- ``publish`` (``effects: ["guarded-commit-by-receiver"]``): pure intent projection;
  delegates guarded commit to the receiver with zero direct I/O or ``ports`` writes.
- ``bindings/_common.py``: pure shared envelope coercion and digest helpers.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
BINDINGS_DIR = REPO_ROOT / "bindings"
BINDING_MANIFEST = BINDINGS_DIR / "binding.json"
if not BINDING_MANIFEST.is_file():  # the standalone edition keeps the full binding as an inert reference copy
    BINDING_MANIFEST = REPO_ROOT / "reference" / "full-domain" / "binding.reference.json"

FORBIDDEN_IMPORT_ROOTS = frozenset({
    "asyncio",
    "coord_ecosystem",
    "ctypes",
    "datetime",
    "dbm",
    "http",
    "httpx",
    "managed_ai_etl",
    "managed_ai_information",
    "membus_v2_client",
    "multiprocessing",
    "os",
    "pathlib",
    "products_observer",
    "random",
    "requests",
    "shelve",
    "shutil",
    "socket",
    "subprocess",
    "sys",
    "tempfile",
    "threading",
    "time",
    "urllib",
})

FORBIDDEN_BUILTINS = frozenset({
    "__import__",
    "breakpoint",
    "compile",
    "eval",
    "exec",
    "input",
    "open",
    "print",
})

FORBIDDEN_CALL_ATTRS = frozenset({
    "Popen",
    "check_call",
    "check_output",
    "commit",
    "connect",
    "delete",
    "mkdir",
    "popen",
    "put",
    "put_batch",
    "rename",
    "replace",
    "rmdir",
    "run",
    "send",
    "sendall",
    "system",
    "unlink",
    "urlopen",
    "write_bytes",
    "write_text",
})

ALLOWED_READ_PORT_ATTRS = frozenset({"read_record"})


def _root_module(name: str) -> str:
    return name.split(".", 1)[0]


def check_port_source(source: str, *, effects: tuple[str, ...], filename: str = "<memory>") -> list[str]:
    """Return a list of port-boundary violations found by AST inspection."""
    tree = ast.parse(source, filename=filename)
    violations: list[str] = []
    aliases: dict[str, str] = {}
    allows_injected_read = "read" in effects

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = _root_module(alias.name)
                bound = alias.asname or root
                aliases[bound] = alias.name
                if root in FORBIDDEN_IMPORT_ROOTS:
                    violations.append(
                        f"{filename}:{node.lineno}: forbidden import '{alias.name}'"
                    )
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                root = _root_module(node.module)
                for alias in node.names:
                    bound = alias.asname or alias.name
                    aliases[bound] = f"{node.module}.{alias.name}"
                if root in FORBIDDEN_IMPORT_ROOTS:
                    violations.append(
                        f"{filename}:{node.lineno}: forbidden from-import '{node.module}'"
                    )

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name):
                if func.id in FORBIDDEN_BUILTINS:
                    violations.append(
                        f"{filename}:{node.lineno}: forbidden builtin call '{func.id}'"
                    )
                if func.id in aliases and _root_module(aliases[func.id]) in FORBIDDEN_IMPORT_ROOTS:
                    violations.append(
                        f"{filename}:{node.lineno}: forbidden aliased call '{func.id}' -> '{aliases[func.id]}'"
                    )
                # Inspect getattr(ports, "<attr>", ...) indirections.
                if func.id == "getattr" and len(node.args) >= 2:
                    target, attr_node = node.args[0], node.args[1]
                    if isinstance(target, ast.Name) and target.id == "ports":
                        attr_name = (
                            attr_node.value
                            if isinstance(attr_node, ast.Constant) and isinstance(attr_node.value, str)
                            else None
                        )
                        if not allows_injected_read:
                            violations.append(
                                f"{filename}:{node.lineno}: pure/projection port must not access 'ports' via getattr"
                            )
                        elif attr_name not in ALLOWED_READ_PORT_ATTRS:
                            violations.append(
                                f"{filename}:{node.lineno}: read port may only access {sorted(ALLOWED_READ_PORT_ATTRS)}, got {attr_name!r}"
                            )
            elif isinstance(func, ast.Attribute):
                if func.attr in FORBIDDEN_CALL_ATTRS:
                    violations.append(
                        f"{filename}:{node.lineno}: forbidden side-effect call '.{func.attr}'"
                    )
                if isinstance(func.value, ast.Name):
                    if func.value.id in aliases and _root_module(aliases[func.value.id]) in FORBIDDEN_IMPORT_ROOTS:
                        violations.append(
                            f"{filename}:{node.lineno}: forbidden aliased module call '{func.value.id}.{func.attr}'"
                        )
                    if func.value.id == "ports":
                        if not allows_injected_read:
                            violations.append(
                                f"{filename}:{node.lineno}: pure/projection port must not call 'ports.{func.attr}'"
                            )
                        elif func.attr not in ALLOWED_READ_PORT_ATTRS:
                            violations.append(
                                f"{filename}:{node.lineno}: read port may only call {sorted(ALLOWED_READ_PORT_ATTRS)}, got 'ports.{func.attr}'"
                            )
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "ports":
            if not allows_injected_read:
                violations.append(
                    f"{filename}:{node.lineno}: pure/projection port must not access 'ports.{node.attr}'"
                )
            elif node.attr not in ALLOWED_READ_PORT_ATTRS:
                violations.append(
                    f"{filename}:{node.lineno}: read port may only access {sorted(ALLOWED_READ_PORT_ATTRS)}, got 'ports.{node.attr}'"
                )

    return violations


def _load_manifest() -> dict:
    return json.loads(BINDING_MANIFEST.read_text(encoding="utf-8"))


def test_binding_manifest_declares_expected_port_effects() -> None:
    manifest = _load_manifest()
    ports = manifest["ports"]
    assert set(ports.keys()) == {"intake", "propose", "evidence", "publish"}
    assert ports["intake"]["effects"] == ["read"]
    assert ports["propose"]["effects"] == ["pure"]
    assert ports["evidence"]["effects"] == ["pure"]
    assert ports["publish"]["effects"] == ["guarded-commit-by-receiver"]


def test_live_products_binding_ports_and_common_respect_ast_boundaries() -> None:
    if (REPO_ROOT / "SUBSET.json").is_file():
        pytest.skip("the binding ports import the domain SDK and are not in the standalone edition")
    manifest = _load_manifest()
    for port_name, spec in manifest["ports"].items():
        rel_path = spec["entry"].split(":", 1)[0]
        path = REPO_ROOT / rel_path
        assert path.is_file(), f"missing declared port file for {port_name}: {rel_path}"
        violations = check_port_source(
            path.read_text(encoding="utf-8"),
            effects=tuple(spec["effects"]),
            filename=rel_path,
        )
        assert violations == [], f"port {port_name} ({rel_path}) violated boundaries: {violations}"

    common_path = BINDINGS_DIR / "_common.py"
    common_violations = check_port_source(
        common_path.read_text(encoding="utf-8"),
        effects=("pure",),
        filename="bindings/_common.py",
    )
    assert common_violations == [], f"bindings/_common.py violated boundaries: {common_violations}"


@pytest.mark.parametrize(
    ("label", "effects", "snippet", "expected_substr"),
    [
        (
            "aliased-subprocess-in-propose",
            ("pure",),
            "import subprocess as sp\ndef propose(o, ports=None):\n    return sp.run(['echo'])\n",
            "forbidden import 'subprocess'",
        ),
        (
            "direct-open-in-evidence",
            ("pure",),
            "def verify(step, prop, ports=None):\n    return open('x.json').read()\n",
            "forbidden builtin call 'open'",
        ),
        (
            "ports-read-in-propose",
            ("pure",),
            "def propose(o, ports=None):\n    return ports.read_record('ns', 'k', 1)\n",
            "must not call 'ports.read_record'",
        ),
        (
            "ports-getattr-in-publish",
            ("guarded-commit-by-receiver",),
            "def project(v, ports=None):\n    fn = getattr(ports, 'commit', None)\n    return fn\n",
            "must not access 'ports' via getattr",
        ),
        (
            "ports-write-in-intake",
            ("read",),
            "def observe(cut, ports):\n    return ports.put_record('ns', 'k', b'x')\n",
            "read port may only call",
        ),
        (
            "ports-getattr-write-in-intake",
            ("read",),
            "def observe(cut, ports):\n    return getattr(ports, 'publish', None)\n",
            "read port may only access",
        ),
        (
            "network-import-in-common",
            ("pure",),
            "from urllib import request as req\ndef helper():\n    return req.urlopen('http://example.invalid')\n",
            "forbidden from-import 'urllib'",
        ),
        (
            "membus-import-in-publish",
            ("guarded-commit-by-receiver",),
            "import membus_v2_client\ndef project(v, ports=None):\n    return membus_v2_client\n",
            "forbidden import 'membus_v2_client'",
        ),
    ],
)
def test_ast_port_boundary_guard_rejects_violations(
    label: str,
    effects: tuple[str, ...],
    snippet: str,
    expected_substr: str,
) -> None:
    violations = check_port_source(snippet, effects=effects, filename=f"synthetic:{label}")
    assert violations, f"expected violation for {label}"
    assert any(expected_substr in v for v in violations), f"{label}: expected {expected_substr!r} in {violations}"


def test_ast_port_boundary_guard_accepts_injected_read_record_in_intake() -> None:
    snippet = (
        "def observe(cut, ports):\n"
        "    read = getattr(ports, 'read_record', None)\n"
        "    return read('ns', 'k', 1)\n"
    )
    assert check_port_source(snippet, effects=("read",), filename="synthetic:intake-ok") == []
