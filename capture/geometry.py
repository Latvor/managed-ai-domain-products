"""Pure SVG path and 2D geometry helpers for capture layouts.

Nothing here parses bundles, applies smell policy, reads files, or performs I/O.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import math
import re

__all__ = (
    "Ellipse",
    "Point",
    "near",
    "path_points",
    "path_segments",
    "point_in_polygon",
    "reach",
)

_PATH_LETTERS = "MmLlHhVvCcSsQqTtAaZz"
_PATH_COMMAND = re.compile(rf"([{_PATH_LETTERS}])([^{_PATH_LETTERS}]*)")
_PATH_NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_ARITY = {"M": 2, "L": 2, "Q": 4, "C": 6, "A": 7}

Point = tuple[float, float]


@dataclass(frozen=True, slots=True)
class Ellipse:
    rx: float
    ry: float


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
    segments: list[tuple[str, tuple[float, ...]]] = []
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
            raise ValueError(
                f"{command} is not an absolute command with whole coordinate sets"
            )
        for start in range(0, len(numbers), arity):
            cmd = command if start == 0 or command != "M" else "L"
            segments.append((cmd, tuple(numbers[start : start + arity])))
    return tuple(segments)


def path_points(d: str) -> tuple[Point, ...]:
    """The points an absolute SVG path passes through: where its move and each segment end."""
    return tuple((n[-2], n[-1]) for c, n in path_segments(d) if c != "Z")


def reach(point: Point, centre: Point, ellipse: Ellipse) -> float:
    """Where a point lies against an ellipse about the centre: 1 on it, below 1 inside it."""
    return math.hypot(
        (point[0] - centre[0]) / ellipse.rx,
        (point[1] - centre[1]) / ellipse.ry,
    )


def near(a: Point, b: Point, tolerance: float) -> bool:
    """Whether two points lie within `tolerance` of each other on both axes."""
    return abs(a[0] - b[0]) <= tolerance and abs(a[1] - b[1]) <= tolerance


def point_in_polygon(point: Point, polygon: Sequence[Point]) -> bool:
    """Whether a point lies inside a closed outline (even-odd rule)."""
    if len(polygon) < 3:
        return False
    x, y, inside = point[0], point[1], False
    for (x1, y1), (x2, y2) in zip(polygon, [*polygon[1:], polygon[0]], strict=True):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside
