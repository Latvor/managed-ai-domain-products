"""Product-to-landing visual parity (PLVP): a landing replays the product's own capture export.

A product lays its canvas out with its own code and exports the result as a
`ProductCaptureBundle/v1`, so a landing page replays the product's geometry and transitions
instead of drawing a mock of the product. An export is two folders of exact bytes, each pinned by
a `SHA256SUMS` file of `<sha256>  <name>` lines. A pin is the SHA-256 of the file's UTF-8 text with
CRLF and CR line endings read as LF (`text_digest`), as producers pin text across checkouts:

- the product folder holds the `world.json` the product laid the canvas out from and the
  `guide.json` Guided Tour tree, and may hold the product's own `capture-bundle.json`;
- the landing folder holds the `capture-bundle.json` the landing replays and its copies of the
  `world.json` and the `guide.json`.

The world holds `neighborhoods` of information records (`nodes` with their maturity, and internal
`edges`), the `bridges` between neighborhoods, `goals` with their Compass checkpoint, `heatmaps`,
Zones of Influence (`zones`), `objectives` with their `tasks`, and the `change`, `asks`,
`hotspots` and `pulses` the canvas shows. The bundle (`read_bundle`) names the world's `format`
and digest and lays the world out in one `viewport` around a `centre`: the outer `frontier` band
(`inner` and `outer` ellipse radii and the `band` path), the `info` view (neighborhood outlines,
records, edge paths, agents and their bridge hops, goals and their trajectories, zones, cameras),
the `task` view (objectives, tasks, shared contracts and the links between them), `heat` spots on
both views and the split and merge `replay`.

`parity_smells` fails an export whose pins do not hold, whose landing copies are not the
product's, whose bundle was laid out from another world, that draws records, edges, goals, zones,
heatmaps, objectives, tasks or copy the world does not hold (or drops or restates them), or whose
paths, spots and marks are not anchored where its own layout placed them. `landing_render_smells`
compares `product-scene/1` measurements of what the landing drew with the bundle's views
(`bundle_scene`). Nothing here reads files, fetches, opens a store or starts a process.
"""

import json
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from typing import NamedTuple

from managed_ai_information.core.storage import strict_json_loads

from products_capture_fidelity import MATURITY, CaptureManifestError, Scene, SceneNode, read_scene, replay_smells
from products_page_reading import Smell, ordered

__all__ = (
    "BUNDLE_FILE",
    "BUNDLE_FORMAT",
    "GUIDE_FILE",
    "LANDING_FILES",
    "PINS_FILE",
    "PRODUCT_FILES",
    "VIEWS",
    "WORLD_FILE",
    "Agent",
    "CaptureBundle",
    "CaptureBundleError",
    "Ellipse",
    "Goal",
    "HeatSpot",
    "Mark",
    "Path",
    "Zone",
    "anchor_smells",
    "bundle_scene",
    "landing_render_smells",
    "near",
    "parity_smells",
    "path_points",
    "path_segments",
    "reach",
    "read_bundle",
    "read_pins",
    "text_digest",
)
BUNDLE_FORMAT = "ProductCaptureBundle/v1"
BUNDLE_FILE = "capture-bundle.json"
WORLD_FILE = "world.json"
GUIDE_FILE = "guide.json"
PINS_FILE = "SHA256SUMS"
LANDING_FILES = (BUNDLE_FILE, WORLD_FILE, GUIDE_FILE)
PRODUCT_FILES = (WORLD_FILE, GUIDE_FILE)
VIEWS = ("info", "task")
LEVELS = ("hot", "cool")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_PIN = re.compile(r"^([0-9a-f]{64}) [ *](\S.*)$")
_PATH_LETTERS = "MmLlHhVvCcSsQqTtAaZz"
_PATH_COMMAND = re.compile(rf"([{_PATH_LETTERS}])([^{_PATH_LETTERS}]*)")
_PATH_NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_ARITY = {"M": 2, "L": 2, "Q": 4, "C": 6, "A": 7}

Point = tuple[float, float]
Folder = Mapping[str, bytes]


class CaptureBundleError(ValueError):
    """A bundle that cannot be read as `ProductCaptureBundle/v1`; `subject` names the part."""

    def __init__(self, subject: str, problem: str):
        self.subject = subject
        super().__init__(f"{subject}: {problem}")


@dataclass(frozen=True, slots=True)
class Ellipse:
    rx: float
    ry: float


@dataclass(frozen=True, slots=True)
class Mark:
    """One placed thing on a view, by kind: neighborhood, record, goal, checkpoint, objective,
    task or shared contract. `group` is a record's neighborhood or a task's objective; `refers` the
    record a task advances or a shared contract stands for; `via` a shared contract's bridge."""

    mark_id: str
    kind: str
    at: Point
    group: str | None = None
    refers: str | None = None
    via: str | None = None
    maturity: str | None = None
    radius: float = 0.0
    outline: tuple[Point, ...] = ()
    merged: bool = False
    apex: bool = False


@dataclass(frozen=True, slots=True)
class Path:
    """A drawn path between two marks of one view; a bridge carries its id as `name`."""

    view: str
    source: str
    target: str
    kind: str
    d: str
    name: str | None = None


class Agent(NamedTuple):
    agent_id: str
    home: str
    at: Point
    hop_bridge: str | None
    hop_d: str | None


@dataclass(frozen=True, slots=True)
class Goal:
    """A goal on the outer frontier: its stated `angle` around the band and place `band` across it."""

    goal_id: str
    at: Point
    angle: float
    band: float
    trajectory: str
    checkpoint: str
    checkpoint_at: Point
    depends_on: tuple[str, ...]
    label: Point
    apex: bool = False


class HeatSpot(NamedTuple):
    heatmap: str
    view: str
    record: str
    level: str
    at: Point


class Zone(NamedTuple):
    zone_id: str
    source: str
    spans: tuple[str, ...]
    members: tuple[str, ...]
    edges: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class CaptureBundle:
    """A read `ProductCaptureBundle/v1`: its geometry typed, the document kept as `content`."""

    content: Mapping
    world_format: str
    world_sha256: str
    width: int
    height: int
    centre: Point
    inner: Ellipse
    outer: Ellipse
    band: str
    marks: Mapping[str, Mapping[str, Mark]]
    paths: tuple[Path, ...]
    agents: tuple[Agent, ...]
    goals: tuple[Goal, ...]
    zones: tuple[Zone, ...]
    heat: tuple[HeatSpot, ...]
    heatmaps: tuple[str, ...]
    cameras: frozenset[str]
    split: tuple[str, str] | None
    merge: tuple[str, tuple[str, ...]] | None

    def of_kind(self, view: str, kind: str) -> tuple[Mark, ...]:
        return tuple(m for m in self.marks[view].values() if m.kind == kind)


def text_digest(data: bytes) -> str:
    """SHA-256 of UTF-8 text with CRLF and CR line endings read as LF, as exports pin their files.

    Raises UnicodeDecodeError (a ValueError) for bytes that are not UTF-8 text.
    """
    text = data.decode("utf-8")
    return sha256(text.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")).hexdigest()


def read_pins(data: bytes) -> dict[str, str]:
    """The `<sha256>  <name>` lines of a `SHA256SUMS` file by name; raises ValueError otherwise."""
    pins: dict[str, str] = {}
    for line in data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if not line.strip():
            continue
        match = _PIN.match(line)
        if match is None:
            raise ValueError(f"{line[:40]!r} is not a <sha256>  <name> line")
        if match[2] in pins:
            raise ValueError(f"{match[2]} is pinned twice")
        pins[match[2]] = match[1]
    return pins


def path_segments(d: str) -> tuple[tuple[str, tuple[float, ...]], ...]:
    """The segments of an absolute SVG path, one command and its numbers each.

    Capture layouts write absolute `M`, `L`, `Q`, `C`, `A` and `Z` commands; a repeated set of
    numbers is one more segment of the same command (after a move, a line). Anything else, or a
    path that does not open with a move, raises ValueError.
    """
    text = d.strip() if isinstance(d, str) else ""
    found = _PATH_COMMAND.findall(text)
    if not text.startswith("M") or "".join(c + a for c, a in found) != text:
        raise ValueError("a path is absolute commands, opening with a move")
    segments = []
    for command, args in found:
        numbers = [float(n) for n in _PATH_NUMBER.findall(args)]
        if _PATH_NUMBER.sub("", args).strip(" ,\t\n"):
            raise ValueError(f"{command} carries something other than numbers")
        if command == "Z":
            if numbers:
                raise ValueError("Z takes no numbers")
            segments.append(("Z", ()))
            continue
        arity = _ARITY.get(command)
        if arity is None or not numbers or len(numbers) % arity:
            raise ValueError(f"{command} is not an absolute command with whole coordinate sets")
        for start in range(0, len(numbers), arity):
            segments.append((command if start == 0 or command != "M" else "L", tuple(numbers[start:start + arity])))
    return tuple(segments)


def path_points(d: str) -> tuple[Point, ...]:
    """The points an absolute SVG path passes through: where its move and each segment end."""
    return tuple((n[-2], n[-1]) for c, n in path_segments(d) if c != "Z")


def reach(point: Point, centre: Point, ellipse: Ellipse) -> float:
    """Where a point lies against an ellipse about the centre: 1 on it, below 1 inside it."""
    return math.hypot((point[0] - centre[0]) / ellipse.rx, (point[1] - centre[1]) / ellipse.ry)


def _fail(subject: str, problem: str) -> CaptureBundleError:
    return CaptureBundleError(subject, problem)


def _object(value: object, subject: str) -> Mapping:
    if not isinstance(value, Mapping):
        raise _fail(subject, "must be an object")
    return value


def _rows(content: Mapping, key: str, subject: str) -> list[Mapping]:
    rows = content.get(key)
    if not isinstance(rows, list) or not all(isinstance(r, Mapping) for r in rows):
        raise _fail(subject, f"{key} must be a list of objects")
    return rows


def _text(content: Mapping, key: str, subject: str) -> str:
    value = content.get(key)
    if not isinstance(value, str) or not value.strip():
        raise _fail(subject, f"{key} must be non-empty text")
    return value


def _ids(content: Mapping, key: str, subject: str) -> tuple[str, ...]:
    value = content.get(key)
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise _fail(subject, f"{key} must be a list of ids")
    return tuple(value)


def _number(content: Mapping, key: str, subject: str) -> float:
    value = content.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise _fail(subject, f"{key} must be a finite number")
    return float(value)


def _point(content: object, subject: str) -> Point:
    content = _object(content, subject)
    return (_number(content, "x", subject), _number(content, "y", subject))


def _drawn(content: Mapping, key: str, subject: str) -> tuple[str, tuple[Point, ...]]:
    d = _text(content, key, subject)
    try:
        return d, path_points(d)
    except ValueError as exc:
        raise _fail(subject, f"{key} is not a path: {exc}") from exc


def _pair(value: object, subject: str) -> tuple[str, str]:
    if not isinstance(value, list) or len(value) != 2 or not all(isinstance(v, str) and v for v in value):
        raise _fail(subject, "each edge is a pair of ids")
    return (value[0], value[1])


def _neighborhood(row: Mapping) -> Mark:
    key = _text(row, "key", "info neighborhood")
    subject = f"neighborhood {key}"
    _, outline = _drawn(row, "outline", subject)
    if len(outline) < 3:
        raise _fail(subject, "an outline encloses at least three points")
    return Mark(key, "neighborhood", _point(row, subject), radius=_number(row, "r", subject), outline=outline)


def _record(row: Mapping) -> Mark:
    record_id = _text(row, "id", "info node")
    subject = f"record {record_id}"
    if row.get("maturity") not in MATURITY:
        raise _fail(subject, f"maturity is one of {', '.join(MATURITY)}")
    if not isinstance(row.get("merged", False), bool):
        raise _fail(subject, "merged is true or false")
    return Mark(
        record_id, "record", _point(row, subject), group=_text(row, "neighborhood", subject),
        maturity=row["maturity"], merged=row.get("merged", False),
    )


def _edge(row: Mapping) -> Path:
    subject = f"info edge {row.get('from')} > {row.get('to')}"
    kind = row.get("kind")
    if kind not in ("internal", "bridge"):
        raise _fail(subject, "kind is internal or bridge")
    name = _text(row, "id", subject) if kind == "bridge" else None
    d, _ = _drawn(row, "d", subject)
    return Path("info", _text(row, "from", subject), _text(row, "to", subject), kind, d, name)


def _agent(row: Mapping) -> Agent:
    agent_id = _text(row, "id", "info agent")
    subject = f"agent {agent_id}"
    hop, bridge, d = row.get("hop"), None, None
    if hop is not None:
        bridge = _text(_object(hop, f"{subject} hop"), "bridge", subject)
        d, _ = _drawn(hop, "d", f"{subject} hop")
    return Agent(agent_id, _text(row, "home", subject), _point(row, subject), bridge, d)


def _goal(row: Mapping) -> Goal:
    goal_id = _text(row, "id", "info goal")
    subject = f"goal {goal_id}"
    compass = _object(row.get("compass"), f"{subject} compass")
    trajectory, _ = _drawn(row, "trajectory", subject)
    apex = row.get("apex", False)
    if not isinstance(apex, bool):
        raise _fail(subject, "apex is true or false")
    return Goal(
        goal_id, _point(row, subject), _number(row, "angle", subject), _number(row, "band", subject), trajectory,
        _text(compass, "id", f"{subject} compass"), _point(compass, f"{subject} compass"),
        _ids(compass, "depends_on", f"{subject} compass"), _point(row.get("label"), f"{subject} label"),
        apex,
    )


def _zone(row: Mapping) -> Zone:
    zone_id = _text(row, "id", "info zone")
    subject = f"zone {zone_id}"
    edges = row.get("edges")
    if not isinstance(edges, list):
        raise _fail(subject, "edges must be a list of pairs")
    return Zone(
        zone_id, _text(row, "source", subject), _ids(row, "spans", subject), _ids(row, "members", subject),
        tuple(_pair(e, subject) for e in edges),
    )


def _placed(view: str, marks: Iterable[Mark]) -> dict[str, Mark]:
    """The view's marks by id; one id names one mark of a view."""
    found: dict[str, Mark] = {}
    for mark in marks:
        if mark.mark_id in found:
            raise CaptureBundleError(f"{view} view", f"{mark.mark_id} names two marks")
        found[mark.mark_id] = mark
    return found


def _info(content: Mapping) -> tuple[dict[str, Mark], list[Path], tuple[Agent, ...], tuple[Goal, ...], tuple[Zone, ...], frozenset[str]]:
    info = _object(content.get("info"), "info")
    goals = tuple(_goal(r) for r in _rows(info, "goals", "info"))
    if sum(g.apex for g in goals) > 1:
        raise _fail("info", "at most one goal is the apex goal")
    marks = [_neighborhood(r) for r in _rows(info, "neighborhoods", "info")]
    marks += [_record(r) for r in _rows(info, "nodes", "info")]
    marks += [Mark(g.goal_id, "goal", g.at, apex=g.apex) for g in goals]
    marks += [Mark(g.checkpoint, "checkpoint", g.checkpoint_at) for g in goals]
    cameras = _object(info.get("cameras"), "info cameras")
    for key, camera in cameras.items():
        for axis in ("x", "y", "s"):
            _number(_object(camera, f"camera {key}"), axis, f"camera {key}")
    return (
        _placed("info", marks), [_edge(r) for r in _rows(info, "edges", "info")],
        tuple(_agent(r) for r in _rows(info, "agents", "info")), goals,
        tuple(_zone(r) for r in _rows(info, "zones", "info")), frozenset(cameras),
    )


def _task(content: Mapping) -> tuple[dict[str, Mark], list[Path]]:
    task = _object(content.get("task"), "task")
    marks = []
    for row in _rows(task, "objectives", "task"):
        subject = f"objective {_text(row, 'id', 'task objective')}"
        _, outline = _drawn(row, "outline", subject)
        marks.append(Mark(row["id"], "objective", _point(row, subject), radius=_number(row, "r", subject), outline=outline))
    for row in _rows(task, "tasks", "task"):
        subject = f"task {_text(row, 'id', 'task')}"
        if row.get("maturity") not in MATURITY:
            raise _fail(subject, f"maturity is one of {', '.join(MATURITY)}")
        marks.append(Mark(
            row["id"], "task", _point(row, subject), group=_text(row, "objective", subject),
            refers=_text(row, "advances", subject), maturity=row["maturity"],
        ))
    for row in _rows(task, "shared", "task"):
        subject = f"shared {_text(row, 'id', 'task shared')}"
        marks.append(Mark(row["id"], "shared", _point(row, subject), refers=_text(row, "record", subject), via=_text(row, "bridge", subject)))
    links = []
    for row in _rows(task, "links", "task"):
        subject = f"task link {row.get('from')} > {row.get('to')}"
        if row.get("kind") not in ("path", "overlap"):
            raise _fail(subject, "kind is path or overlap")
        links.append(Path("task", _text(row, "from", subject), _text(row, "to", subject), row["kind"], _drawn(row, "d", subject)[0]))
    return _placed("task", marks), links


def _heat(content: Mapping) -> tuple[tuple[str, ...], tuple[HeatSpot, ...]]:
    heat, spots = _object(content.get("heat"), "heat"), []
    for key, entry in heat.items():
        for view in VIEWS:
            for row in _rows(_object(entry, f"heat {key}"), view, f"heat {key}"):
                if row.get("level") not in LEVELS:
                    raise _fail(f"heat {key}", "a spot is hot or cool")
                spots.append(HeatSpot(key, view, _text(row, "at", f"heat {key}"), row["level"], _point(row, f"heat {key}")))
    return tuple(heat), tuple(spots)


def _replay(content: Mapping) -> tuple[tuple[str, str] | None, tuple[str, tuple[str, ...]] | None]:
    replay = _object(content.get("replay"), "replay")
    split, merge = replay.get("split"), replay.get("merge")
    if split is not None:
        split = (_text(_object(split, "replay split"), "neighborhood", "replay split"), _text(split, "from", "replay split"))
    if merge is not None:
        merge = (_text(_object(merge, "replay merge"), "neighborhood", "replay merge"), _ids(merge, "moved", "replay merge"))
    return split, merge


def _ellipse(frontier: Mapping, edge: str) -> Ellipse:
    ellipse = _object(frontier.get(edge), f"frontier {edge}")
    return Ellipse(_number(ellipse, "rx", f"frontier {edge}"), _number(ellipse, "ry", f"frontier {edge}"))


def read_bundle(data: bytes) -> CaptureBundle:
    """Read the exact bytes of a `ProductCaptureBundle/v1`; raises `CaptureBundleError`."""
    if not isinstance(data, bytes):
        raise _fail("bundle", "the document must be its exact bytes")
    try:
        content = strict_json_loads(data, "capture bundle")
    except (ValueError, RecursionError) as exc:
        raise _fail("bundle", "not unambiguous JSON") from exc
    if not isinstance(content, Mapping) or content.get("format") != BUNDLE_FORMAT:
        raise _fail("bundle", f"format must be {BUNDLE_FORMAT}")
    world = _object(content.get("world"), "world")
    if not _SHA256.match(str(world.get("sha256", ""))):
        raise _fail("world", "sha256 must be a lowercase hex digest")
    viewport = _object(content.get("viewport"), "viewport")
    if not all(type(viewport.get(k)) is int and viewport[k] > 0 for k in ("w", "h")):
        raise _fail("viewport", "w and h are positive whole pixels")
    frontier = _object(content.get("frontier"), "frontier")
    info, edges, agents, goals, zones, cameras = _info(content)
    task, links = _task(content)
    split, merge = _replay(content)
    heatmaps, heat = _heat(content)
    return CaptureBundle(
        content=content, world_format=_text(world, "format", "world"), world_sha256=world["sha256"],
        width=viewport["w"], height=viewport["h"], centre=_point(content.get("centre"), "centre"),
        inner=_ellipse(frontier, "inner"), outer=_ellipse(frontier, "outer"),
        band=_drawn(frontier, "band", "frontier")[0], marks={"info": info, "task": task}, paths=tuple(edges + links),
        agents=agents, goals=goals, zones=zones, heat=heat, heatmaps=heatmaps, cameras=cameras, split=split,
        merge=merge,
    )


def _pinned(files: Folder, names: Iterable[str], role: str) -> tuple[dict[str, str], list[Smell]]:
    """The text digest of each named file the folder holds, and every pin that does not hold."""
    route, digests, smells = f"{role}:{PINS_FILE}", {}, []
    for name in names:
        if name not in files:
            smells.append(Smell("file-missing", f"{role}:{name}", f"the {role} export holds no {name}"))
            continue
        try:
            digests[name] = text_digest(files[name])
        except UnicodeDecodeError:
            smells.append(Smell("pin-mismatch", f"{role}:{name}", f"{name} is not UTF-8 text"))
    if PINS_FILE not in files:
        return digests, [*smells, Smell("pin-missing", route, f"the {role} export holds no {PINS_FILE}")]
    try:
        pins = read_pins(files[PINS_FILE])
    except ValueError as exc:
        return digests, [*smells, Smell("pin-missing", route, f"{PINS_FILE} cannot be read: {exc}")]
    for name, digest in digests.items():
        if name not in pins:
            smells.append(Smell("pin-missing", route, f"{PINS_FILE} does not pin {name}"))
        elif pins[name] != digest:
            smells.append(Smell("pin-mismatch", f"{role}:{name}", f"{name} reads {digest[:12]}, its pin is {pins[name][:12]}"))
    return digests, smells


def _copy_smells(landing: Mapping[str, str], product: Mapping[str, str]) -> list[Smell]:
    return [
        Smell("copy-diverges", f"landing:{name}", f"the landing's {name} ({landing[name][:12]}) is not the product's ({digest[:12]})")
        for name, digest in sorted(product.items()) if name in landing and landing[name] != digest
    ]


# The facets each kind of world content is compared on, beyond its id.
_RECORD_FACETS = ("label", "type", "lens", "note", "ring", "maturity", "stage")
_COMPASS_FACETS = ("id", "label", "forecast", "depends_on")
_ZONE_FACETS = ("label", "source", "spans", "role", "downstream", "capability")
_COPY = ("maturity", "lenses", "asks", "hotspots", "pulses")
_HEADER = ("format", "as_of", "cut", "mode", "title")
_SECTIONS = ("neighborhood", "agents", "record", "edge", "goal", "zone", "heatmap", "objective", "task", "copy")


def _world_facets(world: Mapping) -> dict[str, dict[str, object]]:
    """What the world says the canvas holds, by section and id, as the bundle should restate it."""
    facets: dict[str, dict[str, object]] = {s: {} for s in _SECTIONS}
    for nb in _rows(world, "neighborhoods", "world"):
        key = _text(nb, "key", "world neighborhood")
        agents = _object(nb.get("agents"), f"world neighborhood {key} agents")
        facets["neighborhood"][key] = [nb.get("name"), nb.get("lenses"), nb.get("topology"), agents.get("scope")]
        facets["agents"][key] = agents.get("local")
        for row in _rows(nb, "nodes", f"world neighborhood {key}"):
            facets["record"][_text(row, "id", f"world neighborhood {key}")] = [key, *(row.get(f) for f in _RECORD_FACETS)]
        edges = nb.get("edges", [])
        if not isinstance(edges, list):
            raise _fail(f"world neighborhood {key}", "edges must be a list of pairs")
        for pair in edges:
            facets["edge"][">".join(_pair(pair, f"world neighborhood {key}"))] = ["internal"]
    for row in _rows(world, "bridges", "world"):
        facets["edge"][f"{row.get('from')}>{row.get('to')}"] = ["bridge", row.get("id"), row.get("type"), row.get("hop_reason")]
    for row in _rows(world, "goals", "world"):
        compass = _object(row.get("compass"), "world goal compass")
        facets["goal"][_text(row, "id", "world goal")] = [row.get("title"), *(compass.get(f) for f in _COMPASS_FACETS)]
    for row in _rows(world, "zones", "world"):
        facets["zone"][_text(row, "id", "world zone")] = [row.get(f) for f in _ZONE_FACETS]
    for row in _rows(world, "heatmaps", "world"):
        key = _text(row, "key", "world heatmap")
        facets["heatmap"][key] = [row.get("label"), row.get("reading"), sorted(_ids(row, "hot", key)), sorted(_ids(row, "cool", key))]
    for row in _rows(world, "objectives", "world"):
        objective = _text(row, "id", "world objective")
        facets["objective"][objective] = [row.get("title"), row.get("goal")]
        for task in _rows(row, "tasks", f"world objective {objective}"):
            facets["task"][_text(task, "id", "world task")] = [objective, task.get("title"), task.get("advances"), task.get("state")]
    facets["copy"] = {key: world.get(key) for key in _COPY} | {"change": world.get("change")}
    return facets


def _bundle_facets(bundle: CaptureBundle, change_keys: Iterable[str]) -> dict[str, dict[str, object]]:
    """What the bundle draws, in the shape `_world_facets` reads the world."""
    content, facets = bundle.content, {s: {} for s in _SECTIONS}
    info, task = content["info"], content["task"]
    for nb in info["neighborhoods"]:
        facets["neighborhood"][nb["key"]] = [nb.get("name"), nb.get("lenses"), nb.get("topology"), nb.get("scope")]
        facets["agents"][nb["key"]] = 0
    for agent in bundle.agents:
        facets["agents"][agent.home] = facets["agents"].get(agent.home, 0) + 1
    for row in info["nodes"]:
        facets["record"][row["id"]] = [row["neighborhood"], *(row.get(f) for f in _RECORD_FACETS)]
    for row in info["edges"]:
        internal = row["kind"] == "internal"
        facets["edge"][f"{row['from']}>{row['to']}"] = ["internal"] if internal else ["bridge", row["id"], row.get("type"), row.get("reason")]
    for row in info["goals"]:
        facets["goal"][row["id"]] = [row.get("title"), *(row["compass"].get(f) for f in _COMPASS_FACETS)]
    for row in info["zones"]:
        facets["zone"][row["id"]] = [row.get(f) for f in _ZONE_FACETS]
    for key, entry in content["heat"].items():
        spots = [s for s in bundle.heat if s.heatmap == key and s.view == "info"]
        facets["heatmap"][key] = [entry.get("label"), entry.get("reading")] + [sorted(s.record for s in spots if s.level == level) for level in LEVELS]
    for row in task["objectives"]:
        facets["objective"][row["id"]] = [row.get("title"), row.get("goal")]
    for row in task["tasks"]:
        facets["task"][row["id"]] = [row["objective"], row.get("title"), row.get("advances"), row.get("state")]
    change = content.get("change") if isinstance(content.get("change"), Mapping) else {}
    facets["copy"] = {key: content.get(key) for key in _COPY} | {"change": {k: change.get(k) for k in change_keys}}
    return facets


def _few(ids: Sequence[str]) -> str:
    shown = ", ".join(ids[:4])
    return shown if len(ids) <= 4 else f"{shown} and {len(ids) - 4} more"


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _compare(section: str, world: Mapping[str, object], drawn: Mapping[str, object]) -> list[Smell]:
    route, relinks = f"bundle:{section}", section == "edge"
    invented = sorted(set(drawn) - set(world))
    dropped = sorted(set(world) - set(drawn))
    restated = sorted(k for k in set(world) & set(drawn) if _canonical(world[k]) != _canonical(drawn[k]))
    smells = []
    if invented:
        smells.append(Smell("bundle-relinks" if relinks else "bundle-invents", route, f"the bundle draws {section} {_few(invented)}, which the world does not hold"))
    if dropped:
        smells.append(Smell("bundle-relinks" if relinks else "bundle-drops", route, f"the bundle leaves out {section} {_few(dropped)}, which the world holds"))
    if restated:
        smells.append(Smell("bundle-restyles", route, f"the bundle restates {section} {_few(restated)} differently from the world"))
    return smells


def _valid_as_of(value: object) -> bool:
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text or text != value or ("T" not in text and "t" not in text):
        return False
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() is not None


def _world_smells(bundle: CaptureBundle, data: bytes | None) -> list[Smell]:
    """The bundle draws exactly the world it names: every record, link, goal and line of copy."""
    route = f"landing:{WORLD_FILE}"
    if data is None:
        return []
    try:
        world = json.loads(data.decode("utf-8"))
        facets = _world_facets(_object(world, "world"))
    except (UnicodeDecodeError, json.JSONDecodeError, CaptureBundleError) as exc:
        return [Smell("world-malformed", route, f"the world cannot be read: {exc}")]
    header = bundle.content["world"]
    smells = [
        Smell("bundle-world-disagrees", "bundle:world", f"the bundle's world {key} is {header.get(key)!r}, the world's is {world.get(key)!r}")
        for key in _HEADER if header.get(key) != world.get(key)
    ]
    if header.get("as_of") == world.get("as_of") and not _valid_as_of(world.get("as_of")):
        smells.append(
            Smell(
                "bundle-world-disagrees",
                "bundle:world",
                f"world as_of must be an explicit timezone-aware ISO-8601 timestamp, not {world.get('as_of')!r}",
            )
        )
    change = world.get("change")
    drawn = _bundle_facets(bundle, change.keys() if isinstance(change, Mapping) else ())
    for section in _SECTIONS:
        smells += _compare(section, facets[section], drawn[section])
    return smells


def near(a: Point, b: Point, tolerance: float) -> bool:
    """Whether two points lie within `tolerance` of each other on both axes."""
    return abs(a[0] - b[0]) <= tolerance and abs(a[1] - b[1]) <= tolerance


def _inside(point: Point, polygon: Sequence[Point]) -> bool:
    """Whether a point lies inside a closed outline (even-odd rule)."""
    x, y, inside = point[0], point[1], False
    for (x1, y1), (x2, y2) in zip(polygon, [*polygon[1:], polygon[0]], strict=True):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def _xy(point: Point) -> str:
    return f"({point[0]:g}, {point[1]:g})"


def _path_smells(bundle: CaptureBundle, tolerance: float) -> list[Smell]:
    """Every drawn path runs from the mark it leaves to the mark it reaches."""
    smells = []
    for path in bundle.paths:
        marks, route = bundle.marks[path.view], f"bundle:{path.view}"
        label = f"{path.kind} path {path.source} > {path.target}"
        source, target = marks.get(path.source), marks.get(path.target)
        if source is None or target is None:
            smells.append(Smell("path-detached", route, f"{label} names a mark the {path.view} view does not place"))
            continue
        points = path_points(path.d)
        if not (near(points[0], source.at, tolerance) and near(points[-1], target.at, tolerance)):
            smells.append(Smell("path-detached", route, f"{label} runs {_xy(points[0])} to {_xy(points[-1])}, not {_xy(source.at)} to {_xy(target.at)}"))
    return smells


def _agent_smells(bundle: CaptureBundle, tolerance: float) -> list[Smell]:
    """Agents stay in their home neighborhood; one that hops travels a bridge out of it."""
    info, smells = bundle.marks["info"], []
    bridges = {p.name: p for p in bundle.paths if p.kind == "bridge"}
    for agent in bundle.agents:
        home, label = info.get(agent.home), f"agent {agent.agent_id}"
        if home is None or home.kind != "neighborhood":
            smells.append(Smell("mark-astray", "bundle:info", f"{label} has no home neighborhood {agent.home!r}"))
        elif not _inside(agent.at, home.outline):
            smells.append(Smell("mark-astray", "bundle:info", f"{label} at {_xy(agent.at)} sits outside its home {agent.home}"))
        if agent.hop_bridge is None:
            continue
        bridge = bridges.get(agent.hop_bridge)
        ends = None if bridge is None else (info.get(bridge.source), info.get(bridge.target))
        if ends is None or None in ends:
            smells.append(Smell("path-detached", "bundle:info", f"{label} hops {agent.hop_bridge!r}, which the view does not draw"))
            continue
        hop = path_points(agent.hop_d)
        if not (near(hop[0], ends[0].at, tolerance) and near(hop[-1], ends[1].at, tolerance)):
            smells.append(Smell("path-detached", "bundle:info", f"{label}'s hop does not run along {agent.hop_bridge}"))
        if ends[0].group != agent.home:
            smells.append(Smell("mark-astray", "bundle:info", f"{label} hops {agent.hop_bridge}, which leaves {ends[0].group}, not its home {agent.home}"))
    return smells


def _record_smells(bundle: CaptureBundle) -> list[Smell]:
    """Each record sits inside its neighborhood's outline; each neighborhood has a camera."""
    info, smells = bundle.marks["info"], []
    for record in bundle.of_kind("info", "record"):
        home = info.get(record.group)
        if home is None or home.kind != "neighborhood":
            smells.append(Smell("mark-astray", "bundle:info", f"record {record.mark_id} names no neighborhood {record.group!r}"))
        elif not _inside(record.at, home.outline):
            smells.append(Smell("mark-astray", "bundle:info", f"record {record.mark_id} at {_xy(record.at)} sits outside {record.group}"))
    missing = sorted(nb.mark_id for nb in bundle.of_kind("info", "neighborhood") if nb.mark_id not in bundle.cameras)
    if missing:
        smells.append(Smell("camera-missing", "bundle:info", f"no camera opens {_few(missing)} up close"))
    return smells


def _heat_smells(bundle: CaptureBundle, tolerance: float) -> list[Smell]:
    """Heat lights records: on the information view at the record, on the task view at its work."""
    info, smells = bundle.marks["info"], []
    tasks, objectives = bundle.of_kind("task", "task"), bundle.of_kind("task", "objective")
    for spot in bundle.heat:
        record, label = info.get(spot.record), f"heat {spot.heatmap} spot on {spot.record}"
        if record is None or record.kind != "record":
            smells.append(Smell("heat-detached", f"bundle:{spot.view}", f"{label} names no record the canvas places"))
        elif spot.view == "info" and not near(spot.at, record.at, tolerance):
            smells.append(Smell("heat-detached", "bundle:info", f"{label} sits at {_xy(spot.at)}, its record at {_xy(record.at)}"))
        elif spot.view == "task" and not (
            any(t.refers == spot.record and near(spot.at, t.at, tolerance) for t in tasks)
            or any(_inside(spot.at, o.outline) for o in objectives)
        ):
            smells.append(Smell("heat-detached", "bundle:task", f"{label} sits at {_xy(spot.at)}, on no task or objective"))
    return smells


def _task_smells(bundle: CaptureBundle) -> list[Smell]:
    """The task view shows the information view's records as they are."""
    info, task, smells = bundle.marks["info"], bundle.marks["task"], []
    bridges = {p.name: p for p in bundle.paths if p.kind == "bridge"}
    for mark in bundle.of_kind("task", "task"):
        record, objective = info.get(mark.refers), task.get(mark.group)
        if record is None or record.kind != "record":
            smells.append(Smell("view-diverges", "bundle:task", f"task {mark.mark_id} advances {mark.refers!r}, which the information view does not place"))
        elif record.maturity != mark.maturity:
            smells.append(Smell("view-diverges", "bundle:task", f"task {mark.mark_id} shows {mark.maturity}; its record {record.mark_id} is {record.maturity}"))
        if objective is None or objective.kind != "objective":
            smells.append(Smell("view-diverges", "bundle:task", f"task {mark.mark_id} names no objective {mark.group!r}"))
    for mark in bundle.of_kind("task", "shared"):
        bridge = bridges.get(mark.via)
        if bridge is None or mark.refers not in (bridge.source, bridge.target) or info.get(mark.refers) is None:
            smells.append(Smell("view-diverges", "bundle:task", f"shared contract {mark.mark_id} does not stand for a record of bridge {mark.via!r}"))
    return smells


def _zone_smells(bundle: CaptureBundle) -> list[Smell]:
    """A Zone of Influence stands for exact relationships the information view draws."""
    info, smells = bundle.marks["info"], []
    edges = {frozenset((p.source, p.target)) for p in bundle.paths if p.view == "info"}
    for zone in bundle.zones:
        members = set(zone.members)
        strays = sorted(
            m for m in members
            if (record := info.get(m)) is None or record.kind != "record" or record.group not in zone.spans
        )
        loose = sorted({e for pair in zone.edges for e in pair} - members)
        if zone.source not in members or strays or loose:
            smells.append(Smell("zone-detached", "bundle:info", f"zone {zone.zone_id} holds {_few(strays + loose) or 'no source'} outside its source's reach in {list(zone.spans)}"))
        invented = sorted(f"{a} > {b}" for a, b in zone.edges if frozenset((a, b)) not in edges)
        if invented:
            smells.append(Smell("zone-invents-edge", "bundle:info", f"zone {zone.zone_id} stands for {_few(invented)}, which the view does not draw"))
    return smells


def _replay_detail(bundle: CaptureBundle) -> str | None:
    """Why the split and merge replay does not name what it moves, or None when it does."""
    info = bundle.marks["info"]

    def neighborhood(key: str) -> bool:
        return key in info and info[key].kind == "neighborhood"

    flagged = {r.mark_id for r in bundle.of_kind("info", "record") if r.merged}
    if bundle.split and not all(neighborhood(k) for k in bundle.split):
        return f"the split replays {list(bundle.split)}, which are not both neighborhoods"
    if bundle.merge is None:
        return f"records {_few(sorted(flagged))} are marked merged with no merge to replay" if flagged else None
    key, moved = bundle.merge
    if not neighborhood(key) or set(moved) != flagged or any(info[m].group != key for m in moved if m in info):
        return f"the merge into {key} moves {_few(sorted(moved))}, not the records marked merged into it"
    return None


def anchor_smells(bundle: CaptureBundle, *, tolerance: float = 0.15) -> tuple[Smell, ...]:
    """Every drawn path, spot and mark the bundle does not anchor where its own layout placed things.

    Paths start and end on their marks, agents and records stay inside their neighborhood outline,
    hops follow their bridge, heat sits on its records, tasks show their record's maturity, zones
    stand for drawn edges, every neighborhood has a camera and the split and merge replay names
    the neighborhoods and records it moves. `tolerance` is in viewport units.
    """
    if tolerance < 0:
        raise ValueError("tolerance is non-negative")
    smells = _path_smells(bundle, tolerance) + _agent_smells(bundle, tolerance) + _record_smells(bundle)
    smells += _heat_smells(bundle, tolerance) + _task_smells(bundle) + _zone_smells(bundle)
    detail = _replay_detail(bundle)
    if detail is not None:
        smells.append(Smell("replay-detached", "bundle:replay", detail))
    return ordered(smells)


def _box(mark: Mark) -> tuple[float, float, float, float]:
    r = mark.radius or 0.5
    return (mark.at[0] - r, mark.at[1] - r, 2 * r, 2 * r)


def bundle_scene(bundle: CaptureBundle, view: str) -> Scene:
    """One view of the bundle as a `product-scene/1` structure, as a landing must draw it.

    Its marks are the scene's nodes (kind, maturity and a box about where each sits; neighborhoods
    and objectives span their radius) and the paths between them its edges. Agents travel, so a
    measurement is not held to where the layout parks them.
    """
    marks = bundle.marks[view]
    nodes = tuple(SceneNode(m.mark_id, m.kind, _box(m), m.maturity, m.apex) for m in marks.values())
    edges = frozenset(
        tuple(sorted((p.source, p.target))) for p in bundle.paths
        if p.view == view and p.source in marks and p.target in marks
    )
    return Scene(view, bundle.width, bundle.height, nodes, edges)


def landing_render_smells(bundle: CaptureBundle, renders: Sequence[bytes], *, layout_tolerance: float = 0.02) -> tuple[Smell, ...]:
    """Every way the landing's measured drawing departs from the bundle it replays.

    `renders` are exact `product-scene/1` bytes a browser measured from the landing, one per view
    it drew (`info` or `task`), with node ids as the bundle names its marks. Each must show its
    view's marks and edges and place every mark within `layout_tolerance` of the frame of where
    the bundle placed it (`products_capture_fidelity.replay_smells`).
    """
    smells: list[Smell] = []
    for index, data in enumerate(renders):
        label = f"landing render {index}"
        try:
            drawn = read_scene(data, label)
        except CaptureManifestError as exc:
            smells.append(Smell("render-malformed", f"render:{index}", str(exc)))
            continue
        if drawn.view not in bundle.marks:
            smells.append(Smell("render-view-unknown", f"render:{index}", f"{label} measures view {drawn.view!r}; the bundle lays out {', '.join(VIEWS)}"))
            continue
        smells += replay_smells(
            drawn, bundle_scene(bundle, drawn.view), label=f"landing render of {drawn.view}",
            route=f"render:{drawn.view}", layout_tolerance=layout_tolerance,
        )
    return ordered(smells)


def parity_smells(
    landing: Folder, product: Folder | None, *, renders: Sequence[bytes] = (), tolerance: float = 0.15,
    layout_tolerance: float = 0.02,
) -> tuple[Smell, ...]:
    """Every reason the landing export is not a faithful replay of the product's own capture.

    `landing` and `product` map file names to their exact bytes; a missing `product` fails closed
    (`product-export-missing`). Pins hold (`file-missing`, `pin-missing`, `pin-mismatch`), the
    landing's copies are the product's (`copy-diverges`), the bundle was laid out from the
    landing's world (`bundle-other-world`) and draws exactly what it holds (`bundle-invents`,
    `bundle-drops`, `bundle-restyles`, `bundle-relinks`, `bundle-world-disagrees`), its geometry is
    anchored (`anchor_smells`) and any measured `renders` match it (`landing_render_smells`).
    """
    digests, smells = _pinned(landing, LANDING_FILES, "landing")
    if product is None:
        smells.append(Smell("product-export-missing", "product", "no product export was given, so the landing's copies join nothing"))
    else:
        names = PRODUCT_FILES + ((BUNDLE_FILE,) if BUNDLE_FILE in product else ())
        product_digests, found = _pinned(product, names, "product")
        smells += found + _copy_smells(digests, product_digests)
    if BUNDLE_FILE not in landing:
        return ordered(smells)
    try:
        bundle = read_bundle(landing[BUNDLE_FILE])
    except CaptureBundleError as exc:
        return ordered([*smells, Smell("bundle-malformed", f"landing:{BUNDLE_FILE}", str(exc))])
    if WORLD_FILE in digests and bundle.world_sha256 != digests[WORLD_FILE]:
        smells.append(Smell("bundle-other-world", f"landing:{BUNDLE_FILE}", f"laid out from world {bundle.world_sha256[:12]}; the landing holds {digests[WORLD_FILE][:12]}"))
    smells += _world_smells(bundle, landing.get(WORLD_FILE))
    smells += anchor_smells(bundle, tolerance=tolerance)
    smells += landing_render_smells(bundle, renders, layout_tolerance=layout_tolerance)
    return ordered(smells)
