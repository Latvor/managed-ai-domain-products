"""Participant session harness for the five-second hero copy trial.

Implements the six-step session flow (`screen`, `allocate`, `ready`, `expose`, `probe`, `reveal`):
- Screens viewport dimensions (`innerWidth x innerHeight >= block viewport`) and consent BEFORE
  consuming an allocation index `k` in `products_copy_trial.assign` (`F1-prealloc`).
- Measures exact exposure (`hide_raf_ms - first_raf_ms`) in `[4950, 5050]` ms and visibility
  state (`F2-exposure`).
- Prevents stimulus redisplay on Back, reload or keyboard input during probes; reload after
  exposure marks the row invalid with `exclusion_reason='reload'` (`F3-no-redisplay`).
- Scrubs email- and phone-shaped substrings to `[removed]` before storage (`F4-scrub`).
- Computes per-arm exclusion balance and raises `differential-exclusion` when any two arms
  differ by more than 5 percentage points (`F5-exclusion-balance`).
- Validates every stored row through `products_copy_trial.validate_response` (`F6-schema`).

Nothing here fetches, opens a store, writes files or starts a process.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
import re
from typing import Any
import uuid

import products_copy_trial as ct

__all__ = (
    "BLOCK_VIEWPORTS",
    "DIFFERENTIAL_EXCLUSION_FLAG",
    "EXPOSURE_MAX_MS",
    "EXPOSURE_MIN_MS",
    "EXCLUSION_GAP_LIMIT",
    "EXCLUSION_REASONS",
    "REDACTED_TOKEN",
    "STEPS",
    "SessionHarness",
    "TrialSession",
    "exclusion_report",
    "grading_rows",
    "parse_viewport",
    "scrub_pii",
)

BLOCK_VIEWPORTS: Mapping[str, tuple[int, int]] = {
    "390x844": (390, 844),
    "1365x768": (1365, 768),
}
STEPS: tuple[str, ...] = ("screen", "allocate", "ready", "expose", "probe", "reveal", "complete")
EXPOSURE_MIN_MS = 4950.0
EXPOSURE_MAX_MS = 5050.0
EXCLUSION_GAP_LIMIT = 0.05
DIFFERENTIAL_EXCLUSION_FLAG = "differential-exclusion"
REDACTED_TOKEN = "[removed]"
EXCLUSION_REASONS: frozenset[str] = frozenset({
    "exposure",
    "hidden-tab",
    "reload",
    "fixture-digest",
})

_EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?![A-Za-z0-9._%+-])"
)
# Matches international/local phone shapes (+1 555 0100, (555) 123-4567, 555-0100, +44 20 7946 0958)
# while avoiding plain short counts like "5 seconds" or "40 items".
_PHONE_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:\+\d{1,3}[\s.-]?(?:\(\d{2,4}\)[\s.-]?)?\d{2,4}(?:[\s.-]?\d{2,4}){1,3}"
    r"|\(\d{3}\)[\s.-]?\d{3}[\s.-]?\d{4}"
    r"|\d{3}[\s.-]\d{3}[\s.-]\d{4}"
    r"|\d{3}-\d{4})(?![A-Za-z0-9])"
)


def parse_viewport(viewport: str) -> tuple[int, int]:
    if viewport in BLOCK_VIEWPORTS:
        return BLOCK_VIEWPORTS[viewport]
    parts = viewport.lower().split("x")
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        raise ValueError(f"unsupported viewport format: {viewport!r}")
    w, h = int(parts[0]), int(parts[1])
    if w <= 0 or h <= 0:
        raise ValueError(f"viewport dimensions must be positive: {viewport!r}")
    return w, h


def scrub_pii(text: str) -> str:
    """Replace email- and phone-shaped substrings with `[removed]` before storage (F4-scrub)."""
    if not isinstance(text, str):
        raise ValueError("answer text must be a string")
    cleaned = _EMAIL_RE.sub(REDACTED_TOKEN, text)
    cleaned = _PHONE_RE.sub(REDACTED_TOKEN, cleaned)
    return cleaned


@dataclass
class TrialSession:
    """In-memory state machine for a single participant session."""

    participant: str
    viewport: str
    prior_use: str
    expected_fixture_digest: str
    arm: str | None = None
    allocation_index: int | None = None
    step: str = "screen"
    fixture_decoded: bool = False
    exposed: bool = False
    stimulus_painted: bool = False
    fixture_digest: str | None = None
    exposure_ms: float | None = None
    visibility_ok: bool | None = None
    dpr: float = 1.0
    answers: list[str] | None = None
    post_reveal_answers: list[str] | None = None
    valid: bool = True
    exclusion_reason: str | None = None
    _stored: dict[str, Any] | None = field(default=None, repr=False)

    def can_paint_stimulus(self) -> bool:
        """Stimulus may only paint once, after fixture decode in `ready` and before any exposure."""
        return self.step == "ready" and self.fixture_decoded and not self.exposed

    def mark_fixture_decoded(self, fixture_digest: str) -> None:
        if self.step != "ready":
            raise ValueError(f"fixture can only be decoded in 'ready' step, not {self.step!r}")
        self.fixture_digest = fixture_digest
        self.fixture_decoded = True

    def start_exposure(self, first_raf_ms: float, hide_raf_ms: float, *, visibility_ok: bool, dpr: float = 1.0) -> None:
        """Record the one-shot 1:1 exposure frame and transition directly into `probe`."""
        if not self.can_paint_stimulus():
            raise ValueError("stimulus cannot be painted or repainted in the current session state")
        if hide_raf_ms < first_raf_ms:
            raise ValueError("hide_raf_ms must be >= first_raf_ms")

        self.step = "expose"
        self.stimulus_painted = True
        self.exposed = True
        self.exposure_ms = float(hide_raf_ms - first_raf_ms)
        self.visibility_ok = bool(visibility_ok)
        self.dpr = float(dpr)

        # Hide frame completes: stimulus is unpainted and never painted again
        self.stimulus_painted = False
        self.step = "probe"

        if self.fixture_digest != self.expected_fixture_digest:
            self._exclude("fixture-digest")
        elif not self.visibility_ok:
            self._exclude("hidden-tab")
        elif not (EXPOSURE_MIN_MS <= self.exposure_ms <= EXPOSURE_MAX_MS):
            self._exclude("exposure")

    def handle_navigation(self, event: str) -> dict[str, Any]:
        """Handle Back, reload or keydown events during probes/reveal without repainting stimulus."""
        if event not in {"back", "reload", "keydown"}:
            raise ValueError(f"unsupported navigation event: {event!r}")
        self.stimulus_painted = False
        if event == "reload" and self.exposed:
            self._exclude("reload")
        return {
            "event": event,
            "step": self.step,
            "stimulus_painted": self.stimulus_painted,
            "valid": self.valid,
            "exclusion_reason": self.exclusion_reason,
        }

    def submit_probes(self, answers: Sequence[str]) -> list[str]:
        """Scrub and store the four primary probe answers, then advance to `reveal`."""
        if self.step != "probe":
            raise ValueError(f"probes can only be submitted in 'probe' step, not {self.step!r}")
        if len(answers) != 4:
            raise ValueError("exactly 4 probe answers are required")
        self.answers = [scrub_pii(a) for a in answers]
        self.stimulus_painted = False
        self.step = "reveal"
        return list(self.answers)

    def submit_reveal(self, post_reveal_answers: Sequence[str] | None = None) -> list[str] | None:
        """Scrub and store secondary post-reveal answers and complete the session."""
        if self.step != "reveal":
            raise ValueError(f"reveal can only be submitted in 'reveal' step, not {self.step!r}")
        if post_reveal_answers is not None:
            if len(post_reveal_answers) != 4:
                raise ValueError("exactly 4 post-reveal answers are required when supplied")
            self.post_reveal_answers = [scrub_pii(a) for a in post_reveal_answers]
        self.stimulus_painted = False
        self.step = "complete"
        return list(self.post_reveal_answers) if self.post_reveal_answers is not None else None

    def to_stored_row(self, *, viewports: Sequence[str] = ct.DEFAULT_VIEWPORTS) -> dict[str, Any]:
        """Build and schema-validate the stored row against `products_copy_trial.validate_response`."""
        if self.arm is None:
            raise ValueError("screened-out session has no allocated arm and is not stored")
        row: dict[str, Any] = {
            "participant": self.participant,
            "arm": self.arm,
            "viewport": self.viewport,
            "prior_use": self.prior_use,
            "fixture_digest": self.fixture_digest or self.expected_fixture_digest,
            "exposure_ms": self.exposure_ms,
            "visibility_ok": self.visibility_ok,
            "dpr": self.dpr,
            "answers": list(self.answers) if self.answers is not None else ["", "", "", ""],
            "grades": None,
            "adjudicated": None,
            "false_recall": None,
            "post_reveal_answers": list(self.post_reveal_answers) if self.post_reveal_answers is not None else None,
            "post_reveal_grades": None,
            "valid": self.valid,
            "exclusion_reason": self.exclusion_reason,
        }
        validated = ct.validate_response(row, viewports=viewports)
        self._stored = validated
        return validated

    def _exclude(self, reason: str) -> None:
        if reason not in EXCLUSION_REASONS:
            raise ValueError(f"unknown exclusion reason: {reason!r}")
        # Preserve the first exclusion reason if already excluded
        if self.valid:
            self.valid = False
            self.exclusion_reason = reason


def _parse_prior_use(prior_use: bool | str) -> str:
    if prior_use is True or prior_use == "yes":
        return "yes"
    if prior_use is False or prior_use == "no":
        return "no"
    raise ValueError(f"prior_use must be True/False or 'yes'/'no', got {prior_use!r}")


class SessionHarness:
    """Coordinates pre-allocation screening, stratum counters, and stored rows for a trial run."""

    def __init__(
        self,
        seed: str | int,
        expected_fixture_digest: str,
        *,
        viewports: Sequence[str] = ct.DEFAULT_VIEWPORTS,
    ) -> None:
        self.seed = seed
        self.expected_fixture_digest = expected_fixture_digest
        self.viewports = tuple(viewports)
        self._stratum_next_k: dict[tuple[str, str], int] = {}
        self._stored_participants: set[str] = set()
        self._stored_allocations: set[tuple[str, str, int]] = set()
        self.screened_out: list[dict[str, Any]] = []
        self.rows: list[dict[str, Any]] = []

    def next_index(self, viewport: str, prior_use: bool | str) -> int:
        pu = _parse_prior_use(prior_use)
        return self._stratum_next_k.get((viewport, pu), 0)

    def screen_and_allocate(
        self,
        *,
        viewport: str,
        inner_width: int,
        inner_height: int,
        consent: bool,
        prior_use: bool | str,
        participant_id: str | None = None,
    ) -> tuple[bool, TrialSession | None, str | None]:
        """Screen window dimensions and consent BEFORE calling `products_copy_trial.assign`.

        Returns `(passed, session, reject_reason)`. When screening fails, the stratum's
        allocation index `k` is untouched (`F1-prealloc`).
        """
        if viewport not in self.viewports:
            raise ValueError(f"viewport must be one of {self.viewports}")
        req_w, req_h = parse_viewport(viewport)
        pu = _parse_prior_use(prior_use)

        if not consent:
            self.screened_out.append({"viewport": viewport, "reason": "no-consent"})
            return False, None, "no-consent"

        if inner_width < req_w or inner_height < req_h:
            self.screened_out.append({
                "viewport": viewport,
                "inner_width": inner_width,
                "inner_height": inner_height,
                "reason": "viewport-too-small",
            })
            return False, None, "viewport-too-small"

        stratum = (viewport, pu)
        k = self._stratum_next_k.get(stratum, 0)
        arm = ct.assign(self.seed, stratum, k)
        # Never reuse an index once allocated, even if later excluded or abandoned
        self._stratum_next_k[stratum] = k + 1

        pid = participant_id or str(uuid.uuid4())
        session = TrialSession(
            participant=pid,
            viewport=viewport,
            prior_use=pu,
            expected_fixture_digest=self.expected_fixture_digest,
            arm=arm,
            allocation_index=k,
            step="ready",
        )
        return True, session, None

    def store(self, session: TrialSession) -> dict[str, Any]:
        """Validate and append a finished or excluded session's row once to the run log."""
        if session.step != "complete" and session.valid:
            raise ValueError(f"cannot store unfinished valid session at step {session.step!r}")
        if session.participant in self._stored_participants:
            raise ValueError(f"duplicate stored session for participant {session.participant!r}")
        alloc_key = (
            (session.viewport, session.prior_use, session.allocation_index)
            if session.allocation_index is not None
            else None
        )
        if alloc_key is not None and alloc_key in self._stored_allocations:
            raise ValueError(f"duplicate stored session for allocation {alloc_key!r}")
        row = session.to_stored_row(viewports=self.viewports)
        self._stored_participants.add(session.participant)
        if alloc_key is not None:
            self._stored_allocations.add(alloc_key)
        self.rows.append(row)
        return row

    def grading_queue(self) -> list[dict[str, Any]]:
        """Return only valid rows eligible for blind grading (excludes invalid rows)."""
        return grading_rows(self.rows)

    def report(self) -> dict[str, Any]:
        """Return the per-arm exclusion balance report (F5-exclusion-balance)."""
        return exclusion_report(self.rows)


def grading_rows(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Filter stored rows to those eligible for blind grading (`valid == True`)."""
    return [dict(r) for r in rows if r.get("valid") is True]


def exclusion_report(
    rows: Sequence[Mapping[str, Any]],
    *,
    gap_limit: float = EXCLUSION_GAP_LIMIT,
) -> dict[str, Any]:
    """Summarize exclusions per arm and raise `'differential-exclusion'` if gap > 5 pp."""
    by_arm: dict[str, dict[str, Any]] = {}
    rates: list[float] = []
    for arm in ct.ARMS:
        arm_rows = [r for r in rows if r.get("arm") == arm]
        allocated = len(arm_rows)
        valid_count = sum(1 for r in arm_rows if r.get("valid") is True)
        excluded_rows = [r for r in arm_rows if r.get("valid") is False]
        excluded_count = len(excluded_rows)
        reasons: dict[str, int] = {}
        for r in excluded_rows:
            reason = str(r.get("exclusion_reason") or "unknown")
            reasons[reason] = reasons.get(reason, 0) + 1
        rate = (excluded_count / allocated) if allocated > 0 else None
        if rate is not None:
            rates.append(rate)
        by_arm[arm] = {
            "allocated": allocated,
            "valid": valid_count,
            "excluded": excluded_count,
            "exclusion_rate": rate,
            "by_reason": reasons,
        }

    max_gap = (max(rates) - min(rates)) if len(rates) >= 2 else 0.0
    flags = [DIFFERENTIAL_EXCLUSION_FLAG] if max_gap > gap_limit else []
    return {
        "by_arm": by_arm,
        "max_gap": max_gap,
        "gap_limit": gap_limit,
        "flags": flags,
    }
