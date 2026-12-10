"""Unit tests for incident creation, deduplication, status transitions, and history."""

from __future__ import annotations

from src.models import IncidentStatus


def test_incident_deduplication_prevents_duplicates(guardian_env) -> None:
    store, scenario_service, incident_service, monitoring_service, _ = guardian_env

    scenario_service.apply_scenario("sqs_dlq_failure")

    # First monitoring run creates incidents for the failing DLQs
    first_report = monitoring_service.run_monitoring()
    assert len(first_report.created_incidents) == 2
    assert len(first_report.updated_incidents) == 0
    first_ids = {inc.incident_key: inc.incident_id for inc in first_report.created_incidents}

    # Second monitoring run on the same failure deduplicates instead of creating duplicates
    second_report = monitoring_service.run_monitoring()
    assert len(second_report.created_incidents) == 0
    assert len(second_report.updated_incidents) == 2

    active_incidents = incident_service.list_active_incidents()
    assert len(active_incidents) == 2
    for inc in active_incidents:
        assert inc.incident_id == first_ids[inc.incident_key]
        assert inc.occurrence_count == 2
        events = incident_service.get_incident_events(inc.incident_id)
        event_types = [ev["event_type"] for ev in events]
        assert event_types == ["CREATED", "DEDUPLICATED"]


def test_deduplication_preserves_acknowledged_status(guardian_env) -> None:
    _, scenario_service, incident_service, monitoring_service, _ = guardian_env

    scenario_service.apply_scenario("dynatrace_service_failure")
    first_report = monitoring_service.run_monitoring()
    assert len(first_report.created_incidents) == 1
    incident = first_report.created_incidents[0]

    acked = incident_service.acknowledge_incident(
        incident.incident_id, note="Investigating payment gateway timeouts"
    )
    assert acked.status == IncidentStatus.ACKNOWLEDGED.value
    assert acked.acknowledged_at is not None

    # Running monitoring again while still RED should not reopen or duplicate
    second_report = monitoring_service.run_monitoring()
    assert len(second_report.created_incidents) == 0
    assert len(second_report.updated_incidents) == 1

    refreshed = incident_service.store.get_incident_by_id(incident.incident_id)
    assert refreshed is not None
    assert refreshed.status == IncidentStatus.ACKNOWLEDGED.value
    assert refreshed.occurrence_count == 2


def test_manual_resolution_and_recurrence_preserves_history(guardian_env) -> None:
    _, scenario_service, incident_service, monitoring_service, _ = guardian_env

    scenario_service.apply_scenario("splunk_error_spike")
    first_report = monitoring_service.run_monitoring()
    assert len(first_report.created_incidents) == 1
    first_inc = first_report.created_incidents[0]

    resolved = incident_service.resolve_incident(
        first_inc.incident_id, resolution_note="Rolled back bad checkout deploy"
    )
    assert resolved.status == IncidentStatus.RESOLVED.value
    assert resolved.resolved_at is not None
    assert resolved.resolution_note == "Rolled back bad checkout deploy"

    # If the same error condition occurs again after resolution, create a new incident
    # while keeping the previously resolved incident intact in history.
    recurrence_report = monitoring_service.run_monitoring()
    assert len(recurrence_report.created_incidents) == 1
    new_inc = recurrence_report.created_incidents[0]
    assert new_inc.incident_id != first_inc.incident_id
    assert new_inc.incident_key == first_inc.incident_key

    all_incidents = incident_service.list_incidents()
    assert len(all_incidents) == 2
    statuses = {inc.incident_id: inc.status for inc in all_incidents}
    assert statuses[first_inc.incident_id] == IncidentStatus.RESOLVED.value
    assert statuses[new_inc.incident_id] == IncidentStatus.OPEN.value


def test_incident_filtering_by_severity_source_and_status(guardian_env) -> None:
    _, scenario_service, incident_service, monitoring_service, _ = guardian_env

    scenario_service.apply_scenario("multiple_failures")
    report = monitoring_service.run_monitoring()
    assert len(report.created_incidents) >= 5

    # Acknowledge one SQS incident
    sqs_incidents = incident_service.list_incidents(source="AWS SQS")
    assert len(sqs_incidents) == 2
    incident_service.acknowledge_incident(sqs_incidents[0].incident_id)

    acked = incident_service.list_incidents(status="ACKNOWLEDGED")
    assert len(acked) == 1
    assert acked[0].source == "AWS SQS"

    critical_splunk = incident_service.list_incidents(
        severity="CRITICAL", source="Splunk", status="OPEN"
    )
    assert len(critical_splunk) == 1
    assert critical_splunk[0].affected_service == "Checkout Page"
