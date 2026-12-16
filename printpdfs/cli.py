"""Command line entry point for Print PDFs."""

from __future__ import annotations

import argparse
import os
import sys
from typing import Sequence
from urllib.parse import unquote, urlparse

from . import APP_NAME, __version__
from .layout import DEFAULT_COPIES, document_sort_key, validate_copies


def _normalise_argument(argument: str) -> str:
    if argument.startswith("file://"):
        parsed = urlparse(argument)
        return unquote(parsed.path)
    return os.path.expanduser(argument)


def _copies_argument(value: str) -> int:
    try:
        copies = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("copies must be a whole number") from exc
    try:
        return validate_copies(copies)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def collect_paths(arguments: Sequence[str]) -> list[str]:
    """Expand folders, resolve file URIs, de-duplicate and sort naturally."""

    collected: list[str] = []
    for argument in arguments:
        path = os.path.abspath(_normalise_argument(argument))
        if os.path.isdir(path):
            try:
                entries = sorted(
                    os.scandir(path), key=lambda entry: document_sort_key(entry.name)
                )
            except OSError:
                collected.append(path)  # let the loader report the error
                continue
            for entry in entries:
                try:
                    if entry.is_file() and entry.name.lower().endswith(".pdf"):
                        collected.append(entry.path)
                except OSError:
                    continue
        else:
            collected.append(path)

    unique = list(dict.fromkeys(collected))
    unique.sort(key=lambda item: (document_sort_key(item), item.casefold()))
    return unique


def _prompt_for_pdfs() -> list[str]:
    """Ask for PDFs when the app is launched without file arguments."""

    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk

    dialog = Gtk.FileChooserDialog(
        title=f"{APP_NAME} — Choose PDFs",
        action=Gtk.FileChooserAction.OPEN,
    )
    dialog.add_buttons(
        "Cancel", Gtk.ResponseType.CANCEL, "Open", Gtk.ResponseType.ACCEPT
    )
    dialog.set_default_response(Gtk.ResponseType.ACCEPT)
    dialog.set_select_multiple(True)
    dialog.set_modal(True)

    pdf_filter = Gtk.FileFilter()
    pdf_filter.set_name("PDF documents (*.pdf)")
    pdf_filter.add_pattern("*.pdf")
    pdf_filter.add_pattern("*.PDF")
    pdf_filter.add_mime_type("application/pdf")
    dialog.add_filter(pdf_filter)

    all_filter = Gtk.FileFilter()
    all_filter.set_name("All files")
    all_filter.add_pattern("*")
    dialog.add_filter(all_filter)

    response = dialog.run()
    paths = list(dialog.get_filenames()) if response == Gtk.ResponseType.ACCEPT else []
    dialog.destroy()
    return paths


def _list_printers() -> int:
    from .printers import discover_cups_printers, pdf_printer

    try:
        printers = discover_cups_printers()
    except Exception as exc:
        print(f"Could not query printers: {exc}", file=sys.stderr)
        return 1
    if not printers:
        print("No printers are configured in CUPS.")
    for printer in printers:
        marker = "*" if printer.is_default else " "
        media = ", ".join(option.short_label for option in printer.media)
        if printer.duplex_long and printer.duplex_short:
            sides = "simplex, duplex (long edge, short edge)"
        elif printer.duplex_long:
            sides = "simplex, duplex (long edge only)"
        elif printer.duplex_short:
            sides = "simplex, duplex (short edge only)"
        else:
            sides = "simplex only"
        print(f"{marker} {printer.name} — {printer.status_text}")
        print(f"    {printer.info}")
        print(f"    Sides: {sides}")
        print(f"    Paper sizes: {media}")
    virtual = pdf_printer()
    print(f"  {virtual.name} (built in: save the composed document to a PDF file)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="print-pdfs",
        description=(
            "Print one or more PDF files with N-up pages, simplex or duplex "
            "printing, long/short-edge binding and portrait/landscape paper. "
            "Launch without files to pick PDFs from a dialog."
        ),
    )
    parser.add_argument(
        "pdfs",
        nargs="*",
        metavar="PDF",
        help="PDF files (or folders containing PDFs) to print",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    parser.add_argument(
        "--copies",
        type=_copies_argument,
        default=DEFAULT_COPIES,
        metavar="N",
        help="start with N copies (1–99)",
    )
    parser.add_argument(
        "--list-printers",
        action="store_true",
        help="list available CUPS printers, duplex support and paper sizes, then exit",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.list_printers:
        return _list_printers()

    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("GdkPixbuf", "2.0")
    gi.require_version("Pango", "1.0")
    gi.require_version("PangoCairo", "1.0")
    from gi.repository import Gdk, GLib, Gtk

    from .ui import ICON_PATH, PrintWindow, apply_style

    GLib.set_prgname("print-pdfs")
    GLib.set_application_name(APP_NAME)
    Gdk.set_program_class("PrintPdfs")
    apply_style()
    try:
        Gtk.Window.set_default_icon_from_file(ICON_PATH)
    except Exception:
        pass

    arguments = list(args.pdfs)
    if not arguments:
        arguments = _prompt_for_pdfs()
        if not arguments:
            return 0

    paths = collect_paths(arguments)
    if not paths:
        dialog = Gtk.MessageDialog(
            modal=True,
            message_type=Gtk.MessageType.INFO,
            buttons=Gtk.ButtonsType.CLOSE,
            text="No PDFs found",
        )
        dialog.format_secondary_text(
            "The selected folder doesn't contain any PDF files that Print PDFs can open."
        )
        dialog.run()
        dialog.destroy()
        return 0

    window = PrintWindow(paths, copies=args.copies)
    window.connect("destroy", Gtk.main_quit)
    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
