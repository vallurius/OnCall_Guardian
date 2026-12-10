"""Dashboard page: Executive operations overview, KPIs, and interactive charts."""

from __future__ import annotations

import html

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.database.sqlite_store import SQLiteStore
from src.models import HealthStatus, MonitoringSource
from src.services.incident_service import IncidentService
from src.services.monitoring_service import MonitoringService
from src.services.scenario_service import SCENARIO_MAP
from src.ui.styles import (
    format_timestamp,
    render_health_pill,
    render_kpi_card,
    render_severity_pill,
    render_status_pill,
)


def render_dashboard_page(
    store: SQLiteStore,
    monitoring_service: MonitoringService,
    incident_service: IncidentService,
) -> None:
    """Render the main Operations Dashboard page."""
    st.title("Operations Dashboard")
    st.caption(
        "Real-time operational health across AWS SQS Dead Letter Queues, "
        "Splunk application error logs, and Dynatrace service health."
    )

    settings = store.load_settings()
    live_results = monitoring_service.inspect_live_status(settings)
    incident_counts = incident_service.get_incident_summary_counts()
    latest_run = monitoring_service.get_latest_run()

    overall_health = monitoring_service.compute_overall_health(
        results=live_results,
        active_incident_count=incident_counts["active"],
        critical_incident_count=incident_counts["critical_active"],
    )

    scenario_def = SCENARIO_MAP.get(settings.active_scenario)
    scenario_label = scenario_def.label if scenario_def else settings.active_scenario
    last_run_text = (
        format_timestamp(latest_run.executed_at) if latest_run else "Not executed yet"
    )

    banner_class = {
        "HEALTHY": "health-banner-healthy",
        "DEGRADED": "health-banner-degraded",
        "CRITICAL": "health-banner-critical",
    }.get(overall_health, "health-banner-degraded")

    health_color = {
        "HEALTHY": "#34D399",
        "DEGRADED": "#FBBF24",
        "CRITICAL": "#F87171",
    }.get(overall_health, "#F8FAFC")

    banner_col, action_col = st.columns([5, 1.3], vertical_alignment="center")
    with banner_col:
        st.markdown(
            f"""
            <div class="health-banner {banner_class}">
                <div>
                    <div class="health-banner-label">Overall System Health</div>
                    <div class="health-banner-value" style="color: {health_color};">
                        {html.escape(overall_health)}
                    </div>
                </div>
                <div class="health-banner-meta">
                    <div><strong>Active Scenario:</strong> {html.escape(scenario_label)}</div>
                    <div><strong>Last Monitoring Run:</strong> {html.escape(last_run_text)}</div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with action_col:
        if st.button("Run Monitoring", type="primary", use_container_width=True, key="dash_run_btn"):
            report = monitoring_service.run_monitoring(settings)
            st.toast(
                f"Run complete: {report.run_record.alerts_detected} alert(s), "
                f"{report.run_record.incidents_created} opened, "
                f"{report.run_record.incidents_resolved} auto-resolved."
            )
            st.rerun()

    # KPI Row
    sqs_count = sum(1 for r in live_results if r.source == MonitoringSource.SQS)
    splunk_count = sum(1 for r in live_results if r.source == MonitoringSource.SPLUNK)
    dyna_count = sum(1 for r in live_results if r.source == MonitoringSource.DYNATRACE)

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.markdown(
            render_kpi_card(
                label="Total Services Monitored",
                value=str(len(live_results)),
                subtext=f"{sqs_count} SQS · {splunk_count} Splunk · {dyna_count} Dynatrace",
                accent_color="#38BDF8",
            ),
            unsafe_allow_html=True,
        )
    with c2:
        active_color = "#F87171" if incident_counts["active"] > 0 else "#34D399"
        st.markdown(
            render_kpi_card(
                label="Active Incidents",
                value=str(incident_counts["active"]),
                subtext=f"{incident_counts['open']} open · {incident_counts['acknowledged']} acknowledged",
                accent_color=active_color,
            ),
            unsafe_allow_html=True,
        )
    with c3:
        crit_color = "#EF4444" if incident_counts["critical_active"] > 0 else "#34D399"
        st.markdown(
            render_kpi_card(
                label="Critical Incidents",
                value=str(incident_counts["critical_active"]),
                subtext="Active P1 critical alerts requiring action",
                accent_color=crit_color,
            ),
            unsafe_allow_html=True,
        )
    with c4:
        st.markdown(
            render_kpi_card(
                label="Resolved Incidents",
                value=str(incident_counts["resolved"]),
                subtext=f"{incident_counts['total']} total historical incidents recorded",
                accent_color="#34D399",
            ),
            unsafe_allow_html=True,
        )

    st.markdown("<div style='height: 1rem;'></div>", unsafe_allow_html=True)

    # Charts Row
    chart_left, chart_right = st.columns([1.05, 1.45])

    with chart_left:
        st.markdown(
            '<div class="section-header">Incident Distribution by Monitoring Source</div>',
            unsafe_allow_html=True,
        )
        sources = ["AWS SQS", "Splunk", "Dynatrace"]
        active_vals = [incident_counts["active_by_source"].get(s, 0) for s in sources]
        resolved_vals = [
            max(
                0,
                incident_counts["by_source"].get(s, 0)
                - incident_counts["active_by_source"].get(s, 0),
            )
            for s in sources
        ]

        fig_dist = go.Figure()
        fig_dist.add_trace(
            go.Bar(
                name="Active",
                x=sources,
                y=active_vals,
                marker_color="#EF4444",
                text=active_vals,
                textposition="auto",
            )
        )
        fig_dist.add_trace(
            go.Bar(
                name="Resolved",
                x=sources,
                y=resolved_vals,
                marker_color="#10B981",
                text=resolved_vals,
                textposition="auto",
            )
        )
        fig_dist.update_layout(
            barmode="group",
            paper_bgcolor="rgba(17, 24, 39, 0.9)",
            plot_bgcolor="rgba(17, 24, 39, 0.0)",
            font=dict(color="#E2E8F0", size=12),
            margin=dict(l=20, r=20, t=25, b=20),
            height=330,
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            yaxis=dict(
                title="Incidents",
                gridcolor="rgba(148, 163, 184, 0.14)",
                dtick=1,
                rangemode="tozero",
            ),
            xaxis=dict(gridcolor="rgba(148, 163, 184, 0.08)"),
        )
        st.plotly_chart(fig_dist, use_container_width=True)

    with chart_right:
        st.markdown(
            '<div class="section-header">Splunk Error Trends (Shop, Configure, Checkout)</div>',
            unsafe_allow_html=True,
        )
        trends = monitoring_service.get_historical_error_trends()
        if trends:
            df_trends = pd.DataFrame(trends)
            fig_trend = go.Figure()
            line_styles = {
                "Shop": "#38BDF8",
                "Configure": "#A78BFA",
                "Checkout": "#F97316",
            }
            for page_name, color in line_styles.items():
                if page_name in df_trends.columns:
                    fig_trend.add_trace(
                        go.Scatter(
                            x=df_trends["timestamp"],
                            y=df_trends[page_name],
                            mode="lines+markers",
                            name=f"{page_name} Errors",
                            line=dict(color=color, width=2.5),
                            marker=dict(size=6),
                        )
                    )
                    baseline_val = settings.splunk_baselines.get(page_name)
                    if baseline_val is not None:
                        fig_trend.add_trace(
                            go.Scatter(
                                x=df_trends["timestamp"],
                                y=[baseline_val] * len(df_trends),
                                mode="lines",
                                name=f"{page_name} Baseline ({baseline_val})",
                                line=dict(color=color, width=1.1, dash="dot"),
                                opacity=0.55,
                                showlegend=False,
                            )
                        )
            fig_trend.update_layout(
                paper_bgcolor="rgba(17, 24, 39, 0.9)",
                plot_bgcolor="rgba(17, 24, 39, 0.0)",
                font=dict(color="#E2E8F0", size=12),
                margin=dict(l=20, r=20, t=25, b=20),
                height=330,
                legend=dict(
                    orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1
                ),
                yaxis=dict(
                    title="Error Count (15m window)",
                    gridcolor="rgba(148, 163, 184, 0.14)",
                    rangemode="tozero",
                ),
                xaxis=dict(
                    title="Time Interval",
                    gridcolor="rgba(148, 163, 184, 0.08)",
                ),
                hovermode="x unified",
            )
            st.plotly_chart(fig_trend, use_container_width=True)
        else:
            st.info("No historical Splunk trend data available.")

    # Source health summary + active incidents snapshot
    st.markdown("<div style='height: 0.5rem;'></div>", unsafe_allow_html=True)
    snap_left, snap_right = st.columns([1, 1.4])

    with snap_left:
        st.markdown(
            '<div class="section-header">Live Telemetry Health by Source</div>',
            unsafe_allow_html=True,
        )
        for source_enum in (
            MonitoringSource.SQS,
            MonitoringSource.SPLUNK,
            MonitoringSource.DYNATRACE,
        ):
            src_results = [r for r in live_results if r.source == source_enum]
            reds = sum(1 for r in src_results if r.health_status == HealthStatus.RED)
            ambers = sum(1 for r in src_results if r.health_status == HealthStatus.AMBER)
            greens = sum(1 for r in src_results if r.health_status == HealthStatus.GREEN)
            worst = (
                "RED" if reds > 0 else ("AMBER" if ambers > 0 else "GREEN")
            )
            border_cls = f"monitor-card-{worst.lower()}"
            st.markdown(
                f"""
                <div class="monitor-card {border_cls}">
                    <div class="monitor-card-header">
                        <span class="monitor-card-title">{html.escape(source_enum.value)}</span>
                        {render_health_pill(worst)}
                    </div>
                    <div class="monitor-metrics-row">
                        <span><strong>{len(src_results)}</strong> monitored</span>
                        <span><strong>{greens}</strong> green</span>
                        <span><strong>{ambers}</strong> amber</span>
                        <span><strong>{reds}</strong> red</span>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

    with snap_right:
        st.markdown(
            '<div class="section-header">Active Incidents Snapshot</div>',
            unsafe_allow_html=True,
        )
        active_incidents = incident_service.list_active_incidents()
        if not active_incidents:
            st.success(
                "No active incidents. All monitored conditions are currently clear or resolved."
            )
        else:
            for inc in active_incidents[:5]:
                st.markdown(
                    f"""
                    <div class="monitor-card monitor-card-red">
                        <div class="monitor-card-header">
                            <span class="monitor-card-title">
                                {html.escape(inc.incident_id)} · {html.escape(inc.affected_service)}
                            </span>
                            <span>
                                {render_severity_pill(inc.severity)}
                                {render_status_pill(inc.status)}
                            </span>
                        </div>
                        <div class="monitor-card-desc">{html.escape(inc.description)}</div>
                        <div class="monitor-metrics-row">
                            <span><strong>Source:</strong> {html.escape(inc.source)}</span>
                            <span><strong>Occurrences:</strong> {inc.occurrence_count}</span>
                            <span><strong>Detected:</strong> {html.escape(format_timestamp(inc.created_at))}</span>
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            if len(active_incidents) > 5:
                st.caption(
                    f"Showing 5 of {len(active_incidents)} active incidents. "
                    "Open Incident Management for full controls."
                )
