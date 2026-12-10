"""Splunk error log spike monitor."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from src.models import (
    HealthStatus,
    MonitoringCheckResult,
    MonitoringSettings,
    MonitoringSource,
    Severity,
    utc_now_iso,
)
from src.monitors.base import BaseMonitor


class SplunkMonitor(BaseMonitor):
    """Monitors Splunk error log counts against configurable baselines."""

    source = MonitoringSource.SPLUNK

    def __init__(self, data_path: Path) -> None:
        super().__init__(data_path)

    def get_historical_trends(self) -> List[Dict[str, Any]]:
        """Return historical error count series for dashboard trend charts."""
        payload = self.load_payload()
        return list(payload.get("historical_trends", []))

    def evaluate(self, settings: MonitoringSettings) -> List[MonitoringCheckResult]:
        payload = self.load_payload()
        pages = payload.get("pages", [])
        checked_at = utc_now_iso()
        results: List[MonitoringCheckResult] = []

        spike_multiplier = max(1.1, float(settings.splunk_spike_multiplier))
        warning_multiplier = min(
            spike_multiplier,
            max(1.05, float(settings.splunk_warning_multiplier)),
        )
        min_delta = max(1, int(settings.splunk_min_error_delta))

        for page in pages:
            page_name = str(page["page_name"])
            current_errors = int(page.get("current_error_count", 0))
            default_baseline = int(page.get("baseline_error_count", 10))
            baseline = max(
                1,
                int(settings.splunk_baselines.get(page_name, default_baseline)),
            )
            top_error_code = str(page.get("top_error_code", "HTTP_500"))
            sample_message = str(page.get("sample_error_message", ""))
            requests_per_min = int(page.get("requests_per_min", 0))

            spike_ratio = round(current_errors / baseline, 2)
            error_delta = current_errors - baseline
            pct_change = round(((current_errors - baseline) / baseline) * 100.0, 1)
            incident_key = f"splunk:{page_name.lower()}"

            if spike_ratio >= spike_multiplier and error_delta >= min_delta:
                is_critical = (
                    spike_ratio >= spike_multiplier * 1.5
                    or page_name.lower() == "checkout"
                )
                severity = Severity.CRITICAL if is_critical else Severity.HIGH
                health_status = HealthStatus.RED
                is_alert = True
                summary = (
                    f"Error Spike: {current_errors} errors ({spike_ratio:.2f}x baseline)"
                )
                description = (
                    f"Splunk detected a significant error spike on '{page_name}' page: "
                    f"{current_errors} errors vs baseline {baseline} "
                    f"({spike_ratio:.2f}x, +{pct_change:.1f}%). "
                    f"Top error: {top_error_code}. {sample_message}".strip()
                )
            elif (
                spike_ratio >= warning_multiplier
                and error_delta >= max(3, min_delta // 2)
            ):
                severity = None
                health_status = HealthStatus.AMBER
                is_alert = False
                summary = (
                    f"Elevated Errors: {current_errors} ({spike_ratio:.2f}x baseline)"
                )
                description = (
                    f"Splunk error count on '{page_name}' page is elevated at "
                    f"{current_errors} (baseline: {baseline}, {spike_ratio:.2f}x), "
                    f"below alert threshold ({spike_multiplier:.2f}x)."
                )
            else:
                severity = None
                health_status = HealthStatus.GREEN
                is_alert = False
                summary = f"Normal ({current_errors} / {baseline} baseline)"
                description = (
                    f"Splunk error count on '{page_name}' page is within normal range "
                    f"({current_errors} errors vs baseline {baseline})."
                )

            results.append(
                MonitoringCheckResult(
                    source=self.source,
                    service_name=f"{page_name} Page",
                    incident_key=incident_key,
                    health_status=health_status,
                    is_alert=is_alert,
                    severity=severity,
                    summary=summary,
                    description=description,
                    metrics={
                        "page_name": page_name,
                        "current_error_count": current_errors,
                        "baseline_error_count": baseline,
                        "spike_ratio": spike_ratio,
                        "error_delta": error_delta,
                        "pct_change": pct_change,
                        "top_error_code": top_error_code,
                        "sample_error_message": sample_message,
                        "requests_per_min": requests_per_min,
                        "spike_threshold": spike_multiplier,
                    },
                    checked_at=checked_at,
                )
            )

        return results
