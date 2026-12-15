"""Tests for PDF metadata loading and error reporting."""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
import unittest

from pypdf import PdfWriter
from pypdf.errors import FileNotDecryptedError, PdfReadError

import printpdfs.pdfutil as pdfutil
from printpdfs.pdfutil import (
    PdfDocument,
    PdfLoadError,
    load_pdf_document,
    open_pdf_reader,
    page_effective_size,
    pdf_page_count,
)

from pdf_fixtures import make_blank_pdf, make_rotated_pdf, write_bytes

# pypdf logs recoverable warnings for deliberately broken fixtures.
logging.getLogger("pypdf").setLevel(logging.CRITICAL)


class PdfUtilTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp(prefix="print-pdfs-test-")

    def tearDown(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def path(self, name: str) -> str:
        return os.path.join(self.temp_dir, name)

    def test_load_pdf_document_reads_name_pages_and_sizes(self) -> None:
        path = self.path("report.pdf")
        make_blank_pdf(path, [(595.0, 842.0), (842.0, 595.0), (300.0, 300.0)])
        document = load_pdf_document(path)
        self.assertIsInstance(document, PdfDocument)
        self.assertEqual(document.name, "report.pdf")
        self.assertEqual(document.page_count, 3)
        self.assertEqual(
            document.page_sizes_pt,
            ((595.0, 842.0), (842.0, 595.0), (300.0, 300.0)),
        )
        self.assertEqual(document.page_orientation(0), "portrait")
        self.assertEqual(document.page_orientation(1), "landscape")
        self.assertEqual(pdf_page_count(path), 3)

    def test_rotated_pages_report_upright_effective_size(self) -> None:
        path = self.path("rotated.pdf")
        make_rotated_pdf(path, 300.0, 200.0, 90)
        document = load_pdf_document(path)
        self.assertEqual(document.page_sizes_pt, ((200.0, 300.0),))
        self.assertEqual(document.page_orientation(0), "portrait")

    def test_page_effective_size_handles_270_and_no_rotation(self) -> None:
        class FakePage:
            def __init__(self, rotation: int) -> None:
                self.rotation = rotation

            class box:
                width = 300.0
                height = 200.0

            cropbox = box

        self.assertEqual(page_effective_size(FakePage(270)), (200.0, 300.0))
        self.assertEqual(page_effective_size(FakePage(0)), (300.0, 200.0))
        self.assertEqual(page_effective_size(FakePage(180)), (300.0, 200.0))

    def test_missing_file(self) -> None:
        with self.assertRaises(PdfLoadError) as ctx:
            load_pdf_document(self.path("missing.pdf"))
        self.assertIn("not found", str(ctx.exception))

    def test_directory_is_rejected(self) -> None:
        folder = self.path("folder.pdf")
        os.mkdir(folder)
        with self.assertRaises(PdfLoadError) as ctx:
            load_pdf_document(folder)
        self.assertIn("folder", str(ctx.exception))

    def test_empty_file(self) -> None:
        path = self.path("empty.pdf")
        write_bytes(path, b"")
        with self.assertRaises(PdfLoadError) as ctx:
            load_pdf_document(path)
        self.assertIn("empty", str(ctx.exception))

    def test_garbage_file(self) -> None:
        path = self.path("garbage.pdf")
        write_bytes(path, b"this is definitely not a PDF file\n")
        with self.assertRaises(PdfLoadError) as ctx:
            load_pdf_document(path)
        self.assertIn("Not a valid PDF", str(ctx.exception))

    def test_password_protected_pdf_is_rejected(self) -> None:
        path = self.path("secret.pdf")
        writer = PdfWriter()
        from pypdf import PageObject

        writer.add_page(PageObject.create_blank_page(width=200, height=300))
        writer.encrypt("secret")
        with open(path, "wb") as handle:
            writer.write(handle)
        with self.assertRaises(PdfLoadError) as ctx:
            load_pdf_document(path)
        self.assertIn("Password-protected", str(ctx.exception))

    def test_unreadable_page_tree_is_reported(self) -> None:
        path = self.path("broken.pdf")
        write_bytes(path, b"%PDF-1.4\nnot really complete")
        with self.assertRaises(PdfLoadError):
            open_pdf_reader(path)

    def test_reader_returns_usable_pages(self) -> None:
        path = self.path("plain.pdf")
        make_blank_pdf(path, [(200.0, 300.0)])
        reader = open_pdf_reader(path)
        try:
            self.assertEqual(len(reader.pages), 1)
        finally:
            reader.close()

    def test_page_errors_are_wrapped(self) -> None:
        class BrokenReader:
            encrypted = False
            is_encrypted = False
            pages = None

        original = pdfutil.PdfReader
        pdfutil.PdfReader = lambda *a, **k: BrokenReader()
        try:
            path = self.path("good-looking.pdf")
            write_bytes(path, b"%PDF-1.4\nbody")
            with self.assertRaises(PdfLoadError):
                open_pdf_reader(path)
        finally:
            pdfutil.PdfReader = original

    def test_file_not_decrypted_error_becomes_friendly_message(self) -> None:
        class EncryptedReader:
            is_encrypted = True

            def decrypt(self, password: str) -> int:
                return 0

        original = pdfutil.PdfReader
        pdfutil.PdfReader = lambda *a, **k: EncryptedReader()
        try:
            path = self.path("locked.pdf")
            write_bytes(path, b"%PDF-1.4\nbody")
            with self.assertRaises(PdfLoadError) as ctx:
                open_pdf_reader(path)
            self.assertIn("Password-protected", str(ctx.exception))
        finally:
            pdfutil.PdfReader = original

    def test_unknown_reader_exceptions_are_wrapped(self) -> None:
        def boom(*_args, **_kwargs):
            raise RuntimeError("weird parser state")

        original = pdfutil.PdfReader
        pdfutil.PdfReader = boom
        try:
            path = self.path("weird.pdf")
            write_bytes(path, b"%PDF-1.4\nbody")
            with self.assertRaises(PdfLoadError) as ctx:
                open_pdf_reader(path)
            self.assertIn("Could not read PDF", str(ctx.exception))
        finally:
            pdfutil.PdfReader = original

    def test_exception_classes_are_imported(self) -> None:
        self.assertTrue(issubclass(PdfLoadError, Exception))
        self.assertTrue(issubclass(PdfReadError, Exception))
        self.assertTrue(issubclass(FileNotDecryptedError, Exception))


if __name__ == "__main__":
    unittest.main()
