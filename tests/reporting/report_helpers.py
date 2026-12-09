"""Helpers shared by the report tests (imported by conftest.py and test modules)."""

import struct
import zlib
from datetime import UTC, datetime
from pathlib import Path

import pytest

from product_intel.reporting import latex
from product_intel.tools.currency_converter import ConversionRate

GENERATED_AT = datetime(2026, 12, 9, 10, 30, tzinfo=UTC)


class FixedRate:
    def get_rate(self, base, target):
        return ConversionRate(
            base=base,
            target=target,
            rate=3509.31,
            as_of=datetime(2026, 12, 9, tzinfo=UTC),
            provider="test",
        )


def tiny_png(path: Path) -> Path:
    """A valid 2x2 grey PNG, written without any imaging library."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    raw = b"".join(b"\x00" + b"\x80\x80\x80" * 2 for _ in range(2))
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )
    path.write_bytes(png)
    return path


needs_latex = pytest.mark.skipif(
    not (latex.shutil.which("latexmk") and latex.shutil.which("pdflatex")),
    reason="LaTeX is not installed",
)
