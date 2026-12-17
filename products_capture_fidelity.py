"""Product-to-landing capture fidelity: public interactive scenes replay authentic product captures.

A public page (a landing or product route) may mount an interactive scene of the product's canvas
only when that scene is a capture of the real product, not a marketing mock drawn to look like it.
A `product-capture-manifest/1` joins each public scene to the product capture it replays:

- `product_id`: one of the tenant's living products (`products_tenant_context`).
- `edition`: the `commit` of the product edition the captures claim to show.
- `captures`: each `capture_id` names the product `commit` it was captured from, the SHA-256 digest
  of its `product-scene/1` bytes (`scene_sha256`) and the `animations` recorded in the product run.
  An animation descriptor names its `animation_id`, the `from_view` and `to_view` it moves between,
  its `duration_ms`, `easing`, the digest of its recorded frames (`frames_sha256`) and the node ids
  it `moved`, `entered` and `exited`.
- `scenes`: each public `scene_id` names the `route` that mounts it, the `capture_id` it replays,
  the digest of its own `product-scene/1` bytes, the captured `animations` it plays and any node
  ids of the capture it deliberately leaves out (`elided`).

A `product-scene/1` document is the structure of one canvas view: its `view` name, the `frame` it
was laid out in, its `nodes` (`id`, `kind`, optional `maturity`, `apex` and a measured `box` as
`[x, y, width, height]` in frame pixels) and its `edges` as node-id pairs. Node maturity is one of
`established`, `integrated`, `predicted` and `revised`. Nodes of kind `goal` are the canvas goals;
the one marked `apex` is the apex goal.

The manifest's own claims are not proof. Every capture's digest is looked up in the receiving
host's evidence oracle, which returns its independent `product-capture-observation/1`: how it
observed the capture (`method`; only a `product-run` of the product counts), the product `commit`
it saw running, the `view`, the structure digest it computed (`structure_sha256`) and the frame
digests of the animations it saw play. The host also states which product commit it serves.

Qualification fails when a public scene has no verified product capture behind it, when its
structure (nodes, kinds, maturity, apex marks, edges) or layout diverges from its capture, when it
plays an animation the product run did not record, when a capture is stale against the served
edition or synthetic, and when a goal sits at the centre of the canvas instead of out on its outer
frontier, beyond the work it pulls. Nothing here fetches, opens a store or starts a process.
"""

import json
import math
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from hashlib import sha256

from products_page_reading import Smell, ordered
from products_tenant_context import TenantContext, TenantContextError

__all__ = (
    "OBJECTIVE_KIND",
    "MANIFEST_FORMAT",
    "MATURITY",
    "OBSERVATION_FORMAT",
    "PRODUCT_RUN",
    "SCENE_FORMAT",
    "AnimationDescriptor",
    "CaptureManifestError",
    "CaptureOracle",
    "ProductCapture",
    "ProductCaptureManifest",
    "PublicScene",
    "Scene",
    "SceneNode",
    "capture_fidelity_smells",
    "horizon_radius",
    "read_manifest",
    "read_scene",
    "replay_smells",
    "structure_digest",
    "verified_captures",
)
MANIFEST_FORMAT = "product-capture-manifest/1"
SCENE_FORMAT = "product-scene/1"
OBSERVATION_FORMAT = "product-capture-observation/1"
# The only way of observing a capture that counts as provenance: a run of the real product.
PRODUCT_RUN = "product-run"
OBJECTIVE_KIND = "goal"
MATURITY = ("established", "integrated", "predicted", "revised")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_COMMIT = re.compile(r"^[0-9a-f]{7,64}$")

Box = tuple[float, float, float, float]
CaptureOracle = Callable[[str], Mapping | None]
SceneReader = Callable[[str], bytes | None]


class CaptureManifestError(ValueError):
    """A manifest or scene document that cannot be read as its format; `reason` names why."""

    def __init__(self, reason: str, subject: str):
        self.reason = reason
        self.subject = subject
        super().__init__(f"{reason}: {subject}")


@dataclass(frozen=True, slots=True)
class AnimationDescriptor:
    """One animation recorded in a product run, by the views it joins and the nodes it touches."""

    animation_id: str
    from_view: str
    to_view: str
    duration_ms: float
    easing: str
    frames_sha256: str
    moved: tuple[str, ...] = ()
    entered: tuple[str, ...] = ()
    exited: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ProductCapture:
    capture_id: str
    commit: str
    scene_sha256: str
    animations: tuple[AnimationDescriptor, ...] = ()

    def animation(self, animation_id: str) -> AnimationDescriptor | None:
        return next((a for a in self.animations if a.animation_id == animation_id), None)


@dataclass(frozen=True, slots=True)
class PublicScene:
    scene_id: str
    route: str
    capture_id: str | None
    scene_sha256: str
    animations: tuple[str, ...] = ()
    elided: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ProductCaptureManifest:
    """The typed join of public scenes to the product captures they replay."""

    product_id: str
    edition_commit: str
    captures: tuple[ProductCapture, ...]
    scenes: tuple[PublicScene, ...]

    def capture(self, capture_id: str | None) -> ProductCapture | None:
        return next((c for c in self.captures if c.capture_id == capture_id), None)

    @property
    def animations(self) -> tuple[AnimationDescriptor, ...]:
        return tuple(a for c in self.captures for a in c.animations)


@dataclass(frozen=True, slots=True)
class SceneNode:
    node_id: str
    kind: str
    box: Box
    maturity: str | None = None
    apex: bool = False

    @property
    def centre(self) -> tuple[float, float]:
        x, y, w, h = self.box
        return x + w / 2, y + h / 2


@dataclass(frozen=True, slots=True)
class Scene:
    """The structure and measured layout of one canvas view."""

    view: str
    width: int
    height: int
    nodes: tuple[SceneNode, ...]
    edges: frozenset[tuple[str, str]]

    def node(self, node_id: str) -> SceneNode | None:
        return next((n for n in self.nodes if n.node_id == node_id), None)

    @property
    def goals(self) -> tuple[SceneNode, ...]:
        return tuple(n for n in self.nodes if n.kind == OBJECTIVE_KIND)


def _fail(subject: str, problem: str) -> CaptureManifestError:
    return CaptureManifestError("invalid-document", f"{subject}: {problem}")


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


def _text(content: Mapping, key: str, subject: str) -> str:
    value = content.get(key)
    if not isinstance(value, str) or not value.strip():
        raise _fail(subject, f"{key} must be non-empty text")
    return value


def _pattern(content: Mapping, key: str, pattern: re.Pattern[str], subject: str) -> str:
    value = content.get(key)
    if not isinstance(value, str) or not pattern.match(value):
        raise _fail(subject, f"{key} must be a lowercase hex {'digest' if pattern is _SHA256 else 'commit'}")
    return value


def _ids(content: Mapping, key: str, subject: str) -> tuple[str, ...]:
    value = content.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise _fail(subject, f"{key} must be a list of ids")
    if len(set(value)) != len(value):
        raise CaptureManifestError("duplicate-id", f"{subject}: {key} repeats an id")
    return tuple(value)


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _rows(content: Mapping, key: str, subject: str) -> list[Mapping]:
    rows = content.get(key)
    if not isinstance(rows, list) or not all(isinstance(r, Mapping) for r in rows):
        raise _fail(subject, f"{key} must be a list of objects")
    return rows


def _unique(items: Iterable, key: Callable, subject: str) -> None:
    seen: set[str] = set()
    for item in items:
        if key(item) in seen:
            raise CaptureManifestError("duplicate-id", f"{subject}: {key(item)} is stated twice")
        seen.add(key(item))


def _animation(row: Mapping, subject: str) -> AnimationDescriptor:
    animation_id = _text(row, "animation_id", subject)
    subject = f"{subject} animation {animation_id}"
    duration = row.get("duration_ms")
    if not _number(duration) or duration <= 0:
        raise _fail(subject, "duration_ms must be a positive number")
    return AnimationDescriptor(
        animation_id=animation_id, from_view=_text(row, "from_view", subject), to_view=_text(row, "to_view", subject),
        duration_ms=float(duration), easing=_text(row, "easing", subject),
        frames_sha256=_pattern(row, "frames_sha256", _SHA256, subject),
        moved=_ids(row, "moved", subject), entered=_ids(row, "entered", subject), exited=_ids(row, "exited", subject),
    )


def _capture(row: Mapping) -> ProductCapture:
    capture_id = _text(row, "capture_id", "capture")
    subject = f"capture {capture_id}"
    animations = tuple(_animation(a, subject) for a in _rows(row, "animations", subject))
    _unique(animations, lambda a: a.animation_id, subject)
    return ProductCapture(
        capture_id=capture_id, commit=_pattern(row, "commit", _COMMIT, subject),
        scene_sha256=_pattern(row, "scene_sha256", _SHA256, subject), animations=animations,
    )


def _public_scene(row: Mapping) -> PublicScene:
    scene_id = _text(row, "scene_id", "scene")
    subject = f"scene {scene_id}"
    capture_id = row.get("capture_id")
    if capture_id is not None and (not isinstance(capture_id, str) or not capture_id.strip()):
        raise _fail(subject, "capture_id is a capture id or null")
    return PublicScene(
        scene_id=scene_id, route=_text(row, "route", subject), capture_id=capture_id,
        scene_sha256=_pattern(row, "scene_sha256", _SHA256, subject),
        animations=_ids(row, "animations", subject), elided=_ids(row, "elided", subject),
    )


def read_manifest(data: bytes) -> ProductCaptureManifest:
    """Read the exact bytes of a `product-capture-manifest/1`; raises `CaptureManifestError`."""
    content = _json(data, MANIFEST_FORMAT, "manifest")
    edition = content.get("edition")
    if not isinstance(edition, Mapping):
        raise _fail("manifest", "edition must name the product commit")
    captures = tuple(_capture(r) for r in _rows(content, "captures", "manifest"))
    scenes = tuple(_public_scene(r) for r in _rows(content, "scenes", "manifest"))
    _unique(captures, lambda c: c.capture_id, "manifest captures")
    _unique((a for c in captures for a in c.animations), lambda a: a.animation_id, "manifest animations")
    _unique(scenes, lambda s: s.scene_id, "manifest scenes")
    return ProductCaptureManifest(
        product_id=_text(content, "product_id", "manifest"),
        edition_commit=_pattern(edition, "commit", _COMMIT, "manifest edition"),
        captures=captures, scenes=scenes,
    )


def _node(row: Mapping, subject: str) -> SceneNode:
    node_id = _text(row, "id", subject)
    box = row.get("box")
    if not isinstance(box, list) or len(box) != 4 or not all(_number(v) for v in box) or min(box[2:]) <= 0:
        raise _fail(f"{subject} node {node_id}", "box is [x, y, width, height] with a positive size")
    maturity = row.get("maturity")
    if maturity is not None and maturity not in MATURITY:
        raise _fail(f"{subject} node {node_id}", f"maturity is one of {', '.join(MATURITY)}")
    apex = row.get("apex", False)
    if not isinstance(apex, bool):
        raise _fail(f"{subject} node {node_id}", "apex is true or false")
    return SceneNode(node_id, _text(row, "kind", subject), tuple(float(v) for v in box), maturity, apex)


def _edges(content: Mapping, ids: set[str], subject: str) -> frozenset[tuple[str, str]]:
    rows = content.get("edges", [])
    if not isinstance(rows, list):
        raise _fail(subject, "edges must be a list of node-id pairs")
    found = set()
    for edge in rows:
        if not isinstance(edge, list) or len(edge) != 2 or not all(isinstance(e, str) and e in ids for e in edge):
            raise _fail(subject, "each edge is a pair of node ids in the scene")
        found.add(tuple(sorted(edge)))
    return frozenset(found)


def read_scene(data: bytes, subject: str = "scene") -> Scene:
    """Read the exact bytes of a `product-scene/1`; raises `CaptureManifestError`."""
    content = _json(data, SCENE_FORMAT, subject)
    frame = content.get("frame")
    if not isinstance(frame, Mapping) or not all(type(frame.get(k)) is int and frame[k] > 0 for k in ("width", "height")):
        raise _fail(subject, "frame width and height are positive whole pixels")
    nodes = tuple(_node(r, subject) for r in _rows(content, "nodes", subject))
    _unique(nodes, lambda n: n.node_id, subject)
    if sum(n.apex for n in nodes) > 1:
        raise _fail(subject, "at most one node is the apex goal")
    if any(n.apex and n.kind != OBJECTIVE_KIND for n in nodes):
        raise _fail(subject, f"only a {OBJECTIVE_KIND} node can be the apex goal")
    edges = _edges(content, {n.node_id for n in nodes}, subject)
    return Scene(_text(content, "view", subject), frame["width"], frame["height"], nodes, edges)


def _structure(scene: Scene, keep: Callable[[str], bool] = lambda _: True) -> dict:
    return {
        "view": scene.view,
        "nodes": sorted([n.node_id, n.kind, n.maturity, n.apex] for n in scene.nodes if keep(n.node_id)),
        "edges": sorted(list(e) for e in scene.edges if keep(e[0]) and keep(e[1])),
    }


def structure_digest(scene: Scene) -> str:
    """SHA-256 of the scene's canonical structure: view, node ids, kinds, maturity, apex and edges.

    Layout is left out, so the oracle and the gate agree on structure whatever the frame size.
    """
    canonical = json.dumps(_structure(scene), sort_keys=True, separators=(",", ":"))
    return sha256(canonical.encode("utf-8")).hexdigest()


def horizon_radius(scene: Scene, node: SceneNode) -> float:
    """How far out a node's centre sits: 0 at the frame centre, 1 on its nearest edge.

    The frame is normalised to [-1, 1] on both axes and the radius is the larger of the two
    offsets, so a frame-filling rectangle of nodes has its outermost ring at radius 1.
    """
    cx, cy = node.centre
    return max(abs(2 * cx / scene.width - 1), abs(2 * cy / scene.height - 1))


def _same_commit(a: str, b: str) -> bool:
    short, long = sorted((a.lower(), b.lower()), key=len)
    return len(short) >= 7 and long.startswith(short)


@dataclass(frozen=True, slots=True)
class _Limits:
    centre_radius: float
    frontier: float
    layout_tolerance: float


def _goal_smells(scene: Scene, where: str, route: str, limits: _Limits) -> list[Smell]:
    """Goals sit out on the outer frontier, beyond the work they pull outward."""
    smells = []
    work = [horizon_radius(scene, n) for n in scene.nodes if n.kind != OBJECTIVE_KIND]
    for goal in scene.goals:
        name = f"{where}: {'apex goal' if goal.apex else 'goal'} {goal.node_id!r}"
        x, y, w, h = goal.box
        radius = horizon_radius(scene, goal)
        if x >= scene.width or y >= scene.height or x + w <= 0 or y + h <= 0:
            smells.append(Smell("objective-offscreen", route, f"{name} lies outside the {scene.width}x{scene.height} frame"))
        elif radius < limits.centre_radius:
            smells.append(Smell("objective-center-pinned", route, f"{name} is pinned at the centre (radius {radius:.2f}); goals live on the outer frontier"))
        elif radius < limits.frontier:
            smells.append(Smell("objective-not-on-frontier", route, f"{name} sits at radius {radius:.2f}, inside the {limits.frontier:.2f} outer frontier"))
        elif work and max(work) > radius:
            smells.append(Smell("objective-inside-work", route, f"{name} at radius {radius:.2f} sits inside work at {max(work):.2f}; it pulls work outward"))
    return smells


def _read_bytes(read: SceneReader, digest: str, label: str, route: str, prefix: str) -> tuple[Scene | None, list[Smell]]:
    try:
        data = read(digest)
    except (LookupError, OSError, ValueError) as exc:
        return None, [Smell(f"{prefix}-missing", route, f"{label}: the custody reader failed: {type(exc).__name__}")]
    if data is None:
        return None, [Smell(f"{prefix}-missing", route, f"{label}: no bytes for {digest[:12]}")]
    if not isinstance(data, bytes) or sha256(data).hexdigest() != digest:
        return None, [Smell(f"{prefix}-changed", route, f"{label}: the bytes do not match {digest[:12]}")]
    try:
        return read_scene(data, label), []
    except CaptureManifestError as exc:
        return None, [Smell(f"{prefix}-malformed", route, str(exc))]


def _observation(oracle: CaptureOracle, digest: str, label: str, route: str) -> tuple[Mapping | None, list[Smell]]:
    try:
        observed = oracle(digest)
    except (LookupError, OSError, ValueError) as exc:
        return None, [Smell("oracle-unavailable", route, f"{label}: the evidence oracle failed: {type(exc).__name__}")]
    if observed is None or not isinstance(observed, Mapping) or observed.get("format") != OBSERVATION_FORMAT:
        return None, [Smell("capture-unattested", route, f"{label}: the oracle holds no {OBSERVATION_FORMAT} of {digest[:12]}")]
    if observed.get("capture_sha256") != digest:
        return None, [Smell("capture-unattested", route, f"{label}: the oracle observed other bytes")]
    if observed.get("method") != PRODUCT_RUN:
        return None, [Smell("synthetic-capture", route, f"{label}: observed as {observed.get('method')!r}, not a {PRODUCT_RUN}")]
    return observed, []


def _oracle_smells(
    capture: ProductCapture, scene: Scene, observed: Mapping, label: str, route: str,
    served_commit: str | None = None,
) -> list[Smell]:
    smells = []
    commit = observed.get("commit")
    if not isinstance(commit, str) or not _same_commit(commit, capture.commit):
        smells.append(Smell("oracle-disagrees", route, f"{label}: the oracle saw commit {commit!r}, the manifest claims {capture.commit}"))
    elif served_commit is not None and _same_commit(capture.commit, served_commit) and not _same_commit(commit, served_commit):
        smells.append(Smell("oracle-disagrees", route, f"{label}: the oracle saw commit {commit!r}, the product serves {served_commit}"))
    if observed.get("view") != scene.view:
        smells.append(Smell("oracle-disagrees", route, f"{label}: the oracle saw view {observed.get('view')!r}, the capture is {scene.view!r}"))
    if observed.get("structure_sha256") != structure_digest(scene):
        smells.append(Smell("oracle-disagrees", route, f"{label}: the oracle saw a different scene structure"))
    raw_frames = observed.get("animation_frames", [])
    if isinstance(raw_frames, list) and all(isinstance(f, str) for f in raw_frames):
        frames = set(raw_frames)
    else:
        if raw_frames:
            smells.append(Smell("oracle-disagrees", route, f"{label}: the oracle reported malformed animation_frames"))
        frames = set()
    for animation in capture.animations:
        if animation.frames_sha256 not in frames:
            smells.append(Smell("animation-unattested", route, f"{label}: the oracle never saw animation {animation.animation_id!r} play"))
    return smells


def _animation_smells(capture: ProductCapture, scene: Scene, label: str, route: str) -> list[Smell]:
    smells = []
    ids = {n.node_id for n in scene.nodes}
    for animation in capture.animations:
        if animation.from_view != scene.view:
            smells.append(Smell("animation-off-view", route, f"{label}: animation {animation.animation_id!r} starts from {animation.from_view!r}, not the captured {scene.view!r}"))
        strays = sorted(set(animation.moved + animation.exited) - ids)
        if strays:
            smells.append(Smell("animation-off-scene", route, f"{label}: animation {animation.animation_id!r} moves nodes {strays} the capture does not hold"))
    return smells


def _capture_smells(
    capture: ProductCapture, manifest: ProductCaptureManifest, read: SceneReader, oracle: CaptureOracle,
    limits: _Limits, served_commit: str | None = None,
) -> tuple[Scene | None, list[Smell]]:
    route, label = f"capture:{capture.capture_id}", f"capture {capture.capture_id}"
    smells = []
    if not _same_commit(capture.commit, manifest.edition_commit):
        smells.append(Smell("stale-capture", route, f"{label}: captured from {capture.commit}, not the edition {manifest.edition_commit}"))
    elif (
        served_commit is not None
        and _same_commit(manifest.edition_commit, served_commit)
        and not _same_commit(capture.commit, served_commit)
    ):
        smells.append(Smell("stale-capture", route, f"{label}: captured from {capture.commit}, not the served {served_commit}"))
    scene, found = _read_bytes(read, capture.scene_sha256, label, route, "capture")
    smells += found
    observed, attested = _observation(oracle, capture.scene_sha256, label, route)
    smells += attested
    if scene is not None:
        if observed is not None:
            smells += _oracle_smells(capture, scene, observed, label, route, served_commit=served_commit)
        smells += _animation_smells(capture, scene, label, route)
        smells += _goal_smells(scene, label, route, limits)
    return scene, smells


def _facets(node: SceneNode | None) -> tuple[str, str | None, bool] | None:
    return None if node is None else (node.kind, node.maturity, node.apex)


def _structure_smells(public: Scene, captured: Scene, elided: set[str], label: str, route: str) -> list[Smell]:
    """The public scene shows the captured structure, less only the nodes it declares elided."""
    smells = []
    if public.view != captured.view:
        smells.append(Smell("scene-diverges", route, f"{label}: shows view {public.view!r}, its capture is {captured.view!r}"))
    captured_ids = {n.node_id for n in captured.nodes}
    public_ids = {n.node_id for n in public.nodes}
    if elided - captured_ids:
        smells.append(Smell("scene-diverges", route, f"{label}: elides {sorted(elided - captured_ids)}, which the capture does not hold"))
    if public_ids - captured_ids:
        smells.append(Smell("scene-diverges", route, f"{label}: invents nodes {sorted(public_ids - captured_ids)} the product never drew"))
    if public_ids & elided:
        smells.append(Smell("scene-diverges", route, f"{label}: draws {sorted(public_ids & elided)} it declares elided"))
    dropped = captured_ids - public_ids - elided
    if dropped:
        smells.append(Smell("scene-diverges", route, f"{label}: drops nodes {sorted(dropped)} without declaring them elided"))
    keep = public_ids & captured_ids
    restyled = sorted(
        n.node_id for n in public.nodes if n.node_id in keep
        and (n.kind, n.maturity, n.apex) != _facets(captured.node(n.node_id))
    )
    if restyled:
        smells.append(Smell("scene-diverges", route, f"{label}: restyles the kind, maturity or apex of {restyled}"))
    if _structure(public, keep.__contains__)["edges"] != _structure(captured, keep.__contains__)["edges"]:
        smells.append(Smell("scene-diverges", route, f"{label}: draws edges that differ from its capture"))
    return smells


def _layout_smells(public: Scene, captured: Scene, label: str, route: str, tolerance: float) -> list[Smell]:
    moved = []
    for node in public.nodes:
        source = captured.node(node.node_id)
        if source is None:
            continue
        (px, py), (cx, cy) = node.centre, source.centre
        drift = max(abs(px / public.width - cx / captured.width), abs(py / public.height - cy / captured.height))
        if drift > tolerance:
            moved.append(node.node_id)
    if not moved:
        return []
    return [Smell("layout-diverges", route, f"{label}: moves {sorted(moved)} more than {tolerance:.0%} of the frame from where the product placed them")]


def replay_smells(
    drawn: Scene, captured: Scene, *, label: str, route: str, elided: Iterable[str] = (), layout_tolerance: float = 0.05,
) -> tuple[Smell, ...]:
    """Every way a drawn scene departs from the capture it replays: its structure, then its layout.

    The drawn scene shows the captured view and its nodes (kind, maturity, apex) and edges, less
    only the `elided` nodes, each within `layout_tolerance` of the frame of where the capture
    placed it. Smells are `scene-diverges` and `layout-diverges`.
    """
    if not 0 <= layout_tolerance < 1:
        raise ValueError("layout_tolerance is a share of the frame in [0, 1)")
    return ordered(
        _structure_smells(drawn, captured, set(elided), label, route)
        + _layout_smells(drawn, captured, label, route, layout_tolerance)
    )


def _scene_smells(scene: PublicScene, manifest: ProductCaptureManifest, captured: Mapping[str, tuple[Scene | None, bool]], read: SceneReader, limits: _Limits) -> list[Smell]:
    route, label = scene.route, f"scene {scene.scene_id}"
    capture = manifest.capture(scene.capture_id)
    if capture is None:
        return [Smell("scene-unprovenanced", route, f"{label}: replays no product capture in the manifest")]
    source, verified = captured[capture.capture_id]
    smells = []
    if not verified:
        smells.append(Smell("scene-unprovenanced", route, f"{label}: its capture {capture.capture_id!r} is not verified product provenance"))
    for animation_id in scene.animations:
        if capture.animation(animation_id) is None:
            smells.append(Smell("animation-unprovenanced", route, f"{label}: plays {animation_id!r}, which its product capture did not record"))
    public, found = _read_bytes(read, scene.scene_sha256, label, route, "scene")
    smells += found
    if public is None or source is None:
        return smells
    smells += _structure_smells(public, source, set(scene.elided), label, route)
    smells += _layout_smells(public, source, label, route, limits.layout_tolerance)
    apex = [g.node_id for g in source.goals if g.apex and g.node_id in scene.elided]
    if apex:
        smells.append(Smell("objective-elided", route, f"{label}: hides the apex goal {apex[0]!r} its product capture shows"))
    return smells + _goal_smells(public, label, route, limits)


def _limits(centre_radius: float, frontier: float, layout_tolerance: float) -> _Limits:
    if not 0 < centre_radius <= frontier <= 1:
        raise ValueError("radii satisfy 0 < centre_radius <= horizon_radius <= 1")
    if not 0 <= layout_tolerance < 1:
        raise ValueError("layout_tolerance is a share of the frame in [0, 1)")
    return _Limits(centre_radius, frontier, layout_tolerance)


def capture_fidelity_smells(
    manifest: bytes, read_scene_bytes: SceneReader, oracle: CaptureOracle, *, context: TenantContext,
    served_commit: str | None, centre_radius: float = 0.25, frontier: float = 0.6,
    layout_tolerance: float = 0.05,
) -> tuple[Smell, ...]:
    """Every reason the public scenes of `manifest` are not authentic product captures.

    `manifest` is the exact bytes of a `product-capture-manifest/1`. `read_scene_bytes` is the
    custody reader: given a scene digest it returns those exact `product-scene/1` bytes, or None.
    `oracle` is the host's evidence-oracle port: given a capture's scene digest it returns the
    independent `product-capture-observation/1`, or None. `served_commit` is the product commit the
    host independently reads as served; None fails closed. A goal closer to the frame centre than
    `centre_radius` is centre-pinned, one inside `frontier` is off the outer frontier (radii as
    `horizon_radius` measures them); a node moved more than `layout_tolerance` of the frame from
    its captured place diverges. Returns an empty tuple only when every public scene qualifies.
    """
    limits = _limits(centre_radius, frontier, layout_tolerance)
    try:
        parsed = read_manifest(manifest)
    except CaptureManifestError as exc:
        return (Smell("manifest-malformed", "manifest", str(exc)),)
    smells = _edition_smells(parsed, context, served_commit)
    captured: dict[str, tuple[Scene | None, bool]] = {}
    for capture in parsed.captures:
        scene, found = _capture_smells(capture, parsed, read_scene_bytes, oracle, limits, served_commit=served_commit)
        captured[capture.capture_id] = (scene, not any(s.code in _PROVENANCE for s in found))
        smells += found
    for scene in parsed.scenes:
        smells += _scene_smells(scene, parsed, captured, read_scene_bytes, limits)
    return ordered(smells)


# Capture smells that mean a capture is not verified provenance for the scenes that replay it.
_PROVENANCE = frozenset({
    "stale-capture", "capture-missing", "capture-changed", "capture-malformed", "capture-unattested",
    "synthetic-capture", "oracle-unavailable", "oracle-disagrees", "animation-unattested",
})


def _edition_smells(manifest: ProductCaptureManifest, context: TenantContext, served_commit: str | None) -> list[Smell]:
    smells = []
    try:
        context.product(manifest.product_id)
    except TenantContextError:
        smells.append(Smell("product-not-living", "manifest", f"{manifest.product_id!r} is not one of the tenant's living products"))
    if served_commit is None:
        smells.append(Smell("served-edition-unknown", "manifest", "the host did not state which product commit it serves"))
    elif not _same_commit(manifest.edition_commit, served_commit):
        smells.append(Smell("stale-manifest", "manifest", f"captures show edition {manifest.edition_commit}; the product serves {served_commit}"))
    return smells


def verified_captures(manifest: ProductCaptureManifest, read_scene_bytes: SceneReader) -> dict[str, Scene]:
    """The captures whose exact bytes are in custody and read as scenes, by capture id.

    Metric and tour readers measure these; provenance itself is judged by
    `capture_fidelity_smells`.
    """
    found = {}
    for capture in manifest.captures:
        scene, smells = _read_bytes(read_scene_bytes, capture.scene_sha256, capture.capture_id, "", "capture")
        if scene is not None and not smells:
            found[capture.capture_id] = scene
    return found
