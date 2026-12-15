"""Reading PDF metadata and page counts safely."""

from __future__ import annotations

import io
import os
from dataclasses import dataclass

from pypdf import PdfReader
from pypdf.errors import EmptyFileError, FileNotDecryptedError, PdfReadError

PAGE_MODES = ("portrait", "landscape")


class PdfLoadError(Exception):
    """Raised when a selected file cannot be read as a PDF."""


@dataclass(frozen=True)
class PdfDocument:
    """A readable PDF and the information the UI needs about it."""

    path: str
    name: str
    page_count: int
    page_sizes_pt: tuple[tuple[float, float], ...]

    def page_orientation(self, page_index: int) -> str:
        width, height = self.page_sizes_pt[page_index]
        if width > height:
            return "landscape"
        return "portrait"


def open_pdf_reader(path: str) -> PdfReader:
    """Open a PDF, decrypting with an empty password when possible."""

    if not os.path.exists(path):
        raise PdfLoadError("File not found")
    if os.path.isdir(path):
        raise PdfLoadError("This is a folder, not a PDF")
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except PermissionError as exc:
        raise PdfLoadError("Permission denied") from exc
    except OSError as exc:
        raise PdfLoadError(f"Could not open file ({exc})") from exc

    if not data:
        raise PdfLoadError("File is empty")

    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
    except EmptyFileError as exc:
        raise PdfLoadError("File is empty") from exc
    except PdfReadError as exc:
        raise PdfLoadError("Not a valid PDF file") from exc
    except Exception as exc:
        message = str(exc).strip()
        if "not a pdf" in message.lower() or "header" in message.lower():
            raise PdfLoadError("Not a valid PDF file") from exc
        raise PdfLoadError(
            f"Could not read PDF ({message or exc.__class__.__name__})"
        ) from exc

    if reader.is_encrypted:
        try:
            decrypted = bool(reader.decrypt(""))
        except Exception:
            decrypted = False
        if not decrypted:
            raise PdfLoadError("Password-protected PDF (password required)")

    try:
        # Touching the page tree catches truncated or broken files early.
        pages = reader.pages
        if len(pages) == 0:
            raise PdfLoadError("PDF has no pages")
    except PdfLoadError:
        raise
    except FileNotDecryptedError as exc:
        raise PdfLoadError("Password-protected PDF (password required)") from exc
    except PdfReadError as exc:
        raise PdfLoadError("Not a valid PDF file") from exc
    except Exception as exc:
        raise PdfLoadError(f"Could not read PDF ({exc})") from exc
    return reader


def page_effective_size(page) -> tuple[float, float]:
    """Size of a page as displayed (crop box with page rotation applied)."""

    try:
        box = page.cropbox
    except Exception:
        box = page.mediabox
    width = float(box.width)
    height = float(box.height)
    try:
        rotation = int(page.rotation or 0) % 360
    except Exception:
        rotation = 0
    if rotation in (90, 270):
        width, height = height, width
    return width, height


def load_pdf_document(path: str) -> PdfDocument:
    """Validate a PDF and collect its page count and page sizes."""

    reader = open_pdf_reader(path)
    try:
        sizes: list[tuple[float, float]] = []
        for page in reader.pages:
            width, height = page_effective_size(page)
            if width <= 0 or height <= 0:
                raise PdfLoadError("PDF contains a page with no dimensions")
            sizes.append((width, height))
        return PdfDocument(
            path=path,
            name=os.path.basename(path),
            page_count=len(sizes),
            page_sizes_pt=tuple(sizes),
        )
    except PdfLoadError:
        raise
    except FileNotDecryptedError as exc:
        raise PdfLoadError("Password-protected PDF (password required)") from exc
    except PdfReadError as exc:
        raise PdfLoadError("Not a valid PDF file") from exc
    except Exception as exc:
        raise PdfLoadError(f"Could not read PDF ({exc})") from exc


def pdf_page_count(path: str) -> int:
    """Convenience helper returning only the number of pages."""

    return load_pdf_document(path).page_count
