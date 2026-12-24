"""Contract- und Parser-Tests für den Normalizer."""

import pytest

from normalizer.schema import Event, EventAction, Finding
from normalizer.ssh import parse_line, parse_lines

SAMPLE_FAILED = "Dec 25 14:03:22 mein-pc sshd[1234]: Failed password for root from 1.2.3.4 port 22 ssh2"
SAMPLE_ACCEPTED = "Dec 25 14:03:25 mein-pc sshd[1234]: Accepted password for alice from 1.2.3.4 port 22 ssh2"
SAMPLE_SUDO = "Dec 25 14:05:00 mein-pc sudo: alice : TTY=pts/0 ; PWD=/home/alice ; USER=root ; COMMAND=/bin/cat /etc/shadow"
SAMPLE_USERADD = "Dec 25 14:06:00 mein-pc useradd[1234]: new user: name=bob, UID=1001, GID=1001, home=/home/bob"
SAMPLE_INVALID = "Dec 25 14:07:00 mein-pc sshd[1234]: Failed password for invalid user foo from 5.6.7.8 port 22 ssh2"
SAMPLE_GARBAGE = "das ist keine log-zeile"


def test_parse_failed_login():
    event = parse_line(SAMPLE_FAILED)
    assert event.action == EventAction.LOGIN_FAILED.value
    assert event.user == "root"
    assert event.src_ip == "1.2.3.4"
    assert event.host == "mein-pc"
    assert event.source == "ssh"


def test_parse_accepted_login():
    event = parse_line(SAMPLE_ACCEPTED)
    assert event.action == EventAction.LOGIN_SUCCESS.value
    assert event.user == "alice"
    assert event.src_ip == "1.2.3.4"


def test_parse_sudo():
    event = parse_line(SAMPLE_SUDO)
    assert event.action == EventAction.SUDO_COMMAND.value
    assert event.user == "alice"
    assert event.src_ip is None


def test_parse_useradd():
    event = parse_line(SAMPLE_USERADD)
    assert event.action == EventAction.USER_ADDED.value
    assert event.user == "bob"
    assert event.src_ip is None


def test_parse_invalid_user():
    event = parse_line(SAMPLE_INVALID)
    assert event.action == EventAction.LOGIN_FAILED.value
    assert event.user == "foo"
    assert event.src_ip == "5.6.7.8"

    injected = parse_line(
        "Dec 25 14:07:01 mein-pc sshd[1234]: "
        "Invalid user Accepted password for root from 6.6.6.6 port 1 "
        "from 1.2.3.4 port 5555"
    )
    assert injected.action == EventAction.UNKNOWN.value


def test_parse_garbage():
    event = parse_line(SAMPLE_GARBAGE)
    assert event.action == EventAction.UNKNOWN.value
    assert event.raw == SAMPLE_GARBAGE
    assert event.host == "unknown"


def test_timestamp_is_iso8601_with_offset():
    event = parse_line(SAMPLE_FAILED)
    assert "T" in event.timestamp
    assert event.timestamp.endswith("+00:00")


def test_parse_lines_batch():
    events = parse_lines([SAMPLE_FAILED, SAMPLE_ACCEPTED, ""])
    assert len(events) == 2


def test_event_validate():
    parse_line(SAMPLE_FAILED).validate()
    bad = Event(
        id="not-a-uuid",
        timestamp="2025-12-25T14:03:22+00:00",
        source="ssh",
        host="h",
        action="not_an_action",
        raw="r",
    )
    with pytest.raises(ValueError):
        bad.validate()


def test_finding_validate():
    Finding(
        rule_id="x",
        detected_at="2025-12-25T14:04:00+00:00",
        severity="high",
        description="d",
        event_count=1,
    ).validate()
    bad = Finding(
        rule_id="x",
        detected_at="2025-12-25T14:04:00+00:00",
        severity="bogus",
        description="d",
        event_count=1,
    )
    with pytest.raises(ValueError):
        bad.validate()
