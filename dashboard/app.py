"""Streamlit-Dashboard für Mini-SOC (read-only)."""

from __future__ import annotations

import hashlib
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from html import escape
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from detectors.engine import load_rules  # noqa: E402
from storage.db import get_recent_events, get_recent_findings, init_db  # noqa: E402

MAX_EVENTS = 500
MAX_FINDINGS = 200

st.set_page_config(page_title="Mini-SOC", page_icon="🛡️", layout="wide")

# Dezente CSS-Animationen ohne JavaScript; reduzierte Bewegung wird respektiert.
st.markdown(
    """<style>
    @keyframes rise {
        from { opacity: 0; transform: translateY(10px); }
        to { opacity: 1; transform: translateY(0); }
    }
    @keyframes sweep {
        to { background-position: -200% 0; }
    }
    .scan-line {
        height: 2px;
        margin: .4rem 0 1.2rem 0;
        border-radius: 2px;
        background: linear-gradient(90deg, #263449, #38bdf8, #263449);
        background-size: 200% 100%;
        animation: sweep 8s linear infinite;
    }
    .metric-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(155px, 1fr));
        gap: 12px;
        margin: 0 0 1.1rem 0;
    }
    .metric-card {
        min-width: 0;
        padding: 14px 15px;
        background: #121c2e;
        border: 1px solid #263449;
        border-top: 3px solid var(--accent);
        border-radius: 9px;
        animation: rise .42s ease both;
        transition: border-color .18s ease, transform .18s ease;
    }
    .metric-card:hover {
        transform: translateY(-2px);
        border-color: var(--accent);
    }
    .metric-card strong {
        display: block;
        overflow-wrap: anywhere;
        font-size: 1.8rem;
        line-height: 1.25;
        color: #f1f5fb;
    }
    .metric-card span {
        display: block;
        margin-top: 4px;
        color: #a7b4c5;
        font-size: .88rem;
    }
    .metric-card:nth-child(2) { animation-delay: .05s; }
    .metric-card:nth-child(3) { animation-delay: .10s; }
    .metric-card:nth-child(4) { animation-delay: .15s; }
    .metric-card:nth-child(n+5) { animation-delay: .20s; }
    .finding-card {
        margin: 0 0 9px 0;
        padding: 12px 14px;
        background: #121c2e;
        border: 1px solid #263449;
        border-left: 4px solid var(--accent);
        border-radius: 7px;
        animation: rise .35s ease both;
    }
    .finding-card .meta {
        display: block;
        margin-top: 4px;
        color: #a7b4c5;
        font-size: .84rem;
        overflow-wrap: anywhere;
    }
    @media (prefers-reduced-motion: reduce) {
        *, *::before, *::after {
            animation-duration: .01ms !important;
            animation-iteration-count: 1 !important;
            scroll-behavior: auto !important;
            transition-duration: .01ms !important;
        }
    }
    </style>""",
    unsafe_allow_html=True,
)

SEVERITY = {
    "critical": ("⛔ Critical", "#DC2626"),
    "high": ("▲ High", "#F97316"),
    "medium": ("◆ Medium", "#F59E0B"),
    "low": ("● Low", "#38BDF8"),
}
ACTIONS = {
    "login_success": "✅ Login erfolgreich",
    "login_failed": "❌ Login fehlgeschlagen",
    "sudo_command": "🔑 sudo-Aktion",
    "user_added": "👤 Benutzeranlage",
    "unknown": "❔ Unbekanntes Event",
}
WHY = {
    "login_failed": "Gehäufte Fehlversuche können auf Passwortraten hindeuten.",
    "login_success": "Ein erfolgreicher externer Root-Login kann direkten privilegierten Zugriff bedeuten.",
    "sudo_command": "Eine ungewöhnlich hohe Frequenz von Aktionen mit erhöhten Rechten kann auffällig sein.",
    "user_added": "Unerwartete neue Konten können einen zusätzlichen Zugang schaffen.",
}
TITLES = {
    "ssh_bruteforce": "SSH-Passwortraten",
    "distributed_ssh_failures": "Verteilte Fehlversuche",
    "password_spray_from_source": "Password Spraying",
    "repeated_failures_same_account": "Wiederholte Fehlversuche gegen ein Konto",
    "multiple_user_accounts_created": "Mehrere neue Konten",
    "user_account_created": "Neues Konto",
    "sudo_command_burst": "Viele sudo-Aktionen",
    "repeated_external_root_logins": "Wiederholte externe Root-Logins",
    "root_login_external": "Externer Root-Login",
    "single_failed_login": "Einzelner Fehlversuch",
}


def rule_title(rule_id: str) -> str:
    """Liefert eine lesbare Regelbezeichnung."""
    return TITLES.get(rule_id, rule_id.replace("_", " ").capitalize())


def metric_cards(items: list[tuple[str, object, str]]) -> None:
    """Rendert kompakte Kennzahlen; dynamische HTML-Texte werden escaped."""
    html = "".join(
        '<div class="metric-card" style="--accent:{}">'
        "<strong>{}</strong><span>{}</span></div>".format(
            color, escape(str(value)), escape(label)
        )
        for label, value, color in items
    )
    st.markdown(f'<div class="metric-grid">{html}</div>', unsafe_allow_html=True)


def filter_text(rows: list[dict], query: str, include_raw: bool = False) -> list[dict]:
    """Filtert Textfelder; Rohlogs werden nur auf ausdrückliche Auswahl einbezogen."""
    term = query.strip().casefold()
    if not term:
        return rows

    filtered = []
    for row in rows:
        values = (
            value
            for field, value in row.items()
            if include_raw or field != "raw"
        )
        searchable = " ".join(str(value) for value in values if value is not None)
        if term in searchable.casefold():
            filtered.append(row)
    return filtered


def multiselect_filter(column, label: str, rows: list[dict], field: str) -> list[dict]:
    """Wendet einen Mehrfachfilter auf ein Feld an."""
    options = sorted(
        {str(row[field]) for row in rows if row.get(field) is not None},
        key=str.casefold,
    )
    selected = column.multiselect(
        label, options, placeholder="Alle", key=f"filter_{field}"
    )
    return [row for row in rows if str(row.get(field)) in selected] if selected else rows


def selectable_table(view: list[dict], key: str) -> int | None:
    """Zeigt eine Tabelle und liefert den Index der ausgewählten Zeile."""
    fingerprint = hashlib.sha256(repr(view).encode("utf-8")).hexdigest()[:12]
    state = st.dataframe(
        pd.DataFrame(view),
        hide_index=True,
        width="stretch",
        on_select="rerun",
        selection_mode="single-row",
        key=f"{key}_{fingerprint}",
    )
    selected_rows = state.selection.rows
    return selected_rows[0] if selected_rows else None


def _utc_hour(timestamp: str) -> datetime | None:
    """Parst ISO-Zeitstempel sicher und normalisiert sie auf eine UTC-Stunde."""
    try:
        parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError):
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)


def overview_page(events: list[dict], findings: list[dict]) -> None:
    action_counts = Counter(event.get("action") for event in events)
    metric_cards(
        [
            ("Geladene Events", len(events), "#38BDF8"),
            ("Geladene Findings", len(findings), "#38BDF8"),
            ("Fehlgeschlagene Logins", action_counts["login_failed"], "#F59E0B"),
            ("Erfolgreiche Logins", action_counts["login_success"], "#38BDF8"),
            ("Benutzeranlagen", action_counts["user_added"], "#F97316"),
            ("sudo-Aktivitäten", action_counts["sudo_command"], "#A78BFA"),
        ]
    )
    st.caption(
        f"Momentaufnahme der zuletzt geladenen Daten: maximal {MAX_EVENTS} Events "
        f"und {MAX_FINDINGS} Findings. Kein Live-Streaming."
    )

    st.subheader("Findings nach Severity")
    severity_counts = Counter(finding.get("severity") for finding in findings)
    metric_cards(
        [
            (label, severity_counts[key], color)
            for key, (label, color) in SEVERITY.items()
        ]
    )

    st.subheader("Zeitlicher Verlauf (UTC, je Stunde)")
    hourly_counts: Counter = Counter()
    for event in events:
        hour = _utc_hour(event.get("timestamp"))
        if hour is not None:
            hourly_counts[(hour, "Events")] += 1
    for finding in findings:
        hour = _utc_hour(finding.get("detected_at"))
        if hour is not None:
            hourly_counts[(hour, "Findings")] += 1

    if len({hour for hour, _kind in hourly_counts}) < 2:
        st.info("Für einen zeitlichen Verlauf werden Daten aus mindestens zwei Stunden benötigt.")
    else:
        frame = pd.Series(hourly_counts).unstack(fill_value=0).sort_index()
        st.line_chart(frame)

    left, right = st.columns([3, 2])
    with left:
        st.subheader("Wichtigste Findings")
        if not findings:
            st.info("In den geladenen Daten gibt es keine Findings.")
        else:
            severity_rank = list(SEVERITY)
            priority_findings = sorted(
                findings,
                key=lambda finding: severity_rank.index(finding["severity"])
                if finding.get("severity") in severity_rank
                else len(severity_rank),
            )
            for finding in priority_findings[:5]:
                label, color = SEVERITY.get(
                    finding.get("severity"), (str(finding.get("severity")), "#9AA7B7")
                )
                st.markdown(
                    '<div class="finding-card" style="--accent:{}">'
                    "<strong>{}: {}</strong>"
                    '<span class="meta">{}<br />{} · {} UTC · {} zugeordnete Events</span>'
                    "</div>".format(
                        color,
                        escape(label),
                        escape(rule_title(str(finding.get("rule_id", "unbekannt")))),
                        escape(str(finding.get("description", ""))),
                        escape(str(finding.get("rule_id", ""))),
                        escape(str(finding.get("detected_at", ""))[:19]),
                        int(finding.get("event_count", 0)),
                    ),
                    unsafe_allow_html=True,
                )
    with right:
        st.subheader("Neueste Aktivitäten")
        if not events:
            st.info("Noch keine Events gespeichert.")
        else:
            st.dataframe(
                [
                    {
                        "Zeit (UTC)": str(event.get("timestamp", ""))[:19],
                        "Aktivität": ACTIONS.get(
                            event.get("action"), str(event.get("action", "Unbekannt"))
                        ),
                        "Host": event.get("host"),
                    }
                    for event in events[:10]
                ],
                hide_index=True,
                width="stretch",
            )


def findings_page(findings: list[dict], rules_by_id: dict[str, dict]) -> None:
    severity_col, rule_col, search_col, date_col = st.columns([1, 1, 1.4, 1.2])
    rows = multiselect_filter(severity_col, "Severity", findings, "severity")
    rows = multiselect_filter(rule_col, "Regel-ID", rows, "rule_id")
    rows = filter_text(rows, search_col.text_input("Freitextsuche", key="finding_search"))
    date_range = date_col.date_input("Zeitraum (UTC)", value=[], key="finding_dates")
    if len(date_range) == 2:
        start_date, end_date = (str(date) for date in date_range)
        rows = [
            row for row in rows
            if start_date <= str(row.get("detected_at", ""))[:10] <= end_date
        ]

    st.caption(f"{len(rows)} von {len(findings)} geladenen Findings.")
    if not rows:
        st.info("Keine Findings für diese Auswahl.")
        return

    selected = selectable_table(
        [
            {
                "Severity": SEVERITY.get(
                    row.get("severity"), (str(row.get("severity")), "#9AA7B7")
                )[0],
                "Regel": row.get("rule_id"),
                "Beschreibung": row.get("description"),
                "Erkannt (UTC)": row.get("detected_at"),
                "Events": row.get("event_count"),
            }
            for row in rows
        ],
        "findings",
    )
    if selected is not None:
        finding = rows[selected]
        with st.container(border=True):
            st.subheader(rule_title(str(finding.get("rule_id", "unbekannt"))))
            st.text(finding.get("description", "Keine Beschreibung verfügbar."))
            st.json(finding)
            rule = rules_by_id.get(finding.get("rule_id"))
            if rule:
                st.caption("Zugehörige Detection-Regel")
                st.text(rule.get("description", "Keine Regelbeschreibung verfügbar."))


def events_page(events: list[dict]) -> None:
    columns = st.columns(3)
    rows = events
    for index, (label, field) in enumerate(
        [
            ("Action", "action"),
            ("Benutzer", "user"),
            ("Host", "host"),
            ("Quell-IP", "src_ip"),
            ("Quelle", "source"),
        ]
    ):
        rows = multiselect_filter(columns[index % 3], label, rows, field)

    query = columns[2].text_input("Freitextsuche", key="event_search")
    include_raw = st.checkbox(
        "Rohlogs in die Suche einbeziehen (können sensible Daten enthalten)",
        value=False,
        key="event_search_raw",
    )
    rows = filter_text(rows, query, include_raw=include_raw)

    st.caption(f"{len(rows)} von {len(events)} geladenen Events.")
    if not rows:
        st.info("Keine Events für diese Auswahl.")
        return

    selected = selectable_table(
        [
            {
                "Zeit (UTC)": row.get("timestamp"),
                "Host": row.get("host"),
                "Action": ACTIONS.get(
                    row.get("action"), str(row.get("action", "Unbekannt"))
                ),
                "Benutzer": row.get("user"),
                "Quell-IP": row.get("src_ip"),
                "Quelle": row.get("source"),
            }
            for row in rows
        ],
        "events",
    )
    if selected is not None:
        event = rows[selected]
        with st.container(border=True):
            st.subheader("Event-Details")
            st.json({field: value for field, value in event.items() if field != "raw"})
            with st.expander("Original-Log anzeigen", expanded=False):
                st.caption("Rohlogs können Benutzernamen, IP-Adressen oder andere sensible Inhalte enthalten.")
                st.code(event.get("raw") or "Für dieses Event ist kein Rohlog gespeichert.", language=None)


def rules_page(rules: list[dict]) -> None:
    if not rules:
        st.error("Die Regeldatei konnte nicht geladen werden.")
        return

    st.caption(
        f"{len(rules)} Regeln aus rules.yaml. Die Seite zeigt die Konfiguration, "
        "nicht den Laufzeitstatus der Detection Engine."
    )
    for rule in rules:
        severity_label = SEVERITY.get(
            rule.get("severity"), (str(rule.get("severity")), "#9AA7B7")
        )[0]
        with st.expander(f"{severity_label}: {rule_title(str(rule.get('id', 'unbekannt')))}"):
            match = rule.get("match") or {}
            action = match.get("action")
            st.write(rule.get("description", "Keine Beschreibung verfügbar."))
            st.write(f"**Warum wichtig:** {WHY.get(action, 'Für diese Regel ist keine zusätzliche Erklärung hinterlegt.')}")
            st.write(
                f"**Severity:** {rule.get('severity', 'nicht festgelegt')}  "
                f"· **Schwelle:** {rule.get('threshold', 1)} Events  "
                f"· **Zeitfenster:** {rule.get('window_seconds', 60)} Sekunden"
            )
            st.write(f"**Gruppierung:** {rule.get('group_by') or 'keine'}")
            if rule.get("distinct_by"):
                st.write(
                    f"**Unterschiedliche Werte:** {rule['distinct_by']} "
                    f"(mindestens {rule.get('min_distinct', 'nicht festgelegt')})"
                )
            if rule.get("suppress_if_matched_by"):
                st.write("**Unterdrückt bei:** " + ", ".join(rule["suppress_if_matched_by"]))
            with st.expander("Vollständige Regelkonfiguration"):
                st.json(rule)


def status_page(loaded_at: str, events: list[dict], findings: list[dict], rule_count: int) -> None:
    st.success(f"SQLite-Abfrage erfolgreich · Daten geladen um {loaded_at}.")
    st.success("Dashboard-Oberfläche wurde erfolgreich erzeugt.")
    st.caption(
        "Diese Prüfungen bestätigen nur die erfolgreiche Abfrage bzw. Darstellung. "
        "Sie sind kein Nachweis dafür, dass das System vollständig geschützt ist."
    )
    st.subheader("Geladene Daten")
    metric_cards(
        [
            ("Events", len(events), "#38BDF8"),
            ("Findings", len(findings), "#38BDF8"),
            ("Detection-Regeln", rule_count, "#A78BFA"),
        ]
    )
    st.subheader("Komponenten")
    for name in ("Collector", "Normalizer", "Detection Engine", "Telegram Alerter"):
        st.info(f"{name}: im Projekt vorhanden; ein eigener Laufzeit-Healthcheck fehlt noch.")

    st.subheader("Aktuelle Einschränkungen")
    st.markdown(
        """
- Der Collector liest aktuell einen Snapshot der letzten N Zeilen; kontinuierliches Tailen und Rotation fehlen.
- Die Detection Engine ist noch nicht mit einem permanenten Scheduler verbunden.
- Persistente Alarm-Deduplizierung und Dashboard-Anmeldung fehlen.
- Die Oberfläche ist read-only und für lokalen Betrieb vorgesehen.
"""
    )
    st.subheader("Geplant")
    for item in (
        "Prozessüberwachung",
        "Netzwerküberwachung",
        "Dateiüberwachung",
        "Windows Event Log",
        "Linux journald / auditd",
        "macOS-Systemereignisse",
        "Isolation Forest",
        "Zeitliche Korrelation",
    ):
        st.write(f"• {item} (geplant)")


def info_page(rule_count: int) -> None:
    telegram_configured = all(
        os.environ.get(key)
        for key in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")
    )
    st.write(
        f"**Telegram konfiguriert:** {'Ja' if telegram_configured else 'Nein'} "
        "(die Zustellung wurde nicht getestet)"
    )
    st.write("**Datenbank:** SQLite")
    st.write(f"**Ladegrenze:** {MAX_EVENTS} Events und {MAX_FINDINGS} Findings")
    st.write(f"**Regeln in der Datei:** {rule_count}")
    st.write("**Version:** nicht verfügbar")
    st.info("Diese Oberfläche liest nur. Einstellungen und Alarmzustände lassen sich hier nicht ändern.")


PAGES = {
    "Übersicht": "overview",
    "Findings / Alarme": "findings",
    "Events / Log-Explorer": "events",
    "Detection-Regeln": "rules",
    "Systemstatus": "status",
    "Einstellungen / Informationen": "info",
}

st.sidebar.title("🛡️ Mini-SOC")
page = st.sidebar.radio("Navigation", list(PAGES), key="main_navigation")
st.sidebar.caption("Lokaler Betrieb · Read-only")
st.sidebar.caption("Keine Live-Überwachung oder automatische Aktualisierung")

st.title("Mini-SOC")
st.caption(f"Sicherheitsübersicht · {page}")
st.markdown('<div class="scan-line"></div>', unsafe_allow_html=True)

header_left, header_right = st.columns([3, 1])
with header_left:
    st.caption("Lokale Momentaufnahme aus SQLite")
with header_right:
    st.button("↻ Daten neu laden", help="Lädt die Datenbankabfragen durch einen App-Neulauf erneut.")

try:
    init_db()
    events = get_recent_events(MAX_EVENTS)
    findings = get_recent_findings(MAX_FINDINGS)
except Exception as exc:  # Keine internen Details oder Stacktraces im Dashboard anzeigen.
    st.error(
        f"Datenbank konnte nicht geladen werden ({type(exc).__name__}). "
        "Prüfe den lokalen data/-Ordner."
    )
    st.stop()

try:
    rules_cache = load_rules(SRC / "detectors" / "rules.yaml")
    rules_by_id = {rule["id"]: rule for rule in rules_cache}
except Exception as exc:
    rules_cache = []
    rules_by_id = {}
    st.warning(
        f"Detection-Regeln konnten nicht geladen werden ({type(exc).__name__}). "
        "Die übrigen Dashboard-Daten bleiben verfügbar."
    )

loaded_at = datetime.now().astimezone().strftime("%H:%M:%S %Z")
st.caption(f"Daten geladen um {loaded_at} · UTC-Zeitstempel werden in den Tabellen entsprechend markiert.")

selected_page = PAGES[page]
if selected_page == "overview":
    overview_page(events, findings)
elif selected_page == "findings":
    findings_page(findings, rules_by_id)
elif selected_page == "events":
    events_page(events)
elif selected_page == "rules":
    rules_page(rules_cache)
elif selected_page == "status":
    status_page(loaded_at, events, findings, len(rules_cache))
else:
    info_page(len(rules_cache))
