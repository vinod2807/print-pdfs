"""CUPS printer discovery, PPD capabilities and job submission."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

from .layout import (
    DEFAULT_MEDIA_OPTION,
    PDF_MEDIA_OPTIONS,
    MediaOption,
    PrintSettings,
    default_media_key,
    options_from_ppd_values,
    validate_copies,
)

try:  # python3-cups / pycups
    import cups  # type: ignore
except Exception:  # pragma: no cover - systems without pycups
    cups = None  # type: ignore

PDF_PRINTER_ID = "__save_as_pdf__"
_STATE_IDLE = 3
_STATE_PROCESSING = 4
_STATE_STOPPED = 5

SIDES_ONE = "one-sided"
SIDES_LONG = "two-sided-long-edge"
SIDES_SHORT = "two-sided-short-edge"


class PrintJobError(Exception):
    """A human-readable error raised when a job cannot be submitted."""


@dataclass(frozen=True)
class PrinterInfo:
    name: str
    display_name: str
    info: str
    location: str
    make_model: str
    state: int
    accepting: bool
    is_default: bool
    state_message: str
    media: tuple[MediaOption, ...]
    default_media_key: str
    duplex_long: bool = False
    duplex_short: bool = False
    virtual: bool = False

    @property
    def duplex_supported(self) -> bool:
        return self.duplex_long or self.duplex_short

    @property
    def combo_label(self) -> str:
        if self.virtual:
            return "Save as PDF…"
        extras: list[str] = []
        if self.is_default:
            extras.append("Default")
        if not self.accepting or self.state == _STATE_STOPPED:
            extras.append("Paused")
        if extras:
            return f"{self.display_name}  ·  {' · '.join(extras)}"
        return self.display_name

    @property
    def status_level(self) -> str:
        """One of ``ok``, ``busy``, ``warn`` or ``muted`` for the UI dot."""

        if self.virtual:
            return "muted"
        if self.state == _STATE_STOPPED or not self.accepting:
            return "warn"
        if self.state == _STATE_PROCESSING:
            return "busy"
        return "ok"

    @property
    def status_text(self) -> str:
        if self.virtual:
            return "Save the composed document as a PDF file"
        if self.state == _STATE_STOPPED:
            detail = self.state_message.strip()
            return f"Stopped{': ' + detail if detail else ''}"
        if not self.accepting:
            return "Not accepting jobs"
        if self.state == _STATE_PROCESSING:
            return "Printing a job"
        text = "Ready"
        if self.location.strip():
            text += f" · {self.location.strip()}"
        if self.duplex_supported:
            text += " · Duplex"
        return text

    @property
    def details_tooltip(self) -> str:
        if self.virtual:
            return "Save the composed multi-page PDF instead of sending it to a printer"
        parts = [self.info or self.display_name]
        if self.location.strip():
            parts.append(f"Location: {self.location.strip()}")
        if self.make_model:
            parts.append(f"Model: {self.make_model}")
        if self.duplex_supported:
            parts.append("Duplex: supported")
        else:
            parts.append("Duplex: not supported")
        return "\n".join(parts)


def pdf_printer() -> PrinterInfo:
    """Virtual destination that writes a PDF instead of using a printer."""

    return PrinterInfo(
        name=PDF_PRINTER_ID,
        display_name="Save as PDF",
        info="Save as PDF",
        location="",
        make_model="",
        state=0,
        accepting=True,
        is_default=False,
        state_message="",
        media=PDF_MEDIA_OPTIONS,
        default_media_key=DEFAULT_MEDIA_OPTION.key,
        duplex_long=True,
        duplex_short=True,
        virtual=True,
    )


@dataclass(frozen=True)
class PpdInfo:
    page_sizes: tuple[str, ...]
    default_page_size: str | None
    duplex_long: bool
    duplex_short: bool


def parse_ppd(ppd_path: str) -> PpdInfo:
    """Read supported PageSize values, duplex capability and default page size."""

    values: list[str] = []
    default: str | None = None
    duplex_long = False
    duplex_short = False
    with open(ppd_path, "r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if line.startswith("*DefaultPageSize:"):
                raw = line.split(":", 1)[1].strip()
                default = raw.split("/", 1)[0].strip().strip('"') or None
            elif line.startswith("*PageSize"):
                match = re.match(r"^\*PageSize\s+([^:]+):", line)
                if not match:
                    continue
                raw = match.group(1).strip()
                option = raw.split("/", 1)[0].strip().strip('"')
                if option:
                    values.append(option)
            elif line.startswith("*Duplex") and not line.startswith(
                ("*Duplexer", "*DuplexOption", "*DuplexerOption")
            ):
                match = re.match(r"^\*Duplex\s+([^:/\s]+)", line)
                if not match:
                    continue
                option = match.group(1).casefold()
                if option in ("none", "off", "false"):
                    continue
                if "notumble" in option or "noflip" in option or "long" in option:
                    duplex_long = True
                elif "tumble" in option or "flip" in option or "short" in option:
                    duplex_short = True
    return PpdInfo(
        page_sizes=tuple(values),
        default_page_size=default,
        duplex_long=duplex_long,
        duplex_short=duplex_short,
    )


# Kept for readability at call sites and tests.
_parse_ppd = parse_ppd


def _read_printer_ppd(
    conn, name: str
) -> tuple[tuple[MediaOption, ...], str, bool, bool]:
    """Return (media options, default key, duplex_long, duplex_short)."""

    ppd_path: str | None = None
    fallback_media = PDF_MEDIA_OPTIONS
    fallback_default = default_media_key(None, fallback_media)
    try:
        ppd_path = conn.getPPD(name)
        if not ppd_path or not os.path.exists(ppd_path):
            raise OSError("No PPD available")
        info = parse_ppd(ppd_path)
        options = options_from_ppd_values(info.page_sizes)
        if not options:
            return (
                fallback_media,
                fallback_default,
                info.duplex_long,
                info.duplex_short,
            )
        return (
            tuple(options),
            default_media_key(info.default_page_size, options),
            info.duplex_long,
            info.duplex_short,
        )
    except Exception:
        # Never hide a printer just because its PPD uses unusual names.
        return fallback_media, fallback_default, False, False
    finally:
        if ppd_path:
            try:
                os.unlink(ppd_path)
            except OSError:
                pass


def build_cups_options(settings: PrintSettings, copies: int = 1) -> dict[str, str]:
    """Translate print settings into CUPS job options.

    The PDF itself already contains the N-up pages, orientation and blank
    duplex-separator pages, so CUPS is told ``number-up=1`` and only handles
    paper size, binding and the copy count.
    """

    copies = validate_copies(copies)
    options: dict[str, str] = {"number-up": "1"}
    if settings.media.value:
        options["media"] = settings.media.value
    if settings.is_duplex:
        if settings.binding == "short":
            options["sides"] = SIDES_SHORT
        else:
            options["sides"] = SIDES_LONG
    else:
        options["sides"] = SIDES_ONE
    if copies > 1:
        options["copies"] = str(copies)
    return options


def discover_cups_printers() -> list[PrinterInfo]:
    """Enumerate configured CUPS printers (not including the PDF option)."""

    if cups is None:
        raise PrintJobError("The CUPS Python module (python3-cups) is not installed")

    try:
        conn = cups.Connection()
        raw_printers = conn.getPrinters()
        default_name = conn.getDefault()
    except Exception as exc:
        raise PrintJobError(f"Could not connect to CUPS: {_exception_text(exc)}") from exc

    result: list[PrinterInfo] = []
    for name, data in raw_printers.items():
        state = int(data.get("printer-state", _STATE_IDLE) or _STATE_IDLE)
        accepting = True
        state_message = str(data.get("printer-state-message", "") or "")
        attrs: dict = {}
        try:
            attrs = conn.getPrinterAttributes(
                name=name,
                requested_attributes=[
                    "printer-is-accepting-jobs",
                    "printer-state-message",
                    "printer-state",
                    "sides-supported",
                ],
            ) or {}
            if "printer-is-accepting-jobs" in attrs:
                accepting = bool(attrs["printer-is-accepting-jobs"])
            if attrs.get("printer-state") is not None:
                state = int(attrs["printer-state"])
            if attrs.get("printer-state-message"):
                state_message = str(attrs["printer-state-message"])
        except Exception:
            attrs = {}

        media, default_key, ppd_long, ppd_short = _read_printer_ppd(conn, name)

        # Prefer the IPP sides-supported list when the printer reports it;
        # it reflects the actual driver configuration. Otherwise fall back
        # to the PPD's *Duplex options.
        duplex_long = ppd_long
        duplex_short = ppd_short
        sides_supported = attrs.get("sides-supported")
        if sides_supported:
            sides_set = {str(side).casefold() for side in sides_supported}
            duplex_long = SIDES_LONG in sides_set
            duplex_short = SIDES_SHORT in sides_set

        display_name = name.replace("_", " ").strip() or name
        info = str(data.get("printer-info", name) or name)
        result.append(
            PrinterInfo(
                name=name,
                display_name=display_name,
                info=info,
                location=str(data.get("printer-location", "") or ""),
                make_model=str(data.get("printer-make-and-model", "") or ""),
                state=state,
                accepting=accepting,
                is_default=(name == default_name),
                state_message=state_message,
                media=media,
                default_media_key=default_key,
                duplex_long=duplex_long,
                duplex_short=duplex_short,
            )
        )

    # Default printer first, then alphabetical.
    result.sort(key=lambda p: (not p.is_default, p.display_name.casefold()))
    return result


def _exception_text(exc: Exception) -> str:
    if isinstance(exc, cups.IPPError) if cups is not None else False:
        args = getattr(exc, "args", ())
        if len(args) >= 2:
            return str(args[1])
        if args:
            return str(args[0])
    text = str(exc).strip()
    return text or exc.__class__.__name__


def submit_print_job(
    printer: PrinterInfo,
    pdf_path: str,
    title: str,
    settings: PrintSettings,
    copies: int = 1,
) -> int:
    """Send ``pdf_path`` to ``printer`` through CUPS and return the job id."""

    if printer.virtual:
        raise ValueError("The virtual PDF destination does not accept print jobs")
    copies = validate_copies(copies)
    if cups is None:
        raise PrintJobError("The CUPS Python module (python3-cups) is not installed")

    try:
        conn = cups.Connection()
    except Exception as exc:
        raise PrintJobError(
            f"Could not connect to the printing service (CUPS): {_exception_text(exc)}"
        ) from exc

    # Give friendly errors before handing over the job.
    try:
        attrs = conn.getPrinterAttributes(
            name=printer.name,
            requested_attributes=[
                "printer-state",
                "printer-is-accepting-jobs",
                "printer-state-message",
            ],
        ) or {}
        state = int(attrs.get("printer-state", _STATE_IDLE) or _STATE_IDLE)
        accepting = attrs.get("printer-is-accepting-jobs", True)
        message = str(attrs.get("printer-state-message", "") or "").strip()
        if state == _STATE_STOPPED:
            detail = f" ({message})" if message else ""
            raise PrintJobError(f"Printer “{printer.display_name}” is stopped{detail}.")
        if accepting is False:
            raise PrintJobError(f"Printer “{printer.display_name}” is not accepting jobs.")
    except PrintJobError:
        raise
    except Exception:
        pass

    options = build_cups_options(settings, copies=copies)
    try:
        job_id = conn.printFile(printer.name, pdf_path, title, options)
    except Exception as exc:
        raise PrintJobError(
            f"Could not send the job to “{printer.display_name}”: {_exception_text(exc)}"
        ) from exc
    return int(job_id)
