"""Authenticated SelectedWrites B3 receiver for Products (products-claim-health-v2).

Computes B3 duty standing from sealed Products witness inputs, live
products-incidence/v1/ readback, and SelectedWrites writer authority. Never
fabricates exclusions, never upgrades unmeasured or stale duties to PASS, and
reports proven adverse conditions honestly as FAIL.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re

from managed_ai_domain_sdk.incidence import EDITION, digest, encode, occurrence
from managed_ai_domain_sdk.types import DomainSdkError, sha256_bytes, strict_json_loads
from managed_ai_information.core.backend_types import BackendRecord
from managed_ai_information.store import domain_api
from managed_ai_information.store.domain_api import ReadVersion, native_record

from products_b3 import DUTIES, STRUCTURE, WITNESS, declaration as check_declaration
from products_claim_gate import valid_agency_remit
from products_incidence import (
    DECODER, FAMILIES, PREFIX, WIRE, is_forbidden_basis_target, is_forbidden_stub_locator,
)
from products_journey_profiler import TRIAD_CHANNELS, profile_journey_graph
from products_occurrences import validate_products_payload

NAMESPACE = "repo-managed-ai-domain-products"
MANIFEST = "codegraph-main-manifest"
SEMANTIC_INDEX = "managed-ai-footprint-v1-products-semantic"
RECEIVER_VERSION = "products-b3-receiver/1"

_SHA64 = re.compile(r"^[0-9a-f]{64}$")
_SHA40 = re.compile(r"^[0-9a-f]{40}$")


def _is_sha64(value) -> bool:
    return isinstance(value, str) and bool(_SHA64.fullmatch(value))


def _is_sha40(value) -> bool:
    return isinstance(value, str) and bool(_SHA40.fullmatch(value))


def _item(source_occ: str, role: str, ordinal: int, polarity: str,
          alternative: str, boundary: str, value) -> list:
    """Build a canonical 7-element occurrence preimage for products_b3.decide()."""
    return [source_occ, role, int(ordinal), polarity, alternative, boundary, value]


def _duty(expected: list, actual: list, *, due: bool = True, closed: bool = True,
          gaps: list[str] | None = None, adverse: list[str] | None = None) -> dict:
    return {
        "expected": expected,
        "actual": actual,
        "gaps": list(gaps or []),
        "adverse": list(adverse or []),
        "due": due,
        "closed": closed,
    }


def _hold_duty(source_occ: str, role: str, boundary: str, reason: str) -> dict:
    return _duty(
        [_item(source_occ, role, 0, "+", "required", boundary, "verified")],
        [],
        due=True,
        closed=False,
        gaps=[reason],
        adverse=[],
    )


def open_authenticated_writer(origin: str | None = None):
    """Open the live SelectedWrites DomainWriter for Products via selected_writes."""
    import selected_writes

    writer = selected_writes.open_receiver("products", "writer")
    if origin and hasattr(writer, "base_url"):
        if writer.base_url.rstrip("/") != origin.rstrip("/"):
            writer.close()
            raise DomainSdkError(
                f"SelectedWrites writer origin {writer.base_url!r} != requested {origin!r}"
            )
    return writer


class AuthenticatedProductsB3Receiver:
    """Evaluate Products B3 signals strictly under authenticated SelectedWrites scope."""

    def __init__(self, origin: str, store, root: str | Path | None = None, *,
                 authenticated: bool | None = None, now: datetime | None = None):
        self.origin = origin
        self.store = store
        self.root = Path(root) if root is not None else None
        self.now = now
        self.guards: list[ReadVersion] = []
        if authenticated is None:
            scopes = getattr(store, "publication_namespaces", None)
            scoped = bool(scopes and scopes == frozenset({NAMESPACE}))
            if scoped and hasattr(store, "_token"):
                scoped = bool(getattr(store, "_token", None))
            self.authenticated = scoped
        else:
            self.authenticated = bool(authenticated)

    def authenticate(self, data) -> bool:
        """Fail closed unless writer authority and Products cut scope are authenticated."""
        if self.authenticated is not True or not isinstance(data, dict):
            return False
        cut = data.get("cut")
        return (
            isinstance(cut, dict)
            and cut.get("namespace") == NAMESPACE
            and isinstance(cut.get("q"), str)
            and bool(cut["q"])
        )

    def certify(self, raw, binding):
        """Never fabricate non-applicability exclusions."""
        return None

    def _record_guard(self, entry) -> None:
        if entry is None:
            return
        guard = ReadVersion(entry.namespace, entry.key, entry.version)
        if guard not in self.guards:
            self.guards.append(guard)

    def _get(self, namespace: str, key: str):
        try:
            entry = self.store.get_record(namespace, key)
        except Exception:
            return None
        if entry is not None:
            self._record_guard(entry)
        return entry

    def _list_prefix(self, namespace: str, prefix: str) -> list[BackendRecord]:
        result: list[BackendRecord] = []
        if not hasattr(self.store, "prefix_page"):
            return result
        after: bytes | None = None
        try:
            while True:
                page = self.store.prefix_page(namespace, prefix, after=after, limit=128)
                for row in page.records:
                    key_str = row.key.decode("utf-8") if isinstance(row.key, bytes) else str(row.key)
                    version = row.meta["version"] if isinstance(getattr(row, "meta", None), dict) else row.version
                    rec = BackendRecord(namespace, key_str, row.value, version)
                    self._record_guard(rec)
                    result.append(rec)
                if not page.truncated or not page.cursor:
                    break
                after = page.cursor
        except Exception:
            return []
        return result

    def _inspect_incidence(self, base: str) -> dict:
        """Read and independently verify live products-incidence/v1/ state."""
        state: dict = {
            "indexes": {},
            "watermarks": [],
            "intent": None,
            "intent_version": None,
            "inventory": [],
            "inventory_version": None,
            "owners": {},
            "assertions_by_predicate": {},
            "forbidden_basis": [],
            "forbidden_predicates": {},
            "parity_gaps": [],
            "parity_adverse": [],
            "currency_gaps": [],
            "currency_adverse": [],
        }

        wm_entries = self._list_prefix(NAMESPACE, PREFIX + "watermark/")
        ready_wms = []
        for entry in wm_entries:
            try:
                body = strict_json_loads(entry.value, label="watermark")
            except (DomainSdkError, ValueError, TypeError) as exc:
                state["parity_adverse"].append(f"corrupt watermark {entry.key}: {exc}")
                continue
            if not isinstance(body, dict):
                state["parity_adverse"].append(f"non-object watermark {entry.key}")
                continue
            scope_id = entry.key.removeprefix(PREFIX + "watermark/")
            if body.get("state") != "READY":
                state["parity_gaps"].append(
                    f"watermark {scope_id} state={body.get('state')!r}"
                )
                continue
            wm_info = {
                "key": entry.key,
                "version": entry.version,
                "sha256": sha256_bytes(entry.value),
                "state": body["state"],
                "mode": body.get("mode"),
                "source_cut": body.get("source_cut"),
                "registry_digest": body.get("registry_digest"),
                "policy_digest": body.get("policy_digest"),
                "parity_digest": body.get("parity_digest"),
                "store_generation": body.get("store_generation"),
                "index_cuts": body.get("index_cuts", {}),
                "uncovered": body.get("uncovered", []),
            }
            state["indexes"][scope_id] = wm_info
            ready_wms.append((scope_id, entry, body))

        state["watermarks"] = ready_wms
        if not ready_wms:
            if not state["parity_gaps"]:
                state["parity_gaps"].append("no READY products-incidence/v1 watermark")
            state["currency_gaps"].append("no READY products-incidence/v1 watermark")
            return state

        # Verify each READY watermark's registry, mode, index cuts, and cut page pins.
        for scope_id, _entry, body in ready_wms:
            if body.get("mode") != "DUAL":
                state["parity_adverse"].append(f"watermark {scope_id} mode={body.get('mode')!r} != DUAL")
            if body.get("uncovered"):
                state["parity_adverse"].append(f"watermark {scope_id} has uncovered mounts")
            source_cut = body.get("source_cut")
            if type(source_cut) is not int or source_cut <= 0:
                state["parity_adverse"].append(f"watermark {scope_id} invalid source_cut")
            idx_cut = (body.get("index_cuts") or {}).get(SEMANTIC_INDEX)
            if not isinstance(idx_cut, dict) or idx_cut.get("position") != source_cut:
                state["parity_adverse"].append(
                    f"watermark {scope_id} semantic index cut mismatch"
                )
            reg_digest = body.get("registry_digest")
            if not _is_sha64(reg_digest):
                state["parity_adverse"].append(f"watermark {scope_id} invalid registry_digest")
            else:
                reg_entry = self._get(NAMESPACE, f"{PREFIX}registry/{reg_digest}")
                if reg_entry is None:
                    state["parity_adverse"].append(f"missing registry {reg_digest}")
                else:
                    try:
                        reg_doc = strict_json_loads(reg_entry.value, label="registry")
                        if digest(reg_doc) != reg_digest:
                            state["parity_adverse"].append("registry digest mismatch")
                        entries = reg_doc.get("entries") or []
                        valid_entry = any(
                            isinstance(e, dict)
                            and e.get("index_id") == SEMANTIC_INDEX
                            and e.get("owner_namespaces") == [NAMESPACE]
                            and e.get("shards") == [NAMESPACE]
                            and e.get("wire") == WIRE
                            and e.get("decoder") == DECODER
                            for e in entries
                        )
                        if not valid_entry:
                            state["parity_adverse"].append("registry missing valid Products semantic index")
                    except (DomainSdkError, ValueError, TypeError) as exc:
                        state["parity_adverse"].append(f"corrupt registry: {exc}")

            # Verify cut page pins (sources, owners, directory).
            for root_field in ("source_inventory_root", "owner_map_root", "directory_root"):
                root_obj = body.get(root_field)
                if not isinstance(root_obj, dict) or not isinstance(root_obj.get("pages"), list):
                    state["parity_adverse"].append(f"watermark {scope_id} missing {root_field}")
                    continue
                for page_pin in root_obj["pages"]:
                    if not isinstance(page_pin, list) or len(page_pin) != 3:
                        state["parity_adverse"].append(f"malformed page pin in {root_field}")
                        continue
                    page_key, page_ver, page_sha = page_pin
                    page_entry = self._get(NAMESPACE, page_key)
                    if page_entry is None:
                        state["parity_adverse"].append(f"missing cut page {page_key}")
                    elif page_entry.version != page_ver or sha256_bytes(page_entry.value) != page_sha:
                        state["parity_adverse"].append(f"cut page mismatch at {page_key}")

        # Verify intent.
        intent_entry = self._get(NAMESPACE, PREFIX + "intent")
        if intent_entry is None:
            state["parity_gaps"].append("missing products-incidence/v1/intent")
            state["currency_gaps"].append("missing products-incidence/v1/intent")
        else:
            state["intent_version"] = intent_entry.version
            try:
                intent = strict_json_loads(intent_entry.value, label="intent")
                state["intent"] = intent
                if intent.get("scope") != "products/main":
                    state["parity_adverse"].append(f"unexpected intent scope {intent.get('scope')!r}")
                expected_ref = f"managed-ai-domain-products@{base}"
                if intent.get("edition_ref") != expected_ref:
                    state["currency_gaps"].append(
                        f"incidence intent edition_ref={intent.get('edition_ref')!r} != {expected_ref!r}"
                    )
            except (DomainSdkError, ValueError, TypeError) as exc:
                state["parity_adverse"].append(f"corrupt intent: {exc}")

        # Verify inventory and owner occurrences + basis currency.
        inv_entry = self._get(NAMESPACE, PREFIX + "inventory")
        if inv_entry is None:
            state["parity_adverse"].append("missing products-incidence/v1/inventory")
            state["currency_gaps"].append("missing products-incidence/v1/inventory")
            return state
        state["inventory_version"] = inv_entry.version

        try:
            inventory = strict_json_loads(inv_entry.value, label="inventory", require_object=False)
        except (DomainSdkError, ValueError, TypeError) as exc:
            state["parity_adverse"].append(f"corrupt inventory: {exc}")
            return state

        if not isinstance(inventory, list) or not inventory:
            state["parity_gaps"].append("empty products-incidence/v1/inventory")
            state["currency_gaps"].append("empty products-incidence/v1/inventory")
            return state

        state["inventory"] = inventory
        for coord in inventory:
            if not isinstance(coord, list) or len(coord) != 6:
                state["parity_adverse"].append("malformed inventory occurrence")
                continue
            ns, ident = coord[0], coord[1]
            owner_entry = self._get(ns, "records/" + ident)
            if owner_entry is None:
                state["parity_adverse"].append(f"missing inventory owner {ns}:records/{ident}")
                continue
            try:
                owner_doc = native_record(owner_entry.value)
            except Exception as exc:
                state["parity_adverse"].append(f"unreadable owner record {ns}:{ident}: {exc}")
                continue
            if owner_doc.get("active") is not True:
                msg = f"inventory owner {ns}:{ident} is inactive (active={owner_doc.get('active')!r})"
                state["parity_gaps"].append(msg)
                state["currency_gaps"].append(msg)
                continue
            try:
                live_occ = occurrence(owner_entry, domain_api)
            except Exception as exc:
                state["parity_adverse"].append(f"invalid owner occurrence {ns}:{ident}: {exc}")
                continue
            if encode(live_occ) != encode(coord):
                # Owner head moved past watermark inventory -> stale (currency HOLD) vs corrupt.
                state["currency_gaps"].append(
                    f"inventory owner {ns}:{ident}@{coord[2]} superseded by @{live_occ[2]}"
                )
                continue

            # Check basis pins: forbid witness/barrier/manifest/synthetic-premise targets and verify currency.
            owner_stale = False
            owner_forbidden = False
            basis = owner_doc.get("basis") or []
            if not basis:
                owner_forbidden = True
                msg = f"assertion owner {ident} has empty basis"
                state["forbidden_basis"].append(msg)
                state["parity_adverse"].append(msg)
            seen_basis = set()
            for pin in basis:
                if not isinstance(pin, dict) or not all(k in pin for k in EDITION):
                    state["parity_adverse"].append(f"malformed basis pin in {ident}")
                    continue
                if is_forbidden_stub_locator(pin.get("locator")):
                    owner_forbidden = True
                    msg = f"forbidden metadata stub locator {pin.get('locator')!r} in {ident}"
                    state["forbidden_basis"].append(msg)
                    state["parity_adverse"].append(msg)
                    continue
                b_coord = [pin[k] for k in EDITION]
                b_key = (b_coord[0], b_coord[1], b_coord[2])
                if b_key in seen_basis:
                    continue
                seen_basis.add(b_key)
                if is_forbidden_basis_target(b_coord[1]):
                    owner_forbidden = True
                    msg = f"forbidden basis target {b_coord[0]}:{b_coord[1]} in {ident}"
                    state["forbidden_basis"].append(msg)
                    state["parity_adverse"].append(msg)
                    continue
                b_entry = self._get(b_coord[0], "records/" + b_coord[1])
                if b_entry is None:
                    state["currency_gaps"].append(
                        f"basis target {b_coord[0]}:records/{b_coord[1]} missing"
                    )
                    owner_stale = True
                    continue
                try:
                    live_b_occ = occurrence(b_entry, domain_api)
                    b_doc = native_record(b_entry.value)
                except Exception as exc:
                    state["parity_adverse"].append(f"invalid basis target {b_coord[0]}:{b_coord[1]}: {exc}")
                    owner_stale = True
                    continue
                if is_forbidden_basis_target(b_coord[1], b_doc.get("kind")):
                    owner_forbidden = True
                    msg = (
                        f"forbidden basis target {b_coord[0]}:{b_coord[1]} "
                        f"(kind={b_doc.get('kind')!r}) in {ident}"
                    )
                    state["forbidden_basis"].append(msg)
                    state["parity_adverse"].append(msg)
                    continue
                if encode(live_b_occ) != encode(b_coord):
                    state["currency_gaps"].append(
                        f"stale basis {b_coord[0]}:{b_coord[1]}@{b_coord[2]} (live @{live_b_occ[2]})"
                    )
                    owner_stale = True

            if owner_forbidden:
                for assertion in owner_doc.get("content", {}).get("assertions") or []:
                    pred = assertion.get("predicate_edition")
                    if isinstance(pred, str):
                        state["forbidden_predicates"].setdefault(pred, []).append(
                            f"forbidden witness/manifest/synthetic basis in {ident}"
                        )
                continue

            state["owners"][(ns, ident)] = (owner_entry, owner_doc)

            # Index verified non-witness assertions by predicate family.
            for idx, assertion in enumerate(owner_doc.get("content", {}).get("assertions") or []):
                pred = assertion.get("predicate_edition")
                if isinstance(pred, str):
                    state["assertions_by_predicate"].setdefault(pred, []).append({
                        "owner_id": ident,
                        "owner_version": owner_entry.version,
                        "index": idx,
                        "assertion": assertion,
                        "stale": owner_stale,
                    })

        return state

    def _eval_structure(self, content: dict, sources: dict, declaration: dict, base: str) -> dict[str, dict]:
        duties: dict[str, dict] = {}
        # 1. Source graph invariants from codegraph-main-manifest.
        manifest_row = sources.get((NAMESPACE, "records/" + MANIFEST))
        manifest_ver = manifest_row[0] if manifest_row is not None else None
        if manifest_row is None:
            duties["source-graph-invariants"] = _hold_duty(
                f"{NAMESPACE}:records/{MANIFEST}", "manifest", "structure",
                "codegraph-main-manifest absent from sources",
            )
        else:
            m_ver, m_raw = manifest_row
            m_head = native_record(m_raw)
            cg = m_head["content"]
            inv = cg.get("invariants") or {}
            src = f"{NAMESPACE}:records/{MANIFEST}@{m_ver}"
            exp = [
                _item(src, "active", 0, "+", "manifest", "structure", True),
                _item(src, "commit", 1, "+", "manifest", "structure", base),
                _item(src, "pending", 2, "+", "manifest", "structure", []),
                _item(src, "zero_invariants", 3, "+", "manifest", "structure", [0, 0, 0, 0, 0]),
                _item(src, "hub_reach", 4, "+", "manifest", "structure", True),
                _item(src, "nonempty_files", 5, "+", "manifest", "structure", True),
            ]
            zero_inv = [inv.get(k) for k in ("dangling", "duplicate_pairs", "reverse_pairs", "lint", "sccs")]
            hub_ok = (inv.get("min_hub_reach") == 1 and inv.get("two_hop_reach") == 1)
            act = [
                _item(src, "active", 0, "+", "manifest", "structure", bool(m_head.get("active"))),
                _item(src, "commit", 1, "+", "manifest", "structure", cg.get("commit")),
                _item(src, "pending", 2, "+", "manifest", "structure", cg.get("pending")),
                _item(src, "zero_invariants", 3, "+", "manifest", "structure", zero_inv),
                _item(src, "hub_reach", 4, "+", "manifest", "structure", hub_ok),
                _item(src, "nonempty_files", 5, "+", "manifest", "structure", (cg.get("file_count") or 0) > 0),
            ]
            adverse = []
            if exp != act:
                adverse.append("codegraph-main-manifest invariants failed")
            duties["source-graph-invariants"] = _duty(exp, act, adverse=adverse)

        # 2. Register reconciliation integrity (pinned to real reconciled record/manifest occurrence).
        rec = content.get("reconciliation") or {}
        rec_pins = rec.get("pins") or []
        p0 = rec_pins[0] if rec_pins and isinstance(rec_pins[0], dict) else {}
        if p0.get("namespace") and p0.get("id") and type(p0.get("kv_version")) is int:
            src_r = f"{p0['namespace']}:records/{p0['id']}@{p0['kv_version']}"
        elif manifest_ver is not None:
            src_r = f"{NAMESPACE}:records/{MANIFEST}@{manifest_ver}"
        else:
            src_r = f"{NAMESPACE}:records/{MANIFEST}"
        exp_r = [
            _item(src_r, "verdict", 0, "+", "reconcile", "structure", "held"),
            _item(src_r, "reason", 1, "+", "reconcile", "structure", "agreement"),
            _item(src_r, "conflict", 2, "+", "reconcile", "structure", False),
            _item(src_r, "matches_register", 3, "+", "reconcile", "structure", True),
            _item(src_r, "pin_count", 4, "+", "reconcile", "structure", 2),
        ]
        act_r = [
            _item(src_r, "verdict", 0, "+", "reconcile", "structure", rec.get("verdict")),
            _item(src_r, "reason", 1, "+", "reconcile", "structure", rec.get("reason")),
            _item(src_r, "conflict", 2, "+", "reconcile", "structure", rec.get("conflict")),
            _item(src_r, "matches_register", 3, "+", "reconcile", "structure", rec.get("matches_register")),
            _item(src_r, "pin_count", 4, "+", "reconcile", "structure", len(rec_pins)),
        ]
        adv_r = ["register reconciliation conflict or mismatch"] if exp_r != act_r else []
        duties["register-reconciliation"] = _duty(exp_r, act_r, adverse=adv_r)

        # 3. Signal declaration integrity.
        decl_ok = False
        decl_err = None
        try:
            check_declaration(encode(declaration))
            decl_ok = declaration.get("content", {}).get("witness") == WITNESS
        except (DomainSdkError, KeyError, TypeError, ValueError) as exc:
            decl_err = str(exc)
        decl_row = sources.get((NAMESPACE, "records/graph-flow-signals"))
        decl_entry = None if decl_row is not None else self._get(NAMESPACE, "records/graph-flow-signals")
        decl_ver = decl_row[0] if decl_row is not None else (decl_entry.version if decl_entry is not None else None)
        src_d = (
            f"{NAMESPACE}:records/graph-flow-signals@{decl_ver}"
            if decl_ver is not None
            else f"{NAMESPACE}:records/graph-flow-signals"
        )
        exp_d = [_item(src_d, "declaration", 0, "+", "signals", "structure", True)]
        act_d = [_item(src_d, "declaration", 0, "+", "signals", "structure", decl_ok)]
        duties["signal-declaration"] = _duty(
            exp_d, act_d, adverse=[f"invalid declaration: {decl_err}"] if not decl_ok else []
        )

        # 4. Operational graph postings parity (oulipoly-products & latvor-product).
        op = content.get("operational") or {}
        exp_p, act_p, adv_p = [], [], []
        for idx, ns_key in enumerate(("oulipoly-products", "latvor-product")):
            row = op.get(ns_key) or {}
            ok = bool(row.get("postings_match") is True and (row.get("postings") or 0) > 0)
            ns_pins = sorted(
                (key, ver) for (ns, key), (ver, _) in sources.items()
                if ns == ns_key and key.startswith("records/")
            )
            op_src = f"{ns_key}:{ns_pins[0][0]}@{ns_pins[0][1]}" if ns_pins else ns_key
            exp_p.append(_item(op_src, "postings_match", idx, "+", "footprint", "structure", True))
            act_p.append(_item(op_src, "postings_match", idx, "+", "footprint", "structure", ok))
            if not ok:
                adv_p.append(f"operational postings mismatch on {ns_key}")
        duties["operational-graph-postings"] = _duty(exp_p, act_p, adverse=adv_p)

        # 5. Optional local release pin verification when checkout root is supplied.
        if self.root is not None and (self.root / "domain.json").is_file():
            domain_doc = strict_json_loads((self.root / "domain.json").read_bytes(), label="domain.json")
            exp_pin, act_pin, adv_pin = [], [], []
            for idx, member in enumerate(("binding", "catalogue")):
                ref = domain_doc[member]
                actual_sha = sha256_bytes((self.root / ref["path"]).read_bytes())
                exp_pin.append(_item("domain.json", member, idx, "+", "pin", "structure", ref["sha256"]))
                act_pin.append(_item("domain.json", member, idx, "+", "pin", "structure", actual_sha))
                if actual_sha != ref["sha256"]:
                    adv_pin.append(f"domain.json {member} sha256 drift")
            duties["release-pin-integrity"] = _duty(exp_pin, act_pin, adverse=adv_pin)

        return duties

    def _eval_incidence_parity(self, inc_state: dict) -> dict[str, dict]:
        adverse = list(inc_state["parity_adverse"])
        gaps = list(inc_state["parity_gaps"])
        ready_wms = inc_state["watermarks"]
        inv = inc_state["inventory"]
        src = f"{NAMESPACE}:{PREFIX}"

        if adverse:
            exp = [_item(src, "parity", 0, "+", "dual", "incidence", "READY")]
            return {"incidence-mount-parity": _duty(exp, [], adverse=adverse, gaps=gaps)}
        if gaps or not ready_wms or not inv:
            return {
                "incidence-mount-parity": _hold_duty(
                    src, "parity", "incidence",
                    "; ".join(gaps) if gaps else "awaiting READY products-incidence/v1 mount",
                )
            }

        exp, act = [], []
        for idx, (scope_id, entry, body) in enumerate(ready_wms):
            val = [body["state"], body["mode"], body["source_cut"], body["registry_digest"], []]
            exp.append(_item(f"{src}watermark/{scope_id}@{entry.version}", "watermark", idx, "+", "dual", "incidence", val))
            act.append(_item(f"{src}watermark/{scope_id}@{entry.version}", "watermark", idx, "+", "dual", "incidence",
                             [body.get("state"), body.get("mode"), body.get("source_cut"),
                              body.get("registry_digest"), list(body.get("uncovered") or [])]))
        inv_ver = inc_state.get("inventory_version")
        inv_src = f"{src}inventory@{inv_ver}" if type(inv_ver) is int else f"{src}inventory"
        exp_inv = [_item(inv_src, "owner_count", 0, "+", "dual", "incidence", len(inv))]
        act_inv = [_item(inv_src, "owner_count", 0, "+", "dual", "incidence", len(inc_state["owners"]))]
        if len(inc_state["owners"]) != len(inv) and not inc_state["currency_gaps"]:
            adverse.append("inventory owner resolution mismatch")
        if len(inc_state["owners"]) != len(inv) and inc_state["currency_gaps"]:
            return {
                "incidence-mount-parity": _duty(exp, act),
                "incidence-inventory-resolution": _hold_duty(
                    inv_src, "owner_count", "incidence",
                    "; ".join(inc_state["currency_gaps"]),
                ),
            }
        return {
            "incidence-mount-parity": _duty(exp, act),
            "incidence-inventory-resolution": _duty(exp_inv, act_inv, adverse=adverse),
        }

    def _eval_currency(
        self, content: dict, sources: dict, inc_state: dict, base: str, cut_epoch: int
    ) -> dict[str, dict]:
        # 1. Cut & peer edition currency pinned to real platform-domains:domain-packs/_cut/active.
        peers = content.get("peer_editions") or {}
        cut_key = ("platform-domains", "domain-packs/_cut/active")
        cut_row = sources.get(cut_key)
        cut_entry = None if cut_row is not None else self._get(*cut_key)
        cut_ver = cut_row[0] if cut_row is not None else (cut_entry.version if cut_entry is not None else None)
        cut_raw = cut_row[1] if cut_row is not None else (cut_entry.value if cut_entry is not None else None)
        src_c = (
            f"platform-domains:domain-packs/_cut/active@{cut_ver}"
            if type(cut_ver) is int
            else "platform-domains:domain-packs/_cut/active"
        )
        cut_epoch_ok = type(cut_epoch) is int and cut_epoch > 0
        if cut_raw is not None:
            try:
                cut_doc = strict_json_loads(cut_raw, label="domain-pack-cut")
                if cut_doc.get("cut_epoch") != cut_epoch:
                    cut_epoch_ok = False
            except (DomainSdkError, ValueError, TypeError):
                cut_epoch_ok = False
        exp_c = [
            _item(src_c, "base", 0, "+", "cut", "currency", True),
            _item(src_c, "cut_epoch", 1, "+", "cut", "currency", True),
            _item(src_c, "peer_pins", 2, "+", "cut", "currency", 6),
        ]
        valid_peers = sum(1 for v in peers.values() if _is_sha64(v))
        act_c = [
            _item(src_c, "base", 0, "+", "cut", "currency", _is_sha40(base)),
            _item(src_c, "cut_epoch", 1, "+", "cut", "currency", cut_epoch_ok),
            _item(src_c, "peer_pins", 2, "+", "cut", "currency", valid_peers),
        ]
        adv_c = ["cut or peer edition pins invalid"] if exp_c != act_c else []

        # 2. Incidence edition & basis pin currency (stale assertions HOLD per b3.operands.currency).
        intent_ver = inc_state.get("intent_version")
        src_i = (
            f"{NAMESPACE}:{PREFIX}intent@{intent_ver}"
            if type(intent_ver) is int
            else f"{NAMESPACE}:{PREFIX}intent"
        )
        cur_gaps = list(inc_state["currency_gaps"])
        cur_adv = list(inc_state["currency_adverse"])
        if cur_adv:
            inc_duty = _duty(
                [_item(src_i, "edition_ref", 0, "+", "current", "currency", f"managed-ai-domain-products@{base}")],
                [],
                adverse=cur_adv,
                gaps=cur_gaps,
            )
        elif cur_gaps or not inc_state["owners"]:
            inc_duty = _hold_duty(
                src_i, "edition_ref", "currency",
                "; ".join(cur_gaps) if cur_gaps else "no current incidence owners",
            )
        else:
            expected_ref = f"managed-ai-domain-products@{base}"
            actual_ref = (inc_state["intent"] or {}).get("edition_ref")
            exp_i = [
                _item(src_i, "edition_ref", 0, "+", "current", "currency", expected_ref),
                _item(src_i, "current_owners", 1, "+", "current", "currency", len(inc_state["inventory"])),
            ]
            act_i = [
                _item(src_i, "edition_ref", 0, "+", "current", "currency", actual_ref),
                _item(src_i, "current_owners", 1, "+", "current", "currency", len(inc_state["owners"])),
            ]
            inc_duty = _duty(exp_i, act_i)

        return {
            "peer-cut-currency": _duty(exp_c, act_c, adverse=adv_c),
            "incidence-edition-currency": inc_duty,
        }

    def _eval_portal_return(self, content: dict) -> dict[str, dict]:
        duties: dict[str, dict] = {}
        # 1. Bilateral route contracts (all 11 routes + code-workflows ready).
        routes = content.get("routes") or {}
        exp_r, act_r, adv_r = [], [], []
        for idx, name in enumerate(sorted(routes)):
            row = routes[name]
            ok = all(row.get(k) is True for k in ("publication", "evidence", "offered", "reconciled"))
            if "code-workflows" in name:
                ok = ok and row.get("ready") is True
            exp_r.append(_item(f"route:{name}", "reconciled", idx, "+", "bilateral", "portal", True))
            act_r.append(_item(f"route:{name}", "reconciled", idx, "+", "bilateral", "portal", ok))
            if not ok:
                adv_r.append(f"route {name} not reconciled")
        if not routes:
            duties["bilateral-routes"] = _hold_duty("routes", "reconciled", "portal", "no routes present")
        else:
            duties["bilateral-routes"] = _duty(exp_r, act_r, adverse=adv_r)

        # 2. Consumer rendered readback.
        rend = content.get("rendered") or {}
        frames = rend.get("frames") or []
        rend_ok = (
            rend.get("verified") is True
            and len(frames) == 2
            and all(f.get("matched") is True and f.get("native") == f.get("retained") for f in frames)
        )
        exp_m = [_item("media-rendered-readback", "verified", 0, "+", "readback", "portal", True)]
        act_m = [_item("media-rendered-readback", "verified", 0, "+", "readback", "portal", rend_ok)]
        duties["rendered-consumer-readback"] = _duty(
            exp_m, act_m, adverse=["rendered consumer readback failed"] if not rend_ok else []
        )

        # 3. Standing Products handoffs.
        pd = (content.get("operational") or {}).get("oulipoly-products") or {}
        pd_ok = (
            pd.get("linked") is True
            and pd.get("postings_match") is True
            and pd.get("drift") == []
            and len(pd.get("handoffs") or []) == 3
        )
        exp_h = [_item("oulipoly-products", "standing_handoffs", 0, "+", "handoff", "portal", True)]
        act_h = [_item("oulipoly-products", "standing_handoffs", 0, "+", "handoff", "portal", pd_ok)]
        duties["standing-handoff-duties"] = _duty(
            exp_h, act_h, adverse=["standing handoff drift or unlinked"] if not pd_ok else []
        )

        # 4. Dev handoff return settlement (honestly HOLD while return_status=partial / receiver_status=open).
        dev = content.get("dev_handoff") or {}
        owners = dev.get("owners") or []
        linked_ok = (
            dev.get("linked") is True
            and len(owners) == 2
            and all(o.get("linked") is True for o in owners)
        )
        ret_status = dev.get("return_status")
        rcv_status = dev.get("receiver_status")
        src_dev = f"dev-handoff:{dev.get('carrier', 'unknown')}"
        if not linked_ok:
            duties["dev-handoff-return"] = _duty(
                [_item(src_dev, "linked", 0, "+", "return", "portal", True)],
                [_item(src_dev, "linked", 0, "+", "return", "portal", False)],
                adverse=["dev_handoff lineage broken"],
            )
        elif ret_status == "complete" and rcv_status == "closed":
            duties["dev-handoff-return"] = _duty(
                [_item(src_dev, "settlement", 0, "+", "return", "portal", ["complete", "closed"])],
                [_item(src_dev, "settlement", 0, "+", "return", "portal", [ret_status, rcv_status])],
            )
        else:
            duties["dev-handoff-return"] = _hold_duty(
                src_dev, "settlement", "portal",
                f"dev_handoff return_status={ret_status!r}, receiver_status={rcv_status!r}",
            )

        return duties

    def _family_gate(self, family: str, predicate: str, inc_state: dict) -> dict[str, dict[str, dict]] | None:
        """Gate P1..P4 on active, verified, non-witness products-assertion/1 ingestion."""
        forbidden = inc_state["forbidden_predicates"].get(predicate)
        if forbidden:
            return {
                f"b3-{family}-{dim}": {
                    f"{family.lower()}-basis-guard-{dim.lower()}": _duty(
                        [_item(predicate, "non_witness_basis", 0, "+", "guard", f"{family}-{dim}", True)],
                        [_item(predicate, "non_witness_basis", 0, "+", "guard", f"{family}-{dim}", False)],
                        adverse=list(forbidden),
                    )
                }
                for dim in "BCJVT"
            }
        if not inc_state["assertions_by_predicate"].get(predicate):
            return {
                f"b3-{family}-{dim}": {
                    f"{family.lower()}-ingested-{dim.lower()}": _hold_duty(
                        predicate, f"ingested_{dim.lower()}", f"{family}-{dim}",
                        f"no active non-witness {predicate} assertions ingested in products-incidence/v1",
                    )
                }
                for dim in "BCJVT"
            }
        return None

    def _eval_p4(self, content: dict, inc_state: dict, now: datetime) -> dict[str, dict[str, dict]]:
        gated = self._family_gate("P4", "products.qualifies/1", inc_state)
        if gated is not None:
            return gated
        qual = content.get("qualified") or {}
        chal = content.get("challenged") or {}
        cons = content.get("conservation") or {}
        rec = content.get("reconciliation") or {}
        trial_findings = content.get("trial_findings")
        qual_assertions = inc_state["assertions_by_predicate"].get("products.qualifies/1", [])

        # b3-P4-B: Binding / provenance / edition pins.
        src_b = "products.qualifies/1:registers"
        exp_b = [
            _item(src_b, "qualified_pinned", 0, "+", "binding", "P4-B", True),
            _item(src_b, "challenged_pinned", 1, "+", "binding", "P4-B", True),
            _item(src_b, "register_hashes", 2, "+", "binding", "P4-B", True),
            _item(src_b, "conservation_register", 3, "+", "binding", "P4-B", qual.get("register_sha256")),
            _item(src_b, "reconciliation_held", 4, "+", "binding", "P4-B", True),
        ]
        hashes_ok = all(_is_sha64(x) for x in (
            qual.get("register_sha256"), qual.get("publication_sha256"),
            chal.get("register_sha256"), chal.get("publication_sha256"),
        ))
        rec_ok = (
            rec.get("verdict") == "held"
            and rec.get("reason") == "agreement"
            and rec.get("conflict") is False
            and rec.get("matches_register") is True
            and len(rec.get("pins") or []) == 2
        )
        act_b = [
            _item(src_b, "qualified_pinned", 0, "+", "binding", "P4-B", qual.get("evidence_pinned") is True),
            _item(src_b, "challenged_pinned", 1, "+", "binding", "P4-B", chal.get("evidence_pinned") is True),
            _item(src_b, "register_hashes", 2, "+", "binding", "P4-B", hashes_ok),
            _item(src_b, "conservation_register", 3, "+", "binding", "P4-B", cons.get("register")),
            _item(src_b, "reconciliation_held", 4, "+", "binding", "P4-B", rec_ok),
        ]
        p4_b = {
            "register-provenance-pins": _duty(
                exp_b, act_b, adverse=["P4-B register binding or reconciliation mismatch"] if exp_b != act_b else []
            )
        }

        # b3-P4-C: Coverage & exact claim conservation multiset.
        ids = cons.get("ids") or []
        unique_ok = bool(ids) and len(ids) == len(set(ids))
        src_c = "products.qualifies/1:conservation"
        exp_c = [
            _item(src_c, "preserved", 0, "+", "coverage", "P4-C", True),
            _item(src_c, "unique_ids", 1, "+", "coverage", "P4-C", True),
            _item(src_c, "qualified_count", 2, "+", "coverage", "P4-C", len(ids)),
            _item(src_c, "challenged_count", 3, "+", "coverage", "P4-C", len(ids)),
        ]
        act_c = [
            _item(src_c, "preserved", 0, "+", "coverage", "P4-C", cons.get("preserved") is True),
            _item(src_c, "unique_ids", 1, "+", "coverage", "P4-C", unique_ok),
            _item(src_c, "qualified_count", 2, "+", "coverage", "P4-C", qual.get("claims")),
            _item(src_c, "challenged_count", 3, "+", "coverage", "P4-C", chal.get("claims")),
        ]
        adv_c = ["claim conservation coverage failed"] if exp_c != act_c else []
        for row in qual_assertions:
            unresolved = (row["assertion"].get("typed_parameters") or {}).get("unresolved") or []
            if unresolved:
                adv_c.append(f"unresolved qualifies roles in {row['owner_id']}: {len(unresolved)}")
        p4_c = {"claim-conservation-multiset": _duty(exp_c, act_c, adverse=adv_c)}

        # b3-P4-J: Joint feasibility (comprehension trial + qualified/challenged isolation).
        src_j = "products.qualifies/1:joint"
        separated = (
            qual.get("publication_sha256") != chal.get("publication_sha256")
            and qual.get("register_sha256") != chal.get("register_sha256")
        )
        exp_j = [
            _item(src_j, "trial_findings", 0, "+", "joint", "P4-J", []),
            _item(src_j, "qualified_target", 1, "+", "joint", "P4-J", "qualified-claim-register"),
            _item(src_j, "qualified_findings", 2, "+", "joint", "P4-J", 0),
            _item(src_j, "challenged_target", 3, "+", "joint", "P4-J", "claim-wording-findings"),
            _item(src_j, "challenged_findings_positive", 4, "+", "joint", "P4-J", True),
            _item(src_j, "register_separation", 5, "+", "joint", "P4-J", True),
        ]
        act_j = [
            _item(src_j, "trial_findings", 0, "+", "joint", "P4-J", trial_findings),
            _item(src_j, "qualified_target", 1, "+", "joint", "P4-J", qual.get("target")),
            _item(src_j, "qualified_findings", 2, "+", "joint", "P4-J", qual.get("findings")),
            _item(src_j, "challenged_target", 3, "+", "joint", "P4-J", chal.get("target")),
            _item(src_j, "challenged_findings_positive", 4, "+", "joint", "P4-J", (chal.get("findings") or 0) > 0),
            _item(src_j, "register_separation", 5, "+", "joint", "P4-J", separated),
        ]
        p4_j = {
            "comprehension-and-register-separation": _duty(
                exp_j, act_j, adverse=["joint comprehension or register separation failed"] if exp_j != act_j else []
            )
        }

        # b3-P4-V: Verdict & adverse control (claim isolation + live population studies & UX).
        src_v1 = "products.qualifies/1:adverse-control"
        exp_v1 = [
            _item(src_v1, "qualified_outcome", 0, "+", "verdict", "P4-V", "supports"),
            _item(src_v1, "challenged_outcome", 1, "-", "adverse-control", "P4-V", "contradicts"),
        ]
        act_v1 = [
            _item(src_v1, "qualified_outcome", 0, "+", "verdict", "P4-V", qual.get("outcome")),
            _item(src_v1, "challenged_outcome", 1, "-", "adverse-control", "P4-V", chal.get("outcome")),
        ]
        d_v1 = _duty(
            exp_v1, act_v1,
            adverse=["claim adverse control failed"] if exp_v1 != act_v1 else [],
        )

        studies = content.get("studies") or {}
        ux = (content.get("operational") or {}).get("oulipoly-products-ux") or {}
        src_v2 = "products.qualifies/1:population-studies-and-ux"
        exp_v2 = [
            _item(src_v2, "studies_verdict", 0, "+", "population", "P4-V", "met"),
            _item(src_v2, "ux_verdict", 1, "+", "population", "P4-V", "met"),
        ]
        act_v2 = [
            _item(src_v2, "studies_verdict", 0, "+", "population", "P4-V", studies.get("verdict")),
            _item(src_v2, "ux_verdict", 1, "+", "population", "P4-V", ux.get("verdict")),
        ]
        adv_v2, gaps_v2 = [], []
        if studies.get("verdict") == "not met" or (studies.get("unmet") or 0) > 0:
            adv_v2.append(
                f"studies verdict={studies.get('verdict')} unmet={studies.get('unmet')} red={len(studies.get('red') or [])}"
            )
        elif studies.get("verdict") != "met":
            gaps_v2.append(f"studies verdict={studies.get('verdict')!r}")
        if ux.get("verdict") == "not met" or ux.get("owner_adverse") is True or (ux.get("unmet") or []):
            adv_v2.append(
                f"ux verdict={ux.get('verdict')} unmet={len(ux.get('unmet') or [])} adverse={ux.get('owner_adverse')}"
            )
        elif ux.get("verdict") != "met":
            gaps_v2.append(f"ux verdict={ux.get('verdict')!r}")

        if adv_v2:
            d_v2 = _duty(exp_v2, act_v2, adverse=adv_v2, gaps=gaps_v2)
        elif gaps_v2:
            d_v2 = _hold_duty(src_v2, "population", "P4-V", "; ".join(gaps_v2))
        else:
            d_v2 = _duty(exp_v2, act_v2)

        p4_v = {
            "claim-register-adverse-control": d_v1,
            "population-studies-and-ux": d_v2,
        }

        # b3-P4-T: Temporal & currency boundary for products.qualifies/1 assertions.
        src_t = "products.qualifies/1:interval"
        if not qual_assertions or inc_state["currency_gaps"]:
            reason = (
                "; ".join(inc_state["currency_gaps"])
                if inc_state["currency_gaps"]
                else "no live products.qualifies/1 assertions in incidence inventory"
            )
            p4_t = {"qualifies-assertion-interval": _hold_duty(src_t, "interval", "P4-T", reason)}
        else:
            exp_t, act_t, adv_t, gaps_t = [], [], [], []
            for idx, row in enumerate(qual_assertions):
                a = row["assertion"]
                a_src = f"{NAMESPACE}:{row['owner_id']}@{row['owner_version']}"
                retract = (a.get("supersession_or_retraction") or {}).get("action") == "retracts"
                interval = a.get("effective_interval") or {}
                start_raw = interval.get("from")
                until_raw = interval.get("until")
                interval_ok = False
                try:
                    start = datetime.fromisoformat(start_raw)
                    end = datetime.fromisoformat(until_raw) if until_raw is not None else None
                    if start.tzinfo is not None and start <= now and (end is None or now < end):
                        interval_ok = True
                    elif start > now:
                        gaps_t.append(f"{row['owner_id']} effective_interval starts in future")
                    else:
                        adv_t.append(f"{row['owner_id']} effective_interval expired or naive")
                except (TypeError, ValueError):
                    adv_t.append(f"{row['owner_id']} malformed effective_interval")
                if retract:
                    adv_t.append(f"{row['owner_id']} assertion retracted")
                if row["stale"]:
                    gaps_t.append(f"{row['owner_id']} basis pins stale")
                exp_t.append(_item(a_src, "effective_active", idx, "+", "temporal", "P4-T", [True, False]))
                act_t.append(_item(a_src, "effective_active", idx, "+", "temporal", "P4-T", [interval_ok, retract]))
            if adv_t:
                p4_t = {"qualifies-assertion-interval": _duty(exp_t, act_t, adverse=adv_t, gaps=gaps_t)}
            elif gaps_t:
                p4_t = {"qualifies-assertion-interval": _hold_duty(src_t, "interval", "P4-T", "; ".join(gaps_t))}
            else:
                p4_t = {"qualifies-assertion-interval": _duty(exp_t, act_t)}

        return {
            "b3-P4-B": p4_b,
            "b3-P4-C": p4_c,
            "b3-P4-J": p4_j,
            "b3-P4-V": p4_v,
            "b3-P4-T": p4_t,
        }

    def _eval_assertion_intervals(
        self,
        predicate: str,
        family: str,
        assertions: list[dict],
        inc_state: dict,
        now: datetime,
    ) -> dict[str, dict]:
        """Evaluate temporal effective_interval, retraction, and basis currency for a family."""
        duty_name = f"{predicate.split('.')[1].split('/')[0]}-assertion-interval"
        src_t = f"{predicate}:interval"
        if not assertions or inc_state["currency_gaps"]:
            reason = (
                "; ".join(inc_state["currency_gaps"])
                if inc_state["currency_gaps"]
                else f"no live {predicate} assertions in incidence inventory"
            )
            return {duty_name: _hold_duty(src_t, "interval", f"{family}-T", reason)}
        exp_t, act_t, adv_t, gaps_t = [], [], [], []
        for idx, row in enumerate(assertions):
            a = row["assertion"]
            a_src = f"{NAMESPACE}:{row['owner_id']}@{row['owner_version']}"
            retract = (a.get("supersession_or_retraction") or {}).get("action") == "retracts"
            interval = a.get("effective_interval") or {}
            start_raw = interval.get("from")
            until_raw = interval.get("until")
            interval_ok = False
            try:
                start = datetime.fromisoformat(start_raw)
                end = datetime.fromisoformat(until_raw) if until_raw is not None else None
                if start.tzinfo is not None and start <= now and (end is None or now < end):
                    interval_ok = True
                elif start.tzinfo is not None and start > now:
                    gaps_t.append(f"{row['owner_id']} effective_interval starts in future")
                else:
                    adv_t.append(f"{row['owner_id']} effective_interval expired or naive")
            except (TypeError, ValueError):
                adv_t.append(f"{row['owner_id']} malformed effective_interval")
            if retract:
                adv_t.append(f"{row['owner_id']} assertion retracted")
            if row["stale"]:
                gaps_t.append(f"{row['owner_id']} basis pins stale")
            exp_t.append(_item(a_src, "effective_active", idx, "+", "temporal", f"{family}-T", [True, False]))
            act_t.append(_item(a_src, "effective_active", idx, "+", "temporal", f"{family}-T", [interval_ok, retract]))
        if adv_t:
            return {duty_name: _duty(exp_t, act_t, adverse=adv_t, gaps=gaps_t)}
        if gaps_t:
            return {duty_name: _hold_duty(src_t, "interval", f"{family}-T", "; ".join(gaps_t))}
        return {duty_name: _duty(exp_t, act_t)}

    @staticmethod
    def _required_roles(predicate: str) -> set[str]:
        return {
            token
            for part in FAMILIES[predicate]
            for token in part.split()
            if not token.endswith("*")
        }

    def _eval_p1(self, content: dict, inc_state: dict, now: datetime) -> dict[str, dict[str, dict]]:
        gated = self._family_gate("P1", "products.promises/1", inc_state)
        if gated is not None:
            return gated
        w392 = (content.get("tertiary") or {}).get("Wave-392A") or {}
        r392 = (content.get("research") or {}).get("Wave-392A") or {}
        p1_assertions = inc_state["assertions_by_predicate"].get("products.promises/1", [])
        req_roles = self._required_roles("products.promises/1")

        # b3-P1-B: Real 12-ary P_Promise_Obligation & Wave-392A agency-remit conservation
        # evaluated strictly against live products.promises/1 assertion records (never synthetic dicts).
        pinned = bool(r392.get("study") and r392.get("challenge") and r392.get("limits"))
        exp_b, act_b, adv_b = [], [], []
        basis_src = str(r392.get("challenge") or r392.get("study") or "products.promises/1:Wave-392A")
        exp_b.append(_item(basis_src, "challenge_pinned", 0, "+", "basis", "P1-B", True))
        act_b.append(_item(basis_src, "challenge_pinned", 0, "+", "basis", "P1-B", pinned))
        if not pinned:
            adv_b.append("Wave-392A research study/challenge/limits basis unpinned")

        po_graphs_checked = 0
        promises_checked = 0
        for row in p1_assertions:
            a = row["assertion"]
            po_graph = (a.get("extensions") or {}).get("promise_obligation_graph")
            if po_graph is None:
                continue
            po_graphs_checked += 1
            a_src = f"{NAMESPACE}:records/{row['owner_id']}@{row['owner_version']}"
            bound_roles = {s.get("role") for s in (a.get("ordered_slots") or ()) if isinstance(s, dict)}
            missing_roles = sorted(req_roles - bound_roles)
            unresolved = (a.get("typed_parameters") or {}).get("unresolved") or []
            roles_ok = not missing_roles and not unresolved
            if missing_roles:
                adv_b.append(f"P_Promise_Obligation 12-ary role gap in {row['owner_id']}: {', '.join(missing_roles)}")
            if unresolved:
                adv_b.append(f"P_Promise_Obligation unresolved roles in {row['owner_id']}: {len(unresolved)}")

            schema_ok = True
            try:
                validate_products_payload("products-promise-obligation-graph", po_graph)
            except Exception as exc:
                schema_ok = False
                adv_b.append(f"invalid P_Promise_Obligation schema in {row['owner_id']}: {exc}")

            exp_b.append(_item(a_src, "p_promise_obligation_12ary", po_graphs_checked, "+", "conservation", "P1-B", [True, True]))
            act_b.append(_item(a_src, "p_promise_obligation_12ary", po_graphs_checked, "+", "conservation", "P1-B", [roles_ok, schema_ok]))
            if not schema_ok:
                continue

            promises = po_graph.get("promises") or ()
            obligations = po_graph.get("surface_obligations") or ()
            promise_ids = {p.get("promise_id") for p in promises if isinstance(p, dict)}
            bound_ids = {o.get("promise_id") for o in obligations if isinstance(o, dict)}
            for obl in obligations:
                pid = obl.get("promise_id")
                if pid not in promise_ids:
                    adv_b.append(
                        f"dangling surface_obligation {obl.get('obligation_id')} -> {pid!r} in {row['owner_id']}"
                    )
            for item in promises:
                promises_checked += 1
                pid = str(item.get("promise_id") or f"promise-{promises_checked}")
                remit = item.get("agency_remit") or {}
                remit_ok = valid_agency_remit(remit)
                bound_ok = pid in bound_ids
                if not remit_ok:
                    adv_b.append(
                        f"Wave-392A agency_remit violated in {row['owner_id']}:{pid} ({remit})"
                    )
                if not bound_ok:
                    adv_b.append(
                        f"P_Promise_Obligation promise unbound in surface_obligations: {row['owner_id']}:{pid}"
                    )
                exp_b.append(_item(a_src, f"agency_remit:{pid}", promises_checked, "+", "remit", "P1-B", [True, True]))
                act_b.append(_item(a_src, f"agency_remit:{pid}", promises_checked, "+", "remit", "P1-B", [remit_ok, bound_ok]))

        if adv_b:
            p1_b = {"p-promise-obligation-agency-remit": _duty(exp_b, act_b, adverse=adv_b)}
        elif po_graphs_checked == 0 or promises_checked == 0:
            p1_b = {
                "p-promise-obligation-agency-remit": _hold_duty(
                    "products.promises/1", "agency_remit", "P1-B",
                    "no real P_Promise_Obligation records bound in products.promises/1 assertions (unmeasured)",
                )
            }
        else:
            p1_b = {"p-promise-obligation-agency-remit": _duty(exp_b, act_b)}

        # b3-P1-C: Promise role & standing handoff coverage over live products.promises/1 assertions.
        exp_c, act_c, adv_c = [], [], []
        for idx, row in enumerate(p1_assertions):
            a = row["assertion"]
            a_src = f"{NAMESPACE}:{row['owner_id']}@{row['owner_version']}"
            unresolved = (a.get("typed_parameters") or {}).get("unresolved") or []
            bound_roles = {s.get("role") for s in (a.get("ordered_slots") or ()) if isinstance(s, dict)}
            missing_roles = sorted(req_roles - bound_roles)
            if unresolved:
                adv_c.append(f"unresolved promise roles in {row['owner_id']}: {len(unresolved)}")
            if missing_roles:
                adv_c.append(f"missing required promise roles in {row['owner_id']}: {', '.join(missing_roles)}")
            exp_c.append(_item(a_src, "roles_complete", idx, "+", "coverage", "P1-C", [0, []]))
            act_c.append(_item(a_src, "roles_complete", idx, "+", "coverage", "P1-C", [len(unresolved), missing_roles]))
        op_pd = (content.get("operational") or {}).get("oulipoly-products") or {}
        if op_pd:
            handoff_ok = op_pd.get("linked") is True and op_pd.get("drift") == []
            exp_c.append(_item("oulipoly-products", "standing_handoffs", len(p1_assertions), "+", "coverage", "P1-C", True))
            act_c.append(_item("oulipoly-products", "standing_handoffs", len(p1_assertions), "+", "coverage", "P1-C", handoff_ok))
            if not handoff_ok:
                adv_c.append("oulipoly-products standing handoff drift or unlinked")
        p1_c = {"promises-capability-coverage": _duty(exp_c, act_c, adverse=adv_c)}

        # b3-P1-J: Joint feasibility over embedded promise-obligation and surface-fiber graphs.
        exp_j, act_j, adv_j = [], [], []
        checked_graphs = 0
        for row in p1_assertions:
            ext = row["assertion"].get("extensions") or {}
            a_src = f"{NAMESPACE}:{row['owner_id']}@{row['owner_version']}"
            po_graph = ext.get("promise_obligation_graph")
            if po_graph is not None:
                checked_graphs += 1
                po_ok = True
                try:
                    validate_products_payload("products-promise-obligation-graph", po_graph)
                    for item in po_graph.get("promises") or ():
                        if not valid_agency_remit(item.get("agency_remit") or {}):
                            po_ok = False
                            adv_j.append(f"invalid agency_remit in {row['owner_id']}:{item.get('promise_id')}")
                except Exception as exc:
                    po_ok = False
                    adv_j.append(f"invalid promise_obligation_graph in {row['owner_id']}: {exc}")
                exp_j.append(_item(a_src, "promise_obligation_graph", checked_graphs, "+", "joint", "P1-J", True))
                act_j.append(_item(a_src, "promise_obligation_graph", checked_graphs, "+", "joint", "P1-J", po_ok))
            sf_graph = ext.get("surface_fiber_graph")
            if sf_graph is not None:
                checked_graphs += 1
                sf_ok = True
                try:
                    validate_products_payload("products-surface-fiber-graph", sf_graph)
                    if not all(f.get("verdicts_independent") is True for f in sf_graph.get("fibers") or ()):
                        sf_ok = False
                        adv_j.append(f"collapsed Products/Communication verdict in {row['owner_id']}")
                except Exception as exc:
                    sf_ok = False
                    adv_j.append(f"invalid surface_fiber_graph in {row['owner_id']}: {exc}")
                exp_j.append(_item(a_src, "surface_fiber_graph", checked_graphs, "+", "joint", "P1-J", True))
                act_j.append(_item(a_src, "surface_fiber_graph", checked_graphs, "+", "joint", "P1-J", sf_ok))
        if checked_graphs == 0:
            p1_j = {
                "promises-joint-assignment": _hold_duty(
                    "products.promises/1", "joint", "P1-J",
                    "no schema-validated promise-obligation or surface-fiber graphs attached to products.promises/1 assertions",
                )
            }
        else:
            p1_j = {"promises-joint-assignment": _duty(exp_j, act_j, adverse=adv_j)}

        # b3-P1-V: Honest verdict (unmet obligations -> FAIL; unmeasured human comprehension or open obligations -> HOLD).
        comp = w392.get("reader_comprehension")
        unmet_obls, open_obls = [], []
        for row in p1_assertions:
            po_graph = (row["assertion"].get("extensions") or {}).get("promise_obligation_graph") or {}
            for obl in po_graph.get("surface_obligations") or ():
                st = obl.get("standing")
                if st == "unmet":
                    unmet_obls.append(f"{row['owner_id']}:{obl.get('obligation_id')}")
                elif st in ("open", "hold"):
                    open_obls.append(f"{row['owner_id']}:{obl.get('obligation_id')}")
        if unmet_obls:
            p1_v = {
                "wave-392a-reader-comprehension": _duty(
                    [_item("products.promises/1:obligations", "standing", 0, "+", "verdict", "P1-V", [])],
                    [_item("products.promises/1:obligations", "standing", 0, "+", "verdict", "P1-V", unmet_obls)],
                    adverse=[f"unmet surface obligations: {', '.join(unmet_obls)}"],
                )
            }
        elif comp != "measured" or open_obls:
            reasons = []
            if comp != "measured":
                reasons.append(f"reader_comprehension={comp!r} (human comprehension evidence absent)")
            if open_obls:
                reasons.append(f"open surface obligations: {', '.join(open_obls)}")
            p1_v = {
                "wave-392a-reader-comprehension": _hold_duty(
                    "products.promises/1:Wave-392A", "reader_comprehension", "P1-V",
                    "; ".join(reasons),
                )
            }
        else:
            p1_v = {
                "wave-392a-reader-comprehension": _duty(
                    [_item("products.promises/1:Wave-392A", "reader_comprehension", 0, "+", "verdict", "P1-V", "measured")],
                    [_item("products.promises/1:Wave-392A", "reader_comprehension", 0, "+", "verdict", "P1-V", comp)],
                )
            }

        # b3-P1-T: Temporal & currency boundary for products.promises/1 assertions.
        p1_t = self._eval_assertion_intervals("products.promises/1", "P1", p1_assertions, inc_state, now)

        return {
            "b3-P1-B": p1_b,
            "b3-P1-C": p1_c,
            "b3-P1-J": p1_j,
            "b3-P1-V": p1_v,
            "b3-P1-T": p1_t,
        }

    def _eval_p2(self, content: dict, inc_state: dict, now: datetime) -> dict[str, dict[str, dict]]:
        gated = self._family_gate("P2", "products.travels/1", inc_state)
        if gated is not None:
            return gated
        p2_assertions = inc_state["assertions_by_predicate"].get("products.travels/1", [])
        req_roles = self._required_roles("products.travels/1")

        # b3-P2-B: Binding & provenance of live products.travels/1 assertions and embedded journey graphs.
        exp_b, act_b, adv_b = [], [], []
        for idx, row in enumerate(p2_assertions):
            a = row["assertion"]
            a_src = f"{NAMESPACE}:{row['owner_id']}@{row['owner_version']}"
            bound_roles = {s.get("role") for s in (a.get("ordered_slots") or ()) if isinstance(s, dict)}
            missing_roles = sorted(req_roles - bound_roles)
            has_prov = bool(a.get("provenance_occurrences"))
            jg = (a.get("extensions") or {}).get("journey_graph")
            jg_ok = True
            if jg is not None:
                try:
                    validate_products_payload("products-journey-graph", jg)
                    profile_journey_graph(jg)
                except Exception as exc:
                    jg_ok = False
                    adv_b.append(f"invalid journey_graph in {row['owner_id']}: {exc}")
            if missing_roles:
                adv_b.append(f"missing required travel roles in {row['owner_id']}: {', '.join(missing_roles)}")
            if not has_prov:
                adv_b.append(f"missing provenance_occurrences in {row['owner_id']}")
            exp_b.append(_item(a_src, "travel_binding", idx, "+", "binding", "P2-B", [[], True, True]))
            act_b.append(_item(a_src, "travel_binding", idx, "+", "binding", "P2-B", [missing_roles, has_prov, jg_ok]))
        p2_b = {"travels-journey-binding": _duty(exp_b, act_b, adverse=adv_b)}

        # b3-P2-C: Route & products-journey-graph/1 coverage (unresolved roles -> FAIL; zero journey graphs -> HOLD).
        exp_c, act_c, adv_c = [], [], []
        wired_or_embedded = 0
        for idx, row in enumerate(p2_assertions):
            a = row["assertion"]
            a_src = f"{NAMESPACE}:{row['owner_id']}@{row['owner_version']}"
            unresolved = (a.get("typed_parameters") or {}).get("unresolved") or []
            if unresolved:
                adv_c.append(f"unresolved travel roles in {row['owner_id']}: {len(unresolved)}")
            ext = a.get("extensions") or {}
            has_journey = bool(ext.get("journey_graph") or ext.get("wired_journey_records"))
            owner_pair = inc_state["owners"].get((NAMESPACE, row["owner_id"]))
            if not has_journey and owner_pair is not None:
                owner_doc = owner_pair[1]
                for pin in owner_doc.get("basis") or ():
                    if str(pin.get("id", "")).startswith("journey-"):
                        has_journey = True
                        break
            if has_journey:
                wired_or_embedded += 1
            exp_c.append(_item(a_src, "unresolved_slots", idx, "+", "coverage", "P2-C", 0))
            act_c.append(_item(a_src, "unresolved_slots", idx, "+", "coverage", "P2-C", len(unresolved)))
        if adv_c:
            p2_c = {"travels-journey-coverage": _duty(exp_c, act_c, adverse=adv_c)}
        elif wired_or_embedded == 0:
            p2_c = {
                "travels-journey-coverage": _hold_duty(
                    "products.travels/1", "journey_c", "P2-C",
                    "no products-journey-graph/1 records wired or embedded in products.travels/1 assertions",
                )
            }
        else:
            p2_c = {"travels-journey-coverage": _duty(exp_c, act_c)}

        # b3-P2-J: Joint feasibility via Triad-channel journey profiling (C_journey, C_graph, C_fidelity).
        exp_j, act_j, adv_j = [], [], []
        profiled_count = 0
        for row in p2_assertions:
            jg = (row["assertion"].get("extensions") or {}).get("journey_graph")
            if jg is None:
                continue
            profiled_count += 1
            a_src = f"{NAMESPACE}:{row['owner_id']}@{row['owner_version']}"
            triad_ok = set((jg.get("triad_contract") or {}).get("channels") or ()) == set(TRIAD_CHANNELS)
            prof_ok = False
            try:
                prof = profile_journey_graph(jg)
                prof_ok = isinstance(prof, dict) and prof.get("journey_id") == jg.get("journey_id")
            except Exception as exc:
                adv_j.append(f"journey profiler failed on {row['owner_id']}: {exc}")
            if not triad_ok:
                adv_j.append(f"incomplete triad channels on {row['owner_id']}")
            exp_j.append(_item(a_src, "journey_triad_feasible", profiled_count, "+", "joint", "P2-J", [True, True]))
            act_j.append(_item(a_src, "journey_triad_feasible", profiled_count, "+", "joint", "P2-J", [triad_ok, prof_ok]))
        if profiled_count == 0:
            p2_j = {
                "travels-journey-joint": _hold_duty(
                    "products.travels/1", "journey_j", "P2-J",
                    "no profiled products-journey-graph/1 documents attached to products.travels/1 assertions",
                )
            }
        else:
            p2_j = {"travels-journey-joint": _duty(exp_j, act_j, adverse=adv_j)}

        # b3-P2-V: Honest journey verdict against live Wave-276A/297A & UX journey outcomes (zero fake greens).
        w276 = (content.get("tertiary") or {}).get("Wave-276A") or {}
        w297 = (content.get("tertiary") or {}).get("Wave-297A") or {}
        ux = (content.get("operational") or {}).get("oulipoly-products-ux") or {}
        outcomes = w276.get("outcomes") or {}
        not_met = sorted(k for k, v in outcomes.items() if v == "not met")
        unmeasured = sorted(k for k, v in outcomes.items() if v == "not known")
        drift = sorted(w297.get("drift") or [])
        open_rows = sorted(w297.get("open") or [])
        ux_unmet = list(ux.get("unmet") or [])
        src_v = "products.travels/1:live-journeys"
        exp_v = [
            _item(src_v, "wave_276a_not_met", 0, "+", "verdict", "P2-V", []),
            _item(src_v, "wave_297a_drift", 1, "+", "verdict", "P2-V", []),
            _item(src_v, "wave_297a_open", 2, "+", "verdict", "P2-V", []),
            _item(src_v, "ux_unmet", 3, "+", "verdict", "P2-V", []),
        ]
        act_v = [
            _item(src_v, "wave_276a_not_met", 0, "+", "verdict", "P2-V", not_met),
            _item(src_v, "wave_297a_drift", 1, "+", "verdict", "P2-V", drift),
            _item(src_v, "wave_297a_open", 2, "+", "verdict", "P2-V", open_rows),
            _item(src_v, "ux_unmet", 3, "+", "verdict", "P2-V", ux_unmet),
        ]
        adv_v, gaps_v = [], []
        if not_met:
            adv_v.append(f"Wave-276A journey checks not met: {', '.join(not_met)}")
        if drift:
            adv_v.append(f"Wave-297A journey duty drift: {', '.join(drift)}")
        if ux.get("verdict") == "not met" or ux_unmet:
            adv_v.append(f"oulipoly-products-ux journey/surface conditions unmet: {len(ux_unmet)}")
        if unmeasured or not outcomes:
            gaps_v.append(f"unmeasured Wave-276A journey checks: {', '.join(unmeasured) if unmeasured else 'none'}")
        if open_rows:
            gaps_v.append(f"open Wave-297A owner-return rows: {', '.join(open_rows)}")
        if adv_v:
            p2_v = {"travels-journey-verdict": _duty(exp_v, act_v, adverse=adv_v, gaps=gaps_v)}
        elif gaps_v:
            p2_v = {"travels-journey-verdict": _hold_duty(src_v, "journey_v", "P2-V", "; ".join(gaps_v))}
        else:
            p2_v = {"travels-journey-verdict": _duty(exp_v, act_v)}

        # b3-P2-T: Temporal & currency boundary for products.travels/1 assertions.
        p2_t = self._eval_assertion_intervals("products.travels/1", "P2", p2_assertions, inc_state, now)

        return {
            "b3-P2-B": p2_b,
            "b3-P2-C": p2_c,
            "b3-P2-J": p2_j,
            "b3-P2-V": p2_v,
            "b3-P2-T": p2_t,
        }

    def _eval_p3(self, content: dict, inc_state: dict) -> dict[str, dict[str, dict]]:
        gated = self._family_gate("P3", "products.realizes/1", inc_state)
        if gated is not None:
            return gated
        rend = content.get("rendered") or {}
        latvor = (content.get("operational") or {}).get("latvor-product") or {}
        dev = content.get("dev_handoff") or {}
        w276 = (content.get("tertiary") or {}).get("Wave-276A") or {}
        w297 = (content.get("tertiary") or {}).get("Wave-297A") or {}

        # b3-P3-B: Rendered delivery binding + Latvor launch order & Dev handoff binding.
        src_b1 = "products.realizes/1:rendered-delivery"
        rend_bound = (
            rend.get("verified") is True
            and _is_sha40(rend.get("commit"))
            and (rend.get("source") or {}).get("id") in ("media-rendered-readback", "media-rendered-readback-v2")
            and (rend.get("manifest") or {}).get("id") == MANIFEST
            and ((rend.get("emission") or {}).get("version") or 0) > 0
        )
        exp_b1 = [_item(src_b1, "delivery_binding", 0, "+", "binding", "P3-B", True)]
        act_b1 = [_item(src_b1, "delivery_binding", 0, "+", "binding", "P3-B", rend_bound)]

        src_b2 = "products.realizes/1:latvor-launch-binding"
        launch_bound = (
            latvor.get("counts_match") is True
            and latvor.get("unlinked") == []
            and latvor.get("observation_linked") is True
            and latvor.get("postings_match") is True
            and dev.get("linked") is True
        )
        exp_b2 = [_item(src_b2, "launch_binding", 0, "+", "binding", "P3-B", True)]
        act_b2 = [_item(src_b2, "launch_binding", 0, "+", "binding", "P3-B", launch_bound)]
        p3_b = {
            "rendered-delivery-binding": _duty(
                exp_b1, act_b1, adverse=["Media rendered delivery binding failed"] if not rend_bound else []
            ),
            "launch-order-binding": _duty(
                exp_b2, act_b2, adverse=["Latvor launch order or Dev handoff binding failed"] if not launch_bound else []
            ),
        }

        # b3-P3-C: Coverage (rendered frames PASS, Wave-276A unmeasured checks HOLD).
        frames = rend.get("frames") or []
        frames_ok = (
            len(frames) == 2
            and all(f.get("matched") is True and f.get("native") == f.get("retained") for f in frames)
        )
        exp_c1 = [_item("media-rendered-readback", "frame_coverage", 0, "+", "coverage", "P3-C", 2)]
        act_c1 = [_item("media-rendered-readback", "frame_coverage", 0, "+", "coverage", "P3-C",
                        len(frames) if frames_ok else 0)]
        outcomes = w276.get("outcomes") or {}
        unmeasured = sorted(k for k, v in outcomes.items() if v == "not known")
        if unmeasured or not outcomes:
            d_c2 = _hold_duty(
                "products.realizes/1:Wave-276A", "program_coverage", "P3-C",
                f"unmeasured Wave-276A checks: {', '.join(unmeasured) if unmeasured else 'none'}",
            )
        else:
            d_c2 = _duty(
                [_item("products.realizes/1:Wave-276A", "program_coverage", 0, "+", "coverage", "P3-C", len(outcomes))],
                [_item("products.realizes/1:Wave-276A", "program_coverage", 0, "+", "coverage", "P3-C", len(outcomes))],
            )
        p3_c = {
            "rendered-frame-coverage": _duty(
                exp_c1, act_c1, adverse=["rendered frame coverage mismatch"] if not frames_ok else []
            ),
            "wave-276a-program-coverage": d_c2,
        }

        # b3-P3-J: Joint realization (awaits products.realizes/1 production served-variant assertions).
        p3_j = {
            "served-variant-joint": _hold_duty(
                "products.realizes/1", "joint", "P3-J",
                "no products.realizes/1 production deployment assertions materialized",
            )
        }

        # b3-P3-V: Verdict (rendered pixel readback PASS, Wave-276A J1/J2 not met & Wave-297A drift honest FAIL).
        d_v1 = _duty(
            [_item("media-rendered-readback", "pixels", 0, "+", "verdict", "P3-V", True)],
            [_item("media-rendered-readback", "pixels", 0, "+", "verdict", "P3-V", frames_ok and rend.get("verified") is True)],
            adverse=["rendered pixel readback failed"] if not (frames_ok and rend.get("verified") is True) else [],
        )
        not_met = sorted(k for k, v in outcomes.items() if v == "not met")
        drift = sorted(w297.get("drift") or [])
        src_v2 = "products.realizes/1:Wave-276A-297A"
        exp_v2 = [
            _item(src_v2, "wave_276a_not_met", 0, "+", "verdict", "P3-V", []),
            _item(src_v2, "wave_297a_drift", 1, "+", "verdict", "P3-V", []),
        ]
        act_v2 = [
            _item(src_v2, "wave_276a_not_met", 0, "+", "verdict", "P3-V", not_met),
            _item(src_v2, "wave_297a_drift", 1, "+", "verdict", "P3-V", drift),
        ]
        adv_v2 = []
        if not_met:
            adv_v2.append(f"Wave-276A checks not met: {', '.join(not_met)}")
        if drift:
            adv_v2.append(f"Wave-297A duty drift: {', '.join(drift)}")
        if adv_v2:
            d_v2 = _duty(exp_v2, act_v2, adverse=adv_v2)
        elif unmeasured or not outcomes:
            d_v2 = _hold_duty(src_v2, "acceptance", "P3-V", f"Wave-276A unmeasured: {', '.join(unmeasured)}")
        else:
            d_v2 = _duty(exp_v2, act_v2)

        p3_v = {
            "rendered-pixel-readback": d_v1,
            "wave-276a-and-297a-outcomes": d_v2,
        }

        # b3-P3-T: Transfer / open owner returns.
        open_rows = sorted(w297.get("open") or [])
        ret_status = dev.get("return_status")
        if open_rows or ret_status != "complete":
            p3_t = {
                "owner-return-closure": _hold_duty(
                    "products.realizes/1:returns", "closure", "P3-T",
                    f"open Wave-297A duties={open_rows!r}, dev_handoff return_status={ret_status!r}",
                )
            }
        else:
            p3_t = {
                "owner-return-closure": _duty(
                    [_item("products.realizes/1:returns", "closure", 0, "+", "temporal", "P3-T", True)],
                    [_item("products.realizes/1:returns", "closure", 0, "+", "temporal", "P3-T", True)],
                )
            }

        return {
            "b3-P3-B": p3_b,
            "b3-P3-C": p3_c,
            "b3-P3-J": p3_j,
            "b3-P3-V": p3_v,
            "b3-P3-T": p3_t,
        }

    def inputs(self, content: dict, sources: dict, declaration: dict) -> dict:
        """Assemble sealed B3 inputs from Products witness data and live store readback."""
        self.guards = []
        base = content["base"]
        cut_epoch = content["cut_epoch"]
        now = self.now or datetime.now(timezone.utc)
        decl_digest = digest(declaration)
        q = digest([NAMESPACE, base, cut_epoch, decl_digest, RECEIVER_VERSION])

        inc_state = self._inspect_incidence(base)

        actual: dict[str, dict[str, dict]] = {}
        actual[STRUCTURE] = self._eval_structure(content, sources, declaration, base)
        actual["b3-incidence-parity"] = self._eval_incidence_parity(inc_state)
        actual["b3-currency"] = self._eval_currency(content, sources, inc_state, base, cut_epoch)
        actual["b3-portal-return"] = self._eval_portal_return(content)
        actual.update(self._eval_p1(content, inc_state, now))
        actual.update(self._eval_p2(content, inc_state, now))
        actual.update(self._eval_p3(content, inc_state))
        actual.update(self._eval_p4(content, inc_state, now))

        obligations = {signal: list(actual[signal].keys()) for signal in (*DUTIES, STRUCTURE)}
        return {
            "cut": {
                "namespace": NAMESPACE,
                "base": base,
                "epoch": cut_epoch,
                "q": q,
                "receiver": RECEIVER_VERSION,
            },
            "obligations": obligations,
            "actual": actual,
            "indexes": inc_state["indexes"],
            "reviews": [],
            "attempts": [],
            "original_safeguards": True,
        }
