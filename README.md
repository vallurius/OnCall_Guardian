# AI On-Call Guardian (Phase 1 + Phase 2)

**AI On-Call Guardian** is a modular Python + Streamlit operations monitoring, incident management, and GenAI triage platform.

- **Phase 1**: Automated anomaly monitoring across **AWS SQS Dead Letter Queues**, **Splunk application error logs**, and **Dynatrace service health** using simulated JSON telemetry and SQLite persistence.
- **Phase 2**: **Groq-powered GenAI incident analysis & cross-source correlation** with Pydantic-validated structured JSON outputs, SQLite caching/persistence, latency & token tracking, and graceful degradation when the Groq API is unavailable.

---

## Features

### Phase 1 — Monitoring & Incident Management
- **AWS SQS (`data/mock_sqs.json`)**: Detects Dead Letter Queue (DLQ) messages (`>= 1` by default, configurable) and surfaces `AMBER` backlog indicators on primary queues.
- **Splunk (`data/mock_splunk.json`)**: Compares live error counts for **Shop**, **Configure**, and **Checkout** pages against configurable per-page baselines and spike multipliers, plus tracks historical error trends.
- **Dynatrace (`data/mock_dynatrace.json`)**: Alerts whenever a monitored service reports `RED` status while displaying `GREEN`, `AMBER`, and `RED` telemetry indicators.
- **Incident Lifecycle (SQLite)**: Unique IDs (`INC-YYYYMMDD-XXXXXX`), stable-key deduplication, `OPEN` / `ACKNOWLEDGED` / `RESOLVED` transitions, automatic recovery detection, and chronological audit timelines.

### Phase 2 — GenAI Incident Analysis & Correlation (Groq)
- **Grounded Structured Analysis**: Sends monitoring source, affected service, current metrics, baselines/thresholds, error descriptions, related active incidents, and timestamps to Groq (`response_format={"type": "json_object"}`) and validates the response with Pydantic (`IncidentAIAnalysisPayload`).
- **Fact vs. Hypothesis Separation**: Explicitly separates **Observed Facts (Verified Telemetry)** from **Possible Root Causes (AI Hypotheses — Unconfirmed)** and lists **Missing Evidence Required to Confirm Root Cause**.
- **Cross-Source Incident Correlation**: Evaluates whether concurrent alerts across SQS, Splunk, and Dynatrace may belong to a shared underlying incident without asserting confirmed causation, and strips any hallucinated incident IDs.
- **Persistence, Caching & Resilience**:
  - Persists structured AI analyses, model name, latency (`ms`), and token usage in SQLite (`incident_ai_analyses`).
  - Uses a context fingerprint to avoid unnecessary repeated LLM calls for unchanged incidents while supporting manual **Analyze Incident** and **Regenerate Analysis** actions.
  - Handles missing API keys, rate limits, timeouts, API failures, and invalid JSON gracefully so core monitoring never stops.

---

## Project Structure

```text
On_call_Guardian/
├── app.py                              # Streamlit entrypoint & navigation
├── requirements.txt                    # Python dependencies (incl. groq, pydantic, python-dotenv)
├── .env.example                        # Environment template for Groq configuration (no secrets)
├── README.md                           # Project documentation
├── .streamlit/
│   └── config.toml                     # Dark ops dashboard theme configuration
├── data/
│   ├── mock_sqs.json                   # Simulated AWS SQS queue telemetry
│   ├── mock_splunk.json                # Simulated Splunk error counts & trends
│   ├── mock_dynatrace.json             # Simulated Dynatrace service health
│   └── guardian.db                     # SQLite database (auto-initialized & auto-migrated)
├── src/
│   ├── config.py                       # Paths, default thresholds, Groq env helpers
│   ├── models.py                       # Domain models, enums, dataclasses
│   ├── database/
│   │   └── sqlite_store.py             # SQLite persistence (incidents, AI analyses, events, runs, settings)
│   ├── monitors/
│   │   ├── base.py                     # Abstract BaseMonitor interface
│   │   ├── sqs_monitor.py              # AWS SQS DLQ monitor
│   │   ├── splunk_monitor.py           # Splunk error spike monitor
│   │   └── dynatrace_monitor.py        # Dynatrace service health monitor
│   ├── services/
│   │   ├── ai_schemas.py               # Pydantic schemas for structured JSON LLM output
│   │   ├── llm_service.py              # Reusable Groq SDK wrapper with validation & error handling
│   │   ├── ai_analysis_service.py      # Incident context builder, correlation, caching & persistence
│   │   ├── incident_service.py         # Deduplication, triage, auto-recovery
│   │   ├── monitoring_service.py       # Monitoring orchestration & new-incident AI hook
│   │   └── scenario_service.py         # 6 demo scenarios & reset workflow
│   └── ui/
│       ├── styles.py                   # Custom CSS & badge/panel helpers
│       ├── dashboard_page.py           # Dashboard page
│       ├── live_monitoring_page.py     # Live Monitoring page
│       ├── incidents_page.py           # Incident Management & AI Analysis UI
│       └── settings_page.py            # Thresholds, Groq model settings, scenarios & reset
└── tests/
    ├── conftest.py                     # Isolated SQLite & mock data fixtures
    ├── test_monitoring_rules.py        # SQS, Splunk, Dynatrace rule tests
    ├── test_incident_management.py     # Deduplication, triage, history tests
    ├── test_recovery_detection.py      # Auto-recovery & reset workflow tests
    └── test_ai_analysis.py             # Mocked Groq LLM, correlation, caching & resilience tests
```

---

## Installation Instructions

1. **Navigate to the project directory**:
   ```bash
   cd On_call_Guardian
   ```

2. **Create and activate a Python virtual environment**:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```

3. **Upgrade `pip` and install dependencies**:
   ```bash
   python -m pip install --upgrade pip
   pip install -r requirements.txt
   ```

---

## Groq Configuration (Phase 2)

1. **Create a `.env` file from the provided template**:
   ```bash
   cp .env.example .env
   ```

2. **Set your Groq API key and optional defaults in `.env`**:
   ```env
   GROQ_API_KEY=gsk_your_actual_groq_api_key
   GROQ_MODEL=llama-3.3-70b-versatile
   GROQ_TIMEOUT_SECONDS=30
   GROQ_AUTO_ANALYZE_NEW_INCIDENTS=true
   ```
   - `GROQ_API_KEY` is read strictly from environment variables (never saved in SQLite and `.env` is gitignored).
   - You can also switch the active Groq model (e.g., `llama-3.3-70b-versatile`, `llama-3.1-8b-instant`, `mixtral-8x7b-32768`, `gemma2-9b-it`, or a custom model ID) and toggle automatic analysis of new incidents from the **Settings** page.
   - If `GROQ_API_KEY` is not set or the Groq API is unreachable, **all monitoring and incident management features continue working normally**.

---

## Execution Commands

### Run the Streamlit Application
```bash
source .venv/bin/activate
streamlit run app.py
```
Open `http://localhost:8501` in your browser.

### Run Unit Tests
```bash
source .venv/bin/activate
pytest -v
```

---

## Sample Demo Scenarios

Switch scenarios anytime from the **Settings** page (`Apply Scenario` or `Apply Scenario & Run Monitoring`):

| Scenario | Simulated Condition | Expected Guardian Behavior |
|---|---|---|
| **All systems healthy** | 0 DLQ messages, normal Splunk error counts, all Dynatrace services `GREEN`. | Overall health is `HEALTHY`; no new alerts created. |
| **SQS DLQ failure** | `checkout-orders-dlq` (14 msgs) and `payment-retry-dlq` (3 msgs) accumulate messages; `checkout-orders-queue` shows `AMBER` backlog. | Opens 2 AWS SQS incidents (`CRITICAL` and `HIGH`); repeated runs deduplicate without extra LLM calls. |
| **Splunk error spike** | `Checkout` surges to 78 errors vs baseline 12 (`6.5x`, `RED`); `Shop` rises to 42 vs 25 (`AMBER`); `Configure` remains `GREEN`. | Opens 1 `CRITICAL` Splunk incident for Checkout Page; AI analysis evaluates spike against baseline. |
| **Dynatrace service failure** | `payment-gateway-service` turns `RED` (91.4% avail, 14.8% errors); `checkout-api` turns `AMBER`. | Opens 1 `CRITICAL` Dynatrace incident for `payment-gateway-service`. |
| **Multiple simultaneous failures** | Cascading failures across SQS DLQs, Splunk (`Checkout` & `Configure`), and Dynatrace (`payment-gateway-service` & `configurator-engine`). | Opens 6 incidents across all three sources; Groq AI correlates potentially related SQS/Splunk/Dynatrace alerts without asserting confirmed causation. |
| **System recovery** | All failing SQS DLQs drain to 0, Splunk error counts return to baseline, and Dynatrace services return to `GREEN`. | Next monitoring run automatically transitions active (`OPEN` & `ACKNOWLEDGED`) incidents to `RESOLVED` while preserving full history and AI analyses. |
