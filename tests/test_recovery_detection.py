"""Unit tests for automatic recovery detection and scenario/reset workflows."""

from __future__ import annotations

import json
from pathlib import Path

from src.config import MOCK_DYNATRACE_FILENAME
from src.models import IncidentStatus


def test_full_system_recovery_auto_resolves_open_and_acknowledged_incidents(
    guardian_env,
) -> None:
    _, scenario_service, incident_service, monitoring_service, _ = guardian_env

    # Trigger multiple simultaneous failures across SQS, Splunk, and Dynatrace
    scenario_service.apply_scenario("multiple_failures")
    failure_report = monitoring_service.run_monitoring()
    assert len(failure_report.created_incidents) == 6
    assert failure_report.run_record.overall_health == "CRITICAL"

    # Acknowledge one incident to verify recovery resolves both OPEN and ACKNOWLEDGED
    incident_service.acknowledge_incident(failure_report.created_incidents[0].incident_id)

    # Apply System Recovery scenario and run monitoring
    scenario_service.apply_scenario("system_recovery")
    recovery_report = monitoring_service.run_monitoring()

    assert len(recovery_report.created_incidents) == 0
    assert len(recovery_report.resolved_incidents) == 6
    assert recovery_report.run_record.overall_health == "HEALTHY"

    # Active incidents should now be empty, while full history is preserved
    assert len(incident_service.list_active_incidents()) == 0
    all_history = incident_service.list_incidents()
    assert len(all_history) == 6
    for inc in all_history:
        assert inc.status == IncidentStatus.RESOLVED.value
        assert inc.resolved_at is not None
        assert "Auto-resolved" in (inc.resolution_note or "")
        events = incident_service.get_incident_events(inc.incident_id)
        assert events[-1]["event_type"] == "RESOLVED_AUTO"


def test_partial_recovery_resolves_only_recovered_services(guardian_env) -> None:
    _, scenario_service, incident_service, monitoring_service, data_dir = guardian_env

    # Start with multiple failures (SQS, Splunk, Dynatrace)
    scenario_service.apply_scenario("multiple_failures")
    initial_report = monitoring_service.run_monitoring()
    assert len(initial_report.created_incidents) == 6

    # Recover ONLY Dynatrace services in mock_dynatrace.json
    dyna_path: Path = data_dir / MOCK_DYNATRACE_FILENAME
    dyna_payload = json.loads(dyna_path.read_text(encoding="utf-8"))
    for service in dyna_payload["services"]:
        service["status"] = "GREEN"
        service["availability_pct"] = 99.98
        service["error_rate_pct"] = 0.2
    dyna_path.write_text(json.dumps(dyna_payload, indent=2), encoding="utf-8")

    partial_report = monitoring_service.run_monitoring()

    # Only the 2 Dynatrace incidents should auto-resolve; 4 SQS/Splunk remain active
    assert len(partial_report.resolved_incidents) == 2
    assert all(inc.source == "Dynatrace" for inc in partial_report.resolved_incidents)

    active = incident_service.list_active_incidents()
    assert len(active) == 4
    assert all(inc.source != "Dynatrace" for inc in active)


def test_reset_demo_data_clears_history_and_restores_defaults(guardian_env) -> None:
    store, scenario_service, incident_service, monitoring_service, _ = guardian_env

    # Customize settings and create incidents
    settings = store.load_settings()
    settings.sqs_dlq_alert_threshold = 9
    store.save_settings(settings)

    scenario_service.apply_scenario("multiple_failures")
    monitoring_service.run_monitoring()
    assert len(incident_service.list_incidents()) > 0
    assert monitoring_service.get_latest_run() is not None

    # Reset demo data
    restored = scenario_service.reset_demo_data()
    assert restored.sqs_dlq_alert_threshold == 1
    assert restored.active_scenario == "all_healthy"
    assert len(incident_service.list_incidents()) == 0
    assert monitoring_service.get_latest_run() is None

    # Verify telemetry is clean and healthy after reset
    live_results = monitoring_service.inspect_live_status()
    assert all(not r.is_alert for r in live_results)
