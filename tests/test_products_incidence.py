"""Full native publication and retained, local Products adjacency on disposable Membus."""

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
import json
import os
from pathlib import Path
from secrets import token_hex
import socket
import subprocess
from time import monotonic, sleep

import pytest
from managed_ai_domain_sdk import incidence as inc
from managed_ai_domain_sdk.pack_signals import validate_signals
from managed_ai_domain_sdk.types import DomainSdkError, sha256_bytes
from managed_ai_information.core.backend_types import BackendConflictError, StorageBackendError
from managed_ai_information.core.membus_backend import inbound_owner, route_key
from managed_ai_information.store.protocol.edition_pins import native_record
from tools import graph_publication as pub

from products_b3 import certificate
from products_incidence import (
    DECODER, FAMILIES, PREFIX, WIRE, Receiver, consume, dependencies, query,
)
from products_occurrences import TRANSFERS, expand_journey, judgment, transfer
from signals.products_health import MANIFEST, MODULE, NAMESPACE, WITNESS, _witness_head, publish_witness
from test_products_journey_profiler import _clean_multi_surface_journey

NS = "test-products"
INDEX = "an-independent-local-home"
NOW = "2026-12-31T00:00:00Z"


@contextmanager
def membus(tmp_path, auth=None):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        addr = sock.getsockname()
    endpoint = f"{addr[0]}:{addr[1]}"
    command = [os.environ["MEMBUS_BIN"], "serve", "--data-dir", str(tmp_path / "data"),
               "--http-listen", endpoint]
    if auth is not None:
        config = tmp_path / "disposable-auth.json"
        config.write_text(json.dumps(auth), encoding="utf-8")
        command.extend(["--auth-config", str(config)])
    proc = subprocess.Popen(command, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        deadline = monotonic()+20
        while True:
            assert proc.poll() is None and monotonic() < deadline
            try:
                with socket.create_connection(addr, timeout=0.2):
                    break
            except OSError:
                sleep(0.05)
        yield "http://" + endpoint
    finally:
        proc.terminate()
        proc.wait(timeout=10)
        if auth is not None:
            config.unlink()


@pytest.fixture
def store(tmp_path):
    with membus(tmp_path) as origin, pub.MembusV2Backend(origin) as backend:
        yield backend


def test_successor_witness_transaction_is_home_only(tmp_path, monkeypatch):
    foreign = ("test-products-peer-a", "test-products-peer-b")
    scopes = frozenset({NAMESPACE})
    admin_token, writer_token = token_hex(32), token_hex(32)

    def principal(ident, token, namespaces):
        grants = [dict(namespace_pattern=ns, key_prefix=[], permissions=["Write"]) for ns in namespaces]
        return dict(token=token, principal=dict(id=ident, grants=grants))

    auth = dict(mode="SelectedWrites", protected_namespaces=[NAMESPACE, *foreign],
                tokens=[principal("fixture-owner", admin_token, [NAMESPACE, *foreign]),
                        principal("products-writer", writer_token, scopes)])
    with (membus(tmp_path, auth) as origin,
          pub.MembusV2Backend(origin, token=admin_token) as admin,
          pub.MembusV2Backend(origin, token=writer_token) as writer_acl,
          pub.MembusV2Backend(origin, token=writer_token, publication_namespaces=scopes) as writer):
        def put(ns, heads, *, revise=False):
            changes = pub.head_changes(admin, ns, heads, updated_at=NOW, revise=revise)
            return pub.publish_graph_heads(admin, ns, changes)

        def head(ident):
            return dict(id=ident, kind="fixture", content={}, relations=[])

        with pytest.raises(StorageBackendError) as denied:
            writer_acl.put_record(foreign[0], "unrelated", b"denied")
        assert denied.value.status == 401

        source_rows = [put(ns, [head("evidence")])[0] for ns in foreign]
        local = put(NAMESPACE, [head(key) for key in (MANIFEST, MODULE, "qualified-file")])
        legacy_id = "products-claim-health"
        witness_key = "records/" + WITNESS
        legacy_key = "records/" + legacy_id
        declaration = json.loads((Path(__file__).resolve().parents[1] /
                                  "signals/graph-flow-signals.json").read_bytes())
        old_declaration = dict(declaration, content=dict(declaration["content"], witness=legacy_id),
                               relations=[dict(relation="measures", target=legacy_id)])
        old_witness = dict(head(legacy_id), kind=legacy_id, relations=[
            dict(relation="derived-from", target=f"{ns}:evidence") for ns in foreign])
        legacy, _ = put(NAMESPACE, [old_witness, old_declaration])
        legacy_owner, _ = inbound_owner(NAMESPACE, legacy_key)
        legacy_routes = admin.get_record(NAMESPACE, route_key(legacy_key))
        legacy_inbound = [admin.get_record(ns, legacy_owner) for ns in foreign]
        assert legacy_routes is not None and all(legacy_inbound)

        def measured():
            sources = {(row.namespace, row.key): (row.version, row.value) for row in [*source_rows, *local]}
            return _witness_head(dict(base="a" * 40), sources, "qualified-file")

        native_put = writer.put_records_atomically
        effects = []

        def checked_put(rows, *, read_versions):
            effects.append(writer.publication_effects(rows))
            assert {guard for guard in read_versions if guard.namespace != NAMESPACE} == {
                pub.ReadVersion(row.namespace, row.key, row.version) for row in source_rows}
            return native_put(rows, read_versions=read_versions)

        monkeypatch.setattr(writer, "put_records_atomically", checked_put)
        first = publish_witness(writer, measured(), updated_at=NOW)
        declaration_row, = put(NAMESPACE, [declaration], revise=True)
        assert validate_signals(declaration_row.value) is False
        assert native_record(declaration_row.value)["content"]["witness"] == WITNESS

        def concurrent_put(rows, *, read_versions):
            source_rows[0], = put(foreign[0], [dict(head("evidence"), content={"changed": True})], revise=True)
            return native_put(rows, read_versions=read_versions)

        with monkeypatch.context() as race:
            race.setattr(writer, "put_records_atomically", concurrent_put)
            with pytest.raises((BackendConflictError, StorageBackendError)):
                publish_witness(writer, measured(), updated_at=NOW, revise=True)
        assert admin.get_record(NAMESPACE, witness_key) == first

        second = publish_witness(writer, measured(), updated_at=NOW, revise=True)
        sealed = native_record(second.value)
        assert sealed["content"]["observed_targets"] == [
            [row.namespace, "evidence", row.version, native_record(row.value)["revision"],
             native_record(row.value)["sha256"], sha256_bytes(row.value)] for row in source_rows]
        assert sealed["previous_object"] == sha256_bytes(first.value)
        assert admin.get_blob(NAMESPACE, sealed["previous_object"]) == first.value
        assert effects == [dict(write_namespaces=[NAMESPACE], inbound_puts={}, inbound_removals={})] * 2
        assert writer.get_record(NAMESPACE, route_key(witness_key)) is None
        new_owner, _ = inbound_owner(NAMESPACE, witness_key)
        assert all(writer.get_record(ns, new_owner) is None for ns in foreign)
        assert admin.get_record(NAMESPACE, legacy_key) == legacy
        assert admin.get_record(NAMESPACE, route_key(legacy_key)) == legacy_routes
        assert [admin.get_record(ns, legacy_owner) for ns in foreign] == legacy_inbound


def publish(store, name, kind, content, revise=False):
    head = dict(id=name, kind=kind, content=content, basis=[], relations=[])
    changes = pub.head_changes(store, NS, [head], updated_at=NOW, revise=revise)
    entry, = pub.publish_graph_heads(store, NS, changes, emit_receipt=False)
    return entry


def fixture(store, predicate, *, partial=False, repeated=False):
    roles, slots, fields = {}, [], {}
    for direction, group in zip(("in", "context", "out"), FAMILIES[predicate]):
        for name in group.split():
            role = name.rstrip("*")
            fields[role] = role+"-value"
            roles[role] = [] if name.endswith("*") else [role]
    fields["extension"] = 42
    roles["recipient / local"] = ["extension", "extension"]
    first = next(iter(fields))
    target = publish(store, "facts", "products-evidence", fields)
    edition = inc.occurrence(target, pub)
    for direction, group in zip(("in", "context", "out"), FAMILIES[predicate]):
        names = [k.rstrip("*") for k in group.split()]
        if direction == "out":
            names.append("recipient / local")
        for role in names:
            for ordinal, field in enumerate(roles[role]):
                if partial and field == first:
                    roles[role][ordinal] = dict(unresolved=dict(reason="gap", owner="Products", wake="return"))
                    continue
                pin = dict(zip(inc.EDITION, edition), locator="/content/"+(first if repeated else field))
                metadata = dict(guard="signed-in", polarity="required", multiplicity_unit="event",
                                qualifiers={"preserve": [None, False]})
                local = field == first
                roles[role][ordinal] = dict(pin=pin, metadata=metadata, kind="evidence", local=local)
                selector = (dict(local="/content/assertions/0/typed_parameters/atoms/0")
                            if local else dict(cite=len(slots)))
                slots.append(dict(metadata, role=role, ordinal=ordinal, selector=selector, direction=direction))
    params = dict(episode="episode", receiver="products", purpose="journey", due_stage="design",
                  origin="owner", loss_ref="loss", expected_bag_digest=inc.digest(slots))
    a = dict(assertion_occurrence="event", predicate_edition=predicate, modality="declared",
             effective_interval={"from": NOW, "until": None}, support_class="static",
             issuer_and_permitted_use=dict(issuer="owner", use="joint"),
             registration_and_causal_context=dict(registration="signed", context="site", alternative="a"),
             scope_and_coverage=dict(scope="local", inventory="input", boundary="owner"),
             typed_parameters=params, supersession_or_retraction=None)
    spec = dict(id="companion", header=dict(edition_ref=inc.digest(edition), issuer="owner", use="joint"),
                recipes=[dict(assertion=a, roles=roles, extensions={"out": ["recipient / local*"]})])
    coverage = dict(scope="products/owner", authority="owner")
    entry = dict(index_id=INDEX, edition=1, owner_namespaces=[NS], shards=[NS], wire=WIRE,
                 decoder=DECODER, semantics="joint", access_policy="b"*64, coverage=coverage,
                 required_uses=["joint"], predecessor=None, retirement=None)
    registry = dict(edition=1, provenance="release", entries=[entry])
    selection = dict(namespace=NS, registry=inc.digest(registry), required_indexes=[INDEX], use="joint",
                     policy=entry["access_policy"], edition=1, coverage=coverage, predecessor=None,
                     owners={spec["id"]: spec})
    return target, selection, registry, slots


def receiver(s, r):
    pin = inc.digest([s, r])
    return Receiver(pub, s, r, lambda selection, registry: inc.digest([selection, registry]) == pin)


def test_native_cut_and_withdrawal(store):
    target, s, r, slots = fixture(store, "products.travels/1")
    product = receiver(s, r)
    index_key = PREFIX+"registry/"+inc.digest(r)
    intent_key = PREFIX+"intent"
    assert store.put_derived_owners_atomically([pub.BackendRecord(NS, index_key, inc.encode(r), 0),
                                               pub.BackendRecord(NS, intent_key, b"intent", 0)])
    intent = store.get_record(NS, intent_key)
    guard = pub.ReadVersion(NS, intent_key, intent.version)

    def authorize(ns, spec, token, selection):
        assert token == intent and selection == s and ns == NS
        return dict(exclusive=True, intent_guard=guard, guards=[guard], payload=inc.digest(spec),
                    predecessor=0)

    # The shared publisher admits peer products-assertion/1 companions on repo-*
    # while still reserving code-assertion/2 ingress for the guarded Code receiver.
    spec = product.companion("companion", store.get_record)
    changes = pub.head_changes(store, "repo-test-products", [spec], updated_at=NOW)
    assert len(changes) == 1 and changes[0].body["kind"] == "products-assertion"
    code_only = {
        **spec,
        "kind": "code-assertion",
        "content": {**spec["content"], "format": "code-assertion/2"},
    }
    with pytest.raises(ValueError, match="guarded Code"):
        pub.head_changes(store, "repo-test-products", [code_only], updated_at=NOW)
    assert store.get_record("repo-test-products", "records/companion") is None
    source = product.publish(store, "companion", store.get_record, intent=intent,
                             authorize=authorize, now=NOW)
    owner = inc.occurrence(source, pub)
    original = inc.occurrence(target, pub)
    pin = dict(O=original, locator="/content/actor")
    raw = dict(non_applicability_pin=pin, non_applicability_pin_digest=inc.digest(pin))
    check = lambda binding, pin, proof: binding == "duty" and proof == "actor-value"
    assert certificate(raw, "duty", store.get_record, pub, check)["certificate_verified"]
    with pytest.raises(DomainSdkError):
        certificate(raw, "different", store.get_record, pub, check)
    archive = {tuple(owner): {(NS, target.key): target}}

    def retained_basis(o):
        return lambda ns, key: archive[o][ns, key]

    def postings(direction, node):
        return store.retained_graph_postings(NS, INDEX, node, direction=direction,
                                             limit=100, max_bytes=1048576)

    root_key = PREFIX+"inventory"
    assert store.put_derived_owners_atomically(
        [pub.BackendRecord(NS, root_key, inc.encode([owner]), 0)])
    generation = str(postings("In", b"probe")["storage_epoch"])

    def mounted(product, owners, wanted):
        root = store.get_record(NS, root_key)
        g = pub.ReadVersion(NS, root_key, root.version)
        mount = inc.Mount(NS, "products/owner", inc.digest(r), "b"*64, generation,
                          root.version, owners, (g,))

        def current(m, selection):
            live = store.get_record(NS, root_key)
            return live.version == root.version and live.value == inc.encode(m.inventory)

        def parity(m, expected):
            cut = dict(generation=generation, complete_through=root.version, position=root.version)
            metas = [json.loads(edge.metadata) for key, edge in expected]
            actual = [(v[4], v[5], v[6], v[7], v[9], v[13]["slot"]) for v in metas]
            independent = [(i, item["role"], item["ordinal"], item["polarity"], item["selector"],
                            {k: item[k] for k in ("guard", "direction", "multiplicity_unit", "qualifiers")})
                           for i, item in enumerate(wanted)]
            return dict(source_cut=root.version, generation=generation, mode=m.mode, complete=True,
                        legacy_equal=actual == independent, answers_equal=actual == independent,
                        denials_equal=True, index_cuts={INDEX: cut}, legacy_cut=cut,
                        stream=inc.digest([[k, sha256_bytes(e.metadata)] for k, e in expected]))

        return product.projection(store, mount, check_cut=current, parity=parity,
                                  retained_basis=retained_basis)

    view = mounted(product, (owner,), slots)
    fence = view.fence()
    with pytest.raises(DomainSdkError):
        view.read()
    view.build(fence)
    mark, edges = view.read()
    assert len(edges) == len(slots)
    assert len(inc.inbound([view], owner[:2], owner)) == 1
    assert len(inc.inbound([view], original[:2], original)) == len(slots)-1
    assert dependencies(view)[NS, "facts"] == {(tuple(owner), "/content/assertions/0")}
    args = (["products"], {"products": view}, original[:2], original, {"receiver": "products"})
    checks = dict(authorize=lambda *a: [guard], consistent=lambda *a: True)
    result, checksum, guards = query(*args, **checks)
    assert result["complete"] and len(result["hits"]) == len(slots)-1
    assert consume(checksum, *args, guarded_use=lambda a, read_versions: read_versions,
                   **checks) == guards
    latest = publish(store, "facts", "products-evidence", native_record(target.value)["content"], True)
    with pytest.raises(DomainSdkError, match="stale certificate"):
        certificate(raw, "duty", store.get_record, pub, check)
    assert latest.version > target.version and view.read()[0].version == mark.version
    assert len(view.read(original[:2], original)) == len(slots)-1
    stale = query(*args, **checks)[0]
    latest_args = (*args[:3], inc.occurrence(latest, pub), args[-1])
    assert not query(*latest_args, **checks)[0]["complete"]
    assert stale["held"] and not stale["hits"] and not stale["complete"]
    with pytest.raises(DomainSdkError):
        consume(checksum, *args, guarded_use=lambda *a: pytest.fail(), **checks)
    archive[tuple(owner)][NS, target.key] = latest
    with pytest.raises(DomainSdkError):
        view.read()
    archive[tuple(owner)][NS, target.key] = target
    fence = view.fence(expected=mark.version)
    root = store.get_record(NS, root_key)
    assert store.put_derived_owners_atomically([replace(root, value=inc.encode([]))])
    with pytest.raises(BackendConflictError):
        store.put_derived_owners_atomically([replace(root, value=inc.encode([owner]))])
    empty = mounted(receiver(dict(s, owners={}), r), (), [])
    empty.build(fence)
    assert empty.read()[1] == []
    for _, edge in edges:
        assert edge.inbound_namespace is None
        assert not postings("Out", edge.source)["postings"]
        assert not postings("In", edge.target)["postings"]
    assert store.get_record(NS, source.key).value == source.value


@pytest.mark.parametrize("predicate", FAMILIES)
def test_closed_registration_and_provenance(store, predicate):
    _, s, r, slots = fixture(store, predicate)
    product = receiver(s, r)
    row = dict(product.companion("companion", store.get_record), active=True)
    assert product.verify(row, store.get_record)
    assert row["content"]["groups"][0]["slots"] == slots
    from products_occurrences import validate_products_payload
    invalid = deepcopy(row["content"])
    invalid["assertions"][0]["provenance_occurrences"].append(0)
    with pytest.raises(DomainSdkError, match="duplicate provenance"):
        validate_products_payload("products-assertion", invalid)
    for field in ("role", "guard", "direction", "multiplicity_unit", "polarity", "ordinal", "selector"):
        changed = deepcopy(row)
        changed["content"]["groups"][0]["slots"][0][field] = "other"
        with pytest.raises(DomainSdkError):
            product.verify(changed, store.get_record)
    changed = deepcopy(row)
    changed["relations"][1]["target_version"] += 1
    with pytest.raises(DomainSdkError):
        product.verify(changed, store.get_record)
    for override in (dict(retirement="retired"), dict(access_policy="other"), dict(shards=["other"])):
        altered = dict(r, entries=[dict(r["entries"][0], **override)])
        with pytest.raises(DomainSdkError):
            receiver(dict(s, registry=inc.digest(altered)), altered)


@pytest.mark.parametrize("options", [dict(partial=True), dict(repeated=True)])
def test_source_only(store, options):
    _, s, r, _ = fixture(store, "products.qualifies/1", **options)
    row = receiver(s, r).companion("companion", store.get_record)
    assert row["content"]["assertions"] and not row["content"]["groups"]


def test_route_preserves_unreachable_parallel_and_recovery(store):
    doc = _clean_multi_surface_journey()
    doc["edges"].append(deepcopy(doc["edges"][0]))
    doc["nodes"].append(dict(doc["nodes"][0], id="island"))
    entry = publish(store, "graph", "products-journey-graph", doc)
    result = expand_journey(entry, pub, actor="visitor", job="publish", episode="one", release="a", choices={})
    assert result["unreachable"] == ["island"]
    assert result["source"] == doc and len(result["edges"]) == len(doc["edges"])
    assert result["edges"][0]["assertion_occurrence"] != result["edges"][-1]["assertion_occurrence"]
    assert result["edges"][0]["unresolved"] and set(result["channels"].values()) == {"unobserved"}

    # Bind a real edge and both scoped node positions to the P2 recipe.
    _, selection, registry, slots = fixture(store, "products.travels/1")
    recipe = selection["owners"]["companion"]["recipes"][0]
    context = dict(guard="signed-in", action="choice-value", capacity="constraints-value",
                   outcome="outcome-value", exit_or_recovery="exit_or_recovery-value")
    expanded = expand_journey(entry, pub, actor="actor-value", job="intended_job-value",
                              episode="episode", release="a", choices={0: context})
    edge = expanded["edges"][0]
    recipe["journey"] = dict(position=0, choices={"0": context}, release="a")
    recipe["assertion"].update(modality="possible", assertion_occurrence=edge["assertion_occurrence"])
    for role, locator in (("route", edge["locator"]), ("prior_state", edge["prior_state"]),
                          ("next_state", edge["next_state"])):
        recipe["roles"][role][0]["pin"] = dict(zip(inc.EDITION, inc.occurrence(entry, pub)),
                                                locator=locator)
    row = receiver(selection, registry).companion("companion", store.get_record)
    assert row["content"]["groups"][0]["slots"] == slots
    recipe["journey"]["position"] = len(doc["edges"])-1
    with pytest.raises(DomainSdkError, match="crossed journey"):
        receiver(selection, registry).companion("companion", store.get_record)
    recipe["assertion"]["modality"] = "observed"
    with pytest.raises(DomainSdkError, match="cannot prove use"):
        receiver(selection, registry).companion("companion", store.get_record)


@pytest.mark.parametrize("name", TRANSFERS)
def test_scoped_research(name):
    families, scope, fields, _ = TRANSFERS[name]
    args = [name, families[0], {scope: True}, dict.fromkeys(fields, "fact"), ["study", "challenge"]]
    assert not transfer(*args, verify_pair=lambda *a: True)["credit"]
    with pytest.raises(DomainSdkError):
        transfer(*args, verify_pair=lambda *a: False)
    args[2] = {}
    with pytest.raises(DomainSdkError):
        transfer(*args, verify_pair=lambda *a: True)


def test_mixed_surface_preserves_distinct_decisions():
    origin = dict.fromkeys(("duty", "occurrence", "party", "purpose", "episode", "surface", "alternative"), "x")
    duties = [dict(principal=k, predicate=p, direction="out", ordinal=0, stage="delivery")
              for k, p in (("Products", "P2"), ("Communication", "C2"))]
    checks = dict(verify=lambda *a: True, compatible=lambda *a: True)
    jid = judgment(origin, "q", duties, [], **checks)["jid"]
    rows = [dict(jid=jid, duty=d, status="PASS", witness=d["principal"], receipt="seen", returned=True,
                 O=["owner"], locator="/content", cut="cut", build="a", validity="now", wake="edit",
                 loss="map") for d in duties]
    for peer, joint in (("PASS", "PASS"), ("HOLD", "HOLD"), ("FAIL", "FAIL")):
        rows[1]["status"] = peer
        result = judgment(origin, "q", duties, rows, **checks)
        assert result["joint"] == joint and result["standing"] == ["PASS", peer]
