"""Authenticated Products expansion and guarded local SDK projections."""

from collections import defaultdict
from copy import deepcopy
from datetime import datetime
import re

from managed_ai_domain_sdk import incidence as inc
from managed_ai_domain_sdk.incidence.model import require, text
from managed_ai_domain_sdk.types import DomainSdkError, strict_json_loads

from products_occurrences import expand_journey, validate_products_payload

PREFIX = "products-incidence/v1/"
WIRE = "products-incidence/1"
DECODER = "products-constituents/1"

_FORBIDDEN_BASIS_EXACT = frozenset({
    "graph-flow-barriers",
    "graph-flow-barrier-proposal",
    "graph-flow-signals",
    "codegraph-main-manifest",
    "codegraph-manifest",
    "module-heads-main-manifest",
    "mv-main-manifest",
    "health-witness",
    "graph-health-witness",
    "products-hypergraph-standup",
    "products-graph-standup",
})
_FORBIDDEN_BASIS_RE = re.compile(
    r"(?:^|-)(?:health-witness|claim-health|incidence-premise|incidence-operand|standup)(?:$|-)"
)
FORBIDDEN_STUB_LOCATORS = frozenset({
    "/content/by",
    "/content/author",
    "/content/as_of",
    "/content/also_on_record",
    "/content/assignee",
    "/content/created_at",
    "/content/updated_at",
    "/content/date",
    "/content/path",
    "/content/artifact_id",
    "/content/title",
})


def is_forbidden_stub_locator(locator: str | None) -> bool:
    """Reject single-pointer metadata stubs (/content/by, /content/author, etc.) in assertions."""
    if not isinstance(locator, str) or not locator.strip():
        return True
    cleaned = locator.strip()
    if cleaned in FORBIDDEN_STUB_LOCATORS:
        return True
    return False


def is_forbidden_basis_target(target_id: str, target_kind: str | None = None) -> bool:
    """Forbid wrapping health witnesses, barriers, codegraph manifests, or synthetic premises."""
    for value in (target_id, target_kind):
        if not isinstance(value, str) or not value:
            continue
        lowered = value.strip().lower()
        if lowered in _FORBIDDEN_BASIS_EXACT or _FORBIDDEN_BASIS_RE.search(lowered):
            return True
    return False


def put_derived_incidence(store, namespace: str, entries, *, read_versions=(), leases=()):
    """Write search-free derived products-incidence/v1/* metadata (never leaks into Tantivy)."""
    from managed_ai_information.core.backend_types import BackendRecord

    rows = []
    for key, value, version in entries:
        require(isinstance(key, str) and key.startswith(PREFIX), "non-incidence derived key")
        rows.append(BackendRecord(namespace, key, value, version))
    return store.put_derived_owners_atomically(rows, read_versions=read_versions, leases=leases)

# A star is an ordered bag. Additional roles come from the signed registration.
FAMILIES = {
    "products.promises/1": ("product_identity aggregate* capability",
                            "beneficiary need alternative* authority scope limits modality",
                            "promised_outcome acceptance_criterion"),
    "products.travels/1": ("prior_state intended_job",
                           "actor authorization route choice constraints competing_commitment*",
                           "next_state outcome exit_or_recovery"),
    "products.realizes/1": ("capability_release build evidence*",
                            "product_edition configuration deployment_scope surface previous_live",
                            "served_variant observed_result"),
    "products.qualifies/1": ("display_claim promise served_variant",
                             "audience evidence_opportunity criterion comparator",
                             "decision discrepancy* return_due*"),
}


def _equal(left, right):
    return inc.encode(left) == inc.encode(right)


def _roles(predicate, extensions):
    roles = {}
    for direction, names in zip(("in", "context", "out"), FAMILIES[predicate]):
        for name in names.split() + extensions.get(direction, []):
            role = name.removesuffix("*")
            require(text(role) and role not in roles, "duplicate role registration")
            roles[role] = (direction, name.endswith("*"))
    require(extensions.keys() <= {"in", "context", "out"}, "unknown direction")
    return roles


def extent(row, pointer):
    require(pointer == "/content" or pointer.startswith("/content/"), "outside content")
    for segment in pointer.split("/")[1:]:
        key = segment.replace("~1", "/").replace("~0", "~")
        require(key.replace("~", "~0").replace("/", "~1") == segment, "invalid pointer")
        if isinstance(row, list):
            require(key.isdecimal() and str(int(key)) == key and int(key) < len(row), "bad index")
            row = row[int(key)]
        else:
            require(isinstance(row, dict) and key in row, "missing extent")
            row = row[key]
    return row


def _pair(pin, resolve, publication):
    coord = [pin[k] for k in inc.EDITION]
    require(not is_forbidden_basis_target(coord[1]),
            f"forbidden assertion basis target {coord[1]!r}")
    require(not is_forbidden_stub_locator(pin.get("locator")),
            f"forbidden metadata stub locator {pin.get('locator')!r}")
    target = resolve(coord[0], "records/" + coord[1])
    require(_equal(inc.occurrence(target, publication), coord), "retained edition mismatch")
    row = publication.native_record(target.value)
    require(not is_forbidden_basis_target(coord[1], row.get("kind")),
            f"forbidden assertion basis target {coord[1]!r} ({row.get('kind')!r})")
    value = extent(row, pin["locator"])
    relation = dict(relation="derived-from", target=f"{coord[0]}:{coord[1]}",
                    target_version=coord[2], target_revision=coord[3], target_sha256=coord[4],
                    role=pin["role"], ordinal=pin["ordinal"], locator=pin["locator"])
    return relation, value


def _expand(spec, resolve, publication, home, *, home_namespace=None):
    """Compile from an independently authenticated, ordered owner inventory.

    Each recipe binds an assertion header to registered roles and original
    extents. A missing role has an owner, reason and wake instead of a selector.
    """
    require(text(spec["id"]), "missing owner name")
    body = deepcopy(spec["header"])
    body.update(format="products-assertion/1", assertions=[], groups=[])
    basis, relations, seen, editions = [], [], set(), {}
    for i, recipe in enumerate(spec["recipes"]):
        a = deepcopy(recipe["assertion"])
        predicate = a["predicate_edition"]
        roles = _roles(predicate, recipe.get("extensions", {}))
        identity = a["assertion_occurrence"]
        require(identity not in seen and a["issuer_and_permitted_use"] ==
                dict(issuer=body["issuer"], use=body["use"]), "wrong issuer, use or occurrence")
        seen.add(identity)
        interval = a["effective_interval"]
        start = datetime.fromisoformat(interval["from"])
        until = interval["until"]
        require(start.tzinfo and (until is None or start < datetime.fromisoformat(until)),
                "invalid effective interval")
        params = a["typed_parameters"]
        context = f"/content/assertions/{i}"
        slots, atoms, missing, provenance, values = [], [], [], [], {}
        vertices = set()
        require(recipe["roles"].keys() <= roles.keys(), "unregistered role")
        for role, (direction, repeated) in roles.items():
            bag = recipe["roles"].get(role, [])
            require(isinstance(bag, list) and (repeated or len(bag) == 1), "wrong multiplicity")
            for ordinal, item in enumerate(bag):
                if "unresolved" in item:
                    require(set(item) == {"unresolved"}, "ambiguous open role")
                    missing.append(dict(item["unresolved"], role=role, ordinal=ordinal))
                    continue
                pin = dict(item["pin"], role=role, ordinal=ordinal)
                relation, value = _pair(pin, resolve, publication)
                coord = [pin[k] for k in inc.EDITION]
                require(_equal(editions.setdefault(tuple(coord[:2]), coord), coord),
                        "conflicting retained editions")
                require(value is not None and text(item["kind"]), "untyped or null endpoint")
                j = len(basis)
                basis.append(pin)
                if home_namespace is None or coord[0] == home_namespace:
                    relations.append(relation)
                provenance.append(j)
                vertices.add(inc.digest([coord, pin["locator"]]))
                values[role, ordinal] = (pin, value)
                selector = dict(cite=j)
                if item.get("local") is True:
                    selector = dict(local=f"{context}/typed_parameters/atoms/{len(atoms)}")
                    atoms.append(dict(role=role, ordinal=ordinal, source_pair=j,
                                      kind=item["kind"], value=value))
                slots.append(dict(item["metadata"], role=role, ordinal=ordinal,
                                  direction=direction, selector=selector))
        for extra in recipe.get("dependencies", []):
            relation, _ = _pair(extra, resolve, publication)
            coord = [extra[k] for k in inc.EDITION]
            require(_equal(editions.setdefault(tuple(coord[:2]), coord), coord),
                    "conflicting dependency")
            provenance.append(len(basis))
            basis.append(extra)
            if home_namespace is None or coord[0] == home_namespace:
                relations.append(relation)
        require(inc.digest(slots) == params["expected_bag_digest"], "unexpected occurrence bag")
        params.update(atoms=atoms, unresolved=missing)
        a.update(ordered_slots=slots, provenance_occurrences=provenance)
        body["assertions"].append(a)
        if "journey" in recipe:
            _route(recipe["journey"], a, values, resolve, publication)
        if not missing and len(vertices) >= 3:
            body["groups"].append(dict(recipe.get("group", {}), index_id=home,
                                       type=predicate.split(".")[1].split("/")[0],
                                       context=context, slots=slots))
    validate_products_payload("products-assertion", body)
    return dict(id=spec["id"], kind="products-assertion", content=body, basis=basis,
                relations=relations)


def _route(scope, assertion, values, resolve, publication):
    require(assertion["predicate_edition"] == "products.travels/1"
            and assertion["modality"] in ("possible", "declared"), "route cannot prove use")
    pin, _ = values["route", 0]
    entry = resolve(pin["namespace"], "records/" + pin["id"])
    expanded = expand_journey(entry, publication, actor=values["actor", 0][1],
                       job=values["intended_job", 0][1],
                       episode=assertion["typed_parameters"]["episode"],
                       release=scope["release"], choices={int(k): v for k, v in scope["choices"].items()})
    require(type(scope["position"]) is int and 0 <= scope["position"] < len(expanded["edges"]),
            "invalid route occurrence")
    edge = expanded["edges"][scope["position"]]
    require(edge["assertion_occurrence"] == assertion["assertion_occurrence"]
            and pin["locator"] == edge["locator"], "crossed journey")
    for role in ("prior_state", "next_state"):
        other = values[role, 0][0]
        require(other["locator"] == edge[role] and all(other[k] == pin[k] for k in inc.EDITION),
                "wrong route endpoint")
    for role, field in (("choice", "action"), ("constraints", "capacity"),
                        ("outcome", "outcome"), ("exit_or_recovery", "exit_or_recovery")):
        if (role, 0) in values:
            require(_equal(values[role, 0][1], edge["context"].get(field)), "crossed route context")
    if not assertion["typed_parameters"]["unresolved"]:
        require(not edge["unresolved"] and all(s["guard"] == edge["context"]["guard"]
                for s in assertion["ordered_slots"]), "incomplete guarded path")


class Receiver:
    """The host supplies signed selection and inventory verifiers, never witness flags."""

    def __init__(self, publication, selection, registry, verify_selection):
        self.publication = publication
        self.selection = deepcopy(selection)
        self.registry = deepcopy(registry)
        self.verify_selection = verify_selection
        self.ns = selection["namespace"]
        self.pack = inc.Pack(PREFIX, WIRE, DECODER, lambda row: row["content"]["groups"],
                             self.verify, frozenset(selection["required_indexes"]))
        self.check()

    def check(self):
        s = self.selection
        require(all(e["owner_namespaces"] == e["shards"] == [self.ns]
                    for e in self.registry["entries"]), "nonlocal registry")
        require(self.verify_selection(s, self.registry) is True and s["registry"] == inc.digest(self.registry)
                and s["namespace"] == self.ns and self.registry["edition"] == s["edition"]
                and self.pack.required_indexes == frozenset(s["required_indexes"])
                and self.pack.required_indexes, "selection not authorized")
        entries, self.uncovered = inc.registry_indexes(self.registry, self.ns, self.pack)
        homes = []
        for name, e in entries.items():
            require(e["owner_namespaces"] == e["shards"] == [self.ns], "foreign mount")
            if s["use"] in e["required_uses"]:
                require(e["edition"] == s["edition"] and e["access_policy"] == s["policy"]
                        and _equal(e["coverage"], s["coverage"])
                        and _equal(e["predecessor"], s["predecessor"])
                        and e["required_uses"].count(s["use"]) == 1, "incompatible home")
                homes.append(name)
        require(len(homes) == 1 and homes[0] in self.pack.required_indexes, "ambiguous home")
        return homes[0]

    def companion(self, name, resolve):
        home = self.check()
        spec = self.selection["owners"][name]
        require(spec["id"] == name and spec["header"]["use"] == self.selection["use"],
                "owner outside selection")
        return _expand(spec, resolve, self.publication, home, home_namespace=self.ns)

    def verify(self, row, resolve):
        expected = self.companion(row["id"], resolve)
        require(row["active"] is True and _equal(expected, {k: row[k] for k in expected}),
                "companion differs from owner inventory")
        return True

    def projection(self, store, mount, *, check_cut, parity, retained_basis):
        require(callable(retained_basis) and mount.mode == "DUAL" and mount.namespace == self.ns
                and mount.registry_digest == self.selection["registry"]
                and mount.policy_digest == self.selection["policy"]
                and mount.coverage_id == self.selection["coverage"]["scope"]
                and len(mount.inventory) == len(self.selection["owners"])
                and {o[1] for o in mount.inventory} == self.selection["owners"].keys(),
                "incomplete owner cut")

        def current(m):
            self.check()
            return check_cut(m, self.selection) is True

        return inc.Projection(store, mount, current, parity, publication=self.publication,
                              pack=self.pack, retained_basis=retained_basis)

    def publish(self, store, name, resolve, *, intent, authorize, now):
        """Consume one host-authorized intent with the exact guarded native write."""
        spec = self.companion(name, resolve)
        pub = self.publication
        grant = authorize(self.ns, spec, intent, self.selection)
        require(grant and grant["exclusive"] is True and grant["intent_guard"] in grant["guards"]
                and grant["intent_guard"].version > 0 and grant["intent_guard"].namespace == self.ns
                and grant["payload"] == inc.digest(spec), "writer isolation or intent unavailable")
        previous = grant["predecessor"]
        require(type(previous) is int and previous >= 0, "invalid predecessor")
        reads = list(grant["guards"])
        for key, version in {((p["namespace"], "records/" + p["id"]), p["version"])
                             for p in spec["basis"]}:
            guard = pub.ReadVersion(*key, version)
            if guard not in reads:
                reads.append(guard)
        changes = pub.head_changes(store, self.ns, [spec], revise=previous > 0, updated_at=now)
        prior = changes[0].previous
        require((prior.version if prior else 0) == previous, "predecessor changed")
        saved, = pub.publish_graph_heads(store, self.ns, changes, read_versions=reads,
                                         emit_receipt=False)
        observed = store.get_record(self.ns, "records/" + name)
        require(inc.occurrence(observed, pub) == inc.occurrence(saved, pub), "uncertain write")
        self.verify(pub.native_record(observed.value), resolve)
        return observed


def dependencies(view):
    """Reverse closure includes source-only duties and non-slot dependencies."""
    reverse = defaultdict(set)
    for owner in view.mount.inventory:
        entry = view.store.get_record(owner[0], "records/" + owner[1])
        require(_equal(inc.occurrence(entry, view.publication), owner), "owner changed")
        row = view.publication.native_record(entry.value)
        for i, assertion in enumerate(row["content"]["assertions"]):
            key = (tuple(owner), f"/content/assertions/{i}")
            reverse[tuple(owner[:2])].add(key)
            for j in assertion["provenance_occurrences"]:
                pin = row["basis"][j]
                reverse[pin["namespace"], pin["id"]].add(key)
    return reverse


def reopen(before, after, changes):
    """Both dependency maps include owner-provided negatives and non-record keys."""
    return {consumer for key in changes for graph in (before, after)
            for consumer in graph.get(key, ())}


def _eligible(view, owner, context, question, authorize):
    source = view.store.get_record(owner[0], "records/" + owner[1])
    pub = view.publication
    require(inc.occurrence(source, pub) == owner, "owner advanced")
    row = pub.native_record(source.value)
    assertion = extent(row, context)
    guards = [pub.ReadVersion(source.namespace, source.key, source.version)]
    external = authorize(owner, context, question, assertion)
    require(external and not assertion["typed_parameters"]["unresolved"]
            and assertion["modality"] != "unknown"
            and (assertion["supersession_or_retraction"] or {}).get("action") != "retracts",
            "unresolved eligibility")
    guards.extend(external)
    for i in assertion["provenance_occurrences"]:
        pin = row["basis"][i]
        entry = view.store.get_record(pin["namespace"], "records/" + pin["id"])
        require(_equal(inc.occurrence(entry, pub), [pin[k] for k in inc.EDITION]),
                "dependency advanced")
        guards.append(pub.ReadVersion(entry.namespace, entry.key, entry.version))
    return guards


def query(roster, views, target, edition, question, *, authorize, consistent):
    """Read each mounted component separately. Recheck at consumption under read guards."""
    require(roster and len(set(roster)) == len(roster) and list(edition[:2]) == list(target),
            "invalid roster or target")
    vector, hits, held, guards = {}, [], [], {}
    for name in roster:
        view = views.get(name)
        if view is None:
            vector[name] = dict(state="MISSING")
            continue
        try:
            m = view.mount
            mark, edges = view.read()
            rows = inc.inbound([view], target, edition)
            body = strict_json_loads(mark.value, label="watermark")
            vector[name] = dict(state="READY", namespace=m.namespace, source_cut=m.source_cut,
                                mode=m.mode, generation=m.store_generation, registry=m.registry_digest,
                                policy=m.policy_digest, watermark=mark.version, proof=inc.digest(body))
            metadata = {}
            for _, edge in edges:
                meta = strict_json_loads(edge.metadata, label="incidence", require_object=False)
                metadata[inc.digest([meta[0], meta[4]])] = meta
            pending = []
            reg = view.store.get_record(m.namespace, view.registry_key)
            require(inc.digest(strict_json_loads(reg.value)) == m.registry_digest, "registry moved")
            reads = [*m.guards, view.publication.ReadVersion(m.namespace, mark.key, mark.version),
                     view.publication.ReadVersion(m.namespace, reg.key, reg.version)]
            # A filtered directory misses old editions and source-only assertions.
            # Test the unfiltered dependency closure before granting a negative.
            eligible = set()
            for owner, context in sorted(dependencies(view).get(tuple(target), ())):
                try:
                    reads.extend(_eligible(view, list(owner), context, question, authorize))
                    eligible.add((owner, context))
                except (ValueError, KeyError, OSError) as error:
                    held.append(dict(owner=name, cause=type(error).__name__,
                                     wake="reconcile eligibility and dependencies"))
            for _, vertex, _, group, position, _part in rows:
                meta = metadata[inc.digest([group, position])]
                require(_equal(vertex, meta[8]), "inbound mismatch")
                if (tuple(group[1]), meta[12]) in eligible:
                    pending.append(meta)
            require(view.check_cut(m) and view.store.get_record(m.namespace, mark.key).version == mark.version,
                    "watermark advanced")
            for guard in reads:
                key = guard.namespace, guard.key
                require(guards.setdefault(key, guard).version == guard.version, "inconsistent cut")
            hits.extend(pending)
        except (DomainSdkError, KeyError, OSError, ValueError, TypeError) as exc:
            vector[name] = dict(state="DENIED" if isinstance(exc, PermissionError) else "INVALID")
    uncovered = [k for k in roster if vector[k]["state"] != "READY"]
    complete = not held and not uncovered and consistent(roster, vector, question) is True
    answer = dict(vector=vector, hits=hits, held=held, uncovered=uncovered, complete=complete,
                  status="READY" if complete else "HOLD")
    return answer, inc.digest([roster, question, target, edition, answer]), tuple(guards.values())


def consume(expected, *args, guarded_use, **kwargs):
    answer, actual, guards = query(*args, **kwargs)
    require(answer["complete"] and actual == expected and guards, "refreeze before use")
    return guarded_use(answer, read_versions=guards)
