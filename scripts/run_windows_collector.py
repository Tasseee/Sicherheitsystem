"""Convenience entry point for the Windows Event Log collector."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from collector.windows_service import main

if __name__ == "__main__":
    raise SystemExit(main())
