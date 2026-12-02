import unittest

from oulipoly_tenant import OULIPOLY

from products_workshop_gate import (
    MAX_GUIDE_WORDS,
    show_tell_smells,
    workshop_scale_smells,
)

ISLANDS = (("billing", "acme-app"), ("search", "acme-app"), ("ingest", "data-lab"), ("ledger", "finance"))
LOREM = "Our agents keep every workspace moving while you watch the whole picture together. "


def island(key, workspace, *, guided=False, control=True):
    flag = ' data-guided="true"' if guided else ""
    inner = f'<button type="button" class="lvc-island-button">{key}</button>' if control else f"<span>{key}</span>"
    return f'<div class="lvc-island" data-island="{key}" data-workspace="{workspace}"{flag}>{inner}</div>'


def canvas(*, zoom="L0", islands=ISLANDS, guided=(), layer_extra="", chrome="", bound=True, guides=None, view="canvas"):
    drawn = "".join(island(k, w, guided=k in guided) for k, w in islands)
    controls = ' aria-controls="atlas-stage"' if bound else ""
    listed = f' data-guides="{" ".join(guides)}"' if guides is not None else ""
    return (
        f'<div class="lvc" data-view="{view}" data-zoom="{zoom}">'
        '<header class="lvc-header"><span class="lvc-product">Latvor</span>'
        '<button class="lvc-icon-button" aria-label="Guide">?</button></header>'
        f'<div class="lvc-stage" id="atlas-stage"{listed}><div class="lvc-layer">{drawn}{layer_extra}</div>{chrome}</div>'
        f'<div class="lvc-intent-float"><textarea aria-label="Ask"{controls}></textarea></div></div>'
    )


def codes(*args, **options):
    options.setdefault("context", OULIPOLY)
    return [s.code for s in workshop_scale_smells(*args, **options)]


class OverviewTest(unittest.TestCase):
    def test_multi_workspace_islands_at_l0_or_l1_pass(self):
        self.assertEqual(codes(canvas()), [])
        self.assertEqual(codes(canvas(zoom="L1")), [])

    def test_the_overview_must_be_the_big_picture(self):
        self.assertEqual(codes(canvas(zoom="L2")), ["big-picture-lost"])
        self.assertEqual(codes(canvas(zoom="")), ["zoom-level-unmarked"])
        self.assertEqual(codes(canvas(view="list")), ["overview-not-canvas"])
        self.assertEqual(codes("<main>no canvas</main>"), ["canvas-root-missing", "intent-bar-missing"])

    def test_one_workspace_is_not_the_islands_overview(self):
        one = canvas(islands=ISLANDS[:2])
        self.assertEqual(codes(one), ["islands-overview-missing"])
        self.assertEqual(codes(one, min_workspaces=1), [])
        unmarked = canvas().replace('data-workspace="', 'data-owner="')
        self.assertEqual(codes(unmarked), ["islands-overview-missing"])

    def test_a_task_graph_as_the_primary_overview_is_refused(self):
        tasks = "".join(f'<div class="task-node" data-kind="products.task">t{i}</div>' for i in range(6))
        self.assertEqual(codes(canvas(islands=ISLANDS[:1], layer_extra=tasks)), [
            "islands-overview-missing", "task-graph-overview"
        ])
        self.assertEqual(codes(canvas(layer_extra='<svg class="dag-graph"></svg>' * 4)), ["task-graph-overview"])
        self.assertEqual(codes(canvas(layer_extra='<div class="task-node">one</div>')), [])

    def test_the_intent_field_names_the_stage_it_guides(self):
        self.assertEqual(codes(canvas(bound=False)), ["intent-canvas-unbound"])


class GuidedTest(unittest.TestCase):
    def test_a_question_lights_a_subset_and_keeps_the_big_picture(self):
        asked = canvas(guided=("ingest",), guides=("ingest",), chrome='<p class="lvc-answer">Held at ingest</p>')
        self.assertEqual(codes(canvas(), asked), [])

    def test_the_question_must_keep_l0_or_l1(self):
        self.assertEqual(codes(canvas(), canvas(zoom="L3", guided=("ingest",))), ["big-picture-lost"])

    def test_the_question_must_light_a_strict_subset(self):
        self.assertEqual(codes(canvas(), canvas()), ["guide-highlight-missing"])
        everything = tuple(k for k, _ in ISLANDS)
        self.assertEqual(codes(canvas(), canvas(guided=everything)), ["guide-highlight-everything"])

    def test_each_lit_island_drills_down(self):
        dead = canvas(guided=("ingest",)).replace(
            '<button type="button" class="lvc-island-button">ingest</button>', "<span>ingest</span>"
        )
        self.assertEqual(codes(canvas(), dead), ["guide-drill-missing"])

    def test_the_stage_and_the_canvas_agree_on_what_is_guided(self):
        self.assertEqual(codes(canvas(), canvas(guided=("ingest",), guides=("ledger",))), ["guide-binding-mismatch"])
        self.assertEqual(codes(canvas(), canvas(guided=("ingest",), bound=False)), ["intent-canvas-unbound"])

    def test_an_answer_told_in_words_instead_of_shown_is_refused(self):
        wall = '<div class="lvc-answer">' + "word " * (MAX_GUIDE_WORDS + 1) + "</div>"
        self.assertEqual(codes(canvas(), canvas(guided=("ingest",), chrome=wall)), ["guide-told-not-shown"])
        at_rest = canvas(chrome='<div class="lvc-answer">' + "word " * 40 + "</div>")
        self.assertEqual(codes(at_rest, canvas(guided=("ingest",), chrome='<div>' + "word " * 40 + "</div>")), [])


class ShowTellTest(unittest.TestCase):
    def page(self, body):
        return f"<html><body><nav>Home</nav><main>{body}</main></body></html>"

    def test_a_page_that_shows_its_work_passes(self):
        body = (
            f"<section><h2>Every workspace at once</h2><p>{LOREM * 3}</p>{canvas()}</section>"
            f'<section><h2>Receipts</h2><figure><img src="/r.svg" alt="Receipt"><figcaption>{LOREM}</figcaption></figure></section>'
        )
        self.assertEqual(show_tell_smells({"/": self.page(body)}, context=OULIPOLY), ())

    def test_the_live_canvas_shows_only_in_markup_the_tenant_names(self):
        body = f"<section><h2>Every workspace at once</h2><p>{LOREM}</p>{canvas()}</section>"
        self.assertEqual(show_tell_smells({"/": self.page(body)}, context=OULIPOLY), ())
        self.assertEqual([s.code for s in show_tell_smells({"/": self.page(body)})], ["show-missing"])

    def test_a_page_that_only_tells_is_refused(self):
        smells = show_tell_smells({"/demos/": self.page(f"<section><h2>Why</h2><p>{LOREM * 8}</p></section>")})
        self.assertEqual([s.code for s in smells], ["show-missing", "tell-without-show"])
        self.assertIn("'Why'", smells[1].detail)

    def test_a_table_of_recorded_output_shows(self):
        body = f"<section><h2>Pace</h2><p>{LOREM * 6}</p><table><tr><td>12 commits/h</td></tr></table></section>"
        self.assertEqual(show_tell_smells({"/": self.page(body)}), ())

    def test_icons_in_controls_and_decoration_do_not_count_as_showing(self):
        body = f'<p>{LOREM}</p><button><svg></svg>Go</button><svg aria-hidden="true"></svg>'
        self.assertEqual([s.code for s in show_tell_smells({"/": self.page(body)})], ["show-missing"])

    def test_one_picture_does_not_carry_a_wall_of_words(self):
        body = f'<img src="/a.png" alt="Atlas"><p>{LOREM * 15}</p>'
        self.assertEqual([s.code for s in show_tell_smells({"/": self.page(body)})], ["tell-heavy-page"])

    def test_a_section_that_tells_without_showing_is_named_even_when_the_page_shows(self):
        body = f'<section><h2>Shown</h2><img src="/a.png" alt=""></section><section><h2>Told</h2><p>{LOREM * 7}</p></section>'
        smells = show_tell_smells({"/": self.page(body)})
        self.assertEqual([(s.code, s.detail[:6]) for s in smells], [("tell-without-show", "'Told'")])


if __name__ == "__main__":
    unittest.main()
