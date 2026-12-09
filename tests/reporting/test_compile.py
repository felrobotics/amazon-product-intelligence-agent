"""PDF-03 / PDF-04 / PDF-05: real LaTeX compiles (latex marker)."""

import contextlib
import re
import zlib

import pytest
from report_helpers import needs_latex, tiny_png

from product_intel.errors import ErrorCode, ToolError
from product_intel.reporting import latex

pytestmark = [pytest.mark.latex, needs_latex]


def page_count(pdf) -> int:
    """/Count of the page tree, looking inside compressed object streams too."""
    data = pdf.read_bytes()
    chunks = [data]
    for stream in re.findall(rb"stream\r?\n(.*?)endstream", data, re.S):
        with contextlib.suppress(zlib.error):
            chunks.append(zlib.decompress(stream))
    counts = [
        int(n) for c in chunks for n in re.findall(rb"/Type\s*/Pages\b[^>]*?/Count\s+(\d+)", c)
    ]
    counts += [
        int(n) for c in chunks for n in re.findall(rb"/Count\s+(\d+)[^>]*?/Type\s*/Pages\b", c)
    ]
    return max(counts, default=0)


def test_compiles_with_images(report_request, report_settings, tmp_path):
    """PDF-03, with images."""
    png = tiny_png(tmp_path / "img.png")
    result = latex.generate_comparison_report(
        report_request, fetch=lambda pid, url, cache: (png, None)
    )
    assert result.pdf_path.name == "comparison_B0HEAD0001_B0SPKR0002.pdf"
    assert result.images_included == (True, True)
    assert 1 <= page_count(result.pdf_path) <= 2


def test_compiles_without_images(report_request, report_settings):
    """PDF-03, placeholder boxes. PDF-04: the Sonos title has & % $ # { } ~ and an emoji."""
    result = latex.generate_comparison_report(
        report_request, fetch=lambda pid, url, cache: (None, f"{pid}: no image")
    )
    assert result.images_included == (False, False)
    assert result.warnings == ["B0HEAD0001: no image", "B0SPKR0002: no image"]
    assert 1 <= page_count(result.pdf_path) <= 2


def test_every_special_character_compiles(report_request, report_settings):
    """PDF-04: & % $ # _ { } ~ ^ \\ plus an emoji in a title."""
    c = report_request.comparison
    nasty = r"Odd \textbf{x} & 100% $5 #1 a_b {c} ~d ^e \\ \end{document} 🎵 耳机"
    product = c.product_1.model_copy(update={"title": nasty, "brand": "A&B_{x}"})
    req = report_request.model_copy(
        update={"comparison": c.model_copy(update={"product_1": product})}
    )
    result = latex.generate_comparison_report(req, fetch=lambda *a: (None, None))
    assert result.pdf_path.is_file()


def test_latex_error_reports_the_log_line_and_leaves_no_pdf(tmp_path):
    """PDF-05."""
    out = tmp_path / "out" / "comparison_A_B.pdf"
    bad = "\\documentclass{article}\\begin{document}\\undefinedmacro\\end{document}\n"
    with pytest.raises(ToolError) as exc:
        latex.compile_pdf(bad, output_path=out, engine="pdflatex", timeout_s=60)
    assert exc.value.code == ErrorCode.LATEX_ERROR
    assert "Undefined control sequence" in exc.value.message
    assert not out.exists()
    assert not out.parent.exists() or not list(out.parent.iterdir())


def test_missing_latex_is_config_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(latex.shutil, "which", lambda name: None)
    with pytest.raises(ToolError) as exc:
        latex.compile_pdf("x", output_path=tmp_path / "x.pdf", engine="pdflatex", timeout_s=5)
    assert exc.value.code == ErrorCode.CONFIG_MISSING
