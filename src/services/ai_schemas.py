"""Pydantic schemas for validated structured GenAI incident analysis output."""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RootCauseHypothesis(BaseModel):
    """A single unconfirmed root-cause hypothesis grounded in observed telemetry."""

    model_config = ConfigDict(extra="ignore")

    hypothesis: str = Field(..., min_length=3)
    confidence: Literal["HIGH", "MEDIUM", "LOW"] = "MEDIUM"
    supporting_evidence: List[str] = Field(default_factory=list)

    @field_validator("confidence", mode="before")
    @classmethod
    def _normalize_confidence(cls, value: object) -> str:
        text = str(value or "MEDIUM").strip().upper()
        return text if text in ("HIGH", "MEDIUM", "LOW") else "MEDIUM"


class RelatedIncidentLink(BaseModel):
    """Potential correlation between this incident and another active incident."""

    model_config = ConfigDict(extra="ignore")

    incident_id: str = Field(..., min_length=1)
    source: str = Field(..., min_length=1)
    affected_service: str = Field(..., min_length=1)
    relationship_hypothesis: str = Field(..., min_length=3)
    confidence: Literal["HIGH", "MEDIUM", "LOW"] = "MEDIUM"

    @field_validator("confidence", mode="before")
    @classmethod
    def _normalize_confidence(cls, value: object) -> str:
        text = str(value or "MEDIUM").strip().upper()
        return text if text in ("HIGH", "MEDIUM", "LOW") else "MEDIUM"


class IncidentCorrelationAnalysis(BaseModel):
    """Cross-source correlation assessment without claiming confirmed causation."""

    model_config = ConfigDict(extra="ignore")

    is_potentially_correlated: bool = False
    correlation_summary: str = Field(..., min_length=3)
    related_incidents: List[RelatedIncidentLink] = Field(default_factory=list)
    shared_impact_hypothesis: Optional[str] = None


class IncidentAIAnalysisPayload(BaseModel):
    """Validated structured response returned by Groq for an incident."""

    model_config = ConfigDict(extra="ignore")

    incident_title: str = Field(..., min_length=3)
    executive_summary: str = Field(..., min_length=5)
    observed_facts: List[str] = Field(..., min_length=1)
    technical_explanation: str = Field(..., min_length=5)
    possible_root_causes: List[RootCauseHypothesis] = Field(..., min_length=1)
    recommended_severity: Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]
    severity_rationale: str = Field(..., min_length=3)
    potential_business_impact: str = Field(..., min_length=3)
    affected_services: List[str] = Field(..., min_length=1)
    recommended_troubleshooting_steps: List[str] = Field(..., min_length=1)
    missing_evidence: List[str] = Field(..., min_length=1)
    incident_correlation: IncidentCorrelationAnalysis

    @field_validator("recommended_severity", mode="before")
    @classmethod
    def _normalize_severity(cls, value: object) -> str:
        text = str(value or "").strip().upper()
        if text not in ("CRITICAL", "HIGH", "MEDIUM", "LOW"):
            raise ValueError(
                f"Invalid recommended_severity '{value}'; expected CRITICAL, HIGH, MEDIUM, or LOW."
            )
        return text

    @field_validator(
        "observed_facts",
        "affected_services",
        "recommended_troubleshooting_steps",
        "missing_evidence",
        mode="before",
    )
    @classmethod
    def _strip_string_list(cls, value: object) -> List[str]:
        if not isinstance(value, list):
            raise ValueError("Expected a list of strings.")
        cleaned = [str(item).strip() for item in value if str(item).strip()]
        return cleaned
