"""PDF-01: latex_escape and latex_url."""

import pytest

from product_intel.reporting.latex import latex_escape, latex_url


@pytest.mark.parametrize(
    ("raw", "escaped"),
    [
        ("&", r"\&"),
        ("%", r"\%"),
        ("$", r"\$"),
        ("#", r"\#"),
        ("_", r"\_"),
        ("{", r"\{"),
        ("}", r"\}"),
        ("~", r"\textasciitilde{}"),
        ("^", r"\textasciicircum{}"),
        ("\\", r"\textbackslash{}"),
        ("50% off & $5", r"50\% off \& \$5"),
    ],
)
def test_specials(raw, escaped):
    assert latex_escape(raw) == escaped


def test_backslash_heavy_title_cannot_run_commands():
    out = latex_escape(r"\input{/etc/passwd} \\ \def\x{y} \end{document}")
    assert "\\input{" not in out and "\\end{" not in out and "\\def" not in out
    assert out.count(r"\textbackslash{}") == 6


def test_emoji_and_symbols_are_dropped():
    assert latex_escape("Speaker 🎵🔥 Pro") == "Speaker Pro"
    assert latex_escape("Heart ❤️ case") == "Heart case"  # with variation selector


def test_typography_and_stars_are_mapped():
    assert latex_escape("4.5 ★ — “best” … Pro™") == (
        r"4.5 \ensuremath{\star} --- ``best'' \ldots{} Pro\texttrademark{}"
    )


def test_latin1_is_kept_and_other_scripts_become_question_marks():
    assert latex_escape("Café Niño ½ ×2") == "Café Niño ½ ×2"
    assert latex_escape("耳机 X") == "?? X"


def test_control_characters_and_none():
    assert latex_escape("a\x00b\x07c\nd") == "abc d"
    assert latex_escape(None) == ""
    assert latex_escape(4.5) == "4.5"


@pytest.mark.parametrize(
    ("url", "safe"),
    [
        ("https://www.amazon.com/dp/B0ABC12345", "https://www.amazon.com/dp/B0ABC12345"),
        ("https://x.com/a%20b#frag", r"https://x.com/a\%20b\#frag"),
        ("https://x.com/{a}^b c", r"https://x.com/\%7Ba\%7D\%5Eb\%20c"),
        ("javascript:alert(1)", ""),
        (None, ""),
    ],
)
def test_latex_url(url, safe):
    assert latex_url(url) == safe
