"""Tests für das begrenzte Lesen von Authentifizierungslogs."""
import logging
from collector.auth_log import read_last_lines
from normalizer.schema import MAX_LOG_LINE_LENGTH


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


def test_read_last_lines_bounds_single_huge_line_and_continues(tmp_path):
    log = tmp_path / "auth.log"
    log.write_text("x" * (MAX_LOG_LINE_LENGTH * 20) + "\nnormal line\n", encoding="utf-8")
    result = read_last_lines(str(log), 2)
    assert len(result) == 2
    assert len(result[0]) == MAX_LOG_LINE_LENGTH
    assert result[0].endswith("...[truncated]")
    assert result[1] == "normal line"


def test_read_last_lines_keeps_exact_maximum_length(tmp_path):
    log = tmp_path / "auth.log"
    exact = "x" * MAX_LOG_LINE_LENGTH
    log.write_text(exact + "\n", encoding="utf-8")
    assert read_last_lines(str(log), 1) == [exact]
