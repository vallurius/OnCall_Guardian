"""Domain models and enums for AI On-Call Guardian."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from src.config import (
    DEFAULT_AUTO_ANALYZE_NEW_INCIDENTS,
    DEFAULT_GROQ_MODEL,
    DEFAULT_SCENARIO,
    DEFAULT_SPLUNK_BASELINES,
    DEFAULT_SPLUNK_MIN_ERROR_DELTA,
    DEFAULT_SPLUNK_SPIKE_MULTIPLIER,
    DEFAULT_SPLUNK_WARNING_MULTIPLIER,
    DEFAULT_SQS_DLQ_ALERT_THRESHOLD,
    DEFAULT_SQS_WARNING_QUEUE_DEPTH,
)


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class MonitoringSource(str, Enum):
    """Supported monitoring data sources."""

    SQS = "AWS SQS"
    SPLUNK = "Splunk"
    DYNATRACE = "Dynatrace"


class HealthStatus(str, Enum):
    """Traffic-light health indicator."""

    GREEN = "GREEN"
    AMBER = "AMBER"
    RED = "RED"


class Severity(str, Enum):
    """Incident severity levels."""

    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class IncidentStatus(str, Enum):
    """Incident lifecycle states."""

    OPEN = "OPEN"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    RESOLVED = "RESOLVED"


class AIAnalysisStatus(str, Enum):
    """Execution outcome of an AI incident analysis."""

    SUCCESS = "SUCCESS"
    FAILED = "FAILED"


@dataclass
class MonitoringSettings:
    """Configurable thresholds, active demo scenario, and GenAI settings."""

    sqs_dlq_alert_threshold: int = DEFAULT_SQS_DLQ_ALERT_THRESHOLD
    sqs_warning_queue_depth: int = DEFAULT_SQS_WARNING_QUEUE_DEPTH
    splunk_spike_multiplier: float = DEFAULT_SPLUNK_SPIKE_MULTIPLIER
    splunk_warning_multiplier: float = DEFAULT_SPLUNK_WARNING_MULTIPLIER
    splunk_min_error_delta: int = DEFAULT_SPLUNK_MIN_ERROR_DELTA
    splunk_baselines: Dict[str, int] = field(
        default_factory=lambda: dict(DEFAULT_SPLUNK_BASELINES)
    )
    active_scenario: str = DEFAULT_SCENARIO
    groq_model: str = DEFAULT_GROQ_MODEL
    auto_analyze_new_incidents: bool = DEFAULT_AUTO_ANALYZE_NEW_INCIDENTS

    def to_dict(self) -> Dict[str, Any]:
        return {
            "sqs_dlq_alert_threshold": int(self.sqs_dlq_alert_threshold),
            "sqs_warning_queue_depth": int(self.sqs_warning_queue_depth),
            "splunk_spike_multiplier": float(self.splunk_spike_multiplier),
            "splunk_warning_multiplier": float(self.splunk_warning_multiplier),
            "splunk_min_error_delta": int(self.splunk_min_error_delta),
            "splunk_baselines": {
                str(k): int(v) for k, v in self.splunk_baselines.items()
            },
            "active_scenario": str(self.active_scenario),
            "groq_model": str(self.groq_model),
            "auto_analyze_new_incidents": bool(self.auto_analyze_new_incidents),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MonitoringSettings":
        baselines = dict(DEFAULT_SPLUNK_BASELINES)
        if isinstance(data.get("splunk_baselines"), dict):
            for key, value in data["splunk_baselines"].items():
                baselines[str(key)] = int(value)

        return cls(
            sqs_dlq_alert_threshold=int(
                data.get("sqs_dlq_alert_threshold", DEFAULT_SQS_DLQ_ALERT_THRESHOLD)
            ),
            sqs_warning_queue_depth=int(
                data.get("sqs_warning_queue_depth", DEFAULT_SQS_WARNING_QUEUE_DEPTH)
            ),
            splunk_spike_multiplier=float(
                data.get("splunk_spike_multiplier", DEFAULT_SPLUNK_SPIKE_MULTIPLIER)
            ),
            splunk_warning_multiplier=float(
                data.get("splunk_warning_multiplier", DEFAULT_SPLUNK_WARNING_MULTIPLIER)
            ),
            splunk_min_error_delta=int(
                data.get("splunk_min_error_delta", DEFAULT_SPLUNK_MIN_ERROR_DELTA)
            ),
            splunk_baselines=baselines,
            active_scenario=str(data.get("active_scenario", DEFAULT_SCENARIO)),
            groq_model=str(data.get("groq_model", DEFAULT_GROQ_MODEL)).strip()
            or DEFAULT_GROQ_MODEL,
            auto_analyze_new_incidents=bool(
                data.get(
                    "auto_analyze_new_incidents",
                    DEFAULT_AUTO_ANALYZE_NEW_INCIDENTS,
                )
            ),
        )


@dataclass
class MonitoringCheckResult:
    """Result of evaluating a single monitored resource."""

    source: MonitoringSource
    service_name: str
    incident_key: str
    health_status: HealthStatus
    is_alert: bool
    severity: Optional[Severity]
    summary: str
    description: str
    metrics: Dict[str, Any] = field(default_factory=dict)
    checked_at: str = field(default_factory=utc_now_iso)


@dataclass
class Incident:
    """Persisted incident record."""

    incident_id: str
    incident_key: str
    source: str
    affected_service: str
    description: str
    severity: str
    status: str
    created_at: str
    updated_at: str
    acknowledged_at: Optional[str] = None
    resolved_at: Optional[str] = None
    resolution_note: Optional[str] = None
    occurrence_count: int = 1
    metrics: Dict[str, Any] = field(default_factory=dict)


@dataclass
class IncidentAIAnalysisRecord:
    """Persisted GenAI incident analysis and execution telemetry."""

    analysis_id: str
    incident_id: str
    context_fingerprint: str
    status: str
    analysis_data: Optional[Dict[str, Any]]
    error_message: Optional[str]
    model_name: str
    latency_ms: int
    prompt_tokens: Optional[int]
    completion_tokens: Optional[int]
    total_tokens: Optional[int]
    generated_at: str
    from_cache: bool = False


@dataclass
class MonitoringRunRecord:
    """Metadata for a completed monitoring sweep."""

    run_id: str
    executed_at: str
    scenario: str
    total_checks: int
    alerts_detected: int
    incidents_created: int
    incidents_updated: int
    incidents_resolved: int
    overall_health: str


@dataclass
class MonitoringExecutionReport:
    """Full output of executing all monitors and reconciling incidents."""

    run_record: MonitoringRunRecord
    results: List[MonitoringCheckResult]
    created_incidents: List[Incident] = field(default_factory=list)
    updated_incidents: List[Incident] = field(default_factory=list)
    resolved_incidents: List[Incident] = field(default_factory=list)
    ai_analyses: List[IncidentAIAnalysisRecord] = field(default_factory=list)
