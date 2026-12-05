"""Products intake port: observe one pinned conversion register at a source cut.

``source_cut`` is a ``products-claim-register-cut/1`` object naming the cut and
the register's pin (namespace, key, version, sha256). The platform injects
``ports.read_record(namespace, key, version) -> bytes | None``; this port only
reads through that handle. A register that cannot be read yields an incomplete
observation; bytes that differ from the pin, or a register in another format
edition, are refused.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from managed_ai_domain_sdk.contracts import ObservationEnvelope
from managed_ai_domain_sdk.types import DomainSdkError, sha256_bytes, strict_json_loads

from products_claim_gate import REGISTER_FORMAT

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


def _claim_rows(register: Mapping[str, Any]) -> list[dict[str, str]]:
    claims = register.get("claims")
    require(isinstance(claims, list) and claims, "register lists no claims")
    rows = []
    for claim in claims:
        require(isinstance(claim, Mapping), "register claims must be objects")
        rows.append({"claim_id": str(claim.get("claim_id")), "kind": str(claim.get("kind"))})
    return rows


def observe(source_cut: Mapping[str, Any], ports: Any) -> ObservationEnvelope:
    """Return the ObservationEnvelope for one pinned conversion register."""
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
