"""Incident lifecycle management, deduplication, and recovery detection service."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from src.database.sqlite_store import SQLiteStore
from src.models import (
    Incident,
    IncidentStatus,
    MonitoringCheckResult,
    Severity,
    utc_now_iso,
)


class IncidentService:
    """Manages incident creation, deduplication, transitions, and auto-recovery."""

    def __init__(self, store: SQLiteStore) -> None:
        self.store = store

    @staticmethod
    def generate_incident_id() -> str:
        """Generate a unique human-readable incident ID."""
        date_part = datetime.now(timezone.utc).strftime("%Y%m%d")
        unique_part = uuid.uuid4().hex[:6].upper()
        return f"INC-{date_part}-{unique_part}"

    def process_monitoring_results(
        self,
        results: List[MonitoringCheckResult],
    ) -> Tuple[List[Incident], List[Incident], List[Incident]]:
        """Reconcile monitoring results against active incidents.

        Returns:
            Tuple of (created_incidents, updated_incidents, resolved_incidents).
        """
        created: List[Incident] = []
        updated: List[Incident] = []
        resolved: List[Incident] = []
        now = utc_now_iso()

        healthy_keys = set()

        for result in results:
            if result.is_alert:
                existing = self.store.get_active_incident_by_key(result.incident_key)
                severity_value = (
                    result.severity.value if result.severity else Severity.HIGH.value
                )

                if existing is None:
                    incident = Incident(
                        incident_id=self.generate_incident_id(),
                        incident_key=result.incident_key,
                        source=result.source.value,
                        affected_service=result.service_name,
                        description=result.description,
                        severity=severity_value,
                        status=IncidentStatus.OPEN.value,
                        created_at=now,
                        updated_at=now,
                        acknowledged_at=None,
                        resolved_at=None,
                        resolution_note=None,
                        occurrence_count=1,
                        metrics=dict(result.metrics or {}),
                    )
                    self.store.create_incident(
                        incident,
                        event_note=f"Incident opened from {result.source.value}: {result.summary}",
                    )
                    created.append(incident)
                else:
                    existing.description = result.description
                    existing.severity = severity_value
                    existing.updated_at = now
                    existing.occurrence_count += 1
                    existing.metrics = dict(result.metrics or {})
                    self.store.update_incident(
                        existing,
                        event_type="DEDUPLICATED",
                        event_note=(
                            f"Alert persisted (occurrence #{existing.occurrence_count}): "
                            f"{result.summary}"
                        ),
                    )
                    updated.append(existing)
            else:
                healthy_keys.add(result.incident_key)

        if healthy_keys:
            for active_incident in self.store.list_active_incidents():
                if active_incident.incident_key in healthy_keys:
                    active_incident.status = IncidentStatus.RESOLVED.value
                    active_incident.updated_at = now
                    active_incident.resolved_at = now
                    active_incident.resolution_note = (
                        "Auto-resolved: monitoring condition returned to normal."
                    )
                    self.store.update_incident(
                        active_incident,
                        event_type="RESOLVED_AUTO",
                        event_note=active_incident.resolution_note,
                    )
                    resolved.append(active_incident)

        return created, updated, resolved

    def acknowledge_incident(
        self,
        incident_id: str,
        note: Optional[str] = None,
    ) -> Incident:
        """Transition an OPEN incident to ACKNOWLEDGED."""
        incident = self.store.get_incident_by_id(incident_id)
        if incident is None:
            raise ValueError(f"Incident '{incident_id}' not found.")
        if incident.status == IncidentStatus.RESOLVED.value:
            raise ValueError(f"Incident '{incident_id}' is already resolved.")
        if incident.status == IncidentStatus.ACKNOWLEDGED.value:
            return incident

        now = utc_now_iso()
        incident.status = IncidentStatus.ACKNOWLEDGED.value
        incident.acknowledged_at = now
        incident.updated_at = now
        event_note = note.strip() if note and note.strip() else "Acknowledged by on-call engineer."
        return self.store.update_incident(
            incident,
            event_type="ACKNOWLEDGED",
            event_note=event_note,
        )

    def resolve_incident(
        self,
        incident_id: str,
        resolution_note: Optional[str] = None,
    ) -> Incident:
        """Manually resolve an OPEN or ACKNOWLEDGED incident."""
        incident = self.store.get_incident_by_id(incident_id)
        if incident is None:
            raise ValueError(f"Incident '{incident_id}' not found.")
        if incident.status == IncidentStatus.RESOLVED.value:
            return incident

        now = utc_now_iso()
        note = (
            resolution_note.strip()
            if resolution_note and resolution_note.strip()
            else "Manually resolved by on-call engineer."
        )
        incident.status = IncidentStatus.RESOLVED.value
        incident.resolved_at = now
        incident.updated_at = now
        incident.resolution_note = note
        return self.store.update_incident(
            incident,
            event_type="RESOLVED_MANUAL",
            event_note=note,
        )

    def list_incidents(
        self,
        severity: Optional[str] = None,
        source: Optional[str] = None,
        status: Optional[str] = None,
    ) -> List[Incident]:
        """List incidents matching optional filters."""
        return self.store.list_incidents(
            severity=severity,
            source=source,
            status=status,
        )

    def list_active_incidents(self) -> List[Incident]:
        """Return all OPEN and ACKNOWLEDGED incidents."""
        return self.store.list_active_incidents()

    def get_incident_events(self, incident_id: str) -> List[Dict[str, Any]]:
        """Return chronological history events for an incident."""
        return self.store.get_incident_events(incident_id)

    def get_incident_summary_counts(self) -> Dict[str, Any]:
        """Compute KPI counts and source distributions for the dashboard."""
        all_incidents = self.store.list_incidents()
        active = [
            inc
            for inc in all_incidents
            if inc.status in (IncidentStatus.OPEN.value, IncidentStatus.ACKNOWLEDGED.value)
        ]
        resolved = [
            inc for inc in all_incidents if inc.status == IncidentStatus.RESOLVED.value
        ]
        critical_active = [
            inc for inc in active if inc.severity == Severity.CRITICAL.value
        ]

        by_source: Dict[str, int] = {
            "AWS SQS": 0,
            "Splunk": 0,
            "Dynatrace": 0,
        }
        active_by_source: Dict[str, int] = {
            "AWS SQS": 0,
            "Splunk": 0,
            "Dynatrace": 0,
        }
        for inc in all_incidents:
            by_source[inc.source] = by_source.get(inc.source, 0) + 1
        for inc in active:
            active_by_source[inc.source] = active_by_source.get(inc.source, 0) + 1

        return {
            "total": len(all_incidents),
            "active": len(active),
            "open": sum(1 for inc in active if inc.status == IncidentStatus.OPEN.value),
            "acknowledged": sum(
                1 for inc in active if inc.status == IncidentStatus.ACKNOWLEDGED.value
            ),
            "critical_active": len(critical_active),
            "resolved": len(resolved),
            "by_source": by_source,
            "active_by_source": active_by_source,
        }
