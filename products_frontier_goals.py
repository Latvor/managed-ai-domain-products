"""Outer-frontier goal placement: every goal of a captured canvas sits out on its frontier band.

A `ProductCaptureBundle/v1` (`products_capture_bundle`) states its outer frontier band as two
ellipses about the canvas centre, `inner` and `outer`, and draws the band between them. Goals live
on that band, out beyond the work they pull, never at the centre. Each goal states its `angle`
around the band (degrees from east, clockwise on screen) and how far across the band it sits
(`band`, 0 at the inner edge and 1 at the outer); its Compass checkpoint sits inside the band on
the way out; its `trajectory` runs from the records the checkpoint depends on, through the
checkpoint, out to the goal.

`horizon_smells(bundle)` fails a band that is not drawn as stated or leaves the viewport
(`horizon-misdrawn`, `horizon-offscreen`), a neighborhood that reaches into the band
(`neighborhood-in-frontier`), and a canvas with no goal (`objective-missing`). It fails a goal that is
pinned at the centre, inside the band, beyond it or inside the work it pulls
(`objective-center-pinned`, `objective-not-on-frontier`, `objective-beyond-frontier`, `objective-inside-work`), that
it or its label leaves the viewport (`objective-offscreen`), that is not where its angle and band say
(`objective-placement-misstated`), whose trajectory or checkpoint is detached (`trajectory-detached`,
`compass-misplaced`), or that crowds another goal (`goals-crowded`). Nothing here reads files,
fetches, opens a store or starts a process.
"""

import math
from itertools import combinations

from products_capture_bundle import CaptureBundle, Ellipse, Goal, Point, near, path_points, path_segments, reach
from products_page_reading import Smell, ordered

__all__ = ("ROUTE", "horizon_smells")
ROUTE = "frontier"


def _in_view(bundle: CaptureBundle, point: Point) -> bool:
    return 0 <= point[0] <= bundle.width and 0 <= point[1] <= bundle.height


def _angle(bundle: CaptureBundle, point: Point, ellipse: Ellipse) -> float:
    """The point's angle about the centre on the ellipse's own scale, in degrees in [0, 360)."""
    dx, dy = (point[0] - bundle.centre[0]) / ellipse.rx, (point[1] - bundle.centre[1]) / ellipse.ry
    return math.degrees(math.atan2(dy, dx)) % 360


def _gap(a: float, b: float) -> float:
    return abs((a - b + 180) % 360 - 180)


def _nested(inner: Ellipse, outer: Ellipse) -> bool:
    return min(inner.rx, inner.ry) > 0 and inner.rx < outer.rx and inner.ry < outer.ry


def _band_smells(bundle: CaptureBundle, tolerance: float) -> list[Smell]:
    """The band is drawn as the stated pair of ellipses, inside the viewport."""
    inner, outer, (cx, cy) = bundle.inner, bundle.outer, bundle.centre
    smells = []
    if cx - outer.rx < 0 or cy - outer.ry < 0 or cx + outer.rx > bundle.width or cy + outer.ry > bundle.height:
        smells.append(Smell("horizon-offscreen", ROUTE, f"the band's outer edge leaves the {bundle.width}x{bundle.height} viewport"))
    arcs = {(n[0], n[1]) for c, n in path_segments(bundle.band) if c == "A"}
    off_edge = [
        p for p in path_points(bundle.band)
        if min(abs(reach(p, bundle.centre, e) - 1) * min(e.rx, e.ry) for e in (inner, outer)) > tolerance
    ]
    if arcs != {(inner.rx, inner.ry), (outer.rx, outer.ry)} or off_edge:
        smells.append(Smell("horizon-misdrawn", ROUTE, "the band path does not draw the stated inner and outer ellipses"))
    return smells


def _work_reach(bundle: CaptureBundle) -> float:
    """How far out the work reaches against the band's inner edge: records, agents and outlines."""
    points = [m.at for m in bundle.of_kind("info", "record")] + [a.at for a in bundle.agents]
    points += [p for nb in bundle.of_kind("info", "neighborhood") for p in nb.outline]
    return max((reach(p, bundle.centre, bundle.inner) for p in points), default=0.0)


def _neighborhood_smells(bundle: CaptureBundle) -> list[Smell]:
    smells = []
    for nb in bundle.of_kind("info", "neighborhood"):
        furthest = max(reach(p, bundle.centre, bundle.inner) for p in nb.outline)
        if furthest >= 1:
            smells.append(Smell("neighborhood-in-frontier", ROUTE, f"neighborhood {nb.mark_id} reaches {furthest:.2f} of the band's inner edge; the frontier stays outside the work"))
    return smells


def _position_smells(bundle: CaptureBundle, goal: Goal, work: float, centre_share: float) -> list[Smell]:
    name = f"goal {goal.goal_id!r}"
    inward, outward = reach(goal.at, bundle.centre, bundle.inner), reach(goal.at, bundle.centre, bundle.outer)
    smells = []
    if not _in_view(bundle, goal.at) or not _in_view(bundle, goal.label):
        smells.append(Smell("objective-offscreen", ROUTE, f"{name} or its label leaves the {bundle.width}x{bundle.height} viewport"))
    if inward < centre_share:
        smells.append(Smell("objective-center-pinned", ROUTE, f"{name} is pinned at the centre ({inward:.2f} of the band's inner edge); goals live on the outer frontier"))
    elif inward < 1:
        smells.append(Smell("objective-not-on-frontier", ROUTE, f"{name} sits at {inward:.2f} of the band's inner edge, inside the outer frontier"))
    elif outward > 1:
        smells.append(Smell("objective-beyond-frontier", ROUTE, f"{name} sits at {outward:.2f} of the band's outer edge, beyond the outer frontier"))
    elif work >= inward:
        smells.append(Smell("objective-inside-work", ROUTE, f"{name} at {inward:.2f} sits inside work reaching {work:.2f}; it pulls work outward"))
    return smells


def _placement_smells(bundle: CaptureBundle, goal: Goal, tolerance: float, angle_tolerance: float) -> list[Smell]:
    """The goal sits where its stated angle and place across the band put it."""
    name = f"goal {goal.goal_id!r}"
    if not 0 <= goal.band <= 1:
        return [Smell("objective-placement-misstated", ROUTE, f"{name} states band {goal.band:g}; a place across the band is 0 to 1")]
    inner, outer = bundle.inner, bundle.outer
    line = Ellipse(inner.rx + (outer.rx - inner.rx) * goal.band, inner.ry + (outer.ry - inner.ry) * goal.band)
    off = abs(reach(goal.at, bundle.centre, line) - 1) * min(line.rx, line.ry)
    angle = _angle(bundle, goal.at, line)
    if off > tolerance or _gap(angle, goal.angle) > angle_tolerance:
        return [Smell("objective-placement-misstated", ROUTE, f"{name} sits at {angle:.1f} degrees, {off:.1f} off band {goal.band:g}; it states {goal.angle:g} degrees")]
    return []


def _trajectory_smells(bundle: CaptureBundle, goal: Goal, tolerance: float) -> list[Smell]:
    """The trajectory runs from the checkpoint's records, through the checkpoint, to the goal."""
    name, info = f"goal {goal.goal_id!r}", bundle.marks["info"]
    points = path_points(goal.trajectory)
    records = [info[d] for d in goal.depends_on if d in info and info[d].kind == "record"]
    smells, start = [], None
    if not records or len(records) != len(goal.depends_on):
        smells.append(Smell("trajectory-detached", ROUTE, f"{name}'s checkpoint depends on records the canvas does not place"))
    else:
        start = (sum(r.at[0] for r in records) / len(records), sum(r.at[1] for r in records) / len(records))
        if not near(points[0], start, tolerance):
            smells.append(Smell("trajectory-detached", ROUTE, f"{name}'s trajectory does not start from the records its checkpoint depends on"))
    if not near(points[-1], goal.at, tolerance):
        smells.append(Smell("trajectory-detached", ROUTE, f"{name}'s trajectory does not end at the goal"))
    if not any(near(p, goal.checkpoint_at, tolerance) for p in points[1:-1]):
        smells.append(Smell("trajectory-detached", ROUTE, f"{name}'s trajectory does not pass its checkpoint {goal.checkpoint!r}"))
    checkpoint = reach(goal.checkpoint_at, bundle.centre, bundle.inner)
    floor = 0.0 if start is None else reach(start, bundle.centre, bundle.inner)
    if not floor <= checkpoint < 1:
        smells.append(Smell("compass-misplaced", ROUTE, f"{name}'s checkpoint {goal.checkpoint!r} sits at {checkpoint:.2f} of the band's inner edge, not inside it on the way out"))
    return smells


def _crowding_smells(bundle: CaptureBundle, min_gap: float) -> list[Smell]:
    angles = {g.goal_id: _angle(bundle, g.at, bundle.inner) for g in bundle.goals}
    return [
        Smell("goals-crowded", ROUTE, f"goals {a!r} and {b!r} sit {_gap(angles[a], angles[b]):.1f} degrees apart; at least {min_gap:g} keeps them apart")
        for a, b in combinations(sorted(angles), 2) if _gap(angles[a], angles[b]) < min_gap
    ]


def horizon_smells(
    bundle: CaptureBundle, *, centre_share: float = 0.25, min_goal_gap_deg: float = 30.0, tolerance: float = 0.15,
    angle_tolerance_deg: float = 0.5,
) -> tuple[Smell, ...]:
    """Every reason the bundle's goals are not placed out on its outer frontier band.

    A goal closer to the centre than `centre_share` of the band's inner edge is centre-pinned.
    Goals closer than `min_goal_gap_deg` around the centre crowd each other. `tolerance` (viewport
    units) and `angle_tolerance_deg` absorb the layout's rounding. Returns an empty tuple only when
    the band holds and every goal qualifies.
    """
    if not 0 < centre_share < 1 or not 0 <= min_goal_gap_deg < 180 or tolerance < 0 or angle_tolerance_deg < 0:
        raise ValueError("0 < centre_share < 1, 0 <= min_goal_gap_deg < 180 and tolerances are non-negative")
    inner, outer = bundle.inner, bundle.outer
    if not _nested(inner, outer):
        detail = f"the inner edge {inner.rx:g}x{inner.ry:g} does not sit inside the outer edge {outer.rx:g}x{outer.ry:g}"
        return (Smell("horizon-misdrawn", ROUTE, detail),)
    smells = _band_smells(bundle, tolerance) + _neighborhood_smells(bundle)
    if not bundle.goals:
        smells.append(Smell("objective-missing", ROUTE, "the canvas places no goal on its outer frontier"))
    work = _work_reach(bundle)
    for goal in bundle.goals:
        smells += _position_smells(bundle, goal, work, centre_share)
        smells += _placement_smells(bundle, goal, tolerance, angle_tolerance_deg)
        smells += _trajectory_smells(bundle, goal, tolerance)
    return ordered(smells + _crowding_smells(bundle, min_goal_gap_deg))
