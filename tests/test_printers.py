"""Tests for CUPS printer discovery, PPD parsing and job submission."""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import printpdfs.printers as printers
from printpdfs.layout import (
    PrintSettings,
    all_media_options,
    default_media_key,
    media_option_for_key,
    options_from_ppd_values,
    PDF_MEDIA_OPTIONS,
)
from printpdfs.printers import (
    PDF_PRINTER_ID,
    PrinterInfo,
    PrintJobError,
    PpdInfo,
    SIDES_LONG,
    SIDES_ONE,
    SIDES_SHORT,
    build_cups_options,
    discover_cups_printers,
    parse_ppd,
    pdf_printer,
    submit_print_job,
)

PPD_FULL = """*PPD-Adobe: "4.3"
*PageSize A4/A4: "<</MediaType(Plain)>>"
*PageSize Letter/Letter: "<</MediaType(Plain)>>"
*PageSize Env10/Envelope: "<<>>"
*DefaultPageSize: Letter/Letter
*Duplex None/None: ""
*Duplex DuplexNoTumble/Long edge: ""
*Duplex DuplexTumble/Short edge: ""
*Duplexer Duplexer/Installed: ""
"""

PPD_LONG_ONLY = """*PPD-Adobe: "4.3"
*PageSize A4/A4: "<<>>"
*DefaultPageSize: A4/A4
*Duplex DuplexNoTumble/No Tumble: ""
"""


def a4_option():
    option = media_option_for_key(all_media_options(), "A4")
    assert option is not None
    return option


class FakeIPPError(Exception):
    pass


class FakeConnection:
    def __init__(
        self,
        *,
        printers=None,
        default="",
        attrs=None,
        ppd_content=None,
        job_id="77",
        print_error=None,
        attrs_error=None,
        ppd_calls=None,
    ):
        self._printers = printers or {}
        self._default = default
        self._attrs = attrs or {}
        self._ppd_content = ppd_content or {}
        self.job_id = job_id
        self.print_error = print_error
        self.attrs_error = attrs_error
        self.print_calls = []
        self.attr_calls = []
        self._temp_dir = tempfile.mkdtemp(prefix="print-pdfs-ppd-")
        self._ppd_counter = 0

    def close(self) -> None:
        shutil.rmtree(self._temp_dir, ignore_errors=True)

    def getPrinters(self):
        return self._printers

    def getDefault(self):
        return self._default

    def getPrinterAttributes(self, name=None, requested_attributes=None):
        self.attr_calls.append((name, requested_attributes))
        if self.attrs_error is not None:
            raise self.attrs_error
        return self._attrs.get(name, {})

    def getPPD(self, name):
        content = self._ppd_content.get(name)
        if content is None:
            return None
        self._ppd_counter += 1
        path = os.path.join(self._temp_dir, f"{name}-{self._ppd_counter}.ppd")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
        return path

    def printFile(self, name, path, title, options):
        self.print_calls.append((name, path, title, options))
        if self.print_error is not None:
            raise self.print_error
        return self.job_id


class ParsePpdTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp(prefix="print-pdfs-parse-")

    def tearDown(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def write_ppd(self, text: str) -> str:
        path = os.path.join(self.temp_dir, "printer.ppd")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def test_full_ppd(self) -> None:
        info = parse_ppd(self.write_ppd(PPD_FULL))
        self.assertIsInstance(info, PpdInfo)
        self.assertEqual(info.page_sizes, ("A4", "Letter", "Env10"))
        self.assertEqual(info.default_page_size, "Letter")
        self.assertTrue(info.duplex_long)
        self.assertTrue(info.duplex_short)

    def test_long_edge_only_and_no_default_line(self) -> None:
        path = os.path.join(self.temp_dir, "long.ppd")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write('*PageSize A4: ""\n*Duplex DuplexNoTumble: ""\n')
        info = parse_ppd(path)
        self.assertEqual(info.page_sizes, ("A4",))
        self.assertIsNone(info.default_page_size)
        self.assertTrue(info.duplex_long)
        self.assertFalse(info.duplex_short)

    def test_duplexer_options_are_not_treated_as_duplex_modes(self) -> None:
        text = '*PageSize A4: ""\n*Duplexer Duplexer/Installed: ""\n'
        info = parse_ppd(self.write_ppd(text))
        self.assertFalse(info.duplex_long)
        self.assertFalse(info.duplex_short)

    def test_missing_file_raises_oserror(self) -> None:
        with self.assertRaises(OSError):
            parse_ppd(os.path.join(self.temp_dir, "nope.ppd"))


class PdfPrinterTests(unittest.TestCase):
    def test_virtual_pdf_destination(self) -> None:
        printer = pdf_printer()
        self.assertEqual(printer.name, PDF_PRINTER_ID)
        self.assertTrue(printer.virtual)
        self.assertTrue(printer.duplex_supported)
        self.assertTrue(printer.duplex_long and printer.duplex_short)
        self.assertEqual(printer.combo_label, "Save as PDF…")
        self.assertEqual(printer.status_level, "muted")
        self.assertIn("PDF", printer.status_text)
        self.assertEqual(printer.media, PDF_MEDIA_OPTIONS)
        self.assertEqual(printer.default_media_key, "A4")
        self.assertIn("PDF", printer.details_tooltip)
        self.assertEqual(printer.status_text, "Save the composed document as a PDF file")
        self.assertTrue(printer.accepting)


class PrinterInfoTests(unittest.TestCase):
    def make(self, **overrides) -> PrinterInfo:
        base = dict(
            name="KONICA_MINOLTA_206",
            display_name="KONICA MINOLTA 206",
            info="Konica Minolta 206",
            location="Office",
            make_model="KONICA MINOLTA 206",
            state=3,
            accepting=True,
            is_default=False,
            state_message="",
            media=tuple(options_from_ppd_values(["A4", "Letter"])),
            default_media_key="A4",
            duplex_long=True,
            duplex_short=False,
        )
        base.update(overrides)
        return PrinterInfo(**base)

    def test_status_variants(self) -> None:
        ready = self.make()
        self.assertEqual(ready.status_level, "ok")
        self.assertEqual(ready.status_text, "Ready · Office · Duplex")
        self.assertIn("Duplex: supported", ready.details_tooltip)

        processing = self.make(state=4)
        self.assertEqual(processing.status_level, "busy")
        self.assertEqual(processing.status_text, "Printing a job")

        stopped = self.make(state=5, state_message="Paper out")
        self.assertEqual(stopped.status_level, "warn")
        self.assertEqual(stopped.status_text, "Stopped: Paper out")

        not_accepting = self.make(accepting=False)
        self.assertEqual(not_accepting.status_level, "warn")
        self.assertEqual(not_accepting.status_text, "Not accepting jobs")

        simplex_only = self.make(duplex_long=False, duplex_short=False)
        self.assertEqual(simplex_only.status_text, "Ready · Office")
        self.assertIn("not supported", simplex_only.details_tooltip)

    def test_combo_label(self) -> None:
        self.assertEqual(self.make().combo_label, "KONICA MINOLTA 206")
        self.assertEqual(
            self.make(is_default=True, accepting=False).combo_label,
            "KONICA MINOLTA 206  ·  Default · Paused",
        )
        self.assertEqual(
            self.make(state=5).combo_label, "KONICA MINOLTA 206  ·  Paused"
        )


class CupsOptionsTests(unittest.TestCase):
    def test_simplex_options(self) -> None:
        settings = PrintSettings(media=a4_option(), sides="simplex")
        self.assertEqual(
            build_cups_options(settings),
            {"number-up": "1", "media": "A4", "sides": SIDES_ONE},
        )

    def test_duplex_long_and_short_options(self) -> None:
        long_settings = PrintSettings(
            media=a4_option(), sides="duplex", binding="long"
        )
        self.assertEqual(
            build_cups_options(long_settings),
            {"number-up": "1", "media": "A4", "sides": SIDES_LONG},
        )
        short_settings = PrintSettings(
            media=a4_option(), sides="duplex", binding="short"
        )
        self.assertEqual(
            build_cups_options(short_settings),
            {"number-up": "1", "media": "A4", "sides": SIDES_SHORT},
        )

    def test_ppd_media_spelling_is_passed_through(self) -> None:
        option = options_from_ppd_values(["ISO_A4_210x297mm"])[0]
        settings = PrintSettings(media=option)
        self.assertEqual(build_cups_options(settings)["media"], "ISO_A4_210x297mm")

    def test_copies_option_is_added_only_above_one(self) -> None:
        settings = PrintSettings(media=a4_option(), sides="simplex")
        self.assertEqual(
            build_cups_options(settings, copies=3),
            {
                "number-up": "1",
                "media": "A4",
                "sides": SIDES_ONE,
                "copies": "3",
            },
        )
        self.assertNotIn("copies", build_cups_options(settings, copies=1))

    def test_invalid_copies_are_rejected(self) -> None:
        settings = PrintSettings(media=a4_option())
        for copies in (0, 100, -1, True, "2"):
            with self.subTest(copies=copies), self.assertRaises(ValueError):
                build_cups_options(settings, copies=copies)


class DiscoverPrintersTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp(prefix="print-pdfs-discover-")
        self.connections: list[FakeConnection] = []
        self.fake_cups = SimpleNamespace(
            Connection=self._connection_factory,
            IPPError=FakeIPPError,
        )
        self.patcher = mock.patch.object(printers, "cups", self.fake_cups)
        self.patcher.start()

    def tearDown(self) -> None:
        self.patcher.stop()
        for connection in self.connections:
            connection.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _connection_factory(self, *args, **kwargs):
        if getattr(self, "_next_connection", None) is None:
            raise RuntimeError("no fake connection configured")
        return self._next_connection

    def _use(self, connection: FakeConnection) -> FakeConnection:
        self.connections.append(connection)
        self._next_connection = connection
        # Patch the class so every Connection() call returns this instance.
        self.fake_cups.Connection = lambda *a, **k: connection
        return connection

    def test_discovery_reads_capabilities_prefers_ipp_sides_and_sorts(self) -> None:
        connection = self._use(
            FakeConnection(
                printers={
                    "ZETA": {
                        "printer-info": "Zeta Laser",
                        "printer-location": "Floor 1",
                        "printer-make-and-model": "Zeta 100",
                        "printer-state": 3,
                    },
                    "EPSON_L3260": {
                        "printer-info": "Epson L3260",
                        "printer-state": 3,
                    },
                    "ALPHA_OFFLINE": {
                        "printer-info": "Alpha Inkjet",
                        "printer-location": "Desk",
                        "printer-state": 5,
                        "printer-state-message": "Cover open",
                    },
                },
                default="ZETA",
                attrs={
                    "ZETA": {
                        "printer-state": 3,
                        "printer-is-accepting-jobs": True,
                        "sides-supported": [
                            "one-sided",
                            "two-sided-long-edge",
                            "two-sided-short-edge",
                        ],
                    },
                    "EPSON_L3260": {
                        "printer-state": 3,
                        "printer-is-accepting-jobs": True,
                        # IPP says simplex only even though the PPD below
                        # mentions duplex; IPP must win.
                        "sides-supported": ["one-sided"],
                    },
                    "ALPHA_OFFLINE": {
                        "printer-state": 5,
                        "printer-is-accepting-jobs": False,
                        "printer-state-message": "Cover open",
                    },
                },
                ppd_content={
                    "ZETA": PPD_FULL,
                    "EPSON_L3260": PPD_LONG_ONLY,
                    "ALPHA_OFFLINE": PPD_FULL,
                },
            )
        )
        result = discover_cups_printers()
        self.assertEqual(
            [printer.name for printer in result],
            ["ZETA", "ALPHA_OFFLINE", "EPSON_L3260"],
        )
        zeta, alpha, epson = result
        self.assertTrue(zeta.is_default)
        self.assertEqual(zeta.display_name, "ZETA")
        self.assertTrue(zeta.duplex_long and zeta.duplex_short)
        self.assertEqual(zeta.default_media_key, "Letter")
        self.assertEqual(zeta.media[0].key, "A4")
        self.assertEqual(zeta.media[0].value, "A4")
        self.assertEqual(zeta.status_level, "ok")

        self.assertFalse(alpha.is_default)
        self.assertFalse(alpha.accepting)
        self.assertEqual(alpha.state_message, "Cover open")
        self.assertEqual(alpha.status_text, "Stopped: Cover open")
        self.assertEqual(alpha.combo_label, "ALPHA OFFLINE  ·  Paused")
        # No sides-supported for ALPHA, so PPD duplex flags are used.
        self.assertTrue(alpha.duplex_supported)

        self.assertFalse(epson.duplex_supported)
        self.assertEqual(epson.default_media_key, "A4")

    def test_display_name_replaces_underscores(self) -> None:
        self._use(
            FakeConnection(
                printers={"EPSON_L3260": {"printer-info": "Epson", "printer-state": 3}},
                default="EPSON_L3260",
                attrs={"EPSON_L3260": {"printer-state": 3, "printer-is-accepting-jobs": True}},
                ppd_content={"EPSON_L3260": PPD_LONG_ONLY},
            )
        )
        result = discover_cups_printers()
        self.assertEqual(result[0].display_name, "EPSON L3260")
        self.assertEqual(result[0].combo_label, "EPSON L3260  ·  Default")

    def test_missing_ppd_falls_back_gracefully(self) -> None:
        self._use(
            FakeConnection(
                printers={"PLAIN": {"printer-info": "Plain", "printer-state": 3}},
                default="",
                attrs={"PLAIN": {"printer-state": 3, "printer-is-accepting-jobs": True}},
                ppd_content={},
            )
        )
        result = discover_cups_printers()
        self.assertEqual(len(result), 1)
        self.assertFalse(result[0].duplex_supported)
        self.assertEqual(result[0].default_media_key, "A4")
        self.assertEqual(result[0].media, PDF_MEDIA_OPTIONS)

    def test_ppd_with_only_unknown_sizes_keeps_duplex_flags(self) -> None:
        self._use(
            FakeConnection(
                printers={"ODD": {"printer-info": "Odd", "printer-state": 3}},
                attrs={"ODD": {"printer-state": 3, "printer-is-accepting-jobs": True}},
                ppd_content={"ODD": '*PageSize EnvDL/Envelope: ""\n*Duplex DuplexNoTumble: ""\n'},
            )
        )
        result = discover_cups_printers()
        self.assertEqual(result[0].media, PDF_MEDIA_OPTIONS)
        self.assertTrue(result[0].duplex_long)
        self.assertFalse(result[0].duplex_short)

    def test_missing_printer_attributes_falls_back_to_ppd_and_printer_data(self) -> None:
        connection = self._use(
            FakeConnection(
                printers={"OLD": {"printer-info": "Old", "printer-state": 4}},
                attrs_error=RuntimeError("IPP not supported"),
                ppd_content={"OLD": PPD_FULL},
            )
        )
        result = discover_cups_printers()
        self.assertEqual(result[0].state, 4)
        self.assertTrue(result[0].accepting)
        self.assertTrue(result[0].duplex_short)

    def test_cups_connection_failure_is_reported(self) -> None:
        self.fake_cups.Connection = lambda *a, **k: (_ for _ in ()).throw(
            FakeIPPError("Error", "Unable to connect to CUPS")
        )
        with self.assertRaises(PrintJobError) as ctx:
            discover_cups_printers()
        self.assertIn("Could not connect to CUPS", str(ctx.exception))

    def test_missing_pycups_module(self) -> None:
        with mock.patch.object(printers, "cups", None):
            with self.assertRaises(PrintJobError) as ctx:
                discover_cups_printers()
            self.assertIn("python3-cups", str(ctx.exception))

    def test_ipp_error_text_prefers_message_argument(self) -> None:
        error = FakeIPPError("Error", "Human readable message")
        self.assertEqual(printers._exception_text(error), "Human readable message")
        self.assertEqual(printers._exception_text(RuntimeError("plain")), "plain")
        self.assertEqual(printers._exception_text(ValueError()), "ValueError")


class SubmitPrintJobTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp(prefix="print-pdfs-submit-")
        self.pdf_path = os.path.join(self.temp_dir, "job.pdf")
        with open(self.pdf_path, "wb") as handle:
            handle.write(b"%PDF-1.4\n")
        self.printer = PrinterInfo(
            name="KONICA_MINOLTA_206",
            display_name="KONICA MINOLTA 206",
            info="Konica",
            location="Office",
            make_model="Konica",
            state=3,
            accepting=True,
            is_default=True,
            state_message="",
            media=tuple(options_from_ppd_values(["A4"])),
            default_media_key="A4",
            duplex_long=True,
            duplex_short=True,
        )
        self.settings = PrintSettings(
            media=self.printer.media[0],
            orientation="landscape",
            pages_per_side=2,
            sides="duplex",
            binding="short",
        )
        self.fake_cups = SimpleNamespace(
            Connection=lambda *a, **k: self.connection,
            IPPError=FakeIPPError,
        )
        self.connection = None
        self.patcher = mock.patch.object(printers, "cups", self.fake_cups)
        self.patcher.start()

    def tearDown(self) -> None:
        self.patcher.stop()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_submit_success_passes_options_and_returns_job_id(self) -> None:
        self.connection = FakeConnection(
            attrs={
                "KONICA_MINOLTA_206": {
                    "printer-state": 3,
                    "printer-is-accepting-jobs": True,
                    "printer-state-message": "",
                }
            },
            job_id="314",
        )
        job_id = submit_print_job(
            self.printer, self.pdf_path, "Two files", self.settings
        )
        self.assertEqual(job_id, 314)
        self.assertEqual(len(self.connection.print_calls), 1)
        name, path, title, options = self.connection.print_calls[0]
        self.assertEqual(name, "KONICA_MINOLTA_206")
        self.assertEqual(path, self.pdf_path)
        self.assertEqual(title, "Two files")
        self.assertEqual(
            options,
            {"number-up": "1", "media": "A4", "sides": "two-sided-short-edge"},
        )

    def test_submit_passes_copies_option_and_rejects_invalid_counts(self) -> None:
        self.connection = FakeConnection(
            attrs={
                "KONICA_MINOLTA_206": {
                    "printer-state": 3,
                    "printer-is-accepting-jobs": True,
                    "printer-state-message": "",
                }
            },
            job_id="315",
        )
        job_id = submit_print_job(
            self.printer, self.pdf_path, "Two files", self.settings, copies=2
        )
        self.assertEqual(job_id, 315)
        self.assertEqual(
            self.connection.print_calls[0][3],
            {
                "number-up": "1",
                "media": "A4",
                "sides": "two-sided-short-edge",
                "copies": "2",
            },
        )
        self.connection.print_calls.clear()
        for copies in (0, 100, True, "2"):
            with self.subTest(copies=copies), self.assertRaises(ValueError):
                submit_print_job(
                    self.printer,
                    self.pdf_path,
                    "t",
                    self.settings,
                    copies=copies,
                )
        self.assertEqual(self.connection.print_calls, [])

    def test_virtual_destination_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            submit_print_job(pdf_printer(), self.pdf_path, "title", self.settings)

    def test_missing_pycups_module(self) -> None:
        with mock.patch.object(printers, "cups", None):
            with self.assertRaises(PrintJobError) as ctx:
                submit_print_job(self.printer, self.pdf_path, "t", self.settings)
            self.assertIn("python3-cups", str(ctx.exception))

    def test_connection_failure(self) -> None:
        self.fake_cups.Connection = lambda *a, **k: (_ for _ in ()).throw(
            RuntimeError("scheduler down")
        )
        with self.assertRaises(PrintJobError) as ctx:
            submit_print_job(self.printer, self.pdf_path, "t", self.settings)
        self.assertIn("scheduler down", str(ctx.exception))

    def test_stopped_printer_is_reported_before_submitting(self) -> None:
        self.connection = FakeConnection(
            attrs={
                "KONICA_MINOLTA_206": {
                    "printer-state": 5,
                    "printer-is-accepting-jobs": True,
                    "printer-state-message": "Toner low",
                }
            }
        )
        with self.assertRaises(PrintJobError) as ctx:
            submit_print_job(self.printer, self.pdf_path, "t", self.settings)
        self.assertIn("stopped", str(ctx.exception))
        self.assertIn("Toner low", str(ctx.exception))
        self.assertEqual(self.connection.print_calls, [])

    def test_non_accepting_printer_is_reported(self) -> None:
        self.connection = FakeConnection(
            attrs={
                "KONICA_MINOLTA_206": {
                    "printer-state": 3,
                    "printer-is-accepting-jobs": False,
                }
            }
        )
        with self.assertRaises(PrintJobError) as ctx:
            submit_print_job(self.printer, self.pdf_path, "t", self.settings)
        self.assertIn("not accepting", str(ctx.exception))
        self.assertEqual(self.connection.print_calls, [])

    def test_print_file_failure_is_wrapped(self) -> None:
        self.connection = FakeConnection(
            attrs={
                "KONICA_MINOLTA_206": {
                    "printer-state": 3,
                    "printer-is-accepting-jobs": True,
                }
            },
            print_error=FakeIPPError("Error", "Document format not supported"),
        )
        with self.assertRaises(PrintJobError) as ctx:
            submit_print_job(self.printer, self.pdf_path, "t", self.settings)
        self.assertIn("Could not send the job", str(ctx.exception))
        self.assertIn("Document format not supported", str(ctx.exception))

    def test_attribute_query_failure_still_submits(self) -> None:
        self.connection = FakeConnection(
            attrs_error=RuntimeError("unsupported"), job_id="9"
        )
        job_id = submit_print_job(self.printer, self.pdf_path, "t", self.settings)
        self.assertEqual(job_id, 9)
        self.assertEqual(len(self.connection.print_calls), 1)


if __name__ == "__main__":
    unittest.main()
