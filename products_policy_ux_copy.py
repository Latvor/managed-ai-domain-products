"""Conservative lexical checks on reader copy, never on raw markup or attributes as a whole."""

import re

_CEDAR = re.compile(
    r"\b(?:permit|forbid)\s*\(\s*(?:principal|resource|action)\b"
    r"|\b(?:when|unless)\s*\{"
    r"|\b(?:principal|resource|action)\s*(?:==|!=|\bis\b)\s*\w+(?:::|\.)",
    re.IGNORECASE,
)
_JSON = re.compile(
    r'\{\s*(?:"(?:[^"\\]|\\.)*"\s*:|\})'
    r'|\[\s*(?:\{|\]|"(?:[^"\\]|\\.)*"\s*[,\]]|(?:true|false|null)\s*[,\]])'
)
_REASON = re.compile(
    r"(?<!\w)(?<!\w\.)(?:[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+|[a-z][a-z0-9]*(?:_[a-z0-9]+)+)(?!\w|\.\w)"
)
_UNKNOWN = re.compile(
    r"\b(?:unknown|undetermined|unmeasured|unavailable|no\s+(?:estimate|measurement)\s+(?:yet|available)|"
    r"(?:not|isn['’]t|aren['’]t|hasn['’]t|haven['’]t|wasn['’]t|weren['’]t)\s+(?:yet\s+)?(?:been\s+)?(?:yet\s+)?"
    r"(?:known|visible|measured|computed|available|estimated)|"
    r"(?:can(?:not|['’]t)|unable to)\s+(?:see|tell|determine|measure)|"
    r"(?:do not|don['’]t)\s+(?:yet\s+)?know)\b",
    re.IGNORECASE,
)
_ZERO = re.compile(r"\b(?:0+(?:\.0+)?|zero|none)\b", re.IGNORECASE)
_VERIFIED = re.compile(
    r"\bverified\b|\bverification\s+(?:is\s+)?(?:complete|successful|passed|succeeded)\b",
    re.IGNORECASE,
)
_NON_ASSERTION = re.compile(
    r"(?:\b(?:not|never|cannot|can['’]t|could not|couldn['’]t|hasn['’]t|haven['’]t|"
    r"hadn['’]t|wasn['’]t|weren['’]t|isn['’]t|aren['’]t|won['’]t|wouldn['’]t|"
    r"shouldn['’]t|didn['’]t|doesn['’]t|unable to|"
    r"will|can|could|should|must|to|may|might)\s+"
    r"(?:(?:yet|fully|currently|be|been|have|all|links?)\s+)*"
    r"|\b(?:no|none|nothing|0)\b(?:\s+of)?\s+(?:\w+\s+){0,3}(?:(?:is|are|was|were)\s+)?)$",
    re.IGNORECASE,
)
_CLAUSE = re.compile(r"[.!?;\n]+|\b(?:but|however|although)\b|\byet,", re.IGNORECASE)


def raw_policy(text: str) -> bool:
    """Cedar syntax or JSON structures; ordinary rule names and prose are not source."""
    return bool(_CEDAR.search(text) or _JSON.search(text))


def machine_reason(text: str) -> bool:
    return bool(_REASON.search(text))


def conveys_unknown(text: str, *, reach_field: bool = False) -> bool:
    """Unknown must be stated, not replaced with zero or a blank.

    A dedicated reach value cannot contradict itself. A branch answer, on the other hand,
    may legitimately give a known zero for a different measure and unknown downstream reach.
    """
    return bool(_UNKNOWN.search(text)) and not (reach_field and _ZERO.search(text))


def claims_verified(text: str) -> bool:
    """A positive displayed assertion, excluding negated or prospective verification."""
    for clause in _CLAUSE.split(text):
        for match in _VERIFIED.finditer(clause):
            if not _NON_ASSERTION.search(clause[:match.start()]):
                return True
    return False
