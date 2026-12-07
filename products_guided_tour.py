"""Guided-tour overlay qualification: binary choices over captured transitions, yielding to the visitor.

The guided tour sits on top of the captured product canvas, beside the intent bar, and steers the
visitor between views with simple two-way choices. A `guided-tour/1` document is its decision
tree: the `root` node, the `start_view` the canvas opens on, the `targets` (views the tour must
reach) and the `nodes`, each with a `prompt` and exactly two `choices`. A choice has a `label` and
goes on to the `next` node, steers the canvas to a `view` through a captured `transition` (an
`animation_id` from the product capture manifest, `products_capture_fidelity`), or both.

`tour_smells` checks the tree: every node offers exactly two choices, every choice leads
somewhere, the tree has no cycles or orphans, every view change plays a captured animation that
starts from the view the tour is on and lands on the chosen view, and every target is reached in
at most `max_choices` choices.

`tour_session_smells` checks a `tour-session/1` recorded by a browser run of the overlay: the
`viewport`, the measured `overlay` boxes (`tour` panel and `intent_bar`, `[x, y, width, height]`),
the primary visual `landmarks` (`id`, `kind`, `box`) and the timed `events`:

- `state` (`state` `running`, `paused` or `finished`, the tour `node` and the canvas `view`);
- `choice` (the `node` and the `choice` index taken);
- `transition` (the `animation` played, from `t_ms` to `end_ms`);
- `canvas-input` (the visitor acting directly on the canvas: `input` `pointer`, `drag`, `wheel`
  or `key`).

The session qualifies when the tour starts at its root, takes only choices of its tree, plays the
captured transition each choice calls for, and yields to the visitor: within `yield_ms` of a
direct canvas input the tour is paused and any running transition has eased to a stop; while
paused it neither chooses nor animates; and it resumes at the node it paused on. The session must
exercise an interrupt and a resume. The overlay stays in the viewport and covers no more than
`max_occlusion` of any primary landmark (neighborhoods, goals, heatmaps, wins, hotspots). The
session's own claims are confirmed by the host's evidence oracle, which must have watched the same
bytes in a browser. Nothing here fetches, opens a store or starts a process.
"""

import json
import math
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256

from products_capture_fidelity import AnimationDescriptor, ProductCaptureManifest
from products_page_reading import Smell, ordered

__all__ = (
    "PRIMARY_LANDMARKS",
    "SESSION_FORMAT",
    "SESSION_OBSERVATION_FORMAT",
    "TOUR_FORMAT",
    "GuidedTour",
    "GuidedTourError",
    "TourChoice",
    "TourNode",
    "read_tour",
    "replay_session_smells",
    "tour_session_smells",
    "tour_smells",
)
TOUR_FORMAT = "guided-tour/1"
SESSION_FORMAT = "tour-session/1"
SESSION_OBSERVATION_FORMAT = "tour-session-observation/1"
BROWSER_METHOD = "browser"
PRIMARY_LANDMARKS = frozenset({"neighborhood", "goal", "heatmap", "win", "hotspot"})
STATES = ("running", "paused", "finished")
EVENT_TYPES = ("state", "choice", "transition", "canvas-input")
INPUTS = ("pointer", "drag", "wheel", "key")
OVERLAY_PARTS = ("tour", "intent_bar")

Box = tuple[float, float, float, float]
SessionOracle = Callable[[str], Mapping | None]


class GuidedTourError(ValueError):
    def __init__(self, reason: str, subject: str):
        self.reason = reason
        self.subject = subject
        super().__init__(f"{reason}: {subject}")


@dataclass(frozen=True, slots=True)
class TourChoice:
    label: str
    next: str | None = None
    view: str | None = None
    transition: str | None = None


@dataclass(frozen=True, slots=True)
class TourNode:
    node_id: str
    prompt: str
    choices: tuple[TourChoice, ...]


@dataclass(frozen=True, slots=True)
class GuidedTour:
    """A binary decision tree of tour prompts over the canvas views it steers between."""

    root: str
    start_view: str
    targets: tuple[str, ...]
    nodes: Mapping[str, TourNode]


def _fail(subject: str, problem: str) -> GuidedTourError:
    return GuidedTourError("invalid-document", f"{subject}: {problem}")


def _reject_constant(token: str) -> object:
    raise ValueError(f"non-finite JSON constant {token!r}")


def _json(data: bytes, fmt: str, subject: str) -> Mapping:
    if not isinstance(data, bytes):
        raise _fail(subject, "the document must be its exact bytes")
    try:
        content = json.loads(data.decode("utf-8"), parse_constant=_reject_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise _fail(subject, "not JSON") from exc
    if not isinstance(content, Mapping) or content.get("format") != fmt:
        raise _fail(subject, f"format must be {fmt}")
    return content


def _text(content: Mapping, key: str, subject: str, *, optional: bool = False) -> str | None:
    value = content.get(key)
    if value is None and optional:
        return None
    if not isinstance(value, str) or not value.strip():
        raise _fail(subject, f"{key} must be non-empty text")
    return value


def _choice(row: object, subject: str) -> TourChoice:
    if not isinstance(row, Mapping):
        raise _fail(subject, "each choice is an object")
    return TourChoice(
        label=_text(row, "label", subject), next=_text(row, "next", subject, optional=True),
        view=_text(row, "view", subject, optional=True), transition=_text(row, "transition", subject, optional=True),
    )


def _tour_node(node_id: str, row: object) -> TourNode:
    subject = f"tour node {node_id}"
    if not isinstance(row, Mapping) or not isinstance(row.get("choices"), list):
        raise _fail(subject, "a node holds a prompt and a list of choices")
    return TourNode(node_id, _text(row, "prompt", subject), tuple(_choice(c, subject) for c in row["choices"]))


def read_tour(data: bytes) -> GuidedTour:
    """Read the exact bytes of a `guided-tour/1`; raises `GuidedTourError`."""
    content = _json(data, TOUR_FORMAT, "tour")
    nodes, targets = content.get("nodes"), content.get("targets")
    if not isinstance(nodes, Mapping) or not nodes:
        raise _fail("tour", "nodes maps node ids to prompts and choices")
    if not isinstance(targets, list) or not targets or not all(isinstance(t, str) and t for t in targets):
        raise _fail("tour", "targets lists the views the tour reaches")
    root = _text(content, "root", "tour")
    if root not in nodes:
        raise _fail("tour", f"the root {root!r} is not a node")
    return GuidedTour(
        root=root, start_view=_text(content, "start_view", "tour"), targets=tuple(dict.fromkeys(targets)),
        nodes={str(k): _tour_node(str(k), v) for k, v in nodes.items()},
    )


def _animations(manifest: ProductCaptureManifest) -> dict[str, AnimationDescriptor]:
    return {a.animation_id: a for a in manifest.animations}


def _transition_smell(choice: TourChoice, where: str, view: str, animations: Mapping[str, AnimationDescriptor], route: str) -> Smell | None:
    """A view change plays a captured animation from the view the tour is on to the chosen view."""
    if choice.view is None:
        if choice.transition is not None:
            return Smell("transition-mismatched", route, f"{where}: names transition {choice.transition!r} without a target view")
        return None
    if choice.view == view and choice.transition is None:
        return None
    if choice.transition is None:
        return Smell("transition-missing", route, f"{where}: steers to {choice.view!r} with no captured transition")
    animation = animations.get(choice.transition)
    if animation is None:
        return Smell("transition-uncaptured", route, f"{where}: plays {choice.transition!r}, which no product capture recorded")
    if (animation.from_view, animation.to_view) != (view, choice.view):
        return Smell(
            "transition-mismatched", route,
            f"{where}: {choice.transition!r} moves {animation.from_view!r} to {animation.to_view!r}, the tour needs {view!r} to {choice.view!r}",
        )
    return None


def _shape_smells(tour: GuidedTour, route: str) -> list[Smell]:
    smells = []
    for node in tour.nodes.values():
        if len(node.choices) != 2:
            smells.append(Smell("choice-not-binary", route, f"node {node.node_id!r} offers {len(node.choices)} choice(s), not two"))
        for index, choice in enumerate(node.choices):
            where = f"node {node.node_id!r} choice {index}"
            if choice.next is None and choice.view is None:
                smells.append(Smell("choice-dead-end", route, f"{where} ({choice.label!r}) leads nowhere"))
            elif choice.next is not None and choice.next not in tour.nodes:
                smells.append(Smell("tour-dangling", route, f"{where} goes on to {choice.next!r}, which is not a node"))
    return smells


def _cycle(tour: GuidedTour) -> str | None:
    """A node that can be reached again from itself, if any."""
    state: dict[str, int] = {}

    def visit(node_id: str) -> str | None:
        state[node_id] = 1
        for choice in tour.nodes[node_id].choices:
            if choice.next not in tour.nodes:
                continue
            if state.get(choice.next) == 1:
                return choice.next
            if choice.next not in state and (found := visit(choice.next)):
                return found
        state[node_id] = 2
        return None

    return next((found for n in tour.nodes if n not in state and (found := visit(n))), None)


def _walk(tour: GuidedTour, animations: Mapping[str, AnimationDescriptor], route: str) -> tuple[dict[str, int], set[str], list[Smell]]:
    """Breadth-first over (node, view): the fewest choices to each view, nodes reached, transitions."""
    depth = {tour.start_view: 0}
    reached, smells = {tour.root}, []
    queue = deque([(tour.root, tour.start_view, 0)])
    seen = {(tour.root, tour.start_view)}
    while queue:
        node_id, view, taken = queue.popleft()
        for index, choice in enumerate(tour.nodes[node_id].choices):
            smell = _transition_smell(choice, f"node {node_id!r} choice {index}", view, animations, route)
            if smell is not None:
                smells.append(smell)
            landed = choice.view or view
            depth.setdefault(landed, taken + 1)
            if choice.next in tour.nodes and (choice.next, landed) not in seen:
                seen.add((choice.next, landed))
                reached.add(choice.next)
                queue.append((choice.next, landed, taken + 1))
    return depth, reached, smells


def tour_smells(tour: bytes, manifest: ProductCaptureManifest, *, max_choices: int = 3, route: str = "tour") -> tuple[Smell, ...]:
    """Every reason the `guided-tour/1` bytes are not a binary tour over captured transitions.

    `manifest` is the read product capture manifest whose animations the tour may play. Each of the
    tour's targets must be reached in at most `max_choices` choices from the root.
    """
    if max_choices < 1:
        raise ValueError("max_choices must be at least 1")
    try:
        parsed = read_tour(tour)
    except GuidedTourError as exc:
        return (Smell("tour-malformed", route, str(exc)),)
    smells = _shape_smells(parsed, route)
    looped = _cycle(parsed)
    if looped is not None:
        return ordered([*smells, Smell("tour-cycle", route, f"node {looped!r} leads back to itself")])
    depth, reached, found = _walk(parsed, _animations(manifest), route)
    smells += found
    for orphan in sorted(set(parsed.nodes) - reached):
        smells.append(Smell("tour-orphan", route, f"node {orphan!r} cannot be reached from the root"))
    for target in parsed.targets:
        if target not in depth:
            smells.append(Smell("target-unreachable", route, f"no path of choices reaches {target!r}"))
        elif depth[target] > max_choices:
            smells.append(Smell("target-too-deep", route, f"{target!r} takes {depth[target]} choices; at most {max_choices}"))
    return ordered(smells)


@dataclass(frozen=True, slots=True)
class _Event:
    t_ms: float
    kind: str
    body: Mapping


@dataclass(frozen=True, slots=True)
class _Session:
    digest: str
    run: str
    tour_sha256: str
    width: int
    height: int
    overlay: Mapping[str, Box]
    landmarks: tuple[tuple[str, str, Box], ...]
    events: tuple[_Event, ...]


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _box(value: object, name: str) -> Box:
    if not isinstance(value, list) or len(value) != 4 or not all(_number(v) for v in value) or min(value[2:]) <= 0:
        raise _fail("session", f"{name} is [x, y, width, height] with positive size")
    return (float(value[0]), float(value[1]), float(value[2]), float(value[3]))


def _event(row: object) -> _Event:
    if not isinstance(row, Mapping) or not _number(row.get("t_ms")) or row.get("type") not in EVENT_TYPES:
        raise _fail("session", f"each event has a t_ms and a type in {', '.join(EVENT_TYPES)}")
    kind = row["type"]
    if kind == "state" and row.get("state") not in STATES:
        raise _fail("session", f"a state event's state is one of {', '.join(STATES)}")
    if kind == "choice" and type(row.get("choice")) is not int:
        raise _fail("session", "a choice event names its choice index")
    if kind == "transition" and (not _number(row.get("end_ms")) or row["end_ms"] < row["t_ms"] or not isinstance(row.get("animation"), str)):
        raise _fail("session", "a transition event names its animation and ends after it starts")
    if kind == "canvas-input" and row.get("input") not in INPUTS:
        raise _fail("session", f"a canvas input is one of {', '.join(INPUTS)}")
    return _Event(float(row["t_ms"]), kind, row)


def _landmarks(rows: object) -> tuple[tuple[str, str, Box], ...]:
    if not isinstance(rows, list):
        raise _fail("session", "landmarks must be a list")
    found = []
    for row in rows:
        if not isinstance(row, Mapping) or not all(isinstance(row.get(k), str) and row[k] for k in ("id", "kind")):
            raise _fail("session", "each landmark has an id, a kind and a box")
        found.append((row["id"], row["kind"], _box(row.get("box"), f"landmark {row['id']}")))
    return tuple(found)


def _read_session(data: bytes) -> _Session:
    content = _json(data, SESSION_FORMAT, "session")
    viewport, overlay, events = content.get("viewport"), content.get("overlay", {}), content.get("events")
    if not isinstance(viewport, Mapping) or not all(type(viewport.get(k)) is int and viewport[k] > 0 for k in ("width", "height")):
        raise _fail("session", "viewport width and height are positive whole pixels")
    if not isinstance(overlay, Mapping) or not isinstance(events, list):
        raise _fail("session", "overlay is an object of boxes and events a list")
    timed = sorted((_event(e) for e in events), key=lambda e: e.t_ms)
    return _Session(
        digest=sha256(data).hexdigest(), run=_text(content, "run", "session"),
        tour_sha256=_text(content, "tour_sha256", "session"), width=viewport["width"], height=viewport["height"],
        overlay={p: _box(overlay[p], f"overlay.{p}") for p in OVERLAY_PARTS if overlay.get(p) is not None},
        landmarks=_landmarks(content.get("landmarks", [])), events=tuple(timed),
    )


def _overlap(a: Box, b: Box) -> float:
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return max(0.0, w) * max(0.0, h)


def _overlay_smells(session: _Session, route: str, max_occlusion: float, kinds: frozenset[str]) -> list[Smell]:
    """The overlay is in view and leaves the primary landmarks visible."""
    smells = []
    for part in OVERLAY_PARTS:
        box = session.overlay.get(part)
        if box is None:
            smells.append(Smell(f"{part.replace('_', '-')}-missing", route, f"run {session.run}: the overlay has no {part.replace('_', ' ')}"))
        elif box[0] < 0 or box[1] < 0 or box[0] + box[2] > session.width or box[1] + box[3] > session.height:
            smells.append(Smell("overlay-offscreen", route, f"run {session.run}: the {part.replace('_', ' ')} leaves the {session.width}x{session.height} viewport"))
    primary = [lm for lm in session.landmarks if lm[1] in kinds]
    if not primary:
        smells.append(Smell("landmarks-unmeasured", route, f"run {session.run}: no primary landmark was measured"))
    for landmark_id, kind, box in primary:
        area = box[2] * box[3]
        covered = min(area, sum(_overlap(o, box) for o in session.overlay.values()))
        if area > 0 and covered / area > max_occlusion:
            smells.append(Smell("overlay-occludes-landmark", route, f"run {session.run}: the overlay covers {covered / area:.0%} of {kind} {landmark_id!r}"))
    return smells


class _Replay:
    """The tour's position as the session's events play, and every rule the events break."""

    def __init__(self, tour: GuidedTour, animations: Mapping[str, AnimationDescriptor], session: _Session, route: str, yield_ms: float):
        self.tour, self.animations, self.session = tour, animations, session
        self.route, self.yield_ms = route, yield_ms
        self.running, self.node, self.view = False, None, tour.start_view
        self.pending: str | None = None
        self.pending_view: str | None = None
        self.paused_at: str | None = None
        self.paused_view: str | None = None
        self.started = self.interrupted = self.resumed = False
        self.smells: list[Smell] = []

    def smell(self, code: str, at: float, detail: str) -> None:
        self.smells.append(Smell(code, self.route, f"run {self.session.run} at {at:g}ms: {detail}"))

    def state(self, event: _Event) -> None:
        body, at = event.body, event.t_ms
        if not self.started:
            self.started = True
            if body["state"] != "running" or body.get("node") != self.tour.root:
                self.smell("session-off-tree", at, f"the tour opens {body['state']} at {body.get('node')!r}, not running at its root")
            if self.view and "view" in body and body.get("view") != self.view:
                self.smell("session-off-tree", at, f"state reports view {body.get('view')!r}, replay is on {self.view!r}")
            self.running, self.node = body["state"] == "running", body.get("node")
            return
        if self.view and "view" in body:
            allowed_views = {self.view}
            if self.pending is not None and self.pending_view is not None:
                allowed_views.add(self.pending_view)
            if body["state"] == "running" and self.paused_at is not None and self.paused_view is not None:
                allowed_views.add(self.paused_view)
            if body.get("view") not in allowed_views:
                self.smell("session-off-tree", at, f"state reports view {body.get('view')!r}, replay is on {self.view!r}")
        if body["state"] == "paused":
            if body.get("node") != self.node:
                self.smell("tour-position-lost", at, f"paused at {body.get('node')!r}, the tour was at {self.node!r}")
            self.running, self.paused_at, self.paused_view = False, self.node, self.view
        elif body["state"] == "running" and self.paused_at is not None:
            if body.get("node") != self.paused_at:
                self.smell("tour-position-lost", at, f"resumed at {body.get('node')!r}, it paused at {self.paused_at!r}")
            self.running, self.paused_at, self.paused_view, self.resumed = True, None, None, True
        else:
            self.running = body["state"] == "running"

    def choice(self, event: _Event) -> None:
        body, at = event.body, event.t_ms
        if not self.running:
            self.smell("tour-fights-user", at, "the tour chose while paused")
        node = self.tour.nodes.get(body.get("node"))
        if node is None or body.get("node") != self.node or not 0 <= body["choice"] < len(node.choices):
            self.smell("session-off-tree", at, f"choice {body['choice']} at {body.get('node')!r} is not open at {self.node!r}")
            return
        if self.pending is not None:
            self.smell("transition-missing", at, f"a prior choice called for {self.pending or 'a transition'} which never played")
            self.pending = None
            self.pending_view = None
        choice = node.choices[body["choice"]]
        if choice.view is not None and choice.view != self.view:
            self.pending = choice.transition or ""
            self.pending_view = choice.view
        self.node = choice.next

    def transition(self, event: _Event) -> None:
        body, at = event.body, event.t_ms
        if not self.running:
            self.smell("tour-fights-user", at, f"the tour animated {body['animation']!r} while paused")
        animation = self.animations.get(body["animation"])
        if animation is None:
            self.smell("transition-uncaptured", at, f"played {body['animation']!r}, which no product capture recorded")
        elif self.pending != body["animation"]:
            self.smell("session-off-tree", at, f"played {body['animation']!r}; the choice called for {self.pending or 'none'}")
        elif (animation.from_view, animation.to_view) != (self.view, self.pending_view):
            self.smell(
                "transition-mismatched", at,
                f"{body['animation']!r} moves {animation.from_view!r} to {animation.to_view!r}, replay needed {self.view!r} to {self.pending_view!r}",
            )
            self.view = animation.to_view
        else:
            self.view = animation.to_view
        self.pending = None
        self.pending_view = None

    def canvas_input(self, event: _Event) -> None:
        at = event.t_ms
        if not self.running:
            return
        self.interrupted = True
        if not any(e.kind == "state" and e.body["state"] == "paused" and at <= e.t_ms <= at + self.yield_ms for e in self.session.events):
            self.smell("tour-not-yielding", at, f"the tour did not pause within {self.yield_ms:g}ms of a {event.body['input']} on the canvas")
        for other in self.session.events:
            if other.kind == "transition" and other.t_ms <= at < other.body["end_ms"] and other.body["end_ms"] > at + self.yield_ms:
                self.smell("transition-not-interruptible", at, f"{other.body['animation']!r} ran on to {other.body['end_ms']:g}ms over the visitor")

    def play(self) -> list[Smell]:
        handlers = {"state": self.state, "choice": self.choice, "transition": self.transition, "canvas-input": self.canvas_input}
        for event in self.session.events:
            handlers[event.kind](event)
        end = self.session.events[-1].t_ms if self.session.events else 0.0
        if not self.started:
            self.smell("session-off-tree", end, "the tour never started")
        if self.pending is not None:
            self.smell("transition-missing", end, "a choice steered the canvas but its captured transition never played")
        if not self.interrupted:
            self.smell("interrupt-unexercised", end, "the visitor never acted on the canvas during the tour")
        elif not self.resumed:
            self.smell("resume-unexercised", end, "the tour never resumed after yielding")
        return self.smells


def _session_oracle_smells(session: _Session, oracle: SessionOracle, route: str) -> list[Smell]:
    label = f"run {session.run}"
    try:
        observed = oracle(session.digest)
    except (LookupError, OSError, ValueError) as exc:
        return [Smell("oracle-unavailable", route, f"{label}: the evidence oracle failed: {type(exc).__name__}")]
    if not isinstance(observed, Mapping) or observed.get("format") != SESSION_OBSERVATION_FORMAT or observed.get("capture_sha256") != session.digest:
        return [Smell("session-unattested", route, f"{label}: the oracle holds no {SESSION_OBSERVATION_FORMAT} of {session.digest[:12]}")]
    if observed.get("method") != BROWSER_METHOD:
        return [Smell("premarked-only-proof", route, f"{label}: observed as {observed.get('method')!r}, not a browser run")]
    smells = []
    if observed.get("run") != session.run:
        smells.append(Smell("oracle-disagrees", route, f"{label}: the oracle saw run {observed.get('run')!r}"))
    for fact, seen in (("yielded", "yield to the visitor"), ("resumed", "resume where it paused")):
        if observed.get(fact) is not True:
            smells.append(Smell("oracle-disagrees", route, f"{label}: the oracle did not see the tour {seen}"))
    return smells


def _check_limits(yield_ms: float, max_occlusion: float) -> None:
    if yield_ms < 0 or not 0 <= max_occlusion < 1:
        raise ValueError("yield_ms is non-negative and max_occlusion a share in [0, 1)")


def tour_session_smells(
    sessions: Sequence[bytes], tour: bytes, manifest: ProductCaptureManifest, oracle: SessionOracle, *,
    route: str = "tour", yield_ms: float = 250.0, max_occlusion: float = 0.0,
    landmark_kinds: frozenset[str] = PRIMARY_LANDMARKS,
) -> tuple[Smell, ...]:
    """Every reason the recorded `tour-session/1` runs do not show a yielding, unobstructive tour.

    `sessions` are the exact bytes the browser runs wrote; `tour` the exact `guided-tour/1` bytes
    they played (each session names its SHA-256 digest); `manifest` the read capture manifest whose
    animations the tour may play. `oracle` is the host's evidence-oracle port: given a session's
    digest it returns the independent `tour-session-observation/1`, or None. The tour must pause
    within `yield_ms` of direct canvas input, and the overlay may cover at most `max_occlusion` of
    any landmark whose kind is in `landmark_kinds`. No session is a smell, never a pass.
    """
    _check_limits(yield_ms, max_occlusion)
    try:
        parsed = read_tour(tour)
    except GuidedTourError as exc:
        return (Smell("tour-malformed", route, str(exc)),)
    return replay_session_smells(
        sessions, parsed, sha256(tour).hexdigest(), _animations(manifest), oracle, route=route,
        yield_ms=yield_ms, max_occlusion=max_occlusion, landmark_kinds=landmark_kinds,
    )


def replay_session_smells(
    sessions: Sequence[bytes], tour: GuidedTour, tour_sha256: str, animations: Mapping[str, AnimationDescriptor],
    oracle: SessionOracle, *, route: str = "tour", yield_ms: float = 250.0, max_occlusion: float = 0.0,
    landmark_kinds: frozenset[str] = PRIMARY_LANDMARKS,
) -> tuple[Smell, ...]:
    """`tour_session_smells` for a tour already read: sessions must name `tour_sha256`.

    A tour read from another document (a capture export's guide, for one) replays here with the
    digest that document is pinned by and the captured `animations` its choices may play.
    """
    _check_limits(yield_ms, max_occlusion)
    if not sessions:
        return (Smell("session-missing", route, "no tour session was recorded"),)
    smells = []
    for index, data in enumerate(sessions):
        try:
            session = _read_session(data)
        except GuidedTourError as exc:
            smells.append(Smell("session-malformed", route, f"session {index}: {exc}"))
            continue
        if session.tour_sha256 != tour_sha256:
            smells.append(Smell("session-other-tour", route, f"run {session.run}: played tour {session.tour_sha256[:12]}, not {tour_sha256[:12]}"))
        smells += _overlay_smells(session, route, max_occlusion, landmark_kinds)
        smells += _Replay(tour, animations, session, route, yield_ms).play()
        smells += _session_oracle_smells(session, oracle, route)
    return ordered(smells)
