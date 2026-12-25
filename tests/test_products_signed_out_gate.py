import json
import unittest
from random import Random

from windrow_tenant import WINDROW

from products_signed_out_gate import (
    CAPTURE_FORMAT,
    DEFAULT_VIEWPORTS,
    OBSERVATION_FORMAT,
    ViewportClass,
    capture_digest,
    signed_out_canvas_smells,
)
from products_tenant_context import TenantContextError, discover_tenant_context

ISLANDS = (("billing", "finance"), ("search", "research"), ("ingest", "media"), ("ledger", "finance"))
SIZES = {"desktop": (1280, 800), "mobile": (390, 844)}
QUERIES = [
    {"kind": "tour", "start_ms": 0, "end_ms": 1400, "answer_islands": ["billing"]},
    {"kind": "intent", "text": "why is ingest held up?", "start_ms": 300, "end_ms": 900, "answer_islands": ["ingest"]},
]
CLASSES = WINDROW.canvas
OTHER_CLASSES = {
    "root": "map", "stage": "map-stage", "layer": "map-layer", "island": "map-island",
    "intent_float": "map-ask", "zoom": "map-zoom", "connectivity": "map-net", "header": "map-top",
}


def island(key, domain, *, guided=False, graphic=True, classes=CLASSES):
    flag = ' data-guided="true"' if guided else ""
    picture = '<svg viewBox="0 0 10 10"><circle cx="5" cy="5" r="4"/></svg>' if graphic else ""
    return (
        f'<div class="{classes.island}" data-island="{key}" data-domain="{domain}"{flag}>'
        f'{picture}<button type="button">{key}</button></div>'
    )


def canvas(*, islands=ISLANDS, guided=(), graphic=True, classes=CLASSES, field='<textarea id="intent" aria-label="Ask"></textarea>'):
    drawn = "".join(island(k, d, guided=k in guided, graphic=graphic, classes=classes) for k, d in islands)
    return (
        f'<html><body><div class="{classes.root}" data-zoom="L0">'
        f'<header class="{classes.header}"><button aria-label="Guide">?</button></header>'
        f'<div class="{classes.stage}" id="stage"><div class="{classes.layer}">{drawn}</div></div>'
        f'<div class="{classes.intent_float}">{field}</div></div></body></html>'
    )


def boxes(viewport, *, islands=ISLANDS, shift=0):
    width, height = SIZES[viewport]
    if viewport == "desktop":
        placed = {k: [80 + i * 280, 120 + shift, 240, 200] for i, (k, _) in enumerate(islands)}
        intent = [340, 680, 600, 56]
    else:
        placed = {k: [16 + (i % 2) * 188, 96 + (i // 2) * 180 + shift, 170, 160] for i, (k, _) in enumerate(islands)}
        intent = [16, 760, 358, 52]
    return {"stage": [0, 0, width, height], "intent": intent, "islands": placed}


def capture(viewport, phase, *, run=None, markup=None, guided=None, measured=None, active=None,
            queries=None, signed_in=False, route="/atlas/", scroll=None, width=None, height=None, format=CAPTURE_FORMAT):
    after = phase == "after"
    guided = (("ingest",) if after else ()) if guided is None else guided
    document = {
        "format": format, "run": run or f"run-{viewport}", "route": route, "phase": phase,
        "signed_in": signed_in,
        "viewport": {"name": viewport, "width": width or SIZES[viewport][0], "height": height or SIZES[viewport][1]},
        "scroll": scroll or {"x": 0, "y": 0},
        "markup": markup if markup is not None else canvas(guided=guided),
        "boxes": measured if measured is not None else boxes(viewport),
        "active_element": ("intent" if after else None) if active is None else active,
        "queries": (QUERIES if after else []) if queries is None else queries,
    }
    return json.dumps(document, sort_keys=True).encode()


def observation(artifact, *, seen=None, lit=None, method="browser", focused=True, answered=("tour", "intent"), **changes):
    """What an independent browser observer reports for the capture, stated by the test, not derived by the gate."""
    document = json.loads(artifact)
    after = document["phase"] == "after"
    found = {
        "format": OBSERVATION_FORMAT, "capture_sha256": capture_digest(artifact), "method": method,
        "run": document["run"], "signed_in": document["signed_in"],
        "viewport": {"width": document["viewport"]["width"], "height": document["viewport"]["height"]},
        "visible_islands": list(seen if seen is not None else (k for k, _ in ISLANDS)),
    }
    if after:
        found |= {
            "lit_islands": list(lit if lit is not None else ("ingest",)), "intent_focused": focused,
            "answered": list(answered), "answer_islands": ["ingest"],
        }
    return found | changes


def full_run(**replace):
    """Before and after captures at both viewports; `replace` swaps one by `viewport_phase`."""
    return {
        f"{v}_{p}": replace.get(f"{v}_{p}", capture(v, p))
        for v in SIZES for p in ("before", "after")
    }


def oracle_for(runs, **observations):
    table = {}
    for name, artifact in runs.items():
        try:
            table[capture_digest(artifact)] = observations[name] if name in observations else observation(artifact)
        except ValueError:
            continue
    return table.get


def codes(runs, oracle=None, **options):
    options.setdefault("context", WINDROW)
    oracle = oracle_for(runs) if oracle is None else oracle
    return sorted({s.code for s in signed_out_canvas_smells(list(runs.values()), oracle, **options)})


def failing_desktop_run():
    return {
        "bad_before": capture("desktop", "before", run="other"),
        "bad_after": capture("desktop", "after", run="other", active="", guided=()),
    }


class QualifiedRunTest(unittest.TestCase):
    def test_both_viewports_before_and_after_a_simultaneous_question_qualify(self):
        self.assertEqual(CAPTURE_FORMAT, "signed-out-capture/2")
        self.assertEqual(signed_out_canvas_smells(list(full_run().values()), oracle_for(full_run()), context=WINDROW), ())

    def test_the_route_can_be_the_signed_out_landing(self):
        runs = {f"{v}_{p}": capture(v, p, route="/") for v in SIZES for p in ("before", "after")}
        self.assertEqual(codes(runs, route="/"), [])
        self.assertEqual(codes(runs), ["capture-off-route"])

    def test_every_joined_run_must_qualify_in_either_order(self):
        good, bad = full_run(), failing_desktop_run()
        self.assertEqual(codes(good | bad), ["intent-focus-lost", "intent-no-response", "oracle-disagrees"])
        self.assertEqual(codes(bad | good), codes(good | bad))

    def test_smell_tuple_is_invariant_over_twenty_seeded_permutations(self):
        runs = full_run() | failing_desktop_run() | {
            "malformed": b"not json",
            "orphan": capture("mobile", "before", run="orphan"),
            "duplicate_phase": capture("desktop", "after", active=""),
        }
        oracle = oracle_for(runs)
        artifacts = list(runs.values())
        expected = signed_out_canvas_smells(artifacts, oracle, context=WINDROW)
        self.assertTrue(expected)
        for seed in range(20):
            with self.subTest(seed=seed):
                shuffled = artifacts.copy()
                Random(seed).shuffle(shuffled)
                self.assertEqual(signed_out_canvas_smells(shuffled, oracle, context=WINDROW), expected)


class EvidenceOracleTest(unittest.TestCase):
    def test_premarked_fixtures_are_not_shipping_proof(self):
        runs = full_run()
        fixture = {name: observation(a, method="fixture") for name, a in runs.items()}
        smells = signed_out_canvas_smells(list(runs.values()), oracle_for(runs, **fixture), context=WINDROW)
        self.assertEqual({s.code for s in smells}, {"premarked-only-proof"})
        self.assertEqual(len(smells), 4)

    def test_an_unattested_capture_never_passes(self):
        self.assertEqual(codes(full_run(), oracle={}.get), ["capture-unattested"])

    def test_bytes_edited_after_observation_are_unattested(self):
        runs = full_run()
        oracle = oracle_for(runs)
        edited = dict(runs, desktop_after=runs["desktop_after"].replace(b'"ingest"', b'"billing"', 1))
        self.assertIn("capture-unattested", codes(edited, oracle=oracle))

    def test_an_observation_of_other_bytes_is_refused(self):
        runs = full_run()
        stolen = observation(runs["desktop_before"], capture_sha256="0" * 64)
        self.assertEqual(codes(runs, oracle_for(runs, desktop_before=stolen)), ["capture-unattested"])

    def test_the_oracle_must_agree_with_what_the_capture_claims(self):
        runs = full_run()
        cases = {
            "desktop_before": observation(runs["desktop_before"], seen=("billing",)),
            "desktop_after": observation(runs["desktop_after"], lit=("ledger",)),
            "mobile_before": observation(runs["mobile_before"], viewport={"width": 1280, "height": 800}),
            "mobile_after": observation(runs["mobile_after"], run="another-run"),
        }
        for name, observed in cases.items():
            with self.subTest(name):
                self.assertEqual(codes(runs, oracle_for(runs, **{name: observed})), ["oracle-disagrees"])

    def test_the_oracle_must_attest_the_intent_answer_separately_from_the_lit_islands(self):
        runs = full_run()
        for answer in (None, ["billing"], "ingest"):
            with self.subTest(answer=answer):
                observed = observation(runs["desktop_after"], answer_islands=answer)
                self.assertEqual(codes(runs, oracle_for(runs, desktop_after=observed)), ["oracle-disagrees"])

    def test_a_failing_oracle_fails_closed(self):
        def broken(_digest):
            raise OSError("offline")
        self.assertEqual(codes(full_run(), oracle=broken), ["oracle-unavailable"])

    def test_the_oracle_must_observe_a_signed_out_visitor_answering_both_queries(self):
        runs = full_run()
        signed = observation(runs["desktop_before"], signed_in=True)
        self.assertEqual(codes(runs, oracle_for(runs, desktop_before=signed)), ["capture-signed-in"])
        unfocused = observation(runs["mobile_after"], focused=False)
        self.assertEqual(codes(runs, oracle_for(runs, mobile_after=unfocused)), ["intent-focus-lost"])
        tour_only = observation(runs["desktop_after"], answered=("tour",))
        self.assertEqual(codes(runs, oracle_for(runs, desktop_after=tour_only)), ["query-unanswered"])


class CaptureMatrixTest(unittest.TestCase):
    def test_both_viewport_sizes_are_required(self):
        runs = {k: v for k, v in full_run().items() if k.startswith("desktop")}
        self.assertEqual(codes(runs), ["viewport-uncaptured"])
        runs = {k: v for k, v in full_run().items() if k != "mobile_after"}
        self.assertEqual(codes(runs), ["capture-pair-unjoined", "viewport-uncaptured"])

    def test_a_viewport_is_the_size_it_claims(self):
        runs = full_run(mobile_before=capture("mobile", "before", width=1024))
        self.assertEqual(codes(runs), ["viewport-mislabeled", "viewport-uncaptured"])
        wide = [ViewportClass("desktop", min_width=1024), ViewportClass("mobile", max_width=1024)]
        self.assertEqual(codes(runs, viewports=wide), [])

    def test_a_tall_phone_cannot_pass_with_content_below_the_fold(self):
        measured = boxes("mobile", shift=1104)
        measured.update(stage=[0, 0, 390, 4000], intent=[16, 3000, 358, 52])
        runs = full_run(**{
            f"mobile_{phase}": capture("mobile", phase, height=4000, measured=measured)
            for phase in ("before", "after")
        })
        self.assertEqual(codes(runs), ["viewport-mislabeled"])

    def test_height_bounds_are_inclusive_for_desktop_and_mobile(self):
        for viewport, width, low, high in zip(DEFAULT_VIEWPORTS, (1024, 480), (600, 640), (900, 932)):
            with self.subTest(viewport=viewport.name):
                self.assertTrue(viewport.admits(width, low))
                self.assertTrue(viewport.admits(width, high))
                self.assertFalse(viewport.admits(width, low - 1))
                self.assertFalse(viewport.admits(width, high + 1))

    def test_before_and_after_join_on_one_run(self):
        runs = full_run(desktop_after=capture("desktop", "after", run="other"))
        self.assertEqual(codes(runs), ["capture-pair-unjoined"])

    def test_a_complete_pair_does_not_excuse_an_unpaired_run(self):
        runs = full_run() | {"extra_after": capture("desktop", "after", run="other")}
        self.assertEqual(codes(runs), ["capture-pair-unjoined"])

    def test_all_captures_in_a_run_are_checked(self):
        runs = full_run() | {"extra_after": capture("desktop", "after", active="")}
        self.assertEqual(codes(runs), ["intent-focus-lost"])

    def test_unreadable_artifacts_fail_closed(self):
        runs = full_run(mobile_before=b"not json")
        self.assertEqual(codes(runs), ["capture-malformed", "capture-pair-unjoined", "viewport-uncaptured"])
        bad_box = capture("mobile", "before", measured={"stage": [0, 0], "islands": {}})
        self.assertEqual(codes(full_run(mobile_before=bad_box)), ["capture-malformed", "capture-pair-unjoined", "viewport-uncaptured"])

    def test_legacy_artifacts_only_report_an_outdated_format(self):
        legacy = {
            f"{v}_{p}": capture(v, p, format="signed-out-capture/1", queries=[
                {k: value for k, value in query.items() if k != "answer_islands"} for query in QUERIES
            ] if p == "after" else [])
            for v in SIZES for p in ("before", "after")
        }
        self.assertEqual(codes(legacy), ["capture-format-outdated"])
        self.assertEqual(codes(full_run() | {"legacy": legacy["desktop_after"]}), ["capture-format-outdated"])

    def test_signed_in_or_scrolled_captures_do_not_qualify(self):
        runs = full_run(desktop_before=capture("desktop", "before", signed_in=True))
        self.assertEqual(codes(runs), ["capture-signed-in"])
        runs = full_run(mobile_before=capture("mobile", "before", scroll={"x": 0, "y": 600}))
        self.assertEqual(codes(runs), ["not-first-viewport"])

    def test_the_gate_needs_the_tenants_canvas_markup(self):
        with self.assertRaises(TenantContextError):
            signed_out_canvas_smells([], {}.get, context=discover_tenant_context([]))


class FirstViewportIslandsTest(unittest.TestCase):
    def test_islands_below_the_fold_on_mobile_are_lost(self):
        measured = boxes("mobile", shift=900)
        runs = full_run(
            mobile_before=capture("mobile", "before", measured=measured),
            mobile_after=capture("mobile", "after", measured=measured),
        )
        oracle = oracle_for(runs, **{name: observation(runs[name], seen=()) for name in ("mobile_before", "mobile_after")})
        self.assertEqual(codes(runs, oracle), ["islands-not-visible", "response-offscreen", "text-only-form"])

    def test_a_half_hidden_island_is_not_visible(self):
        measured = boxes("desktop")
        measured["islands"]["ledger"] = [1200, 120, 240, 200]
        runs = full_run(desktop_before=capture("desktop", "before", measured=measured))
        seen = observation(runs["desktop_before"], seen=("billing", "search", "ingest"))
        self.assertEqual(codes(runs, oracle_for(runs, desktop_before=seen)), [])

    def test_islands_that_draw_only_words_are_not_graphical(self):
        flat = canvas(graphic=False)
        runs = full_run(desktop_before=capture("desktop", "before", markup=flat))
        self.assertEqual(codes(runs), ["island-not-graphical", "islands-not-visible", "text-only-form"])

    def test_one_domain_is_not_a_multi_domain_canvas(self):
        one = canvas(islands=(("billing", "finance"), ("ledger", "finance")))
        runs = full_run(desktop_before=capture("desktop", "before", markup=one))
        seen = observation(runs["desktop_before"], seen=("billing", "ledger"))
        self.assertEqual(codes(runs, oracle_for(runs, desktop_before=seen)), ["islands-not-visible"])
        self.assertEqual(codes(runs, oracle_for(runs, desktop_before=seen), min_domains=1), [])

        # One measured island cannot establish visibility for two domains.
        aliases = (("billing", "finance"), ("billing", "research"))
        before = capture(
            "desktop", "before", markup=canvas(islands=aliases), measured=boxes("desktop", islands=aliases),
        )
        runs = full_run(desktop_before=before)
        oracle = oracle_for(runs, desktop_before=observation(before, seen=("billing",)))
        self.assertEqual(codes(runs, oracle), ["capture-malformed"])

    def test_an_island_hidden_in_the_markup_does_not_count(self):
        hidden = canvas().replace('data-island="search"', 'data-island="search" hidden')
        runs = full_run(desktop_before=capture("desktop", "before", markup=hidden))
        seen = observation(runs["desktop_before"], seen=("billing", "ingest", "ledger"))
        self.assertEqual(codes(runs, oracle_for(runs, desktop_before=seen)), [])
        self.assertEqual(codes(runs), ["oracle-disagrees"])


class TextOnlyRegressionTest(unittest.TestCase):
    FORM = (
        '<html><body><main><h1>Ask anything</h1><form action="/ask">'
        '<input id="intent" type="text" placeholder="Type a question"><button>Ask</button></form></main></body></html>'
    )

    def test_a_hardcoded_text_form_fails_closed(self):
        runs = full_run(
            desktop_before=capture("desktop", "before", markup=self.FORM),
            desktop_after=capture("desktop", "after", markup=self.FORM),
        )
        oracle = oracle_for(runs, **{
            name: observation(runs[name], seen=(), lit=()) for name in ("desktop_before", "desktop_after")
        })
        self.assertEqual(codes(runs, oracle), [
            "canvas-root-missing", "intent-bar-missing", "intent-focus-lost", "intent-no-response",
            "islands-not-visible", "text-only-form",
        ])

    def test_a_form_beside_the_canvas_is_not_the_floating_bar(self):
        stray = canvas().replace("<body>", '<body><form><input type="search" id="q"></form>')
        runs = full_run(desktop_before=capture("desktop", "before", markup=stray))
        self.assertEqual(codes(runs), ["intent-bar-not-floating"])


class IntentBarTest(unittest.TestCase):
    def test_the_intent_bar_floats_over_the_stage_in_view(self):
        docked = boxes("mobile")
        docked["intent"] = [16, 900, 358, 52]
        runs = full_run(mobile_before=capture("mobile", "before", measured=docked))
        self.assertEqual(codes(runs), ["intent-bar-offscreen"])
        beside = boxes("desktop")
        beside["stage"] = [0, 0, 1280, 600]
        runs = full_run(desktop_before=capture("desktop", "before", measured=beside))
        self.assertEqual(codes(runs), ["intent-bar-not-floating"])

    def test_focus_stays_in_the_intent_field(self):
        runs = full_run(mobile_after=capture("mobile", "after", active="stage"))
        self.assertEqual(codes(runs), ["intent-focus-lost"])

    def test_a_question_must_change_the_canvas(self):
        runs = full_run(desktop_after=capture("desktop", "after", guided=()))
        oracle = oracle_for(runs, desktop_after=observation(runs["desktop_after"], lit=()))
        self.assertEqual(codes(runs, oracle), ["intent-no-response"])

    def test_lighting_everything_is_not_an_answer(self):
        everything = tuple(k for k, _ in ISLANDS)
        runs = full_run(desktop_after=capture("desktop", "after", guided=everything))
        oracle = oracle_for(runs, desktop_after=observation(runs["desktop_after"], lit=everything))
        self.assertEqual(codes(runs, oracle), ["guide-highlight-everything"])

    def test_an_answer_lit_before_the_question_is_premarked(self):
        runs = full_run(
            desktop_before=capture("desktop", "before", guided=("ingest",)),
        )
        self.assertEqual(codes(runs, oracle_for(runs)), ["intent-no-response", "premarked-before-query"])

    def test_the_before_capture_is_at_rest(self):
        runs = full_run(mobile_before=capture("mobile", "before", queries=QUERIES[:1]))
        self.assertEqual(codes(runs), ["before-not-at-rest"])


class SimultaneousQueriesTest(unittest.TestCase):
    def test_tour_and_intent_queries_must_overlap(self):
        apart = [dict(QUERIES[0], end_ms=200), QUERIES[1]]
        runs = full_run(desktop_after=capture("desktop", "after", queries=apart))
        self.assertEqual(codes(runs), ["queries-not-simultaneous"])

    def test_back_to_back_queries_are_not_simultaneous(self):
        queries = [dict(QUERIES[0], end_ms=300), QUERIES[1]]
        self.assertEqual(codes(full_run(desktop_after=capture("desktop", "after", queries=queries))),
                         ["queries-not-simultaneous"])

    def test_overlap_requires_an_interior_start_and_at_least_two_hundred_ms(self):
        for start, end, expected in (
            (-1, 900, ["queries-not-simultaneous"]), (0, 900, ["queries-not-simultaneous"]),
            (300, 499, ["queries-not-simultaneous"]), (300, 500, []),
        ):
            with self.subTest(start=start, end=end):
                queries = [QUERIES[0], dict(QUERIES[1], start_ms=start, end_ms=end)]
                self.assertEqual(codes(full_run(desktop_after=capture("desktop", "after", queries=queries))), expected)
        queries = [dict(QUERIES[0], end_ms=499), QUERIES[1]]
        self.assertEqual(codes(full_run(desktop_after=capture("desktop", "after", queries=queries))),
                         ["queries-not-simultaneous"])

    def test_invalid_query_intervals_are_malformed(self):
        for start, end in ((500, 500), (500, 499), (0, float("inf")), (float("nan"), 1400), (False, 1400)):
            with self.subTest(start=start, end=end):
                queries = [dict(QUERIES[0], start_ms=start, end_ms=end), QUERIES[1]]
                self.assertEqual(codes(full_run(desktop_after=capture("desktop", "after", queries=queries))),
                                 ["capture-malformed"])

    def test_query_answer_islands_are_required_for_both_query_kinds(self):
        for index in range(len(QUERIES)):
            for islands in (None, [], "ingest", [13], [" "]):
                with self.subTest(index=index, islands=islands):
                    queries = QUERIES.copy()
                    queries[index] = dict(queries[index], answer_islands=islands)
                    self.assertEqual(codes(full_run(desktop_after=capture("desktop", "after", queries=queries))),
                                     ["capture-malformed"])

    def test_the_tour_highlight_cannot_overwrite_the_intent_answer(self):
        runs = full_run(**{f"{v}_after": capture(v, "after", guided=("billing",)) for v in SIZES})
        oracle = oracle_for(runs, **{
            name: observation(artifact, lit=("billing",)) for name, artifact in runs.items() if name.endswith("after")
        })
        self.assertEqual(codes(runs, oracle), ["intent-answer-overwritten"])

    def test_the_intent_answer_must_differ_from_the_overlapping_tour_targets(self):
        queries = [dict(QUERIES[0], answer_islands=["ingest"]), QUERIES[1]]
        runs = full_run(desktop_after=capture("desktop", "after", queries=queries))
        self.assertEqual(codes(runs), ["intent-answer-overwritten"])

    def test_a_qualifying_intent_cannot_mask_a_later_sequential_intent(self):
        queries = [*QUERIES, dict(QUERIES[1], start_ms=1500, end_ms=1800)]
        runs = full_run(desktop_after=capture("desktop", "after", queries=queries))
        self.assertEqual(codes(runs), ["queries-not-simultaneous"])

    def test_both_queries_must_run(self):
        runs = full_run(mobile_after=capture("mobile", "after", queries=QUERIES[1:]))
        self.assertEqual(codes(runs), ["query-missing"])
        blank = [QUERIES[0], dict(QUERIES[1], text=" ")]
        runs = full_run(mobile_after=capture("mobile", "after", queries=blank))
        self.assertEqual(codes(runs), ["query-missing"])


class TenantAgnosticTest(unittest.TestCase):
    """The gate reads whichever tenant's canvas markup the discovered context names."""

    def context(self):
        return discover_tenant_context([{
            "id": "canvas", "kind": "products-canvas-markup", "active": True,
            "content": {"format": "products-canvas-markup/1", "markup_id": "c", "route": "/atlas/", "classes": OTHER_CLASSES},
        }])

    def test_another_tenants_markup_qualifies_under_its_own_context(self):
        other = self.context()
        markup = {p: canvas(guided=g, classes=other.canvas) for p, g in (("before", ()), ("after", ("ingest",)))}
        runs = {f"{v}_{p}": capture(v, p, markup=markup[p]) for v in SIZES for p in ("before", "after")}
        self.assertEqual(codes(runs, context=other), [])
        self.assertIn("canvas-root-missing", codes(runs))
        self.assertIn("canvas-root-missing", codes(full_run(), context=other))

    def test_duplicate_islands_hostile_bytes_oracle_errors_and_route_scroll_before_attestation(self):
        # 1) Duplicate data-island keys cannot defeat strict-subset check.
        dup_islands = (("billing", "payments"), ("search", "discovery"), ("search", "discovery"))
        dup_markup_after = canvas(islands=dup_islands, guided=("billing", "search"))
        dup_queries = [
            dict(QUERIES[0], answer_islands=["search"]),
            dict(QUERIES[1], answer_islands=["billing", "search"]),
        ]
        runs = full_run(desktop_after=capture("desktop", "after", markup=dup_markup_after, queries=dup_queries))
        oracle = oracle_for(
            runs,
            desktop_after=observation(
                runs["desktop_after"], seen=("billing", "search"), lit=("billing", "search"),
                answer_islands=["billing", "search"],
            ),
        )
        found_codes = codes(runs, oracle)
        self.assertIn("guide-highlight-everything", found_codes)
        self.assertIn("capture-malformed", found_codes)

        # 2) Deeply nested hostile JSON and NaN box yield capture-malformed, not RecursionError/wrong smell.
        deep = b"[" * 20000 + b"]" * 20000
        self.assertIn("capture-malformed", {s.code for s in signed_out_canvas_smells([deep], lambda _: None, context=WINDROW)})
        nan_cap = capture("desktop", "before").replace(b"1280", b"NaN", 1)
        self.assertIn("capture-malformed", {s.code for s in signed_out_canvas_smells([nan_cap], lambda _: None, context=WINDROW)})

        # 3) Oracle raising TypeError maps to oracle-unavailable.
        def bad_oracle(_digest):
            raise TypeError("bad oracle payload")

        self.assertIn("oracle-unavailable", codes(full_run(), oracle=bad_oracle))

        # 4) Oracle disagreeing on route, scroll, or before-phase lit_islands yields oracle-disagrees.
        runs_p2 = full_run()
        oracle_p2 = oracle_for(
            runs_p2,
            desktop_before=observation(runs_p2["desktop_before"], route="/demo/", scrolled=True, lit_islands=["ingest"]),
        )
        self.assertIn("oracle-disagrees", codes(runs_p2, oracle_p2))


if __name__ == "__main__":
    unittest.main()
