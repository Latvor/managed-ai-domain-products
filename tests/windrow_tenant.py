"""Invented tenant records for exercising historical context-only gate consumers.

The mark, products, terminology and identity-provider observations are fixtures.
"""

from hashlib import sha256
from pathlib import Path

from products_tenant_context import discover_tenant_context

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "product-identity"
SERVED = "rivetrun-served-20261201.json"
EDITION = "rivetrun-edition-2.json"

# Sundial on its 64-unit grid: the lunar path every cut keeps and the plates hung across it.
MOON = "M5 11 C8 4 22 4 25 11 L25 32 L5 32 Z"
PLATES = {
    "atlas": "M28 12 L55 16 L42 47 L27 35 Z",
    "vermilion": "M27 15 L41 11 L31 25 Z",
    "cobalt": "M34 27 L52 29 L39 37 Z",
    "ochre": "M17 36 L21 41 L14 45 Z",
}
# The product workspace draws the single sloped plate; the maker draws its three angular weights.
CUTS = {"rivetrun": ("atlas",), "windrow": ("vermilion", "cobalt", "ochre")}
MARKS = {product: f"sundial-{product}" for product in CUTS}
# The retired gradient ring mark is known by its gradient id, its name and digests of its geometry.
RING_ID = "r" + "im"
RING_NAME = "Pe" + "wter"
RING_DIGESTS = (
    "38e58e78aab2b983ecf6a0eb6c748a1b9f49cfd88dab78421b599f2f6022c5e2",
    "6ded5f7ccd3e555fd58ba5313d549b5b72c085fb00aa8d7e63674e2585c2b4cc",
    "07e1e6d68934ac1ebae7bffc8ed95623c60cc3f455f27fd6ac609636da12916d",
    "937e6ddefe60fc4fd79dbf444bc012b6070a54abcf795df277985feffc8e6de4",
    "0bd14d55c536bde107cf661248a2ccdd696c29cb67aa212dc43badc99fca9510",
    "a282e1418b0675a2a94358c66d530a7376c3dcba1d38f0e011a8931381e3ac93",
    "6d65d36475bcebb5f813b6a4b3458a98356739ce415ad20f739aef1bf44ec70c",
    "6676cd4a914695fbb36920836eedefa3ba08e1aba0063c0aacbe18ec6de8d133",
)
RETIRED_PRODUCTS = tuple("".join(p) for p in (("Fold", "leaf"), ("Ash", "craft"), ("Brook", "mark")))
REJECTED_PRODUCTS = tuple("".join(p) for p in (("Clear", "purl"), ("Pale", "wake"), ("Fern", "sprocket"), ("Crag", "well")))
IDENTITY_PLATFORMS = {
    "Nor" + "thkey": ["ak-[a-z]"],
    "Gate" + "house": ["kc-", "pf-c-login", r"pf-v[0-9]-c-login"],
    "Glass" + "pass": ["gp-lock"],
    "Hearth" + "sign": ["hearthsign-"],
    "Sign" + "port": [],
}
PROVIDER_SLUGS = (
    "lark", "birch", "aspen", "quill" + "stack", "sso", "saml", "oidc",
)
_DET = r"(?:(?:a|an|the|your|each|every|any|that|this|one)\s+)?"
_ADJ = r"(?:[a-z’'-]+\s+)?"
_AGENT = r"agents?\b"
_SUPERVISE = (
    "nudge", "nudges", "nudged", "nudging", "coach", "coaches", "coached", "coaching", "babysit",
    "babysits", "babysitting", "hand-hold", "hand-holds", "hand-holding", "micromanage",
    "micromanages", "micromanaging", "steer", "steers", "steering",
)
# Framings that cast the buyer as the operator who rescues or directs a stalled agent.
SUPERVISION_FRAMINGS = (
    rf"\btell(?:s|ing)?\s+{_DET}{_ADJ}{_AGENT}\s+what\s+to\s+(?:try|do)\b",
    r"\bwhat\s+to\s+try\s+next\b",
    r"\b(?:stuck|stalled|struggling|confused)\s+agents?\b",
    r"\bagents?\s+(?:gets?|got|are|is|becomes?)\s+(?:stuck|stalled|lost)\b",
    rf"\b(?:unstick|unsticks|unblock|unblocks|rescue|rescues)\s+{_DET}{_ADJ}{_AGENT}",
    rf"\b(?:{'|'.join(_SUPERVISE)})\s+{_DET}{_ADJ}{_AGENT}",
)
PILLARS = {
    "objective-driven autonomous execution": {
        "goal": [r"goals?|objective-driven|objectives?"],
        "autonomous": [
            r"autonomous(?:ly)?|on\s+(?:their|its)\s+own|by\s+themselves|unattended",
            r"without\s+(?:supervision|hand-holding|babysitting)",
        ],
    },
    "visual exploration": {
        "visual": [r"visual(?:ly)?|visuali[sz]e[sd]?|maps?|canvas(?:es)?|atlas(?:es)?|see|watch(?:es)?"],
        "exploration": [r"explor(?:e|es|ed|ing|ation)|brows(?:e|es|ing)|inspect(?:s|ing)?|zoom(?:s|ing)?|navigat(?:e|es|ing)"],
    },
}
COPY_RULES = {
    "retired-term": [["work" + "room"], ["work" + "rooms"], ["se" + "at"], ["se" + "ats"]],
    "internal-vocabulary": [
        ["relaybus"], ["cw-task"], ["ledger"], ["frontier"], ["namespace"], ["swarm"], ["shipscreen"],
        ["falsifier"], ["prediction-id"], ["lease", "generation"], ["epistemic"], ["viewwatch"],
    ],
    "retired-chrome": [
        ["draft", "it"], ["preview", "draft"], ["say", "what", "you", "want"], ["read", "as", "a", "list"],
        ["shared", "workspace"], ["live", "connection"], ["up", "to", "date"], ["sample", "work"],
        ["how", "was", "this", "made"], ["how", "this", "was", "made"], ["intent", "history"],
        ["new", "work", "appears", "on", "the", "map"], ["checkpoint", "recovery"],
    ],
    "retired-positioning": [["say", "what", "you", "want"], ["cold", "resume"]],
    "internal-id": [r"\b(?:wk-(?:alpha|beta)-[a-z0-9-]+|QD-\d{1,3}|ZB\d{1,2}|RN\d{1,3}[A-Z]?)\b"],
    "refused-framing": list(SUPERVISION_FRAMINGS),
}
CANVAS = {
    "root": "lvc", "stage": "lvc-stage", "layer": "lvc-layer", "island": "lvc-island",
    "intent_float": "lvc-intent-float", "zoom": "lvc-zoom", "connectivity": "lvc-connectivity",
    "header": "lvc-header",
}


def _evidence(name: str) -> list[dict]:
    body = (EXAMPLES / name).read_bytes()
    return [{"scope": "examples/product-identity", "occurrence": name, "sha256": sha256(body).hexdigest()}]


def _record(ident: str, kind: str, content: dict, *, active: bool = True) -> dict:
    return {"id": ident, "kind": kind, "active": active, "relations": [], "content": {"format": f"{kind}/1", **content}}


def _product(product_id, name, status, *, mark=None, providers=(), evidence=()):
    return _record(f"product-{product_id}", "products-living-product", {
        "product_id": product_id, "display_name": name, "aliases": [], "status": status, "mark_id": mark,
        "enabled_providers": list(providers), "evidence": list(evidence),
    })


def _decision(ident: str, inner: dict) -> dict:
    """A typed record published inside a coordination decision, as the communication domain does."""
    return {
        "id": ident, "kind": "cw-decision", "active": True, "relations": [],
        "content": {"summary": ident, "provenance": {"domain_record": {"kind": inner["kind"], "content": inner["content"]}}},
    }


def records() -> list[dict]:
    """Windrow's tenant records across its mounted domains, as a receiver would read them."""
    found = [
        _product("rivetrun", "Rivetrun", "living", mark=MARKS["rivetrun"], providers=("Birch",), evidence=_evidence(SERVED)),
        _product("windrow", "Windrow", "living", mark=MARKS["windrow"], evidence=_evidence(EDITION)),
        *(_product(n.lower(), n, "retired") for n in RETIRED_PRODUCTS),
        *(_product(n.lower(), n, "rejected") for n in REJECTED_PRODUCTS),
        *(
            _record(MARKS[cut], "products-brand-mark", {
                "mark_id": MARKS[cut], "status": "living", "names": ["Sundial"],
                "paths": [MOON, *(PLATES[p] for p in plates)], "path_sha256": [], "element_ids": [],
            })
            for cut, plates in CUTS.items()
        ),
        _record("mark-gradient-ring", "products-brand-mark", {
            "mark_id": "gradient-ring", "status": "retired", "names": [RING_NAME], "paths": [],
            "path_sha256": list(RING_DIGESTS), "element_ids": [RING_ID],
        }),
        *(
            _record(f"copy-{use}", "products-copy-rule", {
                "rule_id": use, "use": use,
                "phrases": rules if isinstance(rules[0], list) else [],
                "patterns": rules if isinstance(rules[0], str) else [],
            })
            for use, rules in COPY_RULES.items()
        ),
        _decision("choice-positioning-pillars", _record("positioning", "products-positioning", {
            "positioning_id": "rivetrun-positioning",
            "pillars": [{"pillar": name, "facets": facets} for name, facets in PILLARS.items()],
        })),
        _record("auth-profile", "products-auth-profile", {
            "profile_id": "windrow-auth",
            "identity_platforms": [{"name": n, "chrome_patterns": c} for n, c in IDENTITY_PLATFORMS.items()],
            "provider_slugs": list(PROVIDER_SLUGS),
        }),
        _record("canvas-markup", "products-canvas-markup", {"markup_id": "rivetrun-canvas", "route": "/atlas/", "classes": CANVAS}),
    ]
    return found


WINDROW = discover_tenant_context(records())
RETIRED_NAMES = WINDROW.retired_names
RETIRED_TERMS = WINDROW.retired_terms
IDP_BRANDS = tuple(tuple(p.name.split()) for p in WINDROW.identity_platforms)
