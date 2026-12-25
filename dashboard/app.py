"""Friendly, visual and read-only Streamlit command center for Mini-SOC."""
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
import yaml

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from collector.diagnostics import inspect_windows_channels  # noqa: E402
from detectors.engine import load_rules  # noqa: E402
from storage.backup import BackupError, backup_database, restore_database, verify_database  # noqa: E402
from storage.db import DB_PATH, get_recent_events, get_recent_findings, init_db  # noqa: E402
from storage.phase9 import get_generation, get_log_sources, get_recent_audit_entries  # noqa: E402
from storage.windows_eventlog import get_sources as get_windows_eventlog_sources  # noqa: E402

MAX_EVENTS = 500
MAX_FINDINGS = 200

st.set_page_config(
    page_title="Mini-SOC · Security Command Center",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """<style>
    :root {
        --soc-bg: #08111f;
        --soc-line: rgba(137, 164, 196, .16);
        --soc-muted: #9aacc2;
        --soc-text: #e9f1fb;
        --soc-blue: #56c5f5;
        --soc-green: #4adea0;
        --soc-amber: #fbbf5a;
        --soc-orange: #fb9664;
        --soc-red: #ff6b7a;
        --soc-violet: #b6a2ff;
    }
    [data-testid="stAppViewContainer"] {
        background:
          radial-gradient(ellipse at 12% -8%, rgba(32, 113, 174, .18), transparent 34rem),
          radial-gradient(ellipse at 88% 0%, rgba(111, 77, 185, .12), transparent 30rem),
          var(--soc-bg);
        color: var(--soc-text);
    }
    [data-testid="stHeader"] { background: transparent; }
    [data-testid="stSidebar"] {
        background: linear-gradient(180deg, #0d192a 0%, #091321 100%);
        border-right: 1px solid var(--soc-line);
    }
    [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p {
        color: var(--soc-muted);
    }
    .block-container { max-width: 1480px; padding-top: 1.7rem; padding-bottom: 3rem; }
    h1, h2, h3 { letter-spacing: -.025em; }
    h2 { margin-top: .35rem; }
    .soc-brand {
        display: flex; align-items: center; gap: 12px;
        padding: 14px 12px 17px 12px; margin-bottom: 8px;
        border: 1px solid var(--soc-line); border-radius: 15px;
        background: linear-gradient(130deg, rgba(53, 146, 202, .15), rgba(121, 94, 188, .10));
    }
    .soc-brand-icon {
        width: 43px; height: 43px; display: grid; place-items: center;
        border-radius: 13px; font-size: 1.35rem;
        background: linear-gradient(145deg, rgba(86,197,245,.25), rgba(125,103,225,.2));
        box-shadow: inset 0 0 0 1px rgba(145,205,255,.16);
    }
    .soc-brand-title { color: #f4f8ff; font-weight: 800; font-size: 1.02rem; }
    .soc-brand-sub { color: #9aacc2; font-size: .73rem; margin-top: 2px; }
    .hero {
        position: relative; overflow: hidden;
        padding: 22px 24px 21px 24px; margin: 0 0 14px 0;
        border: 1px solid rgba(126, 171, 215, .2);
        border-radius: 19px;
        background:
          radial-gradient(circle at 88% 18%, rgba(85, 151, 221, .19), transparent 15rem),
          linear-gradient(120deg, rgba(20, 42, 67, .97), rgba(17, 27, 47, .96));
        box-shadow: 0 15px 40px rgba(0,0,0,.15);
    }
    .hero::after {
        content: ""; position: absolute; width: 230px; height: 230px;
        border: 1px solid rgba(120, 190, 245, .13); border-radius: 50%;
        right: -72px; top: -112px; pointer-events: none;
        box-shadow: 0 0 0 22px rgba(120,190,245,.025), 0 0 0 48px rgba(120,190,245,.02);
    }
    .hero-top {
        color: #8eb6d9; font-size: .72rem; font-weight: 800;
        letter-spacing: .15em; text-transform: uppercase; margin-bottom: 7px;
    }
    .hero h1 {
        color: #f5f9ff; font-size: clamp(1.65rem, 3vw, 2.35rem);
        margin: 0 0 5px 0; line-height: 1.12; font-weight: 850;
    }
    .hero p { color: #b6c8dc; max-width: 760px; margin: 0; font-size: .96rem; }
    .hero-meta { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 16px; }
    .soc-pill {
        display: inline-flex; align-items: center; gap: 6px;
        border-radius: 999px; padding: 5px 10px;
        color: #cfe7f8; background: rgba(76, 151, 203, .13);
        border: 1px solid rgba(106, 177, 224, .2);
        font-size: .73rem; font-weight: 700;
    }
    .soc-pill.warning {
        color: #ffe0aa; background: rgba(202, 135, 49, .13);
        border-color: rgba(240, 176, 88, .22);
    }
    .section-kicker {
        color: #7fa8cb; font-size: .71rem; font-weight: 800;
        text-transform: uppercase; letter-spacing: .13em; margin: 4px 0 5px 0;
    }
    .metric-grid {
        display: grid; grid-template-columns: repeat(auto-fit, minmax(155px, 1fr));
        gap: 11px; margin: 0 0 16px 0;
    }
    .metric-card {
        min-width: 0; position: relative; overflow: hidden;
        padding: 14px 15px 13px 15px;
        background: linear-gradient(145deg, rgba(21, 37, 58, .98), rgba(15, 28, 45, .96));
        border: 1px solid var(--soc-line); border-radius: 13px;
        border-top: 2px solid var(--accent);
        box-shadow: 0 8px 22px rgba(0,0,0,.12);
        transition: transform .18s ease, border-color .18s ease;
    }
    .metric-card:hover { transform: translateY(-2px); border-color: var(--accent); }
    .metric-card strong {
        display: block; color: #f3f8ff; font-size: 1.8rem;
        line-height: 1.18; font-weight: 850; overflow-wrap: anywhere;
    }
    .metric-card span { display: block; margin-top: 5px; color: #a9bbd0; font-size: .82rem; }
    .panel {
        background: linear-gradient(145deg, rgba(19, 34, 54, .9), rgba(13, 25, 42, .9));
        border: 1px solid var(--soc-line); border-radius: 14px;
        padding: 15px 17px; margin-bottom: 10px;
    }
    .finding-card {
        border: 1px solid var(--soc-line); border-left: 4px solid var(--accent);
        background: linear-gradient(120deg, rgba(21, 38, 59, .94), rgba(13, 26, 43, .96));
        border-radius: 12px; padding: 13px 15px; margin-bottom: 9px;
    }
    .finding-title { color: #eef5ff; font-weight: 800; font-size: .98rem; }
    .finding-meta { color: #98adc4; font-size: .77rem; margin-top: 4px; }
    .muted-note {
        color: #9aacc2; background: rgba(63, 111, 153, .10);
        border: 1px solid rgba(104, 155, 197, .16);
        border-radius: 10px; padding: 10px 12px; font-size: .82rem;
    }
    .status-dot {
        display: inline-block; width: 8px; height: 8px;
        border-radius: 50%; background: var(--dot); margin-right: 7px;
        box-shadow: 0 0 10px var(--dot);
    }
    .status-card {
        min-height: 100px; padding: 13px 14px; border-radius: 12px;
        background: rgba(17, 32, 51, .86); border: 1px solid var(--soc-line);
        margin-bottom: 8px;
    }
    .status-card strong { display: block; color: #edf5ff; margin-bottom: 5px; }
    .status-card span { color: #9aacc2; font-size: .79rem; }
    .empty-state {
        padding: 25px 20px; text-align: center;
        border: 1px dashed rgba(125, 163, 199, .3);
        border-radius: 14px; background: rgba(18, 33, 52, .45);
    }
    .empty-state .emoji { font-size: 2rem; margin-bottom: 5px; }
    .empty-state strong { display: block; color: #eaf3ff; font-size: 1rem; }
    .empty-state span { display: block; color: #96abc1; font-size: .82rem; margin-top: 4px; }
    div[data-testid="stMetric"] {
        background: rgba(18, 34, 53, .78); padding: 12px 14px;
        border: 1px solid var(--soc-line); border-radius: 12px;
    }
    div[data-testid="stMetricLabel"] { color: #a6bad0; }
    div[data-testid="stMetricValue"] { color: #f1f6ff; }
    div[data-testid="stExpander"] {
        border: 1px solid var(--soc-line); border-radius: 11px;
        background: rgba(17, 31, 49, .42);
    }
    [data-testid="stSidebar"] hr { border-color: var(--soc-line); }
    @media (prefers-reduced-motion: reduce) {
        *, *::before, *::after { animation: none !important; transition: none !important; }
    }
    </style>""",
    unsafe_allow_html=True,
)

SEVERITY = {
    "critical": ("⛔ Critical", "#ff6b7a"),
    "high": ("▲ High", "#fb9664"),
    "medium": ("◆ Medium", "#fbbf5a"),
    "low": ("● Low", "#56c5f5"),
}
ACTIONS = {
    "login_success": "✅ Login erfolgreich",
    "login_failed": "❌ Login fehlgeschlagen",
    "sudo_command": "🔑 sudo-Aktion",
    "user_added": "👤 Benutzeranlage",
    "process_start": "▶️ Prozessstart",
    "powershell_process_start": "⚡ PowerShell gestartet",
    "powershell_script_block": "📜 PowerShell-Script-Block",
    "service_installed": "🧩 Dienst installiert",
    "network_connection_blocked": "🧱 Verbindung blockiert",
    "log_cleared": "🧹 Ereignisprotokoll geleert",
    "unknown": "❔ Unbekanntes Event",
}
WHY = {
    "login_failed": "Gehäufte Fehlversuche können auf Passwortraten oder das Ausprobieren von Zugangsdaten hindeuten.",
    "login_success": "Ein erfolgreicher externer Root-Login kann direkten privilegierten Zugriff bedeuten.",
    "sudo_command": "Viele Aktionen mit erhöhten Rechten in kurzer Zeit können auffällig sein – besonders außerhalb normaler Wartung.",
    "user_added": "Unerwartete neue Konten können zusätzliche Zugänge schaffen.",
    "process_start": "Prozessstarts helfen dabei, lokale Aktivität zeitlich einzuordnen. Argumente werden aus Datenschutzgründen nicht gespeichert.",
    "powershell_process_start": "Ein gestarteter PowerShell-Prozess ist allein kein Beweis für schädliche Aktivität.",
    "powershell_script_block": "Script-Block-Ereignisse zeigen PowerShell-Aktivität; der gespeicherte Event enthält bewusst keinen Skriptinhalt.",
    "service_installed": "Neue Dienste können legitime Installationen sein, sollten bei unerwartetem Auftreten aber geprüft werden.",
    "network_connection_blocked": "Windows hat eine Verbindung blockiert. Das kann normal sein; prüfe Ziel, Richtung und Programm nur im Kontext.",
    "log_cleared": "Ein Windows-Ereignisprotokoll wurde geleert. Besonders das Security-Protokoll sollte bei unerwartetem Auftreten untersucht werden.",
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
    "windows_service_installed": "Windows-Dienst installiert",
    "windows_powershell_script_block_burst": "PowerShell-Script-Block-Flut",
    "windows_blocked_connection_burst": "Viele blockierte Verbindungen",
    "windows_security_log_cleared": "Security-Protokoll geleert",
    "windows_system_log_cleared": "System-Protokoll geleert",
}
PAGES = {
    "Übersicht": ("⌂", "Lagebild", "Die wichtigsten Zahlen und die letzten Aktivitäten auf einen Blick."),
    "Einrichtung & Diagnose": ("🧭", "Einrichtung & Diagnose", "Prüfe Datenbank, lokale Konfiguration und Leserechte deiner Logquellen."),
    "Findings / Alarme": ("⚑", "Alarmzentrale", "Was hat eine Regel erkannt – und warum könnte es wichtig sein?"),
    "Events / Log-Explorer": ("⌕", "Event-Explorer", "Einzelne Ereignisse filtern und ihre Details nachvollziehen."),
    "Detection-Regeln": ("◇", "Regelwerk", "Welche Muster das Mini-SOC aktuell sucht."),
    "Systemstatus": ("◉", "Systemstatus", "Was wirklich läuft, was nur vorhanden ist und was noch fehlt."),
    "Backup & Wiederherstellung": ("💾", "Datensicherung", "Erstelle und prüfe Backups; stelle sie nur in eine neue Datei wieder her."),
    "Einstellungen / Informationen": ("⚙", "Info & Datenschutz", "Konfiguration, Datenhaltung und Betriebsgrenzen."),
}


def rule_title(rule_id: str) -> str:
    return TITLES.get(rule_id, rule_id.replace("_", " ").capitalize())


def metric_cards(items: list[tuple[str, object, str]]) -> None:
    html = "".join(
        '<div class="metric-card" style="--accent:{}">'
        "<strong>{}</strong><span>{}</span></div>".format(
            color, escape(str(value)), escape(label)
        )
        for label, value, color in items
    )
    st.markdown(f'<div class="metric-grid">{html}</div>', unsafe_allow_html=True)


def empty_state(title: str, message: str, emoji: str = "✨") -> None:
    st.markdown(
        '<div class="empty-state"><div class="emoji">{}</div><strong>{}</strong>'
        "<span>{}</span></div>".format(escape(emoji), escape(title), escape(message)),
        unsafe_allow_html=True,
    )


def filter_text(rows: list[dict], query: str, include_raw: bool = False) -> list[dict]:
    term = query.strip().casefold()
    if not term:
        return rows
    result = []
    for row in rows:
        values = (
            value for field, value in row.items()
            if include_raw or field != "raw"
        )
        searchable = " ".join(str(value) for value in values if value is not None)
        if term in searchable.casefold():
            result.append(row)
    return result


def multiselect_filter(column, label: str, rows: list[dict], field: str) -> list[dict]:
    options = sorted(
        {str(row[field]) for row in rows if row.get(field) is not None},
        key=str.casefold,
    )
    selected = column.multiselect(label, options, placeholder="Alle", key=f"filter_{field}")
    return [row for row in rows if str(row.get(field)) in selected] if selected else rows


def reset_event_filters() -> None:
    for key in (
        "filter_action", "filter_host", "filter_user", "filter_src_ip",
        "filter_source", "event_search", "event_search_raw",
    ):
        st.session_state.pop(key, None)


def reset_finding_filters() -> None:
    for key in ("filter_severity", "filter_rule_id", "finding_search", "finding_dates"):
        st.session_state.pop(key, None)


def selectable_table(view: list[dict], key: str) -> int | None:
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
    try:
        parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError):
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)


def overview_page(events: list[dict], findings: list[dict]) -> None:
    actions = Counter(event.get("action") for event in events)
    severities = Counter(finding.get("severity") for finding in findings)
    metric_cards([
        ("Geladene Events", len(events), "#56c5f5"),
        ("Findings", len(findings), "#b6a2ff"),
        ("Login-Fehler", actions["login_failed"], "#fbbf5a"),
        ("Erfolgreiche Logins", actions["login_success"], "#4adea0"),
        ("Benutzeranlagen", actions["user_added"], "#fb9664"),
        ("Prozessstarts", actions["process_start"] + actions["powershell_process_start"], "#56c5f5"),
        ("Dienstinstallationen", actions["service_installed"], "#fb9664"),
        ("PowerShell-Blöcke", actions["powershell_script_block"], "#b6a2ff"),
        ("Blockierte Verbindungen", actions["network_connection_blocked"], "#fbbf5a"),
        ("sudo-Aktivitäten", actions["sudo_command"], "#b6a2ff"),
    ])
    st.markdown(
        '<div class="muted-note">🧭 <b>Momentaufnahme:</b> Das Dashboard zeigt die zuletzt '
        'gespeicherten Daten (maximal 500 Events und 200 Findings). Es läuft noch kein '
        'automatischer Live-Stream im Hintergrund.</div>',
        unsafe_allow_html=True,
    )
    st.write("")
    st.markdown('<div class="section-kicker">Lagebild</div>', unsafe_allow_html=True)
    st.subheader("Wie sieht es gerade aus?")
    left, right = st.columns([1.25, 1])
    with left:
        if not findings:
            empty_state(
                "Keine Findings in den geladenen Daten",
                "Das ist ein ruhiges Ergebnis – aber kein Beweis, dass alles sicher ist.",
                "🟢",
            )
        elif severities["critical"] + severities["high"]:
            st.error(
                f"{severities['critical'] + severities['high']} Findings mit hoher oder "
                "kritischer Severity gefunden. Öffne die Alarmzentrale und prüfe die Details."
            )
        else:
            st.warning(
                f"{len(findings)} Findings gefunden. Prüfe, ob die Aktivitäten zu normaler "
                "Nutzung oder Wartung gehören."
            )
        st.markdown("**Verteilung der Findings**")
        sev_rows = [
            {"Severity": SEVERITY[key][0], "Findings": severities[key]}
            for key in ("critical", "high", "medium", "low")
        ]
        st.bar_chart(pd.DataFrame(sev_rows).set_index("Severity"), height=190)
    with right:
        st.markdown("**Was ist passiert?**")
        action_rows = [
            {"Aktivität": ACTIONS.get(key, key), "Anzahl": actions[key]}
            for key in (
                "login_failed", "login_success", "sudo_command", "user_added",
                "process_start", "powershell_process_start", "powershell_script_block",
                "service_installed", "network_connection_blocked", "log_cleared", "unknown",
            )
            if actions[key]
        ]
        if action_rows:
            st.bar_chart(pd.DataFrame(action_rows).set_index("Aktivität"), height=190)
        else:
            empty_state("Noch keine Events", "Sobald Events gespeichert sind, erscheinen sie hier.", "📡")
        st.markdown(
            '<div class="muted-note">Severity ist eine Priorisierung des Regelwerks. '
            'Sie ist keine Wahrscheinlichkeit und kein Beweis für einen Angriff.</div>',
            unsafe_allow_html=True,
        )

    st.write("")
    st.markdown('<div class="section-kicker">Aktivität</div>', unsafe_allow_html=True)
    st.subheader("Verlauf nach Stunde (UTC)")
    hourly: Counter = Counter()
    for event in events:
        hour = _utc_hour(event.get("timestamp"))
        if hour is not None:
            hourly[(hour, "Events")] += 1
    for finding in findings:
        hour = _utc_hour(finding.get("detected_at"))
        if hour is not None:
            hourly[(hour, "Findings")] += 1
    if len({hour for hour, _kind in hourly}) < 2:
        st.info("Für einen Verlauf werden Daten aus mindestens zwei unterschiedlichen UTC-Stunden benötigt.")
    else:
        chart = pd.Series(hourly).unstack(fill_value=0).sort_index()
        st.area_chart(chart, height=220)

    st.write("")
    st.markdown('<div class="section-kicker">Zuletzt gesehen</div>', unsafe_allow_html=True)
    st.subheader("Neueste Events")
    if not events:
        empty_state("Noch keine Aktivität", "Der Event-Explorer bleibt leer, bis die Datenbank Events enthält.", "📭")
    else:
        st.dataframe(
            [
                {
                    "Zeit (UTC)": str(event.get("timestamp", ""))[:19],
                    "Aktivität": ACTIONS.get(event.get("action"), str(event.get("action", "Unbekannt"))),
                    "Host": event.get("host"),
                    "Benutzer": event.get("user"),
                    "Quell-IP": event.get("src_ip"),
                }
                for event in events[:8]
            ],
            hide_index=True,
            width="stretch",
        )

    st.write("")
    st.markdown('<div class="section-kicker">Dein erster Rundgang</div>', unsafe_allow_html=True)
    st.subheader("In drei Schritten durchs Mini-SOC")
    tour = st.columns(3)
    tour[0].markdown("**1 · 🧭 Lage verstehen**")
    tour[0].caption("Die Übersicht zeigt, welche Events und Findings geladen wurden.")
    tour[1].markdown("**2 · 🚩 Alarm prüfen**")
    tour[1].caption("Öffne ein Finding und lies, welches Muster die Regel erkannt hat.")
    tour[2].markdown("**3 · 🔎 Quelle nachvollziehen**")
    tour[2].caption("Suche im Event-Explorer nach Host, Benutzer oder Quell-IP.")


def findings_page(findings: list[dict], rules_by_id: dict[str, dict]) -> None:
    st.markdown(
        '<div class="muted-note">💡 Ein <b>Finding</b> bedeutet: Eine Detection-Regel hat '
        'ein auffälliges Muster erkannt. Es ist ein Hinweis zur Prüfung – keine automatische '
        'Bestätigung eines Angriffs.</div>',
        unsafe_allow_html=True,
    )
    severity_col, rule_col, search_col, date_col = st.columns([1, 1.15, 1.45, 1.1])
    rows = multiselect_filter(severity_col, "Severity", findings, "severity")
    rows = multiselect_filter(rule_col, "Regel", rows, "rule_id")
    rows = filter_text(
        rows,
        search_col.text_input("Suche", key="finding_search", placeholder="Wort oder Beschreibung …"),
    )
    date_range = date_col.date_input("Zeitraum (UTC)", value=[], key="finding_dates")
    if len(date_range) == 2:
        start_date, end_date = (str(value) for value in date_range)
        rows = [
            row for row in rows
            if start_date <= str(row.get("detected_at", ""))[:10] <= end_date
        ]

    filter_actions = st.columns([1, 4])
    filter_actions[0].button(
        "Filter zurücksetzen",
        key="reset_finding_filters",
        on_click=reset_finding_filters,
        help="Setzt Severity, Regel, Suche und Zeitraum zurück.",
    )
    st.caption(f"{len(rows)} von {len(findings)} geladenen Findings")
    if not rows:
        empty_state("Nichts gefunden", "Passe die Filter an oder prüfe später erneut.", "🔎")
        return

    export_columns = ["rule_id", "detected_at", "severity", "description", "event_count"]
    export_csv = pd.DataFrame(rows).reindex(columns=export_columns).to_csv(index=False).encode("utf-8-sig")
    st.download_button(
        "Findings als CSV exportieren",
        data=export_csv,
        file_name="minisoc-findings.csv",
        mime="text/csv",
        key="export_findings_csv",
    )

    severity_rank = {key: index for index, key in enumerate(("critical", "high", "medium", "low"))}
    rows = sorted(
        rows,
        key=lambda item: (
            severity_rank.get(item.get("severity"), 9),
            str(item.get("detected_at", "")),
        ),
    )
    for index, finding in enumerate(rows):
        severity = str(finding.get("severity", "unknown"))
        label, color = SEVERITY.get(severity, (severity, "#a9bbd0"))
        rule_id = str(finding.get("rule_id", "unbekannt"))
        st.markdown(
            '<div class="finding-card" style="--accent:{}">'
            '<div class="finding-title">{} · {}</div>'
            '<div class="finding-meta">{} UTC &nbsp;·&nbsp; {} Events &nbsp;·&nbsp; {}</div>'
            '</div>'.format(
                color,
                escape(label),
                escape(rule_title(rule_id)),
                escape(str(finding.get("detected_at", ""))[:19]),
                int(finding.get("event_count", 0)),
                escape(rule_id),
            ),
            unsafe_allow_html=True,
        )
        with st.expander("Details und Einordnung", expanded=(index == 0 and severity in {"critical", "high"})):
            st.write(finding.get("description", "Keine Beschreibung verfügbar."))
            rule = rules_by_id.get(rule_id)
            if rule:
                st.markdown("**Dazugehörige Detection-Regel**")
                st.write(rule.get("description", "Keine Regelbeschreibung verfügbar."))
                st.caption(
                    f"Schwelle: {rule.get('threshold', 1)} Events · "
                    f"Zeitfenster: {rule.get('window_seconds', 60)} Sekunden"
                )
            st.json(finding)


def events_page(events: list[dict]) -> None:
    st.markdown(
        '<div class="muted-note">🔍 Suche und Filter durchsuchen die geladenen Events. '
        'Rohlogs bleiben standardmäßig ausgeblendet, da sie sensible Inhalte enthalten können.</div>',
        unsafe_allow_html=True,
    )
    top = st.columns(3)
    rows = multiselect_filter(top[0], "Aktivität", events, "action")
    rows = multiselect_filter(top[1], "Host", rows, "host")
    rows = multiselect_filter(top[2], "Benutzer", rows, "user")
    bottom = st.columns(3)
    rows = multiselect_filter(bottom[0], "Quell-IP", rows, "src_ip")
    rows = multiselect_filter(bottom[1], "Quelle", rows, "source")
    query = bottom[2].text_input("Freitextsuche", key="event_search", placeholder="z. B. sshd oder root")
    include_raw = st.checkbox(
        "Rohlogs in die Suche einbeziehen (können sensible Daten enthalten)",
        value=False,
        key="event_search_raw",
    )
    rows = filter_text(rows, query, include_raw=include_raw)

    filter_actions = st.columns([1, 4])
    filter_actions[0].button(
        "Filter zurücksetzen",
        key="reset_event_filters",
        on_click=reset_event_filters,
        help="Setzt alle Event-Filter und die Freitextsuche zurück.",
    )
    st.caption(f"{len(rows)} von {len(events)} geladenen Events")
    if not rows:
        empty_state("Keine passenden Events", "Ändere die Filter oder entferne den Suchbegriff.", "🧩")
        return

    export_columns = ["id", "timestamp", "host", "action", "user", "src_ip", "source"]
    export_csv = pd.DataFrame(rows).reindex(columns=export_columns).to_csv(index=False).encode("utf-8-sig")
    st.download_button(
        "Events als CSV exportieren",
        data=export_csv,
        file_name="minisoc-events.csv",
        mime="text/csv",
        key="export_events_csv",
    )

    selected = selectable_table(
        [
            {
                "Zeit (UTC)": row.get("timestamp"),
                "Host": row.get("host"),
                "Aktivität": ACTIONS.get(row.get("action"), str(row.get("action", "Unbekannt"))),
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
            st.write(
                f"**{ACTIONS.get(event.get('action'), event.get('action'))}** · "
                f"{event.get('host')} · {event.get('timestamp')}"
            )
            detail_cols = st.columns(3)
            detail_cols[0].metric("Benutzer", event.get("user") or "–")
            detail_cols[1].metric("Quell-IP", event.get("src_ip") or "–")
            detail_cols[2].metric("Quelle", event.get("source") or "–")
            st.json({field: value for field, value in event.items() if field != "raw"})
            with st.expander("Original-Log anzeigen", expanded=False):
                st.caption("Rohlogs können Benutzernamen, IP-Adressen oder andere sensible Inhalte enthalten.")
                st.code(event.get("raw") or "Für dieses Event ist kein Rohlog gespeichert.", language=None)


def rules_page(rules: list[dict]) -> None:
    if not rules:
        st.error("Die Regeldatei konnte nicht geladen werden.")
        return
    st.markdown(
        f'<div class="muted-note">🧠 Das Mini-SOC hat aktuell <b>{len(rules)} Regeln</b> '
        'in der YAML-Konfiguration. Jede Regel sucht nach einem bestimmten Muster – '
        'keine einzelne Regel sieht automatisch den ganzen PC.</div>',
        unsafe_allow_html=True,
    )
    severity_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    ordered = sorted(
        rules,
        key=lambda rule: (severity_order.get(rule.get("severity"), 9), str(rule.get("id", ""))),
    )
    for rule in ordered:
        rule_id = str(rule.get("id", "unbekannt"))
        severity = str(rule.get("severity", "unknown"))
        severity_label, color = SEVERITY.get(severity, (severity, "#a9bbd0"))
        action = (rule.get("match") or {}).get("action")
        threshold = rule.get("threshold", 1)
        window = rule.get("window_seconds", 60)
        with st.expander(f"{severity_label}  ·  {rule_title(rule_id)}"):
            st.write(rule.get("description", "Keine Beschreibung verfügbar."))
            metric_cards([
                ("Schwelle", threshold, color),
                ("Zeitfenster", f"{window} s", "#56c5f5"),
                ("Gruppierung", rule.get("group_by") or "keine", "#b6a2ff"),
            ])
            st.markdown("**Was bedeutet das?**")
            st.write(WHY.get(action, "Diese Regel prüft eine definierte Kombination aus Event-Feldern."))
            if rule.get("distinct_by"):
                st.write(
                    f"Zusätzlich werden mindestens {rule.get('min_distinct')} verschiedene "
                    f"Werte im Feld {rule.get('distinct_by')} verlangt."
                )
            st.caption(
                "Wichtig: Schwellen sind Startwerte für das Zielnetz. Normale Wartung "
                "oder Administrationsaufgaben können ebenfalls ein Muster auslösen."
            )
            with st.expander("Technische YAML-Konfiguration"):
                st.json(rule)


def _status_card(title: str, status: str, description: str, color: str) -> None:
    st.markdown(
        '<div class="status-card"><strong><i class="status-dot" style="--dot:{}"></i>{}</strong>'
        '<span><b>{}</b><br/>{}</span></div>'.format(
            color, escape(title), escape(status), escape(description)
        ),
        unsafe_allow_html=True,
    )


def status_page(
    loaded_at: str,
    events: list[dict],
    findings: list[dict],
    rule_count: int,
    log_sources: list[dict],
    audit_entries: list[dict],
    windows_sources: list[dict],
) -> None:
    st.markdown(
        '<div class="muted-note">🩺 Diese Seite zeigt, was in diesem Dashboard-Lauf '
        'erfolgreich abgefragt wurde und welche Module im Projekt vorhanden sind. '
        'Sie ist <b>kein vollständiger Live-Healthcheck</b> des PCs.</div>',
        unsafe_allow_html=True,
    )
    metric_cards([
        ("Events geladen", len(events), "#56c5f5"),
        ("Findings geladen", len(findings), "#b6a2ff"),
        ("Detection-Regeln", rule_count, "#4adea0"),
    ])
    st.caption(f"Datenbankabfrage erfolgreich · letzter Dashboard-Lauf: {loaded_at}")
    st.subheader("Komponenten im Überblick")
    latest_collector = next(
        (
            item for item in audit_entries
            if item.get("event_type") in {"poll_success", "correlation_success"}
        ),
        None,
    )
    latest_error = next(
        (item for item in audit_entries if item.get("event_type") in {"poll_error", "correlation_error"}),
        None,
    )
    if latest_collector:
        collector_status = f"Zuletzt erfolgreich: {str(latest_collector.get('occurred_at', ''))[:19]} UTC"
        collector_color = "#4adea0"
        collector_detail = "Ein erfolgreicher Poll wurde im Audit-Verlauf gespeichert. Das ist kein Echtzeit-Prozessmonitor."
    elif windows_sources:
        collector_status = "Windows-Quellen registriert"
        collector_color = "#fbbf5a"
        collector_detail = "Ein Cursor ist vorhanden; daraus lässt sich nicht sicher ableiten, ob der Collector gerade läuft."
    else:
        collector_status = "Noch kein erfolgreicher Poll protokolliert"
        collector_color = "#fbbf5a"
        collector_detail = "Starte den passenden Collector und prüfe danach den Audit-Verlauf."
    if latest_error:
        collector_detail += f" Letzter protokollierter Fehler: {latest_error.get('event_type')}."

    left, right = st.columns(2)
    with left:
        _status_card("SQLite Storage", "Abfrage erfolgreich", "Events und Findings wurden aus der lokalen Datenbank gelesen.", "#4adea0")
        _status_card("Collector", collector_status, collector_detail, collector_color)
        _status_card("Normalizer", "Parser vorhanden", "Vereinheitlicht konfigurierte Linux-Auth-/Syslog-Quellen und ausgewählte Windows-Ereignisse.", "#56c5f5")
    with right:
        _status_card("Detection Engine", "Regeln geladen" if rule_count else "Regeln nicht verfügbar", "YAML-Regeln sind geladen; die laufende Auswertung erfolgt durch den Collector, nicht durch das Dashboard.", "#4adea0" if rule_count else "#ff6b7a")
        _status_card("Anomalieerkennung", "Noch nicht in der Collector-Pipeline aktiv", "Das Isolation-Forest-Modul ist vorhanden, trainiert und bewertet aber noch keine laufenden Events automatisch.", "#fbbf5a")
        telegram = telegram_delivery_enabled()
        _status_card(
            "Telegram Alerter",
            "Explizit aktiviert" if telegram else "Deaktiviert",
            "Versand benötigt Zugangsdaten und telegram_alerts: true in config/sources.yaml. Ohne beide Voraussetzungen wird nichts gesendet.",
            "#4adea0" if telegram else "#899bb0",
        )

    st.subheader("Konfigurierte Linux-Logquellen")
    if not log_sources and not windows_sources:
        st.warning(
            "Noch keine Logquelle registriert. Lege die Linux- oder Windows-Quellkonfiguration "
            "an und starte den passenden Collector-Dienst."
        )
    elif log_sources:
        latest_by_source = {}
        for audit in audit_entries:
            source_id = audit.get("source_id")
            if source_id and source_id not in latest_by_source:
                latest_by_source[source_id] = audit
        source_rows = []
        for source in log_sources:
            audit = latest_by_source.get(source["source_id"])
            generation = (
                get_generation(source["active_generation_id"])
                if source.get("active_generation_id") else None
            )
            source_rows.append({
                "Quelle": source["source_id"],
                "Pfad": source["configured_path"],
                "Letzter Lauf": audit.get("event_type") if audit else "Noch kein Lauf",
                "Zeit (UTC)": str(audit.get("occurred_at", ""))[:19] if audit else "–",
                "Generation": generation.get("status") if generation else "Noch nicht geöffnet",
                "Offset (Bytes)": generation.get("byte_offset") if generation else 0,
            })
        st.dataframe(source_rows, hide_index=True, width="stretch")

    st.subheader("Konfigurierte Windows Event Log Quellen")
    if windows_sources:
        st.dataframe(
            [
                {
                    "Quelle": source["source_id"],
                    "Kanal": source["channel"],
                    "Initialisiert": "Ja" if source["initialized"] else "Noch nicht",
                    "Letzte Record-ID": source["last_record_id"],
                    "Cursor-Version": source["cursor_version"],
                    "Generation": source["generation_id"][:8],
                    "Aktualisiert (UTC)": str(source["updated_at"])[:19],
                }
                for source in windows_sources
            ],
            hide_index=True,
            width="stretch",
        )
    else:
        st.info("Noch keine Windows Event Log Quelle registriert.")

    st.subheader("Letzte Collector-Aktivitäten")
    if audit_entries:
        st.dataframe(
            [
                {
                    "Zeit (UTC)": str(item.get("occurred_at", ""))[:19],
                    "Quelle": item.get("source_id"),
                    "Aktion": item.get("event_type"),
                    "Details": str(item.get("details", {})),
                }
                for item in audit_entries[:15]
            ],
            hide_index=True,
            width="stretch",
        )
    else:
        st.info("Noch keine Collector-Aktivitäten in der Datenbank.")

    st.subheader("Funktionsgrenzen – transparent angezeigt")
    pending = [
        ("🧩", "Vollständige Endpoint-Telemetrie", "Ausgewählte Prozessstarts, Dienste und optional blockierte Verbindungen sind abgedeckt. Vollständige Netzwerk-, Datei- und Autostart-Überwachung fehlt."),
        ("🧠", "Anomalieerkennung", "Isolation Forest ist ein separates Modul; automatisches Training und Scoring im Collector sind noch nicht integriert."),
        ("🔐", "Remote-Zugriff", "Das Dashboard ist nur für lokale Nutzung gedacht. Remote-Betrieb bleibt ohne Authentifizierung und Zugriffsschutz deaktiviert."),
        ("🗂️", "Automatische Aufbewahrung", "Geprüfte Backups und Wiederherstellung in eine neue Datei sind verfügbar. Automatische Datenbereinigung und externe Sicherungsplanung fehlen."),
    ]
    for icon, title, description in pending:
        st.markdown(f"**{icon} {title}**  \n{description}")


def setup_page(
    events: list[dict],
    findings: list[dict],
    log_sources: list[dict],
    windows_sources: list[dict],
) -> None:
    """Guided, read-only setup and source diagnostics."""
    st.markdown(
        '<div class="muted-note">🧭 Diese Seite prüft die lokale Einrichtung. '
        'Die Windows-Kanalprüfung liest höchstens einen Datensatz pro aktivierter Quelle '
        'und speichert nichts. Sie verändert weder Berechtigungen noch Collector-Cursor.</div>',
        unsafe_allow_html=True,
    )

    database_path = ROOT / DB_PATH
    virtual_python = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    windows_config = ROOT / "config" / "windows-sources.yaml"
    linux_config = ROOT / "config" / "sources.yaml"

    checks = [
        {
            "Komponente": "Lokale Datenbank",
            "Status": "OK" if database_path.exists() else "Wird beim Start angelegt",
            "Details": str(database_path.relative_to(ROOT)),
        },
        {
            "Komponente": "Virtuelle Python-Umgebung",
            "Status": "OK" if virtual_python.is_file() else "Nicht gefunden",
            "Details": str(virtual_python.relative_to(ROOT)),
        },
    ]
    if os.name == "nt":
        checks.append({
            "Komponente": "Windows-Konfiguration",
            "Status": "OK" if windows_config.is_file() else "Fehlt",
            "Details": str(windows_config.relative_to(ROOT)),
        })
    else:
        checks.append({
            "Komponente": "Linux-Konfiguration",
            "Status": "OK" if linux_config.is_file() else "Nicht angelegt",
            "Details": str(linux_config.relative_to(ROOT)),
        })

    st.subheader("Einrichtungscheck")
    st.dataframe(checks, hide_index=True, width="stretch")
    summary = st.columns(3)
    summary[0].metric("Gespeicherte Events (geladen)", len(events))
    summary[1].metric("Findings (geladen)", len(findings))
    summary[2].metric("Registrierte Quellen", len(log_sources) + len(windows_sources))

    if os.name == "nt":
        st.subheader("Windows-Ereigniskanäle prüfen")
        st.write(
            "Der Check fragt jeden aktivierten Kanal direkt über Windows ab. "
            "Er startet den Collector nicht und benötigt keine Schreibrechte."
        )
        run_check = st.button(
            "Leserechte jetzt prüfen",
            type="primary",
            key="run_windows_channel_diagnostics",
        )
        if run_check or "windows_channel_diagnostics" not in st.session_state:
            with st.spinner("Prüfe die aktivierten Windows-Kanäle ..."):
                try:
                    st.session_state["windows_channel_diagnostics"] = inspect_windows_channels(
                        windows_config
                    )
                    st.session_state.pop("windows_channel_diagnostics_error", None)
                except Exception as exc:
                    st.session_state["windows_channel_diagnostics"] = []
                    st.session_state["windows_channel_diagnostics_error"] = (
                        f"{type(exc).__name__}: {str(exc)[:240]}"
                    )

        diagnostic_error = st.session_state.get("windows_channel_diagnostics_error")
        if diagnostic_error:
            st.error(
                "Die Windows-Konfiguration konnte nicht geprüft werden. "
                f"Details: {diagnostic_error}"
            )
            st.caption(
                "Prüfe, ob config/windows-sources.yaml vorhanden ist und nur unterstützte "
                "Kanäle (Security, System oder die optionalen PowerShell-Kanäle) enthält."
            )
        else:
            results = st.session_state.get("windows_channel_diagnostics", [])
            if results:
                st.dataframe(
                    [
                        {
                            "Kanal": item["channel"],
                            "Status": {
                                "ok": "Lesbar",
                                "permission_denied": "Keine Leseberechtigung",
                                "error": "Prüfung fehlgeschlagen",
                            }.get(item["status"], item["status"]),
                            "Details": item["detail"],
                        }
                        for item in results
                    ],
                    hide_index=True,
                    width="stretch",
                )
                failed = [item for item in results if item["status"] != "ok"]
                if not failed:
                    st.success("Alle aktivierten Windows-Kanäle sind lesbar.")
                elif any(item["status"] == "permission_denied" for item in failed):
                    blocked = ", ".join(item["channel"] for item in failed if item["status"] == "permission_denied")
                    st.error(f"Für diese Kanäle fehlt dem aktuellen Windows-Benutzer der Lesezugriff: {blocked}.")
                    st.warning(
                        "Der Installer richtet absichtlich keinen Autostart ein, solange ein "
                        "aktivierter Kanal nicht lesbar ist. Lass nur die Leseberechtigung "
                        "für den genannten Kanal gezielt freigeben. Das Mini-SOC ändert keine "
                        "Windows-Sicherheitsrechte und soll nicht pauschal als Administrator laufen."
                    )
                    st.info(
                        "Der Installer kann nach einer ausdrücklichen Bestätigung im "
                        "eingeschränkten Modus fortfahren. Dabei werden nur Kanäle mit "
                        "eindeutig verweigertem Lesezugriff deaktiviert; die vorherige "
                        "Konfiguration wird gesichert. Ohne Security-Kanal fehlen Login- "
                        "und Security-Log-Erkennungen. Du kannst einen Kanal später in "
                        "config/windows-sources.yaml wieder mit enabled: true aktivieren, "
                        "sobald der Lesezugriff funktioniert."
                    )
                else:
                    st.error("Mindestens ein Kanal konnte nicht geprüft werden. Details stehen in der Tabelle.")
            else:
                st.info(
                    "Es sind keine aktiven Windows-Kanäle diagnostiziert worden. "
                    "Prüfe die lokale Windows-Konfiguration."
                )
    else:
        st.subheader("Linux-Logquellen")
        if not linux_config.is_file():
            st.warning(
                "Noch keine config/sources.yaml gefunden. Kopiere config/sources.example.yaml "
                "und trage die Pfade zu deinen lokalen Auth-/Syslog-Dateien ein."
            )
        elif log_sources:
            st.success(f"{len(log_sources)} Linux-Quelle(n) sind bereits in der Datenbank registriert.")
        else:
            st.info("Konfiguration ist vorhanden; ein erfolgreicher Collector-Poll wurde noch nicht registriert.")

    st.subheader("So läuft die Einrichtung ab")
    steps = st.columns(3)
    steps[0].markdown("**1 · Laufzeit und Abhängigkeiten**")
    steps[0].caption("Python, virtuelle Umgebung und Projektpakete werden lokal installiert.")
    steps[1].markdown("**2 · Quellen und Tests**")
    steps[1].caption("Aktivierte Logquellen werden lesend geprüft; anschließend laufen Tests und ein Collector-Probelauf.")
    steps[2].markdown("**3 · Autostart und Dashboard**")
    steps[2].caption("Erst nach erfolgreichen Prüfungen werden die beiden Benutzer-Aufgaben eingerichtet.")

    st.subheader("Was das Mini-SOC überwacht")
    st.write(
        "Es verarbeitet konfigurierte Authentifizierungs- und ausgewählte Windows-Ereignisse. "
        "Es ist kein vollständiger Virenschutz und noch kein vollständiger Endpoint-Monitor. "
        "Es führt keine automatischen Gegenmaßnahmen aus."
    )


def backups_page() -> None:
    """Create and verify backups; restores are always written to a new file."""
    database_path = ROOT / DB_PATH
    backups_dir = ROOT / "backups"
    restores_dir = ROOT / "restores"

    st.markdown(
        '<div class="muted-note">💾 Backups enthalten sensible Sicherheitsereignisse. '
        'Sie werden lokal gespeichert. Eine Wiederherstellung ersetzt niemals automatisch '
        'die aktive Datenbank, sondern erzeugt eine separate Datei.</div>',
        unsafe_allow_html=True,
    )
    st.subheader("Datenbank sichern")
    if not database_path.is_file():
        st.warning("Die Datenbankdatei wurde noch nicht angelegt. Starte zuerst den Collector oder das Dashboard.")
    else:
        if st.button("Jetzt geprüftes Backup erstellen", type="primary", key="create_database_backup"):
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            destination = backups_dir / f"soc-{stamp}.sqlite3"
            try:
                result = backup_database(database_path, destination)
                st.success(
                    f"Backup erstellt und geprüft: {destination.relative_to(ROOT)} "
                    f"({result.size_bytes:,} Bytes, Integrität: {result.integrity})."
                )
            except (BackupError, OSError) as exc:
                st.error(f"Backup fehlgeschlagen: {exc}")

    st.subheader("Vorhandene Backups")
    backups = sorted(
        (item for item in backups_dir.glob("soc-*.sqlite3") if item.is_file()),
        key=lambda item: item.stat().st_mtime,
        reverse=True,
    ) if backups_dir.is_dir() else []
    if not backups:
        st.info("Noch keine Sicherung vorhanden. Erstelle oben dein erstes geprüftes Backup.")
        return

    labels = [str(item.relative_to(ROOT)) for item in backups]
    selected_label = st.selectbox("Backup auswählen", labels, key="selected_backup")
    selected = ROOT / selected_label
    st.caption(f"Größe: {selected.stat().st_size:,} Bytes · geändert: {datetime.fromtimestamp(selected.stat().st_mtime).astimezone().strftime('%Y-%m-%d %H:%M:%S %Z')}")

    verify_col, restore_col = st.columns(2)
    if verify_col.button("Backup erneut prüfen", key="verify_selected_backup"):
        try:
            result = verify_database(selected)
            st.success(
                f"Integrität: {result.integrity} · Schema: {result.schema_version} · "
                f"Tabellen: {result.table_count}."
            )
        except (BackupError, OSError) as exc:
            st.error(f"Backup-Prüfung fehlgeschlagen: {exc}")

    if restore_col.button("In separate Datei wiederherstellen", key="restore_selected_backup"):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        destination = restores_dir / f"soc-restored-{stamp}.sqlite3"
        try:
            result = restore_database(selected, destination)
            st.success(
                f"Wiederherstellung geprüft: {destination.relative_to(ROOT)} "
                f"({result.size_bytes:,} Bytes). Die aktive Datenbank blieb unverändert."
            )
        except (BackupError, OSError) as exc:
            st.error(f"Wiederherstellung fehlgeschlagen: {exc}")

    st.caption(
        "Backups und wiederhergestellte Kopien werden nicht automatisch gelöscht. "
        "Bewahre sie nur so lange auf, wie du sie benötigst, und schütze den Ordner vor fremdem Zugriff."
    )


def telegram_delivery_enabled() -> bool:
    """Return true only when both credentials and explicit local opt-in exist."""
    if not all(os.environ.get(key) for key in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")):
        return False
    config_path = ROOT / "config" / "sources.yaml"
    try:
        with config_path.open("r", encoding="utf-8") as handle:
            config = yaml.safe_load(handle)
    except (OSError, yaml.YAMLError):
        return False
    return isinstance(config, dict) and config.get("telegram_alerts") is True


def info_page(rule_count: int) -> None:
    telegram_configured = telegram_delivery_enabled()
    st.subheader("Konfiguration")
    left, right = st.columns(2)
    with left:
        _status_card("Datenbank", "SQLite", "Lokale Speicherung unter data/soc.db.", "#56c5f5")
        _status_card("Detection-Regeln", f"{rule_count} geladen", "Regeldefinitionen stehen in src/detectors/rules.yaml.", "#4adea0")
    with right:
        _status_card(
            "Telegram",
            "Konfiguriert" if telegram_configured else "Nicht konfiguriert",
            "Es wird nur geprüft, ob Umgebungsvariablen vorhanden sind – niemals deren Inhalt.",
            "#4adea0" if telegram_configured else "#899bb0",
        )
        _status_card("Oberfläche", "Read-only", "Diese App ändert weder System- noch Detector-Einstellungen.", "#56c5f5")

    st.subheader("Datenschutz & Sicherheit")
    st.markdown(
        """
- **Rohlogs:** werden im Event-Explorer nicht standardmäßig angezeigt. Sie können sensible Benutzernamen, IP-Adressen und weitere Inhalte enthalten.
- **Secrets:** Telegram-Token und Chat-ID werden nur auf Vorhandensein geprüft. Ihre Werte werden nicht in der Oberfläche ausgegeben.
- **Netzwerk:** Das Dashboard ist lokal gedacht. Remote-Betrieb bleibt ohne Authentifizierung und Zugriffsschutz deaktiviert.
- **Datenhaltung:** Events und Findings werden lokal in SQLite gespeichert. Geprüfte Online-Backups und Wiederherstellungen in eine separate Datei sind im Bereich „Backup & Wiederherstellung“ verfügbar; automatische Bereinigung ist nicht enthalten.
"""
    )
    st.info(
        "Die Ereignis- und Finding-Daten bleiben read-only. Die Backup-Seite darf zusätzlich "
        "eine geprüfte Kopie erstellen oder in eine neue Datei wiederherstellen; die aktive "
        "Datenbank wird dabei nicht überschrieben."
    )


# Sidebar labels and the AppTest navigation key remain stable.
st.sidebar.markdown(
    '<div class="soc-brand"><div class="soc-brand-icon">🛡️</div>'
    '<div><div class="soc-brand-title">MINI-SOC</div>'
    '<div class="soc-brand-sub">SECURITY COMMAND CENTER</div></div></div>',
    unsafe_allow_html=True,
)
st.sidebar.markdown("**Navigation**")
page = st.sidebar.radio("Navigation", list(PAGES), key="main_navigation", label_visibility="collapsed")
st.sidebar.divider()
st.sidebar.markdown("**Betriebsmodus**")
st.sidebar.markdown('<div class="soc-pill warning">● Snapshot · Event-Daten read-only</div>', unsafe_allow_html=True)
st.sidebar.caption("Lokale Ansicht · Collector läuft als separater Prozess")
st.sidebar.caption("Rohlogs werden standardmäßig ausgeblendet.")
refresh_seconds = st.sidebar.selectbox(
    "Automatische Aktualisierung",
    [0, 10, 30, 60],
    index=0,
    format_func=lambda value: "Aus" if value == 0 else f"Alle {value} Sekunden",
    key="dashboard_refresh_interval",
)
st.sidebar.caption("Aktualisiert nur die Anzeige – startet keinen Collector.")

icon, headline, description = PAGES[page]
st.markdown(
    '<div class="hero">'
    '<div class="hero-top">LOCAL SECURITY · COMMAND CENTER</div>'
    '<h1>{} {}</h1><p>{}</p>'
    '<div class="hero-meta"><span class="soc-pill">🛡️ Mini-SOC</span>'
    '<span class="soc-pill warning">● Snapshot-Modus</span>'
    '<span class="soc-pill">🔒 Read-only</span></div></div>'.format(
        escape(icon), escape(headline), escape(description)
    ),
    unsafe_allow_html=True,
)

header_left, header_right = st.columns([4, 1])
with header_left:
    st.caption("Lokale Sicherheitsdaten · Zeitstempel in Tabellen sind UTC")
with header_right:
    if st.button("↻ Neu laden", type="primary", use_container_width=True, help="Führt die lokalen Datenbankabfragen erneut aus."):
        st.rerun()

@st.fragment(run_every=refresh_seconds or None)
def render_dashboard_content() -> None:
    try:
        init_db()
        events = get_recent_events(MAX_EVENTS)
        findings = get_recent_findings(MAX_FINDINGS)
    except Exception as exc:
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
    try:
        log_sources = get_log_sources()
        windows_sources = get_windows_eventlog_sources()
        audit_entries = get_recent_audit_entries(100)
    except Exception as exc:
        log_sources = []
        windows_sources = []
        audit_entries = []
        st.warning(f"Collector-Status konnte nicht geladen werden ({type(exc).__name__}).")

    st.caption(f"Lokale Datenbank · zuletzt aktualisiert: {loaded_at}")
    if page == "Übersicht":
        overview_page(events, findings)
    elif page == "Einrichtung & Diagnose":
        setup_page(events, findings, log_sources, windows_sources)
    elif page == "Findings / Alarme":
        findings_page(findings, rules_by_id)
    elif page == "Events / Log-Explorer":
        events_page(events)
    elif page == "Detection-Regeln":
        rules_page(rules_cache)
    elif page == "Systemstatus":
        status_page(loaded_at, events, findings, len(rules_cache), log_sources, audit_entries, windows_sources)
    elif page == "Backup & Wiederherstellung":
        backups_page()
    else:
        info_page(len(rules_cache))

    st.divider()
    st.caption(
        "Mini-SOC · Lokaler Sicherheitsprototyp mit begrenzter Endpoint-Abdeckung. "
        "Findings sind Hinweise zur Prüfung, keine automatischen Urteile."
    )


render_dashboard_content()
