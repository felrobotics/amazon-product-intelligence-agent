"""generate_comparison_pdf tool (spec 06 §5), with the compiler faked."""

import json
from contextlib import closing
from pathlib import Path

from product_intel.config import Settings
from product_intel.db import connect
from product_intel.reporting import latex
from product_intel.tools import comparison_pdf, product_comparison

NARRATIVE = {
    "summary": "Sony costs more but has far more reviews.",
    "advantages_1": ["More reviews"],
    "advantages_2": ["Cheaper"],
    "recommendation": "Pick the Sony for proven quality.",
    "recommended": "product_1",
}


def test_tool_compares_then_writes_the_pdf(fixture_db, tmp_path, monkeypatch):
    settings = Settings(_env_file=None, reports_dir=tmp_path)
    monkeypatch.setattr(comparison_pdf, "get_settings", lambda: settings)
    monkeypatch.setattr(latex, "get_settings", lambda: settings)

    def compare_on_fixture(params, **kw):
        with closing(connect(fixture_db)) as conn:
            return product_comparison.compare_products(params, conn=conn)

    monkeypatch.setattr(comparison_pdf, "compare_products", compare_on_fixture)
    seen = {}

    def fake_compile(tex, *, output_path, engine, timeout_s, assets=None):
        seen["tex"] = tex
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"%PDF-1.5 fake")
        return output_path

    monkeypatch.setattr(latex, "compile_pdf", fake_compile)
    monkeypatch.setattr(latex, "fetch_image", lambda *a: (None, "no image"))

    out = json.loads(
        comparison_pdf.generate_comparison_pdf_tool.invoke(
            {"product_id_1": "B0HEAD0001", "product_id_2": "B0HEAD0002", "narrative": NARRATIVE}
        )
    )
    assert out["ok"] is True, out
    assert Path(out["data"]["pdf_path"]) == tmp_path / "comparison_B0HEAD0001_B0HEAD0002.pdf"
    assert out["data"]["warnings"] == ["no image", "no image"]
    assert "Pick the Sony for proven quality." in seen["tex"]


def test_narrative_limits_are_enforced():
    long = {**NARRATIVE, "advantages_1": ["x" * 121]}
    out = json.loads(
        comparison_pdf.generate_comparison_pdf_tool.invoke(
            {"product_id_1": "B0HEAD0001", "product_id_2": "B0HEAD0002", "narrative": long}
        )
    )
    assert out["error"]["code"] == "INVALID_INPUT"
