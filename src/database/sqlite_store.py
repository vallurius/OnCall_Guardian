"""SQLite persistence layer for incidents, AI analyses, audit history, runs, and settings."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from src.config import DEFAULT_DB_PATH
from src.models import (
    AIAnalysisStatus,
    Incident,
    IncidentAIAnalysisRecord,
    IncidentStatus,
    MonitoringRunRecord,
    MonitoringSettings,
    utc_now_iso,
)


class SQLiteStore:
    """Handles all SQLite read/write operations for AI On-Call Guardian."""

    def __init__(self, db_path: Path = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_db()

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_db(self) -> None:
        """Create required tables/indexes and apply safe migrations for existing DBs."""
        with self._connection() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS incidents (
                    incident_id TEXT PRIMARY KEY,
                    incident_key TEXT NOT NULL,
                    source TEXT NOT NULL,
                    affected_service TEXT NOT NULL,
                    description TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    acknowledged_at TEXT,
                    resolved_at TEXT,
                    resolution_note TEXT,
                    occurrence_count INTEGER NOT NULL DEFAULT 1,
                    metrics_json TEXT NOT NULL DEFAULT '{}'
                );

                CREATE INDEX IF NOT EXISTS idx_incidents_key_status
                    ON incidents (incident_key, status);

                CREATE INDEX IF NOT EXISTS idx_incidents_status
                    ON incidents (status);

                CREATE TABLE IF NOT EXISTS incident_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    incident_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    event_note TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (incident_id) REFERENCES incidents (incident_id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_incident_events_incident_id
                    ON incident_events (incident_id);

                CREATE TABLE IF NOT EXISTS incident_ai_analyses (
                    analysis_id TEXT PRIMARY KEY,
                    incident_id TEXT NOT NULL,
                    context_fingerprint TEXT NOT NULL,
                    status TEXT NOT NULL,
                    analysis_json TEXT,
                    error_message TEXT,
                    model_name TEXT NOT NULL,
                    latency_ms INTEGER NOT NULL DEFAULT 0,
                    prompt_tokens INTEGER,
                    completion_tokens INTEGER,
                    total_tokens INTEGER,
                    generated_at TEXT NOT NULL,
                    FOREIGN KEY (incident_id) REFERENCES incidents (incident_id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_ai_analyses_incident_time
                    ON incident_ai_analyses (incident_id, generated_at DESC);

                CREATE TABLE IF NOT EXISTS monitoring_runs (
                    run_id TEXT PRIMARY KEY,
                    executed_at TEXT NOT NULL,
                    scenario TEXT NOT NULL,
                    total_checks INTEGER NOT NULL,
                    alerts_detected INTEGER NOT NULL,
                    incidents_created INTEGER NOT NULL,
                    incidents_updated INTEGER NOT NULL,
                    incidents_resolved INTEGER NOT NULL,
                    overall_health TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

            # Backward-compatible migration for Phase 1 SQLite databases
            columns = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(incidents);").fetchall()
            }
            if "metrics_json" not in columns:
                conn.execute(
                    "ALTER TABLE incidents ADD COLUMN metrics_json TEXT NOT NULL DEFAULT '{}';"
                )

    @staticmethod
    def _row_to_incident(row: sqlite3.Row) -> Incident:
        raw_metrics = row["metrics_json"] if "metrics_json" in row.keys() else "{}"
        try:
            metrics = json.loads(raw_metrics) if raw_metrics else {}
        except json.JSONDecodeError:
            metrics = {}
        return Incident(
            incident_id=row["incident_id"],
            incident_key=row["incident_key"],
            source=row["source"],
            affected_service=row["affected_service"],
            description=row["description"],
            severity=row["severity"],
            status=row["status"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            acknowledged_at=row["acknowledged_at"],
            resolved_at=row["resolved_at"],
            resolution_note=row["resolution_note"],
            occurrence_count=int(row["occurrence_count"]),
            metrics=metrics if isinstance(metrics, dict) else {},
        )

    @staticmethod
    def _row_to_ai_analysis(row: sqlite3.Row) -> IncidentAIAnalysisRecord:
        raw_json = row["analysis_json"]
        analysis_data: Optional[Dict[str, Any]] = None
        if raw_json:
            try:
                parsed = json.loads(raw_json)
                if isinstance(parsed, dict):
                    analysis_data = parsed
            except json.JSONDecodeError:
                analysis_data = None
        return IncidentAIAnalysisRecord(
            analysis_id=row["analysis_id"],
            incident_id=row["incident_id"],
            context_fingerprint=row["context_fingerprint"],
            status=row["status"],
            analysis_data=analysis_data,
            error_message=row["error_message"],
            model_name=row["model_name"],
            latency_ms=int(row["latency_ms"]),
            prompt_tokens=row["prompt_tokens"],
            completion_tokens=row["completion_tokens"],
            total_tokens=row["total_tokens"],
            generated_at=row["generated_at"],
            from_cache=False,
        )

    @staticmethod
    def _row_to_run(row: sqlite3.Row) -> MonitoringRunRecord:
        return MonitoringRunRecord(
            run_id=row["run_id"],
            executed_at=row["executed_at"],
            scenario=row["scenario"],
            total_checks=int(row["total_checks"]),
            alerts_detected=int(row["alerts_detected"]),
            incidents_created=int(row["incidents_created"]),
            incidents_updated=int(row["incidents_updated"]),
            incidents_resolved=int(row["incidents_resolved"]),
            overall_health=row["overall_health"],
        )

    def create_incident(self, incident: Incident, event_note: str) -> Incident:
        """Insert a new incident and record its creation event."""
        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO incidents (
                    incident_id, incident_key, source, affected_service,
                    description, severity, status, created_at, updated_at,
                    acknowledged_at, resolved_at, resolution_note, occurrence_count,
                    metrics_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    incident.incident_id,
                    incident.incident_key,
                    incident.source,
                    incident.affected_service,
                    incident.description,
                    incident.severity,
                    incident.status,
                    incident.created_at,
                    incident.updated_at,
                    incident.acknowledged_at,
                    incident.resolved_at,
                    incident.resolution_note,
                    incident.occurrence_count,
                    json.dumps(incident.metrics or {}),
                ),
            )
            conn.execute(
                """
                INSERT INTO incident_events (incident_id, event_type, event_note, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (incident.incident_id, "CREATED", event_note, incident.created_at),
            )
        return incident

    def update_incident(
        self,
        incident: Incident,
        event_type: Optional[str] = None,
        event_note: Optional[str] = None,
    ) -> Incident:
        """Update an existing incident and optionally append an audit event."""
        with self._connection() as conn:
            conn.execute(
                """
                UPDATE incidents
                SET description = ?,
                    severity = ?,
                    status = ?,
                    updated_at = ?,
                    acknowledged_at = ?,
                    resolved_at = ?,
                    resolution_note = ?,
                    occurrence_count = ?,
                    metrics_json = ?
                WHERE incident_id = ?
                """,
                (
                    incident.description,
                    incident.severity,
                    incident.status,
                    incident.updated_at,
                    incident.acknowledged_at,
                    incident.resolved_at,
                    incident.resolution_note,
                    incident.occurrence_count,
                    json.dumps(incident.metrics or {}),
                    incident.incident_id,
                ),
            )
            if event_type and event_note:
                conn.execute(
                    """
                    INSERT INTO incident_events (incident_id, event_type, event_note, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (incident.incident_id, event_type, event_note, incident.updated_at),
                )
        return incident

    def add_incident_event(
        self,
        incident_id: str,
        event_type: str,
        event_note: str,
        created_at: Optional[str] = None,
    ) -> None:
        """Append an audit timeline event for an incident without mutating incident fields."""
        timestamp = created_at or utc_now_iso()
        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO incident_events (incident_id, event_type, event_note, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (incident_id, event_type, event_note, timestamp),
            )

    def get_incident_by_id(self, incident_id: str) -> Optional[Incident]:
        """Fetch an incident by its unique ID."""
        with self._connection() as conn:
            row = conn.execute(
                "SELECT * FROM incidents WHERE incident_id = ?",
                (incident_id,),
            ).fetchone()
            return self._row_to_incident(row) if row else None

    def get_active_incident_by_key(self, incident_key: str) -> Optional[Incident]:
        """Return an OPEN or ACKNOWLEDGED incident matching the stable incident key."""
        with self._connection() as conn:
            row = conn.execute(
                """
                SELECT * FROM incidents
                WHERE incident_key = ?
                  AND status IN (?, ?)
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (
                    incident_key,
                    IncidentStatus.OPEN.value,
                    IncidentStatus.ACKNOWLEDGED.value,
                ),
            ).fetchone()
            return self._row_to_incident(row) if row else None

    def list_active_incidents(self) -> List[Incident]:
        """Return all OPEN and ACKNOWLEDGED incidents."""
        with self._connection() as conn:
            rows = conn.execute(
                """
                SELECT * FROM incidents
                WHERE status IN (?, ?)
                ORDER BY created_at DESC
                """,
                (IncidentStatus.OPEN.value, IncidentStatus.ACKNOWLEDGED.value),
            ).fetchall()
            return [self._row_to_incident(row) for row in rows]

    def list_incidents(
        self,
        severity: Optional[str] = None,
        source: Optional[str] = None,
        status: Optional[str] = None,
    ) -> List[Incident]:
        """Return incidents filtered by optional severity, source, and status."""
        clauses: List[str] = []
        params: List[Any] = []

        if severity and severity != "ALL":
            clauses.append("severity = ?")
            params.append(severity)
        if source and source != "ALL":
            clauses.append("source = ?")
            params.append(source)
        if status and status != "ALL":
            clauses.append("status = ?")
            params.append(status)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        query = f"""
            SELECT * FROM incidents
            {where_sql}
            ORDER BY
                CASE status
                    WHEN 'OPEN' THEN 0
                    WHEN 'ACKNOWLEDGED' THEN 1
                    ELSE 2
                END,
                updated_at DESC
        """
        with self._connection() as conn:
            rows = conn.execute(query, params).fetchall()
            return [self._row_to_incident(row) for row in rows]

    def get_incident_events(self, incident_id: str) -> List[Dict[str, Any]]:
        """Return chronological audit events for an incident."""
        with self._connection() as conn:
            rows = conn.execute(
                """
                SELECT event_type, event_note, created_at
                FROM incident_events
                WHERE incident_id = ?
                ORDER BY id ASC
                """,
                (incident_id,),
            ).fetchall()
            return [
                {
                    "event_type": row["event_type"],
                    "event_note": row["event_note"],
                    "created_at": row["created_at"],
                }
                for row in rows
            ]

    def save_ai_analysis(
        self,
        record: IncidentAIAnalysisRecord,
    ) -> IncidentAIAnalysisRecord:
        """Persist an AI incident analysis record in SQLite."""
        analysis_json = (
            json.dumps(record.analysis_data) if record.analysis_data is not None else None
        )
        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO incident_ai_analyses (
                    analysis_id, incident_id, context_fingerprint, status,
                    analysis_json, error_message, model_name, latency_ms,
                    prompt_tokens, completion_tokens, total_tokens, generated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.analysis_id,
                    record.incident_id,
                    record.context_fingerprint,
                    record.status,
                    analysis_json,
                    record.error_message,
                    record.model_name,
                    int(record.latency_ms),
                    record.prompt_tokens,
                    record.completion_tokens,
                    record.total_tokens,
                    record.generated_at,
                ),
            )
        return record

    def get_latest_ai_analysis(
        self,
        incident_id: str,
    ) -> Optional[IncidentAIAnalysisRecord]:
        """Return the most recent AI analysis record (SUCCESS or FAILED) for an incident."""
        with self._connection() as conn:
            row = conn.execute(
                """
                SELECT * FROM incident_ai_analyses
                WHERE incident_id = ?
                ORDER BY generated_at DESC, rowid DESC
                LIMIT 1
                """,
                (incident_id,),
            ).fetchone()
            return self._row_to_ai_analysis(row) if row else None

    def get_latest_successful_ai_analysis(
        self,
        incident_id: str,
    ) -> Optional[IncidentAIAnalysisRecord]:
        """Return the most recent successful AI analysis for an incident."""
        with self._connection() as conn:
            row = conn.execute(
                """
                SELECT * FROM incident_ai_analyses
                WHERE incident_id = ?
                  AND status = ?
                ORDER BY generated_at DESC, rowid DESC
                LIMIT 1
                """,
                (incident_id, AIAnalysisStatus.SUCCESS.value),
            ).fetchone()
            return self._row_to_ai_analysis(row) if row else None

    def list_ai_analyses_for_incident(
        self,
        incident_id: str,
    ) -> List[IncidentAIAnalysisRecord]:
        """Return all AI analysis records for an incident, newest first."""
        with self._connection() as conn:
            rows = conn.execute(
                """
                SELECT * FROM incident_ai_analyses
                WHERE incident_id = ?
                ORDER BY generated_at DESC, rowid DESC
                """,
                (incident_id,),
            ).fetchall()
            return [self._row_to_ai_analysis(row) for row in rows]

    def get_latest_ai_analyses_map(
        self,
        incident_ids: List[str],
    ) -> Dict[str, IncidentAIAnalysisRecord]:
        """Return a map of incident_id -> latest AI analysis record."""
        if not incident_ids:
            return {}
        result: Dict[str, IncidentAIAnalysisRecord] = {}
        for incident_id in incident_ids:
            latest = self.get_latest_ai_analysis(incident_id)
            if latest is not None:
                result[incident_id] = latest
        return result

    def save_monitoring_run(self, record: MonitoringRunRecord) -> MonitoringRunRecord:
        """Persist a monitoring execution run summary."""
        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO monitoring_runs (
                    run_id, executed_at, scenario, total_checks,
                    alerts_detected, incidents_created, incidents_updated,
                    incidents_resolved, overall_health
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.run_id,
                    record.executed_at,
                    record.scenario,
                    record.total_checks,
                    record.alerts_detected,
                    record.incidents_created,
                    record.incidents_updated,
                    record.incidents_resolved,
                    record.overall_health,
                ),
            )
        return record

    def get_latest_monitoring_run(self) -> Optional[MonitoringRunRecord]:
        """Return the most recent monitoring execution record."""
        with self._connection() as conn:
            row = conn.execute(
                """
                SELECT * FROM monitoring_runs
                ORDER BY executed_at DESC, rowid DESC
                LIMIT 1
                """
            ).fetchone()
            return self._row_to_run(row) if row else None

    def list_monitoring_runs(self, limit: int = 20) -> List[MonitoringRunRecord]:
        """Return recent monitoring runs."""
        with self._connection() as conn:
            rows = conn.execute(
                """
                SELECT * FROM monitoring_runs
                ORDER BY executed_at DESC, rowid DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [self._row_to_run(row) for row in rows]

    def load_settings(self) -> MonitoringSettings:
        """Load monitoring settings from SQLite or return defaults."""
        with self._connection() as conn:
            row = conn.execute(
                "SELECT value FROM app_settings WHERE key = 'monitoring_settings'"
            ).fetchone()
            if not row:
                defaults = MonitoringSettings()
                self.save_settings(defaults)
                return defaults
            return MonitoringSettings.from_dict(json.loads(row["value"]))

    def save_settings(self, settings: MonitoringSettings) -> MonitoringSettings:
        """Persist monitoring settings in SQLite."""
        now = utc_now_iso()
        payload = json.dumps(settings.to_dict())
        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO app_settings (key, value, updated_at)
                VALUES ('monitoring_settings', ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                (payload, now),
            )
        return settings

    def reset_all_data(self) -> MonitoringSettings:
        """Delete all incidents, AI analyses, history, runs, and restore default settings."""
        defaults = MonitoringSettings()
        with self._connection() as conn:
            conn.execute("DELETE FROM incident_ai_analyses;")
            conn.execute("DELETE FROM incident_events;")
            conn.execute("DELETE FROM incidents;")
            conn.execute("DELETE FROM monitoring_runs;")
            conn.execute("DELETE FROM app_settings;")
        self.save_settings(defaults)
        return defaults
