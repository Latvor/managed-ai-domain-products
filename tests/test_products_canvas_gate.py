import copy
import unittest
from dataclasses import replace

from windrow_tenant import WINDROW

from products_canvas_gate import (
    DOMAIN_CANVAS_EXTENSION_PROFILE,
    canvas_chrome_smells,
    extension_smells,
)
from products_tenant_context import CanvasMarkup, TenantContextError


def say(*words):
    """Retired copy is assembled at run time so a repository scan finds only live occurrences."""
    return " ".join(words)


ROOM = "Work" + "room"
INDICATOR = (
    '<div class="lvc-connectivity" data-phase="offline"><span role="status">Offline</span>'
    '<span class="lvc-countdown">retry in 5 s</span>'
    '<button type="button" class="lvc-retry">Retry now</button></div>'
)
ZOOM = (
    '<div class="lvc-zoom" role="group" aria-label="Zoom">'
    '<button type="button" class="lvc-icon-button" aria-label="Zoom in"><span aria-hidden="true">+</span></button>'
    '<button type="button" class="lvc-icon-button" aria-label="Zoom out"><span aria-hidden="true">\N{MINUS SIGN}</span></button>'
    "</div>"
)
INTENT = (
    '<div class="lvc-intent-float"><form class="lvc-intent" style="max-inline-size: 40rem">'
    '<textarea class="lvc-intent-field" rows="1" aria-label="Intent" placeholder="Ask or tell Rivetrun…"></textarea>'
    '<button type="submit" class="lvc-icon-button lvc-intent-send" aria-label="Send">'
    '<svg aria-hidden="true"><title>Return</title><path d="M3 8h9"></path></svg></button></form></div>'
)
# Map content is the work itself: its words and repeated card actions are not chrome.
LAYER = (
    '<ul class="lvc-island"><li><button class="lvc-object" aria-label="Bring the store online">●</button></li>'
    '<li><button class="lvc-object" aria-label="Price page copy">●</button></li></ul>'
    '<section class="lvc-card"><h3>Price page copy</h3><button class="lvc-card-action">Ask</button></section>'
    '<section class="lvc-card"><h3>Store launch</h3><button class="lvc-card-action">Ask</button></section>'
)


def canvas(*, offline=False, header="", stage="", intent=INTENT, zoom=ZOOM, guide="", expanded="false", layer=LAYER):
    indicator = INDICATOR if offline else ""
    greyscale = ' data-offline="true"' if offline else ""
    return (
        "<!doctype html><html><head><title>Rivetrun Atlas</title></head><body>"
        f'<div class="lvc" data-view="canvas"{greyscale}><header class="lvc-header">'
        '<span class="lvc-brand"><img class="lvc-mark" src="/brand/mark.svg" alt="">'
        '<span class="lvc-product">Rivetrun</span><span class="lvc-surface-name">Atlas</span></span>'
        f'<span class="lvc-controls">{indicator}'
        '<button type="button" class="lvc-icon-button" aria-label="Show list"><svg aria-hidden="true"></svg></button>'
        f'<button type="button" class="lvc-icon-button" aria-label="Guide" aria-expanded="{expanded}">'
        f'<span aria-hidden="true">?</span></button>{header}</span></header>'
        f'<main class="lvc-stage" aria-label="Atlas"><div class="lvc-layer">{layer}</div>{zoom}{guide}{intent}{stage}'
        "</main></div></body></html>"
    )


EXTENSION = {
    "profile": DOMAIN_CANVAS_EXTENSION_PROFILE,
    "domain": "products",
    "title": "Products",
    "version": "1.8.0",
    "objectKinds": [
        {"kind": "products.route", "title": "Route", "glyph": "R", "hoverFields": ["stage", "blocking"]},
        {"kind": "products.claim", "title": "Claim", "glyph": "C", "hoverFields": ["modality"]},
    ],
    "assetBrowsers": [{"id": "routes", "title": "Routes", "glyph": "R", "objectKinds": ["products.route"], "chart": "none"}],
    "intentActions": [{"id": "explain", "title": "Explain", "appliesTo": ["products.route"], "prompt": "Explain {title}"}],
}
OTHERS = [dict(EXTENSION, domain="code", objectKinds=[{"kind": "code.file", "title": "File", "glyph": "F", "hoverFields": ["owner"]}])]


def smells(online=None, offline=None, extensions=None, context=WINDROW):
    return canvas_chrome_smells(
        canvas() if online is None else online,
        canvas(offline=True) if offline is None else offline,
        [*OTHERS, EXTENSION] if extensions is None else extensions,
        context=context,
    )


def codes(found):
    return sorted({s.code for s in found})


class CanvasChromeGateTest(unittest.TestCase):
    def test_rivetrun_canvas_with_products_extension_passes(self):
        self.assertEqual(smells(), ())

    def test_open_guide_after_question_control_is_on_demand(self):
        guide = '<aside class="lvc-guide" aria-label="Guide"><p>Circles are tasks.</p></aside>'
        self.assertEqual(smells(online=canvas(guide=guide, expanded="true")), ())

    def test_static_bottom_composer_half_is_refused(self):
        docked = (
            '<section class="composer-pane" style="height: 50%"><label for="c">Ask</label>'
            '<textarea id="c"></textarea><button>Send</button></section>'
        )
        found = smells(online=canvas(intent="", stage=docked), offline=canvas(offline=True, intent="", stage=docked))
        self.assertEqual(codes(found), ["intent-bar-missing", "static-composer-half"])
        self.assertIn("outside the floating bar", found[-1].detail + found[-2].detail)

    def test_docked_band_inside_the_float_is_still_a_half(self):
        band = INTENT.replace('<form class="lvc-intent"', '<form class="lvc-intent" data-dock="bottom"')
        self.assertEqual(codes(smells(online=canvas(intent=band))), ["static-composer-half"])
        tall = INTENT.replace("max-inline-size: 40rem", "block-size: 45vh")
        self.assertEqual(codes(smells(online=canvas(intent=tall))), ["static-composer-half"])

    def test_words_in_the_floating_bar_are_refused(self):
        for words in (say("Say", "what", "you", "want"), say("Draft", "it")):
            with self.subTest(words=words):
                labelled = INTENT.replace("<textarea", f"<p>{words}</p><textarea")
                found = smells(online=canvas(intent=labelled))
                self.assertEqual(codes(found), ["intent-bar-label", "retired-chrome-copy"])
        placeholder = INTENT.replace("Ask or tell Rivetrun…", say("Say", "what", "you", "want"))
        self.assertEqual(codes(smells(online=canvas(intent=placeholder))), ["retired-chrome-copy"])

    def test_online_connection_noise_is_refused(self):
        for header in (
            f"<span>{say('Live', 'connection')}</span>",
            f'<span class="status">{say("Up", "to", "date")}</span>',
            '<span class="pill">Online</span>',
            '<span class="pill">Connected</span>',
        ):
            with self.subTest(header=header):
                self.assertIn("online-connection-noise", codes(smells(online=canvas(header=header))))
        visible_indicator = canvas(header=INDICATOR.replace("offline", "connected"))
        self.assertIn("online-connection-noise", codes(smells(online=visible_indicator)))
        greyscale = canvas().replace('class="lvc" data-view', 'class="lvc" data-offline="true" data-view')
        self.assertEqual(codes(smells(online=greyscale)), ["online-greyscale"])

    def test_offline_needs_greyscale_retry_timer_and_retry_now(self):
        cases = {
            "offline-not-greyscale": canvas(offline=True).replace(' data-offline="true"', ""),
            "offline-timer-missing": canvas(offline=True).replace("retry in 5 s", "trying again soon"),
            "offline-retry-missing": canvas(offline=True).replace(
                '<button type="button" class="lvc-retry">Retry now</button>', ""),
            "offline-indicator-missing": canvas(offline=True).replace(INDICATOR, ""),
        }
        for code, offline in cases.items():
            with self.subTest(code=code):
                self.assertEqual(codes(smells(offline=offline)), [code])
        clock = canvas(offline=True).replace("retry in 5 s", "next try 0:30")
        self.assertEqual(smells(offline=clock), ())

    def test_duplicate_read_as_list_controls_are_refused(self):
        twice = say("Read", "as", "a", "list")
        header = f"<button>{twice}</button>"
        found = smells(online=canvas(header=header, stage=f'<button class="tab">{twice}</button>'))
        self.assertEqual(codes(found), ["duplicate-control-label", "retired-chrome-copy"])
        self.assertIn("2 controls", next(s.detail for s in found if s.code == "duplicate-control-label"))

    def test_static_legend_and_missing_question_control_are_refused(self):
        wall = '<aside class="icon-guide"><dl><dt>●</dt><dd>Task</dd><dt>◆</dt><dd>Decision</dd></dl></aside>'
        self.assertEqual(codes(smells(online=canvas(stage=wall))), ["static-legend"])
        no_trigger = canvas().replace('<span aria-hidden="true">?</span>', "Help")
        self.assertEqual(codes(smells(online=no_trigger)), ["guide-trigger-missing"])

    def test_giant_or_docked_zoom_controls_are_refused(self):
        giant = ZOOM.replace('class="lvc-icon-button" aria-label="Zoom in"', 'class="zoom-xl" aria-label="Zoom in"')
        self.assertEqual(codes(smells(online=canvas(zoom=giant))), ["zoom-oversized"])
        sized = ZOOM.replace('aria-label="Zoom out"', 'aria-label="Zoom out" style="width: 72px; height: 72px"')
        self.assertEqual(codes(smells(online=canvas(zoom=sized))), ["zoom-oversized"])
        worded = ZOOM.replace('<span aria-hidden="true">+</span>', "Zoom in +")
        self.assertEqual(codes(smells(online=canvas(zoom=worded))), ["zoom-oversized"])
        docked = canvas(zoom="", stage='<footer class="toolbar"><button>+</button><button>-</button></footer>')
        self.assertEqual(codes(smells(online=docked)), ["zoom-not-floating"])

    def test_retired_names_and_labels_are_refused_anywhere_in_the_canvas(self):
        for words in (
            say("Shared", "workspace"), ROOM, say("Sample", "work"), say("How", "was", "this", "made"),
            "per " + "se" + "at",
        ):
            with self.subTest(words=words):
                found = smells(online=canvas(header=f"<span>{words}</span>"))
                self.assertEqual(codes(found), ["retired-chrome-copy"])
        in_layer = canvas(layer=LAYER + f"<p>{say('How', 'this', 'was', 'made')}</p>")
        self.assertEqual(codes(smells(online=in_layer)), ["retired-chrome-copy"])

    def test_single_goal_chooser_is_clutter(self):
        select = '<select aria-label="Goal"><option>Ship pricing</option></select>'
        tabs = '<div role="tablist"><button role="tab" aria-selected="true">Ship pricing</button></div>'
        for header in (select, tabs):
            with self.subTest(header=header):
                self.assertEqual(codes(smells(online=canvas(header=header))), ["single-choice-chooser"])
        two = '<select aria-label="Goal"><option>Ship pricing</option><option>Fix sign-in</option></select>'
        self.assertEqual(smells(online=canvas(header=two)), ())

    def test_missing_canvas_root_is_refused(self):
        self.assertIn("canvas-root-missing", codes(smells(online="<main><textarea></textarea></main>")))
        self.assertIn("canvas-root-missing", codes(smells(offline="<main></main>")))


class DomainCanvasExtensionTest(unittest.TestCase):
    def test_products_extension_must_be_registered_once(self):
        self.assertEqual(codes(smells(extensions=OTHERS)), ["extension-unregistered"])
        self.assertEqual(codes(smells(extensions=[EXTENSION, EXTENSION])), ["extension-duplicate"])

    def test_extension_contract_smells(self):
        cases = {
            "extension-profile": {"profile": "domain-canvas-extension/0"},
            "extension-kinds-missing": {"objectKinds": []},
            "extension-kind-namespace": {"objectKinds": [{"kind": "code.file", "title": "F", "glyph": "F", "hoverFields": ["x"]}]},
            "extension-hover-missing": {"objectKinds": [{"kind": "products.route", "title": "R", "glyph": "R", "hoverFields": []}]},
            "extension-retired-copy": {"intentActions": [{"id": "d", "title": say("Draft", "it"), "appliesTo": ["products.route"], "prompt": "x"}]},
        }
        for code, change in cases.items():
            with self.subTest(code=code):
                extension = {**copy.deepcopy(EXTENSION), **change}
                self.assertEqual(codes(extension_smells([extension], "products", "/atlas/", WINDROW)), [code])

    def test_other_domains_are_judged_by_their_own_name(self):
        self.assertEqual(extension_smells(OTHERS, "code", "/atlas/", WINDROW), [])


class TenantMarkupTest(unittest.TestCase):
    def test_the_canvas_markup_and_route_are_the_tenants_own(self):
        renamed = CanvasMarkup(
            route="/board/", root="kb", stage="kb-stage", layer="kb-layer", island="kb-island",
            intent_float="kb-ask", zoom="kb-zoom", connectivity="kb-net", header="kb-head",
        )
        tenant = replace(WINDROW, canvas=renamed, retired_chrome=(), retired_terms=())
        classes = {"lvc-intent-float": "kb-ask", "lvc-connectivity": "kb-net", "lvc-header": "kb-head"}

        def rename(markup):
            for old, new in (*classes.items(), ("lvc-", "kb-"), ('class="lvc"', 'class="kb"')):
                markup = markup.replace(old, new)
            return markup

        self.assertEqual(smells(rename(canvas()), rename(canvas(offline=True)), context=tenant), ())
        found = smells(context=tenant)
        self.assertIn(("canvas-root-missing", "/board/"), [(s.code, s.route) for s in found])

    def test_a_tenant_without_canvas_markup_is_refused(self):
        with self.assertRaises(TenantContextError) as caught:
            smells(context=replace(WINDROW, canvas=None))
        self.assertEqual(caught.exception.reason, "missing-canvas-markup")


class DeterminismTest(unittest.TestCase):
    def test_equal_captures_give_equal_ordered_smells(self):
        online = canvas(header=f"<span>{say('Live', 'connection')}</span><span>{ROOM}</span>", intent="")
        first = smells(online=online, extensions=[])
        self.assertEqual(first, smells(online=online, extensions=[]))
        self.assertEqual(list(first), sorted(first))
        self.assertEqual(len(first), len(set(first)))

    def test_tenant_parameterized_policy_overrides_defaults_and_emits_observation(self):
        from products_canvas_gate import CanvasObservationPolicy, observe_canvas_chrome

        custom_policy = CanvasObservationPolicy(
            max_zoom_px=80, require_guide_trigger=False, require_quiet_intent_bar=False
        )
        obs = observe_canvas_chrome(
            canvas(), canvas(offline=True), [EXTENSION], context=WINDROW, policy=custom_policy
        )
        self.assertEqual(obs["mode"], "observation")
        self.assertEqual(obs["schema"], "products-canvas-chrome-observation/1")
        self.assertEqual(obs["observation_count"], 0)


if __name__ == "__main__":
    unittest.main()
