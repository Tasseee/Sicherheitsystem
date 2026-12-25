"""Read-only local diagnostics for configured Windows Event Log channels."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable

from collector.windows_eventlog import query_event_records
from collector.windows_service import DEFAULT_CONFIG, load_windows_config


def _is_permission_error(exc: Exception) -> bool:
    message = str(exc).casefold()
    markers = (
        "access is denied",
        "zugriff verweigert",
        "access denied",
        "winerror 5",
        "error=5",
        "fehler 5",
    )
    return isinstance(exc, PermissionError) or any(marker in message for marker in markers)


def inspect_windows_channels(
    config_path: str | Path = DEFAULT_CONFIG,
    *,
    reader: Callable[..., list[Any]] | None = None,
) -> list[dict[str, str]]:
    """Check one record from each enabled channel without storing data or moving cursors.

    The query is read-only. It deliberately does not initialize the database, register
    sources, or advance collector cursors.
    """
    config = load_windows_config(config_path)
    read = reader or query_event_records
    results: list[dict[str, str]] = []

    for source in config["sources"]:
        channel = source["channel"]
        try:
            records = read(channel, after_record_id=None, limit=1)
        except Exception as exc:
            permission_denied = _is_permission_error(exc)
            results.append({
                "source_id": source["source_id"],
                "channel": channel,
                "status": "permission_denied" if permission_denied else "error",
                "detail": (
                    "Leseberechtigung fehlt. Es wurde nichts geändert."
                    if permission_denied
                    else f"{type(exc).__name__}: {str(exc).replace(chr(13), ' ').replace(chr(10), ' ')[:240]}"
                ),
            })
        else:
            results.append({
                "source_id": source["source_id"],
                "channel": channel,
                "status": "ok",
                "detail": (
                    "Kanal ist lesbar; ein aktueller Datensatz wurde gefunden."
                    if records
                    else "Kanal ist lesbar; aktuell sind keine Datensätze vorhanden."
                ),
            })

    return results


def windows_diagnostics_supported() -> bool:
    """Return whether this process can query local Windows Event Logs."""
    return os.name == "nt"
