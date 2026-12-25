"""Contrary workspace cases. All names, work, policies and captures are invented."""

from dataclasses import replace
from unittest import TestCase

from products_policy_ux_gate import PolicyCapture, RadiusFixture, policy_ux_smells
from products_tenant_context import discover_tenant_context
from products_workspace_gate import WorkspaceCapture, WorkspaceFixture, workspace_smells


def capture(markup, viewer="Ada"):
    return WorkspaceCapture("/room", "e1", viewer, markup)


def fixture(item, inline, viewer="Ada", **kwargs):
    return WorkspaceFixture(item, "e1", viewer, inline, **kwargs)


def card(item, body):
    return f'<article data-workspace-item="{item}" data-edition="e1">{body}</article>'


def line(key, text):
    return f'<span data-workspace-field="{key}">{text}</span>'


def codes(view, *fixtures):
    return [s.code for s in workspace_smells(view, fixtures)]


class WorkspaceEvidenceTests(TestCase):
    def test_approval_tracks_server_admission_per_person_and_request(self):
        # Ada holds both roles but requested the second item. Self-signing is forbidden.
        admitted = {"print": {"Ada"}, "bind": {"Ben"}}
        for viewer in ("Ada", "Ben", "Cal"):
            with self.subTest(viewer=viewer):
                rows = []
                markup = ""
                for item, people in admitted.items():
                    eligible = viewer in people
                    rows.append(fixture(item, {"invitation": "Yours to approve" if eligible else None},
                                        viewer, controls={"Approve": eligible},
                                        withheld=() if eligible else ("Yours to approve",)))
                    prompt = line("invitation", "Yours to approve") + "<button>Approve</button>"
                    markup += card(item, prompt if eligible else "Pending")
                self.assertEqual(codes(capture(markup, viewer), *rows), [])
                wrong = markup.replace("Pending", "Yours to approve<button>Approve</button>", 1)
                self.assertEqual(codes(capture(wrong, viewer), *rows),
                                 ["workspace-action-unexpected", "workspace-withheld-copy"])
                if viewer != "Cal":
                    self.assertIn("workspace-action-missing",
                                  codes(capture(markup.replace("<button>", "<button disabled>"), viewer), *rows))

    def test_return_to_same_piece_does_not_establish_draft_recovery(self):
        words = "First line\n  still writing "
        body = (line("retention", "Saved for your next visit") + line("warning", "The price changed")
                + f"<textarea>{words}</textarea><button>Discard</button>")
        row = fixture("cover", {"retention": "Saved for your next visit", "warning": "The price changed"},
                      controls={"Discard": True, "Send": False}, draft=words)
        view = capture(card("cover", body))
        self.assertEqual(codes(view, row), [])
        lost = replace(view, markup=view.markup.replace(words, ""))
        self.assertEqual(codes(lost, row), ["workspace-draft-mismatch"])
        self.assertNotIn("still writing", repr(workspace_smells(lost, [row])))
        no_warning = body.replace(line("warning", "The price changed"), "<button>Send</button>")
        self.assertEqual(codes(capture(card("cover", no_warning)), row),
                         ["workspace-action-unexpected", "workspace-inline-mismatch"])
        self.assertEqual(codes(capture(card("cover", body.replace(words, words.strip()))), row),
                         ["workspace-draft-mismatch"])
        false_save = replace(row, inline={**row.inline, "retention": "Only in this tab"})
        self.assertEqual(codes(lost, false_save), ["workspace-draft-mismatch", "workspace-inline-mismatch"])
        other = fixture("cover", {}, "Ben", draft="")
        self.assertEqual(codes(capture(card("cover", body), "Ben"), other), ["workspace-draft-mismatch"])
        self.assertEqual(codes(capture(card("cover", "<textarea></textarea>"), "Ben"), other), [])
        # An accurate warning before loss does not count as recovery afterwards.
        short = replace(row, inline={"retention": "Only in this tab"}, controls={})
        self.assertEqual(codes(capture(card("cover", line("retention", "Only in this tab")
                                            + "<textarea></textarea>")), short), ["workspace-draft-mismatch"])

    def test_reloaded_history_switches_only_the_human_rows(self):
        history = (card("a", line("origin", "You asked")) + card("b", line("origin", "Ben asked"))
                   + card("c", line("origin", "Automatic dispatch")))
        for viewer in ("Ada", "Ben"):
            rows = [fixture(item, {"origin": "You asked" if sender == viewer else f"{sender} asked"}, viewer)
                    for item, sender in (("a", "Ada"), ("b", "Ben"))]
            rows.append(fixture("c", {"origin": "Automatic dispatch"}, viewer))
            own = history if viewer == "Ada" else history.replace("You", "Ada").replace("Ben", "You")
            self.assertEqual(codes(capture(own, viewer), *rows), [])
            self.assertEqual(len(codes(capture(own.replace("You asked", "Request"), viewer), *rows)), 1)
            all_mine = own.replace("Automatic dispatch", "You asked").replace("Ben asked", "You asked")
            all_mine = all_mine.replace("Ada asked", "You asked")
            self.assertEqual(len(codes(capture(all_mine, viewer), *rows)), 2)

    def test_decision_requires_visible_source_facts_even_when_policy_answers_are_populated(self):
        answers = {"what": "Print 30 proofs", "why": "Over 20 needs a lead", "who": "Ada",
                   "if-yes": "Print today", "if-no": "Keep on hold", "until": "Friday"}
        fence = ('<aside data-policy-component="fence" data-request-id="print" data-edition="e1">'
                 + "".join(f'<p data-policy-answer="{k}">{v}</p>' for k, v in answers.items()) + "</aside>")
        view = capture(f'<main data-policy-component="governance">{fence}</main>')
        row = fixture("print", answers)
        self.assertEqual(codes(view, row), [])
        wrong = view.markup.replace("Over 20", "Over 50")
        ordinary = PolicyCapture(view.route, view.edition, "default", wrong)
        self.assertEqual(policy_ux_smells([ordinary], [], [RadiusFixture("print", "e1", 0, 0)],
                                          context=discover_tenant_context([])), ())
        self.assertEqual(codes(capture(wrong), row), ["workspace-inline-mismatch"])
        private = line("question", "Use blue ink?") + line("effect", "Delays printing")
        gate = fixture("ink", {"question": "Use blue ink?", "effect": "Delays printing"})
        self.assertEqual(codes(capture(card("ink", private)), gate), [])
        closed = "<details><summary>See why</summary>" + private + "</details>"
        self.assertEqual(len(codes(capture(card("ink", closed)), gate)), 2)
        other = fixture("ink", {}, "Ben", withheld=("Use blue ink", "Delays printing"))
        self.assertEqual(codes(capture(card("ink", private), "Ben"), other), ["workspace-withheld-copy"])
        self.assertEqual(codes(capture(card("ink", "Waiting"), "Ben"), other), [])
        leak = '<button aria-label="Use blue ink?">Waiting</button>'
        self.assertEqual(codes(capture(card("ink", leak), "Ben"), other), ["workspace-withheld-copy"])

    def test_settled_line_keeps_its_own_ground_history_and_objection(self):
        row = fixture("trim", {"cut": "Map omitted", "why": "No license"},
                      controls={"History": True, "Object": True})
        actions = "<button>History</button><button>Object</button>"
        reason = line("why", "No license")
        body = line("cut", "Map omitted") + reason + actions
        neighbor = card("open", line("why", "No license") + actions)
        open_row = fixture("open", {"why": "No license"}, controls=row.controls)
        self.assertEqual(codes(capture(card("trim", body) + neighbor), row, open_row), [])
        behind = body.replace(reason, f"<details><summary>Why</summary>{reason}</details>")
        self.assertEqual(codes(capture(card("trim", behind) + neighbor), row, open_row),
                         ["workspace-inline-mismatch"])
        self.assertEqual(len(codes(capture(card("trim", body.replace(actions, "")) + neighbor), row, open_row)), 2)
        changed = capture(card("trim", body.replace("No license", "No room")) + neighbor)
        findings = workspace_smells(changed, [row, open_row])
        self.assertEqual(len(findings), 1)
        self.assertIn("trim", findings[0].detail)

    def test_promise_distinguishes_beneficiary_due_trigger_and_account_from_owner_or_release(self):
        row = fixture("proof", {"owner": "Ada", "recipient": "Ben", "until": "Before printing",
                                "state": "Fulfilled", "account": "Ben received the proof"})
        body = (line("owner", "Ada") + line("recipient", "Ben") + line("until", "Before printing")
                + line("state", "Fulfilled") + line("account", "Ben received the proof"))
        for viewer in ("Ada", "Ben", "Cal"):
            expected = replace(row, viewer_id=viewer)
            self.assertEqual(codes(capture(card("proof", body), viewer), expected), [])
            for old, new in (("Ben", "Ada"), ("Before printing", "Later"), ("Fulfilled", "Released"),
                             ("Ben received the proof", "Done")):
                changed = body.replace(old, new, 1)
                self.assertEqual(codes(capture(card("proof", changed), viewer), expected),
                                 ["workspace-inline-mismatch"])

    def test_owed_to_me_view_follows_recipient_even_when_role_and_trigger_match(self):
        def promised(item, person):
            return card(item, line("recipient", person) + line("until", "At press time"))

        first = fixture("map", {"recipient": "Ada", "until": "At press time"})
        second = replace(first, item_id="key")
        both = promised("map", "Ada") + promised("key", "Ada")
        self.assertEqual(codes(capture(both), first, second), [])
        self.assertEqual(codes(capture(promised("map", "Ada")), first, second), ["workspace-item-missing"])
        # The key is now owed to Ben. Ada still receives the map.
        self.assertEqual(codes(capture(promised("map", "Ada")), first), [])
        moved = fixture("key", {"recipient": "Ben", "until": "At press time"}, "Ben")
        self.assertEqual(codes(capture(promised("key", "Ben"), "Ben"), moved), [])
        self.assertEqual(codes(capture(promised("key", "Ada"), "Ben"), moved), ["workspace-inline-mismatch"])

    def test_known_fact_removes_only_its_question_and_keeps_required_signature(self):
        settled = line("settled", "Paper ordered") + line("next", "Print tomorrow")
        question = line("ask", "Which ink?")
        signature = (line("ask", "Lead must sign") + line("holder", "Ada") + line("waiting", "Ben by noon")
                     + line("no", "Cancel") + line("silence", "Wait") + "<button>Sign</button>")
        ink = fixture("ink", {"settled": "Paper ordered", "next": "Print tomorrow", "ask": "Which ink?"},
                      controls={"Answer": True})
        sign = fixture("order", {"ask": "Lead must sign", "holder": "Ada", "waiting": "Ben by noon",
                                 "no": "Cancel", "silence": "Wait"}, controls={"Sign": True})
        order = card("order", signature)
        question_only = capture(card("ink", settled + question) + order)
        pending = capture(card("ink", settled + question + "<button>Answer</button>") + order)
        known = replace(ink, inline={**ink.inline, "ask": None}, controls={"Answer": False})
        resolved = capture(card("ink", settled) + order)
        self.assertEqual(codes(pending, ink, sign), [])
        self.assertEqual(codes(resolved, known, sign), [])
        self.assertEqual(codes(pending, known, sign),
                         ["workspace-action-unexpected", "workspace-inline-mismatch"])
        self.assertEqual(codes(resolved, ink, sign),
                         ["workspace-action-missing", "workspace-inline-mismatch"])
        self.assertEqual(codes(question_only, known, sign), ["workspace-inline-mismatch"])
        self.assertEqual(codes(question_only, ink, sign), ["workspace-action-missing"])
        self.assertEqual(codes(capture(card("ink", settled)), known, sign), ["workspace-item-missing"])

    def test_bad_or_ambiguous_evidence_never_passes(self):
        row = fixture("print", {"who": "Ada"})
        markup = card("print", line("who", "Ada"))
        for rows in ([], [row, row], [replace(row, viewer_id="Ben")], [replace(row, edition="e0")],
                     [replace(row, inline={})], [replace(row, controls={"Approve": 1})]):
            with self.assertRaises(ValueError):
                codes(capture(markup), *rows)
        self.assertEqual(codes(capture(markup.replace("<span", "<span hidden")), row),
                         ["workspace-inline-mismatch"])
        for bad in (markup * 2, markup.replace("e1", "e0"), card("print", markup)):
            with self.assertRaises(ValueError):
                codes(capture(bad), row)
