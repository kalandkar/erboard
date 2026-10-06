from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class FailureThreshold(StrEnum):
    """Severity threshold for failing a review policy check."""

    NONE = "none"
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ReviewPolicy(BaseModel):
    """Configuration for review policy evaluation."""

    fail_on: FailureThreshold = FailureThreshold.NONE


class PolicyResult(BaseModel):
    """Deterministic result of evaluating review findings against a policy."""

    model_config = ConfigDict(populate_by_name=True)

    passed: bool
    threshold: FailureThreshold = Field(default=FailureThreshold.NONE)
    fail_on: FailureThreshold = Field(default=FailureThreshold.NONE)
    matching_finding_ids: list[str] = Field(default_factory=list)
    message: str = ""

    @model_validator(mode="before")
    @classmethod
    def _sync_threshold(cls, data: Any) -> Any:
        if isinstance(data, dict):
            thresh = data.get("threshold") or data.get("fail_on") or FailureThreshold.NONE
            if isinstance(thresh, str):
                try:
                    thresh = FailureThreshold(thresh.lower())
                except ValueError:
                    pass
            data["threshold"] = thresh
            data["fail_on"] = thresh
        return data
