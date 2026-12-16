"""Tests for the command line entry point."""

from __future__ import annotations

import io
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from printpdfs import APP_NAME, __version__
from printpdfs.cli import (
    _normalise_argument,
    build_parser,
    collect_paths,
    main,
)
from printpdfs.layout import options_from_ppd_values
from printpdfs.printers import PrinterInfo


def make_printer(name: str, **overrides) -> PrinterInfo:
    media = tuple(options_from_ppd_values(["A4", "Letter"]))
    base = dict(
        name=name,
        display_name=name.replace("_", " "),
        info=f"{name} info",
        location="",
        make_model="",
        state=3,
        accepting=True,
        is_default=False,
        state_message="",
        media=media,
        default_media_key="A4",
        duplex_long=False,
        duplex_short=False,
    )
    base.update(overrides)
    return PrinterInfo(**base)


class CollectPathsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp(prefix="print-pdfs-cli-")
        self.folder = os.path.join(self.temp_dir, "folder")
        os.mkdir(self.folder)
        for name in ("doc_10.pdf", "doc_2.pdf", "notes.txt", "scan.PDF"):
            open(os.path.join(self.folder, name), "wb").close()
        sub = os.path.join(self.folder, "nested.pdf")
        os.mkdir(sub)
        open(os.path.join(sub, "inner.pdf"), "wb").close()

    def tearDown(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_folder_expansion_selects_pdfs_naturally_sorted(self) -> None:
        paths = collect_paths([self.folder])
        self.assertEqual(
            [os.path.basename(path) for path in paths],
            ["doc_2.pdf", "doc_10.pdf", "scan.PDF"],
        )
        self.assertTrue(all(os.path.isabs(path) for path in paths))

    def test_explicit_files_are_deduplicated_and_sorted(self) -> None:
        second = os.path.join(self.folder, "doc_2.pdf")
        tenth = os.path.join(self.folder, "doc_10.pdf")
        paths = collect_paths([tenth, second, tenth])
        self.assertEqual(paths, [second, tenth])

    def test_folder_and_explicit_file_are_merged_without_duplicates(self) -> None:
        paths = collect_paths(
            [self.folder, os.path.join(self.folder, "doc_10.pdf")]
        )
        self.assertEqual(len(paths), 3)
        self.assertEqual(len(set(paths)), 3)

    def test_file_uri_with_spaces_is_decoded(self) -> None:
        spaced = os.path.join(self.temp_dir, "my report.pdf")
        open(spaced, "wb").close()
        uri = "file://" + spaced.replace(" ", "%20")
        self.assertEqual(collect_paths([uri]), [spaced])

    def test_plain_arguments_keep_non_pdf_files_for_error_reporting(self) -> None:
        text = os.path.join(self.temp_dir, "notes.txt")
        open(text, "wb").close()
        missing = os.path.join(self.temp_dir, "missing.pdf")
        self.assertEqual(collect_paths([text, missing]), [missing, text])

    def test_empty_arguments(self) -> None:
        self.assertEqual(collect_paths([]), [])

    def test_tilde_is_expanded(self) -> None:
        self.assertEqual(_normalise_argument("~/x.pdf"), os.path.expanduser("~/x.pdf"))


class ParserTests(unittest.TestCase):
    def test_parser_defaults(self) -> None:
        args = build_parser().parse_args([])
        self.assertEqual(args.pdfs, [])
        self.assertFalse(args.list_printers)
        self.assertEqual(args.copies, 1)

    def test_parser_accepts_files_and_flag(self) -> None:
        args = build_parser().parse_args(["a.pdf", "b.pdf"])
        self.assertEqual(args.pdfs, ["a.pdf", "b.pdf"])
        self.assertTrue(build_parser().parse_args(["--list-printers"]).list_printers)

    def test_parser_accepts_copies_and_rejects_invalid_values(self) -> None:
        parser = build_parser()
        self.assertEqual(parser.parse_args(["--copies", "4", "a.pdf"]).copies, 4)
        self.assertEqual(parser.parse_args(["--copies", "99"]).copies, 99)
        for value in ("0", "100", "abc"):
            with self.subTest(value=value):
                error = io.StringIO()
                with redirect_stderr(error), self.assertRaises(SystemExit):
                    parser.parse_args(["--copies", value])

    def test_version_flag(self) -> None:
        output = io.StringIO()
        with redirect_stdout(output), self.assertRaises(SystemExit) as ctx:
            main(["--version"])
        self.assertEqual(ctx.exception.code, 0)
        self.assertEqual(output.getvalue().strip(), f"print-pdfs {__version__}")
        self.assertEqual(APP_NAME, "Print PDFs")


class ListPrintersTests(unittest.TestCase):
    def test_lists_printer_capabilities_and_virtual_destination(self) -> None:
        printers = [
            make_printer(
                "KONICA_MINOLTA_206",
                is_default=True,
                location="Office",
                duplex_long=True,
                duplex_short=True,
            ),
            make_printer("LONG_ONLY", duplex_long=True),
            make_printer("SHORT_ONLY", duplex_short=True),
            make_printer("EPSON_L3260"),
        ]
        output = io.StringIO()
        with mock.patch(
            "printpdfs.printers.discover_cups_printers", return_value=printers
        ):
            with redirect_stdout(output):
                code = main(["--list-printers"])
        text = output.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("* KONICA_MINOLTA_206 — Ready", text)
        self.assertIn("    KONICA_MINOLTA_206 info", text)
        self.assertIn("Sides: simplex, duplex (long edge, short edge)", text)
        self.assertIn("Sides: simplex, duplex (long edge only)", text)
        self.assertIn("Sides: simplex, duplex (short edge only)", text)
        self.assertIn("Sides: simplex only", text)
        self.assertIn("Paper sizes: A4, Letter", text)
        self.assertIn("__save_as_pdf__", text)
        self.assertIn("save the composed document to a PDF file", text)

    def test_no_printers(self) -> None:
        output = io.StringIO()
        with mock.patch("printpdfs.printers.discover_cups_printers", return_value=[]):
            with redirect_stdout(output):
                code = main(["--list-printers"])
        self.assertEqual(code, 0)
        self.assertIn("No printers are configured in CUPS.", output.getvalue())

    def test_discovery_error_returns_nonzero(self) -> None:
        output = io.StringIO()
        error = io.StringIO()
        with mock.patch(
            "printpdfs.printers.discover_cups_printers",
            side_effect=RuntimeError("CUPS is not running"),
        ):
            with redirect_stdout(output), redirect_stderr(error):
                code = main(["--list-printers"])
        self.assertEqual(code, 1)
        self.assertIn("Could not query printers: CUPS is not running", error.getvalue())


if __name__ == "__main__":
    unittest.main()
