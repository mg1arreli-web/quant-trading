"""Pydantic request and response models for the local control plane."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str
    strategy_id: str
    dry_run: bool
    order_submission_enabled: bool
    environment: str
    detail: str


class AgentSessionCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    source: Literal["codex", "cli", "human", "system"] = "codex"
    metadata: dict[str, Any] = Field(default_factory=dict)


class AgentEventCreate(BaseModel):
    role: Literal["user", "assistant", "system", "tool"] = "assistant"
    event_type: str = Field(min_length=1, max_length=80)
    summary: str = Field(min_length=1, max_length=500)
    detail: dict[str, Any] = Field(default_factory=dict)
    artifact_paths: list[str] = Field(default_factory=list, max_length=32)


class AgentSessionClose(BaseModel):
    status: Literal["completed", "failed", "cancelled"] = "completed"
