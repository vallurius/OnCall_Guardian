"""AI On-Call Guardian — Main Streamlit Application Entrypoint."""

from __future__ import annotations

import html

import streamlit as st

from src.config import DATA_DIR, DEFAULT_DB_PATH
from src.database.sqlite_store import SQLiteStore
from src.services.ai_analysis_service import AIAnalysisService
from src.services.incident_service import IncidentService
from src.services.llm_service import GroqLLMService
from src.services.monitoring_service import MonitoringService
from src.services.scenario_service import SCENARIO_MAP, ScenarioService
from src.ui.dashboard_page import render_dashboard_page
from src.ui.incidents_page import render_incidents_page
from src.ui.live_monitoring_page import render_live_monitoring_page
from src.ui.settings_page import render_settings_page
from src.ui.styles import inject_custom_styles, render_health_pill

st.set_page_config(
    page_title="AI On-Call Guardian",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)


def init_services():
    """Initialize backend services and ensure SQLite & mock data files are ready."""
    store = SQLiteStore(DEFAULT_DB_PATH)
    scenario_service = ScenarioService(store=store, data_dir=DATA_DIR)
    scenario_service.ensure_mock_files_exist()
    incident_service = IncidentService(store=store)
    llm_service = GroqLLMService()
    ai_analysis_service = AIAnalysisService(store=store, llm_service=llm_service)
    monitoring_service = MonitoringService(
        store=store,
        incident_service=incident_service,
        data_dir=DATA_DIR,
        ai_analysis_service=ai_analysis_service,
    )
    return (
        store,
        scenario_service,
        incident_service,
        monitoring_service,
        ai_analysis_service,
    )


def main() -> None:
    inject_custom_styles()
    (
        store,
        scenario_service,
        incident_service,
        monitoring_service,
        ai_analysis_service,
    ) = init_services()

    settings = store.load_settings()
    live_results = monitoring_service.inspect_live_status(settings)
    incident_counts = incident_service.get_incident_summary_counts()
    overall_health = monitoring_service.compute_overall_health(
        results=live_results,
        active_incident_count=incident_counts["active"],
        critical_incident_count=incident_counts["critical_active"],
    )
    scenario_label = (
        SCENARIO_MAP[settings.active_scenario].label
        if settings.active_scenario in SCENARIO_MAP
        else settings.active_scenario
    )
    groq_pill = (
        '<span class="pill pill-purple">&#9679; GROQ READY</span>'
        if ai_analysis_service.is_llm_configured()
        else '<span class="pill pill-slate">&#9679; GROQ KEY NOT SET</span>'
    )

    with st.sidebar:
        st.markdown(
            """
            <div class="guardian-brand">
                <div class="guardian-brand-title">&#128737; AI On-Call Guardian</div>
                <div class="guardian-brand-sub">Reliability &amp; GenAI Triage · Phase 2</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        page = st.radio(
            "Navigation",
            options=[
                "Dashboard",
                "Live Monitoring",
                "Incident Management",
                "Settings",
            ],
            label_visibility="collapsed",
        )

        st.divider()
        st.markdown(
            f"""
            <div style="font-size: 0.82rem; color: #94A3B8; margin-bottom: 0.45rem;">
                <strong>System Status</strong><br/>
                <div style="margin-top: 0.3rem;">{render_health_pill(overall_health)}</div>
            </div>
            <div style="font-size: 0.82rem; color: #94A3B8; margin-top: 0.55rem;">
                <strong>GenAI Triage</strong><br/>
                <div style="margin-top: 0.3rem;">{groq_pill}</div>
            </div>
            <div style="font-size: 0.82rem; color: #94A3B8; margin-top: 0.65rem;">
                <strong>Active Incidents:</strong> <span style="color:#F8FAFC;">{incident_counts['active']}</span><br/>
                <strong>Critical:</strong> <span style="color:#F87171;">{incident_counts['critical_active']}</span><br/>
                <strong>Scenario:</strong> <span style="color:#38BDF8;">{html.escape(scenario_label)}</span><br/>
                <strong>Model:</strong> <span style="color:#C4B5FD;">{html.escape(settings.groq_model)}</span>
            </div>
            """,
            unsafe_allow_html=True,
        )

    if page == "Dashboard":
        render_dashboard_page(store, monitoring_service, incident_service)
    elif page == "Live Monitoring":
        render_live_monitoring_page(store, monitoring_service)
    elif page == "Incident Management":
        render_incidents_page(incident_service, ai_analysis_service=ai_analysis_service)
    elif page == "Settings":
        render_settings_page(
            store,
            scenario_service,
            monitoring_service,
            ai_analysis_service=ai_analysis_service,
        )


if __name__ == "__main__":
    main()
