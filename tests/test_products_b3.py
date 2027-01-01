"""Budget and standing are distinct checks on the Products witness."""

from copy import deepcopy
import json
from pathlib import Path

import pytest
from managed_ai_domain_sdk.incidence import digest, encode
from managed_ai_domain_sdk.pack import build_domain_pack, verify_domain_pack
from managed_ai_domain_sdk.pack_signals import validate_signals
from managed_ai_domain_sdk.types import DomainSdkError

from products_b3 import DUTIES, STRUCTURE, WITNESS, declaration, evaluate, readback

ROOT = Path(__file__).resolve().parents[1]
RAW = (ROOT / "signals/graph-flow-signals.json").read_bytes()


def nodes(expr):
    op, arg = next(iter(expr.items()))
    if op in ("any", "all"):
        return 1 + sum(map(nodes, arg))
    if op == "at":
        return 1 + nodes(arg["evaluator"])
    if op in ("not", "graph_health_labels", "secret_shape_count"):
        return 1 + nodes(arg)
    return 1


def test_closed_boolean_wire_and_release():
    assert declaration(RAW) == json.loads(RAW)
    assert declaration(RAW, isolation=lambda _: False) == json.loads(RAW)
    for isolation, budget in ((None, 302), (lambda _: True, 509)):
        selected = declaration(RAW, isolation=isolation)
        signals = selected["content"]["signals"]
        assert len(signals) == 54
        assert sum(nodes(s["evaluator"]) for s in signals) == budget
        assert validate_signals(encode(selected)) is False
        if isolation:
            with pytest.raises(DomainSdkError):
                declaration(encode(selected))
            signals[-1]["evaluator"] = {"all": [{"equals": "PASS"}]*4}
            with pytest.raises(DomainSdkError):
                validate_signals(encode(selected))
    pack = build_domain_pack(ROOT, "a"*40)
    assert verify_domain_pack(pack)["domain"] == "products"
    embedded = json.loads(pack["domain.json"])["schemas"]["products-assertion"]
    embedded["$defs"]["assertion"]["properties"]["provenance_occurrences"]["uniqueItems"] = True
    assert embedded == json.loads(
        (ROOT/"schemas/products-assertion.json").read_bytes())


def inputs():
    duty = dict(expected=[["source", "role", 0, "+", "a", "scope", 2]], due=True, closed=True,
                gaps=[], adverse=[])
    duty["actual"] = deepcopy(duty["expected"])
    return dict(cut=dict(q="question"), indexes={}, attempts=[], reviews=[], original_safeguards=True,
                obligations={signal: ["one"] for signal in (*DUTIES, STRUCTURE)},
                actual={signal: {"one": deepcopy(duty)} for signal in (*DUTIES, STRUCTURE)})


def test_coverage_failures_and_reliance():
    data = inputs()
    checks = dict(authenticate=lambda _: True, certify=lambda *a: None)
    decision = evaluate(data, **checks)
    assert decision["use_status"] == "PASS"
    assert readback(encode(decision), data, recipient=lambda *a: True, **checks) == "PASS"
    with pytest.raises(DomainSdkError):
        readback(encode(decision), data, recipient=lambda *a: False, **checks)
    row = data["actual"][DUTIES[0]]["one"]
    row["non_applicability_pin"] = None
    assert evaluate(data, **checks)["use_status"] == "HOLD"
    row.pop("non_applicability_pin")
    row["actual"] *= 2
    data["actual"].pop(STRUCTURE)
    assert evaluate(data, **checks)["use_status"] == "FAIL"
    row["closed"] = False
    assert evaluate(data, **checks)["use_status"] == "HOLD"
    row["adverse"] = ["impossible assignment"]
    assert evaluate(data, **checks)["use_status"] == "FAIL"
    with pytest.raises(DomainSdkError):
        readback(encode(decision), data, recipient=lambda *a: True, **checks)


def test_exclusion_cannot_authorize_a_default_or_empty_use():
    data = inputs()
    pin = dict(O=["issuer", "certificate", 1, 1, "a"*64, "b"*64], locator="/content")
    raw = dict(non_applicability_pin=pin, non_applicability_pin_digest=digest(pin))
    excluded = dict(expected=[], actual=[], closed=True, due=False, gaps=[], adverse=[], exclusion=raw)
    checks = dict(authenticate=lambda _: True, certify=lambda p, b:
                  dict(p, certificate_verified=True) if p == raw else None)
    name = DUTIES[0]
    data["obligations"][name].append("two")
    data["actual"][name]["two"] = excluded
    assert evaluate(data, **checks)["use_status"] == "HOLD"
    checks["isolation"] = lambda witness: witness == WITNESS
    assert evaluate(data, **checks)["use_status"] == "PASS"
    data["actual"][name]["one"] = excluded
    assert evaluate(data, **checks)["use_status"] == "HOLD"
    data["aggregates"] = {name: raw}
    assert evaluate(data, **checks)["use_status"] == "PASS"
    for name in DUTIES:
        data["actual"][name]["one"] = excluded
        data["aggregates"][name] = raw
    assert evaluate(data, **checks)["use_status"] == "HOLD"
    data["actual"][STRUCTURE]["one"] = excluded
    assert evaluate(data, **checks)["signals"][STRUCTURE]["status"] == "HOLD"


def test_live_incidence_indexes_surface_ready_watermarks_while_keeping_b3_hold(monkeypatch):
    import base64
    from products_b3 import pending
    from signals import products_health as health

    wm_body = json.dumps({
        "state": "READY",
        "mode": "DUAL",
        "source_cut": 4847341,
        "registry_digest": "a" * 64,
        "policy_digest": "b" * 64,
        "parity_digest": "c" * 64,
        "store_generation": "8521516943802915983",
        "index_cuts": {"managed-ai-footprint-v1-products-semantic": {"position": 4847341}},
        "uncovered": [],
    }).encode()
    reply = {
        "ok": True,
        "result": {
            "records": [
                {
                    "key_utf8": "products-incidence/v1/watermark/scope-alpha",
                    "meta": {"version": 4847354},
                    "value": base64.b64encode(wm_body).decode(),
                },
                {
                    "key_utf8": "products-incidence/v1/watermark/scope-building",
                    "meta": {"version": 4847355},
                    "value": base64.b64encode(json.dumps({"state": "BUILDING"}).encode()).decode(),
                },
            ]
        },
    }
    monkeypatch.setattr(health, "_run", lambda *a, **kw: json.dumps(reply).encode())
    indexes = health.live_incidence_indexes("http://127.0.0.1:18421")
    assert list(indexes) == ["scope-alpha"]
    assert indexes["scope-alpha"]["mode"] == "DUAL"
    assert indexes["scope-alpha"]["version"] == 4847354
    assert indexes["scope-alpha"]["source_cut"] == 4847341
    held_b3 = pending(dict(base="a" * 40, epoch=48), indexes=indexes)
    assert held_b3["use_status"] == "HOLD"
    assert held_b3["indexes"] == indexes
    assert all(sig["status"] == "HOLD" for sig in held_b3["signals"].values())


def test_route_health_normalizes_constituent_peer_editions():
    from signals import products_health as health

    products_binding = json.loads((ROOT / "bindings/binding.json").read_bytes())
    flow = health._flow(products_binding)
    by_route = {r["route"]: r for r in flow["receivers"]}

    for src, target, native_predicates, constituent_predicates in (
        (
            "presentation",
            "presentation-probe-finding",
            ["enforces-invariant"],
            ["presentation.binds/1", "presentation.makes_available/1",
             "presentation.transitions/1", "presentation.conserves/1"],
        ),
        (
            "writing",
            "writing-composition-proof",
            ["writing.composition-preview", "writing.prose-verified"],
            ["writing.grounds/1", "writing.composes/1",
             "writing.reads/1", "writing.revises/1"],
        ),
    ):
        rcv = by_route[f"{src}-to-products"]
        sender = {
            "domain": src,
            "edition": f"{src}-constituents-1",
            "ports": {
                "propose": {
                    "capabilities": [{
                        "contract": "graph-flow/v1",
                        "boundary": "Integration",
                        "emissions": [{
                            "source": "prediction",
                            "outcome": "Clear",
                            "destination": "integration",
                            "route": {
                                "id": f"{src}-to-products",
                                "ordinal": 0,
                                "kind": "graph-to-graph",
                                "from": {
                                    "graph": src, "group": "publish", "role": "producer",
                                    "purpose": target, "members": [target, f"{target}-evidence"],
                                },
                                "to": rcv["port"],
                                "origin": src,
                                "forecaster": f"{src}-forecaster",
                                "reasoning": src,
                                "wake": "verify-product-claims",
                                "projection": [target, f"{target}-evidence"],
                                "omissions": [],
                                "obligations": rcv["obligations"],
                                "sensors": ["publication-pin", "evidence-pin"],
                                "due": 64,
                                "cost": 1,
                            },
                        }],
                        "receivers": [],
                    }]
                },
                "publish": {
                    "contract": "publication-intent/1",
                    "effects": ["guarded-commit-by-receiver"],
                    "entry": "bindings/publish.py:project",
                    "targets": [target, f"{src}-assertion"],
                },
                "evidence": {
                    "contract": "evidence-verdict/1",
                    "effects": ["pure"],
                    "entry": "bindings/evidence.py:verify",
                    "predicates": [*native_predicates, *constituent_predicates],
                },
            },
        }
        report = health.route_health(sender, products_binding, target, "verify-product-claims")
        assert report["publication"] is True, src
        assert report["evidence"] is True, src
        assert report["offered"] is True, src
        assert report["reconciled"] is True, src
