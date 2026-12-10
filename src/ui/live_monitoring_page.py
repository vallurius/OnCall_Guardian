"""Live Monitoring page: Real-time SQS, Splunk, and Dynatrace telemetry & manual execution."""

from __future__ import annotations

import html
from typing import List

import streamlit as st

from src.database.sqlite_store import SQLiteStore
from src.models import (
    AIAnalysisStatus,
    HealthStatus,
    MonitoringCheckResult,
    MonitoringSource,
)
from src.services.monitoring_service import MonitoringService
from src.services.scenario_service import SCENARIO_MAP
from src.ui.styles import format_timestamp, render_health_pill, render_severity_pill


def _section_status_summary(results: List[MonitoringCheckResult]) -> str:
    greens = sum(1 for r in results if r.health_status == HealthStatus.GREEN)
    ambers = sum(1 for r in results if r.health_status == HealthStatus.AMBER)
    reds = sum(1 for r in results if r.health_status == HealthStatus.RED)
    return (
        f'<span class="pill pill-green">{greens} GREEN</span> '
        f'<span class="pill pill-amber">{ambers} AMBER</span> '
        f'<span class="pill pill-red">{reds} RED</span>'
    )


def _render_sqs_section(results: List[MonitoringCheckResult]) -> None:
    st.markdown(
        f"""
        <div class="section-header" style="display:flex;justify-content:space-between;align-items:center;">
            <span>AWS SQS — Dead Letter &amp; Primary Queues</span>
            <span>{_section_status_summary(results)}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )
    cols = st.columns(2)
    for idx, res in enumerate(results):
        m = res.metrics
        border_cls = f"monitor-card-{res.health_status.value.lower()}"
        queue_type = (
            '<span class="pill pill-blue">DLQ</span>'
            if m.get("is_dlq")
            else '<span class="pill pill-slate">PRIMARY</span>'
        )
        sev_pill = render_severity_pill(res.severity.value) if res.severity else ""
        threshold_info = (
            f"<span><strong>Alert Threshold:</strong> &gt;= {m['dlq_threshold']}</span>"
            if m.get("is_dlq")
            else ""
        )
        with cols[idx % 2]:
            st.markdown(
                f"""
                <div class="monitor-card {border_cls}">
                    <div class="monitor-card-header">
                        <span class="monitor-card-title">{html.escape(res.service_name)}</span>
                        <span>{queue_type} {sev_pill} {render_health_pill(res.health_status.value)}</span>
                    </div>
                    <div class="monitor-card-desc">{html.escape(res.description)}</div>
                    <div class="monitor-metrics-row">
                        <span><strong>Messages:</strong> {m.get('messages_available', 0)}</span>
                        <span><strong>In-Flight:</strong> {m.get('messages_in_flight', 0)}</span>
                        <span><strong>Oldest Age:</strong> {m.get('oldest_message_age_seconds', 0)}s</span>
                        <span><strong>Region:</strong> {html.escape(str(m.get('region', '-')))}</span>
                        {threshold_info}
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )


def _render_splunk_section(results: List[MonitoringCheckResult]) -> None:
    st.markdown(
        f"""
        <div class="section-header" style="display:flex;justify-content:space-between;align-items:center;">
            <span>Splunk — Application Error Log Monitors (Shop, Configure, Checkout)</span>
            <span>{_section_status_summary(results)}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )
    cols = st.columns(3)
    for idx, res in enumerate(results):
        m = res.metrics
        border_cls = f"monitor-card-{res.health_status.value.lower()}"
        sev_pill = render_severity_pill(res.severity.value) if res.severity else ""
        pct = m.get("pct_change", 0.0)
        pct_prefix = "+" if pct >= 0 else ""
        with cols[idx % 3]:
            st.markdown(
                f"""
                <div class="monitor-card {border_cls}">
                    <div class="monitor-card-header">
                        <span class="monitor-card-title">{html.escape(res.service_name)}</span>
                        <span>{sev_pill} {render_health_pill(res.health_status.value)}</span>
                    </div>
                    <div class="monitor-card-desc">{html.escape(res.description)}</div>
                    <div class="monitor-metrics-row">
                        <span><strong>Errors:</strong> {m.get('current_error_count', 0)}</span>
                        <span><strong>Baseline:</strong> {m.get('baseline_error_count', 0)}</span>
                        <span><strong>Ratio:</strong> {m.get('spike_ratio', 0):.2f}x ({pct_prefix}{pct:.1f}%)</span>
                        <span><strong>Threshold:</strong> {m.get('spike_threshold', 2.0):.2f}x</span>
                        <span><strong>Top Code:</strong> {html.escape(str(m.get('top_error_code', '-')))}</span>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )


def _render_dynatrace_section(results: List[MonitoringCheckResult]) -> None:
    st.markdown(
        f"""
        <div class="section-header" style="display:flex;justify-content:space-between;align-items:center;">
            <span>Dynatrace — Service Health &amp; Golden Signals</span>
            <span>{_section_status_summary(results)}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )
    cols = st.columns(2)
    for idx, res in enumerate(results):
        m = res.metrics
        border_cls = f"monitor-card-{res.health_status.value.lower()}"
        sev_pill = render_severity_pill(res.severity.value) if res.severity else ""
        tier_pill = f'<span class="pill pill-slate">{html.escape(str(m.get("tier", "")).upper())}</span>'
        with cols[idx % 2]:
            st.markdown(
                f"""
                <div class="monitor-card {border_cls}">
                    <div class="monitor-card-header">
                        <span class="monitor-card-title">{html.escape(res.service_name)}</span>
                        <span>{tier_pill} {sev_pill} {render_health_pill(res.health_status.value)}</span>
                    </div>
                    <div class="monitor-card-desc">{html.escape(res.description)}</div>
                    <div class="monitor-metrics-row">
                        <span><strong>Availability:</strong> {m.get('availability_pct', 0):.2f}%</span>
                        <span><strong>Error Rate:</strong> {m.get('error_rate_pct', 0):.1f}%</span>
                        <span><strong>P95 Latency:</strong> {m.get('p95_latency_ms', 0)} ms</span>
                        <span><strong>Throughput:</strong> {m.get('throughput_rpm', 0)} rpm</span>
                        <span><strong>Host Group:</strong> {html.escape(str(m.get('host_group', '-')))}</span>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )


def render_live_monitoring_page(
    store: SQLiteStore,
    monitoring_service: MonitoringService,
) -> None:
    """Render the Live Monitoring page with SQS, Splunk, and Dynatrace sections."""
    st.title("Live Monitoring")
    st.caption(
        "Inspect live simulated telemetry and run an automated monitoring sweep "
        "to open, deduplicate, or auto-resolve incidents."
    )

    settings = store.load_settings()
    latest_run = monitoring_service.get_latest_run()
    scenario_def = SCENARIO_MAP.get(settings.active_scenario)
    scenario_label = scenario_def.label if scenario_def else settings.active_scenario

    col_btn, col_ts, col_scen = st.columns([1.2, 2.0, 1.8], vertical_alignment="center")
    with col_btn:
        run_clicked = st.button(
            "Run Monitoring",
            type="primary",
            use_container_width=True,
            key="live_run_monitoring_btn",
        )
    with col_ts:
        last_ts = (
            format_timestamp(latest_run.executed_at)
            if latest_run
            else "Never executed"
        )
        st.markdown(
            f"""
            <div class="kpi-card" style="padding: 0.65rem 0.9rem;">
                <div class="kpi-label" style="margin-bottom: 0.15rem;">Last Monitoring Execution</div>
                <div style="font-size: 0.98rem; font-weight: 600; color: #F8FAFC;">
                    {html.escape(last_ts)}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with col_scen:
        st.markdown(
            f"""
            <div class="kpi-card" style="padding: 0.65rem 0.9rem;">
                <div class="kpi-label" style="margin-bottom: 0.15rem;">Active Simulated Scenario</div>
                <div style="font-size: 0.98rem; font-weight: 600; color: #38BDF8;">
                    {html.escape(scenario_label)}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    if run_clicked:
        report = monitoring_service.run_monitoring(settings)
        ai_ok = sum(
            1 for rec in report.ai_analyses if rec.status == AIAnalysisStatus.SUCCESS.value
        )
        ai_failed = sum(
            1 for rec in report.ai_analyses if rec.status == AIAnalysisStatus.FAILED.value
        )
        ai_suffix = ""
        if ai_ok or ai_failed:
            ai_suffix = f", {ai_ok} AI analyzed" + (
                f" ({ai_failed} AI failed — monitoring unaffected)" if ai_failed else ""
            )
        st.session_state["last_monitoring_feedback"] = (
            f"Monitoring run {report.run_record.run_id} completed at "
            f"{format_timestamp(report.run_record.executed_at)} — "
            f"{report.run_record.alerts_detected} alert(s) detected, "
            f"{report.run_record.incidents_created} new incident(s) created, "
            f"{report.run_record.incidents_updated} existing incident(s) deduplicated, "
            f"{report.run_record.incidents_resolved} incident(s) auto-resolved{ai_suffix}."
        )
        st.rerun()

    feedback = st.session_state.pop("last_monitoring_feedback", None)
    if feedback:
        st.success(feedback)

    st.markdown("<div style='height: 0.5rem;'></div>", unsafe_allow_html=True)

    results = monitoring_service.inspect_live_status(settings)
    sqs_results = [r for r in results if r.source == MonitoringSource.SQS]
    splunk_results = [r for r in results if r.source == MonitoringSource.SPLUNK]
    dynatrace_results = [r for r in results if r.source == MonitoringSource.DYNATRACE]

    _render_sqs_section(sqs_results)
    st.markdown("<div style='height: 0.65rem;'></div>", unsafe_allow_html=True)
    _render_splunk_section(splunk_results)
    st.markdown("<div style='height: 0.65rem;'></div>", unsafe_allow_html=True)
    _render_dynatrace_section(dynatrace_results)
