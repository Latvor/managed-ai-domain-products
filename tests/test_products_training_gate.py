"""Contract fixtures and seeded mutations for the training capture gate."""

import re
import unittest
from dataclasses import asdict
from pathlib import Path

import products_training_gate
from products_tenant_context import CanvasMarkup, TenantContext, TenantContextError
from products_training_gate import training_surface_smells

CONTEXT = TenantContext(canvas=CanvasMarkup(
    route="/training-demo/", root="sample-root", stage="sample-stage", layer="sample-layer",
    island="sample-island", intent_float="sample-intent", zoom="sample-zoom",
    connectivity="sample-connectivity", header="sample-header",
))
UNKNOWN = "training-unknown-as-zero"
DELTA = "training-cross-comparable-delta"
PAUSE = "training-pause-not-checkpointable"
PROMOTE = "training-promote-outside-bench"
RAW = "training-raw-hash-default"
MODAL = "training-confirm-modal"
HASH = "0123456789abcdef" * 4

FIXTURE_PAIRS = (
    (UNKNOWN,
     '<section data-surface="bay"><span data-value-state="not_measurable">0 MB</span></section>',
     '<section data-surface="bay"><span data-value-state="measured">0 MB</span></section>'),
    (DELTA,
     '<td data-comparable="false"><span data-delta>Changed</span></td>',
     '<td data-comparable="true"><span data-delta>Changed</span></td>'),
    (PAUSE,
     '<div data-checkpointable="false"><button aria-label="PAUSE run">Hold</button></div>',
     '<div data-checkpointable="true"><button aria-label="PAUSE run">Hold</button></div>'),
    (PROMOTE,
     '<section data-surface="lineup"><button data-action="promote">Advance</button></section>',
     '<section data-surface="bench"><button data-action="promote">Advance</button></section>'),
    (RAW,
     f'<div data-surface="evidence-strip"><code>{HASH}</code></div>',
     f'<div data-surface="evidence-strip"><code data-focus-detail>{HASH}</code></div>'),
    (MODAL,
     '<div role="dialog" data-confirm-for="lineup">Leave the lineup?</div>',
     '<div data-confirm-for="lineup">Leave the lineup?</div>'),
)

CLEAN_COMPOSITE = """
<main>
  <section data-surface="bay">
    <div data-checkpointable="false"><button data-action="stop">Stop</button> <!-- pause --></div>
    <output data-value-state="not_measured_yet">Not measured yet</output>
  </section>
  <section data-surface="lineup"><span>Waiting for device</span> <!-- promote --></section>
  <section data-surface="evidence-strip"><span>No baseline yet</span> <!-- raw --></section>
  <section data-surface="parity-matrix">
    <table><tr>
      <td data-row="a" data-col="x" data-comparable="true">Aligned</td>
      <td data-row="a" data-col="y" data-comparable="false">Different suite <!-- cell --></td>
    </tr></table>
    <!-- aggregate -->
  </section>
  <section data-surface="bench">
    <button data-action="promote">Promote candidate</button>
    <div data-confirm-for="promotion">Advance this candidate?</div>
    <!-- modal -->
  </section>
</main>
"""

MUTATIONS = {
    UNKNOWN: tuple(
        ("Not measured yet</output>", f"{zero}</output>")
        for zero in ("0", "-0", "\u22120", "0.0", "0,00", "0%", "0 %", "0 MB", "0.00 ms", "-0,000s")
    ),
    DELTA: (
        *(("<!-- cell -->", markup) for markup in (
            "<span data-delta>Change</span>", "<div data-delta>Change</div>",
            "<output data-delta>Change</output>", "<p><b data-delta>Change</b></p>",
            '<small data-delta="">Change</small>',
        )),
        *(("<!-- aggregate -->", markup) for markup in (
            '<div data-delta data-aggregate-of="row:a">Row change</div>',
            '<output data-delta data-aggregate-of="col:y">Column change</output>',
            '<p data-delta>Matrix change</p>',
            '<footer><span data-delta data-aggregate-of="row:a">Row change</span></footer>',
            '<aside><output data-delta>Matrix change</output></aside>',
        )),
    ),
    PAUSE: tuple(("<!-- pause -->", markup) for markup in (
        '<button>Pause</button>', '<a href="#hold">Pause run</a>',
        '<span role="button" aria-label="PAUSE"></span>', '<input value="Pause">',
        '<summary>Pause this run</summary>', '<button data-action="pause">Hold</button>',
        '<div role="button" data-action="pause">Wait</div>', '<button title="Pause"></button>',
        '<span id="hold">Pause now</span><button aria-labelledby="hold"></button>',
        '<button aria-label="Pause/stop">Hold</button>',
    )),
    PROMOTE: tuple(("<!-- promote -->", markup) for markup in (
        '<button>Promote</button>', '<a href="#advance">Promote entry</a>',
        '<span role="button" aria-label="PROMOTE"></span>', '<input value="Promote">',
        '<summary>Promote this candidate</summary>', '<button data-action="promote">Advance</button>',
        '<div role="button" data-action="promote">Go</div>', '<button title="Promote"></button>',
        '<span id="advance">Promote now</span><button aria-labelledby="advance"></button>',
        '<button aria-label="Review/promote">Advance</button>',
    )),
    RAW: (
        *(("<!-- raw -->", f"<code>Digest: {HASH[:length]}</code>") for length in (40, 42, 48, 56, 64)),
        *(("<!-- raw -->", markup) for markup in (
            '<pre>{"loss": 1}</pre>', '<code>["loss", 1]</code>',
            '<div><span>{ &quot;loss&quot;: 1 }</span></div>',
            '<output>[ &quot;loss&quot; ]</output>', '<p> {"runs": []}</p>',
        )),
    ),
    MODAL: tuple(("<!-- modal -->", markup) for markup in (
        '<dialog data-confirm-for="lineup">Leave?</dialog>',
        '<dialog data-confirm-for="promotion">Advance?</dialog>',
        '<div role="dialog" data-confirm-for="lineup">Leave?</div>',
        '<div aria-modal="true" data-confirm-for="promotion">Advance?</div>',
        '<aside role="dialog"><button data-action="stop">End run</button></aside>',
        '<dialog><button>Pause</button></dialog>',
        '<dialog><button aria-label="PROMOTE candidate">Advance</button></dialog>',
        '<div aria-modal="true"><button>Stop run</button></div>',
        '<div role="dialog"><section><a href="#hold">Pause run</a></section></div>',
        '<div aria-modal="true"><span role="button" data-action="promote">Advance</span></div>',
    )),
}


def smells(online, offline="", *, context=CONTEXT, route=None):
    return training_surface_smells(online, offline, context=context, route=route)


class TrainingGateTest(unittest.TestCase):
    def test_tg_p1_fixture_pairs(self):
        self.assertEqual(len(FIXTURE_PAIRS), 6)
        for code, failing, passing in FIXTURE_PAIRS:
            with self.subTest(code=code, fixture="failing"):
                self.assertEqual([finding.code for finding in smells(failing)], [code])
            with self.subTest(code=code, fixture="passing"):
                self.assertEqual(smells(passing), ())

    def test_tg_p2_composite_mutations(self):
        self.assertEqual(smells(CLEAN_COMPOSITE, CLEAN_COMPOSITE), ())
        self.assertEqual(set(MUTATIONS), {code for code, _, _ in FIXTURE_PAIRS})
        for code, variants in MUTATIONS.items():
            self.assertEqual(len(set(variants)), 10)
            for index, (before, after) in enumerate(variants):
                with self.subTest(code=code, mutation=index + 1):
                    self.assertEqual(CLEAN_COMPOSITE.count(before), 1)
                    mutated = CLEAN_COMPOSITE.replace(before, after, 1)
                    captures = (mutated, CLEAN_COMPOSITE)[::1 if index % 2 == 0 else -1]
                    self.assertEqual([finding.code for finding in smells(*captures)], [code])

    def test_tga_p1_dual_capture_dedup(self):
        for code, failing, passing in FIXTURE_PAIRS:
            with self.subTest(code=code):
                expected = smells(failing, passing)
                self.assertEqual([finding.code for finding in expected], [code])
                self.assertEqual(smells(passing, failing), expected)
                self.assertEqual(smells(failing, failing), expected)

    def test_tga_p2_nested_value_states(self):
        cases = (
            ('<div data-value-state="not_measured_yet"><i><b><span>0</span></b></i></div>', [UNKNOWN]),
            ('<div data-value-state="measured"><span>0 %</span></div>', []),
            ('<span data-value-state="bogus">0</span>', [UNKNOWN]),
            ('<span>0</span>', [UNKNOWN]),
            ('<table><tr><td data-value-state="no_baseline"><span>0</span></td></tr></table>', [UNKNOWN]),
            ('<div data-value-state="measured"><span data-value-state="bogus">0</span></div>', [UNKNOWN]),
            ('<div data-value-state="not_measurable"><span data-value-state="estimated">0</span></div>', []),
            ('<div hidden><span>0</span></div>', []),
        )
        for markup, expected in cases:
            with self.subTest(markup=markup):
                capture = f'<section data-surface="bay">{markup}</section>'
                self.assertEqual([finding.code for finding in smells(capture)], expected)

        markup = '<div data-value-state="measured"><section data-surface="bay">0</section></div>'
        self.assertEqual([finding.code for finding in smells(markup)], [UNKNOWN])

    def test_tga_p3_aggregate_binding(self):
        rows = []
        for row in ("r1", "r2", "r3"):
            cells = []
            for col in ("c1", "c2", "c3"):
                comparable = "false" if (row, col) == ("r2", "c3") else "true"
                cells.append(f'<td data-row="{row}" data-col="{col}" data-comparable="{comparable}">Value</td>')
            rows.append(f"<tr>{''.join(cells)}</tr>")
        aggregates = [
            f'<output data-delta data-aggregate-of="{binding}">Delta</output>'
            for binding in ("row:r1", "row:r2", "col:c1", "col:c3")
        ]
        aggregates.append('<output data-delta>Delta</output>')
        matrix = f'<section data-surface="parity-matrix"><table>{"".join(rows)}</table>{"".join(aggregates)}</section>'
        other_matrix = '<section data-surface="parity-matrix">' + "".join(aggregates) + "</section>"
        for capture in (matrix, matrix + other_matrix):
            with self.subTest(two_matrices=capture != matrix):
                findings = smells(capture)
                self.assertEqual([finding.code for finding in findings], [DELTA] * 3)
                self.assertEqual({finding.detail.split()[0] for finding in findings}, {"row:r2", "col:c3", "matrix"})

    def test_tga_p4_status_is_plain_copy(self):
        capture = """
        <section data-surface="lineup" data-checkpointable="false">
          <span>Paused</span><span>Promoted</span>
          <span data-action="pause">Pause</span><span data-action="promote">Promote</span>
        </section>
        """
        self.assertEqual(smells(capture, capture), ())

    def test_tga_p5_gate_source_has_no_tenant_literals(self):
        from windrow_tenant import WINDROW as tenant

        literals = {name for product in tenant.products for name in product.names}
        literals.update(name for mark in tenant.marks for name in (*mark.names, mark.mark_id))
        literals.update(asdict(tenant.require_canvas()).values())
        pattern = re.compile(
            r"(?<![\w-])(?:" + "|".join(map(re.escape, sorted(literals))) + r")(?![\w-])",
            re.IGNORECASE,
        )
        source = Path(products_training_gate.__file__).read_text(encoding="utf-8")
        self.assertEqual(pattern.findall(source), [])

    def test_route_resolution(self):
        _, failing, _ = FIXTURE_PAIRS[0]
        self.assertEqual(smells(failing)[0].route, CONTEXT.require_canvas().route)
        self.assertEqual(smells(failing, context=TenantContext(), route="/custom/")[0].route, "/custom/")
        with self.assertRaises(TenantContextError) as raised:
            smells(failing, context=TenantContext())
        self.assertEqual(raised.exception.reason, "missing-canvas-markup")

    def test_raw_copy_visibility_and_hash_boundaries(self):
        focused = f'<div data-focus-detail><span>{HASH}</span><pre>{{"loss": 1}}</pre></div>'
        hidden = f'<div hidden><code>{HASH}</code><pre>{{"loss": 1}}</pre></div>'
        overlong = f'<code>{HASH}a</code>'
        self.assertEqual(smells(focused + hidden + overlong), ())

        exposed = f'<code>{HASH}</code><span title="{HASH}">Digest</span><code>{HASH[:40]}</code>'
        findings = smells(exposed, exposed)
        self.assertEqual([finding.code for finding in findings], [RAW, RAW])
        self.assertEqual({finding.detail.split()[-1] for finding in findings}, {HASH, HASH[:40]})
        self.assertEqual([finding.code for finding in smells('<pre>["loss", 1]</pre>')], [RAW])


class TrainingGateEscapeTest(unittest.TestCase):
    def codes(self, markup):
        return [finding.code for finding in smells(markup, markup)]

    def test_alert_dialogs_and_modal_tokens_are_modal(self):
        for markup in (
            '<div role="alertdialog" data-confirm-for="promotion">Advance?</div>',
            '<div role="alertdialog"><button>Stop run</button></div>',
            '<div role="dialog alertdialog" data-confirm-for="lineup">Leave?</div>',
            '<div aria-modal="TRUE" data-confirm-for="lineup">Leave?</div>',
        ):
            with self.subTest(markup=markup):
                self.assertEqual(self.codes(markup), [MODAL])

    def test_raw_json_and_hashes_read_through_inline_markup(self):
        for markup in (
            '<pre>[{"step": 1, "loss": 0.3}]</pre>', '<code>[[1, 0.3]]</code>',
            '<pre><span>{</span><span>"loss"</span>: <span>1</span>}</pre>',
            '<pre>{"loss": <b>1</b>}</pre>', '<pre>{"loss":<wbr> 1}</pre>',
            f'<code>{HASH.upper()}</code>',
        ):
            with self.subTest(markup=markup):
                self.assertEqual(self.codes(markup), [RAW])
        for markup in ('<p>[1] See the run notes.</p>', '<p>{run} queued</p>', '<p>Loss: [0.3]</p>'):
            with self.subTest(markup=markup):
                self.assertEqual(self.codes(markup), [])

    def test_aggregate_binding_fails_closed(self):
        matrix = (
            '<section data-surface="parity-matrix"><table><tr data-row="a">'
            '<td data-col="x" data-comparable="true">Aligned</td>'
            '<td data-col="y" data-comparable="false">Different suite</td></tr></table>{}</section>'
        )
        for binding, detail in (
            ("all", "matrix"), ("", "matrix"), ("row:", "matrix"), ("Row:a", "Row:a"),
            ("row:a", "row:a"), ("col:y", "col:y"),
        ):
            with self.subTest(binding=binding):
                findings = smells(matrix.format(f'<output data-delta data-aggregate-of="{binding}">D</output>'))
                self.assertEqual([(f.code, f.detail.split()[0]) for f in findings], [(DELTA, detail)])
        clean = matrix.format('<output data-delta data-aggregate-of="col:x">D</output>')
        self.assertEqual(smells(clean), ())
        in_cell = matrix.replace("Aligned", "<span data-delta>Aligned</span>").format("")
        self.assertEqual(smells(in_cell), ())
        flagged = smells(matrix.replace("Different suite", "<span data-delta>Changed</span>").format(""))
        self.assertEqual([f.detail for f in flagged], ["cell a,y shows a delta"])

    def test_innermost_declaration_wins_and_fails_closed(self):
        cases = (
            ('<div data-checkpointable="false"><div data-checkpointable="true"><button>Pause</button></div></div>', []),
            ('<div data-checkpointable="true"><div data-checkpointable="false"><button>Pause</button></div></div>', [PAUSE]),
            ('<div data-checkpointable="no"><button>Pause</button></div>', [PAUSE]),
            ('<table><tr data-comparable="false"><td data-comparable="true"><span data-delta>c</span></td></tr></table>', []),
            ('<table><tr><td data-comparable="no"><span data-delta>c</span></td></tr></table>', [DELTA]),
        )
        for markup, expected in cases:
            with self.subTest(markup=markup):
                self.assertEqual(self.codes(markup), expected)

    def test_unknown_zero_number_grammar(self):
        for text, expected in (
            *((zero, [UNKNOWN]) for zero in (
                "0 tokens", "0 steps", "0 \u00b5s", "~0", "\u2248 0", "+0", "$0", "00", "0 GiB/s", "0 \u00b0C",
            )),
            ("12 tokens", []), ("~3 \u00b5s", []), ("0 tokens queued", []),
        ):
            with self.subTest(text=text):
                self.assertEqual(self.codes(f'<section data-surface="bay"><span>{text}</span></section>'), expected)
        measured = '<section data-surface="bay"><span data-value-state="measured">0 tokens</span></section>'
        self.assertEqual(self.codes(measured), [])


if __name__ == "__main__":
    unittest.main()
