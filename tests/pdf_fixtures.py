"""Small PDF fixtures shared by the test modules.

Only pypdf is required for blank fixtures. Coloured fixtures use ReportLab
when it is installed and are skipped otherwise; the application itself does
not depend on ReportLab.
"""

from __future__ import annotations

import os

from pypdf import PageObject, PdfWriter

try:  # optional test dependency
    from reportlab.lib.colors import Color
    from reportlab.pdfgen import canvas as reportlab_canvas

    HAVE_REPORTLAB = True
except Exception:  # pragma: no cover - depends on the machine
    HAVE_REPORTLAB = False


def make_blank_pdf(path: str, sizes: list[tuple[float, float]]) -> None:
    writer = PdfWriter()
    for width, height in sizes:
        writer.add_page(PageObject.create_blank_page(width=width, height=height))
    with open(path, "wb") as handle:
        writer.write(handle)


def make_rotated_pdf(
    path: str, width: float, height: float, rotation: int
) -> None:
    writer = PdfWriter()
    page = PageObject.create_blank_page(width=width, height=height)
    page.rotate(rotation)
    writer.add_page(page)
    with open(path, "wb") as handle:
        writer.write(handle)


def make_solid_pdf(path: str, colors: list[tuple[float, float, float]]) -> None:
    """One full-page solid-colour page per colour, A4 portrait."""

    if not HAVE_REPORTLAB:
        raise RuntimeError("ReportLab is required for coloured fixtures")
    pdf = reportlab_canvas.Canvas(path, pagesize=(595.0, 842.0))
    for red, green, blue in colors:
        pdf.setFillColor(Color(red, green, blue))
        pdf.rect(0, 0, 595.0, 842.0, stroke=0, fill=1)
        pdf.showPage()
    pdf.save()


def make_split_pdf(path: str, width: float = 300.0, height: float = 200.0) -> None:
    """One landscape page: left half red, right half blue."""

    if not HAVE_REPORTLAB:
        raise RuntimeError("ReportLab is required for coloured fixtures")
    pdf = reportlab_canvas.Canvas(path, pagesize=(width, height))
    pdf.setFillColor(Color(0.85, 0.15, 0.15))
    pdf.rect(0, 0, width / 2.0, height, stroke=0, fill=1)
    pdf.setFillColor(Color(0.15, 0.25, 0.85))
    pdf.rect(width / 2.0, 0, width / 2.0, height, stroke=0, fill=1)
    pdf.showPage()
    pdf.save()


def write_bytes(path: str, data: bytes) -> None:
    with open(path, "wb") as handle:
        handle.write(data)


def cleanup(*paths: str) -> None:
    for path in paths:
        try:
            os.unlink(path)
        except OSError:
            pass
