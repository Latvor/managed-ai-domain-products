"""Tenant-parameterized canvas chrome observations for a tenant's canvas and its Products extension.

Reads two captures of the rendered canvas, one connected and one offline, plus the registered
`DomainCanvasExtension` documents. All UI taste thresholds (zoom size, docked share, online
status copy) are tenant-parameterized through `CanvasObservationPolicy` rather than frozen as
single-tenant hard gates, and `observe_canvas_chrome` emits a typed non-gating observation.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from products_claim_wording import TIMER
from products_mounted_discovery import Finding, MountedDiscovery
from products_page_reading import (
    Element,
    Smell,
    accessible_name,
    copy_of,
    drawn,
    is_control,
    ordered,
    phrase_hits,
    read_page,
    text_of,
    visible_elements,
    walk,
    with_class,
    within,
)
from products_tenant_context import CanvasMarkup, TenantContext

DOMAIN_CANVAS_EXTENSION_PROFILE = "domain-canvas-extension/1"
# Default online/header copy lists; override per tenant via CanvasObservationPolicy.
ONLINE_NOISE = (("live", "connection"), ("up", "to", "date"), ("in", "sync"), ("all", "caught", "up"))
HEADER_NOISE = (("connected",), ("online",), ("synced",), ("live",))
DOCKED_CLASS = re.compile(
    r"(?:^|[-_])(?:composer|intent|input|prompt)[-_](?:pane|half|dock|docked|panel|band|drawer|bar-bottom)"
    r"(?:$|[-_])|(?:^|[-_])(?:bottom[-_]half|split[-_]bottom|bottom[-_]pane)(?:$|[-_])"
)
DOCKED_SIZE = re.compile(r"(?:^|;)\s*(?:height|block-size|min-height|flex-basis)\s*:\s*(\d+(?:\.\d+)?)\s*(?:%|vh)")
LEGEND_CLASS = re.compile(r"(?:^|[-_])(?:legend|guide|glossary|key|icon-guide)(?:$|[-_])")
GIANT_CLASS = re.compile(r"(?:^|[-_])(?:lg|xl|xxl|large|big|giant|jumbo)(?:$|[-_])")
PIXELS = re.compile(r"(?:width|height|inline-size|block-size|font-size)\s*:\s*(\d+(?:\.\d+)?)px")
# Plus and minus as drawn: ASCII, minus sign, fullwidth plus and en dash.
ZOOM_GLYPHS = frozenset({"+", "-", "\N{MINUS SIGN}", "\N{FULLWIDTH PLUS SIGN}", "\N{EN DASH}"})
ZOOM_NAME = re.compile(r"\bzoom\s+(?:in|out)\b", re.IGNORECASE)
MAX_ZOOM_PX = 40
MAX_DOCKED_SHARE = 25


@dataclass(frozen=True)
class CanvasObservationPolicy:
    """Tenant-parameterized thresholds for canvas chrome observations."""

    max_zoom_px: float = MAX_ZOOM_PX
    max_docked_share: float = MAX_DOCKED_SHARE
    online_noise: tuple[tuple[str, ...], ...] = ONLINE_NOISE
    header_noise: tuple[tuple[str, ...], ...] = HEADER_NOISE
    require_guide_trigger: bool = True
    require_quiet_intent_bar: bool = True


def _first(document: Element, name: str) -> Element | None:
    found = with_class(document, name)
    return found[0] if found else None


def _chrome_skip(document: Element, markup: CanvasMarkup) -> list[Element]:
    """Map and list content sits in the map layer; everything else in the capture is chrome."""
    return with_class(document, markup.layer)


def _composers(document: Element, markup: CanvasMarkup) -> list[Element]:
    """Drawn text-entry fields in the chrome; fields inside map content are the content's own."""
    return [
        e for e in visible_elements(document, _chrome_skip(document, markup)) if (
            e.tag == "textarea" or e.role == "textbox"
            or ("contenteditable" in e.attrs and e.attrs["contenteditable"].lower() in {"", "true"})
        )
    ]


def _docked(element: Element, max_docked_share: float = MAX_DOCKED_SHARE) -> bool:
    if element.attrs.get("data-dock", "").lower() == "bottom" or any(DOCKED_CLASS.search(c) for c in element.classes):
        return True
    sizes = DOCKED_SIZE.findall(element.attrs.get("style", "").lower())
    return any(max_docked_share < float(s) < 100 for s in sizes)


def _band(composer: Element, markup: CanvasMarkup) -> list[Element]:
    """The composer and its containers below the stage, floating bar or page body; the stage's
    own containers never count as a docked band."""
    stage = {markup.root, markup.stage, markup.intent_float}
    chain = [composer]
    node = composer.parent
    while node is not None and node.tag not in {"#document", "html", "body"} and not node.classes & stage:
        chain.append(node)
        node = node.parent
    return chain


def _intent_smells(
    document: Element, route: str, markup: CanvasMarkup, policy: CanvasObservationPolicy
) -> list[Smell]:
    floats = with_class(document, markup.intent_float)
    composers = _composers(document, markup)
    smells = []
    for composer in composers:
        if not any(within(composer, f) for f in floats):
            smells.append(Smell("static-composer-half", route, "the intent field sits outside the floating bar"))
        docked = [e for e in _band(composer, markup) if _docked(e, policy.max_docked_share)]
        if docked:
            smells.append(Smell("static-composer-half", route, f"the intent field is docked in a <{docked[0].tag}> band"))
    if not any(within(c, f) for c in composers for f in floats):
        smells.append(Smell("intent-bar-missing", route, "no intent field floats over the canvas"))
    if policy.require_quiet_intent_bar:
        for bar in floats:
            quiet = [e for e in walk(bar) if e.tag in {"svg", "textarea"}]
            words = text_of(bar, skip=quiet)
            labels = [e for e in visible_elements(bar) if e.tag == "label"]
            if re.search(r"[^\W\d_]", words) or labels:
                smells.append(Smell("intent-bar-label", route, f"the floating bar draws words: {words or 'a label'}"))
    return smells


def _guide_smells(
    document: Element, route: str, markup: CanvasMarkup, policy: CanvasObservationPolicy
) -> list[Smell]:
    triggers = [e for e in walk(document) if is_control(e) and text_of(e, drawn_only=False) == "?"]
    expanded = any(t.attrs.get("aria-expanded") == "true" for t in triggers)
    smells = [] if (triggers or not policy.require_guide_trigger) else [Smell("guide-trigger-missing", route, "no ? control opens the guide")]
    walls = [
        e for e in visible_elements(document, _chrome_skip(document, markup))
        if e.tag != "legend" and not is_control(e) and any(LEGEND_CLASS.search(c) for c in e.classes)
        and re.search(r"[^\W\d_]", text_of(e)) and not any(within(t, e) for t in triggers)
    ]
    if walls and not expanded:
        smells.append(Smell("static-legend", route, f"a guide is drawn before anyone asks: {text_of(walls[0])[:60]}"))
    return smells


def _zoom_smells(
    document: Element, route: str, markup: CanvasMarkup, policy: CanvasObservationPolicy
) -> list[Smell]:
    smells = []
    groups = with_class(document, markup.zoom)
    for control in (e for e in walk(document) if is_control(e)):
        glyph = text_of(control, drawn_only=False)
        if glyph not in ZOOM_GLYPHS and not ZOOM_NAME.search(accessible_name(control, document)):
            continue
        if not any(within(control, g) for g in groups):
            smells.append(Smell("zoom-not-floating", route, f"zoom control {glyph!r} sits outside the floating zoom group"))
        sizes = [float(p) for e in walk(control) for p in PIXELS.findall(e.attrs.get("style", "").lower())]
        if glyph not in ZOOM_GLYPHS or any(s > policy.max_zoom_px for s in sizes) or any(GIANT_CLASS.search(c) for c in control.classes):
            smells.append(Smell("zoom-oversized", route, f"zoom control {glyph!r} is larger than a compact icon"))
    return smells


def _chrome_label_smells(document: Element, route: str, markup: CanvasMarkup) -> list[Smell]:
    skip = _chrome_skip(document, markup)
    names: dict[str, int] = {}
    for control in visible_elements(document, skip):
        if is_control(control) and control.tag not in {"textarea", "input"}:
            name = accessible_name(control, document).casefold()
            if name:
                names[name] = names.get(name, 0) + 1
    smells = [Smell("duplicate-control-label", route, f"{n!r} names {c} controls") for n, c in names.items() if c > 1]
    for chooser in visible_elements(document, skip):
        options = _choices(chooser)
        if options is not None and len(options) == 1:
            smells.append(Smell("single-choice-chooser", route, f"a <{chooser.tag}> offers one choice: {text_of(options[0])}"))
    return smells


def _choices(element: Element) -> list[Element] | None:
    if element.tag == "select":
        return [e for e in walk(element) if e.tag == "option"]
    item_role = {"tablist": "tab", "radiogroup": "radio", "listbox": "option"}.get(element.role)
    if item_role is None:
        return None
    return [e for e in walk(element) if e.role == item_role or (item_role == "radio" and e.attrs.get("type") == "radio")]


def _online_smells(
    document: Element, route: str, markup: CanvasMarkup, policy: CanvasObservationPolicy
) -> list[Smell]:
    smells = []
    canvas = _first(document, markup.root)
    if canvas is None:
        return [Smell("canvas-root-missing", route, f"the connected capture has no .{markup.root} canvas")]
    if canvas.attrs.get("data-offline") == "true":
        smells.append(Smell("online-greyscale", route, "the canvas is greyscale while connected"))
    indicator = [e for e in with_class(document, markup.connectivity) if drawn(e)]
    if indicator:
        smells.append(Smell("online-connection-noise", route, f"connected canvas shows {text_of(indicator[0]) or 'an indicator'}"))
    noise = phrase_hits(copy_of(document, _chrome_skip(document, markup)), policy.online_noise)
    noise += [p for h in with_class(document, markup.header) for p in phrase_hits(copy_of(h), policy.header_noise)]
    for phrase in noise:
        smells.append(Smell("online-connection-noise", route, f"connected chrome says {phrase!r}"))
    return smells


def _offline_smells(document: Element, route: str, markup: CanvasMarkup) -> list[Smell]:
    canvas = _first(document, markup.root)
    if canvas is None:
        return [Smell("canvas-root-missing", route, f"the offline capture has no .{markup.root} canvas")]
    smells = []
    if canvas.attrs.get("data-offline") != "true":
        smells.append(Smell("offline-not-greyscale", route, "the offline canvas keeps its colour"))
    indicator = next((e for e in with_class(document, markup.connectivity) if drawn(e)), None)
    if indicator is None:
        return [*smells, Smell("offline-indicator-missing", route, "nothing says the canvas is offline")]
    if not TIMER.search(text_of(indicator)):
        smells.append(Smell("offline-timer-missing", route, "the offline indicator shows no retry countdown"))
    if not any(is_control(e) for e in walk(indicator) if e is not indicator):
        smells.append(Smell("offline-retry-missing", route, "the offline indicator offers no retry now"))
    return smells


def _strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, Mapping):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, (list, tuple)):
        return [s for v in value for s in _strings(v)]
    return []


def _retired_copy(context: TenantContext) -> tuple[tuple[str, ...], ...]:
    return context.retired_chrome + context.retired_terms


def extension_smells(
    extensions: Sequence[Mapping], domain: str, route: str, context: TenantContext | None = None,
) -> list[Smell]:
    """Registration smells for one domain's `DomainCanvasExtension` among the registered ones."""
    mine = [e for e in extensions if isinstance(e, Mapping) and e.get("domain") == domain]
    if not mine:
        return [Smell("extension-unregistered", route, f"no DomainCanvasExtension is registered for {domain}")]
    smells = [Smell("extension-duplicate", route, f"{len(mine)} extensions claim {domain}")] if len(mine) > 1 else []
    for extension in mine:
        if extension.get("profile") != DOMAIN_CANVAS_EXTENSION_PROFILE:
            smells.append(Smell("extension-profile", route, f"{domain} extension profile is {extension.get('profile')!r}"))
        kinds = extension.get("objectKinds")
        if not isinstance(kinds, list) or not kinds:
            smells.append(Smell("extension-kinds-missing", route, f"{domain} extension declares no object kinds"))
            kinds = []
        for kind in kinds:
            name = str(kind.get("kind", "")) if isinstance(kind, Mapping) else ""
            if not name.startswith(domain + "."):
                smells.append(Smell("extension-kind-namespace", route, f"{name!r} is outside {domain}."))
            if not isinstance(kind, Mapping) or not kind.get("hoverFields"):
                smells.append(Smell("extension-hover-missing", route, f"{name!r} explains nothing on hover"))
        if context is not None:
            for phrase in phrase_hits(" \n ".join(_strings(extension)), _retired_copy(context)):
                smells.append(Smell("extension-retired-copy", route, f"{domain} extension says {phrase!r}"))
    return smells


def canvas_chrome_smells(
    online: str, offline: str, extensions: Sequence[Mapping], *,
    context: TenantContext | None = None, domain: str = "products", route: str | None = None,
    mounted: tuple[MountedDiscovery, MountedDiscovery] | None = None, product: str | None = None,
    policy: CanvasObservationPolicy | None = None,
) -> tuple[Smell | Finding, ...]:
    """Emit tenant-parameterized non-gating chrome observations for connected and offline captures."""
    eff = policy or CanvasObservationPolicy()
    if mounted is not None:
        if route is None or product is None:
            raise ValueError("mounted canvas qualification needs its capture route and product ID")
        return (
            *_mounted_canvas(online, route, mounted[0], product, disconnected=False, policy=eff),
            *_mounted_canvas(offline, route, mounted[1], product, disconnected=True, policy=eff),
            *ordered(extension_smells(extensions, domain, route)),
        )
    if context is None:
        raise ValueError("canvas observation needs mounted capture readers or a tenant context")
    markup = context.require_canvas()
    route = markup.route if route is None else route
    connected, disconnected = read_page(online), read_page(offline)
    smells = [
        *_online_smells(connected, route, markup, eff), *_offline_smells(disconnected, route, markup),
        *extension_smells(extensions, domain, route, context),
    ]
    for document in (connected, disconnected):
        smells += _intent_smells(document, route, markup, eff)
        smells += _guide_smells(document, route, markup, eff)
        smells += _zoom_smells(document, route, markup, eff)
        smells += _chrome_label_smells(document, route, markup)
        for phrase in phrase_hits(copy_of(document), _retired_copy(context)):
            smells.append(Smell("retired-chrome-copy", route, f"the canvas says {phrase!r}"))
    return ordered(smells)


def observe_canvas_chrome(
    online: str, offline: str, extensions: Sequence[Mapping], *,
    context: TenantContext | None = None, domain: str = "products", route: str | None = None,
    mounted: tuple[MountedDiscovery, MountedDiscovery] | None = None, product: str | None = None,
    policy: CanvasObservationPolicy | None = None,
) -> dict[str, object]:
    """Emit a typed non-gating observation envelope for canvas chrome."""
    findings = canvas_chrome_smells(
        online, offline, extensions,
        context=context, domain=domain, route=route, mounted=mounted, product=product, policy=policy,
    )
    return {
        "domain": domain,
        "mode": "observation",
        "observation_count": len(findings),
        "observations": [
            {"code": item.code, "route": item.route, "detail": item.detail}
            if isinstance(item, Smell)
            else {"kind": getattr(item, "kind", "finding"), "detail": str(item)}
            for item in findings
        ],
        "schema": "products-canvas-chrome-observation/1",
    }


def _mounted_canvas(
    body: str, route: str, mounted: MountedDiscovery, product: str, *, disconnected: bool,
    policy: CanvasObservationPolicy = CanvasObservationPolicy(),
) -> tuple[Finding, ...]:
    selected = mounted.component(body, route, product, "presents-canvas")
    if isinstance(selected, Finding):
        return (selected,)
    try:
        classes = selected.content["classes"]
        if not all(isinstance(value, str) and value for value in classes.values()):
            raise ValueError("canvas classes are incomplete")
        markup = CanvasMarkup(route=route, **classes)
    except (AttributeError, KeyError, TypeError, ValueError):
        return (selected.finding("insufficient-evidence", "unresolved-canvas-markup", product),)
    document = read_page(body)
    structural = ordered([
        *(_offline_smells(document, route, markup) if disconnected else _online_smells(document, route, markup, policy)),
        *_intent_smells(document, route, markup, policy),
        *_guide_smells(document, route, markup, policy),
        *_zoom_smells(document, route, markup, policy),
        *_chrome_label_smells(document, route, markup),
    ])
    return (
        *(selected.finding("drift", smell.code, smell.detail) for smell in structural),
        *mounted.assess(body, route),
    )
