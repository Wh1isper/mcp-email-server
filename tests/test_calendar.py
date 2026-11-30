from email import policy
from email.message import EmailMessage, Message
from unittest.mock import AsyncMock, Mock

import pytest

from mcp_email_server.application.limits import APPLICATION_LIMITS
from mcp_email_server.emails import classic
from mcp_email_server.emails.calendar import parse_calendar_events
from mcp_email_server.emails.classic import EmailClient
from mcp_email_server.emails.models import CalendarEvent


def _event(*properties: str) -> str:
    return "\r\n".join(("BEGIN:VEVENT", *properties, "END:VEVENT"))


def _calendar(*contents: str) -> str:
    return "\r\n".join(("BEGIN:VCALENDAR", "VERSION:2.0", *contents, "END:VCALENDAR", ""))


def _events(payload: bytes | str) -> list[CalendarEvent]:
    return [event for _, event in parse_calendar_events(payload)]


def _leaf(
    payload: str | bytes,
    content_type: str = "text/calendar",
    *,
    charset: str = "utf-8",
    name: str | None = None,
    disposition: str | None = None,
    method: str | None = None,
) -> EmailMessage:
    part = EmailMessage()
    maintype, subtype = content_type.split("/")
    part.set_content(payload.encode(charset) if isinstance(payload, str) else payload, maintype, subtype)
    part.set_param("charset", charset)
    if name:
        part.set_param("name", name)
    if disposition:
        part.add_header("Content-Disposition", disposition, filename=name)
    if method:
        part.set_param("method", method)
    return part


def _message(*parts: EmailMessage) -> EmailMessage:
    message = EmailMessage()
    message["From"] = "sender@example.test"
    message["To"] = "receiver@example.test"
    message["Date"] = "Tue, 01 Dec 2026 09:00:00 +0000"
    message["Subject"] = "Calendar fixture"
    message.set_content("The original body.")
    message.make_mixed()
    for part in parts:
        message.attach(part)
    return message


@pytest.mark.parametrize(
    ("content_type", "name", "disposition"),
    [
        ("text/calendar", None, None),
        ("text/calendar", "meeting.ics", None),
        ("text/calendar", "meeting.ics", "inline"),
        ("application/ics", "meeting.bin", "attachment"),
        ("application/octet-stream", "meeting.ICS", "attachment"),
        ("text/x-vcalendar", None, None),
    ],
)
def test_direct_mime_calendar_keeps_body_and_attachments(email_settings, content_type, name, disposition):
    part = _leaf(_calendar(_event("UID:meeting", "SUMMARY:Invite")), content_type, name=name, disposition=disposition)
    raw = _message(part).as_bytes(policy=policy.SMTP)
    client = EmailClient(email_settings.incoming)
    before = client._parse_email_data(raw)
    read = client._parse_email_data(raw, include_calendar=True)
    assert {key: value for key, value in read.items() if key != "calendar_events"} == {
        key: value for key, value in before.items() if key != "calendar_events"
    }
    assert read["body"].splitlines() == ["The original body."]
    assert read["attachments"] == ([name] if name else [])
    assert read["calendar_events"] == [CalendarEvent(uid="meeting", summary="Invite")]


def test_pure_calendar_skips_non_string_filename_and_uses_mime_method(email_settings, monkeypatch):
    part = _leaf(_calendar(_event("STATUS:cancelled")), method="request")
    monkeypatch.setattr(Message, "get_filename", lambda self: Mock())
    client = EmailClient(email_settings.incoming)
    result = client._parse_email_data(part.as_bytes(), include_calendar=True)
    assert result["body"] == ""
    assert result["attachments"] == []
    assert result["calendar_events"] == [CalendarEvent(method="REQUEST", status="CANCELLED")]


@pytest.mark.parametrize("inline_name", [None, "outlook-named.ics"])
def test_inline_wins_over_earlier_attachment_and_keeps_recurrence_exceptions(email_settings, inline_name):
    default = _event("UID:series", "SUMMARY:Attachment copy")
    exception = _event("UID:series", "RECURRENCE-ID:20261202T090000Z", "SUMMARY:Moved once")
    no_uid = _event("SUMMARY:No UID", "DTSTART:20261203")
    attachment = _leaf(_calendar(default, exception, no_uid), "application/ics", name="a.ics", disposition="attachment")
    inline = _leaf(_calendar(_event("UID:series", "SUMMARY:Inline copy"), no_uid), name=inline_name)
    result = EmailClient(email_settings.incoming)._parse_email_data(
        _message(attachment, inline).as_bytes(), include_calendar=True
    )
    assert [(event.summary, event.recurrence_id) for event in result["calendar_events"]] == [
        ("Inline copy", None),
        ("No UID", None),
        ("Moved once", "2026-12-02T09:00:00Z"),
    ]


def test_nested_alarms_and_components_cannot_supply_event_fields():
    events = _events(
        _calendar(
            "BEGIN:VTIMEZONE\r\nMETHOD:PUBLISH\r\nSUMMARY:Unrelated\r\nEND:VTIMEZONE",
            _event(
                "METHOD:REPLY",
                "SUMMARY:Event summary",
                "DESCRIPTION:Event description",
                "BEGIN:VALARM",
                "SUMMARY:Alarm summary",
                "DESCRIPTION:Alarm description https://example.test/alarm",
                "BEGIN:VEVENT",
                "SUMMARY:Bogus nested event",
                "END:VEVENT",
                "END:VALARM",
            ),
            _event("UID:other", "BEGIN:VALARM", "DESCRIPTION:No event description", "END:VALARM"),
            "METHOD:CANCEL",
        )
    )
    assert events == [
        CalendarEvent(method="CANCEL", summary="Event summary", description="Event description"),
        CalendarEvent(method="CANCEL", uid="other"),
    ]


def test_outlook_parameters_text_escapes_and_structured_values():
    payload = _calendar(
        _event(
            r"UID:series\,id",
            "STATUS:CANCELLED",
            'DTSTART;TZID="(UTC+08:00) Beijing":20261201T100000',
            'DTEND;TZID="(UTC+08:00) Beijing":20261201T110000',
            "DURATION:PT1H",
            "RRULE:FREQ=WEEKLY;COUNT=4",
            'ORGANIZER;CN="Doe; John";DIR="ldap://host:389/path":MAILTO:john@example.test',
            'ATTENDEE;CN="Alice: Lee";PARTSTAT=ACCEPTED:mailto:alice@example.test',
            'ATTENDEE;CN="Alice: Lee";PARTSTAT=ACCEPTED:MAILTO:alice@example.test',
            "ATTENDEE:mailto:bob@example.test",
            "SUMMARY:Meeting\\, every\r\n Tuesday\n\t morning",
            r"LOCATION:Room A\; Hall B",
            r"DESCRIPTION:  First\nSecond\NLiteral \\n; slash \\  ",
            r"URL:https://example.test/path?raw=\n",
        ),
        "METHOD:CANCEL",
    )
    assert _events(payload) == [
        CalendarEvent(
            method="CANCEL",
            status="CANCELLED",
            uid=r"series\,id",
            start="2026-12-01T10:00:00",
            end="2026-12-01T11:00:00",
            start_timezone="(UTC+08:00) Beijing",
            end_timezone="(UTC+08:00) Beijing",
            duration="PT1H",
            recurrence="FREQ=WEEKLY;COUNT=4",
            organizer="Doe; John <john@example.test>",
            attendees=["Alice: Lee <alice@example.test> (ACCEPTED)", "bob@example.test"],
            summary="Meeting, everyTuesday morning",
            location="Room A; Hall B",
            description="  First\nSecond\nLiteral \\n; slash \\  ",
            meeting_urls=[r"https://example.test/path?raw=\n"],
        )
    ]


def test_datetime_normalization_and_raw_fallback():
    assert _events(_calendar(_event("DTSTART:20261201", "DTEND: 2026-12-02T12:00+08:00 "))) == [
        CalendarEvent(start="2026-12-01", end="2026-12-02T12:00+08:00")
    ]


def test_enum_tokens_are_uppercase_and_blank_text_is_absent():
    payload = _calendar(
        "METHOD: cancel ",
        _event(
            "STATUS:cancelled",
            'ATTENDEE;CN=Alice;PARTSTAT=" accepted ":mailto:alice@example.test',
            "SUMMARY:   ",
            "LOCATION: \t ",
            r"DESCRIPTION: \n\N ",
        ),
    )
    [event] = [event for _, event in parse_calendar_events(payload, mime_method="request")]
    assert event == CalendarEvent(
        method="CANCEL", status="CANCELLED", attendees=["Alice <alice@example.test> (ACCEPTED)"]
    )


def test_http_urls_follow_source_order_within_each_priority_and_keep_balanced_delimiters():
    description = "Join at https://zoom.test/123 or [https://events.test/path(a)]."
    [event] = _events(
        _calendar(
            _event(
                f"DESCRIPTION:{description}",
                "X-MICROSOFT-SKYPETEAMSMEETINGURL:https://teams.test/meeting",
                "CONFERENCE;VALUE=URI;FEATURE=VIDEO:https://[::1]/call",
                "X-GOOGLE-CONFERENCE:https://meet.google.test/meeting",
                "URL:https://zoom.test/123",
                "LOCATION:(http://example.test/room), or <https://example.test/room?token=abc!>.",
                "CONFERENCE:javascript:alert(https://example.test/hidden)",
                "CONFERENCE:file:///tmp/file",
                "URL:mailto:test@example.test",
                "CONFERENCE:data:text/plain,https://example.test/payload",
                "URL:https://[malformed",
                "URL:https:///missing-host",
            )
        )
    )
    assert event.meeting_urls == [
        "https://teams.test/meeting",
        "https://[::1]/call",
        "https://meet.google.test/meeting",
        "https://zoom.test/123",
        "https://events.test/path(a)",
        "http://example.test/room",
        "https://example.test/room?token=abc!",
    ]
    assert event.description == description


def test_late_dedicated_join_url_is_not_displaced_by_description_links():
    limit = APPLICATION_LIMITS.calendar_meeting_urls
    help_urls = [f"https://help.example.test/{index}" for index in range(limit + 3)]
    join_url = "https://teams.example.test/join"
    [event] = _events(
        _calendar(
            _event(
                "DESCRIPTION:" + " ".join(help_urls),
                f"X-MICROSOFT-SKYPETEAMSMEETINGURL:{join_url}",
            )
        )
    )
    assert event.meeting_urls == [join_url, *help_urls[: limit - 1]]


@pytest.mark.parametrize(
    ("charset", "codec"),
    [
        ("gb2312", "gb2312"),
        ("x-unknown-encoding", "utf-8"),
        ("punycode", "utf-8"),
        ("idna", "utf-8"),
        ("invalid\x00codec", "utf-8"),
    ],
)
def test_charset_fallback_and_folding_inside_character(email_settings, charset, codec):
    payload = _calendar(_event("SUMMARY:会议邀请")).encode(codec)
    first_char = "会".encode(codec)
    payload = payload.replace(first_char, first_char[:1] + b"\r\n\t" + first_char[1:])
    part = _leaf(payload, charset=charset)
    events = EmailClient(email_settings.incoming)._parse_email_data(part.as_bytes(), include_calendar=True)[
        "calendar_events"
    ]
    assert events == [CalendarEvent(summary="会议邀请")]


def test_legacy_charset_surrogates_do_not_hide_message_or_other_invites(email_settings):
    malformed = _leaf(_calendar(_event("SUMMARY:+2AA-")).encode("ascii"), charset="utf-7")
    good = _leaf(_calendar(_event("SUMMARY:Normal invite")))
    client = EmailClient(email_settings.incoming)
    read = client._parse_email_data(_message(malformed, good).as_bytes(), include_calendar=True)
    assert read["body"].splitlines() == ["The original body."]
    assert read["calendar_events"] == [CalendarEvent(summary="\ufffd"), CalendarEvent(summary="Normal invite")]


def test_string_payload_fallback_does_not_reencode_with_declared_charset(monkeypatch):
    part = _leaf(_calendar(_event("SUMMARY:会议邀请")))
    part.set_param("charset", "ascii")
    monkeypatch.setattr(
        part, "get_payload", lambda *, decode=False: None if decode else _calendar(_event("SUMMARY:会议邀请"))
    )
    assert [event for _, event in classic._calendar_part_events(part, include_meeting_urls=True)] == [
        CalendarEvent(summary="会议邀请")
    ]


@pytest.mark.parametrize("message_type", ["message/rfc822", "message/global", "message/partial"])
def test_multipart_and_encapsulated_messages_are_not_calendar_sources(email_settings, message_type):
    nested_message = EmailMessage()
    nested_message.set_type(message_type)
    nested_message.set_payload([_message(_leaf(_calendar(_event("UID:not-from-message"))))])
    nested_multipart = _message(_leaf(_calendar(_event("UID:not-from-multipart"))))
    nested_multipart.add_header("Content-Disposition", "attachment", filename="bundle.ics")
    direct = _leaf(_calendar(_event("UID:direct")))
    raw = _message(nested_message, nested_multipart, direct).as_bytes()
    client = EmailClient(email_settings.incoming)
    result = client._parse_email_data(raw, include_calendar=True)
    assert result["calendar_events"] == [CalendarEvent(uid="direct")]
    assert result["attachments"] == ["bundle.ics"]
    assert result["body"] == client._parse_email_data(raw)["body"]


def test_oversized_part_is_skipped_without_hiding_other_mime_parts(email_settings):
    limit = APPLICATION_LIMITS.calendar_part_bytes
    template = _calendar(_event("UID:large", "DESCRIPTION:{}"))
    at_limit = template.format("x" * (limit - len(template.format(""))))
    oversize = at_limit + "\n"
    good = _leaf(_calendar(_event("UID:small")))
    client = EmailClient(email_settings.incoming)
    for payload, expected in [(at_limit, ["large", "small"]), (oversize, ["small"])]:
        assert [
            event.uid
            for event in client._parse_email_data(_message(_leaf(payload), good).as_bytes(), include_calendar=True)[
                "calendar_events"
            ]
        ] == expected


def test_message_event_and_field_caps_preserve_order_and_distinct_long_uids(email_settings):
    limits = APPLICATION_LIMITS
    max_scalar = "x" * limits.calendar_scalar_chars
    attendee_count = limits.calendar_attendees
    url_count = limits.calendar_meeting_urls
    event_count = limits.calendar_events
    crowded = _event(
        f"UID:{max_scalar}first",
        f"SUMMARY:{max_scalar}extra",
        "DESCRIPTION:" + "d" * (limits.calendar_description_chars + 1),
        "URL:https://too-long.test/" + max_scalar,
        *(f"ATTENDEE:mailto:{i}@example.test" for i in range(attendee_count + 1)),
        *(f"CONFERENCE:https://events.test/{i}" for i in range(url_count + 1)),
    )
    next_part = _leaf(_calendar(_event(f"UID:{max_scalar}second"), *(_event(f"UID:{i}") for i in range(event_count))))
    first_part = _leaf(_calendar(crowded))
    events = EmailClient(email_settings.incoming)._parse_email_data(
        _message(first_part, next_part).as_bytes(), include_calendar=True
    )["calendar_events"]
    assert [event.uid for event in events] == [max_scalar, max_scalar, *(str(i) for i in range(event_count - 2))]
    first = events[0]
    assert first.summary == max_scalar
    assert len(first.description) == limits.calendar_description_chars
    assert first.description.endswith("...[TRUNCATED]")
    assert first.attendees == [f"{i}@example.test" for i in range(attendee_count)]
    assert first.meeting_urls == [f"https://events.test/{i}" for i in range(url_count)]


@pytest.mark.asyncio
@pytest.mark.parametrize("include_attachments", [False, True])
async def test_forward_source_never_parses_calendars(email_settings, mock_imap, monkeypatch, include_attachments):
    event = _calendar(_event("SUMMARY:Do not quote this event"))
    raw = _message(_leaf(event, name="invite.ics", disposition="attachment"), _leaf(event)).as_bytes()
    client = EmailClient(email_settings.incoming)
    monkeypatch.setattr(client, "_connect_imap", AsyncMock(return_value=mock_imap))
    fetched = [f"1 FETCH (UID 1 BODY[] {{{len(raw)}}}".encode(), raw, b")"]
    monkeypatch.setattr(client, "_fetch_email_with_formats", AsyncMock(return_value=fetched))
    parse = Mock(side_effect=AssertionError("forward must not parse calendars"))
    monkeypatch.setattr(classic, "parse_calendar_events", parse)
    source = await client.fetch_forward_source("1", include_attachments=include_attachments)
    parse.assert_not_called()
    assert "The original body." in source["body"]
    assert "Do not quote this event" not in source["body"]
    assert [part.get_filename() for part in source["parts"]] == (["invite.ics"] if include_attachments else [])
