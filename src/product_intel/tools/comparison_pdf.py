"""`generate_comparison_pdf` (spec 06 §5): PDF for a direct (non-spreadsheet) comparison."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, model_validator

from product_intel.config import get_settings
from product_intel.models import CurrencyCode, ProductId
from product_intel.reporting.latex import generate_comparison_report
from product_intel.reporting.models import ComparisonNarrative, ReportRequest
from product_intel.tools.base import build_tool
from product_intel.tools.product_comparison import CompareInput, compare_products


class GeneratePdfInput(BaseModel):
    product_id_1: ProductId = Field(description="First product ASIN (shown as Product 1).")
    product_id_2: ProductId = Field(description="Second product ASIN (shown as Product 2).")
    currency: CurrencyCode | None = Field(
        None, description="Optional ISO 4217 currency for converted prices, e.g. 'COP'."
    )
    narrative: ComparisonNarrative = Field(
        description="The summary, advantages and recommendation you wrote from the "
        "compare_products result for these two products."
    )

    @model_validator(mode="after")
    def _different(self) -> GeneratePdfInput:
        if self.product_id_1 == self.product_id_2:
            raise ValueError("product_id_1 and product_id_2 must be different products")
        return self


class GeneratePdfResult(BaseModel):
    pdf_path: str
    warnings: list[str] = []


def make_report(
    product_id_1: str,
    product_id_2: str,
    narrative: ComparisonNarrative | None = None,
    currency: str | None = None,
) -> tuple[GeneratePdfResult, ComparisonNarrative]:
    """Fresh comparison -> PDF. Without a narrative, the rule-based one is used."""
    from product_intel.reporting.narrative import FALLBACK_WARNING, fallback_narrative

    comparison = compare_products(
        CompareInput(product_id_1=product_id_1, product_id_2=product_id_2, currency=currency)
    )
    warnings: list[str] = []
    if narrative is None:
        narrative = fallback_narrative(comparison)
        warnings.append(FALLBACK_WARNING)
    settings = get_settings()
    result = generate_comparison_report(
        ReportRequest(
            comparison=comparison,
            narrative=narrative,
            generated_at=datetime.now().astimezone(),
            output_dir=settings.resolve(settings.reports_dir),
        )
    )
    return (
        GeneratePdfResult(pdf_path=str(result.pdf_path), warnings=warnings + result.warnings),
        narrative,
    )


def generate_comparison_pdf(params: GeneratePdfInput) -> GeneratePdfResult:
    result, _ = make_report(
        params.product_id_1, params.product_id_2, params.narrative, params.currency
    )
    return result


generate_comparison_pdf_tool = build_tool(
    "generate_comparison_pdf",
    "Creates a PDF report comparing two catalog products. First call compare_products, then "
    "write the narrative (summary, advantages, recommendation) from its data only, and pass it "
    "here. Returns the PDF path. Not for the spreadsheet workflow, which makes PDFs itself.",
    GeneratePdfInput,
    generate_comparison_pdf,
)
