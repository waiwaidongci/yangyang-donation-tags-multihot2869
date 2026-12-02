"""Shift-commitment API 数据结构（与现有 schemas 风格一致，严格校验）。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AcceptResult(BaseModel):
    model_config = ConfigDict(extra="allow")

    order_id: str
    status: str
    action: str | None = None
    decision: dict[str, Any] | None = None
    replayed: bool = False
    already_confirmed: bool = False


class IssueRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    order_id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    garment_id: str | None = Field(
        default=None, min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    actor: str = Field(default="duty-officer", min_length=1, max_length=64)


class IssueResult(BaseModel):
    model_config = ConfigDict(extra="allow")

    order_id: str
    status: str
    issuance: dict[str, Any] | None = None
    replayed: bool = False
    already_confirmed: bool = False


class EvaluateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_ids: list[str] | None = Field(default=None, max_length=200)


class ReadbackOrder(BaseModel):
    model_config = ConfigDict(extra="allow")


class ReadbackAll(BaseModel):
    model_config = ConfigDict(extra="allow")
