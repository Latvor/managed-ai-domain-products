"""Qualify delivery moment state, status copy, and its receipt binding."""

import re
from collections.abc import Mapping

from products_claim_wording import TIMER
from products_delivery_fields import counts, prints_counts, source_pin, text, window, word

_STATES = (
    "dormant", "converging", "approaching", "almost-landed", "verifying",
    "eligible", "landed", "settled", "slipped", "ineligible", "digest-only",
)
_ENTRIES = ("burst", "none", "static", "pull", "reveal")
_LANDED = ("landed", "settled")
_PREMATURE = re.compile(r"\b(?:landed|shipped|live|almost there|so close)\b|!", re.I)
_FINAL_CHECK = re.compile(r"^final check running:\s*\S", re.I)
_VALID_STATUSES = ("pending", "running", "passed", "failed")


def moment_shape(moment: object) -> bool:
    return (
        isinstance(moment, Mapping) and word(moment.get("origin"), ("delivery", "cru"))
        and word(moment.get("state"), _STATES) and word(moment.get("entry"), _ENTRIES)
        and text(moment.get("status_copy"))
    )


def _counted(verification: Mapping, copy: str) -> bool:
    passed, total = verification.get("passed"), verification.get("total")
    return counts(passed, total) and prints_counts(copy, passed, total)


def moment_findings(
    moment: Mapping, event: dict | None, verified: bool, pending_matches: bool,
) -> tuple[str, ...]:
    state, entry, copy = (moment[k] for k in ("state", "entry", "status_copy"))
    raw = moment.get("verification")
    verification = raw if isinstance(raw, Mapping) else {}
    landed = state in _LANDED
    codes = []
    if moment["origin"] == "cru" and entry == "burst":
        codes.append("moment-capability-bursts")
    if not landed and (_PREMATURE.search(copy) or TIMER.search(copy)):
        codes.append("moment-copy-premature")
    if landed and not (verified and _counted(verification, copy)):
        codes.append("moment-landed-unverified")
    if state == "verifying":
        counted = _counted(verification, copy)
        named = not ({"passed", "total"} & verification.keys()) and _FINAL_CHECK.match(copy)
        if not (counted or named):
            codes.append("moment-verify-uncountable")
    if not landed and raw is not None and not (
        _pending_shape(verification, event, state) and pending_matches
    ):
        codes.append("moment-verification-malformed")
    if entry == "burst" and not (landed or moment["origin"] == "cru"):
        codes.append("moment-malformed")
    return tuple(codes)


def _pending_shape(verification: Mapping, event: dict | None, state: str) -> bool:
    # Count copy alone can describe a running final check before a receipt has been issued.
    if not word(verification.get("status"), _VALID_STATUSES):
        return False
    # The moment ladder moves a failed verification to slipped.
    if verification["status"] == "failed" and state != "slipped":
        return False
    # Declared sub-check counts stay countable before a receipt binds them; verifying reports them itself.
    if state != "verifying" and {"passed", "total"} & verification.keys() and not counts(
        verification.get("passed"), verification.get("total"),
    ):
        return False
    if "source" in verification and source_pin(verification["source"]) is None:
        return False
    if "window" not in verification:
        return verification["status"] != "passed"
    timed = window(verification["window"])
    return timed is not None and (event is None or timed == window(event["window"]))
