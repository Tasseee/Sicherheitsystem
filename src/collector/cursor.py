"""Binary, restart-safe auth-log collector with byte-offset cursors (Phase 9)."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any, BinaryIO

from normalizer.ssh import parse_line
from normalizer.schema import MAX_LOG_LINE_LENGTH
from storage import phase9

MAX_LOG_LINE_BYTES = 64 * 1024
DEFAULT_MAX_BATCH_BYTES = 1024 * 1024
DEFAULT_MAX_BATCH_EVENTS = 1000
_DISCARD_CHUNK_BYTES = 64 * 1024
_CHECKPOINT_BYTES = 4096


class FileChangedDuringRead(RuntimeError):
    """The log file identity or committed bytes changed during a read."""


def default_rotation_candidates(path: str) -> list[str]:
    """The bounded MVP default: uncompressed siblings .1 through .10."""
    return [f"{path}.{number}" for number in range(1, 11)]


def _canonical_path(path: str) -> str:
    return os.path.normcase(os.path.realpath(os.path.abspath(path)))


def _identity_from_stat(stat_result: os.stat_result, path: str) -> tuple[dict[str, Any], bool]:
    inode = getattr(stat_result, "st_ino", 0)
    device = getattr(stat_result, "st_dev", 0)
    if inode not in (None, 0):
        return {"kind": "device-inode", "device": int(device), "inode": int(inode)}, True
    # This fallback is explicitly marked unreliable and cannot safely identify
    # renamed files on platforms that do not expose a stable file ID.
    return {
        "kind": "path-ctime-fallback",
        "path": _canonical_path(path),
        "ctime_ns": int(getattr(stat_result, "st_ctime_ns", int(stat_result.st_ctime * 1e9))),
    }, False


def _path_identity(path: str) -> tuple[dict[str, Any], bool, os.stat_result]:
    stat_result = os.stat(path)
    identity, reliable = _identity_from_stat(stat_result, path)
    return identity, reliable, stat_result


def _checkpoint_matches(path: str, generation: dict[str, Any]) -> bool:
    start = generation.get("checkpoint_start_offset")
    end = generation.get("checkpoint_end_offset")
    expected = generation.get("checkpoint_hash")
    if start is None and end is None and expected is None:
        return int(generation["byte_offset"]) == 0
    if start is None or end is None or expected is None or end <= start:
        return False
    try:
        with open(path, "rb") as handle:
            handle.seek(int(start))
            content = handle.read(int(end) - int(start))
    except OSError:
        return False
    return len(content) == int(end) - int(start) and hashlib.sha256(content).hexdigest() == expected


def _hash_checkpoint(
    handle: BinaryIO, new_offset: int
) -> tuple[int | None, int | None, str | None]:
    if new_offset <= 0:
        return None, None, None
    start = max(0, new_offset - _CHECKPOINT_BYTES)
    handle.seek(start)
    content = handle.read(new_offset - start)
    if len(content) != new_offset - start:
        raise FileChangedDuringRead("could not reread committed checkpoint range")
    return start, new_offset, hashlib.sha256(content).hexdigest()


def _read_batch(
    handle: BinaryIO,
    generation: dict[str, Any],
    *,
    max_batch_bytes: int,
    max_batch_events: int,
) -> dict[str, Any]:
    position = int(generation["byte_offset"])
    original_position = position
    discard_active = bool(generation["discard_active"])
    discard_start = generation["discard_start_offset"]
    records: list[dict[str, Any]] = []
    audit: list[dict[str, Any]] = []
    consumed = 0
    pending_partial = False
    checkpoint_line: tuple[int, int, str] | None = None

    handle.seek(position)
    while consumed < max_batch_bytes and len(records) < max_batch_events:
        remaining = max_batch_bytes - consumed
        if discard_active:
            read_size = min(_DISCARD_CHUNK_BYTES, remaining)
            if read_size <= 0:
                break
            chunk = handle.readline(read_size)
            if not chunk:
                break
            line_start = position
            position += len(chunk)
            consumed += len(chunk)
            if chunk.endswith(b"\n"):
                audit.append({
                    "event_type": "oversized_line_discarded",
                    "start_offset": int(discard_start),
                    "end_offset": position,
                    "details": {"reason": "line exceeded MAX_LOG_LINE_BYTES"},
                })
                checkpoint_line = (line_start, position, hashlib.sha256(chunk).hexdigest())
                discard_active = False
                discard_start = None
            continue

        # Do not start a line if the remaining batch allowance cannot hold
        # one complete maximum-length line plus its newline.
        if remaining < MAX_LOG_LINE_BYTES + 1:
            break

        line_start = position
        raw_line = handle.readline(MAX_LOG_LINE_BYTES + 1)
        if not raw_line:
            break
        consumed += len(raw_line)
        position += len(raw_line)

        if raw_line.endswith(b"\n"):
            if len(raw_line) > MAX_LOG_LINE_BYTES:
                audit.append({
                    "event_type": "oversized_line_discarded",
                    "start_offset": line_start,
                    "end_offset": position,
                    "details": {"reason": "line exceeded MAX_LOG_LINE_BYTES"},
                })
            else:
                line_hash = hashlib.sha256(raw_line).hexdigest()
                text_bytes = raw_line[:-1]
                if text_bytes.endswith(b"\r"):
                    text_bytes = text_bytes[:-1]
                decoded = text_bytes.decode("utf-8", errors="replace")
                event = parse_line(decoded, source="ssh")
                records.append({
                    "start_offset": line_start,
                    "end_offset": position,
                    "line_hash": line_hash,
                    "event": event,
                })
            checkpoint_line = (line_start, position, hashlib.sha256(raw_line).hexdigest())
            continue

        if len(raw_line) > MAX_LOG_LINE_BYTES:
            discard_active = True
            discard_start = line_start
            continue

        # A short, unterminated EOF line is left entirely uncommitted.
        position = line_start
        pending_partial = True
        break

    if position < original_position:
        raise RuntimeError("internal cursor regression")

    return {
        "records": records,
        "new_byte_offset": position,
        "discard_active": discard_active,
        "discard_start_offset": discard_start,
        "audit_entries": audit,
        "pending_partial": pending_partial,
        "advanced": position > original_position,
        "checkpoint_line": checkpoint_line,
        "bytes_consumed": consumed,
    }


def _ingest_generation(
    source_id: str,
    generation: dict[str, Any],
    path: str,
    *,
    max_batch_bytes: int,
    max_batch_events: int,
) -> dict[str, Any]:
    before_identity, _, before_stat = _path_identity(path)
    if before_identity != generation["file_identity"]:
        raise FileChangedDuringRead("path no longer identifies the expected file generation")

    with open(path, "rb") as handle:
        fd_stat = os.fstat(handle.fileno())
        fd_identity, _ = _identity_from_stat(fd_stat, path)
        path_identity, _, path_stat = _path_identity(path)
        if fd_identity != generation["file_identity"] or path_identity != fd_identity:
            raise FileChangedDuringRead("file was replaced while opening")
        if (
            int(generation["byte_offset"]) > 0
            and (
                int(fd_stat.st_size) < int(generation["byte_offset"])
                or not _checkpoint_matches(path, generation)
            )
        ):
            raise FileChangedDuringRead("committed file checkpoint changed")

        batch = _read_batch(
            handle, generation,
            max_batch_bytes=max_batch_bytes,
            max_batch_events=max_batch_events,
        )
        new_offset = int(batch["new_byte_offset"])
        checkpoint = _hash_checkpoint(handle, new_offset) if batch["advanced"] else (
            generation.get("checkpoint_start_offset"),
            generation.get("checkpoint_end_offset"),
            generation.get("checkpoint_hash"),
        )

        final_fd_stat = os.fstat(handle.fileno())
        final_path_identity, _, final_path_stat = _path_identity(path)
        if final_path_identity != fd_identity or int(final_fd_stat.st_size) < new_offset:
            raise FileChangedDuringRead("file changed while reading; batch not committed")

    if batch["advanced"] or batch["audit_entries"] or (
        batch["discard_active"] != bool(generation["discard_active"])
    ):
        result = phase9.commit_ingestion_batch(
            source_id=source_id,
            generation_id=generation["generation_id"],
            expected_cursor_version=int(generation["cursor_version"]),
            expected_byte_offset=int(generation["byte_offset"]),
            new_byte_offset=new_offset,
            records=batch["records"],
            discard_active=batch["discard_active"],
            discard_start_offset=batch["discard_start_offset"],
            checkpoint_start_offset=checkpoint[0],
            checkpoint_end_offset=checkpoint[1],
            checkpoint_hash=checkpoint[2],
            audit_entries=batch["audit_entries"],
        )
    else:
        result = {
            "event_ids": (),
            "inserted": 0,
            "reused": 0,
            "new_byte_offset": int(generation["byte_offset"]),
            "new_cursor_version": int(generation["cursor_version"]),
        }

    at_eof = new_offset >= int(final_fd_stat.st_size)
    incomplete_tail = batch["pending_partial"] or batch["discard_active"]
    return {
        **result,
        "path": path,
        "at_eof": at_eof,
        "incomplete_tail": incomplete_tail,
        "advanced": batch["advanced"],
        "bytes_consumed": batch["bytes_consumed"],
        "audit_count": len(batch["audit_entries"]),
    }


def _find_rotation_candidate(
    generation: dict[str, Any],
    candidates: list[str],
    active_path: str,
) -> tuple[str | None, str]:
    matches: list[str] = []
    active_canonical = _canonical_path(active_path)
    for candidate in candidates:
        if _canonical_path(candidate) == active_canonical:
            continue
        try:
            identity, _, _ = _path_identity(candidate)
        except OSError:
            continue
        if identity != generation["file_identity"]:
            continue
        if not _checkpoint_matches(candidate, generation):
            continue
        matches.append(candidate)
    if len(matches) == 1:
        return matches[0], "match"
    if not matches:
        return None, "not_found"
    return None, "ambiguous"


def collect_since_cursor(
    source_id: str,
    path: str,
    *,
    rotation_candidates: list[str] | None = None,
    max_batch_bytes: int = DEFAULT_MAX_BATCH_BYTES,
    max_batch_events: int = DEFAULT_MAX_BATCH_EVENTS,
) -> dict[str, Any]:
    """Ingests bounded complete log lines and resumes from a persistent byte cursor.

    The legacy snapshot API read_last_lines() is untouched. This function performs
    one bounded poll and can be called again after a restart or new log writes.
    """
    if not isinstance(source_id, str) or not source_id.strip():
        raise ValueError("source_id must be non-empty")
    if not isinstance(path, str) or not path:
        raise ValueError("path must be non-empty")
    if isinstance(max_batch_bytes, bool) or not isinstance(max_batch_bytes, int) or max_batch_bytes < MAX_LOG_LINE_BYTES + 1:
        raise ValueError("max_batch_bytes must hold at least one maximum-length line")
    if isinstance(max_batch_events, bool) or not isinstance(max_batch_events, int) or max_batch_events < 1:
        raise ValueError("max_batch_events must be positive")

    candidates = list(rotation_candidates) if rotation_candidates is not None else default_rotation_candidates(path)
    if any(not isinstance(item, str) or not item for item in candidates):
        raise ValueError("rotation candidate paths must be non-empty strings")
    phase9.register_log_source(source_id, path, candidates)
    source = phase9.get_log_source(source_id)
    assert source is not None

    active_path_exists = os.path.isfile(path)
    active_identity: dict[str, Any] | None = None
    active_reliable = False
    active_stat: os.stat_result | None = None
    if active_path_exists:
        active_identity, active_reliable, active_stat = _path_identity(path)

    active_generation_id = source.get("active_generation_id")
    active_generation = (
        phase9.get_generation(active_generation_id) if active_generation_id else None
    )

    if active_generation is not None and active_path_exists:
        if active_generation["file_identity"] != active_identity:
            phase9.set_generation_status(
                active_generation["generation_id"], "draining", reason="file_rotated"
            )
            active_generation = None
        elif (
            int(active_generation["byte_offset"]) > 0
            and (
                int(active_stat.st_size) < int(active_generation["byte_offset"])
                or not _checkpoint_matches(path, active_generation)
            )
        ):
            old_id = active_generation["generation_id"]
            phase9.set_generation_status(old_id, "lost", reason="copytruncate_detected")
            phase9.add_audit_entry(
                source_id, "copytruncate_detected", generation_id=old_id,
                start_offset=int(active_generation["byte_offset"]),
                details={"reason": "file size or committed checkpoint changed"},
            )
            active_generation = None

    if active_generation is None and active_path_exists:
        active_generation = phase9.create_generation(
            source_id, active_identity, active_reliable, path, status="active"
        )

    generation_results: list[dict[str, Any]] = []
    draining = phase9.list_generations(source_id, statuses=["draining"])
    for generation in draining:
        candidate, state = _find_rotation_candidate(generation, candidates, path)
        if candidate is None:
            phase9.set_generation_status(
                generation["generation_id"], "lost", reason=f"rotation_candidate_{state}"
            )
            phase9.add_audit_entry(
                source_id, "generation_lost", generation_id=generation["generation_id"],
                start_offset=int(generation["byte_offset"]),
                details={"reason": f"rotation_candidate_{state}"},
            )
            generation_results.append({
                "generation_id": generation["generation_id"], "status": "lost",
                "reason": state,
            })
            continue

        phase9.update_generation_path(generation["generation_id"], candidate)
        current_generation = phase9.get_generation(generation["generation_id"])
        assert current_generation is not None
        try:
            result = _ingest_generation(
                source_id, current_generation, candidate,
                max_batch_bytes=max_batch_bytes,
                max_batch_events=max_batch_events,
            )
        except FileChangedDuringRead as exc:
            phase9.set_generation_status(
                generation["generation_id"], "lost", reason="rotation_identity_changed"
            )
            phase9.add_audit_entry(
                source_id, "generation_lost", generation_id=generation["generation_id"],
                details={"reason": type(exc).__name__},
            )
            generation_results.append({
                "generation_id": generation["generation_id"], "status": "lost",
            })
            continue

        if result["at_eof"] and not result["advanced"] and not result["incomplete_tail"]:
            phase9.set_generation_status(
                generation["generation_id"], "closed", reason="drained_to_eof",
                final_byte_offset=int(result["new_byte_offset"]),
            )
            state = "closed"
        else:
            state = "draining"
        generation_results.append({
            "generation_id": generation["generation_id"], "status": state,
            "inserted": result["inserted"], "reused": result["reused"],
            "new_byte_offset": result["new_byte_offset"],
        })

    active_result = None
    source = phase9.get_log_source(source_id)
    active_generation_id = source.get("active_generation_id") if source else None
    active_generation = (
        phase9.get_generation(active_generation_id) if active_generation_id else None
    )
    if active_generation is not None and active_path_exists:
        try:
            active_result = _ingest_generation(
                source_id, active_generation, path,
                max_batch_bytes=max_batch_bytes,
                max_batch_events=max_batch_events,
            )
        except FileChangedDuringRead:
            # Leave the cursor untouched. The next poll performs generation/copytruncate recovery.
            active_result = {"deferred": True, "inserted": 0, "reused": 0}

    return {
        "source_id": source_id,
        "active_generation_id": active_generation_id,
        "active": active_result,
        "draining": generation_results,
    }
