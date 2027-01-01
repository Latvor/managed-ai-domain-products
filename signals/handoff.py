"""Operational evidence behind the Products ports. A compatible port is not a delivery."""

import re

from managed_ai_domain_sdk.types import sha256_bytes
from managed_ai_information.store.protocol.edition_pins import native_record

from bindings._common import digest, require
from signals.operational import HANDOFFS, LATVOR, LAUNCH, PRODUCTS, _targets

CODE = "code-workflows"
CODE_WITNESS = "code-graph-health-witness-v2"
CODE_WITNESS_KINDS = frozenset({CODE_WITNESS, "code-graph-health-witness"})
CUT = "domain-packs/_cut/active"
DEMAND = ("oulipoly-business-operations", "obligation-business-demand-to-products-20261225")
INTAKE = PRODUCTS, HANDOFFS[0]
REQUEST = PRODUCTS, HANDOFFS[2]
INDEX = LATVOR, LAUNCH
CARRIER = LATVOR, "obligation-latvor-dev-handoff-outcomes-and-room-privacy-20261225"
RECEIVER = LATVOR, "obligation-latvor-dp3-receiving-20261225"
DEV_OWNERS = {"repo-managed-ai-coordination", "repo-managed-ai-cloud"}
MEDIA_GRAPH = "repo-managed-ai-domain-media", "codegraph-main-manifest"

HANDOFF = {**dict.fromkeys((DEMAND, INTAKE, REQUEST, CARRIER, RECEIVER),
                           "obligation"), INDEX: "operational-readiness-index",
           MEDIA_GRAPH: "codegraph-manifest"}


def address(source):
    return source[0], "records/" + source[1]


def read_source(rows, source, kind):
    version, raw = rows[address(source)]
    head = native_record(raw)
    kinds = (kind,) if isinstance(kind, str) else kind
    require(head["active"] is True and head["kind"] in kinds and head["id"] == source[1],
            f"wrong operational record {source}")
    return head, dict(namespace=source[0], id=source[1], version=version, sha256=sha256_bytes(raw))


def peer_source(rows, namespace, declaration, commit):
    """Use the peer's signed selector to resolve the source behind its published ports."""
    spec = declaration["content"]
    source = namespace, spec["witness"]
    kind = CODE_WITNESS_KINDS if source == ("repo-code-review-workflows", CODE_WITNESS) else source[1]
    head, pin = read_source(rows, source, kind)

    def select(field):
        value = head
        for key in spec[field].removeprefix("/").split("/"):
            value = value[key]
        return value

    require(spec.get("namespace_prefix", "") + select("namespace") == namespace
            and spec["target"] == select("reference") == "main" and select("base") == commit,
            f"stale peer witness {source}")
    return head["content"], pin


def _sha(value):
    return isinstance(value, str) and bool(re.fullmatch("[0-9a-f]{64}", value))


def rendered(media, graph):
    """Check retained pixels from both Media renders on the delivered source edition."""
    delivery = media["delivery"]
    frames = []
    for shot in (media["first"], media["second"]):
        pixels = shot["pixels"]
        rgba = shot["native_hashes"]["rgba_sha256"]
        frames.append(dict(shot=shot["shot"], native=rgba, retained=pixels["rgba_sha256"],
                           png=pixels["png_sha256"], crop=pixels["crop_sha256"],
                           matched=shot["rgba_match"] is True and shot["repeat_frames"] == 1
                           and _sha(rgba) and rgba == pixels["rgba_sha256"]
                           and _sha(pixels["png_sha256"]) and _sha(pixels["crop_sha256"])
                           and pixels["crop_peak_alpha"] > 0 and pixels["discarded_peak_alpha"] == 0))
    distinct = all(len({f[key] for f in frames}) == 2 for key in ("shot", "native", "png", "crop"))
    joint = media["joint"]
    valid = (media["schema"] == "media-rendered-readback/1"
             and media["commit"] == graph["commit"] and delivery["tree"] == graph["tree"]
             and graph["scope"] == "main" and graph["repo_name"] == media["repo_name"]
             and _sha(media["receipt_sha256"]) and _sha(delivery["emission"]["sha256"])
             and delivery["emission"]["version"] > 0 and bool(delivery["receipt"])
             and all(joint[k] is True for k in ("same_reader", "distinct_crop", "distinct_square"))
             and distinct and all(f["matched"] for f in frames))
    return dict(commit=media["commit"], frames=frames, receipt=delivery["receipt"],
                emission=delivery["emission"], verified=valid)


def development_sources(request):
    """Resolve both recipient duties and the cited return from the standing owner."""
    def follow(relation):
        sources = []
        for edge in request["relations"]:
            if edge["relation"] == relation:
                ns, _, ident = edge["target"].partition(":")
                require(ns in DEV_OWNERS and ident and ":" not in ident and "/" not in ident,
                        "unqualified development target")
                sources.append((ns, ident))
        return sorted(sources)

    duties = follow("transposes-to")
    returns = follow("return-example")
    require(len(duties) == len(DEV_OWNERS) and {ns for ns, _ in duties} == DEV_OWNERS
            and len(returns) == 1 and returns[0] not in duties, "ambiguous development handoff")
    return {**dict.fromkeys(duties, "obligation"), returns[0]: "semantic-return"}


def lineage(heads, order):
    """Follow the launch carrier into both Dev owners and back to the Products receiver."""
    def links(a, relation, b):
        return ":".join(b) in _targets(heads[a], relation)

    *duties, response = development_sources(heads[REQUEST])
    order_ok = (order["index"] == LAUNCH and order["counts_match"] and not order["unlinked"]
                and order["observation_linked"] and CARRIER[1] in order["carriers"]
                and CARRIER[1] in _targets(heads[INDEX], "tracks-open-obligation"))
    demand = (links(DEMAND, "transposes-to", INTAKE) and links(INTAKE, "receives-from", DEMAND)
              and links(INTAKE, "requests-through", REQUEST))
    owners = [dict(owner=n, status=heads[n, i]["content"]["status"],
                   linked=links(CARRIER, "requested-from", (n, i))
                   and links(REQUEST, "transposes-to", (n, i))
                   and links((n, i), "receives-from", REQUEST)
                   and links((n, i), "returns-to", RECEIVER)
                   and links((n, i), "considers", response)) for n, i in duties]
    received = (links(REQUEST, "received-by", RECEIVER) and links(RECEIVER, "receives-from", REQUEST)
                and links(RECEIVER, "receives", response) and links(response, "returns-to", RECEIVER)
                and links(response, "returns-to", REQUEST))
    return dict(index=LAUNCH, steps=order["steps"], carrier=CARRIER[1], owners=owners,
                return_status=heads[response]["content"]["status"],
                receiver_status=heads[RECEIVER]["content"]["status"],
                linked=demand and order_ok and received and all(row["linked"] for row in owners))


def bind_sources(rows, peers, routes, content):
    """Bind route measurements to native occurrences as well as the immutable port contracts."""
    heads, pins = {}, {}
    request, _ = read_source(rows, REQUEST, "obligation")
    for source, kind in (HANDOFF | development_sources(request)).items():
        heads[source], pins[source] = read_source(rows, source, kind)
    order = content["operational"][LATVOR]
    dev = lineage(heads, order)
    media, media_pin = peers["media"]
    readback = rendered(media, heads[MEDIA_GRAPH]["content"])
    readback["source"] = media_pin
    readback["manifest"] = pins[MEDIA_GRAPH]
    dev["sources"] = [pins[k] for k in heads if k != MEDIA_GRAPH]
    dev["code"] = peers[CODE][1]
    for name, report in routes.items():
        src, dst = name.split("-to-")
        if src == "products":
            inputs = [pins[INTAKE], pins[INDEX], *content["reconciliation"]["pins"]]
            subject = content["qualified"]["publication_sha256"]
        else:
            inputs = [peers[src][1]]
            subject = inputs[0]["sha256"]
        if src == "business":
            inputs.extend((pins[DEMAND], pins[INTAKE]))
        if CODE in (src, dst):
            inputs.extend(p for p in dev["sources"] if p not in inputs)
        if src == "media":
            inputs.append(pins[MEDIA_GRAPH])
        report.update(sources=inputs, subject_sha256=digest([name, subject, inputs]))
    return dict(dev_handoff=dev, rendered=readback)

