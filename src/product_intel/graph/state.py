"""Graph state (spec 08 §2). Product data is not kept here: it is rebuilt from SQLite."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from langgraph.graph import MessagesState
from pydantic import BaseModel


class PairStatus(StrEnum):
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"


class PairResult(BaseModel):
    row_number: int
    product_id_1: str
    product_id_2: str
    status: PairStatus
    pdf_path: str | None = None
    recommended: Literal["product_1", "product_2", "tie"] | None = None
    error_code: str | None = None
    message: str | None = None  # error text or the skip reason
    warnings: list[str] = []


class AgentState(MessagesState):
    pair_results: list[dict]  # PairResult.model_dump(), overwritten by each batch run
