"""Replay the landing assertions offline against pinned examples.

The product capture supplies the public route inventory and the desktop graph scene.
The HTML and viewport observations below are a synthetic companion for exercising
the assertions. They do not represent served pages or browser font measurements.
"""

import json
import re
import unittest
from copy import deepcopy
from dataclasses import asdict, dataclass, replace
from html import escape
from urllib.parse import urlsplit

from product_capture_fixture import ROOT, World, digest, encode
from verification_replay import Viewport

from products_capture_fidelity import read_manifest, read_scene
from products_claim_gate import KINDS, claim_wording_smells
from products_first_result import first_result_report, first_result_smells
from products_page_reading import (
    accessible_name,
    ancestors,
    is_control,
    phrase_hits,
    phrase_pattern,
    read_page,
    segments_of,
    text_of,
    visible_elements,
)
from products_positioning_gate import positioning_smells
from products_tenant_context import discover_tenant_context

CAPTURE_COMMIT = "0123456789abcdef0123456789abcdef01234567"
PINS = {
    "product-capture/manifest.json": "d802049da159cfc33fe077336eb985843c6334290543aaca4acc533435a8fc72",
    "product-capture/tenant-records.json": "da098804628406cf035cdcda2a75aa53dd32bc63a17bca17d325c90ccf9a87c5",
    "landing-competence/conversion-register-b.json": "c93b8694647b14dddac4dede9edb6a433627a40684609ed6fb20718eb0f84a2c",
    "landing-competence/first-result-exercise.json": "4eecc65beb099459506981ee51535a6b8682bdcbbf95b84dd5c13c71449e9ceb",
    "landing-competence/first-result-trial.json": "eda59a3015f05961811e98f7105dd9135467529d63e8a4a2dbe05d148518c698",
}
LANDING = "/"
PRODUCT = "/product/"
UNIVERSAL = "Every agent run finishes in under a minute"
HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
CLAIM_CUE = re.compile(r"^(?:peak|projection|check):|\b(?:\d[\d,]* commits?|agent runs?)\b", re.I)

# These strings describe the synthetic pages independently of the register and exercise.
DEFINITIONS = """<p>{product} turns your release notes into a digest.</p>
<p>The maker builds the note summarizer.</p>
<p>A workspace lets you save and share digests.</p>
<p>The plan bills per workspace per month.</p>"""
LANDING_MARKUP = """<main>
  <h1 id="buyer-result">3 changes: CSV export, login fix, faster search</h1>
  {definitions}
  <figure id="first-result" data-scene-node="search-win">
    <figcaption>Faster search</figcaption>
  </figure>
  <a id="primary-action" href="/product/#sample-digest">Open the sample digest</a>
  <ul id="buyer-claims">
    <li>Peak: 52 commits landed in the busiest hour of one two-hour window on our own work.</li>
    <li>Projection: if that peak held for a 40-hour week, it would come to an estimated 2,080 commits.</li>
    <li>Check: 41 of 44 sampled commits passed their required gate checks.</li>
  </ul>
  <p id="provenance"><a href="/product/#throughput-window">Read the throughput source</a></p>
  <p role="alert" data-state="sample">This digest uses example release notes.</p>
  <p role="alert" data-state="availability">You need a trial account to generate your own digest.</p>
</main>"""
PRODUCT_MARKUP = """<main>
  <article id="sample-digest">
    <h1>Sample digest</h1>
    <p>3 changes: CSV export, login fix, faster search</p>
  </article>
  {definitions}
  <section id="throughput-window" data-revision="3" data-namespace="example-receipts" data-sha256="{source_digest}">
    <h2>Throughput source</h2>
    <p>2026-11-30T14:00:00+00:00 to 2026-11-30T16:00:00+00:00</p>
    <p>Our own work on one workstation in one fixed two-hour window.</p>
  </section>
  <a href="/">Open the landing summary</a>
</main>"""


@dataclass(frozen=True)
class View:
    viewport: Viewport
    result_box: tuple[float, float, float, float]
    action_box: tuple[float, float, float, float]
    result_font_px: int


@dataclass(frozen=True)
class Reading:
    observed: dict
    failures: tuple[str, ...]

    @property
    def verdict(self):
        return "fail" if self.failures else "pass"


def reading(observed, **checks):
    return Reading(observed, tuple(name for name, passed in checks.items() if not passed))


def by_id(document, identifier):
    matches = [element for element in visible_elements(document) if element.attrs.get("id") == identifier]
    return matches[0] if len(matches) == 1 else None


def follow(pages, destination):
    """Resolve a captured local route and, when given, a unique visible fragment."""
    url = urlsplit(destination)
    if url.scheme or url.netloc or url.query or not url.path.startswith("/") or url.path not in pages:
        return None
    document = read_page(pages[url.path])
    return by_id(document, url.fragment) if url.fragment else document


def claim_copy(document):
    region = by_id(document, "buyer-claims")
    statements = segments_of(region) if region is not None else []
    copy = segments_of(document)
    copy.extend(accessible_name(element, document) for element in visible_elements(document) if is_control(element))
    statements.extend(line for line in copy if CLAIM_CUE.search(line))
    return tuple(dict.fromkeys(statements))


def provenance_links(provenance):
    if provenance is None:
        return []
    return [
        element.attrs["href"] for element in visible_elements(provenance)
        if element.tag == "a" and is_control(element)
    ]


def specific_provenance(pages, links, sources):
    if len(links) != 1:
        return False
    target = follow(pages, links[0])
    if target is None:
        return False
    attributes = target.attrs
    return any(
        attributes.get("id") == source["id"]
        and attributes.get("data-namespace") == source["namespace"]
        and attributes.get("data-revision") == str(source["revision"])
        and attributes.get("data-sha256") == source["sha256"]
        for source in sources
    )


def warning_states(document):
    blocks = [
        element for element in visible_elements(document)
        if (element.tag in HEADINGS | {"p", "li"} or element.role == "alert")
        and not any(parent.role == "alert" for parent in ancestors(element))
    ]
    return [
        element.attrs.get("data-state", "").strip().casefold() if element.role == "alert" else None
        for element in blocks if text_of(element)
    ]


def claims_reading(pages, register):
    document = read_page(pages[LANDING])
    entries = register["claims"]
    claims = claim_copy(document)
    matches = [[entry for entry in entries if entry["text"] == statement] for statement in claims]
    unscoped = [statement for statement in claims if phrase_hits(statement, (("all",), ("every",), ("each",)))]
    smells = claim_wording_smells(register, route=LANDING)
    result = by_id(document, "buyer-result")
    provenance = by_id(document, "provenance")
    links = provenance_links(provenance)
    lines = segments_of(document)
    result_first = (
        bool(lines) and result is not None and provenance is not None
        and lines[0] == text_of(result) and result.span[0] < provenance.span[0]
    )
    warnings = warning_states(document)
    repeated = [left for left, right in zip(warnings, warnings[1:]) if left is not None and left == right]
    observed = {
        "smell_codes": sorted({smell.code for smell in smells}),
        "claims_seen": [rows[0]["kind"] if len(rows) == 1 else None for rows in matches],
        "claims_unscoped": unscoped,
        "first_text_is_result": result_first,
        "source_links": links,
        "repeated_warning_states": repeated,
    }
    # The wording gate validates observed window bounds and source pins, and checks sample counts.
    return reading(
        observed,
        claim_wording=smells == (),
        claim_mapping=bool(claims) and len(claims) == len(entries)
        and all(len(rows) == 1 and rows[0]["kind"] in KINDS for rows in matches),
        scope=not unscoped,
        result_first=result_first,
        provenance=specific_provenance(pages, links, [source for entry in entries for source in entry.get("sources", [])]),
        warnings="" not in warnings and not repeated,
    )


NOUNS = {
    "product": r"turns your release notes",
    "maker": r"builds the note summarizer",
    "workspace": r"lets you save and share digests",
    "plan": r"bills per workspace per month",
}
OUTCOME_NAME = re.compile(r"(?:Open|Read|View|Compare) (?:the )?(?!the$|more$|here$|it$)[\w-]+(?: [\w-]+)*", re.I)


def first_use_definitions(document, context):
    blocks = segments_of(document)
    observed = {}
    for word, explanation in NOUNS.items():
        mentions = [(word,)]
        if word == "product":
            mentions.extend(tuple(name.split()) for product in context.products for name in product.names)
        for block in blocks:
            hits = [match for phrase in mentions if (match := phrase_pattern(phrase).search(block))]
            if hits:
                first = min(hits, key=lambda match: match.start())
                observed[word] = bool(re.match(rf"\s+{explanation}\b", block[first.end():], re.I))
                break
    return observed


def route_language(markup, context):
    document = read_page(markup)
    elements = list(visible_elements(document))
    controls = [element for element in elements if is_control(element)]
    names = [accessible_name(control, document) for control in controls]
    # Read adjacent copy blocks, allowing a badge and heading to have different wrappers.
    blocks = [element for element in elements if "badge" in element.classes or element.tag in HEADINGS | {"p"}]
    badges = [
        text_of(badge) for badge, heading in zip(blocks, blocks[1:])
        if "badge" in badge.classes and heading.tag in HEADINGS
        and text_of(badge).casefold() == text_of(heading).casefold()
    ]
    copy = names + [text_of(element) for element in elements if element in controls or element.tag in HEADINGS]
    jargon = [hit for line in copy for hit in phrase_hits(line, context.internal_vocabulary)]
    jargon.extend(match.group() for line in copy for pattern in context.internal_ids for match in pattern.finditer(line))
    return {
        "nouns_defined_at_first_use": first_use_definitions(document, context),
        "controls_without_outcome": [name for name in names if not OUTCOME_NAME.fullmatch(name)],
        "redundant_badges": badges,
        "internal_terms": sorted(set(jargon)),
    }


def language_reading(pages, context):
    smells = positioning_smells(pages, context=context, positioned_routes=(LANDING,))
    routes = {route: route_language(markup, context) for route, markup in pages.items()}
    return reading(
        {"smell_codes": sorted({smell.code for smell in smells}), "routes": routes},
        positioning=smells == (),
        first_use=all(
            route["nouns_defined_at_first_use"] == dict.fromkeys(NOUNS, True) for route in routes.values()
        ),
        outcome_labels=all(not route["controls_without_outcome"] for route in routes.values()),
        badges=all(not route["redundant_badges"] for route in routes.values()),
        taxonomy=all(not route["internal_terms"] for route in routes.values()),
    )


def visible_share(box, viewport):
    left, top, width, height = box
    if width <= 0 or height <= 0:
        return 0.0
    visible_width = max(0, min(left + width, viewport.width_css_px) - max(left, 0))
    visible_height = max(0, min(top + height, viewport.height_css_px) - max(top, 0))
    return visible_width * visible_height / (width * height)


def visual_reading(pages, view, scene, exercise_bytes, trial, context):
    document = read_page(pages[LANDING])
    result = by_id(document, "first-result")
    action = by_id(document, "primary-action")
    name = accessible_name(action, document) if action is not None else ""
    destination = action.attrs.get("href", "") if action is not None else ""
    target = follow(pages, destination)
    exercise = json.loads(exercise_bytes)
    sample = exercise["expected_output"]["sample"]["headline"]
    headings = [] if target is None else [
        text_of(element) for element in visible_elements(target) if element.tag in HEADINGS
    ]
    reached = (
        action is not None and action.tag == "a" and is_control(action)
        and len(headings) == 1 and name.casefold() == f"open the {headings[0]}".casefold()
        and sample in segments_of(target)
    )
    share = visible_share(view.result_box, view.viewport)
    in_view = view.result_box[1] < view.viewport.height_css_px and share >= 0.5
    node = scene.node(result.attrs.get("data-scene-node")) if result is not None else None
    legible = node is not None and node.kind == "win" and bool(text_of(result)) and view.result_font_px >= 16
    smells = first_result_smells(exercise, context=context, route=LANDING)
    report = first_result_report(exercise_bytes, trial)
    return reading(
        {
            "exercise_smell_codes": [smell.code for smell in smells],
            "trial_smell_codes": [smell.code for smell in report.smells],
            "reproduced_share": report.reproduced_share,
            "identified_share": report.identified_share,
            "result_box_px": view.result_box,
            "result_visible_share": share,
            "result_in_first_viewport": in_view,
            "primary_action_name": name,
            "primary_destination": destination,
            "destination_reached": reached,
        },
        exercise=smells == (),
        trial=report.smells == () and report.reproduced_share == report.identified_share == 1.0,
        result_visibility=in_view,
        legibility=legible,
        action_visibility=action is not None and visible_share(view.action_box, view.viewport) == 1.0,
        destination=reached,
    )


def load_replay():
    data = {name: (ROOT.parent / name).read_bytes() for name in PINS}
    if {name: digest(body) for name, body in data.items()} != PINS:
        raise AssertionError("a landing replay input differs from its pinned edition")
    manifest_data, custody, _ = World().encoded()
    manifest = read_manifest(manifest_data)
    original = read_manifest(data["product-capture/manifest.json"])
    if manifest != original or manifest_data != data["product-capture/manifest.json"]:
        raise AssertionError("the re-encoded capture manifest differs from its pinned edition")
    landing = next(scene for scene in manifest.scenes if scene.route == LANDING)
    scene_bytes = custody(landing.scene_sha256)
    if scene_bytes is None or digest(scene_bytes) != landing.scene_sha256:
        raise AssertionError("the public landing scene is missing or has moved")
    scene = read_scene(scene_bytes)
    if (scene.width, scene.height) != (1440, 900):
        raise AssertionError("the pinned landing scene must have its desktop frame")
    context = discover_tenant_context(json.loads(data["product-capture/tenant-records.json"]))
    product = next(product for product in context.products if product.product_id == manifest.product_id)
    definitions = DEFINITIONS.format(product=escape(product.display_name))
    pages = {
        LANDING: LANDING_MARKUP.format(definitions=definitions),
        PRODUCT: PRODUCT_MARKUP.format(definitions=definitions, source_digest="1f" * 32),
    }
    if pages.keys() != {scene.route for scene in manifest.scenes}:
        raise AssertionError("synthetic markup must cover every public scene route")
    views = (
        View(Viewport("phone", 375, 812), (24, 322, 327, 96), (24, 436, 200, 44), 16),
        View(Viewport("desktop", 1440, 900), scene.node("search-win").box, (956.25, 616.25, 200, 44), 16),
    )
    return pages, views, scene, context, data


def replay_results():
    pages, views, scene, context, data = load_replay()
    register = json.loads(data["landing-competence/conversion-register-b.json"])
    exercise_bytes = data["landing-competence/first-result-exercise.json"]
    trial = json.loads(data["landing-competence/first-result-trial.json"])
    universal = deepcopy(register)
    first = universal["claims"][0]
    valid_text = first["text"]
    first["text"] = UNIVERSAL
    for key in ("timed", "scope", "covers"):
        del first[key]
    universal_pages = pages | {LANDING: pages[LANDING].replace(valid_text, UNIVERSAL, 1)}
    relabelled = pages | {LANDING: pages[LANDING].replace("Open the sample digest", "Learn more", 1)}
    unreachable = pages | {LANDING: pages[LANDING].replace('href="/product/#sample-digest"', 'href="#"', 1)}
    inputs = {"files": PINS, "pages": pages, "views": [asdict(view) for view in views]}
    rows = {name: {
        "receiver_edition": CAPTURE_COMMIT,
        "evidence": "synthetic companion to the pinned capture",
        "inputs_sha256": digest(encode(inputs | {"case": name})),
        "viewports": {},
    } for name in ("claims", "language", "visual")}

    def observe_visual(markup, frame):
        return visual_reading(markup, frame, scene, exercise_bytes, trial, context)

    for view in views:
        viewport = view.viewport
        left, _, width, height = view.result_box
        hidden = replace(view, result_box=(left, viewport.height_css_px + 1, width, height))
        for case, expected, controls in (
            ("claims", claims_reading(pages, register), {
                "universal_claim": (claims_reading(universal_pages, universal), ("claim_wording", "scope")),
            }),
            ("language", language_reading(pages, context), {
                "universal_claim": (language_reading(universal_pages, context), ()),
                "generic_label": (language_reading(relabelled, context), ("outcome_labels",)),
            }),
            ("visual", observe_visual(pages, view), {
                "hidden_result": (observe_visual(pages, hidden), ("result_visibility",)),
                "unreachable_action": (observe_visual(unreachable, view), ("destination",)),
            }),
        ):
            rows[case]["viewports"][viewport.class_] = {
                "size": [viewport.width_css_px, viewport.height_css_px],
                "expected_fixture": asdict(expected) | {"verdict": expected.verdict},
                "controls": {
                    name: asdict(actual) | {
                        "verdict": actual.verdict, "expected_failures": failures,
                    }
                    for name, (actual, failures) in controls.items()
                },
            }
    for row in rows.values():
        passed = all(
            view["expected_fixture"]["verdict"] == "pass" and all(
                control["failures"] == control["expected_failures"]
                and (control["expected_failures"] or control["observed"] == view["expected_fixture"]["observed"])
                for control in view["controls"].values()
            )
            for view in row["viewports"].values()
        )
        row["verdict"] = "pass" if passed else "fail"
    return rows


class LandingClaimReplayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = replay_results()

    def assert_prediction(self, case):
        readings = self.rows[case]["viewports"]
        self.assertEqual(set(readings), {"phone", "desktop"})
        for viewport, result in readings.items():
            with self.subTest(viewport=viewport):
                self.assertEqual(result["expected_fixture"]["failures"], (), result["expected_fixture"])
                for name, control in result["controls"].items():
                    with self.subTest(control=name):
                        self.assertEqual(control["failures"], control["expected_failures"], control)
                        if not control["expected_failures"]:
                            self.assertEqual(control["observed"], result["expected_fixture"]["observed"])
        self.assertEqual(self.rows[case]["verdict"], "pass")

    def test_claims_match_their_scope_and_provenance(self):
        self.assert_prediction("claims")

    def test_public_language_names_buyer_outcomes(self):
        self.assert_prediction("language")

    def test_first_result_and_action_are_discoverable(self):
        self.assert_prediction("visual")

    def test_an_existing_route_without_the_promised_result_fails(self):
        pages, views, scene, context, data = load_replay()
        wrong_target = pages | {
            LANDING: pages[LANDING].replace('href="/product/#sample-digest"', 'href="/product/#throughput-window"'),
        }
        trial = json.loads(data["landing-competence/first-result-trial.json"])
        for view in views:
            with self.subTest(viewport=view.viewport.class_):
                observed = visual_reading(
                    wrong_target, view, scene, data["landing-competence/first-result-exercise.json"], trial, context,
                )
                self.assertEqual(observed.failures, ("destination",))

    def test_visible_area_is_clipped_in_both_dimensions(self):
        phone = Viewport("phone", 375, 812)
        self.assertEqual(visible_share((325, 762, 100, 100), phone), 0.25)
        self.assertEqual(visible_share((325, 702, 100, 100), phone), 0.5)

    def test_generic_provenance_and_repeated_warning_states_fail(self):
        pages, _, _, _, data = load_replay()
        markup = pages[LANDING].replace('href="/product/#throughput-window"', 'href="/product/"')
        markup = markup.replace('data-state="availability"', 'data-state="sample"')
        register = json.loads(data["landing-competence/conversion-register-b.json"])
        observed = claims_reading(pages | {LANDING: markup}, register)
        self.assertEqual(observed.failures, ("provenance", "warnings"))

    def test_language_checks_public_route_markup_and_accessible_names(self):
        pages, _, _, context, _ = load_replay()
        context = replace(context, internal_vocabulary=(("review", "queue"),))
        markup = pages[PRODUCT].replace("workspace lets", "workspace.</p><p>It lets")
        markup = markup.replace("<h1>Sample digest</h1>", '<span class="badge">Sample digest</span><h1>Sample digest</h1>')
        markup = markup.replace('href="/"', 'href="/" aria-label="Open the review queue"')
        observed = language_reading(pages | {PRODUCT: markup}, context)
        self.assertEqual(observed.failures, ("first_use", "badges", "taxonomy"))
