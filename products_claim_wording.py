"""Public wording cues shared by claim and canvas qualification."""

import re

KINDS = ("peak", "projection", "check")
TIMER = re.compile(r"\d+\s*(?:s|sec|secs|seconds?|m|min|mins|minutes?)\b|\b\d{1,2}:\d{2}\b", re.IGNORECASE)


def _cue(*words: str) -> re.Pattern[str]:
    return re.compile(r"\b(?:" + "|".join(words) + r")\b", re.IGNORECASE)


PEAK_CUES = _cue("peak(?:ed|s)?", "highest", "best", "maximum", "max", "top", r"up\s+to", "record")
TYPICAL_CUES = _cue(
    "averages?", "averaged", "on\\s+average", "typical(?:ly)?", "usually", "normally", "sustain(?:s|ed)?",
    "steady", "steadily", "consistently", "routinely", "always", r"every\s+(?:hour|day|week|month|run)",
)
PROJECTION_CUES = _cue(
    "project(?:ed|ion|s)?", "estimat(?:e|ed|es)", "forecasts?", "would", "could", "expect(?:ed|s)?", "if",
    "modell?ed",
)
OBSERVED_CUES = _cue("measured", "observed", "recorded", "delivered", "achieved", "landed", "logged", "clocked", "saw")
GUARANTEE_CUES = _cue(
    "always", r"never\s+fails?", "guarantee(?:d|s)?", r"every\s+time", r"cannot\s+fail", r"100\s*%\s+reliable",
)
ALL_CUES = _cue("all", "every", "each")
# Wording that promises the reader's own result instead of reporting the measured one.
PROMISE_CUES = _cue(
    r"you\s+will", "you'll", r"you\s+can\s+expect", r"your\s+(?:team|workload|work|project|business|company)\s+(?:will|gets?|sees?)",
    r"for\s+(?:any|every)\s+(?:team|workload|project|business)",
)
