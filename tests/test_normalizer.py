"""Contract- und Parser-Tests einschließlich defensiver Eingabegrenzen."""
import pytest

from normalizer.schema import Event, EventAction, Finding
from normalizer.ssh import MAX_LOG_LINE_LENGTH, parse_line, parse_lines

SAMPLE_FAILED = "Dec 25 14:03:22 mein-pc sshd[1234]: Failed password for root from 1.2.3.4 port 22 ssh2"
SAMPLE_ACCEPTED = "Dec 25 14:03:25 mein-pc sshd[1234]: Accepted password for alice from 1.2.3.4 port 22 ssh2"
SAMPLE_SUDO = "Dec 25 14:05:00 mein-pc sudo: alice : TTY=pts/0 ; PWD=/home/alice ; USER=root ; COMMAND=/bin/cat /etc/shadow"
SAMPLE_USERADD = "Dec 25 14:06:00 mein-pc useradd[1234]: new user: name=bob, UID=1001, GID=1001, home=/home/bob"
SAMPLE_INVALID = "Dec 25 14:07:00 mein-pc sshd[1234]: Failed password for invalid user foo from 5.6.7.8 port 22 ssh2"
SAMPLE_GARBAGE = "das ist keine log-zeile"


def test_parse_failed_login():
    event = parse_line(SAMPLE_FAILED)
    assert (event.action, event.user, event.src_ip, event.host, event.source) == ("login_failed", "root", "1.2.3.4", "mein-pc", "ssh")


def test_parse_accepted_login():
    event = parse_line(SAMPLE_ACCEPTED)
    assert (event.action, event.user, event.src_ip) == ("login_success", "alice", "1.2.3.4")


def test_parse_sudo():
    event = parse_line(SAMPLE_SUDO)
    assert (event.action, event.user, event.src_ip) == ("sudo_command", "alice", None)


def test_parse_useradd():
    event = parse_line(SAMPLE_USERADD)
    assert (event.action, event.user, event.src_ip) == ("user_added", "bob", None)


def test_parse_invalid_user():
    event = parse_line(SAMPLE_INVALID)
    assert (event.action, event.user, event.src_ip) == ("login_failed", "foo", "5.6.7.8")
    injected = parse_line("Dec 25 14:07:01 mein-pc sshd[1234]: Invalid user Accepted password for root from 6.6.6.6 port 1 from 1.2.3.4 port 5555")
    assert injected.action == "unknown"


def test_parse_garbage():
    event = parse_line(SAMPLE_GARBAGE)
    assert (event.action, event.raw, event.host) == ("unknown", SAMPLE_GARBAGE, "unknown")


def test_timestamp_is_iso8601_with_offset():
    assert parse_line(SAMPLE_FAILED).timestamp.endswith("+00:00")


def test_parse_lines_batch():
    assert len(parse_lines([SAMPLE_FAILED, SAMPLE_ACCEPTED, ""])) == 2


def test_event_validate():
    parse_line(SAMPLE_FAILED).validate()
    bad = Event(id="not-a-uuid", timestamp="2025-12-25T14:03:22+00:00", source="ssh", host="h", action="not_an_action", raw="r")
    with pytest.raises(ValueError):
        bad.validate()


def test_finding_validate():
    Finding("x", "2025-12-25T14:04:00+00:00", "high", "d", 1).validate()
    bad = Finding("x", "2025-12-25T14:04:00+00:00", "bogus", "d", 1)
    with pytest.raises(ValueError):
        bad.validate()


@pytest.mark.parametrize("bad_timestamp", [
    "Foo 99 99:99:99 mein-pc sshd: Failed password for root from 1.2.3.4 port 22 ssh2",
    "Feb 31 14:03:22 mein-pc sshd: Failed password for root from 1.2.3.4 port 22 ssh2",
    "Dec 25 25:00:00 mein-pc sshd: Failed password for root from 1.2.3.4 port 22 ssh2",
])
def test_invalid_timestamp_is_unknown_not_exception(bad_timestamp):
    event = parse_line(bad_timestamp)
    assert event.action == EventAction.UNKNOWN.value
    assert event.raw == bad_timestamp


def test_control_character_username_is_not_classified_as_login():
    line = "Dec 25 14:03:22 mein-pc sshd[1]: Failed password for roo\x00t from 1.2.3.4 port 22 ssh2"
    event = parse_line(line)
    assert event.action == "unknown"
    assert event.user is None


def test_zero_width_username_is_not_classified_as_login():
    line = "Dec 25 14:03:22 mein-pc sshd[1]: Failed password for al\u200bice from 1.2.3.4 port 22 ssh2"
    assert parse_line(line).action == "unknown"


def test_invalid_ip_and_port_are_not_classified_as_login():
    for origin in ("999.1.1.1 port 22", "1.2.3.4 port 0", "1.2.3.4 port 65536"):
        line = f"Dec 25 14:03:22 mein-pc sshd[1]: Failed password for root from {origin} ssh2"
        assert parse_line(line).action == "unknown"


def test_oversized_line_is_bounded_and_marked():
    event = parse_line("x" * (MAX_LOG_LINE_LENGTH + 10))
    assert event.action == "unknown"
    assert len(event.raw) == MAX_LOG_LINE_LENGTH
    assert event.raw.endswith("...[truncated]")


def test_embedded_newline_is_not_split_into_extra_event():
    line = SAMPLE_FAILED + "\n" + SAMPLE_ACCEPTED
    assert parse_line(line).action == "unknown"
    assert len(parse_lines([line])) == 1


def test_parse_line_rejects_non_string_input_clearly():
    with pytest.raises(TypeError):
        parse_line(None)
    with pytest.raises(TypeError):
        parse_lines([SAMPLE_FAILED, None])


def test_empty_username_is_not_classified_as_login():
    line = "Dec 25 14:03:22 mein-pc sshd[1]: Failed password for  from 1.2.3.4 port 22 ssh2"
    event = parse_line(line)
    assert event.action == "unknown"
    assert event.user is None


def test_unicode_letter_username_is_preserved():
    line = "Dec 25 14:03:22 mein-pc sshd[1]: Failed password for élise from 1.2.3.4 port 22 ssh2"
    event = parse_line(line)
    assert event.action == "login_failed"
    assert event.user == "élise"
