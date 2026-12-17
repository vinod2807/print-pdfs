"""Compose source PDFs into the final N-up / duplex print PDF."""

from __future__ import annotations

import os
import tempfile
from typing import Callable, Sequence

from pypdf import PageObject, PdfWriter, Transformation

from .layout import (
    PrintPlan,
    PrintSettings,
    content_rotation,
    oriented_size,
    fit_rotated,
    validate_copies,
)
from .pdfutil import PdfLoadError, open_pdf_reader

ProgressCallback = Callable[[int, int], None]


class PdfComposeError(Exception):
    """Raised when the output PDF cannot be built."""


def placement_transform(
    source_w: float,
    source_h: float,
    source_left: float,
    source_bottom: float,
    rotation: int,
    cell_x: float,
    cell_y_pdf: float,
    cell_w: float,
    cell_h: float,
) -> Transformation:
    """Build the pypdf transform placing a source box inside a cell.

    ``cell_x`` / ``cell_y_pdf`` are in PDF coordinates (origin bottom-left).
    ``rotation`` is counter-clockwise degrees (0 or 90 from
    :func:`content_rotation`). ``source_left`` / ``source_bottom`` are the
    lower-left corner of the source crop box.
    """

    base = Transformation().translate(-source_left, -source_bottom)
    if rotation:
        base = base.rotate(rotation)

    # Move the rotated bounding box's lower-left corner back to (0, 0).
    corners = [(0.0, 0.0), (source_w, 0.0), (0.0, source_h), (source_w, source_h)]
    transformed = [base.apply_on(corner) for corner in corners]
    min_x = min(pt[0] for pt in transformed)
    min_y = min(pt[1] for pt in transformed)
    max_x = max(pt[0] for pt in transformed)
    max_y = max(pt[1] for pt in transformed)
    base = base.translate(-min_x, -min_y)

    oriented_w = max_x - min_x
    oriented_h = max_y - min_y
    if oriented_w <= 0 or oriented_h <= 0:
        raise PdfComposeError("Source PDF contains an empty page")
    scale = min(cell_w / oriented_w, cell_h / oriented_h)
    draw_w = oriented_w * scale
    draw_h = oriented_h * scale
    off_x = (cell_w - draw_w) / 2.0
    off_y = (cell_h - draw_h) / 2.0
    return base.scale(scale).translate(cell_x + off_x, cell_y_pdf + off_y)


def build_output_pdf(
    paths: Sequence[str],
    output_path: str,
    settings: PrintSettings,
    plan: PrintPlan,
    title: str = "Print PDFs",
    progress: ProgressCallback | None = None,
    copies: int = 1,
) -> int:
    """Write ``paths`` as one output PDF according to ``plan``.

    Returns the number of output pages/sides (including inserted blank
    duplex-separator sides), multiplied by ``copies``. When ``copies`` is
    greater than one the complete page sequence is repeated; CUPS jobs pass
    ``copies=1`` here and use CUPS' own ``copies`` option instead. The layout
    uses vector page overlays, so text and vector graphics stay sharp.
    """

    if not paths:
        raise ValueError("No PDFs to print")
    copies = validate_copies(copies)
    if len(paths) != len(plan.files):
        raise ValueError("Print plan does not match the selected PDFs")
    if plan.settings != settings:
        raise ValueError("Print plan does not match the print settings")
    if plan.total_sides == 0:
        raise ValueError("No pages to print")

    output_path = os.fspath(output_path)
    parent = os.path.dirname(os.path.abspath(output_path))
    if parent and not os.path.isdir(parent):
        raise OSError(f"Destination folder does not exist: {parent}")

    readers = []
    temp_path: str | None = None
    try:
        for index, path in enumerate(paths):
            reader = open_pdf_reader(path)
            actual_count = len(reader.pages)
            expected_count = plan.files[index].page_count
            if actual_count != expected_count:
                name = os.path.basename(path)
                raise PdfComposeError(
                    f"“{name}” changed since it was opened (now {actual_count} "
                    f"pages, expected {expected_count}). Reopen the dialog and try again."
                )
            readers.append(reader)

        page_w = settings.page_width_pt
        page_h = settings.page_height_pt
        cells = settings.cells()
        writer = PdfWriter()

        total_sides = plan.total_sides
        total_pages = total_sides * copies
        done = 0
        for _copy in range(copies):
            for side in plan.sides:
                out_page = PageObject.create_blank_page(width=page_w, height=page_h)
                if not side.blank_separator:
                    for cell, slot in zip(cells, side.slots):
                        if slot is None:
                            continue
                        source = readers[slot.file_index].pages[slot.page_index]
                        # Bake any /Rotate into the page content first so our own
                        # rotation/scaling maths works on upright coordinates.
                        try:
                            source.transfer_rotation_to_content()
                        except Exception:
                            pass
                        try:
                            box = source.cropbox
                        except Exception:
                            box = source.mediabox
                        source_w = float(box.width)
                        source_h = float(box.height)
                        if source_w <= 0 or source_h <= 0:
                            raise PdfComposeError(
                                "Source PDF contains an empty page"
                            )
                        rotation = content_rotation(
                            source_w, source_h, cell.width, cell.height
                        )
                        cell_y_pdf = page_h - (cell.y + cell.height)
                        transform = placement_transform(
                            source_w=source_w,
                            source_h=source_h,
                            source_left=float(box.left),
                            source_bottom=float(box.bottom),
                            rotation=rotation,
                            cell_x=cell.x,
                            cell_y_pdf=cell_y_pdf,
                            cell_w=cell.width,
                            cell_h=cell.height,
                        )
                        out_page.merge_transformed_page(source, transform)
                writer.add_page(out_page)
                done += 1
                if progress is not None:
                    progress(done, total_pages)

        subject = (
            f"{len(paths)} PDF(s), {settings.pages_per_side} page(s) per side, "
            f"{settings.media.short_label}, {settings.orientation}, "
            f"{'duplex ' + settings.binding + ' edge' if settings.is_duplex else 'simplex'}"
        )
        partial_ranges = [
            f"{file_plan.page_range[0]}-{file_plan.page_range[1]}"
            f"/{file_plan.page_count}"
            for file_plan in plan.files
            if file_plan.page_range is not None
            and file_plan.page_range != (1, file_plan.page_count)
        ]
        if partial_ranges:
            subject += f", page ranges: {', '.join(partial_ranges)}"
        if copies > 1:
            subject += f", {copies} copies"
        writer.add_metadata(
            {
                "/Title": title,
                "/Author": "Print PDFs",
                "/Creator": "Print PDFs",
                "/Subject": subject,
            }
        )
        # Write beside the destination first and move into place only after the
        # whole PDF has been produced, so a failed build never truncates a
        # previously saved document.
        fd, temp_path = tempfile.mkstemp(
            prefix=".print-pdfs-", suffix=".pdf", dir=parent
        )
        try:
            with os.fdopen(fd, "wb") as handle:
                writer.write(handle)
        except Exception:
            try:
                os.close(fd)
            except OSError:
                pass
            raise
        os.replace(temp_path, output_path)
        temp_path = None
    except Exception as exc:
        if isinstance(exc, (PdfLoadError, PdfComposeError, ValueError, OSError)):
            raise
        raise PdfComposeError(f"Could not build the print PDF: {exc}") from exc
    finally:
        if temp_path is not None:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
        for reader in readers:
            try:
                reader.close()
            except Exception:
                pass

    return total_pages


__all__ = [
    "PdfComposeError",
    "build_output_pdf",
    "placement_transform",
    "oriented_size",
    "fit_rotated",
]
