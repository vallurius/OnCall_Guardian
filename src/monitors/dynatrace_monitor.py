"""Dynatrace service health monitor."""

from __future__ import annotations

from pathlib import Path
from typing import List

from src.models import (
    HealthStatus,
    MonitoringCheckResult,
    MonitoringSettings,
    MonitoringSource,
    Severity,
    utc_now_iso,
)
from src.monitors.base import BaseMonitor


class DynatraceMonitor(BaseMonitor):
    """Monitors Dynatrace service health and alerts when status is RED."""

    source = MonitoringSource.DYNATRACE

    def __init__(self, data_path: Path) -> None:
        super().__init__(data_path)

    def evaluate(self, settings: MonitoringSettings) -> List[MonitoringCheckResult]:
        del settings  # Dynatrace RED status rule is deterministic per Phase 1 spec.
        payload = self.load_payload()
        services = payload.get("services", [])
        checked_at = utc_now_iso()
        results: List[MonitoringCheckResult] = []

        for service in services:
            service_name = str(service["service_name"])
            raw_status = str(service.get("status", "GREEN")).upper()
            error_rate_pct = float(service.get("error_rate_pct", 0.0))
            p95_latency_ms = int(service.get("p95_latency_ms", 0))
            availability_pct = float(service.get("availability_pct", 100.0))
            throughput_rpm = int(service.get("throughput_rpm", 0))
            tier = str(service.get("tier", "tier-2")).lower()
            host_group = str(service.get("host_group", "prod-cluster"))
            status_reason = str(service.get("status_reason", "Operating normally"))

            incident_key = f"dynatrace:{service_name.lower()}"

            if raw_status == HealthStatus.RED.value:
                is_critical = (
                    tier == "tier-1"
                    or availability_pct < 98.0
                    or error_rate_pct >= 10.0
                )
                severity = Severity.CRITICAL if is_critical else Severity.HIGH
                health_status = HealthStatus.RED
                is_alert = True
                summary = (
                    f"Service RED ({error_rate_pct:.1f}% err, {p95_latency_ms}ms p95)"
                )
                description = (
                    f"Dynatrace reports service '{service_name}' in RED state "
                    f"(availability: {availability_pct:.2f}%, error rate: "
                    f"{error_rate_pct:.1f}%, p95 latency: {p95_latency_ms}ms). "
                    f"Reason: {status_reason}"
                )
            elif raw_status == HealthStatus.AMBER.value:
                severity = None
                health_status = HealthStatus.AMBER
                is_alert = False
                summary = (
                    f"Degraded ({error_rate_pct:.1f}% err, {p95_latency_ms}ms p95)"
                )
                description = (
                    f"Dynatrace reports service '{service_name}' in AMBER state. "
                    f"Reason: {status_reason}"
                )
            else:
                severity = None
                health_status = HealthStatus.GREEN
                is_alert = False
                summary = (
                    f"Healthy ({availability_pct:.2f}% avail, {p95_latency_ms}ms p95)"
                )
                description = (
                    f"Dynatrace reports service '{service_name}' is healthy "
                    f"({availability_pct:.2f}% availability)."
                )

            results.append(
                MonitoringCheckResult(
                    source=self.source,
                    service_name=service_name,
                    incident_key=incident_key,
                    health_status=health_status,
                    is_alert=is_alert,
                    severity=severity,
                    summary=summary,
                    description=description,
                    metrics={
                        "service_name": service_name,
                        "status": health_status.value,
                        "error_rate_pct": error_rate_pct,
                        "p95_latency_ms": p95_latency_ms,
                        "availability_pct": availability_pct,
                        "throughput_rpm": throughput_rpm,
                        "tier": tier,
                        "host_group": host_group,
                        "status_reason": status_reason,
                    },
                    checked_at=checked_at,
                )
            )

        return results
