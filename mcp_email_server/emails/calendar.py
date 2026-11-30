"""Extract bounded iCalendar observations without interpreting calendar actions."""

import codecs
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from urllib.parse import urlsplit

from mcp_email_server.application.limits import APPLICATION_LIMITS
from mcp_email_server.emails import charsets
from mcp_email_server.emails.models import CalendarEvent

CalendarEventKey = tuple[str, str | None] | str

_CALENDAR_PATH = ["VCALENDAR"]
_EVENT_PATH = ["VCALENDAR", "VEVENT"]
_URL_PROPERTIES = frozenset({"X-MICROSOFT-SKYPETEAMSMEETINGURL", "X-GOOGLE-CONFERENCE", "CONFERENCE", "URL"})
_TEXT_URL_PROPERTIES = frozenset({"LOCATION", "DESCRIPTION"})
_FOLD = re.compile(rb"\r?\n[ \t]")
_SURROGATE = re.compile(r"[\ud800-\udfff]")
_TEXT_ESCAPE = re.compile(r"\\([\\nN,;])")
_UNESCAPED = {"\\": "\\", "n": "\n", "N": "\n", ",": ",", ";": ";"}
_DATETIME = re.compile(r"([0-9]{4})([0-9]{2})([0-9]{2})(?:T([0-9]{2})([0-9]{2})([0-9]{2})(Z)?)?")
_HTTP_URL = re.compile(r"https?://[^\s<>\"'\x00-\x1f\x7f]+", re.IGNORECASE | re.ASCII)
_TEXT_URL = re.compile(r"(?<![\w:/])" + _HTTP_URL.pattern, re.IGNORECASE)
_TRUNCATED = "...[TRUNCATED]"
_SENTENCE_PUNCTUATION = ".,;:!?\u2026\u3002\uff0c\uff1b\uff1a\uff01\uff1f"


@dataclass(frozen=True)
class _ContentLine:
    name: str
    params: dict[str, str]
    value: str


def _parameters(segments: list[str]) -> dict[str, str]:
    params: dict[str, str] = {}
    for segment in segments:
        name, separator, value = segment.partition("=")
        if separator:
            value = value.strip()
            if value.startswith('"') and value.endswith('"'):
                value = value[1:-1]
            params[name.strip().upper()] = value
    return params


def _content_line(line: str) -> _ContentLine | None:
    """Separate the header from its value without splitting quoted parameters."""
    quoted = False
    segments: list[str] = []
    start = 0
    for index, char in enumerate(line):
        if char == '"':
            quoted = not quoted
        elif not quoted and char in ";:":
            segments.append(line[start:index])
            start = index + 1
            if char == ":":
                return _ContentLine(segments[0].strip().upper(), _parameters(segments[1:]), line[start:])
    return None


def _content_lines(text: str) -> Iterator[_ContentLine]:
    for line in text.removeprefix("\ufeff").split("\n"):
        content_line = _content_line(line.removesuffix("\r"))
        if content_line is not None:
            yield content_line


def _calendar_blocks(text: str) -> Iterator[tuple[str | None, list[list[_ContentLine]]]]:
    """Collect direct events from each complete calendar, including late METHOD lines."""
    stack: list[str] = []
    events: list[list[_ContentLine]] = []
    method = None
    for line in _content_lines(text):
        match line.name:
            case "BEGIN":
                stack.append(line.value.strip().upper())
                if stack == _EVENT_PATH:
                    events.append([])
            case "END" if stack and stack[-1] == line.value.strip().upper():
                if stack == _CALENDAR_PATH:
                    yield method, events
                    method, events = None, []
                stack.pop()
            case "METHOD" if stack == _CALENDAR_PATH:
                method = method or _token(line.value)
            case _ if stack == _EVENT_PATH:
                events[-1].append(line)


def _token(value: str | None) -> str | None:
    return (value.strip().upper() or None) if value else None


def _scalar(value: str | None) -> str | None:
    return value[: APPLICATION_LIMITS.calendar_scalar_chars] if value else None


def _unescape_text(value: str) -> str:
    return _TEXT_ESCAPE.sub(lambda match: _UNESCAPED[match[1]], value)


def _description(value: str | None) -> str | None:
    if value is None:
        return None
    limit = APPLICATION_LIMITS.calendar_description_chars
    return value if len(value) <= limit else value[: limit - len(_TRUNCATED)] + _TRUNCATED


def _datetime(value: str | None) -> str | None:
    if value is None or (match := _DATETIME.fullmatch(value)) is None:
        return value
    year, month, day, hour, minute, second, utc = match.groups()
    date = f"{year}-{month}-{day}"
    return date if hour is None else f"{date}T{hour}:{minute}:{second}{utc or ''}"


def _person(line: _ContentLine, *, participation: bool = False) -> str | None:
    address = line.value.strip()
    if address[:7].lower() == "mailto:":
        address = address[7:].strip()
    if not address:
        return None
    name = line.params.get("CN", "").strip()
    person = f"{name} <{address}>" if name else address
    if participation and (status := _token(line.params.get("PARTSTAT"))):
        person += f" ({status})"
    return _scalar(person)


def _unique_limited(values: Iterable[str | None], limit: int) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
            if len(result) == limit:
                break
    return result


def _strip_prose_punctuation(url: str) -> str:
    url = url.rstrip(_SENTENCE_PUNCTUATION)
    # Preserve balanced URI delimiters, including IPv6 hosts and parentheses in paths.
    for opening, closing in (("(", ")"), ("[", "]")):
        excess = url.count(closing) - url.count(opening)
        if excess > 0:
            trailing = len(url) - len(url.rstrip(closing))
            url = url[: len(url) - min(excess, trailing)].rstrip(_SENTENCE_PUNCTUATION)
    return url


def _http_url(value: str) -> str | None:
    if len(value) > APPLICATION_LIMITS.calendar_scalar_chars or not _HTTP_URL.fullmatch(value):
        return None
    try:
        return value if urlsplit(value).hostname else None
    except ValueError:
        return None


def _meeting_url_values(lines: list[_ContentLine]) -> Iterator[str | None]:
    # Prose often contains boilerplate links; reserve the first slots for explicit URLs.
    for line in lines:
        if line.name in _URL_PROPERTIES:
            yield _http_url(line.value.strip())
    for line in lines:
        if line.name in _TEXT_URL_PROPERTIES:
            text = _unescape_text(line.value)
            for match in _TEXT_URL.finditer(text):
                delimited = (
                    text[match.start() - 1 : match.start()] == "<" and text[match.end() : match.end() + 1] == ">"
                )
                yield _http_url(match[0] if delimited else _strip_prose_punctuation(match[0]))


def _build_event(
    lines: list[_ContentLine], method: str | None, *, include_meeting_urls: bool
) -> tuple[CalendarEventKey, CalendarEvent]:
    first: dict[str, _ContentLine] = {}
    for line in lines:
        first.setdefault(line.name, line)

    def value(name: str) -> str | None:
        return (line.value.strip() or None) if (line := first.get(name)) is not None else None

    def text(name: str) -> str | None:
        line = first.get(name)
        value = _unescape_text(line.value) if line is not None else ""
        return value if value.strip() else None

    def timezone(name: str) -> str | None:
        return _scalar(line.params.get("TZID")) if (line := first.get(name)) else None

    uid = value("UID")
    recurrence_id = _datetime(value("RECURRENCE-ID"))
    organizer = first.get("ORGANIZER")
    event = CalendarEvent(
        method=_scalar(method),
        status=_scalar(_token(value("STATUS"))),
        uid=_scalar(uid),
        recurrence_id=_scalar(recurrence_id),
        summary=_scalar(text("SUMMARY")),
        start=_scalar(_datetime(value("DTSTART"))),
        end=_scalar(_datetime(value("DTEND"))),
        start_timezone=timezone("DTSTART"),
        end_timezone=timezone("DTEND"),
        duration=_scalar(value("DURATION")),
        recurrence=_scalar(value("RRULE")),
        location=_scalar(text("LOCATION")),
        organizer=_person(organizer) if organizer else None,
        attendees=_unique_limited(
            (_person(line, participation=True) for line in lines if line.name == "ATTENDEE"),
            APPLICATION_LIMITS.calendar_attendees,
        ),
        meeting_urls=(
            _unique_limited(_meeting_url_values(lines), APPLICATION_LIMITS.calendar_meeting_urls)
            if include_meeting_urls
            else []
        ),
        description=_description(text("DESCRIPTION")),
    )
    # Use untruncated identifiers so long UIDs with the same displayed prefix stay distinct.
    key = (uid, recurrence_id) if uid else event.model_dump_json()
    return key, event


def _decode(data: bytes, charset: str) -> str:
    # DNS label encodings are not mail charsets and can take quadratic time.
    try:
        if codecs.lookup(charset).name in {"idna", "punycode"}:
            charset = "utf-8"
    except (LookupError, ValueError):
        charset = "utf-8"
    # Unfold before charset decoding: a sender may fold inside a UTF-8 sequence.
    text = charsets.decode_text(_FOLD.sub(b"", data), charset)
    # Some legacy codecs emit isolated surrogates, which cannot be returned as UTF-8 JSON.
    return _SURROGATE.sub("\ufffd", text)


def parse_calendar_events(
    payload: bytes | str,
    *,
    charset: str = "utf-8",
    mime_method: str | None = None,
    include_meeting_urls: bool = True,
) -> Iterator[tuple[CalendarEventKey, CalendarEvent]]:
    """Yield events and deduplication keys from one transfer-decoded MIME payload."""
    data = _SURROGATE.sub("\ufffd", payload).encode("utf-8") if isinstance(payload, str) else payload
    if len(data) > APPLICATION_LIMITS.calendar_part_bytes:
        return
    text = _decode(data, "utf-8" if isinstance(payload, str) else charset)
    fallback_method = _token(mime_method)
    for method, events in _calendar_blocks(text):
        for lines in events:
            if lines:
                yield _build_event(lines, method or fallback_method, include_meeting_urls=include_meeting_urls)
