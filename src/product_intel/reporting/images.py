"""Product image download with an on-disk cache (spec 06 §3.2). Never fails a report."""

from __future__ import annotations

import logging
from pathlib import Path

import httpx

log = logging.getLogger("product_intel.reporting.images")

TIMEOUT_S = 10.0
MAX_BYTES = 5 * 1024 * 1024
# Checked on the bytes too: a mislabelled file would break the LaTeX compile.
SIGNATURES = {"jpg": b"\xff\xd8\xff", "png": b"\x89PNG\r\n\x1a\n"}
CONTENT_TYPES = {"image/jpeg": "jpg", "image/jpg": "jpg", "image/png": "png"}


def cached_image(cache_dir: Path, product_id: str) -> Path | None:
    for ext in SIGNATURES:
        path = cache_dir / f"{product_id}.{ext}"
        if path.is_file() and path.stat().st_size > 0:
            return path
    return None


def fetch_image(
    product_id: str, url: str | None, cache_dir: Path, *, client: httpx.Client | None = None
) -> tuple[Path | None, str | None]:
    """(path, None) on success, (None, warning) otherwise."""
    if hit := cached_image(cache_dir, product_id):
        return hit, None
    if not url or not url.startswith(("https://", "http://")):
        return None, f"{product_id}: no image URL; a placeholder is shown."

    own = client is None
    client = client or httpx.Client(timeout=TIMEOUT_S, follow_redirects=True)
    try:
        with client.stream("GET", url) as response:
            response.raise_for_status()
            kind = response.headers.get("content-type", "").split(";")[0].strip().lower()
            ext = CONTENT_TYPES.get(kind)
            if ext is None:
                return None, f"{product_id}: image type {kind or 'unknown'} is not supported."
            declared = int(response.headers.get("content-length") or 0)
            if declared > MAX_BYTES:
                return None, f"{product_id}: image larger than 5 MB."
            data = bytearray()
            for chunk in response.iter_bytes():
                data.extend(chunk)
                if len(data) > MAX_BYTES:
                    return None, f"{product_id}: image larger than 5 MB."
    except httpx.HTTPError as exc:
        log.info("image download failed for %s: %s", product_id, exc)
        return None, f"{product_id}: image could not be downloaded ({type(exc).__name__})."
    finally:
        if own:
            client.close()

    if not bytes(data).startswith(SIGNATURES[ext]):
        return None, f"{product_id}: downloaded image is not a valid {ext.upper()} file."
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / f"{product_id}.{ext}"
    tmp = path.with_suffix(f".{ext}.part")
    tmp.write_bytes(bytes(data))
    tmp.replace(path)
    return path, None
