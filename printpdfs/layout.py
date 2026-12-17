"""Paper sizes, N-up grid geometry and multi-file print planning.

This module is free of GUI, PDF library and CUPS imports. The preview, the
PDF composer and the printer submission logic all consume the same
:class:`PrintSettings` and :class:`PrintPlan`, so what you see is what gets
printed.
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass
from typing import Iterable, Sequence

MM_TO_PT = 72.0 / 25.4
MIN_PAGES_PER_SIDE = 1
MAX_PAGES_PER_SIDE = 4
ORIENTATIONS = ("portrait", "landscape")
SIDES_MODES = ("simplex", "duplex")
BINDINGS = ("long", "short")
MIN_COPIES = 1
MAX_COPIES = 99
DEFAULT_COPIES = 1


def validate_copies(copies: int) -> int:
    """Validate and return a whole number of copies in the supported range."""

    if isinstance(copies, bool) or not isinstance(copies, int):
        raise ValueError("Copies must be a whole number")
    if not (MIN_COPIES <= copies <= MAX_COPIES):
        raise ValueError(
            f"Copies must be between {MIN_COPIES} and {MAX_COPIES}"
        )
    return copies


@dataclass(frozen=True)
class MediaOption:
    """A paper size that can be requested from CUPS."""

    value: str  # exact CUPS ``media`` option value (from the PPD)
    key: str  # stable identifier used to remember a selection
    short_label: str
    label: str
    width_mm: float  # short edge in portrait
    height_mm: float  # long edge in portrait


@dataclass(frozen=True)
class _MediaTemplate:
    key: str
    short_label: str
    label: str
    width_mm: float
    height_mm: float
    order: int
    aliases: tuple[str, ...]
    virtual_pdf: bool = True


# Order here is the order shown in the paper-size drop-down.
_MEDIA_TEMPLATES: tuple[_MediaTemplate, ...] = (
    _MediaTemplate(
        "A4", "A4", "A4 · 210 × 297 mm", 210.0, 297.0, 10,
        ("a4", "iso_a4_210x297mm", "iso_a4"),
    ),
    _MediaTemplate(
        "Letter", "Letter", "Letter · 8.5 × 11 in", 215.9, 279.4, 20,
        ("letter", "na_letter_8.5x11in", "na_letter"),
    ),
    _MediaTemplate(
        "Legal", "Legal", "Legal · 8.5 × 14 in", 215.9, 355.6, 30,
        ("legal", "na_legal_8.5x14in", "na_legal"),
    ),
    _MediaTemplate(
        "A3", "A3", "A3 · 297 × 420 mm", 297.0, 420.0, 40,
        ("a3", "iso_a3_297x420mm", "iso_a3"),
    ),
    _MediaTemplate(
        "A5", "A5", "A5 · 148 × 210 mm", 148.0, 210.0, 50,
        ("a5", "iso_a5_148x210mm", "iso_a5"),
    ),
    _MediaTemplate(
        "A6", "A6", "A6 · 105 × 148 mm", 105.0, 148.0, 60,
        ("a6", "iso_a6_105x148mm", "iso_a6"),
    ),
    _MediaTemplate(
        "4x6", "4 × 6 in", "4 × 6 in · 10 × 15 cm", 101.6, 152.4, 70,
        ("4x6", "4x6in", "10x15cm", "na_index-4x6_4x6in", "na_4x6_4x6in"),
    ),
    _MediaTemplate(
        "4x6.Borderless", "4 × 6 in (borderless)",
        "4 × 6 in borderless · 10 × 15 cm", 101.6, 152.4, 75,
        ("4x6.borderless", "4x6_borderless", "na_index-4x6_4x6in_borderless",
         "na_4x6_4x6in_borderless", "4x6in.borderless"),
        virtual_pdf=False,
    ),
    _MediaTemplate(
        "5x7", "5 × 7 in", "5 × 7 in · 13 × 18 cm", 127.0, 177.8, 80,
        ("5x7", "5x7in", "13x18cm", "na_5x7_5x7in"),
    ),
    _MediaTemplate(
        "5x7.Borderless", "5 × 7 in (borderless)",
        "5 × 7 in borderless · 13 × 18 cm", 127.0, 177.8, 85,
        ("5x7.borderless", "5x7_borderless", "na_5x7_5x7in_borderless",
         "5x7in.borderless"),
        virtual_pdf=False,
    ),
    _MediaTemplate(
        "8x10", "8 × 10 in", "8 × 10 in · 20 × 25 cm", 203.2, 254.0, 90,
        ("8x10", "8x10in", "20x25cm", "na_8x10_8x10in"),
    ),
    _MediaTemplate(
        "3.5x5", "3.5 × 5 in", "3.5 × 5 in · 9 × 13 cm", 88.9, 127.0, 100,
        ("3.5x5", "3.5x5in", "3.5x5.borderless", "na_3.5x5_3.5x5in"),
    ),
    _MediaTemplate(
        "5x8", "5 × 8 in", "5 × 8 in · 13 × 20 cm", 127.0, 203.2, 110,
        ("5x8", "5x8in", "13x20cm"),
    ),
)

_TEMPLATES_BY_KEY = {t.key: t for t in _MEDIA_TEMPLATES}
_ALIASES: dict[str, _MediaTemplate] = {}
for _tpl in _MEDIA_TEMPLATES:
    for _alias in _tpl.aliases:
        _ALIASES[_alias.casefold()] = _tpl
_ALIASES["4x6.borderless"] = _TEMPLATES_BY_KEY["4x6.Borderless"]
_ALIASES["5x7.borderless"] = _TEMPLATES_BY_KEY["5x7.Borderless"]


def _option_from_template(tpl: _MediaTemplate, value: str) -> MediaOption:
    return MediaOption(
        value=value,
        key=tpl.key,
        short_label=tpl.short_label,
        label=tpl.label,
        width_mm=tpl.width_mm,
        height_mm=tpl.height_mm,
    )


def all_media_options() -> tuple[MediaOption, ...]:
    """Paper sizes available when saving to a PDF file."""

    return tuple(
        _option_from_template(t, t.key) for t in _MEDIA_TEMPLATES if t.virtual_pdf
    )


PDF_MEDIA_OPTIONS: tuple[MediaOption, ...] = all_media_options()
DEFAULT_MEDIA_OPTION: MediaOption = next(o for o in PDF_MEDIA_OPTIONS if o.key == "A4")


def options_from_ppd_values(values: Iterable[str]) -> list[MediaOption]:
    """Turn CUPS PPD ``PageSize`` values into known :class:`MediaOption`s.

    Unknown sizes (envelopes, custom sizes, …) are ignored. The original PPD
    value is kept as ``value`` so it can be sent straight back to CUPS.
    """

    found: dict[str, tuple[int, MediaOption]] = {}
    for raw in values:
        value = raw.strip()
        if not value:
            continue
        tpl = _ALIASES.get(value.casefold())
        if tpl is None:
            continue
        # First spelling wins if a PPD lists the same metric size twice.
        if tpl.key not in found:
            found[tpl.key] = (tpl.order, _option_from_template(tpl, value))
    return [opt for _, opt in sorted(found.values(), key=lambda item: item[0])]


def default_media_key(ppd_default_value: str | None, options: Sequence[MediaOption]) -> str:
    """Pick the best default paper key for a printer."""

    if ppd_default_value:
        tpl = _ALIASES.get(ppd_default_value.strip().casefold())
        if tpl is not None and any(opt.key == tpl.key for opt in options):
            return tpl.key
    for preferred in ("A4", "Letter"):
        if any(opt.key == preferred for opt in options):
            return preferred
    return options[0].key if options else "A4"


def media_option_for_key(options: Sequence[MediaOption], key: str) -> MediaOption | None:
    for opt in options:
        if opt.key == key:
            return opt
    return None


@dataclass(frozen=True)
class PrintSettings:
    """Everything that controls page layout and how the job is printed."""

    media: MediaOption = DEFAULT_MEDIA_OPTION
    orientation: str = "portrait"
    pages_per_side: int = 1
    sides: str = "simplex"
    binding: str = "long"

    def __post_init__(self) -> None:
        if self.orientation not in ORIENTATIONS:
            raise ValueError(f"Unsupported orientation: {self.orientation!r}")
        if not (MIN_PAGES_PER_SIDE <= self.pages_per_side <= MAX_PAGES_PER_SIDE):
            raise ValueError(
                f"Pages per side must be between {MIN_PAGES_PER_SIDE} "
                f"and {MAX_PAGES_PER_SIDE}"
            )
        if self.sides not in SIDES_MODES:
            raise ValueError(f"Unsupported sides mode: {self.sides!r}")
        if self.binding not in BINDINGS:
            raise ValueError(f"Unsupported duplex binding: {self.binding!r}")

    @property
    def is_duplex(self) -> bool:
        return self.sides == "duplex"

    @property
    def page_width_mm(self) -> float:
        if self.orientation == "landscape":
            return self.media.height_mm
        return self.media.width_mm

    @property
    def page_height_mm(self) -> float:
        if self.orientation == "landscape":
            return self.media.width_mm
        return self.media.height_mm

    @property
    def page_width_pt(self) -> float:
        return self.page_width_mm * MM_TO_PT

    @property
    def page_height_pt(self) -> float:
        return self.page_height_mm * MM_TO_PT

    @property
    def grid(self) -> tuple[int, int]:
        """Return ``(rows, cols)`` for the selected pages-per-side layout."""

        return grid_for(self.pages_per_side, self.orientation)

    @property
    def rows(self) -> int:
        return self.grid[0]

    @property
    def cols(self) -> int:
        return self.grid[1]

    @property
    def capacity(self) -> int:
        return self.rows * self.cols

    @property
    def margin_mm(self) -> float:
        short_side = min(self.media.width_mm, self.media.height_mm)
        return min(8.0, max(3.0, 0.025 * short_side))

    @property
    def gap_mm(self) -> float:
        return max(1.5, 0.35 * self.margin_mm)

    def cells(self) -> list["Cell"]:
        """Grid cells in points, row-major, origin at the top-left."""

        return grid_cells(
            self.page_width_pt,
            self.page_height_pt,
            self.rows,
            self.cols,
            self.margin_mm * MM_TO_PT,
            self.gap_mm * MM_TO_PT,
        )


def grid_for(pages_per_side: int, orientation: str) -> tuple[int, int]:
    """Choose a readable N-up grid for an orientation.

    Portrait output stacks pages in rows (2-up and 3-up become landscape
    cells), while landscape output places them in columns (portrait cells),
    which is the classic handout layout. 4-up is a 2×2 grid either way.
    """

    if orientation not in ORIENTATIONS:
        raise ValueError(f"Unsupported orientation: {orientation!r}")
    if not (MIN_PAGES_PER_SIDE <= pages_per_side <= MAX_PAGES_PER_SIDE):
        raise ValueError(f"Unsupported pages per side: {pages_per_side!r}")
    if pages_per_side == 1:
        return (1, 1)
    if pages_per_side == 4:
        return (2, 2)
    if orientation == "portrait":
        return (pages_per_side, 1)
    return (1, pages_per_side)


@dataclass(frozen=True)
class Cell:
    index: int
    x: float
    y: float
    width: float
    height: float


def grid_cells(
    page_width: float,
    page_height: float,
    rows: int,
    cols: int,
    margin: float,
    gap: float,
) -> list[Cell]:
    """Compute equal-sized cells, row-major, with a top-left origin."""

    usable_w = page_width - 2 * margin - (cols - 1) * gap
    usable_h = page_height - 2 * margin - (rows - 1) * gap
    cell_w = usable_w / cols
    cell_h = usable_h / rows
    cells: list[Cell] = []
    for row in range(rows):
        for col in range(cols):
            cells.append(
                Cell(
                    index=row * cols + col,
                    x=margin + col * (cell_w + gap),
                    y=margin + row * (cell_h + gap),
                    width=cell_w,
                    height=cell_h,
                )
            )
    return cells


def content_rotation(
    source_w: float, source_h: float, cell_w: float, cell_h: float
) -> int:
    """Return 90 when a source page should be rotated to match a cell.

    Pages are rotated only when their orientation (landscape vs portrait)
    differs from the cell's orientation. Square pages are never rotated.
    Positive 90 means counter-clockwise in PDF coordinates.
    """

    source_landscape = source_w > source_h
    cell_landscape = cell_w > cell_h
    if source_landscape != cell_landscape and source_w != source_h and cell_w != cell_h:
        return 90
    return 0


def oriented_size(source_w: float, source_h: float, rotation: int) -> tuple[float, float]:
    """Dimensions of a source page after a 0/90/180/270 degree rotation."""

    if rotation % 180 == 90:
        return source_h, source_w
    return source_w, source_h


def fit_rotated(
    source_w: float,
    source_h: float,
    rotation: int,
    box_w: float,
    box_h: float,
) -> tuple[float, float, float, float]:
    """Fit a (possibly rotated) page inside a box, preserving aspect ratio.

    Returns ``(draw_w, draw_h, offset_x, offset_y)`` where the offsets centre
    the fitted drawing inside the box (origin top-left).
    """

    if source_w <= 0 or source_h <= 0:
        return 0.0, 0.0, 0.0, 0.0
    oriented_w, oriented_h = oriented_size(source_w, source_h, rotation)
    scale = min(box_w / oriented_w, box_h / oriented_h)
    draw_w = oriented_w * scale
    draw_h = oriented_h * scale
    return (
        draw_w,
        draw_h,
        (box_w - draw_w) / 2.0,
        (box_h - draw_h) / 2.0,
    )


def fit_image(
    image_w: float, image_h: float, box_x: float, box_y: float, box_w: float, box_h: float
) -> tuple[float, float, float, float]:
    """Compatibility helper: fit inside a box and centre it."""

    draw_w, draw_h, off_x, off_y = fit_rotated(image_w, image_h, 0, box_w, box_h)
    return box_x + off_x, box_y + off_y, draw_w, draw_h


# ---------------------------------------------------------------------------
# Multi-PDF print planning
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Slot:
    """One source page placed on a side."""

    file_index: int
    page_index: int  # zero-based page number inside its PDF


@dataclass(frozen=True)
class OutputSide:
    """One side of a physical sheet (or one page when simplex)."""

    index: int
    slots: tuple[Slot | None, ...]  # row-major, length == grid capacity
    blank_separator: bool = False

    @property
    def content_slots(self) -> list[Slot]:
        return [slot for slot in self.slots if slot is not None]

    @property
    def is_empty(self) -> bool:
        return all(slot is None for slot in self.slots)


@dataclass(frozen=True)
class FilePlan:
    """Where one PDF's pages landed in the output side list."""

    file_index: int
    page_count: int
    side_indices: tuple[int, ...]
    start_sheet: int  # 1-based physical sheet number
    start_side: str  # "front", "back" or "page"
    page_range: tuple[int, int] | None = None  # inclusive 1-based range, None = all


@dataclass(frozen=True)
class PrintPlan:
    settings: PrintSettings
    sides: tuple[OutputSide, ...]
    files: tuple[FilePlan, ...]
    source_pages: int
    blank_sides: int

    @property
    def total_sides(self) -> int:
        return len(self.sides)

    @property
    def sheets(self) -> int:
        if self.settings.is_duplex:
            return math.ceil(len(self.sides) / 2)
        return len(self.sides)

    def side_position_text(self, side_index: int) -> str:
        """Human label such as ``Sheet 2 of 4 · Front`` or ``Page 3 of 5``."""

        if self.settings.is_duplex:
            sheet = side_index // 2 + 1
            face = "Front" if side_index % 2 == 0 else "Back"
            return f"Sheet {sheet} of {self.sheets} · {face}"
        return f"Page {side_index + 1} of {self.sheets}"


def validate_page_range(first: int, last: int, page_count: int) -> tuple[int, int]:
    """Validate an inclusive 1-based page range for a PDF of ``page_count`` pages."""

    if page_count <= 0:
        raise ValueError("Every PDF must have at least one page")
    if (
        isinstance(first, bool)
        or isinstance(last, bool)
        or not isinstance(first, int)
        or not isinstance(last, int)
    ):
        raise ValueError("Page numbers must be whole numbers")
    if first < 1 or last < 1:
        raise ValueError("Page numbers must be at least 1")
    if first > last:
        raise ValueError("The first page must not be after the last page")
    if last > page_count:
        raise ValueError(
            f"Page range ends after the PDF's last page ({page_count})"
        )
    return (first, last)


def build_plan(
    page_counts: Sequence[int],
    settings: PrintSettings,
    page_ranges: Sequence[tuple[int, int] | None] | None = None,
) -> PrintPlan:
    """Lay out every PDF on the grid, keeping each PDF on fresh page(s).

    * Every PDF starts at the beginning of a new side — leftover N-up slots
      on the previous PDF's last side stay blank, and the next PDF never
      shares a side with the previous one.
    * With duplex enabled, every PDF starts on the *front* of a fresh sheet:
      if a PDF before another one occupies an odd number of sides, a blank
      back side is inserted so the next PDF still begins on a front side.
    * ``page_ranges`` optionally supplies an inclusive 1-based ``(first, last)``
      range per PDF (or ``None`` for all pages). Slot page indices always stay
      zero-based indices into the original source PDF, and ``FilePlan.page_count``
      remains the source page count so composition can still validate the file.
    """

    if page_ranges is not None and len(page_ranges) != len(page_counts):
        raise ValueError("Page ranges must match the selected PDFs")

    capacity = settings.capacity
    sides: list[OutputSide] = []
    files: list[FilePlan] = []
    source_pages = 0
    blank_sides = 0

    for file_index, count in enumerate(page_counts):
        if count <= 0:
            raise ValueError("Every PDF must have at least one page")

        requested_range = (
            page_ranges[file_index] if page_ranges is not None else None
        )
        if requested_range is None:
            first_page = 1
            last_page = count
            stored_range: tuple[int, int] | None = None
        else:
            try:
                first_page, last_page = requested_range
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    "A page range must be a (first, last) pair"
                ) from exc
            first_page, last_page = validate_page_range(
                first_page, last_page, count
            )
            stored_range = (first_page, last_page)

        source_pages += last_page - first_page + 1
        start_index = len(sides)
        file_side_indices: list[int] = []

        # Slot.page_index stays the zero-based index into the source PDF.
        range_start = first_page - 1
        range_end = last_page  # exclusive
        for start_page in range(range_start, range_end, capacity):
            page_indices = range(
                start_page, min(range_end, start_page + capacity)
            )
            slots: list[Slot | None] = [
                Slot(file_index, page) for page in page_indices
            ]
            slots.extend([None] * (capacity - len(slots)))
            file_side_indices.append(len(sides))
            sides.append(OutputSide(index=len(sides), slots=tuple(slots)))

        has_next_file = file_index < len(page_counts) - 1
        if settings.is_duplex and has_next_file and len(file_side_indices) % 2 == 1:
            # Pad the unused back side so the next PDF starts on a new front.
            sides.append(
                OutputSide(
                    index=len(sides),
                    slots=(None,) * capacity,
                    blank_separator=True,
                )
            )
            blank_sides += 1

        if settings.is_duplex:
            start_sheet = start_index // 2 + 1
            start_side = "front" if start_index % 2 == 0 else "back"
        else:
            start_sheet = start_index + 1
            start_side = "page"
        files.append(
            FilePlan(
                file_index=file_index,
                page_count=count,
                side_indices=tuple(file_side_indices),
                start_sheet=start_sheet,
                start_side=start_side,
                page_range=stored_range,
            )
        )

    return PrintPlan(
        settings=settings,
        sides=tuple(sides),
        files=tuple(files),
        source_pages=source_pages,
        blank_sides=blank_sides,
    )


def natural_sort_key(text: str) -> list:
    """Sort ``doc_2.pdf`` before ``doc_10.pdf`` regardless of case."""

    return [int(part) if part.isdigit() else part.casefold() for part in re.split(r"(\d+)", text)]


def document_sort_key(path: str) -> list:
    return natural_sort_key(os.path.basename(path))
