"""Command-line tools for safe SQLite backup, verification and restore."""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from storage.backup import BackupError, backup_database, restore_database, verify_database


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Mini-SOC SQLite-Datenbank sicher sichern, prüfen und wiederherstellen."
    )
    commands = parser.add_subparsers(dest="command", required=True)

    backup = commands.add_parser("backup", help="konsistentes Online-Backup erstellen")
    backup.add_argument("--database", type=Path, default=ROOT / "data" / "soc.db")
    backup.add_argument("--output", type=Path, help="Zielpfad; Standard: backups/ mit UTC-Zeitstempel")

    verify = commands.add_parser("verify", help="Integrität eines Backups prüfen")
    verify.add_argument("database", type=Path)

    restore = commands.add_parser(
        "restore", help="Backup in einen neuen, noch nicht existierenden Pfad wiederherstellen"
    )
    restore.add_argument("backup", type=Path)
    restore.add_argument("--target", type=Path, required=True)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "backup":
            output = args.output
            if output is None:
                stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                output = ROOT / "backups" / f"soc-{stamp}.sqlite3"
            result = backup_database(args.database, output)
        elif args.command == "verify":
            result = verify_database(args.database)
        else:
            result = restore_database(args.backup, args.target)
    except (BackupError, OSError) as exc:
        print(f"Fehler: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(asdict(result), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
