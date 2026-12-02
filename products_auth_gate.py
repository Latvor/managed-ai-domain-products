"""Honesty gate for a product's user-facing sign-in, sign-up and trial surfaces.

Reads the captured markup of each auth surface (the signed-out landing, the signed-in product with
its inline sign-in modal, any trial or account page) and the navigation hops observed from each
surface, judged against the tenant context (`products_tenant_context`): the product's discovered
record names the sign-in providers it supports, and the tenant's `products-auth-profile` names the
identity platforms it runs behind, with the login chrome they leave, and the provider slugs its
sign-in links use. A surface passes when it names only the product (no retired or rejected product
name and no identity platform's brand or chrome), offers only supported sign-in providers, asks an
end user for no developer credential, and keeps every hop, form and sign-in control on the one
product origin, with sign-in opening inline.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from urllib.parse import parse_qsl, urlsplit

from products_mounted_discovery import Finding, MountedDiscovery
from products_page_reading import (
    Element,
    Smell,
    accessible_name,
    ancestors,
    copy_of,
    drawn,
    is_control,
    ordered,
    phrase_hits,
    read_page,
    visible_elements,
    walk,
)
from products_tenant_context import TenantContext

__all__ = ("auth_surface_smells",)
# A sign-in offer: the phrase and the capitalised provider name that follows it.
PROVIDER_OFFER = re.compile(
    r"\b(?i:(?:sign|log)[\s-]?(?:in|on|up)|continue|register|join|connect)[^\S\n]+(?i:with|using|via)"
    r"[^\S\n]+([A-Z0-9][\w.+-]*)"
)
# Ways in that are the product's own, not a third-party provider.
OWN_METHODS = frozenset({"email", "e-mail", "password", "passkey", "magic", "code", "phone", "sms"})
# A provider slug in a sign-in link's path, such as `/auth/<slug>`. Only slugs the tenant's auth
# profile or the product's supported providers name count, so `/auth/callback` is no provider.
PROVIDER_PATH = re.compile(r"/(?:oauth2?|auth|login|signin|sign-in|sso|connect|social)/([a-z][\w.-]*)", re.IGNORECASE)
PROVIDER_QUERY = frozenset({"provider", "connection", "idp", "idp_hint", "kc_idp_hint", "strategy"})
# Developer credentials an end user never pastes into the primary sign-in screen.
CREDENTIAL = re.compile(
    r"\b(?:session|api|access|bearer|refresh|auth|personal[\s-]*access|id)[\s-]*(?:token|key|cookie)s?\b"
    r"|\bjwt\b|\bsession[\s-]*id\b",
    re.IGNORECASE,
)
FIELD_ATTRIBUTES = ("name", "id", "placeholder", "autocomplete", "aria-label", "title")
SIGN_IN = re.compile(
    r"\b(?:sign|log)[\s-]?(?:in|on|up)\b|\bstart\s+(?:a\s+|your\s+)?(?:free\s+)?trial\b"
    r"|\bcreate\s+(?:an\s+|your\s+)?account\b|\bget\s+started\b|\btry\s+(?:it\s+)?free\b",
    re.IGNORECASE,
)


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.casefold())


def _brand_smells(document: Element, route: str, context: TenantContext) -> list[Smell]:
    copy = copy_of(document)
    brands = [tuple(p.name.split()) for p in context.identity_platforms]
    chrome = [pattern for p in context.identity_platforms for pattern in p.chrome]
    smells = [Smell("auth-rejected-name", route, f"says {p!r}") for p in phrase_hits(copy, context.retired_names)]
    smells += [Smell("auth-idp-branding", route, f"says {p!r}") for p in phrase_hits(copy, brands)]
    sources = " \n ".join(
        e.attrs.get(a, "") for e in walk(document) for a in ("src", "srcset", "href", "action", "poster")
    )
    smells += [
        Smell("auth-idp-branding", route, f"loads {p!r} assets")
        for p in phrase_hits(re.sub(r"[/_.=?&-]", " ", sources), brands)
    ]
    for element in walk(document):
        names = (element.tag, *sorted(element.classes), element.attrs.get("id", ""))
        marks = [m for m in names if m and any(c.match(m) for c in chrome)]
        if marks:
            smells.append(Smell("auth-idp-branding", route, f"draws identity-provider chrome {marks[0]!r}"))
    return smells


def _offered_providers(document: Element, slugs: frozenset[str]) -> list[str]:
    """Every provider the surface offers: named in copy, on a control or in a provider link."""
    names = PROVIDER_OFFER.findall(copy_of(document))
    for element in walk(document):
        if not is_control(element) and "data-provider" not in element.attrs:
            continue
        names.append(element.attrs.get("data-provider", ""))
        target = urlsplit(element.attrs.get("href", "") or element.attrs.get("formaction", ""))
        names += [s for s in PROVIDER_PATH.findall(target.path) if s.lower() in slugs]
        names += [v for k, v in parse_qsl(target.query) if k.lower() in PROVIDER_QUERY]
    return [n for n in names if n and n.casefold() not in OWN_METHODS]


def _provider_smells(document: Element, route: str, enabled: frozenset[str], slugs: frozenset[str]) -> list[Smell]:
    shown: dict[str, str] = {}
    for name in _offered_providers(document, slugs):
        shown.setdefault(_key(name), name)
    return [
        Smell("auth-unsupported-provider", route, f"offers sign-in with {name}, which is not enabled")
        for key, name in shown.items() if key not in enabled
    ]


def _credential_smells(document: Element, route: str) -> list[Smell]:
    smells = []
    for field in visible_elements(document):
        if field.tag not in {"input", "textarea"} or not is_control(field):
            continue
        said = " ".join([accessible_name(field, document), *(field.attrs.get(a, "") for a in FIELD_ATTRIBUTES)])
        found = CREDENTIAL.search(said.replace("_", " "))
        if found:
            smells.append(Smell("auth-developer-credential", route, f"asks for a {found.group(0).lower()}"))
    return smells


def _dialog_ids(document: Element) -> set[str]:
    return {
        e.attrs["id"] for e in walk(document)
        if e.attrs.get("id") and (e.tag == "dialog" or e.role in {"dialog", "alertdialog"})
    }


def _opens_inline(control: Element, dialogs: set[str]) -> bool:
    if control.tag == "a":
        parts = urlsplit(control.attrs.get("href", "").strip())
        return not parts.netloc and not parts.path and parts.fragment in dialogs
    controls = set(control.attrs.get("aria-controls", "").split())
    popup = control.attrs.get("aria-haspopup", "").lower() == "dialog"
    return bool(controls & dialogs) or (popup and bool(dialogs))


def _inline_smell(control: Element, name: str, route: str, dialogs: set[str]) -> list[Smell]:
    """A sign-in control outside the modal opens the modal; a form's own submit button is exempt."""
    around = list(ancestors(control))
    if any(a.attrs.get("id") in dialogs for a in around) or _opens_inline(control, dialogs):
        return []
    if control.tag == "a":
        return [Smell("auth-not-inline", route, f"{name!r} navigates instead of opening the sign-in modal")]
    if (control.tag == "button" or control.role == "button") and not any(a.tag == "form" for a in around):
        return [Smell("auth-not-inline", route, f"{name!r} opens no sign-in dialog")]
    return []


def _origin_smells(document: Element, route: str, origin_host: str, allowed: frozenset[str], inline: bool) -> list[Smell]:
    smells = []
    for form in (e for e in walk(document) if e.tag == "form" and _host(e.attrs.get("action", ""))):
        host = _host(form.attrs["action"])
        if host != origin_host and host not in allowed:
            smells.append(Smell("auth-off-origin", route, f"a form posts to {host}"))
    for frame in (e for e in walk(document) if e.tag == "iframe" and drawn(e)):
        host = _host(frame.attrs.get("src", ""))
        if host and host != origin_host and host not in allowed:
            smells.append(Smell("auth-off-origin", route, f"embeds sign-in from {host}"))
    dialogs = _dialog_ids(document)
    for control in (e for e in visible_elements(document) if is_control(e)):
        name = accessible_name(control, document)
        if not SIGN_IN.search(name) or PROVIDER_OFFER.search(name):
            continue
        host = _host(control.attrs.get("href", "") or control.attrs.get("formaction", ""))
        if host and host != origin_host:
            smells.append(Smell("auth-off-origin", route, f"{name!r} leaves for {host}"))
        elif inline:
            smells += _inline_smell(control, name, route, dialogs)
    return smells


def _hop_smells(hops: Mapping[str, Sequence[str]], origin_host: str, allowed: frozenset[str]) -> list[Smell]:
    """Each observed chain from a surface: every hop and the landing stay on the origin."""
    smells = []
    for route, chain in hops.items():
        for url in chain:
            host = _host(url)
            if host and host != origin_host and host not in allowed:
                smells.append(Smell("auth-off-origin", route, f"bounces through {host}"))
        if chain and _host(chain[-1]) not in {"", origin_host}:
            smells.append(Smell("auth-off-origin", route, f"lands on {_host(chain[-1])}, not {origin_host}"))
    return smells


def auth_surface_smells(
    pages: Mapping[str, str], *, origin: str, product: str, context: TenantContext | None = None,
    enabled_providers: Iterable[str] | None = None, hops: Mapping[str, Sequence[str]] | None = None,
    provider_hosts: Iterable[str] = (), developer_routes: Iterable[str] = (), inline_sign_in: bool = True,
    mounted: MountedDiscovery | None = None,
) -> tuple[Smell | Finding, ...]:
    """Every honesty smell across the captured auth surfaces of one product.

    `pages` maps a route (a path, or an absolute URL as captured) to its markup. `context` is the
    tenant's discovered context and `product` the id of the living product these surfaces serve.
    The third-party sign-in providers the product supports are those its discovered record
    enables, unless `enabled_providers` passes the measured live configuration instead; any other
    offered provider is refused. `hops` maps a route to the URLs observed after choosing sign-in, in
    order, ending where the reader lands. `provider_hosts` are the authorization hosts of enabled
    providers, the only hosts a hop or form may visit off the origin. `developer_routes` are
    developer settings pages, exempt from the credential-field check. With `inline_sign_in`, a
    sign-in, sign-up or trial control opens a dialog on the page rather than navigating. Returns an
    empty tuple when every surface passes.
    """
    origin_host = _host(origin)
    if not origin_host:
        raise ValueError("auth gate needs the product origin")
    if mounted is not None:
        return _mounted_auth(pages, origin_host, product, mounted, hops or {}, inline_sign_in)
    if context is None:
        raise ValueError("auth gate needs a mounted discovery reader or a legacy context")
    supported = context.product(product).enabled_providers if enabled_providers is None else enabled_providers
    enabled = frozenset(_key(p) for p in supported)
    slugs = context.provider_slugs | enabled
    allowed = frozenset(h.lower() for h in provider_hosts)
    developer = frozenset(developer_routes)
    smells: list[Smell] = []
    for route, markup in pages.items():
        if _host(route) not in {"", origin_host}:
            smells.append(Smell("auth-off-origin", route, f"the surface is served from {_host(route)}"))
        document = read_page(markup)
        smells += _brand_smells(document, route, context)
        smells += _provider_smells(document, route, enabled, slugs)
        if route not in developer:
            smells += _credential_smells(document, route)
        smells += _origin_smells(document, route, origin_host, allowed, inline_sign_in)
    smells += _hop_smells(hops or {}, origin_host, allowed)
    return ordered(smells)


def _mounted_auth(
    pages: Mapping[str, str], origin: str, product: str, mounted: MountedDiscovery,
    hops: Mapping[str, Sequence[str]], inline: bool,
) -> tuple[Finding, ...]:
    result = []
    for route, markup in pages.items():
        selected = mounted.component(markup, route, product, "enables-auth")
        if isinstance(selected, Finding):
            result.append(selected)
            continue
        evidence = selected.content
        fields = ("enabled_providers", "provider_slugs", "provider_hosts")
        if any(not isinstance(evidence.get(key), list) or
               not all(isinstance(value, str) and value for value in evidence[key]) for key in fields):
            result.append(selected.finding("insufficient-evidence", "unresolved-auth-configuration", product))
            continue
        document = read_page(markup)
        enabled = frozenset(_key(provider) for provider in evidence["enabled_providers"])
        slugs = enabled | frozenset(evidence["provider_slugs"])
        hosts = frozenset(evidence["provider_hosts"])
        smells = _provider_smells(document, route, enabled, slugs)
        if evidence.get("purpose") != "developer":
            smells += _credential_smells(document, route)
        smells += _origin_smells(document, route, origin, hosts, inline)
        chain = mounted.auth_hops(route)
        if route in hops and (chain is None or list(chain) != list(hops[route])):
            result.append(selected.finding("insufficient-evidence", "unresolved-auth-hops", product))
        elif chain is not None:
            smells += _hop_smells({route: chain}, origin, hosts)
        if _host(selected.observation.route) != origin:
            smells.append(Smell("auth-off-origin", route, selected.observation.route))
        result.extend(selected.finding("drift", smell.code, smell.detail) for smell in ordered(smells))
        result.extend(mounted.assess(markup, route))
    return tuple(result)
