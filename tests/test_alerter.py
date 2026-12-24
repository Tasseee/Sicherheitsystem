"""Tests für Telegram-Formatierung und Credential-Verhalten."""

from normalizer.schema import Finding
from alerter.telegram import format_finding, send_finding


def test_format_finding():
    finding = Finding(
        rule_id="ssh_bruteforce",
        detected_at="2025-12-25T14:04:00+00:00",
        severity="high",
        description="Bruteforce",
        event_count=5,
    )
    text = format_finding(finding)
    assert "HIGH" in text
    assert "ssh_bruteforce" in text
    assert "5" in text


def test_send_without_credentials_returns_false(monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    finding = Finding(
        rule_id="x",
        detected_at="2025-12-25T14:04:00+00:00",
        severity="low",
        description="d",
        event_count=1,
    )
    assert send_finding(finding) is False
