"""Invented delivery claims and original receipts for the capture consumer tests."""

from functools import cache
from pathlib import Path
from types import SimpleNamespace

from capture_bundle_fixture import Export, bundle_document, digest, encode, load, read
from managed_ai_information.store.selection.domain_selection import DomainSelection

from products_capture_bundle import BUNDLE_FILE, GUIDE_FILE
from products_delivery_fields import DeliveryProof
from products_tenant_context import TenantContext, TenantProduct

DOMAIN = Path(__file__).resolve().parents[1] / "domain.json"
WINDOW = {"start": "2026-01-02T01:00:00Z", "end": "2026-01-02T02:00:00Z"}


@cache
def mounted():
    return SimpleNamespace(domain_selection=DomainSelection(
        DOMAIN.parent, {"domains": [{"path": DOMAIN.name, "sha256": digest(DOMAIN.read_bytes())}]},
    ))


def delivered(key="completed-check", **updates):
    return {
        "id": key, "format": "delivery-win/1", "kind": "shipped_outcome",
        "anchor": {"view": "info", "mark_id": next(iter(read(bundle_document()).marks["info"]))},
        "window": WINDOW.copy(), "claim_kind": "check", "baseline": "measured-before-after",
        "measure": {"kind": "checks", "passed": 3, "total": 3, "remaining": []},
        "headline": "The files passed the test", "chip": "3 of 3 checks passed",
        "summary_for_people": "The files passed the test.",
        **updates,
    }


def forecast(key="upcoming-check", **updates):
    return delivered(
        key, **({
            "kind": "outer_frontier_anticipation", "claim_kind": "projection", "modality": "forecast",
            "measure": {"kind": "checks", "passed": 2, "total": 3, "remaining": ["second report"]},
            "headline": "The files are due for a test", "chip": "1 of 3 checks left",
            "summary_for_people": "One check is left.",
        } | updates),
    )


def proof_context(scope=1):
    return DeliveryProof(mounted(), f"workspace-{scope}", f"publication-{scope}", {})


def attest(
    pulse, proof, *, verification=False, event_overrides=None, identity_overrides=None, verdict=None,
    occurred_at="2026-01-02T01:30:00Z", ordinal=1, omit_scope=False,
):
    kind = pulse["kind"]
    origin = pulse.get("moment", {}).get("origin")
    family = "cru" if origin == "cru" else "forecast" if kind == "outer_frontier_anticipation" else "receipt"
    measure = pulse["measure"]
    timed = measure["window"] if measure["kind"] == "ratio" else pulse.get("window")
    event = {
        "event_key": pulse["id"], "workspace": proof.workspace, "publication": proof.publication,
        "source_kind": family, "window": timed, "kind": kind, "anchor": pulse["anchor"],
        "measure": measure, "claim_kind": pulse["claim_kind"], "baseline": pulse["baseline"],
        "headline": pulse["headline"], "chip": pulse["chip"], "summary_for_people": pulse["summary_for_people"],
    }
    if "capability_id" in pulse:
        event["capability_id"] = pulse["capability_id"]
    identity = {"namespace": proof.workspace, "record_id": f"{pulse['id']}-{ordinal}", "edition": "1"}
    scope = None
    if not omit_scope and measure["kind"] == "checks" and all(k in measure for k in ("total", "passed", "remaining")):
        scope = {"total": measure["total"], "done": measure["passed"], "remaining": measure["remaining"]}
    if verification:
        checks = pulse["moment"]["verification"]
        scope = {"total": checks.get("total"), "done": checks.get("passed"), "remaining": []}
    raw = encode({
        "source_identity": identity | (identity_overrides or {}),
        "delivery_event": event | (event_overrides or {}),
        "proof": {"verdict": verdict or ("pending" if family == "forecast" else "held"),
                  "occurred_at": occurred_at, "scope": scope},
    })
    pin = {**identity, "edition": 1, "sha256": digest(raw)}
    if verification:
        pulse["moment"]["verification"]["source"] = pin
    else:
        pulse["source"] = pin
    proof.receipts[pin["sha256"]] = raw
    return raw


def landed(pulse, *, entry="burst"):
    pulse["moment"] = {
        "origin": "delivery", "state": "landed", "entry": entry, "status_copy": "Landed. 3 of 3 checks passed.",
        "verification": {"status": "passed", "window": WINDOW.copy(), "passed": 3, "total": 3},
    }
    return pulse


def export_with(pulses, scope=None):
    export = Export().edit("landing", BUNDLE_FILE, lambda doc: doc.update(pulses=pulses))
    export.edit_world(lambda doc: doc.update(pulses=pulses))
    if scope is None:
        return export
    names = {"product": f"Product {scope}", "maker": f"Maker {scope}"}
    export.edit_world(lambda doc: doc.update(names=names))
    for folder in ("landing", "product"):
        export.edit(folder, GUIDE_FILE, lambda doc: doc.update(names=names))
    return export


def renamed_context(scope):
    return TenantContext(products=(TenantProduct(f"product-{scope}", f"Product {scope}", "living"),))


def replay(guide, *, scope=None):
    recording = load("tour-session.json")
    if scope is not None:
        recording.update(run=f"run-{scope}")
    recording["tour_sha256"] = digest(guide)
    data = encode(recording)
    observation = load("tour-session-observations.json")[0]
    observation.update(capture_sha256=digest(data), run=recording["run"])
    return {"sessions": [data], "oracle": {digest(data): observation}.get}
