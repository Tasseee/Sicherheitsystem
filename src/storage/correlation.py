"""Storage boundary for Phase-9 event-time correlation and occurrence persistence."""
from __future__ import annotations

import hashlib
import re
import sqlite3
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping

from normalizer.schema import Finding
from storage import db

DEFAULT_MAX_EVENTS = 100_000
MAX_FINDING_CANDIDATES = 10_000
MAX_EVIDENCE_PER_CANDIDATE = 10_000
MAX_EVIDENCE_LINKS_PER_RUN = 1_000_000
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class CorrelationStorageCapacityError(RuntimeError):
    """The full requested time range exceeds the configured event capacity."""


class CorrelationPersistenceError(RuntimeError):
    """A FindingCandidate conflicts with an existing persisted occurrence."""


def get_events_for_correlation(
    start_epoch_us: int,
    end_epoch_us: int,
    max_events: int = DEFAULT_MAX_EVENTS,
) -> list[dict[str, Any]]:
    """Read the complete [start,end) range in one stable SQLite read snapshot.

    max_events applies globally across all hosts and all sources. A range that
    exceeds the limit is rejected before returning any event; no LIMIT-based
    truncation or lookback loss is possible.
    """
    for name, value in (
        ("start_epoch_us", start_epoch_us),
        ("end_epoch_us", end_epoch_us),
        ("max_events", max_events),
    ):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{name} must be an integer")
    if end_epoch_us <= start_epoch_us:
        raise ValueError("end_epoch_us must be greater than start_epoch_us")
    if max_events < 1:
        raise ValueError("max_events must be positive")

    with db._get_conn() as connection:
        try:
            # Explicit BEGIN pins a read snapshot on the first SELECT. COUNT
            # and row retrieval below therefore observe the same DB state.
            connection.execute("BEGIN")
            count = int(connection.execute(
                """SELECT COUNT(*) FROM events
                   WHERE timestamp_us >= ? AND timestamp_us < ?""",
                (start_epoch_us, end_epoch_us),
            ).fetchone()[0])
            if count > max_events:
                raise CorrelationStorageCapacityError(
                    f"correlation range contains {count} events; global limit is {max_events}"
                )
            rows = connection.execute(
                """SELECT id, timestamp, source, host, user, src_ip, action, raw, timestamp_us
                   FROM events
                   WHERE timestamp_us >= ? AND timestamp_us < ?
                   ORDER BY timestamp_us ASC, id ASC""",
                (start_epoch_us, end_epoch_us),
            ).fetchall()
            if len(rows) != count:
                # A stable SQLite snapshot should make this impossible. Keep
                # the boundary fail-closed if the storage behavior changes.
                raise RuntimeError("correlation count/select snapshot mismatch")
            connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise

    return [
        {
            "event": {
                "id": row["id"],
                "timestamp": row["timestamp"],
                "source": row["source"],
                "host": row["host"],
                "user": row["user"],
                "src_ip": row["src_ip"],
                "action": row["action"],
                "raw": row["raw"],
            },
            "timestamp_us": int(row["timestamp_us"]),
        }
        for row in rows
    ]


def _candidate_fields(candidate: Any) -> dict[str, Any]:
    try:
        finding = candidate.finding
        occurrence_key = candidate.occurrence_key
        evidence_ids = tuple(candidate.evidence_event_ids)
        fingerprint = candidate.evidence_fingerprint
        trigger_id = candidate.trigger_event_id
    except AttributeError as exc:
        raise TypeError("candidate is not a Phase-9 FindingCandidate") from exc

    if not isinstance(finding, Finding):
        raise TypeError("candidate.finding must be a Finding")
    finding.validate()
    if not isinstance(occurrence_key, str) or not _SHA256_RE.fullmatch(occurrence_key):
        raise ValueError("occurrence_key must be a full lowercase SHA-256 digest")
    if not isinstance(fingerprint, str) or not _SHA256_RE.fullmatch(fingerprint):
        raise ValueError("evidence_fingerprint must be a full lowercase SHA-256 digest")
    if not isinstance(trigger_id, str) or not trigger_id:
        raise ValueError("trigger_event_id must be non-empty")
    if (
        not evidence_ids
        or any(not isinstance(value, str) or not value for value in evidence_ids)
        or tuple(sorted(set(evidence_ids))) != evidence_ids
    ):
        raise ValueError("evidence_event_ids must be a sorted unique tuple of IDs")
    if trigger_id not in evidence_ids:
        raise ValueError("evidence_event_ids must include the trigger event")
    if len(evidence_ids) > MAX_EVIDENCE_PER_CANDIDATE:
        raise CorrelationStorageCapacityError(
            f"evidence links per candidate exceed {MAX_EVIDENCE_PER_CANDIDATE}"
        )
    if finding.event_count != len(evidence_ids):
        raise ValueError("finding.event_count must equal the number of evidence IDs")

    # Verify the fingerprint at the storage boundary too. This prevents a caller
    # from persisting a candidate whose key/fingerprint do not match its links.
    expected = hashlib.sha256(
        __import__("json").dumps(
            evidence_ids, ensure_ascii=False, sort_keys=True,
            separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()
    if fingerprint != expected:
        raise ValueError("evidence_fingerprint does not match the canonical evidence IDs")

    detected_at = db._utc_iso(finding.detected_at, "detected_at")
    return {
        "finding": finding,
        "occurrence_key": occurrence_key,
        "evidence_ids": evidence_ids,
        "fingerprint": fingerprint,
        "trigger_id": trigger_id,
        "detected_at": detected_at,
    }


def persist_finding_candidates(candidates: Iterable[Any]) -> dict[str, int]:
    """Atomically insert or update Finding, occurrence and all evidence links.

    A changed evidence fingerprint replaces the complete link set in the same
    transaction as the Finding count and occurrence fingerprint update.
    """
    unique: dict[str, dict[str, Any]] = {}
    total_evidence_links = 0
    for candidate in candidates:
        item = _candidate_fields(candidate)
        existing = unique.get(item["occurrence_key"])
        if existing is not None:
            if (
                existing["fingerprint"] != item["fingerprint"]
                or existing["evidence_ids"] != item["evidence_ids"]
                or existing["trigger_id"] != item["trigger_id"]
            ):
                raise CorrelationPersistenceError(
                    "same occurrence_key has conflicting candidates in one run"
                )
            continue
        unique[item["occurrence_key"]] = item
        total_evidence_links += len(item["evidence_ids"])
        if len(unique) > MAX_FINDING_CANDIDATES:
            raise CorrelationStorageCapacityError(
                f"finding candidates exceed {MAX_FINDING_CANDIDATES}"
            )
        if total_evidence_links > MAX_EVIDENCE_LINKS_PER_RUN:
            raise CorrelationStorageCapacityError(
                f"evidence links exceed {MAX_EVIDENCE_LINKS_PER_RUN}"
            )

    if not unique:
        return {"created": 0, "updated": 0, "unchanged": 0}

    created = updated = unchanged = 0
    now = datetime.now(timezone.utc).isoformat()

    with db._get_conn() as connection:
        try:
            connection.execute("BEGIN IMMEDIATE")
            for occurrence_key in sorted(unique):
                item = unique[occurrence_key]
                finding: Finding = item["finding"]
                existing = connection.execute(
                    """SELECT occurrence_key, finding_id, rule_id,
                              trigger_event_id, evidence_fingerprint
                       FROM finding_occurrences WHERE occurrence_key=?""",
                    (occurrence_key,),
                ).fetchone()

                if existing is None:
                    insert = connection.execute(
                        """INSERT INTO findings
                           (rule_id, detected_at, severity, description, event_count)
                           VALUES (?, ?, ?, ?, ?)""",
                        (
                            finding.rule_id, item["detected_at"], finding.severity,
                            finding.description, finding.event_count,
                        ),
                    )
                    finding_id = int(insert.lastrowid)
                    connection.execute(
                        """INSERT INTO finding_occurrences
                           (occurrence_key, finding_id, rule_id, trigger_event_id,
                            evidence_fingerprint, first_detected_at, updated_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?)""",
                        (
                            occurrence_key, finding_id, finding.rule_id,
                            item["trigger_id"], item["fingerprint"],
                            item["detected_at"], now,
                        ),
                    )
                    connection.executemany(
                        """INSERT INTO finding_events (occurrence_key, event_id)
                           VALUES (?, ?)""",
                        [(occurrence_key, event_id) for event_id in item["evidence_ids"]],
                    )
                    created += 1
                    continue

                if (
                    existing["rule_id"] != finding.rule_id
                    or existing["trigger_event_id"] != item["trigger_id"]
                ):
                    raise CorrelationPersistenceError(
                        "occurrence_key maps to a different rule or trigger"
                    )
                if existing["evidence_fingerprint"] == item["fingerprint"]:
                    unchanged += 1
                    continue

                finding_id = int(existing["finding_id"])
                # All three operations plus all link inserts are inside this
                # one IMMEDIATE transaction. A fault after DELETE restores the
                # old links, fingerprint and count on rollback.
                connection.execute(
                    "DELETE FROM finding_events WHERE occurrence_key=?",
                    (occurrence_key,),
                )
                connection.executemany(
                    """INSERT INTO finding_events (occurrence_key, event_id)
                       VALUES (?, ?)""",
                    [(occurrence_key, event_id) for event_id in item["evidence_ids"]],
                )
                connection.execute(
                    """UPDATE findings
                       SET severity=?, description=?, event_count=?
                       WHERE id=?""",
                    (
                        finding.severity, finding.description,
                        finding.event_count, finding_id,
                    ),
                )
                connection.execute(
                    """UPDATE finding_occurrences
                       SET evidence_fingerprint=?, updated_at=?
                       WHERE occurrence_key=?""",
                    (item["fingerprint"], now, occurrence_key),
                )
                updated += 1

            connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise

    return {"created": created, "updated": updated, "unchanged": unchanged}


def get_finding_occurrence(occurrence_key: str) -> dict[str, Any] | None:
    with db._get_conn() as connection:
        row = connection.execute(
            """SELECT o.occurrence_key, o.finding_id, o.rule_id, o.trigger_event_id,
                      o.evidence_fingerprint, o.first_detected_at, o.updated_at,
                      f.detected_at, f.severity, f.description, f.event_count
               FROM finding_occurrences o
               JOIN findings f ON f.id=o.finding_id
               WHERE o.occurrence_key=?""",
            (occurrence_key,),
        ).fetchone()
        if row is None:
            return None
        result = dict(row)
        links = connection.execute(
            """SELECT event_id FROM finding_events
               WHERE occurrence_key=? ORDER BY event_id""",
            (occurrence_key,),
        ).fetchall()
    result["evidence_event_ids"] = tuple(item["event_id"] for item in links)
    return result


def get_existing_occurrence_keys(occurrence_keys: Iterable[str]) -> set[str]:
    """Fetch existing occurrence keys in bounded SQL batches."""
    keys = sorted(set(occurrence_keys))
    if not keys:
        return set()
    if any(not isinstance(key, str) or not _SHA256_RE.fullmatch(key) for key in keys):
        raise ValueError("all occurrence keys must be lowercase SHA-256 digests")
    found: set[str] = set()
    # Stay below SQLite's conservative bound-variable limit.
    with db._get_conn() as connection:
        for index in range(0, len(keys), 500):
            batch = keys[index:index + 500]
            placeholders = ",".join("?" for _ in batch)
            rows = connection.execute(
                f"SELECT occurrence_key FROM finding_occurrences WHERE occurrence_key IN ({placeholders})",
                batch,
            ).fetchall()
            found.update(row["occurrence_key"] for row in rows)
    return found
