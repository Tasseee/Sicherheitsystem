"""Safe, consistent SQLite backup and non-destructive restore helpers."""
from __future__ import annotations

import os
import sqlite3
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TypeAlias

from . import db

PathLike: TypeAlias = str | os.PathLike[str]
_SQLITE_TIMEOUT_SECONDS = 15
_BACKUP_PAGES = 256
_BACKUP_SLEEP_SECONDS = 0.05


class BackupError(RuntimeError):
    """Raised when a database backup, verification or restore is unsafe."""


@dataclass(frozen=True)
class VerificationResult:
    path: str
    integrity: str
    schema_version: int
    table_count: int
    size_bytes: int


def _existing_database_path(value: PathLike) -> Path:
    candidate = Path(value).expanduser()
    try:
        resolved = candidate.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise BackupError(f"Datenbankdatei ist nicht erreichbar: {candidate}") from exc
    if not resolved.is_file():
        raise BackupError(f"Pfad ist keine reguläre Datenbankdatei: {resolved}")
    return resolved


def _readonly_uri(path: Path) -> str:
    # as_uri() also quotes spaces, '#', and other URI-sensitive path characters.
    return f"{path.as_uri()}?mode=ro"


def _verify_connection(connection: sqlite3.Connection, path: Path) -> VerificationResult:
    integrity_rows = tuple(
        str(row[0]) for row in connection.execute("PRAGMA integrity_check").fetchall()
    )
    if integrity_rows != ("ok",):
        detail = "; ".join(integrity_rows[:5]) or "keine Prüfergebnisse"
        raise BackupError(f"SQLite-Integritätsprüfung fehlgeschlagen: {detail}")

    foreign_key_error = connection.execute("PRAGMA foreign_key_check").fetchone()
    if foreign_key_error is not None:
        raise BackupError(
            "SQLite-Fremdschlüsselprüfung fehlgeschlagen "
            f"(Tabelle={foreign_key_error[0]}, Zeile={foreign_key_error[1]})."
        )

    tables = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    missing = {"events", "findings"}.difference(tables)
    if missing:
        raise BackupError(
            "Datei enthält keine vollständige Mini-SOC-Datenbank; "
            f"fehlende Tabellen: {', '.join(sorted(missing))}."
        )

    schema_version = int(connection.execute("PRAGMA user_version").fetchone()[0])
    if schema_version < 0 or schema_version > db.SCHEMA_VERSION:
        raise BackupError(
            f"Nicht unterstützte Datenbank-Schema-Version: {schema_version}."
        )

    return VerificationResult(
        path=str(path),
        integrity="ok",
        schema_version=schema_version,
        table_count=len(tables),
        size_bytes=path.stat().st_size,
    )


def verify_database(path: PathLike) -> VerificationResult:
    """Check SQLite integrity and foreign keys without modifying the source file."""
    database_path = _existing_database_path(path)
    connection: sqlite3.Connection | None = None
    try:
        connection = sqlite3.connect(
            _readonly_uri(database_path),
            uri=True,
            timeout=_SQLITE_TIMEOUT_SECONDS,
        )
        return _verify_connection(connection, database_path)
    except BackupError:
        raise
    except (OSError, sqlite3.Error) as exc:
        raise BackupError(
            f"Datenbank konnte nicht geprüft werden: {database_path} ({type(exc).__name__})."
        ) from exc
    finally:
        if connection is not None:
            connection.close()


def _sync_file(path: Path) -> None:
    # On Windows, os.fsync() uses FlushFileBuffers, which requires a handle
    # opened with write access. POSIX permits fsync() on a read-only descriptor.
    flags = os.O_RDWR if os.name == "nt" else os.O_RDONLY
    descriptor = os.open(path, flags)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _sync_directory(path: Path) -> None:
    # Directory fsync is useful on POSIX; Windows does not support opening a
    # directory this way. The data file itself is fsynced on all platforms.
    if os.name == "nt":
        return
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def backup_database(source: PathLike, destination: PathLike) -> VerificationResult:
    """Create a consistent SQLite snapshot without overwriting an existing file.

    SQLite's online backup API includes committed WAL contents and produces a
    self-contained database file. The temporary file is verified before it is
    published atomically at the destination path.
    """
    source_path = _existing_database_path(source)
    destination_path = Path(destination).expanduser()
    try:
        destination_path.parent.mkdir(parents=True, exist_ok=True)
        destination_path = destination_path.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise BackupError(f"Backup-Ziel ist nicht erreichbar: {destination_path}") from exc

    if source_path == destination_path:
        raise BackupError("Quelle und Backup-Ziel dürfen nicht dieselbe Datei sein.")
    if destination_path.exists() or destination_path.is_symlink():
        raise BackupError(
            f"Backup-Ziel existiert bereits; es wird nichts überschrieben: {destination_path}"
        )

    file_descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{destination_path.name}.",
        suffix=".tmp",
        dir=destination_path.parent,
    )
    os.close(file_descriptor)
    temporary_path = Path(temporary_name)
    source_connection: sqlite3.Connection | None = None
    destination_connection: sqlite3.Connection | None = None

    try:
        source_connection = sqlite3.connect(
            _readonly_uri(source_path),
            uri=True,
            timeout=_SQLITE_TIMEOUT_SECONDS,
        )
        destination_connection = sqlite3.connect(
            str(temporary_path),
            timeout=_SQLITE_TIMEOUT_SECONDS,
        )
        source_connection.backup(
            destination_connection,
            pages=_BACKUP_PAGES,
            sleep=_BACKUP_SLEEP_SECONDS,
        )
        destination_connection.close()
        destination_connection = None
        source_connection.close()
        source_connection = None

        verified = verify_database(temporary_path)
        _sync_file(temporary_path)

        # A same-directory hard link gives no-overwrite publication semantics:
        # another process cannot win a race and have its file replaced.
        try:
            os.link(temporary_path, destination_path)
        except FileExistsError as exc:
            raise BackupError(
                f"Backup-Ziel existiert bereits; es wurde nichts überschrieben: {destination_path}"
            ) from exc
        except OSError as exc:
            raise BackupError(
                f"Backup konnte nicht atomar veröffentlicht werden: {type(exc).__name__}."
            ) from exc

        temporary_path.unlink()
        _sync_directory(destination_path.parent)
        return replace(verified, path=str(destination_path), size_bytes=destination_path.stat().st_size)
    except BackupError:
        raise
    except (OSError, sqlite3.Error) as exc:
        raise BackupError(
            f"SQLite-Backup fehlgeschlagen ({type(exc).__name__})."
        ) from exc
    finally:
        if destination_connection is not None:
            destination_connection.close()
        if source_connection is not None:
            source_connection.close()
        for suffix in ("", "-journal", "-wal", "-shm"):
            candidate = Path(f"{temporary_path}{suffix}")
            try:
                candidate.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                # Best effort cleanup; do not hide the original backup error.
                pass


def restore_database(backup: PathLike, destination: PathLike) -> VerificationResult:
    """Restore a verified backup into a new path; an existing DB is never replaced."""
    backup_path = _existing_database_path(backup)
    verify_database(backup_path)
    destination_path = Path(destination).expanduser()
    if destination_path.exists() or destination_path.is_symlink():
        raise BackupError(
            f"Wiederherstellungsziel existiert bereits; es wird nichts überschrieben: {destination_path}"
        )
    return backup_database(backup_path, destination_path)
