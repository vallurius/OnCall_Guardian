"""Custom CSS styling and reusable HTML badge/card helpers for Streamlit."""

from __future__ import annotations

import html
from datetime import datetime
from typing import Optional

import streamlit as st


CUSTOM_CSS = """
<style>
    .block-container {
        padding-top: 1.5rem;
        padding-bottom: 2.5rem;
        max-width: 1380px;
    }

    /* Sidebar branding */
    .guardian-brand {
        padding: 0.75rem 0.9rem;
        border-radius: 12px;
        background: linear-gradient(135deg, rgba(56, 189, 248, 0.16), rgba(30, 41, 59, 0.75));
        border: 1px solid rgba(56, 189, 248, 0.30);
        margin-bottom: 1rem;
    }
    .guardian-brand-title {
        font-size: 1.15rem;
        font-weight: 700;
        color: #F8FAFC;
        letter-spacing: -0.01em;
        margin: 0;
    }
    .guardian-brand-sub {
        font-size: 0.78rem;
        color: #94A3B8;
        margin-top: 0.2rem;
    }

    /* Health banner */
    .health-banner {
        display: flex;
        align-items: center;
        justify-content: space-between;
        padding: 1.05rem 1.35rem;
        border-radius: 12px;
        margin-bottom: 1.25rem;
        border: 1px solid rgba(148, 163, 184, 0.18);
    }
    .health-banner-healthy {
        background: linear-gradient(90deg, rgba(16, 185, 129, 0.18), rgba(15, 23, 42, 0.85));
        border-left: 5px solid #10B981;
    }
    .health-banner-degraded {
        background: linear-gradient(90deg, rgba(245, 158, 11, 0.20), rgba(15, 23, 42, 0.85));
        border-left: 5px solid #F59E0B;
    }
    .health-banner-critical {
        background: linear-gradient(90deg, rgba(239, 68, 68, 0.22), rgba(15, 23, 42, 0.85));
        border-left: 5px solid #EF4444;
    }
    .health-banner-label {
        font-size: 0.75rem;
        text-transform: uppercase;
        letter-spacing: 0.08em;
        color: #94A3B8;
        font-weight: 600;
    }
    .health-banner-value {
        font-size: 1.45rem;
        font-weight: 700;
        margin-top: 0.15rem;
    }
    .health-banner-meta {
        text-align: right;
        font-size: 0.84rem;
        color: #CBD5E1;
    }

    /* KPI cards */
    .kpi-card {
        background: #111827;
        border: 1px solid rgba(148, 163, 184, 0.16);
        border-radius: 12px;
        padding: 1rem 1.15rem;
        height: 100%;
    }
    .kpi-label {
        font-size: 0.78rem;
        text-transform: uppercase;
        letter-spacing: 0.06em;
        color: #94A3B8;
        font-weight: 600;
        margin-bottom: 0.35rem;
    }
    .kpi-value {
        font-size: 1.9rem;
        font-weight: 700;
        color: #F8FAFC;
        line-height: 1.15;
    }
    .kpi-sub {
        font-size: 0.8rem;
        color: #94A3B8;
        margin-top: 0.3rem;
    }

    /* Monitoring resource cards */
    .monitor-card {
        background: #111827;
        border: 1px solid rgba(148, 163, 184, 0.16);
        border-radius: 10px;
        padding: 0.9rem 1.05rem;
        margin-bottom: 0.75rem;
    }
    .monitor-card-green { border-left: 4px solid #10B981; }
    .monitor-card-amber { border-left: 4px solid #F59E0B; }
    .monitor-card-red   { border-left: 4px solid #EF4444; }
    .monitor-card-header {
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: 0.5rem;
        margin-bottom: 0.45rem;
    }
    .monitor-card-title {
        font-size: 0.98rem;
        font-weight: 600;
        color: #F8FAFC;
    }
    .monitor-card-desc {
        font-size: 0.85rem;
        color: #CBD5E1;
        margin-bottom: 0.55rem;
    }
    .monitor-metrics-row {
        display: flex;
        flex-wrap: wrap;
        gap: 1.1rem;
        font-size: 0.8rem;
        color: #94A3B8;
    }
    .monitor-metrics-row strong {
        color: #E2E8F0;
    }

    /* Pill badges */
    .pill {
        display: inline-flex;
        align-items: center;
        gap: 0.35rem;
        padding: 0.18rem 0.62rem;
        border-radius: 999px;
        font-size: 0.74rem;
        font-weight: 700;
        letter-spacing: 0.04em;
        white-space: nowrap;
    }
    .pill-green {
        background: rgba(16, 185, 129, 0.16);
        color: #34D399;
        border: 1px solid rgba(16, 185, 129, 0.38);
    }
    .pill-amber {
        background: rgba(245, 158, 11, 0.16);
        color: #FBBF24;
        border: 1px solid rgba(245, 158, 11, 0.42);
    }
    .pill-red {
        background: rgba(239, 68, 68, 0.18);
        color: #F87171;
        border: 1px solid rgba(239, 68, 68, 0.45);
    }
    .pill-blue {
        background: rgba(56, 189, 248, 0.16);
        color: #38BDF8;
        border: 1px solid rgba(56, 189, 248, 0.40);
    }
    .pill-slate {
        background: rgba(148, 163, 184, 0.14);
        color: #CBD5E1;
        border: 1px solid rgba(148, 163, 184, 0.32);
    }
    .pill-purple {
        background: rgba(167, 139, 250, 0.18);
        color: #C4B5FD;
        border: 1px solid rgba(167, 139, 250, 0.42);
    }

    /* Phase 2: AI Analysis cards */
    .ai-panel {
        background: linear-gradient(180deg, rgba(30, 41, 59, 0.65), rgba(15, 23, 42, 0.90));
        border: 1px solid rgba(167, 139, 250, 0.32);
        border-radius: 10px;
        padding: 0.95rem 1.1rem;
        margin-top: 0.45rem;
        margin-bottom: 0.55rem;
    }
    .ai-facts-box {
        background: rgba(14, 116, 144, 0.14);
        border: 1px solid rgba(56, 189, 248, 0.30);
        border-left: 4px solid #38BDF8;
        border-radius: 8px;
        padding: 0.75rem 0.95rem;
        margin-bottom: 0.65rem;
    }
    .ai-hypothesis-box {
        background: rgba(124, 58, 237, 0.12);
        border: 1px solid rgba(167, 139, 250, 0.30);
        border-left: 4px solid #A78BFA;
        border-radius: 8px;
        padding: 0.75rem 0.95rem;
        margin-bottom: 0.65rem;
    }
    .ai-corr-card {
        background: rgba(245, 158, 11, 0.10);
        border: 1px solid rgba(245, 158, 11, 0.32);
        border-left: 4px solid #F59E0B;
        border-radius: 8px;
        padding: 0.7rem 0.9rem;
        margin-bottom: 0.5rem;
    }
    .ai-sublabel {
        font-size: 0.74rem;
        text-transform: uppercase;
        letter-spacing: 0.07em;
        font-weight: 700;
        margin-bottom: 0.35rem;
    }

    /* Section title */
    .section-header {
        font-size: 1.08rem;
        font-weight: 700;
        color: #F8FAFC;
        margin-top: 0.5rem;
        margin-bottom: 0.6rem;
        padding-bottom: 0.35rem;
        border-bottom: 1px solid rgba(148, 163, 184, 0.16);
    }
</style>
"""


def inject_custom_styles() -> None:
    """Apply custom dashboard styles once per render."""
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)


def format_timestamp(iso_ts: Optional[str]) -> str:
    """Format an ISO-8601 UTC timestamp for clean ops display."""
    if not iso_ts:
        return "—"
    try:
        dt = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d %H:%M:%S UTC")
    except ValueError:
        return iso_ts


def render_health_pill(status: str) -> str:
    """Return HTML pill for GREEN / AMBER / RED health status."""
    upper = status.upper()
    if upper in ("GREEN", "HEALTHY"):
        return f'<span class="pill pill-green">&#9679; {html.escape(upper)}</span>'
    if upper in ("AMBER", "DEGRADED"):
        return f'<span class="pill pill-amber">&#9679; {html.escape(upper)}</span>'
    return f'<span class="pill pill-red">&#9679; {html.escape(upper)}</span>'


def render_severity_pill(severity: str) -> str:
    """Return HTML pill for incident severity."""
    upper = severity.upper()
    if upper == "CRITICAL":
        return '<span class="pill pill-red">CRITICAL</span>'
    if upper == "HIGH":
        return '<span class="pill pill-amber">HIGH</span>'
    if upper == "MEDIUM":
        return '<span class="pill pill-blue">MEDIUM</span>'
    return f'<span class="pill pill-slate">{html.escape(upper)}</span>'


def render_status_pill(status: str) -> str:
    """Return HTML pill for OPEN / ACKNOWLEDGED / RESOLVED status."""
    upper = status.upper()
    if upper == "OPEN":
        return '<span class="pill pill-red">OPEN</span>'
    if upper == "ACKNOWLEDGED":
        return '<span class="pill pill-amber">ACKNOWLEDGED</span>'
    return '<span class="pill pill-green">RESOLVED</span>'


def render_kpi_card(
    label: str,
    value: str,
    subtext: str,
    accent_color: str = "#F8FAFC",
) -> str:
    """Return HTML for a styled KPI card."""
    return f"""
    <div class="kpi-card">
        <div class="kpi-label">{html.escape(label)}</div>
        <div class="kpi-value" style="color: {accent_color};">{html.escape(value)}</div>
        <div class="kpi-sub">{html.escape(subtext)}</div>
    </div>
    """
