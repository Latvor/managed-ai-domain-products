import copy
import json
import unittest
from pathlib import Path

from windrow_tenant import WINDROW

from products_goal_affordance import objective_affordance_smells, objective_handoff_report
from products_signed_out_gate import ViewportClass

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "landing-competence"
APEX = (EXAMPLES / "objective-affordance-apex.html").read_text(encoding="utf-8")
TRIAL = json.loads((EXAMPLES / "objective-handoff-trial.json").read_text(encoding="utf-8"))
FORM = (
    '<form action="/goals"><label for="goal">Your goal</label>'
    '<input id="goal" type="text" data-goal placeholder="Draft a plan"><button type="submit">Start</button></form>'
)
EXAMPLE = '<button type="button" data-example="Draft a plan" aria-controls="goal" data-capability="planning">Draft a plan</button>'
FIGURE = (
    '<figure data-illustration><svg aria-hidden="true"><text>Draft a plan</text></svg>'
    "<figcaption>Illustration of a handed-off goal</figcaption></figure>"
)


def page(*parts):
    return "<!doctype html><html><body><main>" + "".join(parts) + "</main></body></html>"


def codes(markup, **options):
    return sorted({s.code for s in objective_affordance_smells(markup, **options)})


class GoalAffordanceTest(unittest.TestCase):
    def test_example_apex_passes(self):
        self.assertEqual(objective_affordance_smells(APEX, live_routes=["/goals"], live_capabilities=["planning"]), ())
        self.assertEqual(codes(page(FORM, EXAMPLE, FIGURE)), [])

    def test_there_is_exactly_one_goal_field(self):
        self.assertEqual(codes(page("<p>Say what you want.</p>")), ["objective-field-missing"])
        second = FORM.replace('"goal"', '"goal-2"')
        self.assertEqual(codes(page(FORM, second)), ["objective-field-ambiguous"])
        self.assertEqual(codes(page(FORM.replace(" data-goal", ""))), ["objective-field-missing"])
        hidden = FORM.replace("<form", '<form hidden')
        self.assertEqual(codes(page(hidden)), ["objective-field-missing"])

    def test_the_goal_field_is_a_named_keyboard_handoff(self):
        unnamed = FORM.replace('<label for="goal">Your goal</label>', "")
        self.assertEqual(codes(page(unnamed)), ["objective-field-unnamed"])
        self.assertEqual(codes(page(FORM.replace("data-goal", 'data-goal tabindex="-1"'))), ["objective-not-keyboard-operable"])
        self.assertEqual(codes(page(FORM.replace('<button type="submit">Start</button>', ""))), ["objective-submit-missing"])
        self.assertEqual(codes(page(FORM.replace('<button type="submit">', '<button type="submit" disabled>'))), ["objective-submit-missing"])
        self.assertEqual(codes(page(FORM.replace(' action="/goals"', ""))), ["objective-handoff-missing"])
        handoff = FORM.replace(' action="/goals"', "").replace("data-goal", 'data-handoff="/goals" data-goal')
        self.assertEqual(codes(page(handoff), live_routes=["/goals"]), [])
        self.assertEqual(codes(page(FORM), live_routes=["/plans"]), ["objective-handoff-dead"])
        self.assertEqual(codes(page(FORM.replace('action="/goals"', 'action="https://app.example/goals?x=1"')), live_routes=["/goals"]), [])

    def test_a_disabled_or_fake_goal_input_is_a_dead_prompt(self):
        self.assertEqual(codes(page(FORM.replace("data-goal", "data-goal disabled"))), ["dead-objective-prompt"])
        self.assertEqual(codes(page(FORM.replace("data-goal", "data-goal readonly"))), ["dead-objective-prompt"])
        fake = '<div class="hero-prompt">Type your goal and press Enter</div>'
        self.assertEqual(codes(page(FORM, fake)), ["dead-objective-prompt"])
        self.assertEqual(codes(page(FORM, '<div placeholder="Ask anything"></div>')), ["dead-objective-prompt"])
        self.assertEqual(codes(page(FORM, '<label class="prompt-label">Describe your goal</label>')), [])

    def test_a_preserved_example_shows_what_it_hands_off(self):
        self.assertEqual(codes(page(FORM, EXAMPLE.replace(">Draft a plan<", ">Try it<"))), ["example-text-mismatch"])
        self.assertEqual(codes(page(FORM, EXAMPLE.replace(' aria-controls="goal"', ""))), ["example-unbound"])
        bound = EXAMPLE.replace('aria-controls="goal"', 'data-fills="goal"')
        self.assertEqual(codes(page(FORM, bound)), [])
        span = '<span data-example="Draft a plan">Draft a plan</span>'
        self.assertEqual(codes(page(FORM, span)), ["dead-objective-prompt"])

    def test_examples_need_live_capabilities(self):
        self.assertEqual(codes(page(FORM, EXAMPLE), live_capabilities=["planning"]), [])
        self.assertEqual(codes(page(FORM, EXAMPLE), live_capabilities=["writing"]), ["example-capability-not-live"])
        bare = EXAMPLE.replace(' data-capability="planning"', "")
        self.assertEqual(codes(page(FORM, bare), live_capabilities=["planning"]), ["example-capability-unstated"])

    def test_a_static_illustration_is_clearly_static(self):
        self.assertEqual(codes(page(FORM, FIGURE.replace("</svg>", '</svg><button type="button">Go</button>'))), ["illustration-interactive"])
        self.assertEqual(codes(page(FORM, FIGURE.replace("<figure data-illustration>", '<figure data-illustration tabindex="0">'))), ["illustration-interactive"])
        self.assertEqual(codes(page(FORM, FIGURE.replace("<figcaption>Illustration of a handed-off goal</figcaption>", ""))), ["illustration-unlabelled"])
        self.assertEqual(codes(page(FORM, FIGURE.replace("Draft a plan</text>", "Type your goal|</text>"))), ["illustration-mimics-input"])
        self.assertEqual(codes(page(FORM, FIGURE.replace("<text>", '<text class="caret-blink">'))), ["illustration-mimics-input"])
        styled = FIGURE.replace("<figure data-illustration>", '<figure data-illustration style="cursor: text">')
        self.assertEqual(codes(page(FORM, styled)), ["illustration-mimics-input"])
        pictured = '<img src="/hero.svg" class="composer-shot" alt="">'
        self.assertEqual(codes(page(FORM, pictured)), ["illustration-unlabelled"])
        self.assertEqual(codes(page(FORM, '<img src="/team.jpg" alt="">')), [])

    def test_the_tenant_canvas_intent_float_holds_the_goal_field(self):
        canvas = WINDROW.require_canvas()
        floating = (
            f'<div class="{canvas.intent_float}"><form action="/goals"><label for="intent">Goal</label>'
            '<input id="intent" type="text"><button type="submit">Go</button></form></div>'
        )
        self.assertEqual(codes(page(floating)), ["objective-field-missing"])
        self.assertEqual(codes(page(floating), context=WINDROW), [])


class GoalHandoffTrialTest(unittest.TestCase):
    def test_example_trial_counts_wrong_first_activations_and_keeps_the_faster_route(self):
        report = objective_handoff_report(TRIAL)
        self.assertEqual([s.code for s in report.smells], ["illustration-activated"])
        mobile = report.result("mobile", "type-goal")
        self.assertEqual((mobile.wrong_first, mobile.illustration_first, mobile.recovered), (1, 1, 2))
        self.assertEqual(report.result("desktop", "use-example").median_ms, 9000.0)
        self.assertEqual(report.result("mobile", "use-example").median_ms, 12350.0)
        self.assertEqual(report.kept_route, "use-example")

    def test_an_inaccurate_route_is_not_kept_even_when_faster(self):
        trial = copy.deepcopy(TRIAL)
        for session in trial["sessions"]:
            if session["participant"] == "p08":
                session["result"] = "Launch plan"
        report = objective_handoff_report(trial)
        self.assertEqual(report.result("mobile", "use-example").accuracy, 0.5)
        self.assertEqual(report.kept_route, "type-goal")
        self.assertEqual(objective_handoff_report(trial, min_accuracy=0.5).kept_route, "use-example")

    def test_the_example_is_preserved_into_the_handoff(self):
        trial = copy.deepcopy(TRIAL)
        trial["sessions"][2]["handoff_goal"] = "Draft a launch"
        self.assertIn("example-not-preserved", {s.code for s in objective_handoff_report(trial).smells})

    def test_both_widths_are_covered_and_keyboard_operable(self):
        trial = copy.deepcopy(TRIAL)
        trial["sessions"] = [s for s in trial["sessions"] if s["viewport"]["name"] == "desktop"]
        report = objective_handoff_report(trial)
        self.assertEqual(sorted({s.code for s in report.smells}), ["no-accurate-route", "objective-not-keyboard-operable", "viewport-uncovered"])
        self.assertIsNone(report.kept_route)
        trial = copy.deepcopy(TRIAL)
        for session in trial["sessions"]:
            if session["viewport"]["name"] == "mobile":
                session["input"] = "pointer"
        details = [s.detail for s in objective_handoff_report(trial).smells if s.code == "objective-not-keyboard-operable"]
        self.assertEqual(details, ["mobile: no keyboard session recovered the named result"])

    def test_sessions_are_read_strictly(self):
        trial = copy.deepcopy(TRIAL)
        trial["sessions"][0]["viewport"]["width"] = 700
        trial["sessions"][1]["activations"] = [{"target": "banner"}]
        found = sorted(s.code for s in objective_handoff_report(trial).smells)
        self.assertEqual(found, ["illustration-activated", "trial-invalid", "viewport-mislabeled", "viewport-uncovered"])
        self.assertEqual([s.code for s in objective_handoff_report({"format": "x"}).smells], ["trial-invalid"])
        bad = {**TRIAL, "routes": {"type-goal": "illustration"}}
        self.assertEqual([s.code for s in objective_handoff_report(bad).smells], ["trial-invalid"])
        with self.assertRaises(ValueError):
            objective_handoff_report(TRIAL, viewports=())

    def test_viewports_are_the_callers(self):
        report = objective_handoff_report(TRIAL, viewports=(ViewportClass("desktop", min_width=1024),))
        self.assertEqual([r.viewport for r in report.results], ["desktop", "desktop"])
        self.assertEqual(report.smells, ())
        self.assertEqual(report.kept_route, "use-example")


if __name__ == "__main__":
    unittest.main()
