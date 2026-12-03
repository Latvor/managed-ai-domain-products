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
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from products_bundle_guide import GuideQualification, SessionOracle, guide_session_smells, qualify_guide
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
from products_delivery_fields import DeliveryProof, DeliveryPublication, delivery_publication
from products_frontier_goals import frontier_smells
from products_page_reading import Smell, ordered
from products_tenant_context import TenantContext

__all__ = ("REPORT_FORMAT", "SECTIONS", "Qualification", "qualify_export")
REPORT_FORMAT = "capture-bundle-qualification/1"
SECTIONS = ("parity", "tour", "frontier")


@dataclass(frozen=True, slots=True)
class Qualification:
    """The smells of each section, the landing's file digests and the evidence that was weighed."""

    sections: Mapping[str, tuple[Smell, ...]]
    digests: Mapping[str, str]
    evidence: Mapping[str, object]
    guided: GuideQualification | None = None
    delivery: DeliveryPublication | None = None

    @property
    def passed(self) -> bool:
        return not any(self.sections.values())

    @property
    def delivery_pulses(self):
        return self.guided.pulses if self.guided is not None else ()

    def report(self) -> dict:
        """The `capture-bundle-qualification/1` report: a verdict per section and every smell."""
        report = {
            "format": REPORT_FORMAT,
            "passed": self.passed,
            "landing_sha256": dict(self.digests),
            "evidence": dict(self.evidence),
            "sections": {
                name: {"passed": not smells, "smells": [s._asdict() for s in smells]}
                for name, smells in self.sections.items()
            },
        }
        if self.delivery_pulses or self.delivery is not None:
            report["delivery"] = {
                "pulses": [
                    {"path": row.path, "event_key": row.event_key, "kind": row.kind,
                     "disposition": row.disposition, "smells": [s._asdict() for s in row.smells]}
                    for row in self.delivery_pulses
                ],
                "events": self.delivery.events() if self.delivery is not None else (),
            }
        return report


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


@dataclass(frozen=True, slots=True, kw_only=True)
class _ExportLimits:
    tree: str = "site"
    max_choices: int = 3
    yield_ms: float = 250.0
    max_occlusion: float = 0.0
    centre_share: float = 0.25
    min_goal_gap_deg: float = 30.0
    layout_tolerance: float = 0.02


def qualify_export(
    landing: Folder, product: Folder | None, context: TenantContext, *, sessions: Sequence[bytes] = (),
    oracle: SessionOracle = _unobserved, renders: Sequence[bytes] = (),
    delivery_proof: DeliveryProof | None = None, **options,
) -> Qualification:
    """Qualify one export with the keyword limits in `_ExportLimits`.

    `sessions` are exact `tour-session/1` bytes recorded on the landing's `tree`; `oracle` returns
    the browser observation of a session's digest (none by default, so sessions are unattested);
    `renders` are exact `product-scene/1` measurements of the views the landing drew.
    `delivery_proof` supplies the mounted schema, scope and exact source bytes. Only an export
    that passes parity publishes digest-addressed events. Tour backing remains per pulse.
    """
    limits = _ExportLimits(**options)
    bundle = _read(landing)
    parity = parity_smells(landing, product, renders=renders, layout_tolerance=limits.layout_tolerance)
    guide = landing.get(GUIDE_FILE)
    guided = qualify_guide(
        guide, bundle, context, world=_world(landing), max_choices=limits.max_choices, delivery_proof=delivery_proof,
    )
    tour = guided.smells
    if guide is not None:
        tour = ordered(
            tour
            + guide_session_smells(
                sessions, guide, oracle, tree=limits.tree, yield_ms=limits.yield_ms, max_occlusion=limits.max_occlusion,
            )
        )
    if bundle is None:
        frontier: tuple[Smell, ...] = (Smell("bundle-unread", "frontier", "no readable bundle places the goals"),)
    else:
        frontier = frontier_smells(bundle, centre_share=limits.centre_share, min_goal_gap_deg=limits.min_goal_gap_deg)
    delivery = None
    if bundle is not None and delivery_proof is not None and not parity:
        events = tuple(row.event_bytes for row in guided.pulses if row.event_bytes is not None)
        delivery = delivery_publication(delivery_proof, landing[BUNDLE_FILE], events)
    return Qualification(
        sections={"parity": parity, "tour": tour, "frontier": frontier},
        digests=_digests(landing),
        evidence={"product_export": product is not None, "tree": limits.tree, "sessions": len(sessions), "renders": len(renders)},
        guided=guided,
        delivery=delivery,
    )
