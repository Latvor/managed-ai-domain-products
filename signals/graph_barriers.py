"""Products ownership of protected outcomes for the Graph-Flow health barrier."""

import argparse
import json
from pathlib import Path
import sys

from managed_ai_domain_sdk.types import sha256_bytes
from managed_ai_information.store.protocol.edition_pins import native_record

from bindings._common import digest, require
from products_b3 import WITNESS
from signals.handoff import CODE_WITNESS
from signals.products_health import MANIFEST, NAMESPACE, _batch, publication_inputs

LEGACY_WITNESS = "products-claim-health"
ROSTER = "graph-flow-barriers"
PROPOSAL = "graph-flow-barrier-proposal"
SLOT = "graph-to-patch"
OUTCOMES = {
    "claim-register-conservation": ("qualified-register-preserved", "conservation"),
    "contradicted-claim-isolation": ("findings-only", "challenged"),
    "dev-handoff-lineage": ("launch-order-and-return-linked", "dev_handoff"),
    "live-rendered-readback": ("retained-native-pixels", "rendered"),
}


def observations(content):
    register = content["conservation"]
    good, bad = content["qualified"], content["challenged"]
    dev, media = content["dev_handoff"], content["rendered"]
    return {
        "claim-register-conservation": register["preserved"] is True
            and good["claims"] == len(register["ids"]) > 0 and good["findings"] == 0
            and good["target"] == "qualified-claim-register" and good["outcome"] == "supports"
            and good["evidence_pinned"] is True and content["reconciliation"]["matches_register"] is True,
        "contradicted-claim-isolation": bad["outcome"] == "contradicts" and bad["findings"] > 0
            and bad["target"] == "claim-wording-findings" and bad["evidence_pinned"] is True
            and bad["publication_sha256"] != good["publication_sha256"]
            and bad["register_sha256"] != good["register_sha256"],
        "dev-handoff-lineage": dev["linked"] is True and dev["steps"]["all"] > 0
            and dev["code"]["id"] == CODE_WITNESS
            and len(dev["owners"]) == 2 and all(row["linked"] is True for row in dev["owners"]),
        "live-rendered-readback": media["verified"] is True
            and media["source"]["id"] in ("media-rendered-readback", "media-rendered-readback-v2")
            and len(media["frames"]) == 2
            and all(f["matched"] is True and f["native"] == f["retained"] for f in media["frames"]),
    }


def declaration(witness, pin, *, previous=None, relations=(), proposal=False):
    """Retain owner decisions and receiver returns across source refreshes."""
    content = witness["content"]
    require(witness["id"] == witness["kind"] == WITNESS and witness["active"] is True
            and content["namespace"] == NAMESPACE and content["reference"] == "main"
            and content["format"] == "products-claim-health/1"
            and set(observations(content)) == OUTCOMES.keys(), "wrong Products witness")
    previous = previous or {}
    if previous:
        require(previous["namespace"] == NAMESPACE and previous["reference"] == "main"
                and previous["source"] in (LEGACY_WITNESS, WITNESS)
                and len(previous["uses"]) == len(OUTCOMES)
                and {u["id"] for u in previous["uses"]} == OUTCOMES.keys(),
                "resolve the prior Products inventory before replacing it")
    uses, alternatives = [], []
    predicates = [sha256_bytes(Path(__file__).with_name(name).read_bytes())
                  for name in ("graph_barriers.py", "handoff.py", "products_health.py",
                               "operational.py", "graph-flow-signals.json")]
    for name, (observation, operand) in OUTCOMES.items():
        match = dict(scope="products", outcome=name, observation=observation, guard=[["/active"]])
        occurrence = dict(id=name + "-assessment", recipient="products", due=64)
        uses.append(dict(id=name, slot=SLOT, required=True, protected=True,
                         input="/content/" + operand, occurrences=[occurrence], **match))
        alternatives.append(dict(offer=dict(family=name, **match),
                                 predicate=digest([predicates, name, observation])))
    body = dict(namespace=NAMESPACE, reference="main", base=sha256_bytes(content["base"].encode()),
                authority=digest([SLOT, OUTCOMES]), now=max(previous.get("now", 0), pin["version"]),
                inventory="complete", source=WITNESS, pin=pin, packs=["products"],
                uses=uses, alternatives=alternatives, decisions=previous.get("decisions", []),
                returns=previous.get("returns", []))
    source = dict(relation="derived-from", target=WITNESS)
    return dict(id=PROPOSAL if proposal else ROSTER, kind=ROSTER, content=body,
                relations=list(relations) if source in relations else [*relations, source])


def current(origin, commit, *, proposal=False, receiver=None):
    """Re-read the sealed witness, including its dependencies, before proposing a roster."""
    names = [WITNESS, MANIFEST, ROSTER]
    if proposal:
        names.append(PROPOSAL)
    keys = [(NAMESPACE, "records/" + name) for name in names]
    rows = _batch(origin, keys, optional=keys[2:])
    previous = None
    if keys[2] in rows:
        old = native_record(rows[keys[2]][1])
        require(old["id"] == old["kind"] == ROSTER and old["active"] is True, "wrong prior roster")
        previous = old["content"]
    version, raw = rows[keys[0]]
    witness = native_record(raw)
    expected, _ = publication_inputs(origin, commit, receiver=receiver)
    require(all(witness[name] == expected[name] for name in ("content", "basis", "relations"))
            and _batch(origin, keys, optional=keys[2:]) == rows, "stale Products witness")
    relations = ()
    if keys[-1] in rows:
        incumbent = native_record(rows[keys[-1]][1])
        require(incumbent["id"] == names[-1] and incumbent["kind"] == ROSTER
                and incumbent["active"] is True, "wrong prior Products barrier")
        relations = incumbent["relations"]
    return declaration(witness, dict(version=version, sha256=sha256_bytes(raw)),
                       previous=previous, relations=relations, proposal=proposal)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--membus-url", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--proposal", action="store_true")
    parser.add_argument("--authenticated-b3", action="store_true")
    args = parser.parse_args()
    if args.authenticated_b3:
        import os
        from managed_ai_information.store.domain_api import MembusV2Backend
        from signals.products_b3_receiver import AuthenticatedProductsB3Receiver, open_authenticated_writer

        token = os.environ.get("MEMBUS_TOKEN")
        writer_cm = (
            MembusV2Backend(args.membus_url, token=token, publication_namespaces=frozenset({NAMESPACE}))
            if token else open_authenticated_writer(args.membus_url)
        )
        with writer_cm as writer:
            receiver = AuthenticatedProductsB3Receiver(args.membus_url, writer, Path.cwd())
            json.dump(current(args.membus_url, args.commit, proposal=args.proposal, receiver=receiver), sys.stdout)
    else:
        json.dump(current(args.membus_url, args.commit, proposal=args.proposal), sys.stdout)

