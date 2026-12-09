"""PDF-02 snapshot, PDF-06 file name, the fallback narrative and image download."""

import os
from pathlib import Path

import httpx
import pytest
import respx

from product_intel.reporting import images, latex
from product_intel.reporting.narrative import fallback_narrative

SNAPSHOT = Path(__file__).parents[1] / "fixtures" / "snapshots" / "comparison_report.tex"


def test_render_matches_snapshot(report_request):
    """PDF-02. Update on purpose with: UPDATE_SNAPSHOTS=1 just test tests/reporting"""
    tex = latex.render_comparison_tex(
        report_request, {"product_1": Path("product_1.png"), "product_2": None}
    )
    if os.environ.get("UPDATE_SNAPSHOTS") == "1" or not SNAPSHOT.exists():
        SNAPSHOT.write_text(tex, encoding="utf-8")
    assert tex == SNAPSHOT.read_text(encoding="utf-8")


def test_render_escapes_the_untrusted_title(report_request):
    tex = latex.render_comparison_tex(report_request, {"product_1": None, "product_2": None})
    assert r"Sonos Era 100 Smart Speaker \& 50\% off \$ deal \#1 \{fun\}" in tex
    assert "🎵" not in tex
    assert tex.count(r"\noimage") == 3  # the macro definition + two placeholders


def test_file_name_follows_input_order():
    """PDF-06."""
    assert latex.report_filename("B0HEAD0001", "B0SPKR0002") == (
        "comparison_B0HEAD0001_B0SPKR0002.pdf"
    )


def test_fallback_narrative(comparison):
    n = fallback_narrative(comparison)
    assert n.recommended == comparison.overall_winner
    assert all(len(b) <= 120 for b in n.advantages_1 + n.advantages_2)
    assert "Product 1" in n.summary and "Product 2" in n.summary
    assert any(b.startswith("Reviews:") for b in n.advantages_1)  # 5,000 vs 640


# --- images ---


PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64
URL = "https://m.media-amazon.com/images/I/x.jpg"


@respx.mock
def test_image_download_and_cache(tmp_path):
    route = respx.get(URL).respond(content=JPEG, headers={"content-type": "image/jpeg"})
    path, warning = images.fetch_image("B0ABC12345", URL, tmp_path)
    assert warning is None and path == tmp_path / "B0ABC12345.jpg"
    assert path.read_bytes() == JPEG
    again, _ = images.fetch_image("B0ABC12345", URL, tmp_path)
    assert again == path and route.call_count == 1


@pytest.mark.parametrize(
    ("content", "headers", "reason"),
    [
        (b"RIFF....WEBP", {"content-type": "image/webp"}, "not supported"),
        (b"<html>", {"content-type": "image/png"}, "not a valid PNG"),
        (PNG, {"content-type": "image/png", "content-length": str(6 * 1024 * 1024)}, "5 MB"),
    ],
)
@respx.mock
def test_bad_images_give_a_warning_not_an_error(tmp_path, content, headers, reason):
    respx.get(URL).respond(content=content, headers=headers)
    path, warning = images.fetch_image("B0ABC12345", URL, tmp_path)
    assert path is None and reason in warning
    assert not list(tmp_path.iterdir())


@respx.mock
def test_network_failure_and_missing_url(tmp_path):
    respx.get(URL).mock(side_effect=httpx.ConnectTimeout("slow"))
    assert images.fetch_image("B0ABC12345", URL, tmp_path)[0] is None
    path, warning = images.fetch_image("B0ABC12345", None, tmp_path)
    assert path is None and "placeholder" in warning
