"""Tests for explicit, non-silent restricted Windows channel mode."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from collector.diagnostics import disable_unreadable_windows_channels


def _write_config(path: Path, *, collect_blocked_network_events: bool = False) -> Path:
    config = {
        "poll_interval_seconds": 10,
        "collect_blocked_network_events": collect_blocked_network_events,
        "sources": [
            {"source_id": "security-main", "channel": "Security", "enabled": True},
            {"source_id": "system-main", "channel": "System", "enabled": True},
        ],
    }
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return path


def test_restricted_mode_disables_only_permission_denied_channel_and_keeps_backup(tmp_path):
    path = _write_config(tmp_path / "windows.yaml", collect_blocked_network_events=True)
    original = path.read_text(encoding="utf-8")

    def reader(channel, *, after_record_id, limit):
        if channel == "Security":
            raise RuntimeError("wevtutil query failed: Access is denied.")
        return [object()]

    result = disable_unreadable_windows_channels(path, reader=reader)

    saved = yaml.safe_load(path.read_text(encoding="utf-8"))
    backup = Path(result["backup_path"])
    assert result["disabled_channels"] == ["Security"]
    assert result["remaining_channels"] == ["System"]
    assert backup.read_text(encoding="utf-8") == original
    assert saved["sources"][0]["enabled"] is False
    assert saved["sources"][1]["enabled"] is True
    assert saved["collect_blocked_network_events"] is False
    assert result["blocked_network_events_were_disabled"] is True


def test_restricted_mode_refuses_when_no_channel_remains(tmp_path):
    path = _write_config(tmp_path / "windows.yaml")
    original = path.read_text(encoding="utf-8")

    def reader(channel, *, after_record_id, limit):
        raise PermissionError("Access is denied.")

    with pytest.raises(ValueError, match="at least one Windows Event Log source"):
        disable_unreadable_windows_channels(path, reader=reader)

    assert path.read_text(encoding="utf-8") == original
    assert not list(tmp_path.glob("windows.yaml.backup-*"))


def test_restricted_mode_refuses_generic_provider_errors_without_changes(tmp_path):
    path = _write_config(tmp_path / "windows.yaml")
    original = path.read_text(encoding="utf-8")

    def reader(channel, *, after_record_id, limit):
        if channel == "Security":
            raise PermissionError("Access is denied.")
        raise RuntimeError("provider is unavailable")

    with pytest.raises(RuntimeError, match="Nicht nur Berechtigungsfehler"):
        disable_unreadable_windows_channels(path, reader=reader)

    assert path.read_text(encoding="utf-8") == original
    assert not list(tmp_path.glob("windows.yaml.backup-*"))


def test_restricted_mode_does_not_change_config_when_no_permission_error(tmp_path):
    path = _write_config(tmp_path / "windows.yaml")
    original = path.read_text(encoding="utf-8")

    with pytest.raises(RuntimeError, match="kein reiner Berechtigungsfehler"):
        disable_unreadable_windows_channels(
            path,
            reader=lambda channel, *, after_record_id, limit: [],
        )

    assert path.read_text(encoding="utf-8") == original
    assert not list(tmp_path.glob("windows.yaml.backup-*"))
