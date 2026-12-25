"""Read-only local diagnostics for configured Windows Event Log channels."""
from __future__ import annotations

import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import yaml

from collector.windows_eventlog import query_event_records
from collector.windows_service import DEFAULT_CONFIG, load_windows_config, validate_windows_config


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

def disable_unreadable_windows_channels(
    config_path: str | Path = DEFAULT_CONFIG,
    *,
    reader: Callable[..., list[Any]] | None = None,
) -> dict[str, Any]:
    """Disable only permission-denied channels after an explicit caller opt-in.

    The caller must obtain user confirmation before invoking this function.
    Generic provider/configuration errors are never translated into disabled
    channels. The original YAML is preserved in a timestamped backup and the
    new configuration is atomically replaced only after validation.
    """
    path = Path(config_path).expanduser().resolve()
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError:
        raise
    except yaml.YAMLError as exc:
        raise ValueError(f"Windows-Konfiguration ist ungültig: {path}") from exc

    validate_windows_config(raw)
    results = inspect_windows_channels(path, reader=reader)
    other_errors = [item for item in results if item["status"] == "error"]
    if other_errors:
        names = ", ".join(item["channel"] for item in other_errors)
        raise RuntimeError(
            f"Nicht nur Berechtigungsfehler gefunden ({names}). "
            "Es wurde keine Konfiguration geändert."
        )

    blocked = {
        item["channel"]
        for item in results
        if item["status"] == "permission_denied"
    }
    if not blocked:
        raise RuntimeError(
            "Es wurde kein reiner Berechtigungsfehler gefunden. "
            "Es wurde keine Konfiguration geändert."
        )

    sources = raw.get("sources")
    disabled = []
    for source in sources:
        if source.get("enabled", True) and source.get("channel") in blocked:
            source["enabled"] = False
            disabled.append(source["channel"])

    if not disabled:
        raise RuntimeError("Es gibt keine aktiven, blockierten Quellen zum Deaktivieren.")

    # Blocked-network collection depends on Security-channel access.
    blocked_network_was_enabled = raw.get("collect_blocked_network_events", False)
    if "Security" in blocked and blocked_network_was_enabled:
        raw["collect_blocked_network_events"] = False

    remaining = validate_windows_config(raw)["sources"]
    backup_stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup_path = Path(f"{path}.backup-{backup_stamp}")
    descriptor = None
    temporary_path: Path | None = None
    try:
        # Keep a recoverable copy before the atomic replacement.
        shutil.copy2(path, backup_path)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{path.name}.",
            suffix=".tmp",
            dir=path.parent,
        )
        temporary_path = Path(temporary_name)
        serialized = yaml.safe_dump(raw, allow_unicode=True, sort_keys=False)
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\\n") as handle:
            descriptor = None
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, path)
        temporary_path = None
    except Exception:
        if backup_path.exists():
            try:
                backup_path.unlink()
            except OSError:
                pass
        raise
    finally:
        if descriptor is not None:
            os.close(descriptor)
        if temporary_path is not None:
            try:
                temporary_path.unlink()
            except OSError:
                pass

    return {
        "disabled_channels": sorted(set(disabled)),
        "remaining_channels": [item["channel"] for item in remaining],
        "backup_path": str(backup_path),
        "collect_blocked_network_events": bool(
            raw.get("collect_blocked_network_events", False)
        ),
        "blocked_network_events_were_disabled": bool(
            "Security" in blocked and blocked_network_was_enabled
        ),
    }
