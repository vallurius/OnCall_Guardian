"""GenAI-powered incident analysis and cross-source correlation service."""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any, Dict, List, Optional

from src.database.sqlite_store import SQLiteStore
from src.models import (
    AIAnalysisStatus,
    Incident,
    IncidentAIAnalysisRecord,
    MonitoringSettings,
    utc_now_iso,
)
from src.services.ai_schemas import IncidentAIAnalysisPayload
from src.services.llm_service import GroqLLMService, LLMServiceError

SYSTEM_PROMPT = """You are a senior Site Reliability Engineer (SRE) performing structured triage for AI On-Call Guardian.

CRITICAL GROUNDING RULES:
1. Clearly distinguish OBSERVED FACTS (directly present in the provided JSON context) from AI-GENERATED HYPOTHESES.
2. NEVER invent monitoring metrics, log lines, stack traces, deployments, timestamps, or confirmed root causes that are not in the input payload.
3. All root causes MUST be framed as possible hypotheses ("possible_root_causes"), never confirmed facts.
4. For incident correlation across AWS SQS, Splunk, and Dynatrace:
   - Evaluate whether active incidents in `related_active_incidents` could share an underlying cause or cascading failure path (for example, Payment API RED + Checkout Splunk errors + Checkout/Payment SQS DLQ backlog).
   - Frame every link as a POTENTIAL relationship based on available evidence, NEVER confirmed causation.
   - ONLY cite incident IDs that appear verbatim in `related_active_incidents`. If `related_active_incidents` is empty, set `is_potentially_correlated` to false and `related_incidents` to [].
5. Return ONLY a single valid JSON object matching this exact schema (no extra prose, no markdown):
{
  "incident_title": "concise factual title",
  "executive_summary": "2-3 sentence summary separating observed facts from unconfirmed hypotheses",
  "observed_facts": ["direct factual observation grounded strictly in supplied metrics/timestamps/description"],
  "technical_explanation": "technical analysis explaining what the observed signals indicate and what remains unconfirmed",
  "possible_root_causes": [
    {
      "hypothesis": "possible cause framed explicitly as a hypothesis",
      "confidence": "HIGH | MEDIUM | LOW",
      "supporting_evidence": ["specific observed fact from input supporting this hypothesis"]
    }
  ],
  "recommended_severity": "CRITICAL | HIGH | MEDIUM | LOW",
  "severity_rationale": "why this severity is recommended based on observed metrics and scope",
  "potential_business_impact": "likely customer or operational impact based on affected services",
  "affected_services": ["list of directly observed or potentially impacted services"],
  "recommended_troubleshooting_steps": ["concrete, prioritized next verification or mitigation step"],
  "missing_evidence": ["specific logs, traces, metrics, or deployment checks needed to confirm the root cause"],
  "incident_correlation": {
    "is_potentially_correlated": true,
    "correlation_summary": "summary of potential cross-source relationships based on available evidence without claiming confirmed causation",
    "related_incidents": [
      {
        "incident_id": "exact incident_id from related_active_incidents",
        "source": "AWS SQS | Splunk | Dynatrace",
        "affected_service": "exact affected_service",
        "relationship_hypothesis": "how these alerts may be related based on observed signals",
        "confidence": "HIGH | MEDIUM | LOW"
      }
    ],
    "shared_impact_hypothesis": "optional brief hypothesis of shared user/system flow or null"
  }
}"""


class AIAnalysisService:
    """Orchestrates grounded Groq analysis, correlation, caching, and SQLite persistence."""

    def __init__(
        self,
        store: SQLiteStore,
        llm_service: GroqLLMService,
    ) -> None:
        self.store = store
        self.llm_service = llm_service

    @staticmethod
    def _extract_baselines(
        incident: Incident,
        settings: MonitoringSettings,
    ) -> Dict[str, Any]:
        """Extract relevant baseline or threshold values for the incident when available."""
        metrics = incident.metrics or {}
        baselines: Dict[str, Any] = {}

        if "baseline_error_count" in metrics and metrics["baseline_error_count"] is not None:
            baselines["baseline_error_count"] = metrics["baseline_error_count"]
        if "spike_threshold" in metrics and metrics["spike_threshold"] is not None:
            baselines["spike_multiplier_threshold"] = metrics["spike_threshold"]
        if "dlq_threshold" in metrics and metrics["dlq_threshold"] is not None:
            baselines["dlq_alert_threshold"] = metrics["dlq_threshold"]

        # Fallback for Splunk baselines from current settings if missing from metrics
        if incident.source == "Splunk" and "baseline_error_count" not in baselines:
            page_name = str(metrics.get("page_name") or incident.affected_service.replace(" Page", ""))
            if page_name in settings.splunk_baselines:
                baselines["baseline_error_count"] = settings.splunk_baselines[page_name]
                baselines["spike_multiplier_threshold"] = settings.splunk_spike_multiplier

        if incident.source == "AWS SQS" and "dlq_alert_threshold" not in baselines:
            baselines["dlq_alert_threshold"] = settings.sqs_dlq_alert_threshold

        return baselines

    def build_analysis_context(
        self,
        incident: Incident,
        settings: MonitoringSettings,
        related_active_incidents: Optional[List[Incident]] = None,
    ) -> Dict[str, Any]:
        """Build the deterministic structured evidence payload passed to the LLM."""
        active_pool = (
            related_active_incidents
            if related_active_incidents is not None
            else self.store.list_active_incidents()
        )
        siblings = sorted(
            [other for other in active_pool if other.incident_id != incident.incident_id],
            key=lambda item: item.incident_id,
        )

        related_payload = [
            {
                "incident_id": other.incident_id,
                "source": other.source,
                "affected_service": other.affected_service,
                "severity": other.severity,
                "status": other.status,
                "description": other.description,
                "current_metrics": other.metrics or {},
                "created_at": other.created_at,
                "updated_at": other.updated_at,
            }
            for other in siblings
        ]

        return {
            "incident": {
                "incident_id": incident.incident_id,
                "incident_key": incident.incident_key,
                "monitoring_source": incident.source,
                "affected_service": incident.affected_service,
                "current_severity": incident.severity,
                "status": incident.status,
                "error_description": incident.description,
                "current_metrics": incident.metrics or {},
                "baseline_and_threshold_values": self._extract_baselines(
                    incident, settings
                ),
                "occurrence_count": incident.occurrence_count,
                "timestamps": {
                    "created_at": incident.created_at,
                    "updated_at": incident.updated_at,
                    "acknowledged_at": incident.acknowledged_at,
                    "resolved_at": incident.resolved_at,
                },
            },
            "related_active_incidents": related_payload,
        }

    @staticmethod
    def compute_context_fingerprint(context: Dict[str, Any]) -> str:
        """Compute a stable hash of the incident evidence to avoid redundant LLM calls.

        Excludes volatile timestamps such as updated_at and occurrence_count so
        unchanged repeated monitoring sweeps do not trigger duplicate LLM calls.
        """
        inc = context["incident"]
        stable_view = {
            "incident_id": inc["incident_id"],
            "source": inc["monitoring_source"],
            "affected_service": inc["affected_service"],
            "severity": inc["current_severity"],
            "description": inc["error_description"],
            "metrics": inc["current_metrics"],
            "baselines": inc["baseline_and_threshold_values"],
            "related_active": [
                {
                    "incident_id": rel["incident_id"],
                    "source": rel["source"],
                    "affected_service": rel["affected_service"],
                    "severity": rel["severity"],
                    "description": rel["description"],
                }
                for rel in context["related_active_incidents"]
            ],
        }
        serialized = json.dumps(stable_view, sort_keys=True, default=str)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    @staticmethod
    def _sanitize_correlation_links(
        payload: IncidentAIAnalysisPayload,
        valid_related_incidents: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Filter out any hallucinated incident IDs not present in active incidents."""
        data = payload.model_dump()
        corr = data["incident_correlation"]
        cleaned_links = []
        seen_ids = set()
        for link in corr.get("related_incidents", []):
            rel_id = link.get("incident_id")
            if rel_id in valid_related_incidents and rel_id not in seen_ids:
                seen_ids.add(rel_id)
                actual = valid_related_incidents[rel_id]
                cleaned_links.append(
                    {
                        "incident_id": rel_id,
                        "source": actual["source"],
                        "affected_service": actual["affected_service"],
                        "relationship_hypothesis": link["relationship_hypothesis"],
                        "confidence": link["confidence"],
                    }
                )
        corr["related_incidents"] = cleaned_links
        if not cleaned_links:
            corr["is_potentially_correlated"] = False
        return data

    def is_llm_configured(self) -> bool:
        """Return True if Groq API credentials or an injected client are ready."""
        return self.llm_service.is_configured()

    def analyze_incident(
        self,
        incident_id: str,
        model_name: Optional[str] = None,
        force_regenerate: bool = False,
    ) -> IncidentAIAnalysisRecord:
        """Generate or retrieve cached structured GenAI analysis for an incident."""
        incident = self.store.get_incident_by_id(incident_id)
        if incident is None:
            raise ValueError(f"Incident '{incident_id}' not found.")

        settings = self.store.load_settings()
        effective_model = (
            (model_name or settings.groq_model or self.llm_service.default_model).strip()
            or self.llm_service.default_model
        )

        context = self.build_analysis_context(incident, settings)
        fingerprint = self.compute_context_fingerprint(context)

        if not force_regenerate:
            cached = self.store.get_latest_successful_ai_analysis(incident_id)
            if (
                cached is not None
                and cached.context_fingerprint == fingerprint
                and cached.model_name == effective_model
            ):
                cached.from_cache = True
                return cached

        user_prompt = (
            "Analyze the following production monitoring incident and its active "
            "sibling incidents. Return strictly valid JSON adhering to the schema.\n\n"
            f"{json.dumps(context, indent=2)}"
        )

        analysis_id = f"AI-{uuid.uuid4().hex[:8].upper()}"
        generated_at = utc_now_iso()

        try:
            response = self.llm_service.generate_structured_json(
                system_prompt=SYSTEM_PROMPT,
                user_prompt=user_prompt,
                schema_model=IncidentAIAnalysisPayload,
                model=effective_model,
            )
            valid_related = {
                item["incident_id"]: item
                for item in context["related_active_incidents"]
            }
            sanitized_data = self._sanitize_correlation_links(
                response.data, valid_related
            )
            record = IncidentAIAnalysisRecord(
                analysis_id=analysis_id,
                incident_id=incident_id,
                context_fingerprint=fingerprint,
                status=AIAnalysisStatus.SUCCESS.value,
                analysis_data=sanitized_data,
                error_message=None,
                model_name=response.model_name,
                latency_ms=response.latency_ms,
                prompt_tokens=response.prompt_tokens,
                completion_tokens=response.completion_tokens,
                total_tokens=response.total_tokens,
                generated_at=generated_at,
                from_cache=False,
            )
            self.store.save_ai_analysis(record)
            action_label = "regenerated" if force_regenerate else "generated"
            token_note = (
                f", {record.total_tokens} tokens"
                if record.total_tokens is not None
                else ""
            )
            self.store.add_incident_event(
                incident_id=incident_id,
                event_type="AI_ANALYZED",
                event_note=(
                    f"AI analysis {action_label} using {record.model_name} "
                    f"({record.latency_ms}ms{token_note})."
                ),
                created_at=generated_at,
            )
            return record
        except LLMServiceError as exc:
            failed_record = IncidentAIAnalysisRecord(
                analysis_id=analysis_id,
                incident_id=incident_id,
                context_fingerprint=fingerprint,
                status=AIAnalysisStatus.FAILED.value,
                analysis_data=None,
                error_message=str(exc),
                model_name=effective_model,
                latency_ms=0,
                prompt_tokens=None,
                completion_tokens=None,
                total_tokens=None,
                generated_at=generated_at,
                from_cache=False,
            )
            self.store.save_ai_analysis(failed_record)
            self.store.add_incident_event(
                incident_id=incident_id,
                event_type="AI_ANALYSIS_FAILED",
                event_note=f"AI analysis failed ({effective_model}): {exc}",
                created_at=generated_at,
            )
            return failed_record

    def analyze_new_incidents(
        self,
        new_incidents: List[Incident],
        settings: Optional[MonitoringSettings] = None,
    ) -> List[IncidentAIAnalysisRecord]:
        """Automatically analyze newly detected incidents without disrupting monitoring."""
        if not new_incidents:
            return []

        effective_settings = settings or self.store.load_settings()
        if not effective_settings.auto_analyze_new_incidents:
            return []
        if not self.llm_service.is_configured():
            return []

        records: List[IncidentAIAnalysisRecord] = []
        for incident in new_incidents:
            try:
                record = self.analyze_incident(
                    incident_id=incident.incident_id,
                    model_name=effective_settings.groq_model,
                    force_regenerate=False,
                )
                records.append(record)
            except Exception as exc:  # Defensive safeguard so monitoring never fails
                records.append(
                    IncidentAIAnalysisRecord(
                        analysis_id=f"AI-{uuid.uuid4().hex[:8].upper()}",
                        incident_id=incident.incident_id,
                        context_fingerprint="",
                        status=AIAnalysisStatus.FAILED.value,
                        analysis_data=None,
                        error_message=f"Unexpected analysis error: {exc}",
                        model_name=effective_settings.groq_model,
                        latency_ms=0,
                        prompt_tokens=None,
                        completion_tokens=None,
                        total_tokens=None,
                        generated_at=utc_now_iso(),
                        from_cache=False,
                    )
                )
        return records

    def get_latest_analysis(
        self,
        incident_id: str,
    ) -> Optional[IncidentAIAnalysisRecord]:
        """Fetch the most recent AI analysis record for an incident."""
        return self.store.get_latest_ai_analysis(incident_id)

    def get_latest_analyses_map(
        self,
        incident_ids: List[str],
    ) -> Dict[str, IncidentAIAnalysisRecord]:
        """Fetch latest AI analysis records keyed by incident_id."""
        return self.store.get_latest_ai_analyses_map(incident_ids)
