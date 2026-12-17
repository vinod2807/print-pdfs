"""Tests for vector N-up PDF composition."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest

from pypdf import PdfReader

from printpdfs.compose import PdfComposeError, build_output_pdf, placement_transform
from printpdfs.layout import (
    PrintSettings,
    all_media_options,
    build_plan,
    media_option_for_key,
)
from printpdfs.pdfutil import PdfLoadError

from pdf_fixtures import (
    HAVE_REPORTLAB,
    make_blank_pdf,
    make_solid_pdf,
    make_split_pdf,
)

try:
    from PIL import Image

    HAVE_PIL = True
except Exception:  # pragma: no cover
    HAVE_PIL = False

PDFTOPPM = shutil.which("pdftoppm")
CAN_RENDER = bool(HAVE_REPORTLAB and HAVE_PIL and PDFTOPPM)

MM_TO_PT = 72.0 / 25.4
A4_W = 210.0 * MM_TO_PT
A4_H = 297.0 * MM_TO_PT


def settings_for(
    *,
    orientation: str = "portrait",
    pages_per_side: int = 1,
    sides: str = "simplex",
    binding: str = "long",
    media: str = "A4",
) -> PrintSettings:
    option = media_option_for_key(all_media_options(), media)
    assert option is not None
    return PrintSettings(
        media=option,
        orientation=orientation,
        pages_per_side=pages_per_side,
        sides=sides,
        binding=binding,
    )


def render_page(pdf_path: str, page_index: int, folder: str):
    prefix = os.path.join(folder, f"render-{page_index}")
    result = subprocess.run(
        [
            PDFTOPPM,
            "-png",
            "-singlefile",
            "-r",
            "36",
            "-f",
            str(page_index + 1),
            "-l",
            str(page_index + 1),
            pdf_path,
            prefix,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode("utf-8", "replace"))
    return Image.open(prefix + ".png").convert("RGB")


def pixel(image, fx: float, fy: float) -> tuple[int, int, int]:
    x = max(0, min(image.width - 1, int(image.width * fx)))
    y = max(0, min(image.height - 1, int(image.height * fy)))
    return image.getpixel((x, y))


def assert_close_color(
    test: unittest.TestCase,
    actual: tuple[int, int, int],
    expected: tuple[int, int, int],
    tolerance: int = 40,
) -> None:
    for channel_a, channel_e in zip(actual, expected):
        test.assertLessEqual(
            abs(channel_a - channel_e),
            tolerance,
            f"colour {actual} is not close to {expected}",
        )


RED = (217, 38, 38)
BLUE = (38, 64, 217)
GREEN = (38, 140, 60)
WHITE = (255, 255, 255)


class ComposeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp(prefix="print-pdfs-compose-")
        self.source_dir = os.path.join(self.temp_dir, "sources")
        self.output_dir = os.path.join(self.temp_dir, "out")
        os.mkdir(self.source_dir)
        os.mkdir(self.output_dir)

    def tearDown(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def path(self, name: str) -> str:
        return os.path.join(self.source_dir, name)

    def out(self, name: str = "out.pdf") -> str:
        return os.path.join(self.output_dir, name)

    # ----------------------------------------------------------- structure

    def test_multifile_page_count_size_and_metadata(self) -> None:
        first = self.path("first.pdf")
        second = self.path("second.pdf")
        make_blank_pdf(first, [(595.0, 842.0), (595.0, 842.0)])
        make_blank_pdf(second, [(595.0, 842.0)])
        settings = settings_for()
        plan = build_plan([2, 1], settings)
        destination = self.out()
        progress: list[tuple[int, int]] = []
        sides = build_output_pdf(
            [first, second],
            destination,
            settings,
            plan,
            title="Two documents",
            progress=lambda done, total: progress.append((done, total)),
        )
        self.assertEqual(sides, 3)
        self.assertEqual(progress, [(1, 3), (2, 3), (3, 3)])

        reader = PdfReader(destination)
        try:
            self.assertEqual(len(reader.pages), 3)
            for page in reader.pages:
                self.assertAlmostEqual(float(page.mediabox.width), A4_W, places=1)
                self.assertAlmostEqual(float(page.mediabox.height), A4_H, places=1)
            metadata = reader.metadata
            self.assertEqual(metadata.get("/Title"), "Two documents")
            self.assertEqual(metadata.get("/Author"), "Print PDFs")
            subject = metadata.get("/Subject", "")
            self.assertIn("2 PDF(s)", subject)
            self.assertIn("simplex", subject)
        finally:
            reader.close()

    def test_landscape_paper_and_two_up_produce_landscape_page(self) -> None:
        source = self.path("doc.pdf")
        make_blank_pdf(source, [(300.6543, 200.0), (300.6543, 200.0)])
        settings = settings_for(orientation="landscape", pages_per_side=2)
        plan = build_plan([2], settings)
        destination = self.out()
        self.assertEqual(plan.total_sides, 1)
        build_output_pdf([source], destination, settings, plan)
        reader = PdfReader(destination)
        try:
            self.assertEqual(len(reader.pages), 1)
            self.assertAlmostEqual(float(reader.pages[0].mediabox.width), A4_H, places=1)
            self.assertAlmostEqual(float(reader.pages[0].mediabox.height), A4_W, places=1)
        finally:
            reader.close()

    def test_duplex_subject_and_blank_separator_page_count(self) -> None:
        first = self.path("a.pdf")
        second = self.path("b.pdf")
        make_blank_pdf(first, [(595.0, 842.0)])
        make_blank_pdf(second, [(595.0, 842.0)])
        settings = settings_for(sides="duplex", binding="short")
        plan = build_plan([1, 1], settings)
        self.assertEqual(plan.total_sides, 3)
        destination = self.out()
        build_output_pdf([first, second], destination, settings, plan)
        reader = PdfReader(destination)
        try:
            self.assertEqual(len(reader.pages), 3)
            subject = reader.metadata.get("/Subject", "")
            self.assertIn("duplex short edge", subject)
        finally:
            reader.close()

    def test_copies_repeat_the_complete_output_sequence(self) -> None:
        source = self.path("copies.pdf")
        make_blank_pdf(source, [(595.0, 842.0), (595.0, 842.0)])
        settings = settings_for(sides="duplex")
        plan = build_plan([2], settings)
        destination = self.out()
        progress: list[tuple[int, int]] = []
        sides = build_output_pdf(
            [source],
            destination,
            settings,
            plan,
            title="With copies",
            progress=lambda done, total: progress.append((done, total)),
            copies=3,
        )
        self.assertEqual(sides, 6)
        self.assertEqual(progress, [(index, 6) for index in range(1, 7)])
        reader = PdfReader(destination)
        try:
            self.assertEqual(len(reader.pages), 6)
            self.assertIn("3 copies", reader.metadata.get("/Subject", ""))
        finally:
            reader.close()

    def test_page_ranges_compose_only_selected_pages_for_each_pdf(self) -> None:
        first = self.path("first-range.pdf")
        second = self.path("second-range.pdf")
        make_blank_pdf(
            first, [(595.0, 842.0)] * 3
        )
        make_blank_pdf(second, [(595.0, 842.0)] * 4)
        settings = settings_for(pages_per_side=2)
        plan = build_plan([3, 4], settings, page_ranges=[(2, 3), (4, 4)])
        destination = self.out("ranges.pdf")
        sides = build_output_pdf(
            [first, second], destination, settings, plan
        )
        self.assertEqual(sides, 2)
        reader = PdfReader(destination)
        try:
            self.assertEqual(len(reader.pages), 2)
            subject = reader.metadata.get("/Subject", "")
            self.assertIn("page ranges: 2-3/3, 4-4/4", subject)
        finally:
            reader.close()

    def test_page_range_still_validates_original_source_page_count(self) -> None:
        source = self.path("short.pdf")
        make_blank_pdf(source, [(595.0, 842.0)] * 2)
        settings = settings_for()
        plan = build_plan([3], settings, page_ranges=[(2, 2)])
        destination = self.out("mismatch.pdf")
        with self.assertRaises(PdfComposeError) as ctx:
            build_output_pdf([source], destination, settings, plan)
        self.assertIn("changed since it was opened", str(ctx.exception))
        self.assertFalse(os.path.exists(destination))

    def test_invalid_copies_are_rejected_without_output(self) -> None:
        source = self.path("bad-copies.pdf")
        make_blank_pdf(source, [(595.0, 842.0)])
        settings = settings_for()
        plan = build_plan([1], settings)
        destination = self.out()
        for copies in (0, 100, True, "2"):
            with self.subTest(copies=copies), self.assertRaises(ValueError):
                build_output_pdf(
                    [source], destination, settings, plan, copies=copies
                )
            self.assertFalse(os.path.exists(destination))

    # ------------------------------------------------------------- atomic

    def test_changed_page_count_is_rejected_and_existing_file_kept(self) -> None:
        source = self.path("changed.pdf")
        make_blank_pdf(source, [(595.0, 842.0)])
        settings = settings_for()
        plan = build_plan([2], settings)
        destination = self.out("existing.pdf")
        with open(destination, "wb") as handle:
            handle.write(b"KEEP THIS CONTENT")

        with self.assertRaises(PdfComposeError) as ctx:
            build_output_pdf([source], destination, settings, plan)
        self.assertIn("changed since it was opened", str(ctx.exception))
        with open(destination, "rb") as handle:
            self.assertEqual(handle.read(), b"KEEP THIS CONTENT")
        leftovers = [
            name for name in os.listdir(self.output_dir) if name.startswith(".print-pdfs-")
        ]
        self.assertEqual(leftovers, [])

    def test_existing_destination_is_replaced_on_success(self) -> None:
        source = self.path("doc.pdf")
        make_blank_pdf(source, [(595.0, 842.0)])
        settings = settings_for()
        plan = build_plan([1], settings)
        destination = self.out("existing.pdf")
        with open(destination, "wb") as handle:
            handle.write(b"OLD")
        sides = build_output_pdf([source], destination, settings, plan)
        self.assertEqual(sides, 1)
        reader = PdfReader(destination)
        try:
            self.assertEqual(len(reader.pages), 1)
        finally:
            reader.close()
        leftovers = [
            name for name in os.listdir(self.output_dir) if name.startswith(".print-pdfs-")
        ]
        self.assertEqual(leftovers, [])

    def test_missing_destination_folder(self) -> None:
        source = self.path("doc.pdf")
        make_blank_pdf(source, [(595.0, 842.0)])
        settings = settings_for()
        plan = build_plan([1], settings)
        destination = os.path.join(self.temp_dir, "does-not-exist", "out.pdf")
        with self.assertRaises(OSError):
            build_output_pdf([source], destination, settings, plan)

    def test_argument_validation(self) -> None:
        source = self.path("doc.pdf")
        make_blank_pdf(source, [(595.0, 842.0)])
        settings = settings_for()
        plan = build_plan([1], settings)
        destination = self.out()

        with self.assertRaises(ValueError):
            build_output_pdf([], destination, settings, plan)
        with self.assertRaises(ValueError):
            build_output_pdf([source, source], destination, settings, plan)
        with self.assertRaises(ValueError):
            build_output_pdf(
                [source], destination, settings_for(pages_per_side=2), plan
            )
        with self.assertRaises(ValueError):
            build_output_pdf([source], destination, settings, build_plan([], settings))

    def test_bad_source_raises_load_error_and_creates_no_output(self) -> None:
        bad = self.path("bad.pdf")
        with open(bad, "wb") as handle:
            handle.write(b"not a pdf")
        settings = settings_for()
        plan = build_plan([1], settings)
        destination = self.out()
        with self.assertRaises(PdfLoadError):
            build_output_pdf([bad], destination, settings, plan)
        self.assertFalse(os.path.exists(destination))

    def test_empty_page_is_rejected(self) -> None:
        source = self.path("zero.pdf")
        make_blank_pdf(source, [(0.0, 100.0)])
        settings = settings_for()
        plan = build_plan([1], settings)
        destination = self.out()
        with self.assertRaises(PdfComposeError):
            build_output_pdf([source], destination, settings, plan)

    def test_placement_transform_centres_and_scales(self) -> None:
        transform = placement_transform(
            source_w=100.0,
            source_h=50.0,
            source_left=0.0,
            source_bottom=0.0,
            rotation=0,
            cell_x=10.0,
            cell_y_pdf=20.0,
            cell_w=200.0,
            cell_h=200.0,
        )
        # Fit 100x50 into 200x200 -> 200x100, vertically centred (+50).
        self.assertEqual(tuple(round(v, 6) for v in transform.ctm[:4]), (2.0, 0.0, 0.0, 2.0))
        self.assertAlmostEqual(transform.ctm[4], 10.0)
        self.assertAlmostEqual(transform.ctm[5], 70.0)

    def test_placement_transform_rotation_90(self) -> None:
        transform = placement_transform(
            source_w=200.0,
            source_h=100.0,
            source_left=0.0,
            source_bottom=0.0,
            rotation=90,
            cell_x=0.0,
            cell_y_pdf=0.0,
            cell_w=100.0,
            cell_h=200.0,
        )
        self.assertAlmostEqual(transform.ctm[0], 0.0)
        self.assertAlmostEqual(transform.ctm[1], 1.0)
        self.assertAlmostEqual(transform.ctm[2], -1.0)
        self.assertAlmostEqual(transform.ctm[3], 0.0)
        self.assertAlmostEqual(transform.ctm[4], 100.0)
        self.assertAlmostEqual(transform.ctm[5], 0.0)

    # --------------------------------------------------------- pixel checks

    @unittest.skipUnless(CAN_RENDER, "needs ReportLab, Pillow and pdftoppm")
    def test_blank_duplex_separator_side_is_white(self) -> None:
        first = self.path("red.pdf")
        second = self.path("blue.pdf")
        make_solid_pdf(first, [(0.85, 0.15, 0.15)])
        make_solid_pdf(second, [(0.15, 0.25, 0.85)])
        settings = settings_for(sides="duplex")
        plan = build_plan([1, 1], settings)
        destination = self.out("duplex.pdf")
        build_output_pdf([first, second], destination, settings, plan)
        self.assertEqual(plan.total_sides, 3)

        page1 = render_page(destination, 0, self.output_dir)
        page2 = render_page(destination, 1, self.output_dir)
        page3 = render_page(destination, 2, self.output_dir)
        assert_close_color(self, pixel(page1, 0.5, 0.5), RED)
        assert_close_color(self, pixel(page2, 0.5, 0.5), WHITE, tolerance=3)
        assert_close_color(self, pixel(page3, 0.5, 0.5), BLUE)

    @unittest.skipUnless(CAN_RENDER, "needs ReportLab, Pillow and pdftoppm")
    def test_page_range_renders_only_selected_source_pages_in_order(self) -> None:
        source = self.path("range-colors.pdf")
        make_solid_pdf(
            source,
            [
                (0.85, 0.15, 0.15),
                (0.15, 0.25, 0.85),
                (0.15, 0.55, 0.25),
                (0.95, 0.85, 0.20),
            ],
        )
        settings = settings_for(pages_per_side=1)
        plan = build_plan([4], settings, page_ranges=[(2, 3)])
        destination = self.out("range-colors.pdf")
        build_output_pdf([source], destination, settings, plan)
        page1 = render_page(destination, 0, self.output_dir)
        page2 = render_page(destination, 1, self.output_dir)
        assert_close_color(self, pixel(page1, 0.5, 0.5), BLUE)
        assert_close_color(self, pixel(page2, 0.5, 0.5), GREEN)

    @unittest.skipUnless(CAN_RENDER, "needs ReportLab, Pillow and pdftoppm")
    def test_two_up_portrait_stacks_pages_top_to_bottom(self) -> None:
        source = self.path("colors.pdf")
        make_solid_pdf(source, [(0.85, 0.15, 0.15), (0.15, 0.25, 0.85)])
        settings = settings_for(pages_per_side=2)
        plan = build_plan([2], settings)
        destination = self.out("two-up.pdf")
        build_output_pdf([source], destination, settings, plan)
        page = render_page(destination, 0, self.output_dir)
        assert_close_color(self, pixel(page, 0.5, 0.25), RED)
        assert_close_color(self, pixel(page, 0.5, 0.75), BLUE)

    @unittest.skipUnless(CAN_RENDER, "needs ReportLab, Pillow and pdftoppm")
    def test_landscape_three_up_places_pages_left_to_right(self) -> None:
        source = self.path("three.pdf")
        make_solid_pdf(
            source,
            [(0.85, 0.15, 0.15), (0.15, 0.25, 0.85), (0.15, 0.55, 0.25)],
        )
        settings = settings_for(orientation="landscape", pages_per_side=3)
        plan = build_plan([3], settings)
        destination = self.out("three-up.pdf")
        build_output_pdf([source], destination, settings, plan)
        page = render_page(destination, 0, self.output_dir)
        assert_close_color(self, pixel(page, 0.18, 0.5), RED)
        assert_close_color(self, pixel(page, 0.5, 0.5), BLUE)
        assert_close_color(self, pixel(page, 0.82, 0.5), GREEN)

    @unittest.skipUnless(CAN_RENDER, "needs ReportLab, Pillow and pdftoppm")
    def test_four_up_grid_order(self) -> None:
        source = self.path("four.pdf")
        make_solid_pdf(
            source,
            [
                (0.85, 0.15, 0.15),
                (0.15, 0.55, 0.25),
                (0.15, 0.25, 0.85),
                (0.95, 0.85, 0.20),
            ],
        )
        settings = settings_for(pages_per_side=4)
        plan = build_plan([4], settings)
        destination = self.out("four-up.pdf")
        build_output_pdf([source], destination, settings, plan)
        page = render_page(destination, 0, self.output_dir)
        assert_close_color(self, pixel(page, 0.3, 0.27), RED)
        assert_close_color(self, pixel(page, 0.7, 0.27), GREEN)
        assert_close_color(self, pixel(page, 0.3, 0.73), BLUE)
        assert_close_color(self, pixel(page, 0.7, 0.73), (242, 217, 51))

    @unittest.skipUnless(CAN_RENDER, "needs ReportLab, Pillow and pdftoppm")
    def test_landscape_source_into_portrait_output_rotates(self) -> None:
        source = self.path("split.pdf")
        make_split_pdf(source, 300.0, 200.0)
        settings = settings_for(orientation="portrait", pages_per_side=1)
        plan = build_plan([1], settings)
        destination = self.out("rotated.pdf")
        build_output_pdf([source], destination, settings, plan)
        page = render_page(destination, 0, self.output_dir)
        # Left (red) half rotates to the bottom; right (blue) to the top.
        assert_close_color(self, pixel(page, 0.5, 0.25), BLUE)
        assert_close_color(self, pixel(page, 0.5, 0.75), RED)

    @unittest.skipUnless(CAN_RENDER, "needs ReportLab, Pillow and pdftoppm")
    def test_landscape_source_on_landscape_paper_is_not_rotated(self) -> None:
        source = self.path("split.pdf")
        make_split_pdf(source, 300.0, 200.0)
        settings = settings_for(orientation="landscape", pages_per_side=1)
        plan = build_plan([1], settings)
        destination = self.out("unrotated.pdf")
        build_output_pdf([source], destination, settings, plan)
        page = render_page(destination, 0, self.output_dir)
        assert_close_color(self, pixel(page, 0.25, 0.5), RED)
        assert_close_color(self, pixel(page, 0.75, 0.5), BLUE)


if __name__ == "__main__":
    unittest.main()
