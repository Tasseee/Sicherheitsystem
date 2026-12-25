"""Begrenztes Einlesen von Authentifizierungs-Logdateien."""
from __future__ import annotations
import logging
from collections import deque
from typing import TextIO
from normalizer.schema import MAX_LOG_LINE_LENGTH

logger = logging.getLogger(__name__)
_TRUNCATION_MARKER = "...[truncated]"
_READ_CHUNK = MAX_LOG_LINE_LENGTH + 2


def _iter_bounded_lines(handle: TextIO):
    """Liefert Zeilen bounded; überlange Zeilenreste werden in Chunks verworfen."""
    while True:
        line = handle.readline(_READ_CHUNK)
        if not line:
            return
        terminated = line.endswith("\n")
        raw = line.rstrip("\r\n")
        oversized = len(raw) > MAX_LOG_LINE_LENGTH or (not terminated and len(line) > MAX_LOG_LINE_LENGTH)
        if oversized:
            while line and not line.endswith("\n"):
                line = handle.readline(_READ_CHUNK)
            yield raw[: MAX_LOG_LINE_LENGTH - len(_TRUNCATION_MARKER)] + _TRUNCATION_MARKER
        else:
            yield raw


def read_last_lines(path: str, n: int) -> list[str]:
    """Liest die letzten n Zeilen mit begrenztem Speicher pro Zeile."""
    if n <= 0:
        return []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            return list(deque(_iter_bounded_lines(handle), maxlen=n))
    except FileNotFoundError:
        logger.warning("Log-Datei nicht gefunden: %s", path)
        return []
