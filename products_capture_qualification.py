"""Qualify a `ProductCaptureBundle/v1` export: visual parity, the tour's interrupt and resume, goals.

`qualify_export` is pure. It takes the landing and product export folders as file names mapped to
exact bytes, the tenant context (`products_tenant_context`) and any browser evidence, and returns
a `Qualification` of three sections:

- `parity`: product-to-landing visual parity (`products_capture_bundle.parity_smells`), with any
  `product-scene/1` measurements of what the landing drew;
- `tour`: the Guided Tour (`products_bundle_guide`): its trees, stops, exits and chrome, and the
  `tour-session/1` recordings that show it yielding to the visitor and resuming where it paused;
- `frontier`: goal placement on the outer frontier band (`products_frontier_goals`).

Each section fails closed: an unreadable bundle or guide is a smell in every section it feeds,
and so is a missing product export or session.

Run as a program, it reads an export from disk and writes a `capture-bundle-qualification/1`
report as JSON:

    python products_capture_qualification.py --landing DIR --product DIR --tenant-records FILE
        [--session FILE ...] [--session-observations FILE] [--render FILE ...] [--tree NAME]
        [--max-choices N] [--yield-ms MS] [--max-occlusion SHARE] [--centre-share SHARE]
        [--min-goal-gap DEGREES] [--layout-tolerance SHARE] [--output FILE]

`--tenant-records` is a JSON list of the tenant's typed records; `--session-observations` a JSON
list of `tour-session-observation/1` documents, looked up by the digest each names. The exit
status is 0 when every section qualifies, 1 when any smell stands and 2 when the arguments or
inputs cannot be read. The program reads only the files it is given and starts no process.
"""

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from products_bundle_guide import guide_session_smells, guide_smells
from products_capture_bundle import (
    BUNDLE_FILE,
    GUIDE_FILE,
    WORLD_FILE,
    CaptureBundle,
    CaptureBundleError,
    Folder,
    parity_smells,
    read_bundle,
    text_digest,
)
from products_frontier_goals import frontier_smells
from products_guided_tour import SESSION_OBSERVATION_FORMAT, SessionOracle
from products_page_reading import Smell, ordered
from products_tenant_context import TenantContext, TenantContextError, discover_tenant_context

__all__ = ("REPORT_FORMAT", "SECTIONS", "Qualification", "main", "qualify_export")
REPORT_FORMAT = "capture-bundle-qualification/1"
SECTIONS = ("parity", "tour", "frontier")


@dataclass(frozen=True, slots=True)
class Qualification:
    """The smells of each section, the landing's file digests and the evidence that was weighed."""

    sections: Mapping[str, tuple[Smell, ...]]
    digests: Mapping[str, str]
    evidence: Mapping[str, object]

    @property
    def passed(self) -> bool:
        return not any(self.sections.values())

    def report(self) -> dict:
        """The `capture-bundle-qualification/1` report: a verdict per section and every smell."""
        return {
            "format": REPORT_FORMAT,
            "passed": self.passed,
            "landing_sha256": dict(self.digests),
            "evidence": dict(self.evidence),
            "sections": {
                name: {"passed": not smells, "smells": [s._asdict() for s in smells]}
                for name, smells in self.sections.items()
            },
        }


def _unobserved(_digest: str) -> Mapping | None:
    return None


def _read(landing: Folder) -> CaptureBundle | None:
    try:
        return read_bundle(landing[BUNDLE_FILE]) if BUNDLE_FILE in landing else None
    except CaptureBundleError:
        return None


def _world(landing: Folder) -> Mapping | None:
    try:
        world = json.loads(landing[WORLD_FILE].decode("utf-8")) if WORLD_FILE in landing else None
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return world if isinstance(world, Mapping) else None


def _digests(landing: Folder) -> dict[str, str]:
    found = {}
    for name, data in sorted(landing.items()):
        try:
            found[name] = text_digest(data)
        except UnicodeDecodeError:
            continue
    return found


def qualify_export(
    landing: Folder, product: Folder | None, context: TenantContext, *, sessions: Sequence[bytes] = (),
    oracle: SessionOracle = _unobserved, renders: Sequence[bytes] = (), tree: str = "site", max_choices: int = 3,
    yield_ms: float = 250.0, max_occlusion: float = 0.0, centre_share: float = 0.25, min_goal_gap_deg: float = 30.0,
    layout_tolerance: float = 0.02,
) -> Qualification:
    """Qualify one export; the keyword limits are those of the section each feeds.

    `sessions` are exact `tour-session/1` bytes recorded on the landing's `tree`; `oracle` returns
    the browser observation of a session's digest (none by default, so sessions are unattested);
    `renders` are exact `product-scene/1` measurements of the views the landing drew.
    """
    bundle = _read(landing)
    parity = parity_smells(landing, product, renders=renders, layout_tolerance=layout_tolerance)
    guide = landing.get(GUIDE_FILE)
    if guide is None:
        tour: tuple[Smell, ...] = (Smell("guide-malformed", "guide", f"the landing export holds no {GUIDE_FILE}"),)
    else:
        tour = ordered(
            guide_smells(guide, bundle, context, world=_world(landing), max_choices=max_choices)
            + guide_session_smells(sessions, guide, oracle, tree=tree, yield_ms=yield_ms, max_occlusion=max_occlusion)
        )
    if bundle is None:
        frontier: tuple[Smell, ...] = (Smell("bundle-unread", "frontier", "no readable bundle places the goals"),)
    else:
        frontier = frontier_smells(bundle, centre_share=centre_share, min_goal_gap_deg=min_goal_gap_deg)
    return Qualification(
        sections={"parity": parity, "tour": tour, "frontier": frontier},
        digests=_digests(landing),
        evidence={"product_export": product is not None, "tree": tree, "sessions": len(sessions), "renders": len(renders)},
    )


def _folder(path: str) -> dict[str, bytes]:
    folder = Path(path)
    if not folder.is_dir():
        raise NotADirectoryError(f"{path} is not a folder")
    return {p.name: p.read_bytes() for p in sorted(folder.iterdir()) if p.is_file()}


def _oracle(path: str | None) -> SessionOracle:
    if path is None:
        return _unobserved
    rows = json.loads(Path(path).read_bytes())
    if not isinstance(rows, list) or not all(isinstance(r, Mapping) for r in rows):
        raise ValueError(f"{path} is not a list of {SESSION_OBSERVATION_FORMAT} documents")
    observed = {str(r.get("capture_sha256")): r for r in rows}
    return observed.get


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="products_capture_qualification.py",
        description="Qualify a ProductCaptureBundle/v1 export: product-to-landing visual parity, the Guided Tour's interrupt and resume, and goals on the outer frontier.",
    )
    parser.add_argument("--landing", required=True, help="the landing export folder")
    parser.add_argument("--product", help="the product export folder; without it parity fails closed")
    parser.add_argument("--tenant-records", required=True, help="JSON list of the tenant's typed records")
    parser.add_argument("--session", action="append", default=[], help="a tour-session/1 recording (repeatable)")
    parser.add_argument("--session-observations", help="JSON list of tour-session-observation/1 documents")
    parser.add_argument("--render", action="append", default=[], help="a product-scene/1 measurement of the landing (repeatable)")
    parser.add_argument("--tree", default="site", help="the guide tree the landing plays (default: site)")
    parser.add_argument("--max-choices", type=int, default=3)
    parser.add_argument("--yield-ms", type=float, default=250.0)
    parser.add_argument("--max-occlusion", type=float, default=0.0)
    parser.add_argument("--centre-share", type=float, default=0.25)
    parser.add_argument("--min-goal-gap", type=float, default=30.0, help="degrees")
    parser.add_argument("--layout-tolerance", type=float, default=0.02)
    parser.add_argument("--output", help="write the report here instead of to standard output")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Read an export from disk, qualify it and write the report; returns the exit status."""
    args = _parser().parse_args(argv)
    try:
        landing = _folder(args.landing)
        product = _folder(args.product) if args.product else None
        context = discover_tenant_context(json.loads(Path(args.tenant_records).read_bytes()))
        sessions = [Path(p).read_bytes() for p in args.session]
        renders = [Path(p).read_bytes() for p in args.render]
        oracle = _oracle(args.session_observations)
        result = qualify_export(
            landing, product, context, sessions=sessions, oracle=oracle, renders=renders, tree=args.tree,
            max_choices=args.max_choices, yield_ms=args.yield_ms, max_occlusion=args.max_occlusion,
            centre_share=args.centre_share, min_goal_gap_deg=args.min_goal_gap, layout_tolerance=args.layout_tolerance,
        )
    except (OSError, ValueError, TenantContextError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    text = json.dumps(result.report(), indent=2, ensure_ascii=False) + "\n"
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(text)
    return 0 if result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
