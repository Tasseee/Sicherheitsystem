"""Telegram-Alerter für Mini-SOC-Findings."""

from __future__ import annotations

import html
import json
import logging
import os
import urllib.parse
import urllib.request
from urllib.error import HTTPError, URLError
from typing import Optional

from normalizer.schema import Finding

logger = logging.getLogger(__name__)


def _api_url(token: str, method: str) -> str:
    return f"https://api.telegram.org/bot{token}/{method}"


def format_finding(finding: Finding) -> str:
    """Formatiert dynamische Inhalte HTML-escaped für Telegram."""
    return (
        f"🚨 <b>{html.escape(finding.severity.upper())}</b> — "
        f"{html.escape(finding.rule_id)}\n"
        f"{html.escape(finding.description)}\n"
        f"Events: {finding.event_count} · {html.escape(finding.detected_at)}"
    )


def send_finding(
    finding: Finding,
    token: Optional[str] = None,
    chat_id: Optional[str] = None,
    timeout: int = 10,
) -> bool:
    """Sendet ein Finding via Telegram Bot API; Secrets werden nicht geloggt."""
    token = token or os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = chat_id or os.environ.get("TELEGRAM_CHAT_ID", "")
    if not token or not chat_id or timeout <= 0:
        return False

    payload = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": format_finding(finding),
        "parse_mode": "HTML",
    }).encode("utf-8")
    try:
        request = urllib.request.Request(_api_url(token, "sendMessage"), data=payload)
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
            return response.status == 200 and body.get("ok") is True
    except HTTPError as exc:
        logger.warning("Telegram-Zustellung fehlgeschlagen (HTTP %s)", exc.code)
    except URLError:
        logger.warning("Telegram-Zustellung wegen Netzwerkfehler fehlgeschlagen")
    except Exception as exc:
        logger.warning("Telegram-Zustellung fehlgeschlagen (%s)", type(exc).__name__)
    return False
