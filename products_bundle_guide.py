"""The Guided Tour over a captured canvas: binary steps, backed stops and a tour that yields.

A capture export carries its Guided Tour as a `guide.json` beside the `ProductCaptureBundle/v1`
(`products_capture_bundle`). The guide's `format` is `<producer>-guide/1`. It `names` the
`product` and its `maker` and holds the tour `chrome` (`dismiss` and `keyboard`, which let the
visitor explore freely, `reopen`, which brings the tour back, and `back`, one step up), the
`intent` bar (`placeholder`, `submit_label`, `quick_prompts`) and one or more trees. A tree is a
mapping with a `root`, its `nodes` (a question `q` and its `options`, each a `label` going on to
the `next` node or leaf) and its `leaves`: the stops, each with the canvas `view` it shows, the
`overlays` it turns on and its `exits`.

`guide_smells` qualifies a guide against the tenant context and the bundle it steers. The product
it names is one of the tenant's living products, named as the world names it. In every tree each
node offers exactly two options and each stop is reached by exactly one path of at most
`max_choices` choices, with no cycle, dangling option or orphan. Each stop's view and overlays are
backed by what the bundle holds, and each stop leads back into the tour (`back-one-step` or
`restart-guide`). The chrome lets the visitor leave the tour and come back to it.

`guide_session_smells` replays `tour-session/1` browser recordings of one tree through
`products_guided_tour.replay_session_smells`. The tour starts at its root and takes options of its
tree. Within `yield_ms` of direct canvas input it pauses; while paused it neither chooses nor
animates; it resumes at the node or stop it paused on, so a tour that restarts at its root after
the visitor leaves it loses its position. Its overlay stays off the primary landmarks. Each
recording pins the guide by the digest its export pins (`text_digest`) and is attested by a
browser observation. Nothing here reads files, fetches, opens a store or starts a process.
"""

import json
import re
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from products_capture_bundle import CaptureBundle, text_digest
from products_delivery_wins import APPROACHING, DELIVERED, DeliveryProof, PulseQualification, qualify_pulses
from products_guided_tour import PRIMARY_LANDMARKS, GuidedTour, SessionOracle, TourChoice, TourNode, replay_session_smells
from products_page_reading import Smell, ordered
from products_tenant_context import TenantContext

__all__ = (
    "CHROME_EXITS",
    "OVERLAY_BACKING",
    "RETURN_EXITS",
    "VIEW_BACKING",
    "Guide",
    "GuideError",
    "GuideLeaf",
    "GuideQualification",
    "GuideTree",
    "SessionOracle",
    "guide_session_smells",
    "guide_smells",
    "guide_tour",
    "qualify_guide",
    "read_guide",
)
_FORMAT = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*-guide/1$")
# The chrome lines that let a visitor leave the tour and come back to it.
CHROME_EXITS = ("dismiss", "keyboard", "reopen", "back")
# The exits that lead from a stop back into the tour.
RETURN_EXITS = frozenset({"back-one-step", "restart-guide"})
_PULSE_VIEWS = {"wins": DELIVERED | APPROACHING}
_PULSE_OVERLAYS = {"wins": DELIVERED, "anticipation": APPROACHING}


def _pulses(pulses: tuple[PulseQualification, ...], kinds: frozenset[str]) -> bool:
    return any(pulse.kind in kinds and pulse.backs_guide for pulse in pulses)


def _pulse_backing(kinds: frozenset[str]) -> Callable[[CaptureBundle], bool]:
    return lambda bundle: _pulses(qualify_pulses(bundle), kinds)


def _holds(bundle: CaptureBundle, section: str, key: str | None = None) -> bool:
    value = bundle.content.get(section)
    if key is not None:
        value = value.get(key) if isinstance(value, Mapping) else None
    return bool(value)


# What the bundle must hold for a stop to show each canvas view. A stop whose view is not here and
# turns on no overlay is a card (a call to action, say) and replays nothing.
VIEW_BACKING: Mapping[str, Callable[[CaptureBundle], bool]] = {
    "info": lambda b: bool(b.of_kind("info", "record")),
    "task": lambda b: bool(b.of_kind("task", "task")),
    "change": lambda b: _holds(b, "change", "modules"),
    "hotspots": lambda b: _holds(b, "hotspots") and bool(b.heatmaps),
    **{name: _pulse_backing(kinds) for name, kinds in _PULSE_VIEWS.items()},
}
# What the bundle must hold for each overlay a stop turns on; `heat:<key>` needs that heatmap.
OVERLAY_BACKING: Mapping[str, Callable[[CaptureBundle], bool]] = {
    "frontier": lambda b: bool(b.goals),
    "zones": lambda b: bool(b.zones),
    "overlap": lambda b: bool(b.of_kind("task", "shared")),
    "path": lambda b: any(p.kind == "path" for p in b.paths),
    **{name: _pulse_backing(kinds) for name, kinds in _PULSE_OVERLAYS.items()},
}


class GuideError(ValueError):
    """A guide that cannot be read; `subject` names the part."""

    def __init__(self, subject: str, problem: str):
        self.subject = subject
        super().__init__(f"{subject}: {problem}")


@dataclass(frozen=True, slots=True)
class GuideLeaf:
    leaf_id: str
    view: str
    overlays: tuple[str, ...]
    exits: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class GuideTree:
    """One tour: its questions, each question's options as (label, next) and its stops."""

    name: str
    root: str
    questions: Mapping[str, str]
    options: Mapping[str, tuple[tuple[str, str], ...]]
    leaves: Mapping[str, GuideLeaf]


@dataclass(frozen=True, slots=True)
class Guide:
    format: str
    product: str
    maker: str
    chrome: Mapping
    intent: Mapping
    trees: Mapping[str, GuideTree]
    digest: str


@dataclass(frozen=True, slots=True)
class GuideQualification:
    smells: tuple[Smell, ...]
    pulses: tuple[PulseQualification, ...]


def _object(value: object, subject: str) -> Mapping:
    if not isinstance(value, Mapping):
        raise GuideError(subject, "must be an object")
    return value


def _text(content: Mapping, key: str, subject: str) -> str:
    value = content.get(key)
    if not isinstance(value, str) or not value.strip():
        raise GuideError(subject, f"{key} must be non-empty text")
    return value


def _texts(content: Mapping, key: str, subject: str) -> tuple[str, ...]:
    value = content.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise GuideError(subject, f"{key} must be a list of text")
    return tuple(value)


def _tree(name: str, content: Mapping) -> GuideTree:
    subject = f"tree {name}"
    nodes, leaves = _object(content.get("nodes"), f"{subject} nodes"), _object(content.get("leaves"), f"{subject} leaves")
    questions, options = {}, {}
    for node_id, node in nodes.items():
        node = _object(node, f"{subject} node {node_id}")
        rows = node.get("options")
        if not isinstance(rows, list):
            raise GuideError(f"{subject} node {node_id}", "options must be a list")
        questions[node_id] = _text(node, "q", f"{subject} node {node_id}")
        options[node_id] = tuple(
            (_text(_object(o, f"{subject} node {node_id}"), "label", node_id), _text(o, "next", node_id)) for o in rows
        )
    found = {}
    for leaf_id, leaf in leaves.items():
        leaf = _object(leaf, f"{subject} leaf {leaf_id}")
        where = f"{subject} leaf {leaf_id}"
        found[leaf_id] = GuideLeaf(leaf_id, _text(leaf, "view", where), _texts(leaf, "overlays", where), _texts(leaf, "exits", where))
    root = _text(content, "root", subject)
    if root not in nodes:
        raise GuideError(subject, f"the root {root!r} is not a question")
    if set(nodes) & set(leaves):
        raise GuideError(subject, f"{sorted(set(nodes) & set(leaves))} are both questions and stops")
    return GuideTree(name, root, questions, options, found)


def read_guide(data: bytes) -> Guide:
    """Read the exact bytes of a `<producer>-guide/1`; raises `GuideError`."""
    try:
        digest, content = text_digest(data), json.loads(data.decode("utf-8"))
    except (AttributeError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GuideError("guide", "not JSON text") from exc
    if not isinstance(content, Mapping) or not _FORMAT.match(str(content.get("format", ""))):
        raise GuideError("guide", "format must be <producer>-guide/1")
    names = _object(content.get("names"), "guide names")
    trees = {
        str(key): _tree(str(key), value) for key, value in content.items()
        if isinstance(value, Mapping) and {"root", "nodes", "leaves"} <= value.keys()
    }
    if not trees:
        raise GuideError("guide", "holds no tour tree of a root, nodes and leaves")
    return Guide(
        content["format"], _text(names, "product", "guide names"), _text(names, "maker", "guide names"),
        _object(content.get("chrome"), "guide chrome"), _object(content.get("intent"), "guide intent"), trees, digest,
    )


def _cycle(tree: GuideTree) -> str | None:
    """A question that can be reached again from itself, if any."""
    state: dict[str, int] = {}

    def visit(node_id: str) -> str | None:
        state[node_id] = 1
        for _, target in tree.options[node_id]:
            if state.get(target) == 1:
                return target
            if target in tree.options and target not in state and (found := visit(target)):
                return found
        state[node_id] = 2
        return None

    return next((found for n in tree.options if n not in state and (found := visit(n))), None)


def _depths(tree: GuideTree) -> dict[str, int]:
    """The fewest choices from the root to every question and stop it reaches."""
    depth, queue = {tree.root: 0}, deque([tree.root])
    while queue:
        node_id = queue.popleft()
        for _, target in tree.options[node_id]:
            if target not in depth:
                depth[target] = depth[node_id] + 1
                if target in tree.options:
                    queue.append(target)
    return depth


def _shape_smells(tree: GuideTree, max_choices: int, route: str) -> list[Smell]:
    smells, parents = [], {}
    for node_id, options in tree.options.items():
        if len(options) != 2:
            smells.append(Smell("choice-not-binary", route, f"question {node_id!r} offers {len(options)} option(s), not two"))
        for label, target in options:
            parents.setdefault(target, []).append(node_id)
            if target not in tree.options and target not in tree.leaves:
                smells.append(Smell("tour-dangling", route, f"question {node_id!r} option {label!r} goes on to {target!r}, which is neither question nor stop"))
    for target, sources in sorted(parents.items()):
        if len(sources) > 1:
            smells.append(Smell("tour-back-ambiguous", route, f"{target!r} is reached from {sorted(sources)}; back one step has no single parent"))
    looped = _cycle(tree)
    if looped is not None:
        smells.append(Smell("tour-cycle", route, f"question {looped!r} leads back to itself"))
    depth = _depths(tree)
    for unreached in sorted((set(tree.options) | set(tree.leaves)) - set(depth)):
        smells.append(Smell("tour-orphan", route, f"{unreached!r} cannot be reached from the root"))
    for leaf_id in sorted(set(tree.leaves) & set(depth)):
        if depth[leaf_id] > max_choices:
            smells.append(Smell("target-too-deep", route, f"stop {leaf_id!r} takes {depth[leaf_id]} choices; at most {max_choices}"))
    return smells


def _leaf_smells(
    leaf: GuideLeaf, bundle: CaptureBundle | None, pulse_views: Mapping[str, bool],
    pulse_overlays: Mapping[str, bool], route: str,
) -> list[Smell]:
    """A stop leads back into the tour and shows only what the bundle holds."""
    name, smells = f"stop {leaf.leaf_id!r}", []
    if not RETURN_EXITS & set(leaf.exits):
        smells.append(Smell("leaf-dead-end", route, f"{name} offers no way back into the tour ({' or '.join(sorted(RETURN_EXITS))})"))
    backing = VIEW_BACKING.get(leaf.view)
    if backing is None and leaf.overlays:
        smells.append(Smell("leaf-view-unknown", route, f"{name} turns overlays on over view {leaf.view!r}, which the bundle does not lay out"))
    elif backing is not None and bundle is not None and not (
        pulse_views[leaf.view] if leaf.view in pulse_views else backing(bundle)
    ):
        smells.append(Smell("leaf-view-unbacked", route, f"{name} shows view {leaf.view!r}, which the bundle holds nothing for"))
    for overlay in leaf.overlays:
        heat = overlay.removeprefix("heat:") if overlay.startswith("heat:") else None
        check = OVERLAY_BACKING.get(overlay)
        if heat is None and check is None:
            smells.append(Smell("leaf-overlay-unknown", route, f"{name} turns on {overlay!r}, which no bundle section backs"))
        elif bundle is not None:
            if heat is not None:
                backed = heat in bundle.heatmaps
            else:
                backed = pulse_overlays[overlay] if overlay in pulse_overlays else check(bundle)
            if not backed:
                smells.append(Smell("leaf-overlay-unbacked", route, f"{name} turns on {overlay!r}, which the bundle holds nothing for"))
    return smells


def _filled(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _chrome_smells(guide: Guide, route: str) -> list[Smell]:
    smells = []
    missing = [key for key in CHROME_EXITS if not _filled(guide.chrome.get(key))]
    if missing:
        smells.append(Smell("tour-exit-missing", route, f"the tour chrome has no {', '.join(missing)}; the visitor cannot leave the tour and come back to it"))
    prompts = guide.intent.get("quick_prompts")
    if not all(_filled(guide.intent.get(k)) for k in ("placeholder", "submit_label")) or not (
        isinstance(prompts, list) and prompts and all(_filled(p) for p in prompts)
    ):
        smells.append(Smell("intent-bar-missing", route, "the intent bar needs a placeholder, a submit label and quick prompts"))
    return smells


def _names_smells(guide: Guide, context: TenantContext, world: Mapping | None, route: str) -> list[Smell]:
    smells = []
    if context.living_product_named(guide.product) is None:
        smells.append(Smell("guide-product-unknown", route, f"the guide names {guide.product!r}, which is not one of the tenant's living products"))
    names = world.get("names") if isinstance(world, Mapping) else None
    if isinstance(names, Mapping) and (names.get("product"), names.get("maker")) != (guide.product, guide.maker):
        smells.append(Smell("guide-names-differ", route, "the world and the guide name the product or its maker differently"))
    return smells


def guide_smells(
    guide: bytes, bundle: CaptureBundle | None, context: TenantContext, *, world: Mapping | None = None,
    max_choices: int = 3, route: str = "guide", delivery_proof: DeliveryProof | None = None,
) -> tuple[Smell, ...]:
    """Every reason the guide's tours are not binary, backed and easy to leave and come back to.

    `guide` is the exact bytes of the export's guide; `bundle` the read bundle its stops show (None
    when it could not be read, which fails closed with `bundle-unread`); `world` the world document
    the bundle was laid out from, whose `names` the guide must share. Every stop is reached within
    `max_choices` choices. `delivery_proof` supplies the closed evidence set for wins backing.
    """
    return qualify_guide(
        guide, bundle, context, world=world, max_choices=max_choices, route=route, delivery_proof=delivery_proof,
    ).smells


def qualify_guide(
    guide: bytes | None, bundle: CaptureBundle | None, context: TenantContext, *, world: Mapping | None = None,
    max_choices: int = 3, route: str = "guide", delivery_proof: DeliveryProof | None = None,
) -> GuideQualification:
    """Evaluate the guide and share the same per-pulse qualification with its caller."""
    if max_choices < 1:
        raise ValueError("max_choices must be at least 1")
    pulses = qualify_pulses(bundle, delivery_proof) if bundle is not None else ()
    if guide is None:
        return GuideQualification((Smell("guide-malformed", route, "the landing export holds no guide.json"),), pulses)
    try:
        parsed = read_guide(guide)
    except GuideError as exc:
        return GuideQualification((Smell("guide-malformed", route, str(exc)),), pulses)
    smells = _names_smells(parsed, context, world, route) + _chrome_smells(parsed, route)
    if bundle is None:
        smells.append(Smell("bundle-unread", route, "no readable bundle backs the tour's stops"))
    pulse_views = {name: _pulses(pulses, kinds) for name, kinds in _PULSE_VIEWS.items()}
    pulse_overlays = {name: _pulses(pulses, kinds) for name, kinds in _PULSE_OVERLAYS.items()}
    for tree in parsed.trees.values():
        where = f"{route}:{tree.name}"
        smells += _shape_smells(tree, max_choices, where)
        for leaf in tree.leaves.values():
            smells += _leaf_smells(leaf, bundle, pulse_views, pulse_overlays, where)
    return GuideQualification(ordered(smells), pulses)


def guide_tour(tree: GuideTree) -> GuidedTour:
    """The tree as a `GuidedTour` whose position a session replay follows through questions and stops.

    An option goes on to the question or stop it names, and a stop ends the tour. The canvas shows
    a stop's view as the tour arrives there, not through a captured transition, so the tour has
    no start view of its own and plays no transitions.
    """
    nodes = {
        node_id: TourNode(node_id, tree.questions[node_id], tuple(TourChoice(label, next=target) for label, target in options))
        for node_id, options in tree.options.items()
    }
    return GuidedTour(root=tree.root, start_view="", targets=tuple(tree.leaves), nodes=nodes)


def guide_session_smells(
    sessions: Sequence[bytes], guide: bytes, oracle: SessionOracle, *, tree: str = "site", route: str = "tour",
    yield_ms: float = 250.0, max_occlusion: float = 0.0, landmark_kinds: frozenset[str] = PRIMARY_LANDMARKS,
) -> tuple[Smell, ...]:
    """Every reason the recorded browser runs of the guide's `tree` do not show it yielding and resuming.

    `sessions` are exact `tour-session/1` bytes, each naming the guide's pinned digest; `oracle`
    returns the independent `tour-session-observation/1` of a session's digest, or None. No
    session is a smell (`session-missing`), never a pass.
    """
    try:
        parsed = read_guide(guide)
    except GuideError as exc:
        return (Smell("guide-malformed", route, str(exc)),)
    if tree not in parsed.trees:
        return (Smell("guide-malformed", route, f"the guide holds no {tree!r} tree"),)
    return replay_session_smells(
        sessions, guide_tour(parsed.trees[tree]), parsed.digest, {}, oracle, route=route, yield_ms=yield_ms,
        max_occlusion=max_occlusion, landmark_kinds=landmark_kinds,
    )
