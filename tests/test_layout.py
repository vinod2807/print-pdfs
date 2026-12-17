"""Tests for paper sizes, N-up geometry and multi-file print planning."""

from __future__ import annotations

import unittest

from printpdfs.layout import (
    DEFAULT_COPIES,
    DEFAULT_MEDIA_OPTION,
    MAX_COPIES,
    MIN_COPIES,
    PDF_MEDIA_OPTIONS,
    Cell,
    PrintSettings,
    all_media_options,
    build_plan,
    content_rotation,
    default_media_key,
    document_sort_key,
    fit_rotated,
    grid_cells,
    grid_for,
    media_option_for_key,
    natural_sort_key,
    options_from_ppd_values,
    oriented_size,
    validate_copies,
    validate_page_range,
)


def a4() -> object:
    option = media_option_for_key(all_media_options(), "A4")
    assert option is not None
    return option


class MediaOptionsTests(unittest.TestCase):
    def test_virtual_pdf_sizes_exclude_borderless_variants(self) -> None:
        keys = [option.key for option in PDF_MEDIA_OPTIONS]
        self.assertEqual(keys[0], "A4")
        self.assertIn("Letter", keys)
        self.assertIn("A3", keys)
        self.assertNotIn("4x6.Borderless", keys)
        self.assertNotIn("5x7.Borderless", keys)
        self.assertEqual(DEFAULT_MEDIA_OPTION.key, "A4")

    def test_media_option_for_key(self) -> None:
        self.assertEqual(media_option_for_key(all_media_options(), "A5").key, "A5")
        self.assertIsNone(media_option_for_key(all_media_options(), "B5"))

    def test_options_from_ppd_values_maps_aliases_and_keeps_ppd_spelling(self) -> None:
        options = options_from_ppd_values(
            [
                "Letter",
                "ISO_A4_210x297mm",
                "A4",
                "Custom.Wide",
                "na_legal_8.5x14in",
                "",
                "4x6.Borderless",
            ]
        )
        self.assertEqual(
            [option.key for option in options], ["A4", "Letter", "Legal", "4x6.Borderless"]
        )
        self.assertEqual(options[0].value, "ISO_A4_210x297mm")
        self.assertEqual(options[2].value, "na_legal_8.5x14in")
        self.assertTrue(options[0].label.startswith("A4 ·"))

    def test_options_from_ppd_values_deduplicates_metric_sizes(self) -> None:
        options = options_from_ppd_values(["A4", "iso_a4_210x297mm", "A4"])
        self.assertEqual(len(options), 1)
        self.assertEqual(options[0].value, "A4")

    def test_default_media_key(self) -> None:
        options = options_from_ppd_values(["Letter", "A4"])
        self.assertEqual(default_media_key("Letter", options), "Letter")
        self.assertEqual(default_media_key("ISO_A4_210x297mm", options), "A4")
        self.assertEqual(default_media_key("B5", options), "A4")
        only_letter = options_from_ppd_values(["Letter"])
        self.assertEqual(default_media_key("B5", only_letter), "Letter")
        self.assertEqual(default_media_key(None, []), "A4")


class CopiesValidationTests(unittest.TestCase):
    def test_defaults_and_valid_range(self) -> None:
        self.assertEqual(DEFAULT_COPIES, 1)
        self.assertEqual(validate_copies(MIN_COPIES), 1)
        self.assertEqual(validate_copies(MAX_COPIES), 99)
        self.assertEqual(validate_copies(5), 5)

    def test_invalid_values_are_rejected(self) -> None:
        for value in (0, 100, -1, True, False, 1.5, "2", None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_copies(value)


class PrintSettingsTests(unittest.TestCase):
    def test_defaults(self) -> None:
        settings = PrintSettings()
        self.assertEqual(settings.orientation, "portrait")
        self.assertEqual(settings.pages_per_side, 1)
        self.assertEqual(settings.sides, "simplex")
        self.assertEqual(settings.binding, "long")
        self.assertFalse(settings.is_duplex)
        self.assertEqual(settings.grid, (1, 1))
        self.assertEqual(settings.capacity, 1)

    def test_orientation_swaps_page_dimensions(self) -> None:
        portrait = PrintSettings(media=a4(), orientation="portrait")
        landscape = PrintSettings(media=a4(), orientation="landscape")
        self.assertAlmostEqual(portrait.page_width_mm, 210.0)
        self.assertAlmostEqual(portrait.page_height_mm, 297.0)
        self.assertAlmostEqual(landscape.page_width_mm, 297.0)
        self.assertAlmostEqual(landscape.page_height_mm, 210.0)
        self.assertAlmostEqual(portrait.page_width_pt, 210.0 * 72.0 / 25.4)

    def test_validation(self) -> None:
        for kwargs in (
            {"orientation": "sideways"},
            {"pages_per_side": 0},
            {"pages_per_side": 5},
            {"sides": "tumble"},
            {"binding": "middle"},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                PrintSettings(**kwargs)

    def test_cells_are_row_major_and_inside_the_page(self) -> None:
        settings = PrintSettings(media=a4(), pages_per_side=4)
        cells = settings.cells()
        self.assertEqual(len(cells), 4)
        self.assertEqual([cell.index for cell in cells], [0, 1, 2, 3])
        for cell in cells:
            self.assertGreater(cell.width, 0)
            self.assertGreater(cell.height, 0)
            self.assertGreaterEqual(cell.x, settings.margin_mm * 72.0 / 25.4)
            self.assertGreaterEqual(cell.y, settings.margin_mm * 72.0 / 25.4)
            self.assertLessEqual(
                cell.x + cell.width,
                settings.page_width_pt - settings.margin_mm * 72.0 / 25.4 + 1e-6,
            )
            self.assertLessEqual(
                cell.y + cell.height,
                settings.page_height_pt - settings.margin_mm * 72.0 / 25.4 + 1e-6,
            )


class GridTests(unittest.TestCase):
    def test_grid_for(self) -> None:
        self.assertEqual(grid_for(1, "portrait"), (1, 1))
        self.assertEqual(grid_for(1, "landscape"), (1, 1))
        self.assertEqual(grid_for(2, "portrait"), (2, 1))
        self.assertEqual(grid_for(2, "landscape"), (1, 2))
        self.assertEqual(grid_for(3, "portrait"), (3, 1))
        self.assertEqual(grid_for(3, "landscape"), (1, 3))
        self.assertEqual(grid_for(4, "portrait"), (2, 2))
        self.assertEqual(grid_for(4, "landscape"), (2, 2))
        with self.assertRaises(ValueError):
            grid_for(0, "portrait")
        with self.assertRaises(ValueError):
            grid_for(2, "diagonal")

    def test_grid_cells_positions(self) -> None:
        cells = grid_cells(100.0, 200.0, 2, 1, margin=10.0, gap=5.0)
        self.assertEqual(len(cells), 2)
        self.assertAlmostEqual(cells[0].x, 10.0)
        self.assertAlmostEqual(cells[0].y, 10.0)
        self.assertAlmostEqual(cells[0].width, 80.0)
        self.assertAlmostEqual(cells[0].height, 87.5)
        self.assertAlmostEqual(cells[1].y, 102.5)
        self.assertAlmostEqual(cells[1].index, 1)

    def test_content_rotation(self) -> None:
        self.assertEqual(content_rotation(200, 100, 100, 200), 90)
        self.assertEqual(content_rotation(100, 200, 200, 100), 90)
        self.assertEqual(content_rotation(200, 100, 200, 100), 0)
        self.assertEqual(content_rotation(100, 200, 100, 200), 0)
        self.assertEqual(content_rotation(100, 100, 200, 100), 0)

    def test_oriented_size(self) -> None:
        self.assertEqual(oriented_size(100, 200, 0), (100, 200))
        self.assertEqual(oriented_size(100, 200, 90), (200, 100))
        self.assertEqual(oriented_size(100, 200, 270), (200, 100))
        self.assertEqual(oriented_size(100, 200, 180), (100, 200))

    def test_fit_rotated(self) -> None:
        draw_w, draw_h, off_x, off_y = fit_rotated(100, 200, 90, 400, 400)
        self.assertAlmostEqual(draw_w, 400)
        self.assertAlmostEqual(draw_h, 200)
        self.assertAlmostEqual(off_x, 0)
        self.assertAlmostEqual(off_y, 100)
        self.assertEqual(fit_rotated(0, 200, 0, 400, 400), (0.0, 0.0, 0.0, 0.0))


class PlanTests(unittest.TestCase):
    def test_simplex_each_pdf_starts_on_a_fresh_page(self) -> None:
        settings = PrintSettings(media=a4(), pages_per_side=2)
        plan = build_plan([3, 1, 2], settings)
        self.assertEqual(plan.source_pages, 6)
        self.assertEqual(plan.total_sides, 4)
        self.assertEqual(plan.sheets, 4)
        self.assertEqual(plan.blank_sides, 0)
        self.assertEqual(
            [file.side_indices for file in plan.files], [(0, 1), (2,), (3,)]
        )
        # File 0 uses both cells on its first side, then one cell on side 2.
        self.assertEqual(
            [slot.page_index if slot else None for slot in plan.sides[1].slots],
            [2, None],
        )
        # File 1 never shares a side with file 0.
        self.assertEqual(plan.sides[2].slots[0].file_index, 1)
        self.assertIsNone(plan.sides[2].slots[1])
        self.assertEqual(plan.files[1].start_sheet, 3)
        self.assertEqual(plan.files[1].start_side, "page")

    def test_duplex_inserts_blank_back_side_between_odd_files(self) -> None:
        settings = PrintSettings(media=a4(), pages_per_side=1, sides="duplex")
        plan = build_plan([1, 1], settings)
        self.assertEqual(plan.total_sides, 3)
        self.assertEqual(plan.sheets, 2)
        self.assertEqual(plan.blank_sides, 1)
        self.assertTrue(plan.sides[1].blank_separator)
        self.assertTrue(plan.sides[1].is_empty)
        self.assertEqual(plan.files[1].side_indices, (2,))
        self.assertEqual(plan.files[1].start_sheet, 2)
        self.assertEqual(plan.files[1].start_side, "front")
        self.assertEqual(plan.side_position_text(0), "Sheet 1 of 2 · Front")
        self.assertEqual(plan.side_position_text(1), "Sheet 1 of 2 · Back")
        self.assertEqual(plan.side_position_text(2), "Sheet 2 of 2 · Front")

    def test_duplex_does_not_pad_after_the_last_file(self) -> None:
        settings = PrintSettings(media=a4(), pages_per_side=1, sides="duplex")
        plan = build_plan([1], settings)
        self.assertEqual(plan.total_sides, 1)
        self.assertEqual(plan.blank_sides, 0)

    def test_duplex_even_file_needs_no_separator(self) -> None:
        settings = PrintSettings(media=a4(), pages_per_side=2, sides="duplex")
        plan = build_plan([4, 2], settings)
        self.assertEqual(plan.total_sides, 3)
        self.assertEqual(plan.blank_sides, 0)
        self.assertEqual([file.side_indices for file in plan.files], [(0, 1), (2,)])
        self.assertEqual(plan.files[1].start_side, "front")
        self.assertEqual(plan.side_position_text(2), "Sheet 2 of 2 · Front")

    def test_duplex_two_up_odd_file_gets_separator(self) -> None:
        settings = PrintSettings(media=a4(), pages_per_side=2, sides="duplex")
        plan = build_plan([2, 2], settings)
        self.assertEqual(plan.total_sides, 3)
        self.assertTrue(plan.sides[1].blank_separator)
        self.assertEqual(plan.files[1].side_indices, (2,))

    def test_three_and_four_up_capacity(self) -> None:
        for pages_per_side, expected in ((3, 3), (4, 4)):
            settings = PrintSettings(media=a4(), pages_per_side=pages_per_side)
            plan = build_plan([5], settings)
            self.assertEqual(plan.total_sides, 2)
            self.assertEqual(len(plan.sides[0].slots), expected)
            self.assertEqual(len(plan.sides[1].content_slots), 5 - expected)

    def test_empty_input(self) -> None:
        plan = build_plan([], PrintSettings())
        self.assertEqual(plan.total_sides, 0)
        self.assertEqual(plan.sheets, 0)
        self.assertEqual(plan.files, ())

    def test_zero_page_pdf_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            build_plan([2, 0], PrintSettings())

    def test_simplex_position_text(self) -> None:
        plan = build_plan([3], PrintSettings(pages_per_side=1))
        self.assertEqual(plan.side_position_text(0), "Page 1 of 3")
        self.assertEqual(plan.side_position_text(2), "Page 3 of 3")

    def test_page_range_uses_original_page_indices_and_keeps_source_count(self) -> None:
        settings = PrintSettings(media=a4(), pages_per_side=2)
        plan = build_plan([10], settings, page_ranges=[(3, 7)])
        self.assertEqual(plan.source_pages, 5)
        self.assertEqual(plan.total_sides, 3)
        self.assertEqual(plan.files[0].page_count, 10)
        self.assertEqual(plan.files[0].page_range, (3, 7))
        self.assertEqual(plan.files[0].side_indices, (0, 1, 2))
        self.assertEqual(
            [
                [slot.page_index if slot else None for slot in side.slots]
                for side in plan.sides
            ],
            [[2, 3], [4, 5], [6, None]],
        )

    def test_page_ranges_apply_per_pdf_with_their_own_page_counts(self) -> None:
        settings = PrintSettings(media=a4(), pages_per_side=2, sides="duplex")
        plan = build_plan([6, 5], settings, page_ranges=[(2, 3), (4, 5)])
        self.assertEqual(plan.source_pages, 4)
        self.assertEqual(plan.total_sides, 3)
        self.assertEqual(plan.blank_sides, 1)
        self.assertEqual(
            [file.page_range for file in plan.files], [(2, 3), (4, 5)]
        )
        self.assertEqual(
            [file.page_count for file in plan.files], [6, 5]
        )
        self.assertEqual([file.side_indices for file in plan.files], [(0,), (2,)])
        self.assertTrue(plan.sides[1].blank_separator)
        self.assertEqual(
            [
                [slot.page_index if slot else None for slot in side.slots]
                for side in plan.sides
            ],
            [[1, 2], [None, None], [3, 4]],
        )
        self.assertEqual(plan.files[1].start_sheet, 2)
        self.assertEqual(plan.files[1].start_side, "front")

    def test_none_page_range_means_all_pages(self) -> None:
        plan = build_plan([3], PrintSettings(), page_ranges=[None])
        self.assertEqual(plan.source_pages, 3)
        self.assertIsNone(plan.files[0].page_range)
        self.assertEqual(
            [slot.page_index for slot in plan.sides[0].slots if slot], [0]
        )

    def test_page_range_validation(self) -> None:
        self.assertEqual(validate_page_range(2, 4, 5), (2, 4))
        for args in (
            (0, 2, 5),
            (3, 2, 5),
            (1, 6, 5),
            (True, 2, 5),
            (1, 2.0, 5),
            (1, 2, 0),
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                validate_page_range(*args)

        settings = PrintSettings()
        with self.assertRaises(ValueError):
            build_plan([3, 3], settings, page_ranges=[(1, 2)])
        with self.assertRaises(ValueError):
            build_plan([3], settings, page_ranges=[(1, 4)])
        with self.assertRaises(ValueError):
            build_plan([3], settings, page_ranges=[(1, 2, 3)])
        empty = build_plan([], settings, page_ranges=[])
        self.assertEqual(empty.total_sides, 0)


class SortingTests(unittest.TestCase):
    def test_natural_sort_key(self) -> None:
        names = ["doc_10.pdf", "Doc_2.pdf", "doc_1.pdf", "apple.pdf"]
        self.assertEqual(
            sorted(names, key=natural_sort_key),
            ["apple.pdf", "doc_1.pdf", "Doc_2.pdf", "doc_10.pdf"],
        )

    def test_document_sort_key_uses_the_file_name(self) -> None:
        self.assertLess(
            document_sort_key("/a/scan_2.pdf"),
            document_sort_key("/b/scan_10.pdf"),
        )


if __name__ == "__main__":
    unittest.main()
