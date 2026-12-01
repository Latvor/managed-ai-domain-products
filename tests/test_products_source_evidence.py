import json
import tempfile
import unittest
from pathlib import Path

from managed_ai_information.core.wire_values import sha

from products_source_evidence import (
    ReleaseEvidenceError,
    ReleaseFile,
    coverage_delta,
    extract_game_project,
    qualify_passage,
    read_game_build,
    read_release_file,
)


class ProductsSourceEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.body = b"first\r\nsecond\r\nthird\r\n"
        self.pin = ReleaseFile("research", "r1", "guidance.md", sha(self.body))
        self.source = {
            "title": "Guidance examples",
            "standing": "historical",
            "authority": "design-direction",
            "availability": "restricted",
            "edition": {"occurrence": "sha256:" + self.pin.sha256, "sha256": self.pin.sha256},
            "passage": {"first": 1, "last": 3, "sha256": self.pin.sha256},
            "custody": {"scope": self.pin.scope, "locator": self.pin.locator},
        }

    def test_release_failures_and_denied_fetch(self):
        def unused(_pin):
            self.fail("No body fetch permitted")

        with self.assertRaisesRegex(ReleaseEvidenceError, "wrong-release"):
            read_release_file(self.pin, "r2", lambda _: True, unused)
        with self.assertRaisesRegex(ReleaseEvidenceError, "unauthorized-fetch"):
            read_release_file(self.pin, "r1", lambda _: False, unused)

        for reason, response in [
            ("missing-body", None),
            ("wrong-release", ("r2", self.body)),
            ("digest-mismatch", ("r1", b"changed")),
        ]:
            with self.subTest(reason=reason), self.assertRaisesRegex(ReleaseEvidenceError, reason):
                read_release_file(self.pin, "r1", lambda _: True, lambda _: response)

    def test_reopen_game_and_check_all_members(self):
        members = {"index.html": b"game", "shared/shell.js": b"shell"}
        hashes = {path: sha(body) for path, body in members.items()}
        build_sha = sha("\n".join(f"{path} {digest}" for path, digest in hashes.items()).encode())
        manifest = json.dumps({"game": {
            "root_role": "showcase", "entry": "index.html", "files": len(hashes),
            "build_sha256": build_sha, "file_sha256": hashes,
        }}).encode()
        pin = ReleaseFile("products", "build1", "manifest.json", sha(manifest))
        bodies = {**members, pin.locator: manifest}
        read = lambda item: ("build1", bodies[item.locator])
        result = read_game_build(pin, "build1", lambda _: True, read)
        self.assertEqual(result.build_sha256, build_sha)
        self.assertEqual([member.locator for member in result.members], list(members))
        bodies["shared/shell.js"] = b"changed"
        with self.assertRaisesRegex(ReleaseEvidenceError, "digest-mismatch: shared/shell.js"):
            read_game_build(pin, "build1", lambda _: True, read)

    def test_legacy_descriptor_excludes_hidden_names(self):
        with tempfile.TemporaryDirectory() as root:
            project = Path(root) / "Example Game"
            project.mkdir()
            (project / "Assets").mkdir()
            (project / "project.godot").touch()
            (project / ".hidden").touch()
            result = extract_game_project(project)
        payload = (
            b'{"markers": ["Assets", "project.godot"], "name": "Example Game", '
            b'"top_entries": ["Assets", "project.godot"]}'
        )
        self.assertEqual(result["sha256"], sha(payload))
        self.assertEqual(result["bytes"], len(payload))
        self.assertEqual(result["metadata"], {"markers": ["Assets", "project.godot"], "top_entry_count": 2})

    def test_narrow_passages_and_explicit_retirement(self):
        def qualify(line):
            return qualify_passage(
                "source-record", self.source, self.pin, "r1",
                lambda _: True, lambda _: ("r1", self.body), lines=(line, line),
            )

        one, two = qualify(1), qualify(2)
        self.assertEqual(two.passage_sha256, sha(b"second\r\n"))
        operations = coverage_delta({}, [one, two, one])
        state = {operation.key: operation.after for operation in operations}
        self.assertEqual(len(state), 2)
        self.assertEqual(coverage_delta(state, [one, two]), ())
        (retirement,) = coverage_delta(state, [one], (two.key,))
        self.assertEqual((retirement.key, retirement.before_sha256, retirement.after),
                         (two.key, sha(state[two.key]), None))
        with self.assertRaisesRegex(ValueError, "conflicting inclusion"):
            coverage_delta(state, [two], (two.key,))
        with self.assertRaisesRegex(ReleaseEvidenceError, "passage-outside-source"):
            qualify(4)

    def test_release_relative_paths(self):
        for path in ("../secret", "C:/secret", "dir//file", "dir/./file", "a\\b", "/absolute"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                ReleaseFile("research", "r1", path, self.pin.sha256)
