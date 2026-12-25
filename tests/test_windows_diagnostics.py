"""Tests for safe, read-only Windows channel diagnostics."""
from __future__ import annotations

from pathlib import Path

from collector.diagnostics import inspect_windows_channels


def _write_config(path: Path) -> Path:
    path.write_text(
        "sources:\n"
        "  - source_id: security-main\n"
        "    channel: Security\n"
        "    enabled: true\n"
        "  - source_id: system-main\n"
        "    channel: System\n"
        "    enabled: true\n"
        "  - source_id: optional-powershell\n"
        "    channel: Microsoft-Windows-PowerShell/Operational\n"
        "    enabled: false\n",
        encoding="utf-8",
    )
    return path


def test_inspect_windows_channels_reports_each_enabled_source_without_writes(tmp_path):
    config = _write_config(tmp_path / "windows.yaml")
    calls = []

    def reader(channel, *, after_record_id, limit):
        calls.append((channel, after_record_id, limit))
        return [object()] if channel == "System" else []

    result = inspect_windows_channels(config, reader=reader)

    assert [item["channel"] for item in result] == ["Security", "System"]
    assert [item["status"] for item in result] == ["ok", "ok"]
    assert all(item[1:] == (None, 1) for item in calls)
    assert all("keine Datensätze" in item["detail"] for item in result[:1])
    assert "Datensatz" in result[1]["detail"]


def test_inspect_windows_channels_identifies_permission_denied(tmp_path):
    config = _write_config(tmp_path / "windows.yaml")

    def reader(channel, *, after_record_id, limit):
        if channel == "Security":
            raise RuntimeError("wevtutil query failed: Access is denied.")
        return [object()]

    result = inspect_windows_channels(config, reader=reader)

    assert result[0]["status"] == "permission_denied"
    assert result[0]["channel"] == "Security"
    assert "Leseberechtigung fehlt" in result[0]["detail"]
    assert result[1]["status"] == "ok"


def test_inspect_windows_channels_keeps_other_errors_visible(tmp_path):
    config = _write_config(tmp_path / "windows.yaml")

    def reader(channel, *, after_record_id, limit):
        raise RuntimeError("provider is unavailable")

    result = inspect_windows_channels(config, reader=reader)

    assert all(item["status"] == "error" for item in result)
    assert "RuntimeError" in result[0]["detail"]
