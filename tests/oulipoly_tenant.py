"""Oulipoly's tenant records, as its mounted Membus v2 domains publish them. Test fixture only.

The Products gates keep no tenant's names, marks, vocabulary or markup. These records stand in for
what Oulipoly's mounted branding, communication, products and presentation domains hold, so the
suite can judge Latvor captures the way a receiver judges any tenant: by discovering the context
with `discover_tenant_context`. Retired and rejected names, identity-platform brands and retired
terms are assembled from parts so a repository scan for them finds live copy only.
"""

from hashlib import sha256
from pathlib import Path

from products_tenant_context import discover_tenant_context

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "product-identity"
SERVED = "latvor-served-20261201.json"
EDITION = "latvor-edition-2.json"

# Counterpoise on its 64-unit grid: the lunar path every cut keeps and the plates hung across it.
MOON = "M16 5 C0 12 0 37 13 49 C26 62 48 59 55 44 L54 42 C43 51 29 49 20 40 C10 30 8 17 18 7 Z"
PLATES = {
    "atlas": "M23 18 L55 7 L48 30 L23 35 Z",
    "vermilion": "M25 17 L55 7 L50 24 L25 30 Z",
    "cobalt": "M34 33 L59 26 L54 40 Z",
    "ochre": "M17 10 L24 3 L31 10 L24 17 Z",
}
# The product workspace draws the single sloped plate; the maker draws its three angular weights.
CUTS = {"latvor": ("atlas",), "oulipoly": ("vermilion", "cobalt", "ochre")}
MARKS = {product: f"counterpoise-{product}" for product in CUTS}
# The retired gradient ring mark is known by its gradient id, its name and digests of its geometry.
RING_ID = "tu" + "rn"
RING_NAME = "Vol" + "ta"
RING_DIGESTS = (
    "2c8b8f76d4b79be61664059eb731532669da032be4baf548e4e1b2c7325b4af0",
    "dcb642bee9113ff17a855291bb94c8cd7d6edad9de239f1b598f2a9926ec1834",
    "9b77863c611a5e82badff13a6283322c9743cd06482c13193fe139a44a6da448",
    "562ded613a4d163d99483df6665a426e1ad80888104e628ebdd96acdeb42754c",
    "7b162d63a7e4be29156671a702f2656408253f4f0ba064909e80c45860f3294a",
    "d8c2835a2f612f446e9a8ae2b45fc573c19da09b576e1875b88df42216099f90",
    "c59b58fb029daa45a5d6fef0b66bac9bf465f8043de3df19510af2c5148ee33b",
    "9790094d6cbc60dd6484197f43084277a6a70675b6cc06d17666f301f1746084",
)
RETIRED_PRODUCTS = tuple("".join(p) for p in (("Os", "tina"), ("Stanza", "turn"), ("Head", "land")))
REJECTED_PRODUCTS = tuple("".join(p) for p in (("Lem", "nis"), ("Tes", "saly"), ("Vin", "cula"), ("Tan", "zura")))
IDENTITY_PLATFORMS = {
    "Authen" + "tik": ["ak-[a-z]"],
    "Key" + "cloak": ["kc-", "pf-c-login", r"pf-v\d-c-login"],
    "Auth" + "0": ["auth0-lock"],
    "Zit" + "adel": ["zitadel-"],
    "Fusion" + "Auth": [], "Log" + "to": [], "Cas" + "door": [], "Super" + "Tokens": [],
    "Ory " + "Kratos": [], "Ory " + "Hydra": [], "Cog" + "nito": [],
}
PROVIDER_SLUGS = (
    "google", "github", "gitlab", "bitbucket", "microsoft", "azure", "azuread", "apple", "chat" + "gpt",
    "openai", "discord", "slack", "facebook", "twitter", "linkedin", "okta", "twitch", "figma",
    "notion", "atlassian", "huggingface", "sso", "saml", "oidc",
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
    "goal-driven autonomous execution": {
        "goal": [r"goals?|goal-driven|objectives?"],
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
        ["membus"], ["cw-task"], ["ledger"], ["frontier"], ["namespace"], ["swarm"], ["pushscreen"],
        ["falsifier"], ["prediction-id"], ["lease", "generation"], ["epistemic"], ["winwatch"],
    ],
    "retired-chrome": [
        ["draft", "it"], ["preview", "draft"], ["say", "what", "you", "want"], ["read", "as", "a", "list"],
        ["shared", "workspace"], ["live", "connection"], ["up", "to", "date"], ["sample", "work"],
        ["how", "was", "this", "made"], ["how", "this", "was", "made"], ["intent", "history"],
        ["new", "work", "appears", "on", "the", "map"], ["checkpoint", "recovery"],
    ],
    "retired-positioning": [["say", "what", "you", "want"], ["cold", "resume"]],
    "internal-id": [r"\b(?:ws-(?:agy|scout)-[a-z0-9-]+|FD-\d{1,3}|LB\d{1,2}|RU\d{1,3}[A-Z]?)\b"],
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
    """Oulipoly's tenant records across its mounted domains, as a receiver would read them."""
    found = [
        _product("latvor", "Latvor", "living", mark=MARKS["latvor"], providers=("GitHub",), evidence=_evidence(SERVED)),
        _product("oulipoly", "Oulipoly", "living", mark=MARKS["oulipoly"], evidence=_evidence(EDITION)),
        *(_product(n.lower(), n, "retired") for n in RETIRED_PRODUCTS),
        *(_product(n.lower(), n, "rejected") for n in REJECTED_PRODUCTS),
        *(
            _record(MARKS[cut], "products-brand-mark", {
                "mark_id": MARKS[cut], "status": "living", "names": ["Counterpoise"],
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
        _decision("decision-positioning-pillars", _record("positioning", "products-positioning", {
            "positioning_id": "latvor-positioning",
            "pillars": [{"pillar": name, "facets": facets} for name, facets in PILLARS.items()],
        })),
        _record("auth-profile", "products-auth-profile", {
            "profile_id": "oulipoly-auth",
            "identity_platforms": [{"name": n, "chrome_patterns": c} for n, c in IDENTITY_PLATFORMS.items()],
            "provider_slugs": list(PROVIDER_SLUGS),
        }),
        _record("canvas-markup", "products-canvas-markup", {"markup_id": "latvor-canvas", "route": "/atlas/", "classes": CANVAS}),
    ]
    return found


OULIPOLY = discover_tenant_context(records())
RETIRED_NAMES = OULIPOLY.retired_names
RETIRED_TERMS = OULIPOLY.retired_terms
IDP_BRANDS = tuple(tuple(p.name.split()) for p in OULIPOLY.identity_platforms)
