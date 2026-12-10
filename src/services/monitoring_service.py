"""Monitoring orchestration service coordinating all providers and incident reconciliation."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.config import (
    DATA_DIR,
    MOCK_DYNATRACE_FILENAME,
    MOCK_SPLUNK_FILENAME,
    MOCK_SQS_FILENAME,
)
from src.database.sqlite_store import SQLiteStore
from src.models import (
    HealthStatus,
    MonitoringCheckResult,
    MonitoringExecutionReport,
    MonitoringRunRecord,
    MonitoringSettings,
    utc_now_iso,
)
from src.monitors.dynatrace_monitor import DynatraceMonitor
from src.monitors.splunk_monitor import SplunkMonitor
from src.monitors.sqs_monitor import SQSMonitor
from src.services.ai_analysis_service import AIAnalysisService
from src.services.incident_service import IncidentService


class MonitoringService:
    """Runs SQS, Splunk, and Dynatrace monitors and reconciles incidents."""

    def __init__(
        self,
        store: SQLiteStore,
        incident_service: IncidentService,
        data_dir: Path = DATA_DIR,
        ai_analysis_service: Optional[AIAnalysisService] = None,
    ) -> None:
        self.store = store
        self.incident_service = incident_service
        self.data_dir = Path(data_dir)
        self.ai_analysis_service = ai_analysis_service

        self.sqs_monitor = SQSMonitor(self.data_dir / MOCK_SQS_FILENAME)
        self.splunk_monitor = SplunkMonitor(self.data_dir / MOCK_SPLUNK_FILENAME)
        self.dynatrace_monitor = DynatraceMonitor(
            self.data_dir / MOCK_DYNATRACE_FILENAME
        )

    @staticmethod
    def compute_overall_health(
        results: List[MonitoringCheckResult],
        active_incident_count: int = 0,
        critical_incident_count: int = 0,
    ) -> str:
        """Compute overall platform health status (CRITICAL, DEGRADED, HEALTHY)."""
        has_red = any(r.health_status == HealthStatus.RED for r in results)
        has_amber = any(r.health_status == HealthStatus.AMBER for r in results)

        if has_red or critical_incident_count > 0:
            return "CRITICAL"
        if has_amber or active_incident_count > 0:
            return "DEGRADED"
        return "HEALTHY"

    def inspect_live_status(
        self,
        settings: Optional[MonitoringSettings] = None,
    ) -> List[MonitoringCheckResult]:
        """Evaluate all monitors without mutating stored incidents (read-only preview)."""
        effective_settings = settings or self.store.load_settings()
        results: List[MonitoringCheckResult] = []
        results.extend(self.sqs_monitor.evaluate(effective_settings))
        results.extend(self.splunk_monitor.evaluate(effective_settings))
        results.extend(self.dynatrace_monitor.evaluate(effective_settings))
        return results

    def run_monitoring(
        self,
        settings: Optional[MonitoringSettings] = None,
    ) -> MonitoringExecutionReport:
        """Execute a full monitoring sweep, reconcile incidents, and persist run record."""
        effective_settings = settings or self.store.load_settings()
        results = self.inspect_live_status(effective_settings)

        created, updated, resolved = self.incident_service.process_monitoring_results(
            results
        )

        ai_analyses = []
        if self.ai_analysis_service is not None and created:
            ai_analyses = self.ai_analysis_service.analyze_new_incidents(
                created, effective_settings
            )

        counts = self.incident_service.get_incident_summary_counts()
        overall_health = self.compute_overall_health(
            results=results,
            active_incident_count=counts["active"],
            critical_incident_count=counts["critical_active"],
        )

        run_record = MonitoringRunRecord(
            run_id=f"RUN-{uuid.uuid4().hex[:8].upper()}",
            executed_at=utc_now_iso(),
            scenario=effective_settings.active_scenario,
            total_checks=len(results),
            alerts_detected=sum(1 for r in results if r.is_alert),
            incidents_created=len(created),
            incidents_updated=len(updated),
            incidents_resolved=len(resolved),
            overall_health=overall_health,
        )
        self.store.save_monitoring_run(run_record)

        return MonitoringExecutionReport(
            run_record=run_record,
            results=results,
            created_incidents=created,
            updated_incidents=updated,
            resolved_incidents=resolved,
            ai_analyses=ai_analyses,
        )

    def get_historical_error_trends(self) -> List[Dict[str, Any]]:
        """Return Splunk historical error trends for Dashboard charts."""
        return self.splunk_monitor.get_historical_trends()

    def get_latest_run(self) -> Optional[MonitoringRunRecord]:
        """Return the most recent monitoring execution record."""
        return self.store.get_latest_monitoring_run()
