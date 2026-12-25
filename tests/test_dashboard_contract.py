"""Product checks ensuring the dashboard uses real data, never synthetic demo content."""
from pathlib import Path


def test_dashboard_has_no_demo_data_mode():
    source = (Path(__file__).resolve().parents[1] / "dashboard" / "app.py").read_text(
        encoding="utf-8"
    )
    forbidden_markers = (
        "build_demo_events",
        "demo_mode",
        "Demo-Daten anzeigen",
        "DEMO-MODUS",
    )
    for marker in forbidden_markers:
        assert marker not in source
