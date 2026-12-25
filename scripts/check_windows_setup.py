"""Read-only preflight for the configured local Windows Event Log sources."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from collector.windows_eventlog import query_event_records  # noqa: E402
from collector.windows_service import DEFAULT_CONFIG, load_windows_config  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check local read access to configured Windows Event Log channels."
    )
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    args = parser.parse_args(argv)

    if os.name != "nt":
        print("[FEHLER] Dieser Vorab-Check benötigt Windows.")
        return 2

    try:
        config = load_windows_config(args.config)
    except Exception as exc:
        print(f"[FEHLER] Konfiguration ungültig: {type(exc).__name__}: {exc}")
        return 2

    failures = 0
    print("Mini-SOC Windows-Vorab-Check")
    print(f"Konfiguration: {args.config}")
    for source in config["sources"]:
        channel = source["channel"]
        try:
            records = query_event_records(channel, after_record_id=None, limit=1)
        except Exception as exc:
            failures += 1
            print(
                f"[FEHLER] {channel}: Lesen nicht möglich "
                f"({type(exc).__name__}: {exc})"
            )
        else:
            detail = (
                "ein aktueller Datensatz lesbar"
                if records
                else "Kanal lesbar, aktuell keine Datensätze"
            )
            print(f"[OK] {channel}: {detail}")

    if failures:
        print(
            "Mindestens ein Kanal ist nicht lesbar. Prüfe nur die Leseberechtigung "
            "für den betroffenen Kanal; starte den Collector nicht pauschal als Administrator."
        )
        return 1

    print("Vorab-Check erfolgreich. Es wurden keine Prüfdaten gespeichert.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
