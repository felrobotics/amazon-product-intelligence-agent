"""Render and compile the comparison PDF (spec 06 §3). No database, no LLM."""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import tempfile
import unicodedata
from pathlib import Path

import jinja2

from product_intel import PROJECT_ROOT
from product_intel.config import get_settings
from product_intel.errors import ErrorCode, ToolError
from product_intel.reporting.images import fetch_image
from product_intel.reporting.models import ReportRequest, ReportResult
from product_intel.tools.product_comparison import fmt_money

log = logging.getLogger("product_intel.reporting.latex")

TEMPLATE_DIR = PROJECT_ROOT / "reports" / "templates"
TEMPLATE_NAME = "product_comparison.tex.j2"
TITLE_MAX_CHARS = 120

_SPECIALS = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}
# Common characters outside Latin-1 that have a LaTeX spelling.
_REPLACEMENTS = {
    "‘": "`",
    "’": "'",
    "“": "``",
    "”": "''",
    "′": "'",
    "″": "''",
    "–": "--",
    "—": "---",
    "−": "-",
    "…": r"\ldots{}",
    "™": r"\texttrademark{}",
    "★": r"\ensuremath{\star}",
    "☆": r"\ensuremath{\star}",
    "•": r"\textbullet{}",
    "€": "EUR",
    " ": " ",
    "­": "",
}


def latex_escape(value: object) -> str:
    """Make untrusted text safe for pdflatex: escape specials, drop or replace the rest."""
    if value is None:
        return ""
    out: list[str] = []
    for ch in str(value):
        if ch in _SPECIALS:
            out.append(_SPECIALS[ch])
        elif ch in _REPLACEMENTS:
            out.append(_REPLACEMENTS[ch])
        elif ch in "\n\t\r":
            out.append(" ")
        elif ord(ch) < 32 or 127 <= ord(ch) < 160:
            continue  # control characters
        elif ord(ch) < 256:
            out.append(ch)
        elif unicodedata.category(ch)[0] in "SCM" or 0xFE00 <= ord(ch) <= 0xFE0F:
            continue  # emoji, symbols, joiners, variation selectors
        else:
            out.append("?")  # letters pdflatex cannot set (e.g. CJK)
    return re.sub(r" {2,}", " ", "".join(out))


def latex_url(url: object) -> str:
    """A URL for \\href: http(s) only, LaTeX-active characters escaped or percent-encoded."""
    text = str(url or "")
    if not text.startswith(("https://", "http://")):
        return ""
    for raw, safe in (("\\", "%5C"), ("{", "%7B"), ("}", "%7D"), ("^", "%5E"), (" ", "%20")):
        text = text.replace(raw, safe)
    return text.replace("%", r"\%").replace("#", r"\#")


def shorten(text: str, limit: int = TITLE_MAX_CHARS) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _environment() -> jinja2.Environment:
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(TEMPLATE_DIR),
        block_start_string="((*",
        block_end_string="*))",
        variable_start_string="(((",
        variable_end_string=")))",
        comment_start_string="((=",
        comment_end_string="=))",
        autoescape=False,
        undefined=jinja2.StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )
    env.filters["e"] = latex_escape
    env.filters["url"] = latex_url
    env.filters["shorten"] = shorten
    env.filters["money"] = fmt_money
    return env


def render_comparison_tex(req: ReportRequest, image_paths: dict[str, Path | None]) -> str:
    """`image_paths` maps product_1/product_2 to the file name used next to report.tex."""
    from product_intel.reporting.narrative import NAME_BY_KEY
    from product_intel.scoring import PRIOR_WEIGHT, WEIGHT_EVIDENCE, WEIGHT_PRICE, WEIGHT_QUALITY

    c = req.comparison
    attributes = {a.attribute: a for a in c.attributes}
    return (
        _environment()
        .get_template(TEMPLATE_NAME)
        .render(
            c=c,
            n=req.narrative,
            a=attributes,
            products=[("product_1", c.product_1), ("product_2", c.product_2)],
            images={k: (v.name if v else None) for k, v in image_paths.items()},
            converted=c.converted_prices or {},
            generated=req.generated_at.strftime("%Y-%m-%d %H:%M"),
            names=NAME_BY_KEY,
            # the score explanation is already printed in the Rating section
            notes=[n for n in c.notes if not n.startswith("Value score")],
            weights={
                "quality": round(WEIGHT_QUALITY * 100),
                "price": round(WEIGHT_PRICE * 100),
                "evidence": round(WEIGHT_EVIDENCE * 100),
                "prior": PRIOR_WEIGHT,
            },
        )
    )


def _first_error(log_text: str) -> str:
    lines = log_text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("!") or re.match(r"^(\./)?report\.tex:\d+:", line):
            return "\n".join(lines[i : i + 6]).strip()
    return "LaTeX failed without an error line in report.log."


def compile_pdf(
    tex: str,
    *,
    output_path: Path,
    engine: str,
    timeout_s: int,
    assets: dict[str, Path] | None = None,
) -> Path:
    """Compile in a temp dir; the PDF appears at output_path only when it succeeded."""
    for tool in ("latexmk", engine):
        if shutil.which(tool) is None:
            raise ToolError(
                ErrorCode.CONFIG_MISSING,
                f"{tool} is not installed, so the PDF cannot be built.",
                hint="Install TeX Live, e.g. `sudo apt install latexmk texlive-latex-extra`.",
            )
    mode = "-lualatex" if engine == "lualatex" else "-pdf"
    cmd = ["latexmk", mode, "-interaction=nonstopmode", "-halt-on-error", "-file-line-error"]
    if engine != "lualatex":
        cmd.append(f"-pdflatex={engine}")
    cmd.append("report.tex")

    with tempfile.TemporaryDirectory(prefix="product_intel_tex_") as tmp:
        work = Path(tmp)
        (work / "report.tex").write_text(tex, encoding="utf-8")
        for name, src in (assets or {}).items():
            shutil.copyfile(src, work / name)
        try:
            proc = subprocess.run(
                cmd, cwd=work, capture_output=True, text=True, timeout=timeout_s, check=False
            )
        except subprocess.TimeoutExpired as exc:
            raise ToolError(
                ErrorCode.LATEX_ERROR, f"LaTeX did not finish within {timeout_s} s."
            ) from exc
        pdf = work / "report.pdf"
        if proc.returncode != 0 or not pdf.is_file():
            log_file = work / "report.log"
            detail = (
                _first_error(log_file.read_text(errors="replace"))
                if log_file.is_file()
                else (proc.stdout[-800:] or proc.stderr[-800:])
            )
            raise ToolError(
                ErrorCode.LATEX_ERROR,
                f"The PDF could not be compiled:\n{detail}",
                hint="This is a template or escaping bug; the log line shows where.",
            )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        partial = output_path.with_name(output_path.name + ".part")
        shutil.copyfile(pdf, partial)
        os.replace(partial, output_path)
    return output_path


def report_filename(id1: str, id2: str) -> str:
    return f"comparison_{id1}_{id2}.pdf"


def generate_comparison_report(req: ReportRequest, *, fetch=None) -> ReportResult:
    fetch = fetch or fetch_image
    settings = get_settings()
    c = req.comparison
    cache = settings.resolve(settings.reports_dir) / ".cache" / "images"
    warnings: list[str] = []
    assets: dict[str, Path] = {}
    names: dict[str, Path | None] = {}
    for key, product in (("product_1", c.product_1), ("product_2", c.product_2)):
        path, warning = fetch(product.product_id, product.image_url, cache)
        if warning:
            warnings.append(warning)
        if path is not None:
            name = f"{key}{path.suffix}"
            assets[name] = path
            names[key] = Path(name)
        else:
            names[key] = None

    tex = render_comparison_tex(req, names)
    out = req.output_dir / report_filename(c.product_1.product_id, c.product_2.product_id)
    compile_pdf(
        tex,
        output_path=out,
        engine=settings.latex_engine,
        timeout_s=settings.latex_timeout_s,
        assets=assets,
    )
    return ReportResult(
        pdf_path=out,
        product_id_1=c.product_1.product_id,
        product_id_2=c.product_2.product_id,
        images_included=(names["product_1"] is not None, names["product_2"] is not None),
        warnings=warnings,
    )
