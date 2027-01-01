"""Products intake port: observe a pinned register or a scoped list of native records.

``source_cut`` is a ``products-claim-register-cut/1`` object naming the cut and
the register's pin (namespace, key, version, sha256). The platform injects
``ports.read_record(namespace, key, version) -> bytes | None``; this port only
reads through that handle. A register that cannot be read yields an incomplete
observation; bytes that differ from the pin, or a register in another format
edition, are refused. For native records the host first binds a NativeCut and a
verified read_record handle for exactly that request. Coverage is host evidence
and cannot be asserted by a field on the incoming mapping.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import re
from typing import Any

from managed_ai_domain_sdk.contracts import ObservationEnvelope, ObservationPin
from managed_ai_domain_sdk.types import (
    DomainSdkError, canonical_json_bytes, sha256_bytes, strict_json_loads,
)

from products_claim_gate import REGISTER_FORMAT

from . import constituents
from ._common import (
    CUT_FORMAT,
    DOMAIN,
    OBSERVED_FORMAT,
    BindingRefusal,
    digest,
    expect,
    pin_from,
    require,
)

CONTRACT = "observation-envelope/1"


NATIVE_CUT = "products-native-cut/1"


@dataclass(frozen=True)
class NativeObservation(ObservationEnvelope):
    """In-process evidence. The SDK wire envelope commits to the bytes but omits them."""

    payload: bytes = b""

    def unpack(self):
        require(sha256_bytes(self.payload) == self.payload_digest, "native payload changed")
        return strict_json_loads(self.payload, label="native observation")


@dataclass(frozen=True)
class NativeCut:
    """Validated in-process request with the host's scope attestation."""

    cut: int
    scope: str
    editions: tuple[tuple[ObservationPin, int, str], ...]
    covered: bool = False

    @property
    def pins(self):
        return tuple(pin for pin, _, _ in self.editions)


def native_request(source):
    """Freeze all pins before any host callback. A raw request cannot attest coverage."""
    expect(source, "format", NATIVE_CUT, "native source cut")
    require(set(source) == {"format", "cut", "scope", "records"}, "invalid native cut")
    cut, scope, records = source["cut"], source["scope"], source["records"]
    require(type(cut) is int and cut > 0, "invalid native cut sequence")
    require(isinstance(scope, str) and scope.strip(), "a native read needs a scope")
    require(isinstance(records, list), "native pins must form a list")
    editions, seen = [], set()
    for spec in records:
        require(isinstance(spec, dict) and set(spec) == {
            "namespace", "id", "kv_version", "raw_sha256", "revision", "sha256"
        }, "native edition requires exact pin fields")
        ident = spec["id"]
        require(isinstance(ident, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,120}", ident),
                "invalid native id")
        pin = pin_from(dict(namespace=spec["namespace"], key="records/" + ident,
                            version=spec["kv_version"], sha256=spec["raw_sha256"]), "native")
        require(0 < pin.version <= cut and type(spec["revision"]) is int
                and spec["revision"] > 0 and isinstance(spec["sha256"], str)
                and re.fullmatch("[0-9a-f]{64}", spec["sha256"]), "bad native edition")
        require(pin.ref not in seen, "duplicate native edition")
        seen.add(pin.ref)
        editions.append((pin, spec["revision"], spec["sha256"]))
    return NativeCut(cut, scope, tuple(editions))


def _observe_native(request, read):
    rows = []
    for pin, revision, seal in request.editions:
        spec = dict(namespace=pin.namespace, id=pin.key.removeprefix("records/"),
                    kv_version=pin.version, raw_sha256=pin.sha256, revision=revision, sha256=seal)
        row = {"pin": spec}
        rows.append(row)
        try:
            raw = read(pin.namespace, pin.key, pin.version)
        except PermissionError:
            row["unavailable"] = "denied"
            continue
        except FileNotFoundError:
            row["unavailable"] = "missing-target"
            continue
        except OSError:
            row["unavailable"] = "read-failed"
            continue
        if raw is None:
            row["unavailable"] = "missing-edition"
            continue
        require(isinstance(raw, bytes) and sha256_bytes(raw) == pin.sha256,
                "native bytes differ from pin")
        record = strict_json_loads(raw, label="native record")
        require(isinstance(record, dict), "malformed native record")
        require(record.get("id") == spec["id"] and type(record.get("revision")) is int
                and record["revision"] == spec["revision"] and record.get("sha256") == spec["sha256"],
                "native identity differs from pin")
        require(isinstance(record.get("kind"), str) and record["kind"].strip()
                and isinstance(record.get("content"), dict)
                and isinstance(record.get("relations"), list)
                and isinstance(record.get("basis"), list), "malformed native evidence")
        if record.get("active") is not True:
            row["unavailable"] = "inactive"
            continue
        row["record"] = record

    cut, scope, covered = request.cut, request.scope, request.covered is True
    complete = bool(rows) and covered and all("record" in row for row in rows)
    payload = canonical_json_bytes(dict(format=NATIVE_CUT, cut=cut, scope=scope,
                                        covered=covered, rows=rows))
    return NativeObservation(
        domain_id=DOMAIN, source_cut=f"{NATIVE_CUT}/{cut}/{scope}", pins=request.pins,
        payload_digest=sha256_bytes(payload), payload=payload, complete=complete,
        incomplete_reason="" if complete else "native scope or evidence incomplete",
    ).validate()


def _claim_rows(register: Mapping[str, Any]) -> list[dict[str, str]]:
    claims = register.get("claims")
    require(isinstance(claims, list) and claims, "register lists no claims")
    rows = []
    for claim in claims:
        require(isinstance(claim, Mapping), "register claims must be objects")
        rows.append({"claim_id": str(claim.get("claim_id")), "kind": str(claim.get("kind"))})
    return rows


def observe(source_cut: Mapping[str, Any] | NativeCut, ports: Any) -> ObservationEnvelope:
    if constituents.selected(ports):
        return constituents.observe(source_cut, ports)
    return _native_observe(source_cut, ports)


def _native_observe(source_cut: Mapping[str, Any] | NativeCut, ports: Any) -> ObservationEnvelope:
    """Return an observation for the requested format, without a verdict."""
    if isinstance(source_cut, NativeCut):
        read = getattr(ports, "read_record", None)
        require(callable(read), "intake requires an injected read_record handle")
        return _observe_native(source_cut, read)
    expect(source_cut, "format", CUT_FORMAT, "source cut")
    cut = source_cut.get("cut")
    require(isinstance(cut, str) and cut.strip(), "source cut must name its cut")
    pin = pin_from(source_cut.get("register"), "register pin")

    read = getattr(ports, "read_record", None)
    require(callable(read), "intake requires an injected read_record handle")
    raw = read(pin.namespace, pin.key, pin.version)
    if raw is None:
        payload = {"format": OBSERVED_FORMAT, "register": pin.to_dict(), "claims": None}
        return ObservationEnvelope(
            domain_id=DOMAIN,
            source_cut=cut,
            pins=(pin,),
            payload_digest=digest(payload),
            complete=False,
            incomplete_reason="the pinned register is not readable at this cut",
        ).validate()

    require(isinstance(raw, bytes), "read_record must return bytes")
    require(sha256_bytes(raw) == pin.sha256, "register bytes differ from their pin")
    try:
        register = strict_json_loads(raw, label="register")
    except DomainSdkError as exc:
        raise BindingRefusal(str(exc)) from exc
    expect(register, "format", REGISTER_FORMAT, "register")
    payload = {
        "format": OBSERVED_FORMAT,
        "register": pin.to_dict(),
        "register_id": register.get("register_id"),
        "version": register.get("version"),
        "claims": _claim_rows(register),
    }
    return ObservationEnvelope(
        domain_id=DOMAIN,
        source_cut=cut,
        pins=(pin,),
        payload_digest=digest(payload),
    ).validate()
