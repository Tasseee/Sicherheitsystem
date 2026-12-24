"""Streamlit-Dashboard für Mini-SOC."""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from storage.db import get_recent_events, get_recent_findings, init_db  # noqa: E402

st.set_page_config(page_title="Mini-SOC", layout="wide")
st.title("Mini-SOC Dashboard")

try:
    init_db()
    events = get_recent_events(50)
    findings = get_recent_findings(20)
except Exception as exc:  # Dashboard zeigt keine internen Details oder Stacktraces.
    st.error(f"Datenbank konnte nicht geladen werden ({type(exc).__name__}).")
    st.stop()

severity_filter = st.selectbox(
    "Severity filtern",
    ["alle", "low", "medium", "high", "critical"],
)
if severity_filter != "alle":
    findings = [finding for finding in findings if finding["severity"] == severity_filter]

st.subheader("Letzte 50 Events")
# Rohlogs werden in der Standardübersicht nicht angezeigt.
event_view = [
    {key: value for key, value in event.items() if key != "raw"}
    for event in events
]
st.dataframe(event_view, use_container_width=True)

st.subheader("Letzte 20 Findings")
st.dataframe(findings, use_container_width=True)
