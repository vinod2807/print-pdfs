"""Render PDF pages for the live preview.

The composed print document is built with pypdf, but pypdf cannot rasterise
pages. Poppler's ``pdftoppm`` is used for the preview only; printing still
works when it is unavailable.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile

PREVIEW_MAX_PIXELS = 520
_RENDER_TIMEOUT = 30.0


class PreviewError(Exception):
    """Raised when a page cannot be rendered for the preview."""


def find_pdftoppm() -> str | None:
    """Return the path to ``pdftoppm`` or ``None`` when it is missing."""

    return shutil.which("pdftoppm")


def render_page_png(
    path: str,
    page_index: int,
    max_pixels: int = PREVIEW_MAX_PIXELS,
) -> bytes:
    """Render one page (zero-based) to PNG bytes.

    The crop box is used and the page's ``/Rotate`` value is honoured, which
    matches the upright page geometry used by :mod:`printpdfs.compose`.
    """

    if page_index < 0:
        raise ValueError("Page index must not be negative")
    if not os.path.isfile(path):
        raise PreviewError("The PDF file is no longer available")

    executable = find_pdftoppm()
    if executable is None:
        raise PreviewError(
            "Preview needs pdftoppm from poppler-utils. "
            "Install poppler-utils to see page previews."
        )

    max_pixels = max(80, min(2400, int(max_pixels)))
    with tempfile.TemporaryDirectory(prefix="print-pdfs-preview-") as temp_dir:
        prefix = os.path.join(temp_dir, "page")
        command = [
            executable,
            "-png",
            "-singlefile",
            "-cropbox",
            "-f",
            str(page_index + 1),
            "-l",
            str(page_index + 1),
            "-scale-to",
            str(max_pixels),
            path,
            prefix,
        ]
        try:
            result = subprocess.run(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=_RENDER_TIMEOUT,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise PreviewError("Rendering this page took too long") from exc
        except OSError as exc:
            raise PreviewError(f"Could not start pdftoppm ({exc})") from exc

        if result.returncode != 0:
            detail = _last_error_line(result.stderr)
            raise PreviewError(detail or "pdftoppm could not render this page")

        output_path = prefix + ".png"
        try:
            with open(output_path, "rb") as handle:
                data = handle.read()
        except OSError as exc:
            raise PreviewError(f"Could not read the preview image ({exc})") from exc
        if not data:
            raise PreviewError("pdftoppm produced an empty preview image")
        return data


def _last_error_line(stderr: bytes) -> str:
    text = stderr.decode("utf-8", "replace").strip()
    if not text:
        return ""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return ""
    detail = lines[-1]
    if len(detail) > 160:
        detail = detail[:157].rstrip() + "…"
    return detail


__all__ = ["PREVIEW_MAX_PIXELS", "PreviewError", "find_pdftoppm", "render_page_png"]
