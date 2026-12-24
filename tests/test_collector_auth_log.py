"""Tests für das Tail-Lesen von Authentifizierungslogs."""

import logging

from collector.auth_log import read_last_lines


def test_read_last_lines_returns_last_n(tmp_path):
    log = tmp_path / "auth.log"
    log.write_text("line1\nline2\nline3\nline4\nline5\n", encoding="utf-8")
    assert read_last_lines(str(log), 3) == ["line3", "line4", "line5"]


def test_read_last_lines_fewer_than_n(tmp_path):
    log = tmp_path / "auth.log"
    log.write_text("only\ntwo\n", encoding="utf-8")
    assert read_last_lines(str(log), 10) == ["only", "two"]


def test_read_last_lines_file_not_found(tmp_path, caplog):
    with caplog.at_level(logging.WARNING):
        result = read_last_lines(str(tmp_path / "missing.log"), 5)
    assert result == []
    assert any("nicht gefunden" in record.getMessage() for record in caplog.records)


def test_read_last_lines_zero_and_negative(tmp_path):
    log = tmp_path / "auth.log"
    log.write_text("a\nb\n", encoding="utf-8")
    assert read_last_lines(str(log), 0) == []
    assert read_last_lines(str(log), -1) == []
