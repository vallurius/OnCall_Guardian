"""Settings page: Configurable thresholds, Groq LLM settings, demo scenarios, and reset controls."""

from __future__ import annotations

from typing import Optional

import streamlit as st

from src.config import AVAILABLE_GROQ_MODELS
from src.database.sqlite_store import SQLiteStore
from src.models import AIAnalysisStatus, MonitoringSettings
from src.services.ai_analysis_service import AIAnalysisService
from src.services.monitoring_service import MonitoringService
from src.services.scenario_service import SCENARIO_MAP, SCENARIOS, ScenarioService


def render_settings_page(
    store: SQLiteStore,
    scenario_service: ScenarioService,
    monitoring_service: MonitoringService,
    ai_analysis_service: Optional[AIAnalysisService] = None,
) -> None:
    """Render the Settings, Thresholds, Groq AI Config, Scenario Selection, and Reset page."""
    st.title("Settings & Demo Scenarios")
    st.caption(
        "Configure alert thresholds, Groq GenAI model preferences, switch simulated failure scenarios, "
        "or reset persisted demo data."
    )

    settings = store.load_settings()

    # 1. Demo Scenario Selection
    st.markdown(
        '<div class="section-header">Demo Scenario Selection</div>',
        unsafe_allow_html=True,
    )
    scenario_keys = [s.key for s in SCENARIOS]
    current_idx = (
        scenario_keys.index(settings.active_scenario)
        if settings.active_scenario in scenario_keys
        else 0
    )

    selected_key = st.selectbox(
        "Select Demo Scenario",
        options=scenario_keys,
        index=current_idx,
        format_func=lambda key: SCENARIO_MAP[key].label,
    )
    st.info(SCENARIO_MAP[selected_key].description)

    sc_col1, sc_col2, _ = st.columns([1.3, 1.8, 2.0])
    with sc_col1:
        if st.button("Apply Scenario", use_container_width=True, key="apply_scenario_btn"):
            scenario_def = scenario_service.apply_scenario(selected_key)
            st.success(
                f"Applied scenario '{scenario_def.label}'. "
                "Go to Live Monitoring and click 'Run Monitoring' to evaluate."
            )
            st.rerun()
    with sc_col2:
        if st.button(
            "Apply Scenario & Run Monitoring",
            type="primary",
            use_container_width=True,
            key="apply_and_run_btn",
        ):
            scenario_def = scenario_service.apply_scenario(selected_key)
            updated_settings = store.load_settings()
            report = monitoring_service.run_monitoring(updated_settings)
            ai_ok = sum(
                1
                for rec in report.ai_analyses
                if rec.status == AIAnalysisStatus.SUCCESS.value
            )
            ai_note = f", {ai_ok} AI analyzed" if report.ai_analyses else ""
            st.success(
                f"Applied '{scenario_def.label}' and executed monitoring: "
                f"{report.run_record.alerts_detected} alert(s), "
                f"{report.run_record.incidents_created} opened, "
                f"{report.run_record.incidents_updated} deduplicated, "
                f"{report.run_record.incidents_resolved} auto-resolved{ai_note}."
            )
            st.rerun()

    st.markdown("<div style='height: 0.9rem;'></div>", unsafe_allow_html=True)

    # 2. GenAI Configuration (Groq)
    st.markdown(
        '<div class="section-header">GenAI Incident Analysis (Groq)</div>',
        unsafe_allow_html=True,
    )
    groq_ready = ai_analysis_service.is_llm_configured() if ai_analysis_service else False
    if groq_ready:
        st.markdown(
            '<span class="pill pill-green">&#9679; GROQ_API_KEY CONFIGURED</span> '
            '<span style="font-size:0.84rem;color:#94A3B8;">'
            "Loaded securely from environment variables (never stored in SQLite)."
            "</span>",
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            '<span class="pill pill-amber">&#9679; GROQ_API_KEY NOT SET</span> '
            '<span style="font-size:0.84rem;color:#94A3B8;">'
            "Set <code>GROQ_API_KEY</code> in your environment or <code>.env</code> file to enable AI analysis. "
            "Monitoring continues normally without it."
            "</span>",
            unsafe_allow_html=True,
        )

    st.markdown("<div style='height: 0.45rem;'></div>", unsafe_allow_html=True)

    with st.form("groq_settings_form"):
        preset_options = list(AVAILABLE_GROQ_MODELS) + ["Custom..."]
        is_preset = settings.groq_model in AVAILABLE_GROQ_MODELS
        default_select_idx = (
            preset_options.index(settings.groq_model)
            if is_preset
            else len(preset_options) - 1
        )

        g_col1, g_col2 = st.columns(2)
        with g_col1:
            selected_model = st.selectbox(
                "Groq LLM Model",
                options=preset_options,
                index=default_select_idx,
                help="Select a Groq chat completion model for structured JSON incident analysis.",
            )
        with g_col2:
            custom_model = st.text_input(
                "Custom Model ID (used when 'Custom...' is selected)",
                value="" if is_preset else settings.groq_model,
                placeholder="e.g. llama-3.3-70b-versatile",
            )

        auto_analyze = st.checkbox(
            "Automatically analyze newly detected incidents during monitoring runs",
            value=bool(settings.auto_analyze_new_incidents),
            help="When enabled and GROQ_API_KEY is set, new incidents receive automatic Groq triage without blocking monitoring.",
        )

        save_ai = st.form_submit_button("Save AI Settings", type="primary")
        if save_ai:
            final_model = (
                custom_model.strip()
                if selected_model == "Custom..."
                else selected_model
            )
            if not final_model:
                st.error("Please provide a valid Groq model ID.")
            else:
                settings.groq_model = final_model
                settings.auto_analyze_new_incidents = bool(auto_analyze)
                store.save_settings(settings)
                st.success(f"Saved Groq AI settings (model: {final_model}).")
                st.rerun()

    st.markdown("<div style='height: 0.9rem;'></div>", unsafe_allow_html=True)

    # 3. Configurable Monitoring Thresholds
    st.markdown(
        '<div class="section-header">Configurable Monitoring Thresholds</div>',
        unsafe_allow_html=True,
    )
    with st.form("thresholds_form"):
        st.subheader("AWS SQS Thresholds")
        sqs_c1, sqs_c2 = st.columns(2)
        with sqs_c1:
            sqs_dlq_threshold = st.number_input(
                "DLQ Alert Threshold (messages >=)",
                min_value=1,
                max_value=1000,
                value=int(settings.sqs_dlq_alert_threshold),
                step=1,
                help="Trigger a RED alert when a Dead Letter Queue contains at least this many messages.",
            )
        with sqs_c2:
            sqs_warning_depth = st.number_input(
                "Primary Queue Warning Depth (AMBER)",
                min_value=5,
                max_value=10000,
                value=int(settings.sqs_warning_queue_depth),
                step=5,
                help="Show an AMBER health indicator on non-DLQ queues when visible depth exceeds this value.",
            )

        st.divider()
        st.subheader("Splunk Error Spike Thresholds & Baselines")
        sp_c1, sp_c2, sp_c3 = st.columns(3)
        with sp_c1:
            splunk_spike_mult = st.number_input(
                "Critical Spike Multiplier (RED)",
                min_value=1.2,
                max_value=10.0,
                value=float(settings.splunk_spike_multiplier),
                step=0.1,
                help="Alert when current errors >= baseline * multiplier.",
            )
        with sp_c2:
            splunk_warn_mult = st.number_input(
                "Warning Multiplier (AMBER)",
                min_value=1.1,
                max_value=10.0,
                value=float(settings.splunk_warning_multiplier),
                step=0.1,
                help="Show AMBER warning when current errors >= baseline * warning multiplier.",
            )
        with sp_c3:
            splunk_min_delta = st.number_input(
                "Minimum Excess Error Delta",
                min_value=1,
                max_value=500,
                value=int(settings.splunk_min_error_delta),
                step=1,
                help="Minimum error count above baseline required before triggering a spike incident.",
            )

        st.caption("Per-Page Baseline Error Counts (15-minute window)")
        b1, b2, b3 = st.columns(3)
        with b1:
            shop_baseline = st.number_input(
                "Shop Baseline",
                min_value=1,
                max_value=1000,
                value=int(settings.splunk_baselines.get("Shop", 25)),
                step=1,
            )
        with b2:
            configure_baseline = st.number_input(
                "Configure Baseline",
                min_value=1,
                max_value=1000,
                value=int(settings.splunk_baselines.get("Configure", 18)),
                step=1,
            )
        with b3:
            checkout_baseline = st.number_input(
                "Checkout Baseline",
                min_value=1,
                max_value=1000,
                value=int(settings.splunk_baselines.get("Checkout", 12)),
                step=1,
            )

        st.divider()
        st.subheader("Dynatrace Rules")
        st.caption(
            "Dynatrace triggers an incident whenever a monitored service reports status RED. "
            "Services reporting AMBER display an amber warning indicator in Live Monitoring."
        )

        save_submitted = st.form_submit_button("Save Thresholds", type="primary")
        if save_submitted:
            if splunk_warn_mult > splunk_spike_mult:
                st.error(
                    "Splunk Warning Multiplier must be less than or equal to Critical Spike Multiplier."
                )
            else:
                updated = MonitoringSettings(
                    sqs_dlq_alert_threshold=int(sqs_dlq_threshold),
                    sqs_warning_queue_depth=int(sqs_warning_depth),
                    splunk_spike_multiplier=float(splunk_spike_mult),
                    splunk_warning_multiplier=float(splunk_warn_mult),
                    splunk_min_error_delta=int(splunk_min_delta),
                    splunk_baselines={
                        "Shop": int(shop_baseline),
                        "Configure": int(configure_baseline),
                        "Checkout": int(checkout_baseline),
                    },
                    active_scenario=settings.active_scenario,
                    groq_model=settings.groq_model,
                    auto_analyze_new_incidents=settings.auto_analyze_new_incidents,
                )
                store.save_settings(updated)
                st.success("Monitoring thresholds saved to SQLite.")
                st.rerun()

    st.markdown("<div style='height: 1rem;'></div>", unsafe_allow_html=True)

    # 4. Reset Demo Data with Confirmation
    st.markdown(
        '<div class="section-header">Reset Demo Data</div>',
        unsafe_allow_html=True,
    )
    st.warning(
        "Resetting demo data permanently clears all incidents, AI analyses, audit timelines, and "
        "monitoring execution logs from SQLite, restores default thresholds, and resets "
        "simulated JSON files to 'All systems healthy'."
    )
    if st.session_state.pop("_clear_reset_checkbox", False):
        st.session_state["confirm_reset_demo_data"] = False
        st.success("Demo data reset to clean healthy state.")

    confirm_reset = st.checkbox(
        "I confirm I want to erase all demo incidents and restore default healthy data.",
        key="confirm_reset_demo_data",
    )
    if st.button(
        "Reset Demo Data",
        disabled=not confirm_reset,
        type="secondary",
        key="reset_demo_data_btn",
    ):
        scenario_service.reset_demo_data()
        st.session_state["_clear_reset_checkbox"] = True
        st.rerun()
