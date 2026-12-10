"""AWS SQS Dead Letter Queue monitor."""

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


class SQSMonitor(BaseMonitor):
    """Monitors AWS SQS queues and alerts when a DLQ contains messages."""

    source = MonitoringSource.SQS

    def __init__(self, data_path: Path) -> None:
        super().__init__(data_path)

    def evaluate(self, settings: MonitoringSettings) -> List[MonitoringCheckResult]:
        payload = self.load_payload()
        queues = payload.get("queues", [])
        checked_at = utc_now_iso()
        results: List[MonitoringCheckResult] = []

        dlq_threshold = max(1, int(settings.sqs_dlq_alert_threshold))
        warning_depth = max(1, int(settings.sqs_warning_queue_depth))

        for queue in queues:
            queue_name = str(queue["queue_name"])
            is_dlq = bool(queue.get("is_dlq", False))
            messages_available = int(queue.get("messages_available", 0))
            messages_in_flight = int(queue.get("messages_in_flight", 0))
            oldest_age = int(queue.get("oldest_message_age_seconds", 0))
            region = str(queue.get("region", "us-east-1"))
            source_queue = queue.get("source_queue")
            criticality = str(queue.get("criticality", "standard")).lower()

            incident_key = f"sqs:{queue_name.lower()}"

            if is_dlq:
                if messages_available >= dlq_threshold:
                    is_critical = (
                        criticality == "critical"
                        or messages_available >= max(10, dlq_threshold * 5)
                    )
                    severity = Severity.CRITICAL if is_critical else Severity.HIGH
                    health_status = HealthStatus.RED
                    is_alert = True
                    summary = f"DLQ Alert: {messages_available} message(s) detected"
                    description = (
                        f"AWS SQS Dead Letter Queue '{queue_name}' in {region} has "
                        f"{messages_available} failed message(s) (threshold: >= {dlq_threshold}). "
                        f"Oldest message age: {oldest_age}s."
                    )
                else:
                    severity = None
                    health_status = HealthStatus.GREEN
                    is_alert = False
                    summary = "DLQ Empty (Healthy)"
                    description = (
                        f"Dead Letter Queue '{queue_name}' has 0 messages available."
                    )
            else:
                if messages_available >= warning_depth:
                    severity = None
                    health_status = HealthStatus.AMBER
                    is_alert = False
                    summary = f"Elevated Queue Depth ({messages_available} msgs)"
                    description = (
                        f"Primary queue '{queue_name}' has {messages_available} visible "
                        f"messages (warning threshold: {warning_depth})."
                    )
                else:
                    severity = None
                    health_status = HealthStatus.GREEN
                    is_alert = False
                    summary = f"Normal Depth ({messages_available} msgs)"
                    description = (
                        f"Primary queue '{queue_name}' is operating normally with "
                        f"{messages_available} visible messages."
                    )

            results.append(
                MonitoringCheckResult(
                    source=self.source,
                    service_name=queue_name,
                    incident_key=incident_key,
                    health_status=health_status,
                    is_alert=is_alert,
                    severity=severity,
                    summary=summary,
                    description=description,
                    metrics={
                        "queue_name": queue_name,
                        "is_dlq": is_dlq,
                        "messages_available": messages_available,
                        "messages_in_flight": messages_in_flight,
                        "oldest_message_age_seconds": oldest_age,
                        "region": region,
                        "source_queue": source_queue or "-",
                        "dlq_threshold": dlq_threshold if is_dlq else None,
                    },
                    checked_at=checked_at,
                )
            )

        return results
