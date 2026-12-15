"""Tests for pdftoppm preview rendering."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import printpdfs.preview as preview
from printpdfs.preview import (
    PREVIEW_MAX_PIXELS,
    PreviewError,
    find_pdftoppm,
    render_page_png,
)

from pdf_fixtures import make_blank_pdf


class PreviewTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp(prefix="print-pdfs-preview-test-")
        self.pdf_path = os.path.join(self.temp_dir, "doc.pdf")
        make_blank_pdf(self.pdf_path, [(200.0, 300.0)])

    def tearDown(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_negative_page_index_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            render_page_png(self.pdf_path, -1)

    def test_missing_file_is_reported(self) -> None:
        with self.assertRaises(PreviewError) as ctx:
            render_page_png(os.path.join(self.temp_dir, "gone.pdf"), 0)
        self.assertIn("no longer available", str(ctx.exception))

    def test_missing_pdftoppm_gives_install_hint(self) -> None:
        with mock.patch.object(preview, "find_pdftoppm", return_value=None):
            with self.assertRaises(PreviewError) as ctx:
                render_page_png(self.pdf_path, 0)
        self.assertIn("poppler-utils", str(ctx.exception))

    def test_successful_render_builds_expected_command(self) -> None:
        png_data = b"\x89PNG\r\n\x1a\nfake"
        captured = {}

        def fake_run(command, **kwargs):
            captured["command"] = command
            captured["kwargs"] = kwargs
            with open(command[-1] + ".png", "wb") as handle:
                handle.write(png_data)
            return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

        with mock.patch.object(preview, "find_pdftoppm", return_value="/usr/bin/pdftoppm"):
            with mock.patch.object(preview.subprocess, "run", side_effect=fake_run):
                data = render_page_png(self.pdf_path, 2)

        self.assertEqual(data, png_data)
        command = captured["command"]
        self.assertEqual(command[:7], [
            "/usr/bin/pdftoppm",
            "-png",
            "-singlefile",
            "-cropbox",
            "-f",
            "3",
            "-l",
        ])
        self.assertEqual(command[7], "3")
        self.assertEqual(command[8:10], ["-scale-to", str(PREVIEW_MAX_PIXELS)])
        self.assertEqual(command[10], self.pdf_path)
        self.assertTrue(command[11].endswith("page"))
        self.assertTrue(captured["kwargs"]["check"] is False)
        self.assertLessEqual(
            captured["kwargs"]["timeout"], preview._RENDER_TIMEOUT
        )

    def test_scale_to_is_clamped(self) -> None:
        seen = []

        def fake_run(command, **kwargs):
            seen.append(command[command.index("-scale-to") + 1])
            with open(command[-1] + ".png", "wb") as handle:
                handle.write(b"png")
            return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

        with mock.patch.object(preview, "find_pdftoppm", return_value="pdftoppm"):
            with mock.patch.object(preview.subprocess, "run", side_effect=fake_run):
                render_page_png(self.pdf_path, 0, max_pixels=5)
                render_page_png(self.pdf_path, 0, max_pixels=99999)
        self.assertEqual(seen, ["80", "2400"])

    def test_nonzero_exit_uses_last_stderr_line(self) -> None:
        def fake_run(command, **kwargs):
            return SimpleNamespace(
                returncode=1,
                stdout=b"",
                stderr=b"Syntax Warning: bad thing\nSyntax Error: page missing\n",
            )

        with mock.patch.object(preview, "find_pdftoppm", return_value="pdftoppm"):
            with mock.patch.object(preview.subprocess, "run", side_effect=fake_run):
                with self.assertRaises(PreviewError) as ctx:
                    render_page_png(self.pdf_path, 0)
        self.assertEqual(str(ctx.exception), "Syntax Error: page missing")

    def test_nonzero_exit_without_stderr_uses_generic_message(self) -> None:
        with mock.patch.object(preview, "find_pdftoppm", return_value="pdftoppm"):
            with mock.patch.object(
                preview.subprocess,
                "run",
                return_value=SimpleNamespace(returncode=2, stdout=b"", stderr=b""),
            ):
                with self.assertRaises(PreviewError) as ctx:
                    render_page_png(self.pdf_path, 0)
        self.assertIn("could not render", str(ctx.exception))

    def test_timeout_is_wrapped(self) -> None:
        with mock.patch.object(preview, "find_pdftoppm", return_value="pdftoppm"):
            with mock.patch.object(
                preview.subprocess,
                "run",
                side_effect=subprocess.TimeoutExpired(["pdftoppm"], 30),
            ):
                with self.assertRaises(PreviewError) as ctx:
                    render_page_png(self.pdf_path, 0)
        self.assertIn("took too long", str(ctx.exception))

    def test_os_error_is_wrapped(self) -> None:
        with mock.patch.object(preview, "find_pdftoppm", return_value="pdftoppm"):
            with mock.patch.object(
                preview.subprocess, "run", side_effect=OSError("permission denied")
            ):
                with self.assertRaises(PreviewError) as ctx:
                    render_page_png(self.pdf_path, 0)
        self.assertIn("Could not start pdftoppm", str(ctx.exception))

    def test_missing_output_image(self) -> None:
        with mock.patch.object(preview, "find_pdftoppm", return_value="pdftoppm"):
            with mock.patch.object(
                preview.subprocess,
                "run",
                return_value=SimpleNamespace(returncode=0, stdout=b"", stderr=b""),
            ):
                with self.assertRaises(PreviewError) as ctx:
                    render_page_png(self.pdf_path, 0)
        self.assertIn("Could not read the preview image", str(ctx.exception))

    def test_empty_output_image(self) -> None:
        def fake_run(command, **kwargs):
            open(command[-1] + ".png", "wb").close()
            return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

        with mock.patch.object(preview, "find_pdftoppm", return_value="pdftoppm"):
            with mock.patch.object(preview.subprocess, "run", side_effect=fake_run):
                with self.assertRaises(PreviewError) as ctx:
                    render_page_png(self.pdf_path, 0)
        self.assertIn("empty preview image", str(ctx.exception))

    def test_error_line_is_trimmed_and_truncated(self) -> None:
        self.assertEqual(preview._last_error_line(b"  \n\n "), "")
        long_line = "x" * 300
        trimmed = preview._last_error_line(long_line.encode())
        self.assertLessEqual(len(trimmed), 160)
        self.assertTrue(trimmed.endswith("…"))
        self.assertTrue(trimmed.startswith("xxxx"))

    @unittest.skipUnless(shutil.which("pdftoppm"), "pdftoppm is not installed")
    def test_real_render_produces_png(self) -> None:
        self.assertIsNotNone(find_pdftoppm())
        data = render_page_png(self.pdf_path, 0, max_pixels=120)
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertGreater(len(data), 50)


if __name__ == "__main__":
    unittest.main()
