"""Validate first-visitor observation records, verify released bytes, and prepare blind answers.

Before observation, call check_served with the release manifest and its authorized digest.
Open examples/first-visitor-reading-sheet.html for the fixed script and an observation export.
Merge the export into the cell's s1 and s2 fields, then call validate(record) before coding.
Use a random UUID4 for participant_id and keep only de-identified transcripts in free text.
"""

from collections.abc import Mapping
from datetime import datetime
from hashlib import sha256
from http.client import HTTPException
import ipaddress
import json
import math
from pathlib import Path
import re
import socket
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import UUID


FORMAT = "first-visitor-reading/1"
S1_PROMPT = "Here is a web page. Look at it however you would if you came across it, and tell me when you are done."
S2_PROMPTS = {
    "prompt_verbatim": "Please press the words above this picture, and watch.",
    "question_verbatim": "What changed?",
    "point_prompt_verbatim": "Point at what told you.",
}
ARMS = {"seventh picture", "1280x720", "360x800", "motion turned down"}
STATUSES = {"run", "not-run", "blocked"}
ANSWER_CODES = {"C-APP", "C-PART", "C-FRAME", "C-NONE", "C-WRONG"}
_LEADING_WORD = re.compile(r"\b(?:pictures?|press\w*|play\w*|mov(?:e\w*|ing)|motion\w*|chang\w*)\b", re.I)
_DIGEST = re.compile(r"[0-9a-f]{64}")
_BLIND_KEYS = {"build", "cell_id", "condition", "device", "network", "s1", "at"}
_IDENTITY_KEYS = {
    "name", "first_name", "last_name", "full_name", "participant_name", "email", "email_address",
    "account", "account_id", "username", "ip", "ip_address", "face", "photo", "voice", "audio",
    "voice_audio", "audio_file", "audio_url", "raw_audio", "face_image", "face_recording", "voice_recording",
}
_EMAIL = re.compile(r"[^\s<>@]+@[^\s<>@]+\.[^\s<>@]+")
_IP_TEXT = re.compile(r"(?<![\w:])(?:\d{1,3}\.){3}\d{1,3}(?!\w)|(?<![\w:])[\da-f]*:[\da-f:]+(?!\w)", re.I)


class ReadingError(ValueError):
    """A failed validity gate, available as both a message prefix and the gate attribute."""

    def __init__(self, gate, detail):
        self.gate = gate
        super().__init__(f"{gate}: {detail}")


def _require(ok, gate, detail):
    if not ok:
        raise ReadingError(gate, detail)


def _object(value, gate, detail):
    _require(isinstance(value, Mapping), gate, detail)
    return value


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _number(value, minimum=0):
    return type(value) in (int, float) and -math.inf < value < math.inf and value >= minimum


def _digest(value):
    return isinstance(value, str) and _DIGEST.fullmatch(value) is not None


def _timestamp(value, gate):
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.utcoffset() is not None:
            return parsed
    except (TypeError, ValueError):
        pass
    raise ReadingError(gate, "an ISO 8601 timestamp with a time zone is required")


def _ip_address(value):
    try:
        return ipaddress.ip_address(value)
    except ValueError:
        return None


def _privacy(value, path=()):
    if isinstance(value, Mapping):
        for key, item in value.items():
            _require(isinstance(key, str), "FV7", "record keys must be text")
            identity_key = re.sub(r"([a-z])([A-Z])", r"\1_\2", key).lower().replace("-", "_")
            identity_label = identity_key.removeprefix("participant_")
            reader_label = path == ("cells", "[]", "sr") and key == "name"
            _require(identity_label not in _IDENTITY_KEYS or reader_label,
                     "FV7", "the record carries an identity or media field")
            _privacy(item, (*path, key))
    elif isinstance(value, list):
        for item in value:
            _privacy(item, (*path, "[]"))
    elif isinstance(value, str):
        text = value
        if path == ("cells", "[]", "device", "user_agent"):
            text = re.sub(r"\b[A-Za-z][A-Za-z0-9]*/\d+(?:\.\d+)+\b", "", text)
        version_path = path in {("cells", "[]", "device", "browser_version"), ("cells", "[]", "sr", "version")}
        looks_like_version = version_path and re.fullmatch(r"\d+(?:\.\d+)+", text)
        carries_ip = not looks_like_version and any(_ip_address(match[0]) is not None for match in _IP_TEXT.finditer(text))
        _require(not (_EMAIL.search(value) or carries_ip or value.lstrip().lower().startswith("data:")),
                 "FV7", "the record carries an email address, IP address or embedded media")
    else:
        _require(value is None or type(value) in (bool, int, float), "FV7", "use JSON-compatible data")


def _participant(record):
    try:
        value = record.get("participant_id")
        participant_id = UUID(value)
        pseudonym = participant_id.version == 4 and value in {str(participant_id), participant_id.hex}
    except (AttributeError, TypeError, ValueError):
        pseudonym = False
    _require(pseudonym, "FV7", "participant_id must be a random UUID4 pseudonym")
    screening = _object(record.get("screening"), "FV2", "screening answers are required")
    _require(all(screening.get(key) is expected for key, expected in
                 (("never_seen", True), ("staff", False), ("model", False))),
             "FV2", "the participant must be human, off-team and unfamiliar with the product")
    return screening


def _status(row, gate):
    status = row.get("status")
    _require(isinstance(status, str) and status in STATUSES, gate, "each row needs a status")
    _require(status == "run" or _text(row.get("reason")), gate, "an unrun row needs a reason")
    return status


def _controls(record, arms_row):
    control = _object(record.get("control"), "FV5", "control index pins are required")
    before = control.get("index_sha256_before")
    _require(_digest(before) and before == control.get("index_sha256_after"),
             "FV5", "the control index digest must match before and after")
    arms = _object(arms_row.get("arms"), "FV5", "C7 needs an arms object")
    _require(arms.keys() == ARMS, "FV5", "C7 must list all four arms")
    for arm in arms.values():
        arm = _object(arm, "FV5", "each C7 arm needs a status and reason")
        _status(arm, "FV5")
        _require(_text(arm.get("reason")), "FV5", "each C7 arm needs a reason")


def _variant(row):
    variant = row.get("variant")
    _require(variant in ("live", "recording"), "FV3", "choose exactly one playback variant per row")
    capture = row.get("capture_fps")
    playback = row.get("playback_fps")
    if variant == "recording" and row.get("status") == "run":
        _require(_number(capture) and capture > 0 and _number(playback) and capture == playback,
                 "FV3", "a recording must play at its capture frame rate")
    else:
        _require(capture is None and playback is None, "FV3", "frame rates belong to a recording run")


def _safari(device):
    ua = device.get("user_agent")
    return (device["browser"].casefold() == "safari" and _text(ua)
            and re.fullmatch(r"Mozilla/5\.0 \([^\r\n]+\) AppleWebKit/\S+ \(KHTML, like Gecko\)"
                             r" Version/\S+(?: Mobile/\S+)? Safari/\S+", ua) is not None)


def _device(row, cell_id, screening):
    device = _object(row.get("device"), "FV4", "a run row requires device facts")
    fields = ("model", "os", "browser", "browser_version", "viewport_css", "input")
    _require(all(_text(device.get(key)) for key in fields) and _number(device.get("dpr"), 0.01),
             "FV4", "a run row requires filled device fields and a positive DPR")
    _require(re.fullmatch(r"[1-9]\d*x[1-9]\d*", device["viewport_css"]) is not None,
             "FV4", "record the viewport as CSS width x height without spaces")
    if cell_id in {"C1", "C4", "C5"}:
        _require(device.get("actual_hardware") is True, "FV4", "record the actual phone hardware")
    if cell_id in {"C2", "C3"}:
        _require(_safari(device), "FV4", "record Safari's own user agent")
    if cell_id == "C2" and re.match(r"macOS\b", device["os"], re.I):
        _require(device["viewport_css"] == "1440x900", "FV4", "run macOS Safari at 1440x900")
    if cell_id == "C3":
        sr = _object(row.get("sr"), "FV4", "screen-reader facts are required")
        _require(sr.get("name") == "VoiceOver" and _text(sr.get("version")) and sr.get("on") is True
                 and re.match(r"(?:iOS|iPhone OS)\b", device["os"], re.I) is not None,
                 "FV4", "record VoiceOver's version and active state on iOS Safari")
        _require(row["operator_run"] or screening.get("habitual_screen_reader") is True,
                 "FV4", "screen-reader use by someone without habitual use must be an operator run")
    if cell_id == "C4":
        network = _object(row.get("network"), "FV4", "slow-line measurements are required")
        _require(network.get("profile") in ("L1", "L2") and all(
            _number(network.get(key), 0.01) for key in
            ("measured_down_kbps", "measured_up_kbps", "measured_rtt_ms")
        ), "FV4", "record L1 or L2 and measured down, up and RTT to the session host")


def _ordered_times(row, keys):
    times = [_timestamp(row[key], "FV6") for key in keys if row.get(key) is not None]
    _require(times == sorted(times), "FV6", "observation event timestamps are out of order")


def _scroll(s1):
    duration = s1.get("duration_s")
    _require(_number(duration), "FV6", "record S1's duration in seconds")
    for key in ("scroll", "stops", "pictures", "spontaneous_words"):
        _require(isinstance(s1.get(key), list), "FV6", f"record S1 {key} as an array")
    for position in s1["scroll"]:
        position = _object(position, "FV6", "each scroll entry requires y and at")
        _require(_number(position.get("y")), "FV6", "record the scroll offset")
        _timestamp(position.get("at"), "FV6")
    for stop in s1["stops"]:
        stop = _object(stop, "FV6", "each stop requires y and dwell_s")
        _require(_number(stop.get("y")) and _number(stop.get("dwell_s"), 1.5)
                 and stop["dwell_s"] <= duration, "FV6", "record stops of at least 1.5 seconds within S1")
        _ordered_times(stop, ("at",))
    _require(all(isinstance(words, str) for words in s1["spontaneous_words"]),
             "FV6", "record spontaneous words as verbatim text")
    pictures = {}
    for picture in s1["pictures"]:
        picture = _object(picture, "FV6", "each played picture requires an observation object")
        pic_id, pressed = picture.get("pic_id"), picture.get("pressed")
        _require(_text(pic_id) and pic_id not in pictures and type(pressed) is bool
                 and pressed == (picture.get("pressed_at") is not None),
                 "FV6", "record a distinct picture label and a timestamp for each press")
        _ordered_times(picture, ("in_view_at", "run_requested_at", "run_playable_at"))
        _ordered_times(picture, ("in_view_at", "pressed_at"))
        pictures[pic_id] = pressed
    return next((pic_id for pic_id, pressed in pictures.items() if not pressed), None)


def _observations(row):
    s1, s2 = row.get("s1"), row.get("s2")
    if row["naive"]:
        _require(s1 is not None and s2 is not None, "FV6", "a naive reading requires S1 and S2")
    before_s2 = row.get("pre_s2_prompts", [])
    _require(isinstance(before_s2, list) and all(isinstance(prompt, str) for prompt in before_s2),
             "FV2", "record all additional pre-S2 prompts as text")
    if s1 is not None:
        prompt = _object(s1, "FV6", "S1 must be an observation object").get("prompt_verbatim")
        _require(isinstance(prompt, str), "FV6", "record the exact S1 prompt")
        before_s2 = [prompt, *before_s2]
    _require(not any(_LEADING_WORD.search(prompt) for prompt in before_s2),
             "FV2", "a leading prompt invalidates the participant's naive exposure")
    _require(len(before_s2) == int(s1 is not None) and (s1 is None or s1["prompt_verbatim"] == S1_PROMPT),
             "FV6", "S1 must use the fixed prompt and no additional prompts")
    unpressed = _scroll(s1) if s1 is not None else None
    if s2 is not None:
        s2 = _object(s2, "FV6", "S2 must be an observation object")
        _require(all(s2.get(key) == expected for key, expected in S2_PROMPTS.items()),
                 "FV6", "S2 must use all three fixed prompts in sequence")
        _require(_text(s2.get("pic_id")) and isinstance(s2.get("answer_verbatim"), str)
                 and isinstance(s2.get("pointed_at"), str), "FV6", "record S2's picture, answer and pointing")
        _require(s1 is None or s2["pic_id"] == unpressed, "FV6", "use the first pre-registered picture left unpressed in S1")
        _timestamp(s2.get("press_at"), "FV6")
        _ordered_times(s2, ("press_at", "first_changed_frame_at"))
        _ordered_times(s2, ("press_at", "words_whole_at"))


def _cells(record, screening):
    cells = record.get("cells")
    _require(isinstance(cells, list), "FV4", "cells must be separate rows")
    grouped = {}
    for row in cells:
        row = _object(row, "FV4", "each cell must be an object")
        cell_id = row.get("cell_id")
        _require(cell_id in ("C1", "C2", "C3", "C4", "C5", "C6", "C7") and _text(row.get("condition")),
                 "FV4", "each cell needs a recognized ID and a condition")
        grouped.setdefault(cell_id, []).append(row)
    _require({"C1", "C2", "C3", "C4"}.issubset(grouped), "FV4", "phone, Safari, screen reader and slow line need separate rows")
    _require(len(grouped.get("C7", [])) == 1, "FV5", "C7 needs one separate arms row")
    _controls(record, grouped["C7"][0])
    for cell_id, rows in grouped.items():
        _require(len({row.get("variant") for row in rows if isinstance(row.get("variant"), str)}) == 1,
                 "FV3", "a cell cannot mix live and recorded observations")
        for row in rows:
            status = _status(row, "FV5" if cell_id == "C7" else "FV4")
            _variant(row)
            if status != "run" or cell_id == "C7":
                _require(all(row.get(key) is None for key in ("naive", "operator_run", "s1", "s2", "pre_s2_prompts")),
                         "FV4", "an arms or unrun row cannot carry participant observations")
                continue
            _require(type(row.get("naive")) is bool and type(row.get("operator_run")) is bool,
                     "FV4", "a run row must classify naive and operator exposure")
            _require(not (row["naive"] and row["operator_run"]),
                     "FV4", "operator_run is never a first-visitor reading")
            _require(cell_id != "C1" or row["naive"], "FV4", "a C1 run requires a naive participant")
            _device(row, cell_id, screening)
            _observations(row)
    _require(sum(row.get("naive") is True for row in cells) <= 1
             and sum(row.get("s1") is not None for row in cells) <= 1,
             "FV2", "a participant may contribute a single naive exposure and S1 scroll")


def _responses(record):
    for cell in record["cells"]:
        if (
            cell.get("cell_id") != "C7"
            and cell["status"] == "run"
            and not cell.get("operator_run")
            and cell.get("s2") is not None
        ):
            yield cell


def _packet(record):
    answers = []
    for cell in _responses(record):
        s2 = _object(cell["s2"], "FV4", "S2 observation must be an object")
        _require(
            all(isinstance(s2.get(k), str) for k in ("pic_id", "answer_verbatim", "pointed_at")),
            "FV4", "S2 observation requires pic_id, answer_verbatim and pointed_at",
        )
        answers.append({"pic_id": s2["pic_id"], "answer_verbatim": s2["answer_verbatim"], "pointed_to": s2["pointed_at"]})
    return {"responses": sorted(answers, key=lambda row: (row["pic_id"], row["answer_verbatim"], row["pointed_to"]))}


def _blind(value):
    if isinstance(value, Mapping):
        return all(key not in _BLIND_KEYS and not key.endswith("_at") and _blind(item)
                   for key, item in value.items())
    if isinstance(value, list):
        return all(_blind(item) for item in value)
    return True


def _coding(record):
    _require(_digest(record.get("code_key_sha256")), "FV6", "the sealed code key digest is required")
    sealed = _timestamp(record.get("code_key_sealed_at"), "FV6")
    _require(sealed < _timestamp(record.get("consent_at"), "FV6"), "FV6", "seal the code key before consent")
    if "coder_packet" in record:
        packet = record["coder_packet"]
        _require(_blind(packet) and packet == _packet(record), "FV6", "coder packet exposes non-blind evidence")
    codes = record.get("codes", [])
    kappa = record.get("kappa")
    _require(isinstance(codes, list) and (kappa is None or (_number(kappa, -1) and kappa <= 1)),
             "FV6", "record codes as an array and kappa between -1 and 1 or null")
    answers = [row["cell_id"] for row in _responses(record)]
    by_cell = {cell_id: set() for cell_id in answers}
    _require(len(answers) == len(by_cell), "FV6", "code at most one human answer per cell in a session")
    if codes or kappa is not None:
        for code in codes:
            code = _object(code, "FV6", "each answer code must be an object")
            cell_id, coder, answer = (code.get(key) for key in ("cell_id", "coder", "code"))
            _require(isinstance(cell_id, str) and cell_id in by_cell and _text(coder)
                     and isinstance(answer, str) and answer in ANSWER_CODES, "FV6", "invalid answer code")
            _require(coder not in by_cell[cell_id], "FV6", "a coder can only rate an answer once")
            by_cell[cell_id].add(coder)
        minimum = 2 if kappa is not None and kappa >= 0.8 else 3
        _require(bool(by_cell) and all(len(coders) >= minimum for coders in by_cell.values()),
                 "FV6", "require two coders with kappa at least 0.8 or a third coder to adjudicate")


def validate(record):
    """Return None for a valid record, or raise ReadingError with its FV gate.

    Use format, session_id, consent_at, build and cells from the session schema. Set
    build.served_host_class to 'release', with fv1_mismatches from check_served.
    Supply control.index_sha256_before/after, code_key_sealed_at and C7.arms keyed
    by the four labels in ARMS. Use the sheet's observation field names for prompts.
    Device rows use a WxH viewport, user_agent for Safari, and actual_hardware for
    phone rows. A naive C3 row needs screening.habitual_screen_reader. Recording
    runs need capture_fps and playback_fps. Leave codes empty before blind coding.
    """
    record = _object(record, "FV2", "the session record must be an object")
    session_id = record.get("session_id")
    _require(record.get("format") == FORMAT and _text(session_id) and re.fullmatch(r"[\w.-]{1,128}", session_id),
             "FV2", "a first-visitor-reading/1 session identifier is required")
    build = _object(record.get("build"), "FV1", "release build evidence is required")
    if "base_url" in build:
        _release_url(build["base_url"])
    _require(_text(build.get("label")) and _digest(build.get("manifest_sha256"))
             and build.get("served_host_class") == "release"
             and type(build.get("fv1_mismatches")) is int and build["fv1_mismatches"] == 0,
             "FV1", "the record must attest an exact HTTPS release-manifest match")
    _privacy(record)
    _cells(record, _participant(record))
    _coding(record)


def coder_packet(record):
    """Return only de-identified S2 human answers, picture labels and pointing evidence.

    Use neutral picture labels shared across builds and review free text before sharing.
    The order is independent of the cell order and carries no session identifiers.
    """
    validate(record)
    return _packet(record)


_DEV_SUFFIXES = (
    ("nip", "io"),
    ("sslip", "io"),
    ("xip", "io"),
    ("localtest", "me"),
    ("lvh", "me"),
)


def _is_public_address(ip):
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return bool(ip.is_global)


def _release_url(base_url):
    _require(_text(base_url) and not any(char.isspace() or ord(char) < 32 or char == "\\" for char in base_url),
             "FV1", "use an HTTPS release base URL")
    try:
        url = urlsplit(base_url)
        host = (url.hostname or "").rstrip(".")
        port = url.port
    except ValueError as error:
        raise ReadingError("FV1", "malformed release URL") from error
    _require(url.scheme == "https" and host and not (url.username is not None or url.query or url.fragment or port == 0),
             "FV1", "use an HTTPS release URL without credentials, query or fragment")
    ip = _ip_address(host)
    if ip is None:
        try:
            ip = ipaddress.ip_address(socket.inet_aton(host))
        except OSError:
            pass
    if ip is not None:
        _require(_is_public_address(ip), "FV1", "a local or non-public host is invalid")
    else:
        names = host.casefold().split(".")
        _require(len(names) > 1 and names[-1] not in {"localhost", "local"}
                 and not set(names[:-1]) & {"localhost", "local", "dev", "loopback"}
                 and tuple(names[-2:]) not in _DEV_SUFFIXES
                 and all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", name) for name in names),
                 "FV1", "a named release host is required")
    return urlunsplit((url.scheme, url.netloc, url.path.rstrip("/") + "/", "", ""))


def _unique_pairs(pairs):
    result = dict(pairs)
    _require(len(result) == len(pairs), "FV1", "a manifest cannot repeat a key")
    return result


def _manifest_entries(raw):
    body = raw.decode("utf-8")
    if body.lstrip().startswith("{"):
        files = json.loads(body, object_pairs_hook=_unique_pairs).get("files")
        if isinstance(files, list):
            for item in files:
                entry = _object(item, "FV1", "manifest file entries must be objects")
                yield entry.get("path"), entry.get("sha256")
        else:
            for path, pin in _object(files, "FV1", "the manifest requires files").items():
                yield path, pin.get("sha256") if isinstance(pin, Mapping) else pin
        return
    for line in filter(str.strip, body.splitlines()):
        match = re.fullmatch(r"([0-9a-f]{64}) [ *](.+)", line)
        _require(match is not None, "FV1", "expected SHA256SUMS lines or a JSON files manifest")
        yield match[2], match[1]


def _manifest(raw):
    try:
        entries = list(_manifest_entries(raw))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise ReadingError("FV1", "malformed manifest") from error
    files = {}
    for path, pin in entries:
        _require(_text(path) and path.isprintable() and not re.search(r"[\\:%?#]", path)
                 and not set(path.split("/")) & {"", ".", ".."}, "FV1", "manifest paths must stay under the release URL")
        _require(path not in files and _digest(pin), "FV1", "each file needs a unique path and SHA-256 digest")
        files[path] = pin
    _require(bool(files), "FV1", "a release manifest must list files")
    return files


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _served_digest(opener, url):
    request = Request(url, headers={"Accept-Encoding": "identity", "Cache-Control": "no-cache"})
    try:
        with opener.open(request, timeout=15) as response:
            if response.status == 200 and response.headers.get("Content-Encoding", "identity") == "identity":
                return _sha256_stream(response)
    except HTTPError as error:
        error.close()
    except (URLError, OSError, HTTPException):
        pass
    return None


def _sha256_stream(stream):
    digest = sha256()
    for chunk in iter(lambda: stream.read(64 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def _verify_resolved_host(base_url):
    url = urlsplit(base_url)
    host = (url.hostname or "").rstrip(".")
    port = url.port or 443
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as error:
        raise ReadingError("FV1", f"cannot resolve release host {host!r}") from error
    _require(bool(infos), "FV1", f"cannot resolve release host {host!r}")
    for _fam, _type, _proto, _canon, sockaddr in infos:
        addr = _ip_address(sockaddr[0])
        _require(addr is not None and _is_public_address(addr), "FV1", "release host resolves to a non-public address")


def check_served(manifest_path, base_url, *, expected_manifest_sha256=None, allow_local_peer=False):
    """Count incorrect or unavailable files at an HTTPS release base URL.

    Accept GNU SHA256SUMS or JSON with files as path-to-digest mappings or
    path/sha256 entries. Supply expected_manifest_sha256 to verify the release
    selection against the exact manifest bytes before fetching any asset.
    TLS uses system trust. Redirects, failed reads and encoded bodies count as
    mismatches. Invalid manifests and local-only, non-public or insecure URLs raise FV1.
    """
    base = _release_url(base_url)
    try:
        raw = Path(manifest_path).read_bytes()
    except OSError as error:
        raise ReadingError("FV1", "cannot read the release manifest") from error
    if expected_manifest_sha256 is not None:
        _require(sha256(raw).hexdigest() == expected_manifest_sha256,
                 "FV1", "the manifest bytes differ from the authorized digest")
    files = _manifest(raw)
    if not allow_local_peer:
        _verify_resolved_host(base)
    opener = build_opener(ProxyHandler({}), _NoRedirects())
    return sum(_served_digest(opener, base + quote(path, safe="/")) != pin for path, pin in files.items())
