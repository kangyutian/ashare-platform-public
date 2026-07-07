from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


ImpactDirection = Literal["positive", "negative", "mixed", "uncertain"]
VerificationStatus = Literal["pending", "verified", "rejected", "partial"]


class EvidenceRef(BaseModel):
    document_id: int
    title: str
    source_url: str
    published_at: datetime | None
    source_name: str


class ImpactTarget(BaseModel):
    target_type: Literal["sector", "security", "china"]
    target_id: str
    target_name: str
    impact_direction: ImpactDirection
    transmission_channel: str
    time_horizon: str
    ai_impact_score: float = Field(ge=0, le=100)
    confidence_score: float = Field(ge=0, le=100)
    reasoning_summary: str
    verification_status: VerificationStatus = "pending"
    invalidation_conditions: list[str] = []


class ImpactAnalysisPayload(BaseModel):
    event_title: str
    event_summary_zh: str
    china_relevance_score: float = Field(ge=0, le=100)
    importance_score: float = Field(ge=0, le=100)
    expected_horizon: str
    transmission_summary: str
    targets: list[ImpactTarget]
    counter_evidence: list[str] = []
    follow_up_questions: list[str] = []


class StockOutlookPayload(BaseModel):
    direction: Literal["bullish", "bearish", "sideways", "uncertain"]
    confidence_score: float = Field(ge=0, le=100)
    expected_horizon: str
    summary_zh: str
    global_market_basis: list[str] = []
    stock_basis: list[str] = []
    trend_basis: list[str] = []
    risk_conditions: list[str] = []


class ApiEnvelope(BaseModel):
    as_of: datetime
    generated_at: datetime
    quality_status: str
    data: Any
