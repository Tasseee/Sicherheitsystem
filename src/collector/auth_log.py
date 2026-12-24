"""Collector-Hilfsfunktionen für Authentifizierungs-Logdateien."""

from __future__ import annotations

import logging
from collections import deque

logger = logging.getLogger(__name__)


def read_last_lines(path: str, n: int) -> list[str]:
    """Liest die letzten n Zeilen; behält nur n Zeilen im Speicher."""
    if n <= 0:
        return []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            return [line.rstrip("\r\n") for line in deque(handle, maxlen=n)]
    except FileNotFoundError:
        logger.warning("Log-Datei nicht gefunden: %s", path)
        return []
