"""Abstract base interface for all monitoring providers."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Dict, List

from src.models import MonitoringCheckResult, MonitoringSettings, MonitoringSource


class BaseMonitor(ABC):
    """Base class for reusable monitoring services."""

    source: MonitoringSource

    def __init__(self, data_path: Path) -> None:
        self.data_path = Path(data_path)

    def load_payload(self) -> Dict[str, Any]:
        """Read and parse the JSON payload for this monitor."""
        if not self.data_path.exists():
            raise FileNotFoundError(
                f"Mock data file not found for {self.source.value}: {self.data_path}"
            )
        with self.data_path.open("r", encoding="utf-8") as handle:
            return json.load(handle)

    @abstractmethod
    def evaluate(self, settings: MonitoringSettings) -> List[MonitoringCheckResult]:
        """Evaluate current telemetry and return check results."""
