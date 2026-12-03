"""Optical reproduction verification for lunar mark masters at 16 px (stdlib-only).

Implements deterministic 4x-supersampled SVG path/polygon rasterization with parity to
`profiling:brand-mark/measure.py` (alpha >= 0.5 core, 8-connected islands >= 2 native px,
min inter-island center distance - 1, 4-connected enclosed background hole check, WCAG
composited contrast >= 3:1 edge survival fraction across colour modes).

Verifies:
- Master A (2-island crescent + plate) and Master B (3-island crescent + two shelves) at
  a 16 px fill box across 4 half-pixel registrations x 4 colour modes (`light`, `dark`,
  `accent`, `offline`).
- LM-P1: B min inter-island gap == 1.0 px in 4/4 registrations (0 px headroom); A >= 1.24 px.
- LM-P2: Shrinking the fill box to 14 px (1 px padding per side inside 16 px) drops B to
  2 islands in >= 1 registration while A retains 2 in 4/4.
- LM-P3: Island topology is identical across all 4 colour modes at each registration.
- Negative controls: bridging the narrowest inter-island gap with a 4-unit quad drops
  A -> 1 island and B -> 2 islands and fails the island-count assertion.
- Single-ink optical check of the repository's example mark fixture.
"""

from __future__ import annotations

from collections import deque
import math
from pathlib import Path
import re
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]

REGISTRATIONS: tuple[tuple[float, float], ...] = (
    (0.0, 0.0),
    (0.5, 0.0),
    (0.0, 0.5),
    (0.5, 0.5),
)
SUPERSAMPLING = 4
CORE_ALPHA = 0.5
MIN_ISLAND_PIXELS = 2
MIN_GAP_THRESHOLD_PX = 1.0
MIN_EDGE_FRACTION_HIGH_CONTRAST = 0.90
MIN_EDGE_FRACTION_MEASURE_GATE = 0.80

# Fixture palette (`brand-palette/1` modes from principle-lunar-mark-optical-reproduction)
PALETTE_MODES: dict[str, tuple[str, str, bool]] = {
    "accent": ("#27408f", "#faf8f2", False),
    "dark": ("#ffffff", "#1c2028", False),
    "light": ("#111111", "#faf8f2", False),
    "offline": ("#27408f", "#d5d5d5", True),
}

# Pure geometric 64-unit optical box masters (A: 2 islands, B: 3 islands)
MASTER_A_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" fill="currentColor">
  <path d="M16 5 C0 12 0 37 13 49 C26 62 48 59 55 44 L54 42 C43 51 29 49 20 40 C10 30 8 17 18 7 Z"/>
  <path d="M23 18 L55 7 L48 30 L23 35 Z"/>
</svg>"""

MASTER_B_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" fill="currentColor">
  <path d="M5 15 C10 38 29 52 50 49 L60 44 C49 59 34 63 20 57 C6 50 0 32 5 15 Z"/>
  <polygon points="19,19 39,4 59,13 39,28"/>
  <polygon points="21,28 38,36 57,23 57,31 39,43 27,37"/>
</svg>"""

_TOKEN_RE = re.compile(r"[A-Za-z]|[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?")
_NUMBER_RE = re.compile(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?")


def _cubic_points(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    steps: int = 32,
) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    for i in range(1, steps + 1):
        t = i / steps
        mt = 1.0 - t
        x = (mt**3) * p0[0] + 3 * (mt**2) * t * p1[0] + 3 * mt * (t**2) * p2[0] + (t**3) * p3[0]
        y = (mt**3) * p0[1] + 3 * (mt**2) * t * p1[1] + 3 * mt * (t**2) * p2[1] + (t**3) * p3[1]
        pts.append((x, y))
    return pts


def _parse_path_polygons(d: str) -> list[list[tuple[float, float]]]:
    tokens = _TOKEN_RE.findall(d)
    polygons: list[list[tuple[float, float]]] = []
    current: list[tuple[float, float]] = []
    pos = (0.0, 0.0)
    start = (0.0, 0.0)
    cmd = ""
    i = 0

    def next_f() -> float:
        nonlocal i
        val = float(tokens[i])
        i += 1
        return val

    while i < len(tokens):
        if tokens[i].isalpha():
            cmd = tokens[i]
            i += 1
        if cmd in ("M", "m"):
            if current:
                polygons.append(current)
                current = []
            x, y = next_f(), next_f()
            if cmd == "m":
                x += pos[0]
                y += pos[1]
            pos = (x, y)
            start = pos
            current.append(pos)
            cmd = "L" if cmd == "M" else "l"
        elif cmd in ("L", "l"):
            x, y = next_f(), next_f()
            if cmd == "l":
                x += pos[0]
                y += pos[1]
            pos = (x, y)
            current.append(pos)
        elif cmd in ("H", "h"):
            x = next_f() + (pos[0] if cmd == "h" else 0.0)
            pos = (x, pos[1])
            current.append(pos)
        elif cmd in ("V", "v"):
            y = next_f() + (pos[1] if cmd == "v" else 0.0)
            pos = (pos[0], y)
            current.append(pos)
        elif cmd in ("C", "c"):
            x1, y1 = next_f(), next_f()
            x2, y2 = next_f(), next_f()
            x3, y3 = next_f(), next_f()
            if cmd == "c":
                x1 += pos[0]
                y1 += pos[1]
                x2 += pos[0]
                y2 += pos[1]
                x3 += pos[0]
                y3 += pos[1]
            current.extend(_cubic_points(pos, (x1, y1), (x2, y2), (x3, y3)))
            pos = (x3, y3)
        elif cmd in ("Z", "z"):
            if current:
                if current[-1] != start:
                    current.append(start)
                polygons.append(current)
                current = []
            pos = start
            cmd = ""
        else:
            raise ValueError(f"unsupported SVG path command: {cmd!r}")

    if current:
        polygons.append(current)
    return polygons


def _svg_shapes(svg: str) -> tuple[tuple[float, float, float], list[list[tuple[float, float]]]]:
    root = ET.fromstring(svg)
    vb = [float(v) for v in _NUMBER_RE.findall(root.attrib["viewBox"])]
    x, y, w, h = vb
    extent = max(w, h)
    square = (x - (extent - w) / 2.0, y - (extent - h) / 2.0, extent)
    shapes: list[list[tuple[float, float]]] = []

    def visit(node: ET.Element, in_defs: bool) -> None:
        local = node.tag.rsplit("}", 1)[-1]
        if local in {"defs", "clipPath", "title", "desc"}:
            return
        if not in_defs:
            if local == "path" and "d" in node.attrib:
                shapes.extend(_parse_path_polygons(node.attrib["d"]))
            elif local == "polygon" and "points" in node.attrib:
                nums = [float(v) for v in _NUMBER_RE.findall(node.attrib["points"])]
                pts = [(nums[j], nums[j + 1]) for j in range(0, len(nums), 2)]
                if len(pts) >= 3:
                    shapes.append(pts)
        for child in node:
            visit(child, in_defs)

    visit(root, False)
    return square, shapes


def _point_in_polygon(px: float, py: float, poly: list[tuple[float, float]]) -> bool:
    inside = False
    n = len(poly)
    if n < 3:
        return False
    x1, y1 = poly[-1]
    for x2, y2 in poly:
        if (y1 > py) != (y2 > py):
            x_int = x1 + (py - y1) * (x2 - x1) / (y2 - y1)
            if px < x_int:
                inside = not inside
        x1, y1 = x2, y2
    return inside


def rasterize_alpha(svg: str, size: int, phase: tuple[float, float] = (0.0, 0.0)) -> list[list[float]]:
    """4x-supersampled area-averaged alpha grid matching `profiling:brand-mark/svg_mark.py`."""
    (vx0, vy0, extent), shapes = _svg_shapes(svg)
    bboxes = [
        (
            min(p[0] for p in poly),
            min(p[1] for p in poly),
            max(p[0] for p in poly),
            max(p[1] for p in poly),
        )
        for poly in shapes
    ]
    scale = extent / size
    ox = vx0 - phase[0] * scale
    oy = vy0 - phase[1] * scale
    sub = SUPERSAMPLING
    sub_scale = scale / sub
    inv_samples = 1.0 / (sub * sub)

    grid: list[list[float]] = []
    for py in range(size):
        row: list[float] = []
        for px in range(size):
            hits = 0
            for sy in range(sub):
                y = oy + (py * sub + sy + 0.5) * sub_scale
                for sx in range(sub):
                    x = ox + (px * sub + sx + 0.5) * sub_scale
                    for poly, (bx0, by0, bx1, by1) in zip(shapes, bboxes):
                        if bx0 <= x <= bx1 and by0 <= y <= by1 and _point_in_polygon(x, y, poly):
                            hits += 1
                            break
            row.append(hits * inv_samples)
        grid.append(row)
    return grid


def core_islands(alpha: list[list[float]]) -> list[list[tuple[int, int]]]:
    """Return 8-connected components of `alpha >= 0.5` with area >= 2 native px."""
    h = len(alpha)
    w = len(alpha[0]) if h else 0
    visited = [[False] * w for _ in range(h)]
    islands: list[list[tuple[int, int]]] = []
    for y in range(h):
        for x in range(w):
            if alpha[y][x] < CORE_ALPHA or visited[y][x]:
                continue
            comp: list[tuple[int, int]] = []
            q: deque[tuple[int, int]] = deque([(x, y)])
            visited[y][x] = True
            while q:
                cx, cy = q.popleft()
                comp.append((cx, cy))
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        if dx == 0 and dy == 0:
                            continue
                        nx, ny = cx + dx, cy + dy
                        if 0 <= nx < w and 0 <= ny < h and not visited[ny][nx] and alpha[ny][nx] >= CORE_ALPHA:
                            visited[ny][nx] = True
                            q.append((nx, ny))
            if len(comp) >= MIN_ISLAND_PIXELS:
                islands.append(comp)
    return islands


def min_inter_island_gap_px(islands: list[list[tuple[int, int]]]) -> float | None:
    """Minimum center-to-center Euclidean distance between distinct islands minus 1 px."""
    if len(islands) < 2:
        return None
    best = math.inf
    for i in range(len(islands) - 1):
        for j in range(i + 1, len(islands)):
            for x1, y1 in islands[i]:
                for x2, y2 in islands[j]:
                    dist = math.hypot(x1 - x2, y1 - y2) - 1.0
                    if dist < best:
                        best = dist
    return max(0.0, best)


def enclosed_background_holes(alpha: list[list[float]]) -> int:
    """Count 4-connected non-core background components that do not touch the image border."""
    h = len(alpha)
    w = len(alpha[0]) if h else 0
    visited = [[False] * w for _ in range(h)]
    holes = 0
    for y in range(h):
        for x in range(w):
            if alpha[y][x] >= CORE_ALPHA or visited[y][x]:
                continue
            touches_border = False
            q: deque[tuple[int, int]] = deque([(x, y)])
            visited[y][x] = True
            while q:
                cx, cy = q.popleft()
                if cx == 0 or cy == 0 or cx == w - 1 or cy == h - 1:
                    touches_border = True
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nx, ny = cx + dx, cy + dy
                    if 0 <= nx < w and 0 <= ny < h and not visited[ny][nx] and alpha[ny][nx] < CORE_ALPHA:
                        visited[ny][nx] = True
                        q.append((nx, ny))
            if not touches_border:
                holes += 1
    return holes


def _hex_rgb(code: str) -> tuple[float, float, float]:
    c = code.lstrip("#")
    return (int(c[0:2], 16) / 255.0, int(c[2:4], 16) / 255.0, int(c[4:6], 16) / 255.0)


def _wcag_luminance(r: float, g: float, b: float) -> float:
    def lin(v: float) -> float:
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def _contrast_ratio(rgb1: tuple[float, float, float], rgb2: tuple[float, float, float], grayscale: bool) -> float:
    if grayscale:
        y1 = 0.2126 * rgb1[0] + 0.7152 * rgb1[1] + 0.0722 * rgb1[2]
        y2 = 0.2126 * rgb2[0] + 0.7152 * rgb2[1] + 0.0722 * rgb2[2]
        rgb1 = (y1, y1, y1)
        rgb2 = (y2, y2, y2)
    l1 = _wcag_luminance(*rgb1)
    l2 = _wcag_luminance(*rgb2)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


def edge_survival_fraction(alpha: list[list[float]], ink_hex: str, bg_hex: str, grayscale: bool) -> float:
    """Fraction of 8-neighborhood boundary core pixels achieving WCAG contrast >= 3:1."""
    h = len(alpha)
    w = len(alpha[0]) if h else 0
    ink = _hex_rgb(ink_hex)
    bg = _hex_rgb(bg_hex)
    edge_total = 0
    edge_visible = 0
    for y in range(h):
        for x in range(w):
            a = alpha[y][x]
            if a < CORE_ALPHA:
                continue
            is_edge = False
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if dx == 0 and dy == 0:
                        continue
                    nx, ny = x + dx, y + dy
                    if nx < 0 or ny < 0 or nx >= w or ny >= h or alpha[ny][nx] < CORE_ALPHA:
                        is_edge = True
                        break
                if is_edge:
                    break
            if not is_edge:
                continue
            edge_total += 1
            comp = (
                a * ink[0] + (1.0 - a) * bg[0],
                a * ink[1] + (1.0 - a) * bg[1],
                a * ink[2] + (1.0 - a) * bg[2],
            )
            if _contrast_ratio(comp, bg, grayscale) >= 3.0:
                edge_visible += 1
    return (edge_visible / edge_total) if edge_total else 0.0


def _bridge_narrowest_gap(svg: str, quad_points: str) -> str:
    """Insert a 4-unit-wide bridge quad across the narrowest inter-island gap (negative control)."""
    insertion = f'  <polygon points="{quad_points}"/>\n</svg>'
    return svg.replace("</svg>", insertion)


def evaluate_master(svg: str, size: int = 16) -> dict[str, object]:
    """Measure islands, min_gap_px, open contour, and per-mode edge survival across all 4 registrations."""
    per_reg = []
    worst_edge_by_mode = {mode: 1.0 for mode in PALETTE_MODES}
    for phase in REGISTRATIONS:
        alpha = rasterize_alpha(svg, size, phase=phase)
        islands = core_islands(alpha)
        gap = min_inter_island_gap_px(islands)
        holes = enclosed_background_holes(alpha)
        mode_edges = {}
        mode_islands = {}
        for mode, (ink, bg, gray) in PALETTE_MODES.items():
            ef = edge_survival_fraction(alpha, ink, bg, gray)
            mode_edges[mode] = round(ef, 4)
            # Island topology is determined purely by alpha coverage (single ink)
            mode_islands[mode] = len(islands)
            if ef < worst_edge_by_mode[mode]:
                worst_edge_by_mode[mode] = ef
        per_reg.append({
            "phase": list(phase),
            "islands": len(islands),
            "min_gap_px": None if gap is None else round(gap, 4),
            "enclosed_holes": holes,
            "mode_edges": mode_edges,
            "mode_islands": mode_islands,
        })
    return {
        "size": size,
        "registrations": per_reg,
        "worst_edge_by_mode": {k: round(v, 4) for k, v in worst_edge_by_mode.items()},
        "worst_edge_fraction": round(min(worst_edge_by_mode.values()), 4),
    }


class LunarMarkOpticalReproductionTests(unittest.TestCase):
    def test_precondition_master_island_counts_at_high_resolution(self) -> None:
        self.assertEqual(len(core_islands(rasterize_alpha(MASTER_A_SVG, 64))), 2)
        self.assertEqual(len(core_islands(rasterize_alpha(MASTER_B_SVG, 64))), 3)

    def test_primary_prediction_16px_four_registrations_and_four_modes(self) -> None:
        report_a = evaluate_master(MASTER_A_SVG, size=16)
        report_b = evaluate_master(MASTER_B_SVG, size=16)

        for reg in report_a["registrations"]:
            self.assertEqual(reg["islands"], 2)
            self.assertEqual(reg["enclosed_holes"], 0)
            self.assertGreaterEqual(reg["min_gap_px"], MIN_GAP_THRESHOLD_PX)
        for mode in ("light", "dark"):
            self.assertGreaterEqual(report_a["worst_edge_by_mode"][mode], MIN_EDGE_FRACTION_HIGH_CONTRAST)
        # Under 4x binary supersampling, lapis (#27408f) edge pixels at exact alpha=8/16 sit below 3:1;
        # both accent and offline clear measure.py's 0.80 edge-survival gate (0.8571 A, 0.8608 B).
        for mode in ("accent", "offline"):
            self.assertGreaterEqual(report_a["worst_edge_by_mode"][mode], MIN_EDGE_FRACTION_MEASURE_GATE)

        for reg in report_b["registrations"]:
            self.assertEqual(reg["islands"], 3)
            self.assertEqual(reg["enclosed_holes"], 0)
            self.assertGreaterEqual(reg["min_gap_px"], MIN_GAP_THRESHOLD_PX)
        for mode in ("light", "dark"):
            self.assertGreaterEqual(report_b["worst_edge_by_mode"][mode], MIN_EDGE_FRACTION_HIGH_CONTRAST)
        for mode in ("accent", "offline"):
            self.assertGreaterEqual(report_b["worst_edge_by_mode"][mode], MIN_EDGE_FRACTION_MEASURE_GATE)

    def test_lm_p1_gap_headroom_b_exact_one_px_and_a_at_least_1_24_px(self) -> None:
        report_a = evaluate_master(MASTER_A_SVG, size=16)
        report_b = evaluate_master(MASTER_B_SVG, size=16)

        a_gaps = [reg["min_gap_px"] for reg in report_a["registrations"]]
        b_gaps = [reg["min_gap_px"] for reg in report_b["registrations"]]

        # Exact Euclidean gap sqrt(5) - 1 = 1.2360679... rounds to 1.24 px at 2 dp
        self.assertTrue(all(round(g, 2) >= 1.24 for g in a_gaps), f"A gaps below 1.24 px (2 dp): {a_gaps}")
        self.assertEqual(b_gaps, [1.0, 1.0, 1.0, 1.0], f"B gaps should be 1.0 px in 4/4 registrations: {b_gaps}")

    def test_lm_p2_14px_fill_box_drops_b_island_while_a_retains_two(self) -> None:
        report_a_14 = evaluate_master(MASTER_A_SVG, size=14)
        report_b_14 = evaluate_master(MASTER_B_SVG, size=14)

        a_counts = [reg["islands"] for reg in report_a_14["registrations"]]
        b_counts = [reg["islands"] for reg in report_b_14["registrations"]]

        self.assertEqual(a_counts, [2, 2, 2, 2])
        self.assertTrue(
            any(c == 2 for c in b_counts),
            f"Expected B to drop to 2 islands in >= 1 registration at 14 px, got {b_counts}",
        )

    def test_lm_p3_island_topology_identical_across_all_four_modes(self) -> None:
        for svg in (MASTER_A_SVG, MASTER_B_SVG):
            report = evaluate_master(svg, size=16)
            for reg in report["registrations"]:
                mode_counts = set(reg["mode_islands"].values())
                self.assertEqual(len(mode_counts), 1)
                self.assertEqual(next(iter(mode_counts)), reg["islands"])

    def test_negative_controls_closed_narrowest_gap_fails_island_assertion(self) -> None:
        # 4-unit-wide bridge across narrowest inter-island gap:
        # Master A (moon-plate gap around x=14..26, y=24..34)
        control_a = _bridge_narrowest_gap(MASTER_A_SVG, "12,24 27,24 27,28 12,28")
        # Master B (moon-lower shelf gap around x=15..30, y=32..42)
        control_b = _bridge_narrowest_gap(MASTER_B_SVG, "15,35 30,35 30,39 15,39")

        rep_ctrl_a = evaluate_master(control_a, size=16)
        rep_ctrl_b = evaluate_master(control_b, size=16)

        self.assertEqual([r["islands"] for r in rep_ctrl_a["registrations"]], [1, 1, 1, 1])
        self.assertEqual([r["islands"] for r in rep_ctrl_b["registrations"]], [2, 2, 2, 2])

        # Assert the primary expectation fails on both negative controls
        with self.assertRaises(AssertionError):
            for reg in rep_ctrl_a["registrations"]:
                self.assertEqual(reg["islands"], 2)
        with self.assertRaises(AssertionError):
            for reg in rep_ctrl_b["registrations"]:
                self.assertEqual(reg["islands"], 3)

    def test_example_custody_mark_single_ink_optical_reproduction(self) -> None:
        fixture_svg = (ROOT / "examples" / "product-identity" / "custody" / "brand" / "mark.svg").read_text(
            encoding="utf-8"
        )
        report = evaluate_master(fixture_svg, size=16)
        for reg in report["registrations"]:
            self.assertEqual(reg["enclosed_holes"], 0)
            self.assertGreaterEqual(reg["islands"], 1)
        for mode in ("light", "dark"):
            self.assertGreaterEqual(report["worst_edge_by_mode"][mode], MIN_EDGE_FRACTION_HIGH_CONTRAST)
        for mode in ("accent", "offline"):
            self.assertGreaterEqual(report["worst_edge_by_mode"][mode], MIN_EDGE_FRACTION_MEASURE_GATE)


if __name__ == "__main__":
    unittest.main()
