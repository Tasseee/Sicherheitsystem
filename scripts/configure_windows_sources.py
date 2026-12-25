"""Explicit opt-in helper for restricted Windows Event Log mode."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from collector.diagnostics import disable_unreadable_windows_channels  # noqa: E402
from collector.windows_service import DEFAULT_CONFIG  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Disable only Windows Event Log channels with confirmed access-denied errors."
    )
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument(
        "--disable-unreadable",
        action="store_true",
        help="explicitly disable channels reported as permission denied",
    )
    args = parser.parse_args(argv)
    if not args.disable_unreadable:
        parser.error("This command requires the explicit --disable-unreadable option.")

    try:
        result = disable_unreadable_windows_channels(args.config)
    except Exception as exc:
        print(
            f"[FEHLER] Eingeschränkter Modus konnte nicht eingerichtet werden "
            f"({type(exc).__name__}): {exc}",
            file=sys.stderr,
        )
        return 2

    disabled = ", ".join(result["disabled_channels"])
    remaining = ", ".join(result["remaining_channels"])
    print(f"[OK] Diese Kanäle wurden ausdrücklich deaktiviert: {disabled}")
    print(f"[OK] Weiterhin aktive Kanäle: {remaining}")
    print(f"[BACKUP] Vorherige Konfiguration: {result['backup_path']}")
    if result["blocked_network_events_were_disabled"]:
        print("[HINWEIS] Blockierte Netzwerkereignisse wurden ebenfalls deaktiviert, da sie Security benötigen.")
    print(
        "[WARNUNG] Für deaktivierte Kanäle fehlen die zugehörigen Erkennungen. "
        "Die ursprüngliche Konfiguration wurde als Backup gesichert."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
