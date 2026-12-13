"""Captured DOM controls and single-defect mutations through the public offline gate."""

import unittest
from dataclasses import replace

from products_page_reading import Smell
from products_policy_ux_gate import PolicyCapture, PolicyFixtureError, RadiusFixture, ReceiptFixture, policy_ux_smells
from products_tenant_context import discover_tenant_context

EDITION = "edition-4"
ROUTE = "/canvas/"
REQUEST = "request-a"
RECEIPT = "receipt-a"
OTHER = "receipt-b"
RADIUS = RadiusFixture(REQUEST, EDITION, None, 0)
RECEIPTS = (
    ReceiptFixture(RECEIPT, EDITION, {"action": "verified", "edition": "broken", "day": "pending"}),
    ReceiptFixture(OTHER, EDITION, {"action": "verified", "edition": "verified", "day": "verified"}),
)
UNKNOWN = "We can't see what the destination does next."
ZERO = "0 later steps wait."
NEGATIVE = "We can't verify this record. It may have been changed."
SOURCE = '<code>permit(principal, action, resource);</code><pre>{"effect":"allow"}</pre><p>OWNER_REQUIRED</p>'


def context_for(word):
    # Discover independent vocabularies from hypothetical mounted records, not gate constants.
    def rule(use, words):
        return {"id": use, "kind": "products-copy-rule",
                "content": {"format": "products-copy-rule/1", "use": use, "phrases": [words]}}
    return discover_tenant_context([
        rule("retired-term", ["old", word]),
        rule("internal-vocabulary", ["opaque", word]),
        {"id": "retired-product", "kind": "products-living-product", "content": {
            "format": "products-living-product/1", "product_id": "retired-item",
            "display_name": f"Former item {word}", "status": "retired",
        }},
    ])


def wrap(body, outside=""):
    return f'<main>{outside}<section data-policy-component="governance">{body}</section></main>'


def answer(field, text):
    return f'<dd data-policy-answer="{field}">{text}</dd>'


def fence(*, yes=UNKNOWN, no=ZERO, until="Declines at 18:00.", extra=""):
    return (
        f'<aside data-policy-component="fence" data-request-id="{REQUEST}" data-edition="{EDITION}">'
        '<dl>' + answer("what", "Ship the work.") + answer("why", "An owner must review it.")
        + answer("who", "An owner other than the author.")
        + answer("if-yes", f'<span data-policy-reach="if-yes">{yes}</span>')
        + answer("if-no", f'<span data-policy-reach="if-no">{no}</span>')
        + answer("until", until) + '</dl><button>Approve</button><button>Decline</button>'
        + extra + '</aside>'
    )


def receipt(ident, status, extra=""):
    return (
        f'<article data-policy-component="receipt" data-receipt-id="{ident}" data-edition="{EDITION}">'
        f'<p>{status}</p>{extra}</article>'
    )


def source(hidden=True):
    return f'<aside data-policy-component="source"{" hidden" if hidden else ""}>{SOURCE}</aside>'


def capture(body, surface="default", *, request=None, receipt_id=None, authorized=False, outside=""):
    return PolicyCapture(ROUTE, EDITION, surface, wrap(body, outside),
                         request_id=request, receipt_id=receipt_id, source_authorized=authorized)


def fence_capture(card=None, **kwargs):
    return capture(card if card is not None else fence(), "fence-open", request=REQUEST, **kwargs)


def receipt_capture(status=NEGATIVE, extra=""):
    # The verified wording for the unrelated receipt must not be attributed to the broken one.
    return capture(receipt(RECEIPT, status, extra) + receipt(OTHER, "Verified") + source(),
                   "receipt-open", receipt_id=RECEIPT)


def default_capture(extra="", **kwargs):
    return capture('<button aria-label="Rules">?</button>' + source() + extra, **kwargs)


def findings(captures, context, receipts=RECEIPTS, radii=(RADIUS,)):
    return policy_ux_smells(captures, receipts, radii, context=context)


class PolicyUXGateTest(unittest.TestCase):
    def test_clean_controls_and_each_single_defect_under_two_vocabularies(self):
        for word in ("wording", "label"):
            with self.subTest(vocabulary=word):
                context = context_for(word)
                clean = [default_capture(), fence_capture(), receipt_capture(),
                         capture(source(False), "source-open", authorized=True)]
                self.assertEqual(findings(clean, context), ())
                defects = {
                    "raw-policy-leak": default_capture('<button aria-label="permit(principal, action, resource);">?</button>'),
                    "reason-code-leak": default_capture(f'<button aria-label="opaque {word}">?</button>'),
                    "modal-consent": fence_capture('<dialog open>' + fence() + '</dialog>'),
                    "fence-card-incomplete": fence_capture(fence(until="")),
                    "unknown-as-zero": fence_capture(fence(yes="0")),
                    "verified-over-broken": receipt_capture("Verified"),
                    "retired-term-leak": default_capture(f'<p>old {word}</p>'),
                }
                all_findings = []
                for code, mutation in defects.items():
                    with self.subTest(code=code):
                        found = findings([*clean, mutation], context)
                        self.assertEqual([(s.code, s.route) for s in found], [(code, ROUTE)])
                        self.assertEqual(found, findings([mutation, *clean, mutation], context))
                        all_findings.extend(found)
                self.assertEqual(findings(list(defects.values()) * 2, context),
                                 tuple(sorted(set(all_findings))))

    def test_known_zero_and_each_unknown_branch_are_independent(self):
        context = context_for("wording")
        self.assertEqual(findings([fence_capture(fence(yes="0", no="0"))], context,
                                  radii=(replace(RADIUS, if_yes=0),)), ())
        both_unknown = replace(RADIUS, if_no=None)
        self.assertEqual(findings([fence_capture(fence(no="Unknown"))], context, radii=(both_unknown,)), ())
        self.assertEqual(findings([fence_capture(fence())], context, radii=(both_unknown,)), (
            Smell("unknown-as-zero", ROUTE, f"request {REQUEST!r} does not disclose unknown if-no reach"),
        ))
        for yes in ("0 nodes", "0 nodes (unknown)", "2 nodes"):
            with self.subTest(yes=yes):
                self.assertEqual([s.code for s in findings([fence_capture(fence(yes=yes))], context)],
                                 ["unknown-as-zero"])
        self.assertEqual(findings([fence_capture(fence(yes="Not visible past the destination."))], context), ())
        self.assertEqual(findings([fence_capture(fence(yes="No estimate yet."))], context), ())

    def test_pending_day_and_individual_receipt_links(self):
        context = context_for("wording")
        pending = replace(RECEIPTS[0], links={"day": "pending"})
        cap = receipt_capture("Sealed tonight at 00:00 UTC; verifiable after that.")
        self.assertEqual(findings([cap], context, receipts=(pending, RECEIPTS[1])), ())
        link = '<span data-policy-link-id="action">Verified</span>'
        self.assertEqual(findings([receipt_capture(NEGATIVE, link)], context), ())
        broken = link.replace('"action"', '"edition"')
        self.assertEqual([s.code for s in findings([receipt_capture(NEGATIVE, broken)], context)],
                         ["verified-over-broken"])

    def test_broken_receipt_positive_and_negative_sentences(self):
        context = context_for("wording")
        for status in (NEGATIVE, "Not verified.", "Cannot be verified.", "It hasn't been verified.",
                       "No links are verified.", "No longer verifiable.", "Verify this source."):
            with self.subTest(status=status):
                self.assertEqual(findings([receipt_capture(status)], context), ())
        for status in ("Verified", "This receipt is fully verified.", "Verification successful.",
                       "Not verified before, but verified now.", NEGATIVE + " Verified."):
            with self.subTest(status=status):
                self.assertEqual([s.code for s in findings([receipt_capture(status)], context)],
                                 ["verified-over-broken"])

    def test_source_permission_is_local_and_explicit(self):
        context = context_for("wording")
        # Possessing the permission doesn't open the pane; opening it doesn't grant permission.
        for cap in (capture(source(False), authorized=True), capture(source(False), "source-open")):
            self.assertEqual([s.code for s in findings([cap], context)], ["raw-policy-leak", "reason-code-leak"])
        cap = capture(source(False) + '<button title="permit(principal, action, resource);">?</button>',
                      "source-open", authorized=True)
        self.assertEqual([s.code for s in findings([cap], context)], ["raw-policy-leak"])
        self.assertEqual(findings([default_capture(authorized=True)], context), ())

    def test_copy_scope_visible_tooltip_control_and_accessible_reference(self):
        context = context_for("wording")
        outside = '<p>old wording OWNER_REQUIRED {"effect":"allow"}</p><dialog open>Unrelated dialog</dialog>'
        self.assertEqual(findings([default_capture(outside=outside)], context), ())
        for snippet in ('<span title="{&quot;effect&quot;:&quot;allow&quot;}">?</span>',
                        '<pre>{"effect":"allow"}</pre>', '<code>forbid(principal, action, resource);</code>'):
            with self.subTest(snippet=snippet):
                self.assertEqual([s.code for s in findings([default_capture(snippet)], context)], ["raw-policy-leak"])
        cap = default_capture('<button aria-labelledby="name">?</button>',
                              outside='<span id="name" hidden>OWNER_REQUIRED</span>')
        self.assertEqual([s.code for s in findings([cap], context)], ["reason-code-leak"])
        cap = default_capture('<button aria-describedby="tip">?</button>',
                              outside='<span id="tip" hidden>opaque wording</span>')
        self.assertEqual([s.code for s in findings([cap], context)], ["reason-code-leak"])
        cap = default_capture('<button disabled id="control">?</button>',
                              outside='<label for="control">opaque wording</label>')
        self.assertEqual([s.code for s in findings([cap], context)], ["reason-code-leak"])
        self.assertEqual([s.code for s in findings([default_capture('<img alt="Former item wording">')], context)],
                         ["retired-term-leak"])
        self.assertEqual(findings([default_capture('<div hidden><button aria-label="OWNER_REQUIRED">?</button></div>')],
                                  context), ())
        self.assertEqual(findings([default_capture('<input type="hidden" value="OWNER_REQUIRED">')], context), ())
        self.assertEqual([s.code for s in findings([default_capture('<span class="sr-only">OWNER_REQUIRED</span>')], context)],
                         ["reason-code-leak"])

    def test_modal_detection_only_for_active_consent(self):
        context = context_for("wording")
        for start, end in (
            ('<dialog open>', '</dialog>'),
            ('<div role="alertdialog" aria-modal="true">', '</div>'),
            ('<div data-modal="true">', '</div>'),
            ('<div class="modal-overlay">', '</div>'),
        ):
            with self.subTest(start=start):
                self.assertEqual([s.code for s in findings([fence_capture(start + fence() + end)], context)],
                                 ["modal-consent"])
        cap = fence_capture(fence(extra='<dialog><p>OWNER_REQUIRED</p></dialog><div hidden class="modal">Hidden</div>'))
        self.assertEqual(findings([cap], context), ())
        self.assertEqual(findings([fence_capture(fence() + '<dialog open>Unrelated help</dialog>')], context), ())

    def test_missing_answers_are_visible_nonempty_and_owned_by_same_request(self):
        context = context_for("wording")
        for field in ("what", "why", "who", "if-yes", "if-no", "until"):
            with self.subTest(field=field):
                for mutated in (
                    fence().replace(f'data-policy-answer="{field}"', f'data-policy-answer="{field}" hidden'),
                    fence().replace(f'data-policy-answer="{field}"', f'data-policy-answer="{field}" class="sr-only"'),
                    fence().replace(f'data-policy-answer="{field}"', f'data-policy-answer="not-{field}"'),
                ):
                    found = findings([fence_capture(mutated)], context)
                    self.assertEqual(found, (
                        Smell("fence-card-incomplete", ROUTE, f"request {REQUEST!r} lacks answers: {field}"),
                    ))
        cap = fence_capture(fence(until="Until when?") + answer("until", "18:00"))
        self.assertEqual([s.code for s in findings([cap], context)], ["fence-card-incomplete"])
        self.assertEqual([s.code for s in findings([fence_capture(fence(until="—"))], context)],
                         ["fence-card-incomplete"])

    def test_malformed_and_misbound_inputs_are_not_clean_passes(self):
        context = context_for("wording")
        clean = fence_capture()
        invalid_inputs = [
            ([], RECEIPTS, (RADIUS,)),
            ([{}], RECEIPTS, (RADIUS,)),
            ([replace(clean, markup="")], RECEIPTS, (RADIUS,)),
            ([replace(clean, markup="<main>Other page</main>")], RECEIPTS, (RADIUS,)),
            ([replace(clean, markup=wrap(""))], RECEIPTS, (RADIUS,)),
            ([replace(clean, surface="fence-open", request_id=None)], RECEIPTS, (RADIUS,)),
            ([replace(clean, request_id="different")], RECEIPTS, (RADIUS,)),
            ([replace(clean, edition="different")], RECEIPTS, (RADIUS,)),
            ([replace(clean, source_authorized="yes")], RECEIPTS, (RADIUS,)),
            ([replace(clean, markup=clean.markup.replace(f'data-request-id="{REQUEST}"', 'data-request-id="different"'))],
             RECEIPTS, (RADIUS,)),
            ([fence_capture(fence().replace('<aside ', '<aside hidden '))], RECEIPTS, (RADIUS,)),
            ([fence_capture(fence() * 2)], RECEIPTS, (RADIUS,)),
            ([clean], RECEIPTS, ()),
            ([clean], RECEIPTS, (RADIUS, RADIUS)),
            ([clean], RECEIPTS, (replace(RADIUS, if_yes=True),)),
            ([clean], RECEIPTS, (replace(RADIUS, if_yes=-1),)),
            ([receipt_capture()], (), (RADIUS,)),
            ([receipt_capture()], (replace(RECEIPTS[0], edition="different"), RECEIPTS[1]), (RADIUS,)),
            ([receipt_capture()], (replace(RECEIPTS[0], links={}), RECEIPTS[1]), (RADIUS,)),
            ([receipt_capture()], (replace(RECEIPTS[0], links={"day": "maybe"}), RECEIPTS[1]), (RADIUS,)),
            ([receipt_capture()], (*RECEIPTS, RECEIPTS[0]), (RADIUS,)),
            ([receipt_capture(NEGATIVE, '<span data-policy-link-id="wrong">Pending</span>')], RECEIPTS, (RADIUS,)),
            ([replace(receipt_capture(), receipt_id="different")], RECEIPTS, (RADIUS,)),
            ([capture(source(), "source-open", authorized=True)], RECEIPTS, (RADIUS,)),
        ]
        for index, (captures, receipts, radii) in enumerate(invalid_inputs):
            with self.subTest(index=index):
                with self.assertRaises(PolicyFixtureError):
                    findings(captures, context, receipts, radii)

    def test_enclosing_modal_closed_details_duplicate_ids_and_nested_badges(self):
        context = context_for("wording")
        # A modal around the whole governance component interrupts its consent card too.
        for start, end in (('<dialog open>', '</dialog>'), ('<div role="dialog" aria-modal="true">', '</div>')):
            with self.subTest(start=start):
                cap = PolicyCapture(ROUTE, EDITION, "fence-open", f"<main>{start}{wrap(fence())}{end}</main>",
                                    request_id=REQUEST)
                self.assertEqual([s.code for s in findings([cap], context)], ["modal-consent"])
        enclosed = PolicyCapture(ROUTE, EDITION, "default", f"<dialog open>{wrap('<p>Rules</p>')}</dialog>")
        self.assertEqual(findings([enclosed], context), ())
        # A closed <details> draws only its summary; an explicit reference still reads the rest.
        closed = '<details{}><summary>More</summary>OWNER_REQUIRED</details>'
        self.assertEqual(findings([default_capture(closed.format(""))], context), ())
        self.assertEqual([s.code for s in findings([default_capture(closed.format(" open"))], context)],
                         ["reason-code-leak"])
        referenced = '<button aria-describedby="more">?</button>' + closed.format(' id="more"')
        self.assertEqual([s.code for s in findings([default_capture(referenced)], context)], ["reason-code-leak"])
        # Duplicate ids resolve to the first element, as the browser resolves them.
        for first, second, expected in (("OWNER_REQUIRED", "Rules", ["reason-code-leak"]),
                                        ("Rules", "OWNER_REQUIRED", [])):
            with self.subTest(first=first):
                cap = default_capture('<button aria-labelledby="n">?</button>',
                                      outside=f'<span id="n" hidden>{first}</span><span id="n" hidden>{second}</span>')
                self.assertEqual([s.code for s in findings([cap], context)], expected)
        # A link badge claims only its own words, not a nested badge's.
        nested = '<span data-policy-link-id="{}">{} <span data-policy-link-id="{}">Verified</span></span>'
        self.assertEqual(findings([receipt_capture(NEGATIVE, nested.format("edition", "Broken", "action"))], context), ())
        self.assertEqual([s.code for s in findings([receipt_capture(NEGATIVE, nested.format("action", "Linked", "edition"))],
                                                   context)], ["verified-over-broken"])

    def test_copy_lexicon_admits_citations_and_contracted_negations_and_catches_sentence_final_reasons(self):
        context = context_for("wording")
        # Numeric citation markers like [1] are prose, not raw JSON leaks; boolean/string JSON arrays still leak.
        self.assertEqual(findings([default_capture("<p>Policy guidance [1] applies here.</p>")], context), ())
        self.assertEqual([s.code for s in findings([default_capture("<p>[true, false]</p>")], context)], ["raw-policy-leak"])
        # Sentence-final machine reason codes are detected while dotted identifiers stay quiet.
        self.assertEqual([s.code for s in findings([default_capture("<p>Denied with OWNER_REQUIRED.</p>")], context)],
                         ["reason-code-leak"])
        self.assertEqual(findings([default_capture("<p>See section a.b_c for details.</p>")], context), ())
        # Contracted unknown/negation forms pass in fence reach and broken-link receipts.
        for unknown_text in ("Reach isn't known yet.", "Impact hasn't been estimated.", "We don't yet know the reach."):
            with self.subTest(unknown=unknown_text):
                self.assertEqual(
                    findings([fence_capture(fence(yes=unknown_text))], context, radii=(replace(RADIUS, if_yes=None),)),
                    (),
                )
        for negated_text in (
            "None of the links are verified.",
            "This receipt isn't verified yet, so review links manually.",
            "Nothing here is verified.",
        ):
            with self.subTest(negated=negated_text):
                self.assertEqual(findings([receipt_capture(negated_text)], context), ())

if __name__ == "__main__":
    unittest.main()
