"""Verify released Products inputs and plan metadata-only coverage updates."""

import json
import os
import stat
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass
from itertools import islice
from pathlib import Path

from managed_ai_information.store.domain_api import (
    ChangeOperation,
    check_ordinary_ancestors,
    digest,
    encode,
    nonempty,
    packet_id,
    relative_path,
    sha,
    strict_json_loads,
)

from products_observer import resolve_source_passage

_GAME_MARKERS = frozenset({"project.godot", "Cargo.toml", "package.json", "Assets", "ProjectSettings"})
_MAX_PROJECT_ENTRIES = 5_000


def _locator(value: str) -> str:
    if relative_path(value) != value:
        raise ValueError("release locator must be a canonical relative file path")
    return value


@dataclass(frozen=True, slots=True)
class ReleaseFile:
    """A file selected from one owner and one immutable release."""

    scope: str
    release: str
    locator: str
    sha256: str

    def __post_init__(self):
        packet_id(self.scope)
        nonempty(self.release, "source release")
        _locator(self.locator)
        digest(self.sha256, "source digest")


ReadBody = Callable[[ReleaseFile], tuple[str, bytes] | None]
Authorize = Callable[[ReleaseFile], bool]


class ReleaseEvidenceError(ValueError):
    """The selected material could not be qualified."""

    def __init__(self, reason: str, locator: str):
        self.reason = reason
        super().__init__(f"{reason}: {locator}")


def read_release_file(
    source: ReleaseFile, expected_release: str, authorize: Authorize, read_body: ReadBody
) -> bytes:
    """Reopen an exact file via the receiving host's authorized custody port."""
    if source.release != expected_release:
        raise ReleaseEvidenceError("wrong-release", source.locator)
    if authorize(source) is not True:
        raise ReleaseEvidenceError("unauthorized-fetch", source.locator)
    try:
        received = read_body(source)
    except PermissionError as exc:
        raise ReleaseEvidenceError("unauthorized-fetch", source.locator) from exc
    except FileNotFoundError as exc:
        raise ReleaseEvidenceError("missing-body", source.locator) from exc
    if received is None:
        raise ReleaseEvidenceError("missing-body", source.locator)
    occurrence, body = received
    if occurrence != expected_release:
        raise ReleaseEvidenceError("wrong-release", source.locator)
    if not isinstance(body, bytes):
        raise ReleaseEvidenceError("missing-body", source.locator)
    if sha(body) != source.sha256:
        raise ReleaseEvidenceError("digest-mismatch", source.locator)
    return body


def extract_game_project(path: Path) -> dict:
    """Return the legacy game-project descriptor wire fields for a directory."""
    check_ordinary_ancestors(path, expect_dir=True, error_prefix="ordinary project directory required")
    entries = []
    with os.scandir(path) as scan:
        for entry in islice(scan, _MAX_PROJECT_ENTRIES):
            if entry.name.startswith("."):
                continue
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            attributes = getattr(info, "st_file_attributes", 0)
            if stat.S_ISLNK(info.st_mode) or attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                continue
            entries.append(entry.name)
    entries.sort()
    markers = sorted(set(entries) & _GAME_MARKERS)
    payload = json.dumps(
        {"name": path.name, "markers": markers, "top_entries": entries[:200]}, sort_keys=True
    ).encode()
    body_sha = sha(payload)
    slug = "".join(c if c.isalnum() or c in "-_" else "-" for c in path.name.lower())
    slug = slug.strip("-")[:40] or "artifact"
    return {
        "artifact_id": f"art-game-{slug}-{body_sha[:12]}",
        "kind": "game_project",
        "source_name": path.name,
        "media_type": "application/vnd.managed-ai.game-project+json",
        "sha256": body_sha,
        "bytes": len(payload),
        "summary": f"Game project {path.name} (markers: {', '.join(markers) or 'generic'})",
        "tags": ["game_project", *markers],
        "relations": [],
        "metadata": {"markers": markers, "top_entry_count": len(entries)},
    }


@dataclass(frozen=True, slots=True)
class GameBuild:
    """Declared build identity and verified member references."""

    manifest: ReleaseFile
    root_role: str
    entry: str
    build_sha256: str
    members: tuple[ReleaseFile, ...]


def read_game_build(
    manifest: ReleaseFile, expected_release: str, authorize: Authorize, read_body: ReadBody
) -> GameBuild:
    """Reopen the owner manifest and each file it declares for the build."""
    raw = read_release_file(manifest, expected_release, authorize, read_body)
    game = strict_json_loads(raw, "game build manifest", require_object=True).get("game")
    if not isinstance(game, dict) or set(game) != {
        "root_role", "entry", "files", "build_sha256", "file_sha256"
    }:
        raise ValueError("invalid game build manifest fields")
    role = packet_id(game["root_role"])
    entry = _locator(game["entry"])
    build_sha = digest(game["build_sha256"], "build digest")
    digests = game["file_sha256"]
    if (
        not isinstance(digests, dict) or entry not in digests
        or type(game["files"]) is not int
        or not 1 <= len(digests) == game["files"] <= _MAX_PROJECT_ENTRIES
    ):
        raise ValueError("invalid game build inventory")
    members = tuple(
        ReleaseFile(manifest.scope, manifest.release, path, file_sha)
        for path, file_sha in sorted(digests.items())
    )
    measured = sha("\n".join(f"{member.locator} {member.sha256}" for member in members).encode())
    if measured != build_sha:
        raise ReleaseEvidenceError("build-digest-mismatch", manifest.locator)
    for member in members:
        read_release_file(member, expected_release, authorize, read_body)
    return GameBuild(manifest, role, entry, build_sha, members)


@dataclass(frozen=True, slots=True)
class QualifiedPassage:
    """Evidence for one section of a source whose bytes stay with its owner."""

    source_record: str
    file: ReleaseFile
    source_occurrence: str
    first: int
    last: int
    passage_sha256: str
    standing: str
    authority: str

    @property
    def key(self) -> str:
        identity = [self.file.scope, self.file.locator, self.first, self.last]
        return "passage/" + sha(encode(identity))


def qualify_passage(
    source_record: str,
    source: dict,
    file: ReleaseFile,
    expected_release: str,
    authorize: Authorize,
    read_body: ReadBody,
    *,
    lines: tuple[int, int] | None = None,
) -> QualifiedPassage:
    """Qualify the recorded passage or a narrower inclusive line range."""
    nonempty(source_record, "source record")
    edition, custody = source["edition"], source["custody"]
    if (custody["scope"], custody["locator"], edition["sha256"]) != (
        file.scope, file.locator, file.sha256
    ):
        raise ReleaseEvidenceError("source-pin-mismatch", file.locator)

    def trusted_read(_source):
        raw = read_release_file(file, expected_release, authorize, read_body)
        return edition["occurrence"], raw

    selected = resolve_source_passage(source, trusted_read)
    first, last = source["passage"]["first"], source["passage"]["last"]
    if lines is not None:
        start, end = lines
        if type(start) is not int or type(end) is not int or not first <= start <= end <= last:
            raise ReleaseEvidenceError("passage-outside-source", file.locator)
        selected = b"".join(selected.splitlines(keepends=True)[start - first:end - first + 1])
        first, last = start, end
    return QualifiedPassage(
        source_record, file, edition["occurrence"], first, last, sha(selected),
        source["standing"], source["authority"],
    )


def coverage_delta(
    previous: Mapping[str, bytes],
    included: Iterable[QualifiedPassage],
    retired: Iterable[str] = (),
) -> tuple[ChangeOperation, ...]:
    """Plan exact receiver membership edits. Equal includes and absent retires are no-ops."""
    desired = {}
    for passage in included:
        body = encode(asdict(passage))
        if desired.setdefault(passage.key, body) != body:
            raise ValueError(f"conflicting section coverage: {passage.key}")
    for key in retired:
        if not key.startswith("passage/"):
            raise ValueError(f"invalid section coverage key: {key}")
        digest(key.removeprefix("passage/"), "section coverage identity")
        if key in desired and desired[key] is not None:
            raise ValueError(f"conflicting inclusion and retirement: {key}")
        desired[key] = None
    operations = []
    for key, after in sorted(desired.items()):
        before = previous.get(key)
        if before != after:
            operations.append(ChangeOperation(key, sha(before) if before is not None else None, after))
    return tuple(operations)
