# Spec 06 — LaTeX PDF Product Comparison Report

Draft refs: §4.9. Roadmap: Phase 4.

## 1. Scope

The generator turns **one `ProductComparison` (spec 05) plus one `ComparisonNarrative`** into
**one PDF**. It is not a general report engine. It never queries the database and never calls
the LLM.

## 2. Inputs

```python
class ComparisonNarrative(BaseModel):  # written by the LLM (spec 08 §4)
    summary: str = Field(max_length=1200)  # 2–4 sentences on the main differences
    advantages_1: list[str] = Field(max_length=5)  # short bullets, each ≤ 120 chars
    advantages_2: list[str] = Field(max_length=5)
    recommendation: str = Field(max_length=600)  # final verdict and who each product suits
    recommended: Literal["product_1", "product_2", "tie"]


class ReportRequest(BaseModel):
    comparison: ProductComparison
    narrative: ComparisonNarrative
    generated_at: datetime
    output_dir: Path  # default settings.reports_dir
```

## 3. Service API (`reporting/latex.py`)

```python
def render_comparison_tex(req: ReportRequest, image_paths: dict[str, Path | None]) -> str
def compile_pdf(tex: str, *, output_path: Path, engine: str, timeout_s: int) -> Path
def generate_comparison_report(req: ReportRequest) -> ReportResult

class ReportResult(BaseModel):
    pdf_path: Path
    product_id_1: str
    product_id_2: str
    images_included: tuple[bool, bool]
    warnings: list[str]
```

### 3.1 Rendering

- Template: `reports/templates/product_comparison.tex.j2`, rendered with Jinja2. Use LaTeX-safe delimiters so the template stays valid-looking LaTeX:
  `block_start_string='((*'`, `block_end_string='*))'`, `variable_start_string='((('`, `variable_end_string=')))'`, `comment_start_string='((='`, `comment_end_string='=))'`, `autoescape=False`, `undefined=StrictUndefined`.
- **Every** dynamic string goes through the `latex_escape` filter. It escapes `\ & % $ # _ { } ~ ^` and replaces characters pdflatex cannot set (emoji, other symbols outside Latin-1, control characters) with nothing or `?`. Titles are untrusted text, so this is what prevents LaTeX injection and compile failures. Unit-test it.
- The template receives already formatted display strings (`display_1`/`display_2`), not raw numbers. The formatting happens in Python.

### 3.2 Images (`reporting/images.py`)

- Download `image_url` with `httpx` (timeout 10 s, max 5 MB, content type `image/jpeg` or `image/png`) into a cache at `reports/generated/.cache/images/{product_id}.{ext}`, and reuse the cached file if it exists.
- Any failure → `None` plus a warning. The template then shows a grey "No image available" box of the same size. A missing image never fails the report.
- Formats other than JPEG/PNG (e.g. WEBP) count as "no image"; no conversion in the MVP.

### 3.3 Compiling

- Write `report.tex` into a `tempfile.TemporaryDirectory()`, copy the images next to it, and run:
  `latexmk -pdf -pdflatex=<engine> -interaction=nonstopmode -halt-on-error -file-line-error report.tex`
  (`-lualatex` instead of `-pdf` when the engine is lualatex). Use `cwd=tmpdir` and `timeout=settings.latex_timeout_s`.
- On a non-zero exit or a timeout → `ToolError(LATEX_ERROR)`. The message holds the first `!`-error line from `report.log` plus 5 lines of context.
- Move the PDF to `output_dir / f"comparison_{id1}_{id2}.pdf"` (IDs in input order). An existing file is overwritten.
- `latexmk` or the engine is missing → `CONFIG_MISSING` with an install hint.

## 4. Layout (A4 portrait, 2 pages max)

Follows draft §4.9. Packages: `geometry` (margins 1.8 cm), `fontenc`(T1), `lmodern`, `graphicx`,
`booktabs`, `tabularx`, `xcolor`, `colortbl`, `fancyhdr`, `hyperref`, `enumitem`, `lastpage`.

| # | Section | Content |
| - | ------- | ------- |
| 1 | Header band | "PRODUCT COMPARISON" / "Amazon Product Intelligence". Generation date (`YYYY-MM-DD HH:MM`). |
| 2 | Side-by-side cards | Two `minipage`s of 0.48\textwidth: image (max height 4.5 cm, `keepaspectratio`), title (cut to 120 chars), brand (marked "inferred"), category, price (and the converted price if there is one), rating with stars text and review count, best-seller badge, a hyperlinked "View on Amazon". |
| 3 | Comparison table | `tabularx` with the columns Attribute / Product A / Product B / Difference. The winning cell is shaded light green. Built from `comparison.attributes`. |
| 4 | Price comparison | Price, list price and discount for each product. The converted prices, the rate and its date if present. |
| 5 | Rating & reviews | Rating, review count, Bayesian rating, value score (0–100), plus one line explaining the score weights. |
| 6 | AI summary | `narrative.summary`, then two columns of advantage bullets. |
| 7 | Recommendation | A framed box: `narrative.recommendation`, with the recommended product's name in bold. |
| 8 | Footer | "Data: Amazon Products Dataset 2023 (catalog snapshot). Prices may have changed." Page X of Y. |

Colours: one accent colour (`\definecolor{accent}{HTML}{232F3E}`) and one highlight (`{E8F5E9}`).
Do not use Amazon logos or trademarks beyond the plain-text name.

## 5. LangChain tool `generate_comparison_pdf` (`tools/comparison_pdf.py`)

Used for **direct** (non-spreadsheet) requests, after the LLM has compared two products.

| Field | Type | Description |
| ----- | ---- | ----------- |
| `product_id_1`, `product_id_2` | ProductId | The two products. |
| `currency` | CurrencyCode \| None | Optional currency for converted prices. |
| `narrative` | ComparisonNarrative | The summary, advantages and recommendation you wrote from the comparison data. |

The tool runs `compare_products` itself (so the data is always fresh and consistent), then
`generate_comparison_report`. It returns `{"pdf_path": "...", "warnings": [...]}`.

## 6. Implementation notes (2026-12-09)

- The models (`ComparisonNarrative`, `ReportRequest`, `ReportResult`) live in
  `reporting/models.py`, so the tool, the graph and the renderer can import them without cycles.
- The table and cards say **Product 1 / Product 2**, not A/B, to match the difference text that
  `compare_products` writes ("Product 2 is $81.00 (24.6%) cheaper").
- `fallback_narrative` (spec 08 §4) is in `reporting/narrative.py`. `just report ID1 ID2
  [--currency COP]` uses it to build a PDF without an LLM.
- Extra package: `needspace`, which keeps each section heading on the same page as its content.
- `latex_escape` also maps common typography outside Latin-1 (curly quotes, dashes, `…`, `™`,
  `★`) to LaTeX instead of dropping it. Letters from other scripts become `?`, and emoji and
  symbols are dropped.
- Images are also checked by their first bytes (JPEG/PNG signature), not only by content type.
- Money in the report is rounded half up (`round_for`), never half to even.

## Acceptance criteria

- **PDF-01** `latex_escape` has unit tests covering all special characters, emoji and a backslash-heavy title.
- **PDF-02** `render_comparison_tex` output for a fixture comparison matches a stored snapshot (update the snapshot on purpose).
- **PDF-03** (`latex` marker) A fixture comparison compiles to a PDF of 1–2 pages, both with images and without (placeholder box).
- **PDF-04** A title with `& % $ # _ { } ~ ^ \` and an emoji compiles without errors.
- **PDF-05** A forced LaTeX error gives `LATEX_ERROR` with the log line, and no partial PDF is left in `reports/generated/`.
- **PDF-06** The file name follows `comparison_{id1}_{id2}.pdf`.
