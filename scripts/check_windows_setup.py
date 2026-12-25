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

from collector.diagnostics import inspect_windows_channels  # noqa: E402
from collector.windows_service import DEFAULT_CONFIG  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only check of configured local Windows Event Log channels."
    )
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    args = parser.parse_args(argv)

    if os.name != "nt":
        print("[FEHLER] Dieser Vorab-Check benötigt Windows.")
        return 2

    print("Mini-SOC Windows-Vorab-Check")
    print(f"Konfiguration: {args.config}")
    print("Es wird höchstens ein Datensatz je aktiviertem Kanal gelesen; es wird nichts gespeichert.")
    try:
        results = inspect_windows_channels(args.config)
    except Exception as exc:
        print(f"[FEHLER] Konfiguration oder Kanalprüfung fehlgeschlagen: {type(exc).__name__}: {exc}")
        return 2

    failures = []
    for item in results:
        channel = item["channel"]
        if item["status"] == "ok":
            print(f"[OK] {channel}: {item['detail']}")
        elif item["status"] == "permission_denied":
            print(f"[BLOCKIERT] {channel}: Keine Leseberechtigung für den aktuellen Windows-Benutzer.")
            failures.append(item)
        else:
            print(f"[FEHLER] {channel}: {item['detail']}")
            failures.append(item)

    if failures:
        blocked_channels = ", ".join(item["channel"] for item in failures)
        print("")
        print(f"[HINWEIS] Nicht lesbare oder nicht prüfbare Kanäle: {blocked_channels}")
        print(
            "Prüfe nur die Leseberechtigung bzw. Verfügbarkeit dieser Kanäle. "
            "Der Installer ändert keine Windows-Rechte und startet den Collector nicht pauschal als Administrator."
        )
        print(
            "Du kannst in config/windows-sources.yaml einen nicht benötigten Kanal ausdrücklich "
            "mit enabled: false deaktivieren. Die Erkennungen dieses Kanals fehlen dann."
        )
        return 1

    print("[OK] Alle aktivierten Kanäle sind lesbar. Es wurden keine Prüfdaten gespeichert.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
