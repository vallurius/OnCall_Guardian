"""Unit tests for Phase 2 GenAI incident analysis, correlation, caching, and resilience."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional

import groq
import httpx
import pytest

from src.database.sqlite_store import SQLiteStore
from src.models import AIAnalysisStatus
from src.services.ai_analysis_service import AIAnalysisService
from src.services.ai_schemas import IncidentAIAnalysisPayload
from src.services.incident_service import IncidentService
from src.services.llm_service import (
    GroqLLMService,
    LLMInvalidResponseError,
    LLMNotConfiguredError,
    LLMRateLimitError,
    LLMTimeoutError,
)
from src.services.monitoring_service import MonitoringService


def _sample_valid_analysis_dict(
    related_incidents: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    links = related_incidents or []
    return {
        "incident_title": "Checkout Error Spike Potentially Linked to Payment Gateway Degradation",
        "executive_summary": (
            "Observed Checkout page errors rose sharply above baseline. "
            "AI hypothesis suggests a potential link to concurrent payment-gateway-service degradation."
        ),
        "observed_facts": [
            "Splunk reported 94 errors on Checkout page versus baseline 12 (7.83x).",
            "Top observed error code is HTTP_502_CHECKOUT_FAILURE.",
        ],
        "technical_explanation": (
            "The observed HTTP 502 spike on Checkout indicates upstream gateway responses are failing "
            "or timing out, though direct request traces are not yet confirmed."
        ),
        "possible_root_causes": [
            {
                "hypothesis": "Upstream payment-gateway-service timeouts causing Checkout 502 responses",
                "confidence": "HIGH",
                "supporting_evidence": [
                    "Checkout errors surged to 94 (HTTP_502_CHECKOUT_FAILURE)",
                    "Concurrent RED alert on payment-gateway-service",
                ],
            },
            {
                "hypothesis": "Downstream order queue consumer stalls causing retry amplification",
                "confidence": "MEDIUM",
                "supporting_evidence": ["Concurrent messages detected in checkout-orders-dlq"],
            },
        ],
        "recommended_severity": "CRITICAL",
        "severity_rationale": "Direct customer checkout flow is impacted with 7.83x error surge.",
        "potential_business_impact": "Customers may be unable to complete purchases, risking direct revenue loss.",
        "affected_services": ["Checkout Page", "payment-gateway-service", "checkout-orders-dlq"],
        "recommended_troubleshooting_steps": [
            "Inspect payment-gateway-service logs and connection pool saturation metrics.",
            "Verify recent deployments or TLS certificate changes on upstream payment processors.",
            "Sample failed payloads in checkout-orders-dlq to check for common timeout exceptions.",
        ],
        "missing_evidence": [
            "Distributed traces linking Checkout HTTP 502 requests to payment-gateway-service spans.",
            "Recent deployment / config change audit log for the past 2 hours.",
        ],
        "incident_correlation": {
            "is_potentially_correlated": bool(links),
            "correlation_summary": (
                "Available telemetry suggests Checkout Splunk errors, payment-gateway-service RED state, "
                "and checkout-orders-dlq messages may be part of a shared checkout/payment degradation "
                "(potential correlation, not confirmed causation)."
            ),
            "related_incidents": links,
            "shared_impact_hypothesis": (
                "End-to-end checkout and payment fulfillment pipeline may be impacted simultaneously."
                if links
                else None
            ),
        },
    }


class FakeGroqClient:
    """Deterministic mock Groq SDK client capturing requests and returning canned responses."""

    def __init__(
        self,
        responder: Callable[[Dict[str, Any]], Any],
    ) -> None:
        self.responder = responder
        self.calls: List[Dict[str, Any]] = []
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create)
        )

    def _create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self.responder(kwargs)


def _make_completion(
    content: str,
    model: str = "llama-3.3-70b-versatile",
    prompt_tokens: int = 420,
    completion_tokens: int = 280,
) -> Any:
    return SimpleNamespace(
        model=model,
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
        usage=SimpleNamespace(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
        ),
    )


def test_llm_service_parses_structured_json_and_tracks_usage() -> None:
    payload = _sample_valid_analysis_dict()
    fenced_json = f"```json\n{json.dumps(payload)}\n```"
    fake_client = FakeGroqClient(lambda kwargs: _make_completion(fenced_json, model=kwargs["model"]))

    llm_service = GroqLLMService(client=fake_client, default_model="llama-3.3-70b-versatile")
    result = llm_service.generate_structured_json(
        system_prompt="Return JSON",
        user_prompt="Analyze incident",
        schema_model=IncidentAIAnalysisPayload,
        model="llama-3.1-8b-instant",
    )

    assert result.data.recommended_severity == "CRITICAL"
    assert result.model_name == "llama-3.1-8b-instant"
    assert result.latency_ms >= 1
    assert result.prompt_tokens == 420
    assert result.completion_tokens == 280
    assert result.total_tokens == 700
    assert fake_client.calls[0]["response_format"] == {"type": "json_object"}


def test_llm_service_handles_missing_key_rate_limit_timeout_and_invalid_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    unconfigured = GroqLLMService(api_key=None, client=None)
    assert unconfigured.is_configured() is False
    with pytest.raises(LLMNotConfiguredError):
        unconfigured.generate_structured_json("sys", "usr", IncidentAIAnalysisPayload)

    # Rate limit error
    req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    resp_429 = httpx.Response(429, request=req)
    rate_client = FakeGroqClient(
        lambda _: (_ for _ in ()).throw(
            groq.RateLimitError("Too many requests", response=resp_429, body=None)
        )
    )
    with pytest.raises(LLMRateLimitError):
        GroqLLMService(client=rate_client).generate_structured_json(
            "sys", "usr", IncidentAIAnalysisPayload
        )

    # Timeout error
    timeout_client = FakeGroqClient(
        lambda _: (_ for _ in ()).throw(groq.APITimeoutError(request=req))
    )
    with pytest.raises(LLMTimeoutError):
        GroqLLMService(client=timeout_client).generate_structured_json(
            "sys", "usr", IncidentAIAnalysisPayload
        )

    # Malformed JSON
    bad_json_client = FakeGroqClient(lambda _: _make_completion("not valid json {{{"))
    with pytest.raises(LLMInvalidResponseError):
        GroqLLMService(client=bad_json_client).generate_structured_json(
            "sys", "usr", IncidentAIAnalysisPayload
        )

    # Schema validation failure (missing required fields)
    bad_schema_client = FakeGroqClient(
        lambda _: _make_completion(json.dumps({"incident_title": "Incomplete"}))
    )
    with pytest.raises(LLMInvalidResponseError):
        GroqLLMService(client=bad_schema_client).generate_structured_json(
            "sys", "usr", IncidentAIAnalysisPayload
        )


def test_ai_analysis_context_correlation_and_hallucination_filtering(guardian_env) -> None:
    store, scenario_service, incident_service, monitoring_service, _ = guardian_env

    scenario_service.apply_scenario("multiple_failures")
    monitoring_service.run_monitoring()

    active = incident_service.list_active_incidents()
    checkout_inc = next(inc for inc in active if inc.incident_key == "splunk:checkout")
    payment_inc = next(
        inc for inc in active if inc.incident_key == "dynatrace:payment-gateway-service"
    )
    dlq_inc = next(inc for inc in active if inc.incident_key == "sqs:checkout-orders-dlq")

    canned_links = [
        {
            "incident_id": payment_inc.incident_id,
            "source": "Dynatrace",
            "affected_service": payment_inc.affected_service,
            "relationship_hypothesis": "Payment gateway RED state may cause Checkout 502 timeouts.",
            "confidence": "HIGH",
        },
        {
            "incident_id": dlq_inc.incident_id,
            "source": "AWS SQS",
            "affected_service": dlq_inc.affected_service,
            "relationship_hypothesis": "Failed checkout order messages may indicate downstream processing failure.",
            "confidence": "MEDIUM",
        },
        {
            "incident_id": "INC-HALLUCINATED-999999",
            "source": "Splunk",
            "affected_service": "nonexistent-service",
            "relationship_hypothesis": "Should be stripped by sanitizer.",
            "confidence": "LOW",
        },
    ]

    fake_client = FakeGroqClient(
        lambda kwargs: _make_completion(
            json.dumps(_sample_valid_analysis_dict(related_incidents=canned_links)),
            model=kwargs["model"],
        )
    )
    llm_service = GroqLLMService(client=fake_client)
    ai_service = AIAnalysisService(store=store, llm_service=llm_service)

    record = ai_service.analyze_incident(checkout_inc.incident_id)
    assert record.status == AIAnalysisStatus.SUCCESS.value
    assert record.analysis_data is not None
    assert record.from_cache is False
    assert record.total_tokens == 700
    assert record.latency_ms >= 1

    # Verify prompt sent to Groq contained all required fields
    user_prompt = fake_client.calls[0]["messages"][1]["content"]
    assert "Splunk" in user_prompt
    assert "Checkout Page" in user_prompt
    assert "baseline_error_count" in user_prompt
    assert "current_metrics" in user_prompt
    assert payment_inc.incident_id in user_prompt
    assert dlq_inc.incident_id in user_prompt
    assert "created_at" in user_prompt

    # Verify hallucinated ID was filtered out while real cross-source links remain
    returned_links = record.analysis_data["incident_correlation"]["related_incidents"]
    returned_ids = {link["incident_id"] for link in returned_links}
    assert returned_ids == {payment_inc.incident_id, dlq_inc.incident_id}
    assert "INC-HALLUCINATED-999999" not in returned_ids

    # Verify persisted in SQLite & audit timeline updated
    persisted = store.get_latest_ai_analysis(checkout_inc.incident_id)
    assert persisted is not None
    assert persisted.analysis_id == record.analysis_id
    events = incident_service.get_incident_events(checkout_inc.incident_id)
    assert events[-1]["event_type"] == "AI_ANALYZED"


def test_ai_analysis_caches_unchanged_incident_and_regenerates_on_demand(
    guardian_env,
) -> None:
    store, scenario_service, incident_service, monitoring_service, _ = guardian_env

    scenario_service.apply_scenario("splunk_error_spike")
    report = monitoring_service.run_monitoring()
    inc = report.created_incidents[0]

    fake_client = FakeGroqClient(
        lambda kwargs: _make_completion(
            json.dumps(_sample_valid_analysis_dict()), model=kwargs["model"]
        )
    )
    ai_service = AIAnalysisService(store=store, llm_service=GroqLLMService(client=fake_client))

    # First call hits Groq
    first = ai_service.analyze_incident(inc.incident_id)
    assert first.from_cache is False
    assert len(fake_client.calls) == 1

    # Repeated monitoring sweep deduplicates without changing underlying telemetry
    monitoring_service.run_monitoring()

    # Second call should reuse cached SQLite analysis without calling Groq
    second = ai_service.analyze_incident(inc.incident_id)
    assert second.from_cache is True
    assert second.analysis_id == first.analysis_id
    assert len(fake_client.calls) == 1

    # Manual regeneration forces a fresh LLM call and saves a new record
    regen = ai_service.analyze_incident(inc.incident_id, force_regenerate=True)
    assert regen.from_cache is False
    assert regen.analysis_id != first.analysis_id
    assert len(fake_client.calls) == 2


def test_monitoring_continues_normally_when_groq_fails_or_is_unavailable(
    guardian_env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, scenario_service, incident_service, _, data_dir = guardian_env

    # Case 1: Groq API raises timeout during auto-analysis
    req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    failing_client = FakeGroqClient(
        lambda _: (_ for _ in ()).throw(groq.APITimeoutError(request=req))
    )
    failing_ai = AIAnalysisService(
        store=store, llm_service=GroqLLMService(client=failing_client)
    )
    monitoring_with_failing_ai = MonitoringService(
        store=store,
        incident_service=incident_service,
        data_dir=data_dir,
        ai_analysis_service=failing_ai,
    )

    scenario_service.apply_scenario("sqs_dlq_failure")
    report = monitoring_with_failing_ai.run_monitoring()

    assert len(report.created_incidents) == 2
    assert report.run_record.alerts_detected == 2
    assert len(report.ai_analyses) == 2
    assert all(rec.status == AIAnalysisStatus.FAILED.value for rec in report.ai_analyses)
    assert len(incident_service.list_active_incidents()) == 2

    # Case 2: GROQ_API_KEY not configured at all
    scenario_service.reset_demo_data()
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    unconfigured_ai = AIAnalysisService(store=store, llm_service=GroqLLMService())
    monitoring_no_key = MonitoringService(
        store=store,
        incident_service=incident_service,
        data_dir=data_dir,
        ai_analysis_service=unconfigured_ai,
    )
    scenario_service.apply_scenario("dynatrace_service_failure")
    no_key_report = monitoring_no_key.run_monitoring()
    assert len(no_key_report.created_incidents) == 1
    assert no_key_report.ai_analyses == []


def test_monitoring_auto_analyzes_only_new_incidents_not_deduplicated(
    guardian_env,
) -> None:
    store, scenario_service, incident_service, _, data_dir = guardian_env

    fake_client = FakeGroqClient(
        lambda kwargs: _make_completion(
            json.dumps(_sample_valid_analysis_dict()), model=kwargs["model"]
        )
    )
    ai_service = AIAnalysisService(
        store=store, llm_service=GroqLLMService(client=fake_client)
    )
    monitoring = MonitoringService(
        store=store,
        incident_service=incident_service,
        data_dir=data_dir,
        ai_analysis_service=ai_service,
    )

    scenario_service.apply_scenario("splunk_error_spike")
    first_report = monitoring.run_monitoring()
    assert len(first_report.created_incidents) == 1
    assert len(first_report.ai_analyses) == 1
    assert first_report.ai_analyses[0].status == AIAnalysisStatus.SUCCESS.value
    assert len(fake_client.calls) == 1

    # Second run deduplicates -> must NOT trigger extra LLM calls
    second_report = monitoring.run_monitoring()
    assert len(second_report.created_incidents) == 0
    assert len(second_report.updated_incidents) == 1
    assert second_report.ai_analyses == []
    assert len(fake_client.calls) == 1


def test_sqlite_store_migrates_legacy_phase1_database_safely(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_phase1.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE incidents (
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
            occurrence_count INTEGER NOT NULL DEFAULT 1
        );
        INSERT INTO incidents VALUES (
            'INC-LEGACY-001', 'sqs:legacy-dlq', 'AWS SQS', 'legacy-dlq',
            'Legacy DLQ alert', 'HIGH', 'OPEN',
            '2026-12-09T00:00:00+00:00', '2026-12-09T00:00:00+00:00',
            NULL, NULL, NULL, 1
        );
        """
    )
    conn.commit()
    conn.close()

    store = SQLiteStore(db_path=db_path)
    legacy = store.get_incident_by_id("INC-LEGACY-001")
    assert legacy is not None
    assert legacy.metrics == {}
    assert store.get_latest_ai_analysis("INC-LEGACY-001") is None
