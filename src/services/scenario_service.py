"""Demo scenario generator and mock JSON data management."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List

from src.config import (
    DATA_DIR,
    DEFAULT_SCENARIO,
    MOCK_DYNATRACE_FILENAME,
    MOCK_SPLUNK_FILENAME,
    MOCK_SQS_FILENAME,
)
from src.database.sqlite_store import SQLiteStore
from src.models import MonitoringSettings, utc_now_iso


@dataclass(frozen=True)
class ScenarioDefinition:
    """Metadata describing an interactive demo scenario."""

    key: str
    label: str
    description: str


SCENARIOS: List[ScenarioDefinition] = [
    ScenarioDefinition(
        key="all_healthy",
        label="All systems healthy",
        description="All SQS DLQs empty, Splunk error counts within baseline, and all Dynatrace services GREEN.",
    ),
    ScenarioDefinition(
        key="sqs_dlq_failure",
        label="SQS DLQ failure",
        description="Messages accumulate in checkout and payment Dead Letter Queues with elevated primary queue depth.",
    ),
    ScenarioDefinition(
        key="splunk_error_spike",
        label="Splunk error spike",
        description="Significant error surge on Checkout page (with amber elevation on Shop) exceeding baseline thresholds.",
    ),
    ScenarioDefinition(
        key="dynatrace_service_failure",
        label="Dynatrace service failure",
        description="Payment Gateway service enters RED state with high error rate and latency; Checkout API turns AMBER.",
    ),
    ScenarioDefinition(
        key="multiple_failures",
        label="Multiple simultaneous failures",
        description="Cascading incident across SQS DLQs, Splunk Checkout/Configure error spikes, and RED Dynatrace services.",
    ),
    ScenarioDefinition(
        key="system_recovery",
        label="System recovery",
        description="All failing telemetry returns to healthy baselines so the next monitoring run auto-resolves active incidents.",
    ),
]

SCENARIO_MAP: Dict[str, ScenarioDefinition] = {s.key: s for s in SCENARIOS}


def _build_historical_trends(mode: str) -> List[Dict[str, Any]]:
    """Generate realistic 12-interval error count trends for Shop, Configure, Checkout."""
    timestamps = [
        "09:00",
        "09:15",
        "09:30",
        "09:45",
        "10:00",
        "10:15",
        "10:30",
        "10:45",
        "11:00",
        "11:15",
        "11:30",
        "11:45",
    ]

    if mode == "splunk_error_spike":
        shop = [22, 24, 21, 23, 25, 24, 26, 29, 34, 38, 41, 42]
        configure = [16, 17, 15, 18, 16, 17, 18, 16, 17, 18, 17, 17]
        checkout = [10, 11, 12, 11, 13, 14, 18, 28, 46, 62, 74, 78]
    elif mode == "multiple_failures":
        shop = [23, 24, 22, 25, 26, 28, 30, 34, 38, 40, 43, 44]
        configure = [17, 16, 18, 17, 19, 21, 25, 30, 35, 39, 42, 45]
        checkout = [11, 12, 10, 13, 15, 24, 39, 55, 71, 82, 89, 94]
    elif mode == "system_recovery":
        shop = [24, 25, 28, 36, 42, 40, 35, 30, 26, 24, 22, 21]
        configure = [17, 18, 24, 41, 56, 52, 39, 28, 21, 18, 16, 15]
        checkout = [12, 14, 26, 58, 88, 79, 51, 32, 19, 14, 11, 10]
    else:
        shop = [21, 23, 22, 24, 25, 23, 22, 24, 23, 22, 21, 22]
        configure = [15, 16, 17, 15, 16, 18, 16, 15, 17, 16, 15, 15]
        checkout = [9, 10, 11, 10, 12, 11, 10, 9, 11, 10, 11, 10]

    return [
        {
            "timestamp": ts,
            "Shop": shop[idx],
            "Configure": configure[idx],
            "Checkout": checkout[idx],
        }
        for idx, ts in enumerate(timestamps)
    ]


def _build_scenario_payloads(scenario_key: str) -> Dict[str, Dict[str, Any]]:
    """Build simulated JSON payloads for SQS, Splunk, and Dynatrace."""
    generated_at = utc_now_iso()

    # Default healthy payloads
    sqs_queues: List[Dict[str, Any]] = [
        {
            "queue_name": "checkout-orders-dlq",
            "is_dlq": True,
            "source_queue": "checkout-orders-queue",
            "region": "us-east-1",
            "criticality": "critical",
            "messages_available": 0,
            "messages_in_flight": 0,
            "oldest_message_age_seconds": 0,
        },
        {
            "queue_name": "payment-retry-dlq",
            "is_dlq": True,
            "source_queue": "payment-processing-queue",
            "region": "us-east-1",
            "criticality": "high",
            "messages_available": 0,
            "messages_in_flight": 0,
            "oldest_message_age_seconds": 0,
        },
        {
            "queue_name": "inventory-sync-dlq",
            "is_dlq": True,
            "source_queue": "inventory-updates-queue",
            "region": "us-east-1",
            "criticality": "standard",
            "messages_available": 0,
            "messages_in_flight": 0,
            "oldest_message_age_seconds": 0,
        },
        {
            "queue_name": "checkout-orders-queue",
            "is_dlq": False,
            "source_queue": None,
            "region": "us-east-1",
            "criticality": "critical",
            "messages_available": 14,
            "messages_in_flight": 6,
            "oldest_message_age_seconds": 12,
        },
        {
            "queue_name": "inventory-updates-queue",
            "is_dlq": False,
            "source_queue": None,
            "region": "us-east-1",
            "criticality": "standard",
            "messages_available": 9,
            "messages_in_flight": 3,
            "oldest_message_age_seconds": 8,
        },
    ]

    splunk_pages: List[Dict[str, Any]] = [
        {
            "page_name": "Shop",
            "current_error_count": 22,
            "baseline_error_count": 25,
            "requests_per_min": 4200,
            "top_error_code": "HTTP_404_ITEM_NOT_FOUND",
            "sample_error_message": "Routine catalog lookup misses within expected range.",
        },
        {
            "page_name": "Configure",
            "current_error_count": 15,
            "baseline_error_count": 18,
            "requests_per_min": 2150,
            "top_error_code": "HTTP_400_INVALID_OPTION",
            "sample_error_message": "Minor client validation errors within normal baseline.",
        },
        {
            "page_name": "Checkout",
            "current_error_count": 10,
            "baseline_error_count": 12,
            "requests_per_min": 1840,
            "top_error_code": "HTTP_422_CARD_DECLINED",
            "sample_error_message": "Normal payment validation responses.",
        },
    ]

    dynatrace_services: List[Dict[str, Any]] = [
        {
            "service_name": "shop-catalog-service",
            "status": "GREEN",
            "tier": "tier-1",
            "host_group": "prod-us-east-web",
            "availability_pct": 99.98,
            "error_rate_pct": 0.18,
            "p95_latency_ms": 142,
            "throughput_rpm": 4300,
            "status_reason": "All SLIs within target thresholds.",
        },
        {
            "service_name": "configurator-engine",
            "status": "GREEN",
            "tier": "tier-2",
            "host_group": "prod-us-east-app",
            "availability_pct": 99.95,
            "error_rate_pct": 0.32,
            "p95_latency_ms": 215,
            "throughput_rpm": 2180,
            "status_reason": "Operating normally.",
        },
        {
            "service_name": "checkout-api",
            "status": "GREEN",
            "tier": "tier-1",
            "host_group": "prod-us-east-core",
            "availability_pct": 99.97,
            "error_rate_pct": 0.25,
            "p95_latency_ms": 188,
            "throughput_rpm": 1920,
            "status_reason": "Healthy response times and low error rate.",
        },
        {
            "service_name": "payment-gateway-service",
            "status": "GREEN",
            "tier": "tier-1",
            "host_group": "prod-us-east-payments",
            "availability_pct": 99.99,
            "error_rate_pct": 0.12,
            "p95_latency_ms": 240,
            "throughput_rpm": 1650,
            "status_reason": "Upstream processor latency nominal.",
        },
        {
            "service_name": "order-fulfillment-worker",
            "status": "GREEN",
            "tier": "tier-2",
            "host_group": "prod-us-east-workers",
            "availability_pct": 99.96,
            "error_rate_pct": 0.20,
            "p95_latency_ms": 310,
            "throughput_rpm": 1120,
            "status_reason": "Queue consumer lag within SLA.",
        },
    ]

    if scenario_key == "sqs_dlq_failure":
        sqs_queues[0]["messages_available"] = 14
        sqs_queues[0]["oldest_message_age_seconds"] = 740
        sqs_queues[1]["messages_available"] = 3
        sqs_queues[1]["oldest_message_age_seconds"] = 310
        sqs_queues[3]["messages_available"] = 68
        sqs_queues[3]["messages_in_flight"] = 24
        sqs_queues[3]["oldest_message_age_seconds"] = 145
    elif scenario_key == "splunk_error_spike":
        splunk_pages[0]["current_error_count"] = 42
        splunk_pages[0]["top_error_code"] = "HTTP_503_CACHE_MISS_TIMEOUT"
        splunk_pages[0]["sample_error_message"] = (
            "Elevated catalog cache timeouts observed on Shop page."
        )
        splunk_pages[1]["current_error_count"] = 17
        splunk_pages[2]["current_error_count"] = 78
        splunk_pages[2]["top_error_code"] = "HTTP_502_PAYMENT_GATEWAY_TIMEOUT"
        splunk_pages[2]["sample_error_message"] = (
            "Surge of 502 Bad Gateway responses during Checkout submission."
        )
    elif scenario_key == "dynatrace_service_failure":
        dynatrace_services[2]["status"] = "AMBER"
        dynatrace_services[2]["availability_pct"] = 99.10
        dynatrace_services[2]["error_rate_pct"] = 3.10
        dynatrace_services[2]["p95_latency_ms"] = 820
        dynatrace_services[2]["status_reason"] = (
            "Elevated latency due to downstream payment-gateway-service retries."
        )
        dynatrace_services[3]["status"] = "RED"
        dynatrace_services[3]["availability_pct"] = 91.40
        dynatrace_services[3]["error_rate_pct"] = 14.80
        dynatrace_services[3]["p95_latency_ms"] = 2850
        dynatrace_services[3]["status_reason"] = (
            "Connection pool exhaustion and upstream TLS handshake failures."
        )
    elif scenario_key == "multiple_failures":
        sqs_queues[0]["messages_available"] = 27
        sqs_queues[0]["oldest_message_age_seconds"] = 1120
        sqs_queues[2]["messages_available"] = 4
        sqs_queues[2]["oldest_message_age_seconds"] = 420
        sqs_queues[3]["messages_available"] = 82
        sqs_queues[3]["messages_in_flight"] = 31

        splunk_pages[0]["current_error_count"] = 44
        splunk_pages[0]["top_error_code"] = "HTTP_503_UPSTREAM_SLOW"
        splunk_pages[0]["sample_error_message"] = (
            "Shop page experiencing intermittent catalog latency warnings."
        )
        splunk_pages[1]["current_error_count"] = 45
        splunk_pages[1]["top_error_code"] = "HTTP_500_PRICING_RULE_ERROR"
        splunk_pages[1]["sample_error_message"] = (
            "Configure page throwing unhandled NullPointerException in rule engine."
        )
        splunk_pages[2]["current_error_count"] = 94
        splunk_pages[2]["top_error_code"] = "HTTP_502_CHECKOUT_FAILURE"
        splunk_pages[2]["sample_error_message"] = (
            "Checkout transactions failing due to downstream payment outage."
        )

        dynatrace_services[1]["status"] = "RED"
        dynatrace_services[1]["availability_pct"] = 95.20
        dynatrace_services[1]["error_rate_pct"] = 8.40
        dynatrace_services[1]["p95_latency_ms"] = 1940
        dynatrace_services[1]["status_reason"] = (
            "High JVM GC pause rate and thread pool saturation."
        )
        dynatrace_services[2]["status"] = "AMBER"
        dynatrace_services[2]["availability_pct"] = 98.75
        dynatrace_services[2]["error_rate_pct"] = 3.80
        dynatrace_services[2]["p95_latency_ms"] = 960
        dynatrace_services[2]["status_reason"] = (
            "Circuit breaker partially open on downstream dependencies."
        )
        dynatrace_services[3]["status"] = "RED"
        dynatrace_services[3]["availability_pct"] = 89.60
        dynatrace_services[3]["error_rate_pct"] = 18.20
        dynatrace_services[3]["p95_latency_ms"] = 3420
        dynatrace_services[3]["status_reason"] = (
            "Critical database failover and payment processor timeouts."
        )
    elif scenario_key == "system_recovery":
        splunk_pages[0]["current_error_count"] = 21
        splunk_pages[1]["current_error_count"] = 15
        splunk_pages[2]["current_error_count"] = 10
        dynatrace_services[3]["status_reason"] = (
            "Recovered: failover completed and error rate returned to normal."
        )

    return {
        MOCK_SQS_FILENAME: {
            "scenario": scenario_key,
            "generated_at": generated_at,
            "queues": sqs_queues,
        },
        MOCK_SPLUNK_FILENAME: {
            "scenario": scenario_key,
            "generated_at": generated_at,
            "window_minutes": 15,
            "pages": splunk_pages,
            "historical_trends": _build_historical_trends(scenario_key),
        },
        MOCK_DYNATRACE_FILENAME: {
            "scenario": scenario_key,
            "generated_at": generated_at,
            "environment": "production",
            "services": dynatrace_services,
        },
    }


class ScenarioService:
    """Applies demo scenarios to mock JSON files and manages demo data resets."""

    def __init__(self, store: SQLiteStore, data_dir: Path = DATA_DIR) -> None:
        self.store = store
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)

    def ensure_mock_files_exist(self) -> None:
        """Create default healthy mock JSON files if any are missing."""
        required_files = [
            self.data_dir / MOCK_SQS_FILENAME,
            self.data_dir / MOCK_SPLUNK_FILENAME,
            self.data_dir / MOCK_DYNATRACE_FILENAME,
        ]
        if any(not path.exists() for path in required_files):
            settings = self.store.load_settings()
            scenario_key = (
                settings.active_scenario
                if settings.active_scenario in SCENARIO_MAP
                else DEFAULT_SCENARIO
            )
            self._write_scenario_files(scenario_key)

    def _write_scenario_files(self, scenario_key: str) -> None:
        payloads = _build_scenario_payloads(scenario_key)
        for filename, payload in payloads.items():
            file_path = self.data_dir / filename
            with file_path.open("w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2)

    def apply_scenario(self, scenario_key: str) -> ScenarioDefinition:
        """Write mock data files for the selected scenario and save state."""
        if scenario_key not in SCENARIO_MAP:
            raise ValueError(f"Unknown scenario '{scenario_key}'.")

        self._write_scenario_files(scenario_key)
        settings = self.store.load_settings()
        settings.active_scenario = scenario_key
        self.store.save_settings(settings)
        return SCENARIO_MAP[scenario_key]

    def reset_demo_data(self) -> MonitoringSettings:
        """Clear SQLite incident/run history, restore default settings and healthy mock JSONs."""
        defaults = self.store.reset_all_data()
        self._write_scenario_files(DEFAULT_SCENARIO)
        return defaults
