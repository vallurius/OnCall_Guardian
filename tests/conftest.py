"""Shared pytest fixtures for AI On-Call Guardian tests."""

from __future__ import annotations

from pathlib import Path
from typing import Tuple

import pytest

from src.database.sqlite_store import SQLiteStore
from src.services.incident_service import IncidentService
from src.services.monitoring_service import MonitoringService
from src.services.scenario_service import ScenarioService


@pytest.fixture
def guardian_env(
    tmp_path: Path,
) -> Tuple[SQLiteStore, ScenarioService, IncidentService, MonitoringService, Path]:
    """Create an isolated SQLite store, data directory, and service instances."""
    data_dir = tmp_path / "data"
    db_path = data_dir / "test_guardian.db"
    store = SQLiteStore(db_path=db_path)
    scenario_service = ScenarioService(store=store, data_dir=data_dir)
    scenario_service.ensure_mock_files_exist()
    incident_service = IncidentService(store=store)
    monitoring_service = MonitoringService(
        store=store,
        incident_service=incident_service,
        data_dir=data_dir,
    )
    return store, scenario_service, incident_service, monitoring_service, data_dir
