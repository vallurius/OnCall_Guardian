"""Unit tests for AWS SQS, Splunk, and Dynatrace monitoring rules."""

from __future__ import annotations

import json
from pathlib import Path

from src.models import HealthStatus, MonitoringSettings, Severity
from src.monitors.dynatrace_monitor import DynatraceMonitor
from src.monitors.splunk_monitor import SplunkMonitor
from src.monitors.sqs_monitor import SQSMonitor


def _write_json(path: Path, payload: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


class TestSQSMonitorRules:
    def test_dlq_triggers_alert_with_one_or_more_messages(self, tmp_path: Path) -> None:
        sqs_file = _write_json(
            tmp_path / "mock_sqs.json",
            {
                "queues": [
                    {
                        "queue_name": "orders-dlq",
                        "is_dlq": True,
                        "messages_available": 1,
                        "messages_in_flight": 0,
                        "oldest_message_age_seconds": 60,
                        "region": "us-east-1",
                        "criticality": "high",
                    },
                    {
                        "queue_name": "empty-dlq",
                        "is_dlq": True,
                        "messages_available": 0,
                        "messages_in_flight": 0,
                        "oldest_message_age_seconds": 0,
                        "region": "us-east-1",
                        "criticality": "standard",
                    },
                ]
            },
        )
        monitor = SQSMonitor(sqs_file)
        results = monitor.evaluate(MonitoringSettings())
        by_name = {r.service_name: r for r in results}

        assert by_name["orders-dlq"].is_alert is True
        assert by_name["orders-dlq"].health_status == HealthStatus.RED
        assert by_name["orders-dlq"].severity == Severity.HIGH
        assert by_name["orders-dlq"].incident_key == "sqs:orders-dlq"

        assert by_name["empty-dlq"].is_alert is False
        assert by_name["empty-dlq"].health_status == HealthStatus.GREEN
        assert by_name["empty-dlq"].severity is None

    def test_dlq_respects_configurable_threshold(self, tmp_path: Path) -> None:
        sqs_file = _write_json(
            tmp_path / "mock_sqs.json",
            {
                "queues": [
                    {
                        "queue_name": "retry-dlq",
                        "is_dlq": True,
                        "messages_available": 3,
                        "criticality": "standard",
                    }
                ]
            },
        )
        monitor = SQSMonitor(sqs_file)

        strict_results = monitor.evaluate(MonitoringSettings(sqs_dlq_alert_threshold=1))
        assert strict_results[0].is_alert is True

        relaxed_results = monitor.evaluate(MonitoringSettings(sqs_dlq_alert_threshold=5))
        assert relaxed_results[0].is_alert is False
        assert relaxed_results[0].health_status == HealthStatus.GREEN

    def test_primary_queue_shows_amber_warning_without_incident(self, tmp_path: Path) -> None:
        sqs_file = _write_json(
            tmp_path / "mock_sqs.json",
            {
                "queues": [
                    {
                        "queue_name": "orders-primary-queue",
                        "is_dlq": False,
                        "messages_available": 75,
                    }
                ]
            },
        )
        monitor = SQSMonitor(sqs_file)
        results = monitor.evaluate(MonitoringSettings(sqs_warning_queue_depth=50))

        assert results[0].is_alert is False
        assert results[0].health_status == HealthStatus.AMBER


class TestSplunkMonitorRules:
    def test_detects_green_amber_and_red_spike_across_pages(self, tmp_path: Path) -> None:
        splunk_file = _write_json(
            tmp_path / "mock_splunk.json",
            {
                "pages": [
                    {
                        "page_name": "Shop",
                        "current_error_count": 20,
                        "baseline_error_count": 25,
                    },
                    {
                        "page_name": "Configure",
                        "current_error_count": 30,
                        "baseline_error_count": 18,
                    },
                    {
                        "page_name": "Checkout",
                        "current_error_count": 60,
                        "baseline_error_count": 12,
                        "top_error_code": "HTTP_502",
                    },
                ],
                "historical_trends": [
                    {"timestamp": "10:00", "Shop": 20, "Configure": 18, "Checkout": 12}
                ],
            },
        )
        monitor = SplunkMonitor(splunk_file)
        settings = MonitoringSettings(
            splunk_spike_multiplier=2.0,
            splunk_warning_multiplier=1.5,
            splunk_min_error_delta=10,
            splunk_baselines={"Shop": 25, "Configure": 18, "Checkout": 12},
        )
        results = monitor.evaluate(settings)
        by_key = {r.incident_key: r for r in results}

        assert by_key["splunk:shop"].health_status == HealthStatus.GREEN
        assert by_key["splunk:shop"].is_alert is False

        assert by_key["splunk:configure"].health_status == HealthStatus.AMBER
        assert by_key["splunk:configure"].is_alert is False

        assert by_key["splunk:checkout"].health_status == HealthStatus.RED
        assert by_key["splunk:checkout"].is_alert is True
        assert by_key["splunk:checkout"].severity == Severity.CRITICAL

        trends = monitor.get_historical_trends()
        assert len(trends) == 1
        assert trends[0]["Checkout"] == 12

    def test_configurable_baseline_changes_alert_decision(self, tmp_path: Path) -> None:
        splunk_file = _write_json(
            tmp_path / "mock_splunk.json",
            {
                "pages": [
                    {
                        "page_name": "Shop",
                        "current_error_count": 55,
                        "baseline_error_count": 25,
                    }
                ]
            },
        )
        monitor = SplunkMonitor(splunk_file)

        # With default baseline 25 -> 55 / 25 = 2.2x >= 2.0x -> RED alert
        default_res = monitor.evaluate(MonitoringSettings())
        assert default_res[0].is_alert is True

        # Raising Shop baseline to 40 -> 55 / 40 = 1.38x -> GREEN
        tuned_settings = MonitoringSettings(
            splunk_baselines={"Shop": 40, "Configure": 18, "Checkout": 12}
        )
        tuned_res = monitor.evaluate(tuned_settings)
        assert tuned_res[0].is_alert is False
        assert tuned_res[0].health_status == HealthStatus.GREEN


class TestDynatraceMonitorRules:
    def test_only_red_status_triggers_alert(self, tmp_path: Path) -> None:
        dyna_file = _write_json(
            tmp_path / "mock_dynatrace.json",
            {
                "services": [
                    {
                        "service_name": "shop-catalog-service",
                        "status": "GREEN",
                        "availability_pct": 99.98,
                        "error_rate_pct": 0.2,
                        "p95_latency_ms": 140,
                        "tier": "tier-1",
                    },
                    {
                        "service_name": "checkout-api",
                        "status": "AMBER",
                        "availability_pct": 99.10,
                        "error_rate_pct": 3.0,
                        "p95_latency_ms": 790,
                        "tier": "tier-1",
                    },
                    {
                        "service_name": "payment-gateway-service",
                        "status": "RED",
                        "availability_pct": 91.50,
                        "error_rate_pct": 14.5,
                        "p95_latency_ms": 2900,
                        "tier": "tier-1",
                        "status_reason": "Upstream processor timeouts",
                    },
                ]
            },
        )
        monitor = DynatraceMonitor(dyna_file)
        results = monitor.evaluate(MonitoringSettings())
        by_name = {r.service_name: r for r in results}

        assert by_name["shop-catalog-service"].health_status == HealthStatus.GREEN
        assert by_name["shop-catalog-service"].is_alert is False

        assert by_name["checkout-api"].health_status == HealthStatus.AMBER
        assert by_name["checkout-api"].is_alert is False

        assert by_name["payment-gateway-service"].health_status == HealthStatus.RED
        assert by_name["payment-gateway-service"].is_alert is True
        assert by_name["payment-gateway-service"].severity == Severity.CRITICAL
        assert by_name["payment-gateway-service"].incident_key == "dynatrace:payment-gateway-service"
