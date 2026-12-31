"""Independent oracle and context overlay regressions; tenant literals are fixture data only."""

from copy import deepcopy
from hashlib import sha256
import json
import unittest

from synthetic_fixture_data import CONTACT_RECIPIENT, ELSEWHERE_RECIPIENT, PILOT_RECIPIENT, WRONG_RECIPIENT
from dataclasses import replace

from products_surface_oracle import (
    CELL_FORMAT, INTENT_FORMAT, INVENTORY_FORMAT, PROFILE_FORMAT, ContextProfile, Limit,
    Objective, RecordPin, SurfaceOracleError, build_goal, compare_context, evaluate_context,
    matches_terminal,
)


TENANTS = (
    {"id": "a", "maker": "Oulipoly", "provider": "Google", "recipient": PILOT_RECIPIENT,
     "email": "Email", "password": "Password", "submit": "Sign in",
     "signup": "Create account", "reset": "Reset password", "draft": "Request pilot access"},
    {"id": "b", "maker": "Maison Étoile", "provider": "Orchard", "recipient": CONTACT_RECIPIENT,
     "email": "Courriel", "password": "Mot de passe", "submit": "Entrer",
     "signup": "Inscription", "reset": "Récupérer", "draft": "Demander un essai"},
)
ALL = ("maker", "credentials", "provider", "signup", "reset", "draft")
FLOORS = tuple(Limit(metric, "ge", 1) for metric in ("discoverability", "recall", "precision"))
CONTROL_LIMITS = (
    Limit("steps_to_goal", "le", 1), Limit("context_switches", "le", 0),
    Limit("discoverability", "ge", 1), Limit("cognitive_load", "le", 1),
    Limit("recall", "ge", 1), Limit("precision", "ge", 1),
    Limit("decision_latency_ms", "le", 1000), Limit("decision_turns", "le", 1),
    Limit("time_to_understanding_ms", "le", 500),
)
CASES = {
    "H1": (("credentials",), CONTROL_LIMITS[:2]),
    "H2": (("draft",), CONTROL_LIMITS[:1]),
    "H4": (("credentials", "provider", "signup", "reset"), (FLOORS[0], FLOORS[1])),
    "H4-brand": (("maker",), (FLOORS[0], FLOORS[1])),
    "H5": (("provider",), (FLOORS[2],)),
    "C1": (ALL, CONTROL_LIMITS),
    "D1": (("draft",), CONTROL_LIMITS),
}


def pin(doc, name, tenant="a"):
    body = json.dumps(doc, ensure_ascii=False, sort_keys=True).encode()
    return RecordPin(tenant, name, 1, sha256(body).hexdigest(), body)


def documents(case, tenant=TENANTS[0], *, all_devices=False):
    """Reference policy and independent scripted observations for one challenge."""
    prefix = tenant["id"]
    item = lambda name: f"{prefix}:{name}"
    target = lambda name: f"/{prefix}/{name}"
    maker, provider, recipient = tenant["maker"], tenant["provider"], tenant["recipient"]
    expected = {
        "maker": {"painted_text": maker},
        "credentials": {"username_type": "email", "secret_type": "password",
                        "username_label": tenant["email"], "secret_label": tenant["password"],
                        "submit_label": tenant["submit"], "form": True},
        "provider": {"provider": provider, "challenge": True},
        "signup": {"account_create": True, "label": tenant["signup"]},
        "reset": {"password_reset": True, "label": tenant["reset"]},
        "draft": {"recipient": recipient, "label": tenant["draft"], "subject": tenant["draft"],
                  "body": "I want to evaluate this service.", "sent": False},
        "optional-help": {"help": True},
        "irrelevant": {"advertisement": True},
    }
    observed = {
        "maker": {"painted_text": maker},
        "credentials": {"username_type": "email", "secret_type": "password",
                        "username_label": tenant["email"], "secret_label": tenant["password"],
                        "submit_label": tenant["submit"], "form": True},
        "provider": {"provider": provider, "challenge": True},
        "signup": {"account_create": True, "label": tenant["signup"]},
        "reset": {"password_reset": True, "label": tenant["reset"]},
        "draft": {"recipient": recipient, "label": tenant["draft"], "subject": tenant["draft"],
                  "body": "I want to evaluate this service.", "sent": False},
        "optional-help": {"help": True},
    }
    modal = {"credentials", "provider", "signup", "reset", "optional-help"}
    rows = [{"item": item(name), "target": target(name), "facts": facts,
             "cells": [item(device + ("-modal" if name in modal else "-entry"))
                       for device in ("desktop", "phone")],
             **({"recognition": {"painted_text": maker}} if name == "maker" else {})}
            for name, facts in expected.items()]
    edition = f"{prefix}-release-v1"
    cell_names = ["desktop-entry", "desktop-modal", "phone-entry", "phone-modal"]
    required, limits = CASES[case]
    goal = ("authenticated" if case == "C1" else "draft-open" if case == "D1" else "done")
    objective_fact = ({"authenticated": True} if case in ("H1", "C1") else
                 dict(expected["draft"]) if case in ("H2", "D1") else {"completed": True})
    inventory = {"format": INVENTORY_FORMAT, "edition": edition, "items": rows,
                 "terminals": [{"id": item(goal), "facts": objective_fact},
                               {"id": item("correct"), "facts": {"prediction": target(required[0])}}],
                 "cells": [item(name) for name in cell_names]}
    inv = pin(inventory, "inventory", prefix)
    expected_cells = (cell_names if all_devices else
                      (["desktop-entry", "desktop-modal"] if case == "C1" else
                       ["desktop-modal"] if set(required) <= modal else ["desktop-entry"]))
    intent = {"format": INTENT_FORMAT, "edition": edition, "inventory_sha256": inv.sha256,
              "required": [item(name) for name in required], "first": [item(name) for name in required],
              "optional": [], "goal": item(goal), "answer": item("correct"), "unit": "words",
              "unit_budget": 120, "limits": [limit.wire() for limit in limits],
              "cells": [item(name) for name in expected_cells]}

    def slot(name):
        return {"slot": item(f"slot-{name}"), "item": item(name), "target": target(name),
                "first": case not in ("H1", "H2"), "recognizable": True, "edition_ok": True,
                "reachable": True, "http": None, "witness": item(f"receipt-{name}"),
                "painted": True, "facts": observed[name]}

    shown = ("provider",) if case == "H4" else required
    offers = [slot(name) for name in shown]
    if case == "H4-brand":
        # An accessible-only name is not a painted wordmark.
        offers[0].update(painted=False, facts={"accessible_name": maker})
    if case == "H5":
        offers[0].update(http=404, reachable=False, target=None, facts={"provider": provider})
    cells = []
    for cell in expected_cells:
        is_modal = cell.endswith("modal")
        slots = [offer for offer, name in zip(offers, shown) if (name in modal) == is_modal]
        # In the all-device case each viewport has an independent captured slot.
        cells.append({"format": CELL_FORMAT, "edition": edition, "inventory_sha256": inv.sha256,
                      "cell": item(cell), "first_complete": True, "inventory_complete": True,
                      "slots": deepcopy(slots)})
    return inventory, intent, cells


def compile_documents(inventory, intent, cells, *, rebind=True):
    tenant = inventory["edition"][0]
    edition_pin = pin(inventory, "inventory", tenant)
    if rebind:
        intent = {**intent, "inventory_sha256": edition_pin.sha256}
        cells = [{**cell, "inventory_sha256": edition_pin.sha256} for cell in cells]
    return build_goal(edition_pin, pin(intent, "intent", tenant),
                      [pin(cell, f"capture-{index}", tenant) for index, cell in enumerate(cells)])


def trial(case, tenant=TENANTS[0]):
    """Materialize normalized trials for replay in the independent scorer."""
    case_docs = documents(case, tenant)
    oracle, bindings = compile_documents(*case_docs)
    first_goal = {"id": "submit", "t": 800}
    actions = ([{"id": "choose-email", "t": 80}, first_goal] if case == "H1" else
               [{"id": "open-pricing", "t": 90}, {"id": "compose", "t": 800}] if case == "H2" else
               [{"id": "inline-submit" if case == "C1" else "compose" if case == "D1" else "submit",
                 "t": 800}])
    contexts = ([{"t": 110, "context": "credential-page"}] if case == "H1" else
                [{"t": 110, "context": "pricing"}] if case == "H2" else [])
    boundary = {"t": 0, "quantity": 24, "symbols": 0, "undefined": 0, "area_px2": None,
                "contrast": None, "glyphs": None, "labels": None, "legends": None, "witness": "inventory"}
    if case == "C1":
        boundary.update(area_px2=329160, contrast=6, glyphs=98, labels=5, legends=0, symbols=6)
    return {"kind": "human_ui", "actor": "human", "edition": bindings["edition"], "oracle": oracle,
            "end_ms": 800, "initial_context": "entry", "actions": actions, "contexts": contexts,
            "turns": [{"id": "one", "t": 0}], "offers": bindings["offers"], "boundaries": [boundary],
            "lookups": [], "probes": [] if case == "H5" else [
                {"t": 300, "kind": "understanding", "response": oracle["answer"], "witness": "observer"},
                {"t": 800, "kind": "goal", "response": oracle["goal"], "witness": "observer"},
            ], "phases": None if case == "H5" else [{"start": 0, "end": 300, "kind": "interpret"}],
            "usage": None, "complete": {**bindings["complete"], **dict.fromkeys(
                ("actions", "boundaries", "contexts", "lookups", "turns"), True)}}


class IndependentOracleTest(unittest.TestCase):
    def test_every_fixture_is_identical_under_id_bijection(self):
        # Only opaque IDs survive into the trial. All literal semantic evidence
        # is checked against independent policy before normalization.
        for case in CASES:
            with self.subTest(case=case):
                a, b = (trial(case, tenant) for tenant in TENANTS)
                left = json.dumps(a, sort_keys=True)
                right = json.dumps(b, sort_keys=True)
                self.assertEqual(left.replace("a:", "b:").replace("/a/", "/b/").replace(
                    "a-release-v1", "b-release-v1"), right)
                self.assertEqual(a["oracle"]["limits"], [x.wire() for x in CASES[case][1]])

    def test_oracle_never_learns_from_shown_offers(self):
        inventory, intent, cells = documents("H4")
        oracle, bindings = compile_documents(inventory, intent, cells)
        self.assertEqual(len(oracle["required"]), 4)
        self.assertEqual(len(oracle["first"]), 4)
        self.assertEqual(len(bindings["offers"]), 1)
        self.assertEqual(bindings["offers"][0]["item"], "a:provider")
        self.assertEqual(oracle, compile_documents(inventory, intent, [])[0])

    def test_invalid_scope_and_edition_rejected(self):
        for updates in ({"required": []}, {"first": []}, {"first": ["a:irrelevant"]},
                        {"goal": "unbound"}, {"answer": "unbound"}, {"required": ["unbound"]},
                        {"optional": ["a:credentials"]}, {"cells": ["unknown"]}):
            with self.subTest(updates=updates):
                inventory, intent, cells = documents("H1")
                intent.update(updates)
                with self.assertRaises(SurfaceOracleError):
                    compile_documents(inventory, intent, cells)
        inventory, intent, cells = documents("H1")
        cells[0]["edition"] = "unknown"
        with self.assertRaisesRegex(SurfaceOracleError, "unknown inventory edition"):
            compile_documents(inventory, intent, cells)
        inventory, intent, cells = documents("H1")
        cells[0]["inventory_sha256"] = "0" * 64
        with self.assertRaisesRegex(SurfaceOracleError, "unknown inventory edition"):
            compile_documents(inventory, intent, cells, rebind=False)

    def test_duplicate_slot_and_cell_rejected_even_hidden(self):
        inventory, intent, cells = documents("H4-brand")
        cells[0]["slots"].append(deepcopy(cells[0]["slots"][0]))
        with self.assertRaisesRegex(SurfaceOracleError, "duplicate slot"):
            compile_documents(inventory, intent, cells)
        inventory, intent, cells = documents("H4")
        with self.assertRaisesRegex(SurfaceOracleError, "duplicate cell"):
            compile_documents(inventory, intent, cells + cells)

    def test_omitted_phone_or_modal_cells_hold(self):
        inventory, intent, cells = documents("C1", all_devices=True)
        oracle, complete = compile_documents(inventory, intent, cells)
        self.assertEqual(complete["complete"], {"first": True, "inventory": True})
        self.assertEqual(len(complete["offers"]), 12)  # distinct cell-qualified slots
        for omitted in (1, 2, 3):
            with self.subTest(omitted=omitted):
                same, partial = compile_documents(inventory, intent, cells[:omitted] + cells[omitted+1:])
                self.assertEqual(same, oracle)
                self.assertEqual(partial["missing_cells"], [cells[omitted]["cell"]])
                self.assertEqual(partial["complete"], {"first": False, "inventory": False})

    def test_optional_scope_is_explicit_and_independently_resolved(self):
        inventory, intent, cells = documents("H1")
        intent["optional"] = ["a:optional-help"]
        slot = dict(cells[0]["slots"][0], item="a:optional-help", slot="help",
                    target="/a/optional-help", facts={"help": True})
        cells[0]["slots"].append(slot)
        oracle, bindings = compile_documents(inventory, intent, cells)
        self.assertEqual(oracle["allowed"]["a:optional-help"], "/a/optional-help")
        self.assertNotIn("a:optional-help", oracle["required"])
        offer = bindings["offers"][-1]
        self.assertTrue(offer["reachable"])
        self.assertEqual(bindings["slots"][offer["slot"]]["policy"], bindings["inventory"])
        slot["facts"] = {"help": False}
        self.assertIs(compile_documents(inventory, intent, cells)[1]["offers"][-1]["reachable"], False)
        slot["facts"] = {}
        self.assertIsNone(compile_documents(inventory, intent, cells)[1]["offers"][-1]["reachable"])
        # A policy item not explicitly permitted by the intent remains irrelevant.
        slot.update(item="a:irrelevant", target="/a/irrelevant", facts={"advertisement": True})
        oracle, bindings = compile_documents(inventory, intent, cells)
        self.assertNotIn("a:irrelevant", oracle["allowed"])
        self.assertEqual(bindings["offers"][-1]["item"], "a:irrelevant")

    def test_literal_maker_form_flows_and_draft_are_independent(self):
        for tenant in TENANTS:
            inventory, intent, cells = documents("C1", tenant)
            oracle, bindings = compile_documents(inventory, intent, cells)
            self.assertEqual(len(bindings["offers"]), 6)
            self.assertTrue(all(offer["reachable"] for offer in bindings["offers"]))
            self.assertTrue(matches_terminal(bindings, "goal", {"authenticated": True}))
            self.assertFalse(matches_terminal(bindings, "goal", {"authenticated": False}))
            self.assertIsNone(matches_terminal(bindings, "goal", {}))
            changes = {"maker": {"painted_text": "other maker"}, "credentials": {"form": False},
                       "provider": {"challenge": False}, "signup": {"account_create": False},
                       "reset": {"password_reset": False}, "draft": {"recipient": WRONG_RECIPIENT}}
            for cell in cells:
                for slot in cell["slots"]:
                    name = slot["item"].split(":")[1]
                    slot["facts"].update(changes[name])
            same, wrong = compile_documents(inventory, intent, cells)
            self.assertEqual(same, oracle)
            self.assertTrue(all(offer["reachable"] is False for offer in wrong["offers"]))
            self.assertFalse(wrong["offers"][0]["recognizable"])  # wrong literal wordmark

            inv, draft, captures = documents("D1", tenant)
            _, proofs = compile_documents(inv, draft, captures)
            facts = dict(captures[0]["slots"][0]["facts"])
            self.assertTrue(matches_terminal(proofs, "goal", facts))
            self.assertFalse(matches_terminal(proofs, "goal", {**facts, "sent": True}))
            self.assertFalse(matches_terminal(proofs, "goal", {**facts, "recipient": ELSEWHERE_RECIPIENT}))

    def test_wrong_cell_and_missing_recognition_do_not_pass(self):
        inventory, intent, cells = documents("C1")
        offer = cells[0]["slots"].pop(0)
        cells[1]["slots"].append(offer)
        _, bindings = compile_documents(inventory, intent, cells)
        self.assertFalse(bindings["offers"][-1]["recognizable"])
        self.assertFalse(bindings["offers"][-1]["reachable"])

        inventory, intent, cells = documents("H4-brand")
        cells[0]["slots"][0]["painted"] = True
        _, bindings = compile_documents(inventory, intent, cells)
        self.assertFalse(bindings["complete"]["first"])
        self.assertIsNone(bindings["offers"][0]["reachable"])

    def test_phone_specific_items_cannot_be_satisfied_by_desktop(self):
        inventory, intent, cells = documents("C1", all_devices=True)
        intent["required"].append("a:phone-credentials")
        intent["first"].append("a:phone-credentials")
        credential = next(row for row in inventory["items"] if row["item"] == "a:credentials")
        inventory["items"].append({**credential, "item": "a:phone-credentials",
                                   "cells": ["a:phone-modal"]})
        for slot in cells[3]["slots"]:
            if slot["item"] == "a:credentials":
                slot["item"] = "a:phone-credentials"
        oracle, bindings = compile_documents(inventory, intent, cells)
        self.assertIn("a:phone-credentials", oracle["required"])
        self.assertIn("a:phone-credentials", [o["item"] for o in bindings["offers"]])
        cells[3]["slots"] = [s for s in cells[3]["slots"] if s["item"] != "a:phone-credentials"]
        oracle, bindings = compile_documents(inventory, intent, cells)
        self.assertIn("a:phone-credentials", oracle["required"])
        self.assertNotIn("a:phone-credentials", [o["item"] for o in bindings["offers"]])
        self.assertEqual(bindings["complete"], {"first": True, "inventory": True})

    def test_pin_custody_and_partial_observations(self):
        inventory, intent, cells = documents("H1")
        source = pin(inventory, "inventory")
        with self.assertRaisesRegex(SurfaceOracleError, "changed record bytes"):
            replace(source, body=source.body + b" ")
        cells[0]["first_complete"] = False
        cells[0]["slots"][0]["facts"].pop("form")
        _, bindings = compile_documents(inventory, intent, cells)
        self.assertFalse(bindings["complete"]["first"])
        self.assertIsNone(bindings["offers"][0]["reachable"])

    def test_known_wrong_target_and_404_never_become_valid(self):
        _, bindings = compile_documents(*documents("H5"))
        self.assertEqual(bindings["offers"][0]["http"], 404)
        self.assertIs(bindings["offers"][0]["reachable"], False)
        inventory, intent, cells = documents("H1")
        cells[0]["slots"][0].update(target="/wrong", http=200)
        oracle, bindings = compile_documents(inventory, intent, cells)
        self.assertNotEqual(bindings["offers"][0]["target"], oracle["allowed"]["a:credentials"])


def profile(name, steps_weight, load_weight):
    return ContextProfile(name, 1, FLOORS, (
        Objective("steps_to_goal", steps_weight, 1),
        Objective("cognitive_load", load_weight, 1),
    ))


def score(steps=1, load=1, **metrics):
    # A frozen common-score projection. Additional metric values are taken
    # directly from the common evaluator; this overlay does not recompute them.
    return {"metrics": {"steps_to_goal": steps, "cognitive_load": load,
                        "discoverability": 1, "recall": 1, "precision": 1, **metrics},
            "censor": {"goal_event": True, "understanding_event": True},
            "checks": [{"metric": "steps_to_goal", "op": "le", "value": 1,
                        "status": "pass" if steps <= 1 else "fail"}],
            "verdict": "pass" if steps <= 1 else "fail"}


class ContextObjectiveTest(unittest.TestCase):
    def test_tradeoff_changes_preference_by_context_not_dominance(self):
        old = score(steps=1, load=4)
        new = score(steps=2, load=1)
        frozen = deepcopy(new)
        landing = compare_context(old, new, profile("landing", 1, 3))
        auth = compare_context(old, new, profile("auth", 10, 1))
        self.assertEqual((landing["relation"], landing["preferred"]), ("tradeoff", "candidate"))
        self.assertEqual((auth["relation"], auth["preferred"]), ("tradeoff", "baseline"))
        self.assertEqual(new, frozen)  # fixture limit/verdict still exact; neither rewritten nor used as utility

    def test_deep_agent_tradeoff_uses_native_time_token_and_depth_coordinates(self):
        deep = ContextProfile("deep-agent", 7, FLOORS, (
            Objective("symbol_lookup_depth", 3, 1), Objective("token_cognitive_load", 2, 512),
            Objective("interpretation_time_ms", 1, 1000), Objective("time_to_understanding_ms", 1, 1000),
        ))
        base = score(symbol_lookup_depth=3, token_cognitive_load=240,
                     interpretation_time_ms=100, time_to_understanding_ms=300)
        candidate = score(symbol_lookup_depth=1, token_cognitive_load=900,
                          interpretation_time_ms=200, time_to_understanding_ms=400)
        assessed = compare_context(base, candidate, ContextProfile.read(deep.wire()))
        self.assertEqual(assessed["relation"], "tradeoff")
        self.assertEqual(assessed["preferred"], "candidate")
        self.assertEqual(assessed["candidate"]["coordinates"]["token_cognitive_load"], -900/512)
        self.assertEqual(assessed["candidate"]["coordinates"]["time_to_understanding_ms"], -.4)

    def test_hard_floors_are_noncompensatory_and_unknown_holds(self):
        p = profile("auth", 100, 100)
        before = score(steps=9, load=9)
        for metric, value in (("precision", .99), ("recall", .75), ("discoverability", .25)):
            with self.subTest(metric=metric):
                after = score(steps=0, load=0, **{metric: value})
                result = compare_context(before, after, p)
                self.assertEqual(result["relation"], "baseline_only_feasible")
                self.assertIsNone(result["candidate"]["utility"])
        unknown = score(precision=None)
        self.assertEqual(compare_context(before, unknown, p)["relation"], "held")
        self.assertIsNone(evaluate_context(score(cognitive_load=None), p)["utility"])
        censored = score()
        censored["censor"]["understanding_event"] = False
        self.assertEqual(evaluate_context(censored, p)["status"], "unknown")

    def test_pareto_is_directional_and_rejects_invalid_profiles(self):
        p = profile("landing", 1, 1)
        self.assertEqual(compare_context(score(2, 2), score(1, 2), p)["relation"], "candidate_dominates")
        self.assertEqual(compare_context(score(1, 2), score(2, 2), p)["relation"], "baseline_dominates")
        self.assertEqual(compare_context(score(), score(), p)["relation"], "equivalent")
        for change in ({"version": 0}, {"format": "wrong"}, {"hard_floors": FLOORS[:2]},
                       {"hard_floors": FLOORS[:2] + (Limit("precision", "ge", .99),)},
                       {"objectives": (Objective("steps_to_goal", 1, 1),) * 2}):
            with self.subTest(change=change), self.assertRaises(SurfaceOracleError):
                replace(p, **change)
        with self.assertRaises(SurfaceOracleError):
            Objective("steps_to_goal", float("nan"), 1)
        with self.assertRaises(SurfaceOracleError):
            Objective("steps_to_goal", 1, 0)

    def test_additional_hard_floor_rejects_exceeded_censored_time(self):
        p = replace(profile("auth", 1, 1), hard_floors=FLOORS + (Limit("decision_latency_ms", "le", 500),))
        late = score(decision_latency_ms=None)
        late["censor"].update(goal_event=False, goal_followup_ms=600)
        self.assertEqual(evaluate_context(late, p)["status"], "fail")
        late["censor"]["goal_followup_ms"] = 400
        self.assertEqual(evaluate_context(late, p)["status"], "unknown")

    def test_http_failure_fact_numeric_equality_ge_floor_check_malformed_score_and_native_pin(self):
        # 1) Numeric fact equality (2.0 == 2) passes, and HTTP >= 400 reconciles reachable to False.
        inv_doc, intent_doc, cells = documents("H1")
        inv_doc["items"][0]["facts"]["columns"] = 2.0
        cells[0]["slots"][0]["facts"]["columns"] = 2
        _, bindings = compile_documents(inv_doc, intent_doc, cells)
        self.assertTrue(bindings["offers"][0]["reachable"])

        # Now set HTTP 404 on that offer with reachable=True -> must become False.
        cells_404 = deepcopy(cells)
        cells_404[0]["slots"][0]["http"] = 404
        cells_404[0]["slots"][0]["reachable"] = True
        _, bindings_404 = compile_documents(inv_doc, intent_doc, cells_404)
        self.assertFalse(bindings_404["offers"][0]["reachable"])

        # 2) ge floor with null metric reuses failing reference check.
        p = profile("auth", 1, 1)
        ge_fail = score(precision=None)
        ge_fail["checks"].append({"metric": "precision", "op": "ge", "value": 1, "status": "fail"})
        self.assertEqual(evaluate_context(ge_fail, p)["status"], "fail")

        # 3) Malformed scores raise SurfaceOracleError (not KeyError; no all() short-circuit).
        for bad_score in (
            {"metrics": score()["metrics"]},
            {"metrics": score()["metrics"], "censor": {"goal_event": True}},
            {"metrics": score()["metrics"], "censor": {"goal_event": False, "understanding_event": "yes"}},
        ):
            with self.subTest(bad_score=bad_score), self.assertRaises(SurfaceOracleError):
                evaluate_context(bad_score, p)

        # 4) RecordPin accepts native g60-agent-system/0.1 sealed sha256.
        from managed_ai_information.store.domain_api import seal_record_envelope
        inv_env = {
            "format": "g60-agent-system/0.1", "id": "inv-native", "revision": 1, "active": True,
            "kind": "products-surface-inventory", "content": inv_doc,
        }
        inv_raw = seal_record_envelope(inv_env)
        inv_sealed_sha = json.loads(inv_raw)["sha256"]
        native_inv_pin = RecordPin("a", "inv-native", 1, inv_sealed_sha, inv_raw)
        self.assertIs(type(native_inv_pin.body), bytes)
        self.assertEqual(native_inv_pin.body, inv_raw)
        with self.assertRaises(SurfaceOracleError):
            RecordPin("a", "inv-native", 1, inv_sealed_sha, bytearray(inv_raw))
        with self.assertRaises(SurfaceOracleError):
            RecordPin("a", "inv-native", 1, "0" * 64, inv_raw)
        intent_nat = {**deepcopy(intent_doc), "inventory_sha256": inv_sealed_sha}
        cells_nat = [{**deepcopy(c), "inventory_sha256": inv_sealed_sha} for c in cells]
        oracle_out, _ = build_goal(
            native_inv_pin,
            pin(intent_nat, "intent-nat", "a"),
            [pin(c, f"cell-nat-{i}", "a") for i, c in enumerate(cells_nat)],
        )
        self.assertEqual(oracle_out["goal"], intent_nat["goal"])


if __name__ == "__main__":
    unittest.main()
