"""GTK 3 interface for Print PDFs."""

from __future__ import annotations

import math
import os
import shutil
import tempfile
import threading
from typing import Sequence

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import (  # noqa: E402
    Gdk,
    GdkPixbuf,
    GLib,
    Gtk,
    Pango,
    PangoCairo,
)

from . import APP_NAME  # noqa: E402
from .compose import build_output_pdf  # noqa: E402
from .layout import (  # noqa: E402
    DEFAULT_COPIES,
    DEFAULT_MEDIA_OPTION,
    MAX_COPIES,
    MIN_COPIES,
    PrintPlan,
    PrintSettings,
    build_plan,
    content_rotation,
    document_sort_key,
    fit_rotated,
    media_option_for_key,
    validate_copies,
)
from .pdfutil import PdfDocument, PdfLoadError, load_pdf_document  # noqa: E402
from .preview import PREVIEW_MAX_PIXELS, render_page_png  # noqa: E402
from .printers import (  # noqa: E402
    PDF_PRINTER_ID,
    PrinterInfo,
    PrintJobError,
    discover_cups_printers,
    pdf_printer,
    submit_print_job,
)

PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.dirname(PACKAGE_DIR)
ASSETS_DIR = os.path.join(APP_DIR, "assets")
ICON_PATH = os.path.join(ASSETS_DIR, "print-pdfs.svg")
PORTRAIT_ICON_PATH = os.path.join(ASSETS_DIR, "portrait.svg")
LANDSCAPE_ICON_PATH = os.path.join(ASSETS_DIR, "landscape.svg")
STYLE_PATH = os.path.join(PACKAGE_DIR, "style.css")

# Palette used by the Cairo preview.
PREVIEW_BG_TOP = (0.092, 0.113, 0.128)
PREVIEW_BG_BOTTOM = (0.058, 0.074, 0.086)
PAPER = (1.0, 1.0, 1.0)

_PAGES_PER_SIDE_DESCRIPTIONS = {
    1: "1 page per side",
    2: "2 pages per side",
    3: "3 pages per side",
    4: "4 pages per side",
}


def apply_style() -> None:
    """Install the application CSS and prefer a dark base theme."""

    settings = Gtk.Settings.get_default()
    if settings is not None:
        settings.set_property("gtk-application-prefer-dark-theme", True)
    provider = Gtk.CssProvider()
    try:
        provider.load_from_path(STYLE_PATH)
    except GLib.Error as exc:  # pragma: no cover - only with a broken install
        print(f"Print PDFs: could not load stylesheet: {exc}", flush=True)
        return
    screen = Gdk.Screen.get_default()
    if screen is not None:
        Gtk.StyleContext.add_provider_for_screen(
            screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )


def _image_from_file(path: str, size: int) -> Gtk.Image | None:
    try:
        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, size, size, True)
        return Gtk.Image.new_from_pixbuf(pixbuf)
    except Exception:
        return None


def _shorten(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _plural(count: int, singular: str, plural: str | None = None) -> str:
    return singular if count == 1 else (plural or singular + "s")


class PrintWindow(Gtk.Window):
    """The print dialog: settings on the left, live rendered preview on the right."""

    def __init__(self, paths: Sequence[str], copies: int = DEFAULT_COPIES):
        super().__init__(title=APP_NAME)
        self.get_style_context().add_class("print-window")
        self.set_default_size(1200, 672)
        self.set_size_request(1000, 610)
        self.set_position(Gtk.WindowPosition.CENTER)
        try:
            self.set_icon_from_file(ICON_PATH)
        except Exception:
            pass

        # PDFs are de-duplicated and sorted naturally (doc_2 before doc_10).
        unique = list(dict.fromkeys(os.path.abspath(p) for p in paths))
        self.paths: list[str] = sorted(
            unique, key=lambda p: (document_sort_key(p), p.casefold())
        )
        self.documents: list[PdfDocument] = []
        self.failed: list[tuple[str, str]] = []

        self._loading = True
        self._busy = False
        self._finishing = False
        self._closed = False
        self._load_generation = 0
        self._current_side = 0

        # Print options.
        self._orientation = "portrait"
        self._sides = "simplex"
        self._binding = "long"
        self._pages_per_side = 1
        self._initial_copies = validate_copies(copies)

        # Rendered page previews, keyed by (file index, page index).
        self._preview_cache: dict[tuple[int, int], GdkPixbuf.Pixbuf] = {}
        self._preview_errors: dict[tuple[int, int], str] = {}
        self._preview_pending: set[tuple[int, int]] = set()
        self._preview_generation = 0

        self._printers: list[PrinterInfo] = []
        self._printer_by_id: dict[str, PrinterInfo] = {}
        self._catalog_error: str | None = None

        self._updating_printer = False
        self._updating_media = False
        self._updating_orientation = False
        self._updating_sides = False
        self._updating_binding = False
        self._updating_pps = False
        self._updating_page_range = False
        self._page_range_spins: list[tuple[Gtk.SpinButton, Gtk.SpinButton]] = []
        self._toast_timeout_id = 0
        self._close_timeout_id = 0

        self._build_ui()
        self._connect_ui()
        self._reload_printers(initial=True)
        self._update_header_subtitle()
        self.show_all()
        self._toast.set_no_show_all(True)
        self._toast.hide()
        self._start_loading()

    # ------------------------------------------------------------------ UI

    def _build_ui(self) -> None:
        # Header bar ------------------------------------------------------
        header = Gtk.HeaderBar()
        header.set_show_close_button(True)
        header.get_style_context().add_class("print-header")
        header.set_title(APP_NAME)

        title_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=11)
        icon = _image_from_file(ICON_PATH, 32)
        if icon is not None:
            title_box.pack_start(icon, False, False, 0)
        title_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        title_label = Gtk.Label(label=APP_NAME, xalign=0.0)
        title_label.get_style_context().add_class("header-title")
        self._header_subtitle = Gtk.Label(label="", xalign=0.0)
        self._header_subtitle.get_style_context().add_class("header-subtitle")
        title_text.pack_start(title_label, False, False, 0)
        title_text.pack_start(self._header_subtitle, False, False, 0)
        title_box.pack_start(title_text, False, False, 0)
        title_box.set_valign(Gtk.Align.CENTER)
        header.set_custom_title(title_box)
        self.set_titlebar(header)

        # Root overlay holds the main layout plus floating toast.
        self._root_overlay = Gtk.Overlay()
        self.add(self._root_overlay)

        main = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        main.get_style_context().add_class("main-area")
        self._root_overlay.add(main)

        main.pack_start(self._build_sidebar(), False, False, 0)
        main.pack_start(self._build_preview(), True, True, 0)

        self._build_toast()

    def _section(self, title: str, bottom_margin: int = 11) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        box.set_margin_bottom(bottom_margin)
        label = Gtk.Label(label=title.upper(), xalign=0.0)
        label.get_style_context().add_class("section-title")
        box.pack_start(label, False, False, 0)
        return box

    def _toggle_button(
        self,
        text: str,
        icon_path: str | None = None,
        css_class: str = "orient-btn",
    ) -> Gtk.ToggleButton:
        button = Gtk.ToggleButton()
        button.get_style_context().add_class(css_class)
        button.set_hexpand(True)
        inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        inner.set_halign(Gtk.Align.CENTER)
        if icon_path:
            icon = _image_from_file(icon_path, 18)
            if icon is not None:
                inner.pack_start(icon, False, False, 0)
        label = Gtk.Label(label=text)
        inner.pack_start(label, False, False, 0)
        button.add(inner)
        return button

    def _build_sidebar(self) -> Gtk.Widget:
        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        sidebar.get_style_context().add_class("sidebar")
        sidebar.set_size_request(376, -1)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_shadow_type(Gtk.ShadowType.NONE)
        scroller.set_overlay_scrolling(True)
        scroller.set_vexpand(True)
        scroller.set_propagate_natural_height(False)
        scroller.set_can_focus(False)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        content.get_style_context().add_class("sidebar-content")

        # Warning banner (hidden unless some files could not be opened) ----
        self._warning_box = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=8
        )
        self._warning_box.get_style_context().add_class("warning-box")
        warn_icon = Gtk.Image.new_from_icon_name(
            "dialog-warning-symbolic", Gtk.IconSize.BUTTON
        )
        self._warning_box.pack_start(warn_icon, False, False, 0)
        self._warning_text = Gtk.Label(label="", xalign=0.0)
        self._warning_text.get_style_context().add_class("warning-text")
        self._warning_text.set_line_wrap(True)
        self._warning_text.set_max_width_chars(28)
        self._warning_box.pack_start(self._warning_text, True, True, 0)
        self._warning_details_btn = Gtk.Button(label="Details")
        self._warning_details_btn.get_style_context().add_class("link-btn")
        self._warning_details_btn.set_relief(Gtk.ReliefStyle.NONE)
        self._warning_details_btn.set_valign(Gtk.Align.CENTER)
        self._warning_details_btn.set_tooltip_text("Show which files were skipped")
        self._warning_box.pack_end(self._warning_details_btn, False, False, 0)
        self._warning_box.set_no_show_all(True)
        self._warning_box.hide()
        content.pack_start(self._warning_box, False, False, 0)

        # Printer ----------------------------------------------------------
        printer_section = self._section("Printer")
        printer_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._printer_combo = Gtk.ComboBoxText()
        self._printer_combo.set_hexpand(True)
        self._printer_combo.set_tooltip_text("Choose a printer or save as PDF")
        self._refresh_btn = Gtk.Button()
        self._refresh_btn.get_style_context().add_class("icon-btn")
        refresh_img = Gtk.Image.new_from_icon_name(
            "view-refresh-symbolic", Gtk.IconSize.BUTTON
        )
        self._refresh_btn.set_image(refresh_img)
        self._refresh_btn.set_relief(Gtk.ReliefStyle.NONE)
        self._refresh_btn.set_tooltip_text("Refresh the printer list")
        self._refresh_btn.set_valign(Gtk.Align.CENTER)
        printer_row.pack_start(self._printer_combo, True, True, 0)
        printer_row.pack_end(self._refresh_btn, False, False, 0)
        printer_section.pack_start(printer_row, False, False, 0)

        status_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=7)
        self._status_dot = Gtk.Label(label="●")
        self._status_dot.get_style_context().add_class("status-dot")
        self._status_dot.set_valign(Gtk.Align.CENTER)
        self._status_text = Gtk.Label(label="", xalign=0.0)
        self._status_text.get_style_context().add_class("status-text")
        self._status_text.set_ellipsize(Pango.EllipsizeMode.END)
        self._status_text.set_hexpand(True)
        status_row.pack_start(self._status_dot, False, False, 0)
        status_row.pack_start(self._status_text, True, True, 0)
        printer_section.pack_start(status_row, False, False, 0)
        content.pack_start(printer_section, False, False, 0)

        # Sides / duplex ---------------------------------------------------
        sides_section = self._section("Sides")
        sides_row = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=8, homogeneous=True
        )
        self._side_buttons: dict[str, Gtk.ToggleButton] = {}
        for key, text, icon_name, tip in (
            (
                "simplex",
                "Simplex",
                os.path.join(ASSETS_DIR, "simplex.svg"),
                "Print on one side of each sheet",
            ),
            (
                "duplex",
                "Duplex",
                os.path.join(ASSETS_DIR, "duplex.svg"),
                "Print on both sides of each sheet",
            ),
        ):
            button = self._toggle_button(text, icon_name)
            button.set_tooltip_text(tip)
            button.connect("toggled", self._on_sides_toggled, key)
            sides_row.pack_start(button, True, True, 0)
            self._side_buttons[key] = button
        sides_section.pack_start(sides_row, False, False, 0)

        self._binding_revealer = Gtk.Revealer()
        self._binding_revealer.set_transition_type(
            Gtk.RevealerTransitionType.SLIDE_DOWN
        )
        self._binding_revealer.set_transition_duration(150)
        self._binding_revealer.set_reveal_child(False)

        binding_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        binding_box.set_margin_top(3)
        binding_label = Gtk.Label(label="BINDING", xalign=0.0)
        binding_label.get_style_context().add_class("sub-label")
        binding_box.pack_start(binding_label, False, False, 0)
        binding_row = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=8, homogeneous=True
        )
        self._binding_buttons: dict[str, Gtk.ToggleButton] = {}
        for key, text, tip in (
            (
                "long",
                "Long edge",
                "Flip on the long edge — like a book in portrait or a calendar in landscape",
            ),
            (
                "short",
                "Short edge",
                "Flip on the short edge — like a flip notepad",
            ),
        ):
            button = self._toggle_button(text, None, "binding-btn")
            button.set_tooltip_text(tip)
            button.connect("toggled", self._on_binding_toggled, key)
            binding_row.pack_start(button, True, True, 0)
            self._binding_buttons[key] = button
        binding_box.pack_start(binding_row, False, False, 0)
        self._binding_revealer.add(binding_box)
        sides_section.pack_start(self._binding_revealer, False, False, 0)
        content.pack_start(sides_section, False, False, 0)

        # Paper orientation ------------------------------------------------
        orient_section = self._section("Orientation")
        orient_row = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=8, homogeneous=True
        )
        self._orient_buttons: dict[str, Gtk.ToggleButton] = {}
        for key, text, icon_path, tip in (
            (
                "portrait",
                "Portrait",
                PORTRAIT_ICON_PATH,
                "Print the page upright (taller than wide)",
            ),
            (
                "landscape",
                "Landscape",
                LANDSCAPE_ICON_PATH,
                "Print the page sideways (wider than tall)",
            ),
        ):
            button = self._toggle_button(text, icon_path)
            button.set_tooltip_text(tip)
            button.connect("toggled", self._on_orientation_toggled, key)
            orient_row.pack_start(button, True, True, 0)
            self._orient_buttons[key] = button
        orient_section.pack_start(orient_row, False, False, 0)
        content.pack_start(orient_section, False, False, 0)

        # Pages per side ---------------------------------------------------
        pps_section = self._section("Pages per side")
        pps_row = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=6, homogeneous=True
        )
        self._pps_buttons: dict[int, Gtk.ToggleButton] = {}
        for count in (1, 2, 3, 4):
            button = self._toggle_button(
                str(count),
                os.path.join(ASSETS_DIR, f"pages-{count}.svg"),
                "orient-btn pps-btn",
            )
            button.set_tooltip_text(
                f"{_PAGES_PER_SIDE_DESCRIPTIONS[count]} — {self._pps_layout_hint(count)}"
            )
            button.connect("toggled", self._on_pps_toggled, count)
            pps_row.pack_start(button, True, True, 0)
            self._pps_buttons[count] = button
        pps_section.pack_start(pps_row, False, False, 0)
        content.pack_start(pps_section, False, False, 0)

        # Paper size -------------------------------------------------------
        paper_section = self._section("Paper size", bottom_margin=8)
        self._media_combo = Gtk.ComboBoxText()
        self._media_combo.set_tooltip_text("Choose the paper size")
        paper_section.pack_start(self._media_combo, False, False, 0)
        content.pack_start(paper_section, False, False, 0)

        # Page range (per PDF, built once page counts are loaded) ----------
        range_section = self._section("Page range", bottom_margin=8)
        self._range_rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9)
        range_section.pack_start(self._range_rows, False, False, 0)
        self._range_section = range_section
        self._range_section.set_no_show_all(True)
        self._range_section.hide()
        content.pack_start(self._range_section, False, False, 0)

        # Copies -----------------------------------------------------------
        copies_section = self._section("Copies", bottom_margin=8)
        copies_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        copies_label = Gtk.Label(label="Copies", xalign=0.0)
        copies_label.get_style_context().add_class("field-label")
        copies_adjustment = Gtk.Adjustment(
            value=self._initial_copies,
            lower=MIN_COPIES,
            upper=MAX_COPIES,
            step_increment=1,
            page_increment=1,
            page_size=0,
        )
        self._copies_spin = Gtk.SpinButton(
            adjustment=copies_adjustment, climb_rate=1.0, digits=0
        )
        self._copies_spin.set_numeric(True)
        self._copies_spin.set_wrap(False)
        self._copies_spin.set_snap_to_ticks(False)
        self._copies_spin.set_update_policy(Gtk.SpinButtonUpdatePolicy.ALWAYS)
        self._copies_spin.set_width_chars(3)
        self._copies_spin.set_max_width_chars(4)
        self._copies_spin.set_alignment(0.5)
        self._copies_spin.set_hexpand(True)
        self._copies_spin.set_tooltip_text(
            f"Number of copies ({MIN_COPIES}–{MAX_COPIES})"
        )
        copies_box.pack_start(copies_label, False, False, 0)
        copies_box.pack_start(self._copies_spin, False, False, 0)
        copies_section.pack_start(copies_box, False, False, 0)
        content.pack_start(copies_section, False, False, 0)

        # Usage hint -------------------------------------------------------
        hint_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=9)
        hint_box.get_style_context().add_class("hint-box")
        hint_icon = Gtk.Image.new_from_icon_name(
            "dialog-information-symbolic", Gtk.IconSize.BUTTON
        )
        hint_icon.set_valign(Gtk.Align.START)
        hint_icon.set_margin_top(2)
        hint_box.pack_start(hint_icon, False, False, 0)
        self._hint_label = Gtk.Label(label="", xalign=0.0)
        self._hint_label.get_style_context().add_class("hint-text")
        self._hint_label.set_line_wrap(True)
        self._hint_label.set_max_width_chars(37)
        hint_box.pack_start(self._hint_label, True, True, 0)
        content.pack_start(hint_box, False, False, 0)

        scroller.add(content)
        sidebar.pack_start(scroller, True, True, 0)

        # Sidebar footer: summary + actions -------------------------------
        footer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        footer.get_style_context().add_class("sidebar-footer")
        self._stats_card = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=11
        )
        self._stats_card.get_style_context().add_class("stats-card")
        stats_icon = Gtk.Image.new_from_icon_name(
            "x-office-document-symbolic", Gtk.IconSize.LARGE_TOOLBAR
        )
        stats_icon.get_style_context().add_class("stats-icon")
        stats_icon.set_valign(Gtk.Align.CENTER)
        self._stats_card.pack_start(stats_icon, False, False, 0)
        stats_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        self._stats_title = Gtk.Label(label="", xalign=0.0)
        self._stats_title.get_style_context().add_class("stats-title")
        self._stats_title.set_ellipsize(Pango.EllipsizeMode.END)
        self._stats_sub = Gtk.Label(label="", xalign=0.0)
        self._stats_sub.get_style_context().add_class("stats-sub")
        self._stats_sub.set_ellipsize(Pango.EllipsizeMode.END)
        stats_text.pack_start(self._stats_title, False, False, 0)
        stats_text.pack_start(self._stats_sub, False, False, 0)
        self._stats_card.pack_start(stats_text, True, True, 0)
        footer.pack_start(self._stats_card, False, False, 0)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=9)
        self._cancel_btn = Gtk.Button(label="Cancel")
        self._cancel_btn.get_style_context().add_class("secondary-btn")
        self._cancel_btn.set_size_request(86, -1)
        actions.pack_start(self._cancel_btn, False, False, 0)

        self._print_btn = Gtk.Button()
        self._print_btn.get_style_context().add_class("print-btn")
        self._print_btn.set_hexpand(True)
        print_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        print_box.set_halign(Gtk.Align.CENTER)
        self._print_spinner = Gtk.Spinner()
        self._print_spinner.set_no_show_all(True)
        self._print_spinner.set_valign(Gtk.Align.CENTER)
        self._print_icon = Gtk.Image()
        self._print_icon.set_no_show_all(True)
        self._print_label = Gtk.Label(label="Print")
        print_box.pack_start(self._print_spinner, False, False, 0)
        print_box.pack_start(self._print_icon, False, False, 0)
        print_box.pack_start(self._print_label, False, False, 0)
        self._print_btn.add(print_box)
        actions.pack_start(self._print_btn, True, True, 0)
        footer.pack_start(actions, False, False, 0)
        sidebar.pack_end(footer, False, False, 0)

        return sidebar

    @staticmethod
    def _pps_layout_hint(count: int) -> str:
        if count == 1:
            return "one full page"
        if count == 2:
            return "two pages stacked or side by side"
        if count == 3:
            return "three pages in a row"
        return "four pages in a 2 × 2 grid"

    def _build_preview(self) -> Gtk.Widget:
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        panel.get_style_context().add_class("preview-panel")
        panel.set_hexpand(True)
        panel.set_vexpand(True)

        topbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        topbar.get_style_context().add_class("preview-topbar")
        kicker = Gtk.Label(label="PREVIEW", xalign=0.0)
        kicker.get_style_context().add_class("preview-kicker")
        self._preview_meta = Gtk.Label(label="", xalign=0.0)
        self._preview_meta.get_style_context().add_class("preview-meta")
        self._preview_meta.set_margin_start(4)
        self._preview_meta.set_hexpand(True)
        self._preview_meta.set_ellipsize(Pango.EllipsizeMode.END)
        topbar.pack_start(kicker, False, False, 0)
        topbar.pack_start(self._preview_meta, True, True, 0)
        topbar.pack_end(self._build_pager(), False, False, 0)
        panel.pack_start(topbar, False, False, 0)

        overlay = Gtk.Overlay()
        overlay.set_vexpand(True)
        overlay.set_hexpand(True)

        self._preview_area = Gtk.DrawingArea()
        self._preview_area.get_style_context().add_class("preview-canvas")
        self._preview_area.set_hexpand(True)
        self._preview_area.set_vexpand(True)
        self._preview_area.set_size_request(480, 360)
        self._preview_area.connect("draw", self._on_draw_preview)
        overlay.add(self._preview_area)

        self._overlay_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self._overlay_box.get_style_context().add_class("loading-pill")
        self._overlay_box.set_halign(Gtk.Align.CENTER)
        self._overlay_box.set_valign(Gtk.Align.CENTER)

        self._overlay_spinner = Gtk.Spinner()
        self._overlay_spinner.set_size_request(26, 26)
        self._overlay_box.pack_start(self._overlay_spinner, False, False, 0)

        self._overlay_error_icon = Gtk.Image.new_from_icon_name(
            "dialog-warning-symbolic", Gtk.IconSize.DIALOG
        )
        self._overlay_error_icon.set_no_show_all(True)
        self._overlay_error_icon.hide()
        self._overlay_box.pack_start(self._overlay_error_icon, False, False, 0)

        self._overlay_label = Gtk.Label(label="Reading PDFs…")
        self._overlay_label.set_justify(Gtk.Justification.CENTER)
        self._overlay_label.set_line_wrap(True)
        self._overlay_label.set_max_width_chars(46)
        self._overlay_box.pack_start(self._overlay_label, False, False, 0)

        overlay.add_overlay(self._overlay_box)
        overlay.set_overlay_pass_through(self._overlay_box, True)
        panel.pack_start(overlay, True, True, 0)
        return panel

    def _build_pager(self) -> Gtk.Widget:
        pager = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._prev_btn = Gtk.Button()
        self._prev_btn.get_style_context().add_class("nav-btn")
        self._prev_btn.set_image(
            Gtk.Image.new_from_icon_name("go-previous-symbolic", Gtk.IconSize.BUTTON)
        )
        self._prev_btn.set_relief(Gtk.ReliefStyle.NONE)
        self._prev_btn.set_tooltip_text("Previous side")
        self._prev_btn.set_valign(Gtk.Align.CENTER)
        self._side_label = Gtk.Label(label="Page 1 of 1")
        self._side_label.get_style_context().add_class("page-label")
        self._side_label.set_justify(Gtk.Justification.CENTER)
        self._next_btn = Gtk.Button()
        self._next_btn.get_style_context().add_class("nav-btn")
        self._next_btn.set_image(
            Gtk.Image.new_from_icon_name("go-next-symbolic", Gtk.IconSize.BUTTON)
        )
        self._next_btn.set_relief(Gtk.ReliefStyle.NONE)
        self._next_btn.set_tooltip_text("Next side")
        self._next_btn.set_valign(Gtk.Align.CENTER)
        pager.pack_start(self._prev_btn, False, False, 0)
        pager.pack_start(self._side_label, False, False, 0)
        pager.pack_start(self._next_btn, False, False, 0)
        return pager

    def _build_toast(self) -> None:
        self._toast = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._toast.get_style_context().add_class("toast")
        self._toast.set_halign(Gtk.Align.CENTER)
        self._toast.set_valign(Gtk.Align.END)
        self._toast.set_margin_bottom(22)
        self._toast_icon = Gtk.Label(label="✓")
        self._toast_icon.get_style_context().add_class("toast-icon")
        self._toast_text = Gtk.Label(label="")
        self._toast_text.set_ellipsize(Pango.EllipsizeMode.END)
        self._toast_text.set_max_width_chars(64)
        self._toast.pack_start(self._toast_icon, False, False, 0)
        self._toast.pack_start(self._toast_text, False, False, 0)
        self._toast.set_no_show_all(True)
        self._toast.hide()
        self._root_overlay.add_overlay(self._toast)

    def _connect_ui(self) -> None:
        self._printer_combo.connect("changed", self._on_printer_changed)
        self._media_combo.connect("changed", self._on_media_changed)
        self._copies_spin.connect("value-changed", self._on_copies_changed)
        self._refresh_btn.connect("clicked", self._on_refresh_printers)
        self._cancel_btn.connect("clicked", lambda *_: self._request_close())
        self._print_btn.connect("clicked", self._on_print_clicked)
        self._prev_btn.connect("clicked", self._on_prev_side)
        self._next_btn.connect("clicked", self._on_next_side)
        self._warning_details_btn.connect("clicked", self._on_show_failed_details)
        self.connect("delete-event", self._on_delete_event)
        self.connect("key-press-event", self._on_key_press)

        # Initial option states (guards stop the handlers from firing work).
        self._updating_orientation = True
        self._orient_buttons["portrait"].set_active(True)
        self._updating_orientation = False
        self._updating_sides = True
        self._side_buttons["simplex"].set_active(True)
        self._updating_sides = False
        self._updating_binding = True
        self._binding_buttons["long"].set_active(True)
        self._updating_binding = False
        self._updating_pps = True
        self._pps_buttons[1].set_active(True)
        self._updating_pps = False

    # ------------------------------------------------------- PDF loading

    def _start_loading(self) -> None:
        self._load_generation += 1
        generation = self._load_generation
        paths = list(self.paths)
        total = len(paths)
        self._show_overlay("Reading PDFs…", busy=True)
        if total:
            self._overlay_label.set_text(f"Reading PDFs… 0 of {total}")

        def work() -> None:
            valid: list[PdfDocument] = []
            failed: list[tuple[str, str]] = []
            for index, path in enumerate(paths):
                if self._closed or generation != self._load_generation:
                    return
                try:
                    document = load_pdf_document(path)
                except PdfLoadError as exc:
                    failed.append((path, str(exc)))
                except Exception as exc:  # defensive: never kill the loader
                    failed.append(
                        (path, str(exc) or exc.__class__.__name__)
                    )
                else:
                    valid.append(document)
                GLib.idle_add(
                    self._on_load_progress,
                    generation,
                    index + 1,
                    total,
                    os.path.basename(path),
                )
            GLib.idle_add(self._on_load_finished, generation, valid, failed)

        threading.Thread(target=work, name="pdf-loader", daemon=True).start()

    def _on_load_progress(
        self, generation: int, done: int, total: int, _name: str
    ) -> bool:
        if self._closed or generation != self._load_generation:
            return False
        if self._loading:
            self._overlay_label.set_text(f"Reading PDFs… {done} of {total}")
        return False

    def _on_load_finished(
        self,
        generation: int,
        valid: list[PdfDocument],
        failed: list[tuple[str, str]],
    ) -> bool:
        if self._closed or generation != self._load_generation:
            return False

        self.documents = valid
        self.failed = failed
        self._loading = False
        self._current_side = 0
        self._preview_generation += 1
        self._preview_cache.clear()
        self._preview_errors.clear()
        self._preview_pending.clear()
        self._rebuild_page_range_rows()

        self._update_header_subtitle()
        if failed:
            count = len(failed)
            self._warning_text.set_text(
                f"{count} {_plural(count, 'file')} couldn't be opened and will be skipped"
            )
            self._warning_box.set_no_show_all(False)
            self._warning_box.show_all()
            self._warning_box.set_no_show_all(True)
        else:
            self._warning_box.hide()

        if not valid:
            self._overlay_spinner.stop()
            self._overlay_spinner.hide()
            self._overlay_error_icon.set_no_show_all(False)
            self._overlay_error_icon.show()
            self._overlay_error_icon.set_no_show_all(True)
            self._overlay_box.get_style_context().add_class("error-pill")
            self._overlay_label.set_text(
                "None of the selected files could be opened as PDFs."
            )
            self._overlay_box.show()
        else:
            self._hide_overlay()
        self._refresh()
        return False

    # ---------------------------------------------------- overlay helpers

    def _show_overlay(
        self, text: str, *, busy: bool = False, error: bool = False
    ) -> None:
        classes = self._overlay_box.get_style_context()
        if error:
            classes.add_class("error-pill")
            self._overlay_spinner.stop()
            self._overlay_spinner.hide()
            self._overlay_error_icon.set_no_show_all(False)
            self._overlay_error_icon.show()
            self._overlay_error_icon.set_no_show_all(True)
        else:
            classes.remove_class("error-pill")
            self._overlay_error_icon.hide()
            if busy:
                self._overlay_spinner.show()
                self._overlay_spinner.start()
            else:
                self._overlay_spinner.stop()
                self._overlay_spinner.hide()
        self._overlay_label.set_text(text)
        self._overlay_box.show()

    def _hide_overlay(self) -> None:
        self._overlay_spinner.stop()
        self._overlay_box.get_style_context().remove_class("error-pill")
        self._overlay_box.hide()

    # ------------------------------------------------------------ printers

    def _reload_printers(
        self,
        initial: bool = False,
        preserve_printer_id: str | None = None,
        preserve_media_key: str | None = None,
    ) -> None:
        if initial:
            previous_id = None
            previous_media = None
        else:
            previous_id = preserve_printer_id or self._printer_combo.get_active_id()
            previous_media = preserve_media_key or self._media_combo.get_active_id()

        try:
            actual = discover_cups_printers()
            self._catalog_error = None
        except Exception as exc:
            actual = []
            self._catalog_error = str(exc) or exc.__class__.__name__

        virtual = pdf_printer()
        self._printers = list(actual) + [virtual]
        self._printer_by_id = {p.name: p for p in self._printers}

        self._updating_printer = True
        self._printer_combo.remove_all()
        for printer in self._printers:
            self._printer_combo.append(printer.name, printer.combo_label)
        target_id = previous_id if previous_id in self._printer_by_id else None
        if target_id is None:
            default = next((p for p in actual if p.is_default), None)
            if default is None and actual:
                default = actual[0]
            target_id = default.name if default is not None else PDF_PRINTER_ID
        self._printer_combo.set_active_id(target_id)
        self._updating_printer = False

        self._apply_printer_selection(
            self._printer_by_id[target_id], preserve_media_key=previous_media
        )

    def _apply_printer_selection(
        self, printer: PrinterInfo, preserve_media_key: str | None
    ) -> None:
        options = printer.media
        key = preserve_media_key
        if key is None or media_option_for_key(options, key) is None:
            key = printer.default_media_key
        if media_option_for_key(options, key) is None:
            key = options[0].key if options else "A4"

        self._updating_media = True
        self._media_combo.remove_all()
        for option in options:
            self._media_combo.append(option.key, option.label)
        self._media_combo.set_active_id(key)
        self._updating_media = False

        # Duplex depends on the chosen printer. When switching to a simplex
        # printer while Duplex is selected, fall back to Simplex cleanly.
        can_duplex = printer.duplex_supported
        if not can_duplex and self._sides == "duplex":
            self._sides = "simplex"
        self._sync_sides_buttons()
        self._binding_revealer.set_reveal_child(self._sides == "duplex")

        # Pick a supported binding if only one is available.
        if not printer.duplex_long and printer.duplex_short:
            self._binding = "short"
        elif not printer.duplex_short and printer.duplex_long:
            self._binding = "long"
        self._sync_binding_buttons()
        self._update_duplex_availability(printer)

        self._current_side = 0
        self._update_printer_status()
        self._refresh()

    def _sync_sides_buttons(self) -> None:
        self._updating_sides = True
        for key, button in self._side_buttons.items():
            button.set_active(key == self._sides)
        self._updating_sides = False

    def _sync_binding_buttons(self) -> None:
        self._updating_binding = True
        for key, button in self._binding_buttons.items():
            button.set_active(key == self._binding)
        self._updating_binding = False

    def _update_duplex_availability(self, printer: PrinterInfo | None = None) -> None:
        if printer is None:
            printer = self._current_printer()
        can_duplex = printer.duplex_supported
        duplex_btn = self._side_buttons["duplex"]
        duplex_btn.set_sensitive(can_duplex)
        if can_duplex:
            duplex_btn.set_tooltip_text(
                "Print on both sides of each sheet"
            )
        else:
            duplex_btn.set_tooltip_text(
                f"“{printer.display_name}” doesn't support duplex printing"
            )

        long_btn = self._binding_buttons["long"]
        short_btn = self._binding_buttons["short"]
        long_btn.set_sensitive(printer.duplex_long)
        short_btn.set_sensitive(printer.duplex_short)
        if printer.duplex_long:
            long_btn.set_tooltip_text(
                "Flip on the long edge — like a book in portrait or a calendar in landscape"
            )
        else:
            long_btn.set_tooltip_text(
                f"“{printer.display_name}” doesn't support long-edge binding"
            )
        if printer.duplex_short:
            short_btn.set_tooltip_text(
                "Flip on the short edge — like a flip notepad"
            )
        else:
            short_btn.set_tooltip_text(
                f"“{printer.display_name}” doesn't support short-edge binding"
            )

    def _current_printer(self) -> PrinterInfo:
        selected = self._printer_combo.get_active_id()
        if selected and selected in self._printer_by_id:
            return self._printer_by_id[selected]
        return pdf_printer()

    def _current_media(self):
        printer = self._current_printer()
        key = self._media_combo.get_active_id()
        option = media_option_for_key(printer.media, key) if key else None
        if option is not None:
            return option
        option = media_option_for_key(printer.media, printer.default_media_key)
        if option is not None:
            return option
        if printer.media:
            return printer.media[0]
        return DEFAULT_MEDIA_OPTION

    def _current_settings(self) -> PrintSettings:
        printer = self._current_printer()
        sides = self._sides
        binding = self._binding
        if not printer.duplex_supported:
            sides = "simplex"
        return PrintSettings(
            media=self._current_media(),
            orientation=self._orientation,
            pages_per_side=self._pages_per_side,
            sides=sides,
            binding=binding,
        )

    def _current_copies(self) -> int:
        return min(
            MAX_COPIES,
            max(MIN_COPIES, int(self._copies_spin.get_value_as_int())),
        )

    def _page_spin(self, value: int, page_count: int, tip: str) -> Gtk.SpinButton:
        adjustment = Gtk.Adjustment(
            value=value,
            lower=1,
            upper=page_count,
            step_increment=1,
            page_increment=1,
            page_size=0,
        )
        spin = Gtk.SpinButton(
            adjustment=adjustment, climb_rate=1.0, digits=0
        )
        spin.set_numeric(True)
        spin.set_wrap(False)
        spin.set_snap_to_ticks(False)
        spin.set_update_policy(Gtk.SpinButtonUpdatePolicy.ALWAYS)
        spin.set_width_chars(3)
        spin.set_max_width_chars(4)
        spin.set_alignment(0.5)
        spin.set_hexpand(True)
        spin.set_tooltip_text(tip)
        return spin

    def _rebuild_page_range_rows(self) -> None:
        """Create one From/To row per loaded PDF, bounded by its page count."""

        for child in self._range_rows.get_children():
            self._range_rows.remove(child)
            child.destroy()
        self._page_range_spins = []
        self._updating_page_range = True
        try:
            for index, document in enumerate(self.documents):
                count = document.page_count
                file_box = Gtk.Box(
                    orientation=Gtk.Orientation.VERTICAL, spacing=4
                )

                header = Gtk.Box(
                    orientation=Gtk.Orientation.HORIZONTAL, spacing=6
                )
                name_label = Gtk.Label(label=document.name, xalign=0.0)
                name_label.get_style_context().add_class("field-label")
                name_label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
                name_label.set_hexpand(True)
                name_label.set_tooltip_text(document.name)
                count_label = Gtk.Label(
                    label=f"of {count} {_plural(count, 'page')}", xalign=1.0
                )
                count_label.get_style_context().add_class("field-hint")
                header.pack_start(name_label, True, True, 0)
                header.pack_end(count_label, False, False, 0)
                file_box.pack_start(header, False, False, 0)

                controls = Gtk.Box(
                    orientation=Gtk.Orientation.HORIZONTAL, spacing=6
                )
                from_label = Gtk.Label(label="From", xalign=0.0)
                from_label.get_style_context().add_class("field-hint")
                to_label = Gtk.Label(label="To", xalign=0.0)
                to_label.get_style_context().add_class("field-hint")
                from_spin = self._page_spin(
                    1,
                    count,
                    f"First page of {document.name} to print (1–{count})",
                )
                to_spin = self._page_spin(
                    count,
                    count,
                    f"Last page of {document.name} to print (1–{count})",
                )
                controls.pack_start(from_label, False, False, 0)
                controls.pack_start(from_spin, True, True, 0)
                controls.pack_start(to_label, False, False, 0)
                controls.pack_start(to_spin, True, True, 0)
                file_box.pack_start(controls, False, False, 0)

                self._range_rows.pack_start(file_box, False, False, 0)
                self._page_range_spins.append((from_spin, to_spin))
                from_spin.connect(
                    "value-changed", self._on_page_range_from_changed, index
                )
                to_spin.connect(
                    "value-changed", self._on_page_range_to_changed, index
                )
        finally:
            self._updating_page_range = False

        if self.documents:
            self._range_section.set_no_show_all(False)
            self._range_section.show_all()
            self._range_section.set_no_show_all(True)
        else:
            self._range_section.hide()

    def _page_range_at(self, index: int) -> tuple[int, int] | None:
        if (
            not (0 <= index < len(self.documents))
            or index >= len(self._page_range_spins)
        ):
            return None
        count = self.documents[index].page_count
        from_spin, to_spin = self._page_range_spins[index]
        first = max(1, min(count, int(from_spin.get_value_as_int())))
        last = max(1, min(count, int(to_spin.get_value_as_int())))
        if first > last:
            first, last = last, first
        return (first, last)

    def _current_page_ranges(self) -> list[tuple[int, int]] | None:
        if not self.documents or len(self._page_range_spins) != len(self.documents):
            return None
        ranges: list[tuple[int, int]] = []
        for index in range(len(self.documents)):
            page_range = self._page_range_at(index)
            if page_range is None:  # pragma: no cover - defensive
                return None
            ranges.append(page_range)
        return ranges

    def _update_printer_status(self) -> None:
        printer = self._current_printer()
        dot = self._status_dot.get_style_context()
        for name in ("status-ok", "status-busy", "status-warn", "status-muted"):
            dot.remove_class(name)
        if printer.virtual and self._catalog_error and len(self._printers) == 1:
            dot.add_class("status-warn")
            self._status_text.set_text("No printers found — CUPS unavailable")
            self._status_text.set_tooltip_text(self._catalog_error)
            return
        dot.add_class(f"status-{printer.status_level}")
        self._status_text.set_text(printer.status_text)
        tip = printer.details_tooltip
        if self._catalog_error:
            tip += f"\n\nCUPS: {self._catalog_error}"
        self._status_text.set_tooltip_text(tip)

    def _on_printer_changed(self, *_args) -> None:
        if self._updating_printer:
            return
        selected = self._printer_combo.get_active_id()
        printer = self._printer_by_id.get(selected or "")
        if printer is None:
            return
        self._apply_printer_selection(
            printer, preserve_media_key=self._media_combo.get_active_id()
        )

    def _on_media_changed(self, *_args) -> None:
        if self._updating_media:
            return
        self._current_side = 0
        self._refresh()

    def _on_copies_changed(self, *_args) -> None:
        self._refresh()

    def _on_page_range_from_changed(
        self, spin: Gtk.SpinButton, index: int
    ) -> None:
        if self._updating_page_range:
            return
        if not (0 <= index < len(self.documents)):
            return
        if index >= len(self._page_range_spins):
            return
        count = self.documents[index].page_count
        first = max(1, min(count, int(spin.get_value_as_int())))
        _from, to_spin = self._page_range_spins[index]
        last = max(1, min(count, int(to_spin.get_value_as_int())))
        if first > last:
            # Raising From past To moves To along with it.
            self._updating_page_range = True
            try:
                to_spin.set_value(first)
            finally:
                self._updating_page_range = False
        self._current_side = 0
        self._refresh()

    def _on_page_range_to_changed(
        self, spin: Gtk.SpinButton, index: int
    ) -> None:
        if self._updating_page_range:
            return
        if not (0 <= index < len(self.documents)):
            return
        if index >= len(self._page_range_spins):
            return
        count = self.documents[index].page_count
        last = max(1, min(count, int(spin.get_value_as_int())))
        from_spin, _to = self._page_range_spins[index]
        first = max(1, min(count, int(from_spin.get_value_as_int())))
        if last < first:
            # Lowering To below From moves From back with it.
            self._updating_page_range = True
            try:
                from_spin.set_value(last)
            finally:
                self._updating_page_range = False
        self._current_side = 0
        self._refresh()

    def _on_refresh_printers(self, *_args) -> None:
        if self._busy or self._finishing:
            return
        self._reload_printers(initial=False)

    # ----------------------------------------------------------- settings

    def _on_sides_toggled(self, button: Gtk.ToggleButton, value: str) -> None:
        if self._updating_sides:
            return
        if button.get_active():
            if value == "duplex" and not button.get_sensitive():
                self._sync_sides_buttons()
                return
            self._sides = value
            self._sync_sides_buttons()
            self._binding_revealer.set_reveal_child(value == "duplex")
            self._current_side = 0
            self._update_hint_text()
            self._refresh()
        elif self._sides == value:
            # Clicking the already selected option keeps it selected.
            self._sync_sides_buttons()

    def _on_binding_toggled(self, button: Gtk.ToggleButton, value: str) -> None:
        if self._updating_binding:
            return
        if button.get_active():
            if not button.get_sensitive():
                self._sync_binding_buttons()
                return
            self._binding = value
            self._sync_binding_buttons()
            self._current_side = 0
            self._refresh()
        elif self._binding == value:
            self._sync_binding_buttons()

    def _on_orientation_toggled(
        self, button: Gtk.ToggleButton, value: str
    ) -> None:
        if self._updating_orientation:
            return
        if button.get_active():
            self._orientation = value
            self._updating_orientation = True
            for key, other in self._orient_buttons.items():
                other.set_active(key == value)
            self._updating_orientation = False
            self._current_side = 0
            self._refresh()
        elif self._orientation == value:
            # Clicking the already selected option keeps it selected.
            self._updating_orientation = True
            button.set_active(True)
            self._updating_orientation = False

    def _on_pps_toggled(self, button: Gtk.ToggleButton, value: int) -> None:
        if self._updating_pps:
            return
        if button.get_active():
            self._pages_per_side = value
            self._updating_pps = True
            for key, other in self._pps_buttons.items():
                other.set_active(key == value)
            self._updating_pps = False
            self._current_side = 0
            self._refresh()
        elif self._pages_per_side == value:
            self._updating_pps = True
            button.set_active(True)
            self._updating_pps = False

    def _on_prev_side(self, *_args) -> None:
        if self._current_side > 0:
            self._current_side -= 1
            self._refresh()

    def _on_next_side(self, *_args) -> None:
        plan = self._build_plan()
        if plan is not None and self._current_side < plan.total_sides - 1:
            self._current_side += 1
            self._refresh()

    def _update_hint_text(self, settings: PrintSettings | None = None) -> None:
        if settings is None:
            settings = self._current_settings()
        if settings.is_duplex:
            text = (
                "Every PDF starts on the front of a new sheet. A blank back "
                "side is added when a file would otherwise end on a front."
            )
        else:
            text = (
                "Every PDF starts on a new page. Pages fill each side left to "
                "right, top to bottom; unused slots stay blank."
            )
        self._hint_label.set_text(text)

    # ------------------------------------------------------------- refresh

    def _build_plan(self) -> PrintPlan | None:
        if not self.documents:
            return None
        return build_plan(
            [document.page_count for document in self.documents],
            self._current_settings(),
            page_ranges=self._current_page_ranges(),
        )

    def _update_header_subtitle(self) -> None:
        total = len(self.paths)
        if self._loading:
            text = f"{total} {_plural(total, 'PDF')} selected"
        elif not self.documents:
            text = "No printable PDFs"
        else:
            ready = len(self.documents)
            text = f"{ready} {_plural(ready, 'PDF')} ready"
            if self.failed:
                skipped = len(self.failed)
                text += f" · {skipped} skipped"
        self._header_subtitle.set_text(text)

    def _plan_tooltip(self, plan: PrintPlan, settings: PrintSettings) -> str:
        lines = ["Order (sorted by file name):"]
        for index, file_plan in enumerate(plan.files, 1):
            if index > 8:
                remaining = len(plan.files) - 8
                lines.append(f"…and {remaining} more PDF{'' if remaining == 1 else 's'}")
                break
            document = self.documents[file_plan.file_index]
            if settings.is_duplex and file_plan.side_indices:
                start = (
                    f"starts sheet {file_plan.start_sheet} "
                    f"{file_plan.start_side} of the sheet"
                )
            elif file_plan.side_indices:
                start = f"starts page {file_plan.side_indices[0] + 1}"
            else:  # pragma: no cover - every plan has at least one side
                start = ""
            partial_range = (
                file_plan.page_range is not None
                and file_plan.page_range != (1, file_plan.page_count)
            )
            if partial_range:
                first_page, last_page = file_plan.page_range or (1, 1)
                pages_text = (
                    f"pages {first_page}–{last_page} of {file_plan.page_count} "
                    f"({last_page - first_page + 1} selected)"
                )
            else:
                pages_text = (
                    f"{file_plan.page_count} "
                    f"{_plural(file_plan.page_count, 'page')}"
                )
            lines.append(f"{index}. {document.name} — {pages_text}, {start}")
        if plan.blank_sides:
            lines.append("")
            lines.append(
                f"{plan.blank_sides} blank back "
                f"{_plural(plan.blank_sides, 'side')} added so every PDF "
                "starts on the front of a new sheet."
            )
        lines.append("")
        lines.append(
            f"Source pages: {plan.source_pages} · Output sides: "
            f"{plan.total_sides} · Sheets: {plan.sheets}"
        )
        return "\n".join(lines)

    def _refresh(self) -> None:
        if not hasattr(self, "_stats_title"):
            return
        settings = self._current_settings()
        plan = self._build_plan()
        total_sides = plan.total_sides if plan is not None else 0
        copies = self._current_copies()
        copies_suffix = f" · {copies} copies" if copies > 1 else ""

        duplex_suffix = (
            f"Duplex {settings.binding}-edge"
            if settings.is_duplex
            else "Simplex"
        )
        partial_ranges = (
            [
                file_plan.page_range
                for file_plan in plan.files
                if file_plan.page_range is not None
                and file_plan.page_range != (1, file_plan.page_count)
            ]
            if plan is not None
            else []
        )
        if len(partial_ranges) == 1:
            first_page, last_page = partial_ranges[0]
            range_prefix = f"Pages {first_page}–{last_page} · "
        elif partial_ranges:
            range_prefix = f"{len(partial_ranges)} page ranges · "
        else:
            range_prefix = ""
        option_suffix = (
            f"{range_prefix}{settings.pages_per_side} per side · "
            f"{settings.media.short_label} {settings.orientation.title()} · "
            f"{duplex_suffix}{copies_suffix}"
        )

        if self._loading:
            title = "Reading PDFs…"
            sub = f"{len(self.paths)} {_plural(len(self.paths), 'PDF')} selected"
            self._stats_card.set_tooltip_text(
                "Reading page counts and page sizes from the selected PDFs."
            )
        elif plan is None:
            title = "No printable PDFs"
            sub = "Choose different files and try again"
            self._stats_card.set_tooltip_text(None)
        else:
            self._current_side = max(0, min(self._current_side, total_sides - 1))
            count = len(self.documents)
            if settings.is_duplex:
                title = (
                    f"{count} {_plural(count, 'PDF')} · "
                    f"{plan.sheets} {_plural(plan.sheets, 'sheet')} · "
                    f"{total_sides} {_plural(total_sides, 'side')}"
                )
            else:
                title = (
                    f"{count} {_plural(count, 'PDF')} · "
                    f"{total_sides} {_plural(total_sides, 'page')}"
                )
            sub = option_suffix
            tip = self._plan_tooltip(plan, settings)
            if copies > 1:
                tip += (
                    f"\n\nCopies: {copies} (each copy repeats the full output)"
                )
            self._stats_card.set_tooltip_text(tip)

        self._stats_title.set_text(title)
        self._stats_title.set_tooltip_text(title)
        self._stats_sub.set_text(sub)
        self._stats_sub.set_tooltip_text(
            self._stats_card.get_tooltip_text() or option_suffix
        )

        self._preview_meta.set_text(option_suffix)
        self._preview_meta.set_tooltip_text(option_suffix)
        self._update_hint_text(settings)

        if self._loading:
            self._side_label.set_text("Reading PDFs…")
            self._prev_btn.set_sensitive(False)
            self._next_btn.set_sensitive(False)
        elif plan is None or total_sides == 0:
            self._side_label.set_text("No pages")
            self._prev_btn.set_sensitive(False)
            self._next_btn.set_sensitive(False)
        else:
            self._side_label.set_text(plan.side_position_text(self._current_side))
            self._prev_btn.set_sensitive(self._current_side > 0)
            self._next_btn.set_sensitive(self._current_side < total_sides - 1)
            self._ensure_preview_images()
            self._update_preview_overlay()

        self._update_print_button()
        self._preview_area.queue_draw()

    def _print_button_texts(self, printer: PrinterInfo) -> tuple[str, str, str]:
        copies = self._current_copies()
        copies_suffix = f" · {copies} copies" if copies > 1 else ""
        if printer.virtual:
            return (
                "Save PDF…",
                "document-save-symbolic",
                f"Save the composed print document as a PDF file{copies_suffix}",
            )
        return (
            "Print",
            "printer-symbolic",
            f"Print to {printer.display_name}{copies_suffix}",
        )

    def _update_print_button(self) -> None:
        if self._busy or self._finishing:
            return
        printer = self._current_printer()
        label, icon, tip = self._print_button_texts(printer)
        self._print_btn.set_tooltip_text(tip)
        if self._loading:
            self._set_print_button("Preparing…", icon, sensitive=False)
        elif not self.documents:
            self._set_print_button(label, icon, sensitive=False)
        else:
            self._set_print_button(label, icon, sensitive=True)

    def _set_print_button(
        self,
        label: str,
        icon_name: str,
        sensitive: bool,
        spinning: bool = False,
    ) -> None:
        self._print_label.set_text(label)
        self._print_btn.set_sensitive(sensitive)
        if spinning:
            self._print_icon.hide()
            self._print_spinner.show()
            self._print_spinner.start()
        else:
            self._print_spinner.stop()
            self._print_spinner.hide()
            if icon_name:
                self._print_icon.set_from_icon_name(icon_name, Gtk.IconSize.BUTTON)
            self._print_icon.show()

    def _set_settings_sensitive(self, sensitive: bool) -> None:
        for widget in (
            self._printer_combo,
            self._refresh_btn,
            self._media_combo,
            self._copies_spin,
            self._cancel_btn,
            *self._orient_buttons.values(),
            *self._side_buttons.values(),
            *self._binding_buttons.values(),
            *self._pps_buttons.values(),
            *(
                spin
                for spins in self._page_range_spins
                for spin in spins
            ),
        ):
            widget.set_sensitive(sensitive)
        if sensitive:
            self._update_duplex_availability(self._current_printer())

    def _begin_busy(self, label: str) -> None:
        self._busy = True
        self._set_settings_sensitive(False)
        self._set_print_button(label, "", sensitive=False, spinning=True)

    def _end_busy(self) -> None:
        self._busy = False
        self._set_settings_sensitive(True)
        self._update_print_button()

    # ---------------------------------------------------- preview loading

    @staticmethod
    def _side_keys(plan: PrintPlan, side_index: int) -> list[tuple[int, int]]:
        if not (0 <= side_index < len(plan.sides)):
            return []
        side = plan.sides[side_index]
        if side.blank_separator:
            return []
        return [
            (slot.file_index, slot.page_index)
            for slot in side.slots
            if slot is not None
        ]

    def _ensure_preview_images(self) -> None:
        if self._loading or not self.documents:
            return
        plan = self._build_plan()
        if plan is None or not (0 <= self._current_side < len(plan.sides)):
            return
        keys = self._side_keys(plan, self._current_side)
        missing = [
            key
            for key in keys
            if key not in self._preview_cache
            and key not in self._preview_errors
            and key not in self._preview_pending
        ]
        if not missing:
            return
        generation = self._preview_generation
        documents = list(self.documents)
        self._preview_pending.update(missing)

        def work() -> None:
            for key in missing:
                if self._closed or generation != self._preview_generation:
                    return
                file_index, page_index = key
                try:
                    data = render_page_png(
                        documents[file_index].path, page_index, PREVIEW_MAX_PIXELS
                    )
                except Exception as exc:
                    message = str(exc) or exc.__class__.__name__
                    GLib.idle_add(
                        self._on_preview_failed, generation, key, message
                    )
                else:
                    GLib.idle_add(self._on_preview_loaded, generation, key, data)

        threading.Thread(target=work, name="pdf-preview", daemon=True).start()

    def _on_preview_loaded(
        self, generation: int, key: tuple[int, int], data: bytes
    ) -> bool:
        if self._closed or generation != self._preview_generation:
            return False
        self._preview_pending.discard(key)
        try:
            loader = GdkPixbuf.PixbufLoader.new_with_type("png")
            loader.write(data)
            loader.close()
            pixbuf = loader.get_pixbuf()
            if pixbuf is None:
                raise ValueError("empty image")
        except Exception as exc:
            self._preview_errors[key] = f"Could not decode preview ({exc})"
        else:
            self._preview_cache[key] = pixbuf
            self._preview_errors.pop(key, None)
        self._update_preview_overlay()
        self._preview_area.queue_draw()
        return False

    def _on_preview_failed(
        self, generation: int, key: tuple[int, int], message: str
    ) -> bool:
        if self._closed or generation != self._preview_generation:
            return False
        self._preview_pending.discard(key)
        self._preview_errors[key] = message
        self._update_preview_overlay()
        self._preview_area.queue_draw()
        return False

    def _update_preview_overlay(self) -> None:
        if self._closed or self._loading or not self.documents:
            return
        plan = self._build_plan()
        if plan is None or plan.total_sides == 0:
            return
        side_index = max(0, min(self._current_side, plan.total_sides - 1))
        keys = self._side_keys(plan, side_index)
        if not keys:
            self._hide_overlay()
            return
        unresolved = [key for key in keys if key not in self._preview_cache]
        if not unresolved:
            self._hide_overlay()
        elif any(key in self._preview_pending for key in unresolved):
            self._show_overlay("Rendering preview…", busy=True)
        elif all(key in self._preview_errors for key in unresolved):
            if len(unresolved) == len(keys):
                detail = self._preview_errors[unresolved[0]]
                self._show_overlay(f"Preview unavailable\n{detail}", error=True)
            else:
                # Some pages rendered; failed slots show their own caption.
                self._hide_overlay()
        else:
            self._hide_overlay()

    # ------------------------------------------------------- preview draw

    @staticmethod
    def _rounded_rect(
        cr: cairo.Context, x: float, y: float, w: float, h: float, radius: float
    ) -> None:
        radius = max(0.0, min(radius, w / 2.0, h / 2.0))
        cr.new_sub_path()
        cr.arc(x + w - radius, y + radius, radius, -math.pi / 2, 0)
        cr.arc(x + w - radius, y + h - radius, radius, 0, math.pi / 2)
        cr.arc(x + radius, y + h - radius, radius, math.pi / 2, math.pi)
        cr.arc(x + radius, y + radius, radius, math.pi, 3 * math.pi / 2)
        cr.close_path()

    @staticmethod
    def _draw_centered_markup(
        widget: Gtk.Widget,
        cr: cairo.Context,
        markup: str,
        center_x: float,
        center_y: float,
        width: float | None = None,
    ) -> None:
        layout = widget.create_pango_layout("")
        layout.set_markup(markup, -1)
        if width is not None:
            layout.set_width(max(1, int(width * Pango.SCALE)))
            layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        layout.set_alignment(Pango.Alignment.CENTER)
        text_w, text_h = layout.get_pixel_size()
        cr.save()
        cr.move_to(center_x - text_w / 2.0, center_y - text_h / 2.0)
        PangoCairo.show_layout(cr, layout)
        cr.restore()

    @staticmethod
    def _draw_pixbuf(
        cr: cairo.Context,
        pixbuf: GdkPixbuf.Pixbuf,
        x: float,
        y: float,
        width: float,
        height: float,
        rotation: int,
    ) -> None:
        """Draw a page pixbuf filling ``(x, y, width, height)``.

        ``rotation`` follows the PDF convention used by the composer: 90 is a
        counter-clockwise quarter turn of the source page.
        """

        pw = pixbuf.get_width()
        ph = pixbuf.get_height()
        if pw <= 0 or ph <= 0 or width <= 0 or height <= 0:
            return
        cr.save()
        if rotation % 360 == 0:
            cr.translate(x, y)
            cr.scale(width / pw, height / ph)
            Gdk.cairo_set_source_pixbuf(cr, pixbuf, 0.0, 0.0)
            cr.get_source().set_filter(cairo.FILTER_GOOD)
            cr.rectangle(0.0, 0.0, pw, ph)
            cr.fill()
        elif rotation % 360 == 90:
            # Cairo's Y axis points down, so a negative angle is a visual
            # counter-clockwise turn, matching pypdf's rotate(90).
            cr.translate(x + width / 2.0, y + height / 2.0)
            cr.rotate(-math.pi / 2.0)
            cr.scale(height / pw, width / ph)
            Gdk.cairo_set_source_pixbuf(cr, pixbuf, -pw / 2.0, -ph / 2.0)
            cr.get_source().set_filter(cairo.FILTER_GOOD)
            cr.rectangle(-pw / 2.0, -ph / 2.0, pw, ph)
            cr.fill()
        else:
            # Only 0 and 90 are produced by content_rotation().
            scale = min(width / pw, height / ph)
            draw_w, draw_h = pw * scale, ph * scale
            cr.translate(x + (width - draw_w) / 2.0, y + (height - draw_h) / 2.0)
            cr.scale(scale, scale)
            Gdk.cairo_set_source_pixbuf(cr, pixbuf, 0.0, 0.0)
            cr.get_source().set_filter(cairo.FILTER_GOOD)
            cr.rectangle(0.0, 0.0, pw, ph)
            cr.fill()
        cr.restore()

    def _draw_plan_side(
        self,
        widget: Gtk.DrawingArea,
        cr: cairo.Context,
        plan: PrintPlan,
        settings: PrintSettings,
        page_x: float,
        page_y: float,
        page_w: float,
        page_h: float,
    ) -> None:
        if not (0 <= self._current_side < len(plan.sides)):
            return
        side = plan.sides[self._current_side]
        if side.blank_separator:
            markup = (
                '<span font_desc="Sans Bold 13" foreground="#75858f">'
                "Blank back side</span>\n"
                '<span font_desc="Sans 10" foreground="#95a3ab">'
                "The next PDF starts on the front of a new sheet.</span>"
            )
            self._draw_centered_markup(
                widget,
                cr,
                markup,
                page_x + page_w / 2.0,
                page_y + page_h / 2.0,
                width=min(page_w * 0.74, 340.0),
            )
            return

        sx = page_w / settings.page_width_pt
        sy = page_h / settings.page_height_pt
        cells = settings.cells()
        error_markup = (
            '<span font_desc="Sans 9.5" foreground="#7d8e98">'
            "Preview unavailable</span>"
        )
        for cell, slot in zip(cells, side.slots):
            bx = page_x + cell.x * sx
            by = page_y + cell.y * sy
            bw = cell.width * sx
            bh = cell.height * sy
            if slot is None:
                # Unused slot: show its footprint lightly so it is obvious
                # that nothing is printed there.
                cr.save()
                self._rounded_rect(cr, bx, by, bw, bh, 3.0)
                cr.set_source_rgba(0.07, 0.14, 0.18, 0.028)
                cr.fill_preserve()
                cr.set_source_rgba(0.07, 0.14, 0.18, 0.13)
                cr.set_line_width(0.9)
                cr.set_dash([4.0, 3.5])
                cr.stroke()
                cr.restore()
                continue

            key = (slot.file_index, slot.page_index)
            pixbuf = self._preview_cache.get(key)
            if pixbuf is not None:
                doc = self.documents[slot.file_index]
                source_w, source_h = doc.page_sizes_pt[slot.page_index]
                rotation = content_rotation(
                    source_w, source_h, cell.width, cell.height
                )
                draw_w, draw_h, off_x, off_y = fit_rotated(
                    source_w,
                    source_h,
                    rotation,
                    cell.width,
                    cell.height,
                )
                tx = bx + off_x * sx
                ty = by + off_y * sy
                tw = draw_w * sx
                th = draw_h * sy
                self._draw_pixbuf(cr, pixbuf, tx, ty, tw, th, rotation)
                cr.save()
                self._rounded_rect(cr, tx, ty, tw, th, 1.2)
                cr.set_source_rgba(0.0, 0.0, 0.0, 0.16)
                cr.set_line_width(0.8)
                cr.stroke()
                cr.restore()
            else:
                cr.save()
                self._rounded_rect(cr, bx, by, bw, bh, 3.0)
                cr.set_source_rgba(0.62, 0.69, 0.73, 0.17)
                cr.fill_preserve()
                cr.set_source_rgba(0.45, 0.55, 0.61, 0.36)
                cr.set_line_width(0.9)
                cr.set_dash([4.0, 3.5])
                cr.stroke()
                cr.restore()
                if key in self._preview_errors:
                    cr.set_source_rgb(0.42, 0.5, 0.55)
                    self._draw_centered_markup(
                        widget,
                        cr,
                        error_markup,
                        bx + bw / 2.0,
                        by + bh / 2.0,
                        width=max(20.0, bw - 18.0),
                    )

    def _on_draw_preview(self, widget: Gtk.DrawingArea, cr: cairo.Context) -> bool:
        width = widget.get_allocated_width()
        height = widget.get_allocated_height()
        if width <= 1 or height <= 1:
            return False

        # Canvas background: subtle vertical gradient.
        gradient = cairo.LinearGradient(0, 0, 0, height)
        gradient.add_color_stop_rgb(0.0, *PREVIEW_BG_TOP)
        gradient.add_color_stop_rgb(1.0, *PREVIEW_BG_BOTTOM)
        cr.set_source(gradient)
        cr.paint()

        settings = self._current_settings()
        plan = self._build_plan() if not self._loading else None
        page_w_pt = settings.page_width_pt
        page_h_pt = settings.page_height_pt

        pad_x = 42.0
        pad_top = 18.0
        pad_bottom = 32.0
        avail_w = max(40.0, width - 2 * pad_x)
        avail_h = max(40.0, height - pad_top - pad_bottom)
        scale = min(avail_w / page_w_pt, avail_h / page_h_pt)
        page_w = page_w_pt * scale
        page_h = page_h_pt * scale
        page_x = (width - page_w) / 2.0
        page_y = pad_top + (avail_h - page_h) / 2.0

        # Soft stacked shadow under the sheet.
        for spread, dy, alpha in (
            (30.0, 16.0, 0.07),
            (20.0, 12.0, 0.10),
            (10.0, 8.0, 0.14),
            (3.0, 4.0, 0.20),
        ):
            cr.set_source_rgba(0.0, 0.0, 0.0, alpha)
            self._rounded_rect(
                cr,
                page_x - spread / 2.0,
                page_y - spread / 2.0 + dy,
                page_w + spread,
                page_h + spread,
                4.0 + spread / 2.0,
            )
            cr.fill()

        # The sheet of paper.
        self._rounded_rect(cr, page_x, page_y, page_w, page_h, 2.5)
        cr.set_source_rgb(*PAPER)
        cr.fill()

        if plan is not None and plan.total_sides:
            self._draw_plan_side(
                widget, cr, plan, settings, page_x, page_y, page_w, page_h
            )

        # Hairline around the sheet so even an all-white page has an edge.
        self._rounded_rect(
            cr, page_x + 0.5, page_y + 0.5, page_w - 1.0, page_h - 1.0, 2.5
        )
        cr.set_source_rgba(0.0, 0.0, 0.0, 0.22)
        cr.set_line_width(1.0)
        cr.stroke()
        return False

    # ------------------------------------------------------------- printing

    def _on_print_clicked(self, *_args) -> None:
        if self._busy or self._finishing or self._loading or not self.documents:
            return
        printer = self._current_printer()
        settings = self._current_settings()
        copies = self._current_copies()
        plan = self._build_plan()
        if plan is None or plan.total_sides == 0:
            return
        paths = [document.path for document in self.documents]
        if printer.virtual:
            destination = self._choose_pdf_path()
            if not destination:
                return
            self._start_pdf_export(destination, paths, plan, settings, copies)
        else:
            self._start_print_job(printer, paths, plan, settings, copies)

    def _job_title(self, settings: PrintSettings) -> str:
        if len(self.documents) == 1:
            return self.documents[0].name
        return (
            f"{len(self.documents)} PDFs - "
            f"{settings.pages_per_side}-up {settings.orientation}"
        )

    def _start_print_job(
        self,
        printer: PrinterInfo,
        paths: list[str],
        plan: PrintPlan,
        settings: PrintSettings,
        copies: int = 1,
    ) -> None:
        title = self._job_title(settings)
        temp_dir = tempfile.mkdtemp(prefix="print-pdfs-")
        pdf_path = os.path.join(temp_dir, "print-job.pdf")
        self._begin_busy("Sending to printer…")

        def work() -> None:
            try:
                build_output_pdf(paths, pdf_path, settings, plan, title=title)
                job_id = submit_print_job(
                    printer, pdf_path, title, settings, copies=copies
                )
            except Exception as exc:
                message = str(exc) or exc.__class__.__name__
                shutil.rmtree(temp_dir, ignore_errors=True)
                GLib.idle_add(self._on_print_failed, message)
            else:
                shutil.rmtree(temp_dir, ignore_errors=True)
                GLib.idle_add(
                    self._on_print_finished, job_id, printer.display_name, copies
                )

        threading.Thread(target=work, name="pdf-print-job", daemon=True).start()

    def _on_print_finished(
        self, job_id: int, printer_display: str, copies: int = 1
    ) -> bool:
        if self._closed:
            return False
        self._busy = False
        self._finishing = True
        self._set_settings_sensitive(False)
        self._set_print_button(
            "Sent", "object-select-symbolic", sensitive=False
        )
        copies_part = f" · {copies} copies" if copies > 1 else ""
        self._show_toast(
            f"Sent to {printer_display}{copies_part} · Job #{job_id}",
            icon="✓",
            seconds=4.0,
        )
        self._close_timeout_id = GLib.timeout_add(1900, self._close_after_print)
        return False

    def _close_after_print(self) -> bool:
        self._close_timeout_id = 0
        if not self._closed:
            self._request_close()
        return False

    def _on_print_failed(self, message: str) -> bool:
        if self._closed:
            return False
        self._end_busy()
        self._show_message(
            "Couldn't print the PDFs",
            message,
            Gtk.MessageType.ERROR,
        )
        return False

    def _start_pdf_export(
        self,
        destination: str,
        paths: list[str],
        plan: PrintPlan,
        settings: PrintSettings,
        copies: int = 1,
    ) -> None:
        title = self._job_title(settings)
        self._begin_busy("Saving PDF…")

        def work() -> None:
            try:
                sides = build_output_pdf(
                    paths,
                    destination,
                    settings,
                    plan,
                    title=title,
                    copies=copies,
                )
            except Exception as exc:
                message = str(exc) or exc.__class__.__name__
                GLib.idle_add(self._on_pdf_export_failed, message)
            else:
                GLib.idle_add(
                    self._on_pdf_export_finished, destination, sides, copies
                )

        threading.Thread(target=work, name="pdf-export", daemon=True).start()

    def _on_pdf_export_finished(
        self, destination: str, sides: int, copies: int = 1
    ) -> bool:
        if self._closed:
            return False
        self._end_busy()
        name = _shorten(os.path.basename(destination), 40)
        copies_part = f" · {copies} copies" if copies > 1 else ""
        self._show_toast(
            f"Saved {name}{copies_part} · {sides} {_plural(sides, 'page')}",
            icon="✓",
            seconds=5.0,
        )
        return False

    def _on_pdf_export_failed(self, message: str) -> bool:
        if self._closed:
            return False
        self._end_busy()
        self._show_message(
            "Couldn't save the PDF", message, Gtk.MessageType.ERROR
        )
        return False

    def _default_save_folder(self) -> str:
        try:
            documents = GLib.get_user_special_dir(
                GLib.UserDirectory.DIRECTORY_DOCUMENTS
            )
        except Exception:
            documents = None
        first_folder = (
            os.path.dirname(self.documents[0].path) if self.documents else None
        )
        for candidate in (
            documents,
            first_folder,
            os.path.expanduser("~"),
        ):
            if candidate and os.path.isdir(candidate) and os.access(candidate, os.W_OK):
                return candidate
        return os.getcwd()

    def _suggested_pdf_name(self) -> str:
        count = len(self.documents)
        if count == 1:
            stem = (
                os.path.splitext(os.path.basename(self.documents[0].path))[0]
                or "document"
            )
            return f"{stem}-print.pdf"
        return f"print-pdfs-{count}-files.pdf"

    def _choose_pdf_path(self) -> str | None:
        dialog = Gtk.FileChooserDialog(
            title="Save PDF",
            transient_for=self,
            action=Gtk.FileChooserAction.SAVE,
        )
        dialog.add_buttons(
            "Cancel", Gtk.ResponseType.CANCEL, "Save", Gtk.ResponseType.ACCEPT
        )
        dialog.set_default_response(Gtk.ResponseType.ACCEPT)
        dialog.set_modal(True)
        dialog.set_do_overwrite_confirmation(True)
        dialog.set_current_folder(self._default_save_folder())
        dialog.set_current_name(self._suggested_pdf_name())
        pdf_filter = Gtk.FileFilter()
        pdf_filter.set_name("PDF document (*.pdf)")
        pdf_filter.add_pattern("*.pdf")
        pdf_filter.add_mime_type("application/pdf")
        dialog.add_filter(pdf_filter)

        response = dialog.run()
        path = dialog.get_filename() if response == Gtk.ResponseType.ACCEPT else None
        dialog.destroy()
        if not path:
            return None
        path = os.path.abspath(path)
        appended = False
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
            appended = True
        if os.path.isdir(path):
            self._show_message(
                "Couldn't save the PDF",
                "That name belongs to a folder. Please choose a different file name.",
                Gtk.MessageType.ERROR,
            )
            return None
        if appended and os.path.exists(path) and not self._confirm_replace(path):
            return None
        return path

    def _confirm_replace(self, path: str) -> bool:
        dialog = Gtk.MessageDialog(
            transient_for=self,
            modal=True,
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.YES_NO,
            text="Replace existing file?",
        )
        dialog.format_secondary_text(
            f"“{os.path.basename(path)}” already exists in this folder."
        )
        dialog.set_default_response(Gtk.ResponseType.NO)
        response = dialog.run()
        dialog.destroy()
        return response == Gtk.ResponseType.YES

    # ---------------------------------------------------------- toast/dialog

    def _show_toast(self, text: str, icon: str = "✓", seconds: float = 4.0) -> None:
        if self._closed:
            return
        if self._toast_timeout_id:
            GLib.source_remove(self._toast_timeout_id)
            self._toast_timeout_id = 0
        self._toast_icon.set_text(icon)
        self._toast_text.set_text(text)
        self._toast.set_no_show_all(False)
        self._toast.show_all()
        self._toast.set_no_show_all(True)
        self._toast_timeout_id = GLib.timeout_add(
            int(seconds * 1000), self._hide_toast
        )

    def _hide_toast(self) -> bool:
        self._toast_timeout_id = 0
        if not self._closed:
            self._toast.hide()
        return False

    def _show_message(
        self, title: str, detail: str, message_type: Gtk.MessageType
    ) -> None:
        if self._closed:
            return
        dialog = Gtk.MessageDialog(
            transient_for=self,
            modal=True,
            message_type=message_type,
            buttons=Gtk.ButtonsType.CLOSE,
            text=title,
        )
        dialog.format_secondary_text(detail)
        dialog.run()
        dialog.destroy()

    def _on_show_failed_details(self, *_args) -> None:
        lines = []
        for path, reason in self.failed[:20]:
            lines.append(f"• {_shorten(os.path.basename(path), 44)} — {reason}")
        if len(self.failed) > 20:
            lines.append(f"…and {len(self.failed) - 20} more")
        self._show_message(
            "Some files were skipped",
            "These files couldn't be opened as PDFs:\n\n" + "\n".join(lines),
            Gtk.MessageType.WARNING,
        )

    # --------------------------------------------------------------- closing

    def _on_key_press(self, _widget, event: Gdk.EventKey) -> bool:
        if event.keyval == Gdk.KEY_Escape:
            self._request_close()
            return True
        mods = event.state & Gtk.accelerator_get_default_mod_mask()
        if (
            mods == Gdk.ModifierType.CONTROL_MASK
            and event.keyval in (Gdk.KEY_p, Gdk.KEY_P)
            and self._print_btn.get_sensitive()
        ):
            self._on_print_clicked()
            return True
        return False

    def _on_delete_event(self, *_args) -> bool:
        self._request_close()
        return True

    def _request_close(self) -> bool:
        if self._closed:
            return True
        if self._busy:
            self._show_toast(
                "Still working on your print job — one moment…",
                icon="…",
                seconds=2.0,
            )
            return False
        self._closed = True
        self._load_generation += 1
        self._preview_generation += 1
        if self._toast_timeout_id:
            GLib.source_remove(self._toast_timeout_id)
            self._toast_timeout_id = 0
        if self._close_timeout_id:
            GLib.source_remove(self._close_timeout_id)
            self._close_timeout_id = 0
        self.destroy()
        return True


__all__ = [
    "PrintWindow",
    "apply_style",
    "ICON_PATH",
    "PORTRAIT_ICON_PATH",
    "LANDSCAPE_ICON_PATH",
    "PrintJobError",
    "PdfLoadError",
    "PDF_PRINTER_ID",
]
