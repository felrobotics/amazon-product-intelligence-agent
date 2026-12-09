"""Inputs and outputs of the PDF generator (spec 06 §2–§3)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from product_intel.tools.product_comparison import ProductComparison

Bullet = Annotated[str, Field(min_length=1, max_length=120)]


class ComparisonNarrative(BaseModel):
    """Written by the LLM from the comparison data (spec 08 §4), or by fallback_narrative."""

    summary: str = Field(
        min_length=1,
        max_length=1200,
        description="2-4 sentences on the main differences between the two products.",
    )
    advantages_1: list[Bullet] = Field(
        max_length=5, description="Up to 5 short bullets (<= 120 chars) on product 1's strengths."
    )
    advantages_2: list[Bullet] = Field(
        max_length=5, description="Up to 5 short bullets (<= 120 chars) on product 2's strengths."
    )
    recommendation: str = Field(
        min_length=1,
        max_length=600,
        description="Final verdict, and which kind of buyer each product suits.",
    )
    recommended: Literal["product_1", "product_2", "tie"] = Field(
        description="The product you recommend overall, or 'tie'."
    )


class ReportRequest(BaseModel):
    comparison: ProductComparison
    narrative: ComparisonNarrative
    generated_at: datetime
    output_dir: Path


class ReportResult(BaseModel):
    pdf_path: Path
    product_id_1: str
    product_id_2: str
    images_included: tuple[bool, bool]
    warnings: list[str] = []
