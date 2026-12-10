"""Incident Management page: Filtering, triage actions, AI analysis, timestamps, and audit history."""

from __future__ import annotations

import html
from typing import Any, Dict, List, Optional

import pandas as pd
import streamlit as st

from src.models import AIAnalysisStatus, Incident, IncidentAIAnalysisRecord, IncidentStatus
from src.services.ai_analysis_service import AIAnalysisService
from src.services.incident_service import IncidentService
from src.ui.styles import (
    format_timestamp,
    render_kpi_card,
    render_severity_pill,
    render_status_pill,
)


def _render_confidence_pill(confidence: str) -> str:
    upper = str(confidence or "MEDIUM").upper()
    if upper == "HIGH":
        return '<span class="pill pill-red">HIGH CONFIDENCE</span>'
    if upper == "MEDIUM":
        return '<span class="pill pill-amber">MEDIUM CONFIDENCE</span>'
    return '<span class="pill pill-slate">LOW CONFIDENCE</span>'


def _render_ai_analysis_section(
    incident: Incident,
    analysis_record: Optional[IncidentAIAnalysisRecord],
    ai_analysis_service: Optional[AIAnalysisService],
) -> None:
    """Render the structured AI Analysis section inside an incident's detail view."""
    if ai_analysis_service is None:
        return

    has_success = (
        analysis_record is not None
        and analysis_record.status == AIAnalysisStatus.SUCCESS.value
        and isinstance(analysis_record.analysis_data, dict)
    )
    has_failure = (
        analysis_record is not None
        and analysis_record.status == AIAnalysisStatus.FAILED.value
    )
    is_configured = ai_analysis_service.is_llm_configured()

    # Header bar inside expander or panel
    expander_label = (
        f"AI Analysis — {analysis_record.analysis_data.get('incident_title', incident.affected_service)}"
        if has_success
        else f"AI Analysis ({incident.incident_id})"
    )

    with st.expander(expander_label, expanded=has_success or has_failure):
        hdr_left, hdr_right = st.columns([3.3, 1.3], vertical_alignment="center")
        with hdr_left:
            if has_success and analysis_record is not None:
                token_str = (
                    f"{analysis_record.total_tokens} tokens "
                    f"({analysis_record.prompt_tokens or 0} in / {analysis_record.completion_tokens or 0} out)"
                    if analysis_record.total_tokens is not None
                    else "Token usage N/A"
                )
                st.markdown(
                    f"""
                    <div style="display:flex;flex-wrap:wrap;gap:0.45rem;align-items:center;">
                        <span class="pill pill-purple">GROQ AI ANALYSIS</span>
                        <span class="pill pill-slate">{html.escape(analysis_record.model_name)}</span>
                        <span style="font-size:0.8rem;color:#94A3B8;">
                            <strong>Generated:</strong> {html.escape(format_timestamp(analysis_record.generated_at))}
                            &nbsp;&middot;&nbsp;
                            <strong>Latency:</strong> {analysis_record.latency_ms} ms
                            &nbsp;&middot;&nbsp;
                            <strong>Usage:</strong> {html.escape(token_str)}
                        </span>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            elif has_failure and analysis_record is not None:
                st.markdown(
                    f"""
                    <div style="display:flex;flex-wrap:wrap;gap:0.45rem;align-items:center;">
                        <span class="pill pill-red">AI ANALYSIS FAILED</span>
                        <span class="pill pill-slate">{html.escape(analysis_record.model_name)}</span>
                        <span style="font-size:0.8rem;color:#94A3B8;">
                            <strong>Attempted:</strong> {html.escape(format_timestamp(analysis_record.generated_at))}
                        </span>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            else:
                st.markdown(
                    '<span class="pill pill-slate">NOT ANALYZED YET</span> '
                    '<span style="font-size:0.82rem;color:#94A3B8;">'
                    "Run Groq AI triage to generate root-cause hypotheses, troubleshooting steps, and cross-source correlation."
                    "</span>",
                    unsafe_allow_html=True,
                )

        with hdr_right:
            button_label = "Regenerate Analysis" if has_success else "Analyze Incident"
            button_key = f"ai_analyze_{incident.incident_id}"
            if st.button(
                button_label,
                key=button_key,
                type="secondary" if has_success else "primary",
                use_container_width=True,
            ):
                with st.spinner(f"Running Groq analysis for {incident.incident_id}..."):
                    result_record = ai_analysis_service.analyze_incident(
                        incident_id=incident.incident_id,
                        force_regenerate=has_success,
                    )
                if result_record.status == AIAnalysisStatus.SUCCESS.value:
                    if result_record.from_cache:
                        st.toast(
                            f"Loaded cached AI analysis for {incident.incident_id} (incident unchanged)."
                        )
                    else:
                        st.toast(
                            f"AI analysis completed for {incident.incident_id} ({result_record.latency_ms} ms)."
                        )
                else:
                    st.toast(
                        f"AI analysis failed for {incident.incident_id}: {result_record.error_message}"
                    )
                st.rerun()

        if not is_configured and not has_success:
            st.info(
                "Groq API key is not configured (`GROQ_API_KEY`). Copy `.env.example` to `.env`, "
                "set `GROQ_API_KEY`, and restart the app to run live AI analysis. Monitoring continues normally."
            )

        if has_failure and analysis_record is not None:
            st.warning(
                f"Last AI analysis attempt could not complete: {analysis_record.error_message}"
            )
            return

        if not has_success or analysis_record is None or not analysis_record.analysis_data:
            return

        data: Dict[str, Any] = analysis_record.analysis_data

        # Title, Executive Summary, Recommended Severity, Business Impact
        rec_sev = str(data.get("recommended_severity", incident.severity))
        st.markdown(
            f"""
            <div class="ai-panel">
                <div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;margin-bottom:0.45rem;">
                    <span style="font-size:1.02rem;font-weight:700;color:#F8FAFC;">
                        {html.escape(str(data.get('incident_title', incident.affected_service)))}
                    </span>
                    <span>
                        <span style="font-size:0.74rem;color:#94A3B8;margin-right:0.3rem;">AI Recommended Severity:</span>
                        {render_severity_pill(rec_sev)}
                    </span>
                </div>
                <div style="font-size:0.88rem;color:#E2E8F0;margin-bottom:0.55rem;">
                    <strong>Executive Summary:</strong> {html.escape(str(data.get('executive_summary', '')))}
                </div>
                <div style="font-size:0.84rem;color:#CBD5E1;margin-bottom:0.4rem;">
                    <strong>Technical Explanation:</strong> {html.escape(str(data.get('technical_explanation', '')))}
                </div>
                <div style="font-size:0.84rem;color:#CBD5E1;margin-bottom:0.4rem;">
                    <strong>Severity Rationale:</strong> {html.escape(str(data.get('severity_rationale', '')))}
                </div>
                <div style="font-size:0.84rem;color:#FDE68A;">
                    <strong>Potential Business Impact:</strong> {html.escape(str(data.get('potential_business_impact', '')))}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        # Clearly separated Observed Facts vs AI Hypotheses
        col_facts, col_hyp = st.columns(2)
        with col_facts:
            facts: List[str] = list(data.get("observed_facts", []))
            facts_li = "".join(
                f"<li style='margin-bottom:0.25rem;'>{html.escape(str(item))}</li>"
                for item in facts
            )
            affected: List[str] = list(data.get("affected_services", []))
            affected_pills = " ".join(
                f'<span class="pill pill-blue">{html.escape(str(svc))}</span>'
                for svc in affected
            )
            st.markdown(
                f"""
                <div class="ai-facts-box">
                    <div class="ai-sublabel" style="color:#38BDF8;">
                        Observed Facts (Verified Monitoring Telemetry)
                    </div>
                    <ul style="margin:0 0 0.6rem 1.1rem;padding:0;font-size:0.84rem;color:#E2E8F0;">
                        {facts_li}
                    </ul>
                    <div class="ai-sublabel" style="color:#94A3B8;margin-top:0.4rem;">
                        Affected Services
                    </div>
                    <div style="display:flex;flex-wrap:wrap;gap:0.35rem;">{affected_pills}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )

        with col_hyp:
            root_causes: List[Dict[str, Any]] = list(data.get("possible_root_causes", []))
            causes_html_parts: List[str] = []
            for item in root_causes:
                hyp_text = html.escape(str(item.get("hypothesis", "")))
                conf_pill = _render_confidence_pill(str(item.get("confidence", "MEDIUM")))
                evidence_items = item.get("supporting_evidence", [])
                ev_str = (
                    "<div style='font-size:0.78rem;color:#94A3B8;margin-top:0.2rem;'>"
                    "<strong>Supporting evidence:</strong> "
                    + "; ".join(html.escape(str(e)) for e in evidence_items)
                    + "</div>"
                    if evidence_items
                    else ""
                )
                causes_html_parts.append(
                    f"<div style='margin-bottom:0.55rem;'>"
                    f"<div>{conf_pill} <span style='font-size:0.85rem;color:#F8FAFC;'>{hyp_text}</span></div>"
                    f"{ev_str}</div>"
                )
            st.markdown(
                f"""
                <div class="ai-hypothesis-box">
                    <div class="ai-sublabel" style="color:#C4B5FD;">
                        Possible Root Causes (AI Hypotheses &mdash; Unconfirmed)
                    </div>
                    {''.join(causes_html_parts)}
                </div>
                """,
                unsafe_allow_html=True,
            )

        # Troubleshooting Steps & Missing Evidence
        col_steps, col_missing = st.columns(2)
        with col_steps:
            st.markdown("**Recommended Troubleshooting Steps**")
            for idx, step in enumerate(data.get("recommended_troubleshooting_steps", []), start=1):
                st.markdown(f"{idx}. {step}")

        with col_missing:
            st.markdown("**Missing Evidence Required to Confirm Root Cause**")
            for gap in data.get("missing_evidence", []):
                st.markdown(f"- {gap}")

        # Incident Correlation Section
        correlation = data.get("incident_correlation") or {}
        related_links: List[Dict[str, Any]] = list(correlation.get("related_incidents", []))
        corr_summary = str(correlation.get("correlation_summary", ""))
        shared_impact = correlation.get("shared_impact_hypothesis")

        st.markdown("**Potentially Related Incidents (Cross-Source Correlation — Not Confirmed Causation)**")
        if corr_summary:
            st.caption(corr_summary)
        if shared_impact:
            st.markdown(
                f"<div style='font-size:0.83rem;color:#FDE68A;margin-bottom:0.45rem;'>"
                f"<strong>Shared Impact Hypothesis:</strong> {html.escape(str(shared_impact))}"
                f"</div>",
                unsafe_allow_html=True,
            )
        if not related_links:
            st.caption("No potentially related active incidents identified from current telemetry.")
        else:
            for link in related_links:
                st.markdown(
                    f"""
                    <div class="ai-corr-card">
                        <div style="display:flex;justify-content:space-between;align-items:center;gap:0.4rem;margin-bottom:0.25rem;">
                            <span style="font-size:0.86rem;font-weight:700;color:#F8FAFC;">
                                {html.escape(str(link.get('incident_id', '')))} &mdash; {html.escape(str(link.get('affected_service', '')))}
                            </span>
                            <span>
                                <span class="pill pill-blue">{html.escape(str(link.get('source', '')))}</span>
                                {_render_confidence_pill(str(link.get('confidence', 'MEDIUM')))}
                            </span>
                        </div>
                        <div style="font-size:0.83rem;color:#E2E8F0;">
                            {html.escape(str(link.get('relationship_hypothesis', '')))}
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )


def render_incidents_page(
    incident_service: IncidentService,
    ai_analysis_service: Optional[AIAnalysisService] = None,
) -> None:
    """Render the Incident Management page."""
    st.title("Incident Management")
    st.caption(
        "Review active and historical incidents, filter by severity/source/status, "
        "run Groq AI root-cause triage & correlation, and manage resolution lifecycle."
    )

    counts = incident_service.get_incident_summary_counts()
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.markdown(
            render_kpi_card("Total Incidents", str(counts["total"]), "All persisted history", "#38BDF8"),
            unsafe_allow_html=True,
        )
    with c2:
        st.markdown(
            render_kpi_card("Open", str(counts["open"]), "Awaiting acknowledgment", "#EF4444" if counts["open"] else "#34D399"),
            unsafe_allow_html=True,
        )
    with c3:
        st.markdown(
            render_kpi_card("Acknowledged", str(counts["acknowledged"]), "Under active investigation", "#FBBF24" if counts["acknowledged"] else "#94A3B8"),
            unsafe_allow_html=True,
        )
    with c4:
        st.markdown(
            render_kpi_card("Resolved", str(counts["resolved"]), "Auto-recovered or closed", "#34D399"),
            unsafe_allow_html=True,
        )

    st.markdown("<div style='height: 0.9rem;'></div>", unsafe_allow_html=True)

    # Filters
    f1, f2, f3 = st.columns(3)
    with f1:
        severity_filter = st.selectbox(
            "Filter by Severity",
            options=["ALL", "CRITICAL", "HIGH", "MEDIUM", "LOW"],
            index=0,
        )
    with f2:
        source_filter = st.selectbox(
            "Filter by Source",
            options=["ALL", "AWS SQS", "Splunk", "Dynatrace"],
            index=0,
        )
    with f3:
        status_filter = st.selectbox(
            "Filter by Status",
            options=["ALL", "OPEN", "ACKNOWLEDGED", "RESOLVED"],
            index=0,
        )

    incidents = incident_service.list_incidents(
        severity=severity_filter,
        source=source_filter,
        status=status_filter,
    )

    if not incidents:
        st.info(
            "No incidents match the selected filters. Run monitoring from Live Monitoring "
            "or trigger a failure scenario in Settings to generate incidents."
        )
        return

    analyses_map: Dict[str, IncidentAIAnalysisRecord] = (
        ai_analysis_service.get_latest_analyses_map([inc.incident_id for inc in incidents])
        if ai_analysis_service is not None
        else {}
    )

    # Summary Table
    st.markdown(
        f'<div class="section-header">Incidents ({len(incidents)} matching)</div>',
        unsafe_allow_html=True,
    )
    table_rows = []
    for inc in incidents:
        ai_rec = analyses_map.get(inc.incident_id)
        if ai_rec is None:
            ai_state = "Not Analyzed"
        elif ai_rec.status == AIAnalysisStatus.SUCCESS.value:
            ai_state = "Analyzed"
        else:
            ai_state = "Failed"
        table_rows.append(
            {
                "Incident ID": inc.incident_id,
                "Status": inc.status,
                "Severity": inc.severity,
                "Source": inc.source,
                "Affected Service": inc.affected_service,
                "AI Analysis": ai_state,
                "Occurrences": inc.occurrence_count,
                "Created (UTC)": format_timestamp(inc.created_at),
                "Last Updated (UTC)": format_timestamp(inc.updated_at),
                "Resolved (UTC)": format_timestamp(inc.resolved_at),
            }
        )
    st.dataframe(
        pd.DataFrame(table_rows),
        width="stretch",
        hide_index=True,
    )

    # Detailed Cards + AI Analysis + Actions
    st.markdown(
        '<div class="section-header">Incident Details, AI Analysis &amp; Triage Actions</div>',
        unsafe_allow_html=True,
    )

    for inc in incidents:
        border_cls = {
            IncidentStatus.OPEN.value: "monitor-card-red",
            IncidentStatus.ACKNOWLEDGED.value: "monitor-card-amber",
            IncidentStatus.RESOLVED.value: "monitor-card-green",
        }.get(inc.status, "monitor-card-green")

        resolution_html = (
            f"<div><strong>Resolution Note:</strong> {html.escape(inc.resolution_note)}</div>"
            if inc.resolution_note
            else ""
        )

        ai_rec = analyses_map.get(inc.incident_id)
        ai_badge = ""
        if ai_rec and ai_rec.status == AIAnalysisStatus.SUCCESS.value:
            ai_badge = '<span class="pill pill-purple">AI ANALYZED</span>'

        st.markdown(
            f"""
            <div class="monitor-card {border_cls}">
                <div class="monitor-card-header">
                    <span class="monitor-card-title">
                        {html.escape(inc.incident_id)} &mdash; {html.escape(inc.affected_service)}
                    </span>
                    <span>
                        {ai_badge}
                        <span class="pill pill-blue">{html.escape(inc.source)}</span>
                        {render_severity_pill(inc.severity)}
                        {render_status_pill(inc.status)}
                    </span>
                </div>
                <div class="monitor-card-desc">{html.escape(inc.description)}</div>
                <div class="monitor-metrics-row" style="margin-bottom: 0.35rem;">
                    <span><strong>Stable Key:</strong> <code>{html.escape(inc.incident_key)}</code></span>
                    <span><strong>Occurrences:</strong> {inc.occurrence_count}</span>
                    <span><strong>Created:</strong> {html.escape(format_timestamp(inc.created_at))}</span>
                    <span><strong>Updated:</strong> {html.escape(format_timestamp(inc.updated_at))}</span>
                    <span><strong>Acknowledged:</strong> {html.escape(format_timestamp(inc.acknowledged_at))}</span>
                    <span><strong>Resolved:</strong> {html.escape(format_timestamp(inc.resolved_at))}</span>
                </div>
                <div style="font-size: 0.84rem; color: #A7F3D0;">{resolution_html}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        # Action controls for active incidents
        if inc.status != IncidentStatus.RESOLVED.value:
            act_col1, act_col2, act_col3 = st.columns([2.4, 1.0, 1.1])
            with act_col1:
                note_input = st.text_input(
                    "Operator note (optional)",
                    key=f"note_{inc.incident_id}",
                    placeholder="Add investigation or resolution note...",
                    label_visibility="collapsed",
                )
            with act_col2:
                if inc.status == IncidentStatus.OPEN.value:
                    if st.button(
                        "Acknowledge",
                        key=f"ack_{inc.incident_id}",
                        use_container_width=True,
                    ):
                        incident_service.acknowledge_incident(
                            inc.incident_id, note=note_input
                        )
                        st.toast(f"Incident {inc.incident_id} acknowledged.")
                        st.rerun()
                else:
                    st.button(
                        "Acknowledged",
                        key=f"ack_disabled_{inc.incident_id}",
                        disabled=True,
                        use_container_width=True,
                    )
            with act_col3:
                if st.button(
                    "Resolve Manually",
                    key=f"res_{inc.incident_id}",
                    type="primary",
                    use_container_width=True,
                ):
                    incident_service.resolve_incident(
                        inc.incident_id, resolution_note=note_input
                    )
                    st.toast(f"Incident {inc.incident_id} resolved.")
                    st.rerun()

        # Phase 2: AI Analysis Panel
        _render_ai_analysis_section(inc, ai_rec, ai_analysis_service)

        with st.expander(f"View Audit Timeline ({inc.incident_id})", expanded=False):
            events = incident_service.get_incident_events(inc.incident_id)
            if not events:
                st.caption("No audit events recorded.")
            else:
                for ev in events:
                    st.markdown(
                        f"- **{ev['event_type']}** (`{format_timestamp(ev['created_at'])}`): "
                        f"{ev['event_note']}"
                    )

        st.markdown("<div style='height: 0.35rem;'></div>", unsafe_allow_html=True)
