# Print PDFs

**A PDF printing app for Linux with Nemo and Dolphin integration.**

Select one or more PDFs in Nemo (Cinnamon) or Dolphin (KDE Plasma),
right-click, and choose **Print PDFs…**.
Pick a printer, simplex or duplex (long-edge or short-edge binding),
portrait or landscape, 1/2/3/4 pages per side, a paper size, a page range for
each PDF and number of copies, check the live preview, then print through
CUPS — or save the result as a PDF.

<p align="center">
  <img src="docs/screenshot.png" alt="Print PDFs dialog showing printer, sides, orientation, pages per side, paper size and live page preview" width="920">
</p>

---

## Table of contents

- [Features](#features)
- [Requirements](#requirements)
- [Install](#install)
- [Use from Nemo or Dolphin](#use-from-nemo-or-dolphin)
- [Use from the command line](#use-from-the-command-line)
- [The dialog at a glance](#the-dialog-at-a-glance)
- [How printing works](#how-printing-works)
- [Behaviour details](#behaviour-details)
- [Project layout](#project-layout)
- [How the code is organised](#how-the-code-is-organised)
- [Development and tests](#development-and-tests)
- [Troubleshooting](#troubleshooting)
- [Uninstall](#uninstall)

---

## Features

- **Nemo and Dolphin right-click actions** — select one PDF or many in Nemo
  (Cinnamon) or Dolphin (KDE Plasma), right-click, choose **Print PDFs…**.
  The action is shown only when the selection contains at least one PDF.
- **Printer picker** — lists every configured CUPS printer with the default
  printer first, plus a built-in **Save as PDF…** destination. Duplex and
  binding buttons enable/disable according to each printer's capabilities
  (from IPP `sides-supported`, falling back to the PPD).
- **Simplex / duplex** — print on one side, or both sides of each sheet with
  **long-edge** binding (book/calendar) or **short-edge** binding
  (flip notepad).
- **Portrait / Landscape** — switch paper orientation with a single click.
  Source pages rotate 90° only when their orientation differs from the cell
  they land in, so a landscape PDF on portrait paper is turned sideways
  instead of being shrunk into a tiny box.
- **Pages per side: 1, 2, 3 or 4** — one-click N-up. Portrait paper stacks
  2/3-up pages in rows (landscape cells) and landscape paper places them in
  columns (portrait cells); 4-up is a 2×2 grid either way.
- **Per-PDF page ranges** — every loaded PDF gets its own **From**/**To**
  page controls, bounded by that PDF's own page count and defaulting to all
  pages. Each PDF can print a different contiguous range (or all pages);
  unselected pages are skipped while composition still validates the
  original source file.
- **Number of copies** — choose 1–99 copies. Printer jobs pass the standard
  CUPS `copies` option; **Save as PDF** repeats the complete output sequence
  for the chosen number of copies.
- **Every PDF starts on a new page** — files never share a side. With
  duplex, every PDF starts on the *front* of a new sheet: if a file ends on
  a front side, a blank back side is inserted so the next file still begins
  on a fresh front. The preview shows these blank separator sides.
- **Paper size** — lists the sizes from the selected printer's PPD
  (A4, Letter, Legal, A3, A5, A6, 4×6, 5×7, 8×10, …) and sends the PPD's own
  value to CUPS. Falls back to standard sizes if the PPD cannot be read.
- **Live page preview** — pages are rendered with Poppler's `pdftoppm` and
  composited with Cairo using the exact same layout geometry as the PDF
  that goes to the printer.
- **Friendly errors** — unreadable, empty, corrupt or password-protected
  PDFs are skipped with an inline warning and a **Details** dialog; CUPS
  errors are shown as helpful dialog messages.
- **Save as PDF** — write the exact same composed PDF to a file of your
  choice (always simplex/duplex-configurable, all standard paper sizes).
- **Keyboard shortcuts** — **Ctrl+P** activates Print / Save PDF, **Esc**
  closes the dialog.
- **Custom dark UI** — compact sidebar, teal accent, live status dot and a
  summary card showing sheet/page counts and the full print order on hover.

## Requirements

Linux with GTK 3 and CUPS. On Linux Mint / Debian:

```bash
sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-3.0 \
                 python3-cairo python3-cups python3-pypdf poppler-utils
```

On Arch Linux:

```bash
sudo pacman -S gtk3 python-gobject python-cairo python-pycups \
               python-pypdf poppler
```

Python packages used:

| Component | Purpose |
| --- | --- |
| PyGObject (`gi`) + GTK 3 / GDK 3 / GdkPixbuf / Pango | Native desktop UI |
| pycairo | Cairo preview compositing |
| pypdf | Reading PDFs and building the composed N-up print PDF (vector overlays, text stays sharp) |
| pycups | CUPS printer discovery and job submission |
| `pdftoppm` (poppler-utils) | Rasterising source pages for the live preview only — printing works without it |

Tested on Linux Mint (Cinnamon, X11) with Python 3.13 and on Arch Linux
(KDE Plasma-based SonicDE, X11) with Python 3.14.

## Install

Clone the repository, install the requirements (see above), then run the
installer:

```bash
git clone https://github.com/vinod2807/print-pdfs.git
cd print-pdfs

sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-3.0 \
                 python3-cairo python3-cups python3-pypdf poppler-utils

./install.sh
```

The installer first checks the Python dependencies, then installs per-user
integration files:

| What | Where |
| --- | --- |
| Nemo action (Cinnamon) | `~/.local/share/nemo/actions/print-pdfs.nemo_action` |
| Nemo launcher + icon | `~/.local/share/nemo/actions/print-pdfs-launcher`, `print-pdfs.svg` |
| Dolphin service menu (KDE Plasma) | `~/.local/share/kio/servicemenus/print-pdfs.desktop` |
| Dolphin launcher | `~/.local/share/kio/servicemenus/print-pdfs-launcher` |
| Command-line launcher | `~/.local/bin/print-pdfs` (symlink into this project) |
| Applications menu entry | `~/.local/share/applications/print-pdfs.desktop` |

Both file managers pick up the entry automatically. If Nemo or Dolphin was
already running and the action does not appear, close and reopen its window
(Dolphin also refreshes its menu cache when the installer runs
`kbuildsycoca6`). Each file manager simply ignores the other's integration
files, so the same install works on either desktop. On KDE Plasma the action
appears in Dolphin's context menu directly or under **Actions**, depending on
your Dolphin version. The installed integration does not copy the project: it
points at this folder, so edits here take effect immediately.

## Use from Nemo or Dolphin

1. Open a folder containing PDFs in Nemo or Dolphin.
2. Select one or more PDF files.
3. Right-click and choose **Print PDFs…**.
4. In the dialog choose the printer, **Simplex/Duplex** (and binding),
   **Portrait/Landscape**, **pages per side** (1–4), paper size, each PDF's
   **Page range** (**From**/**To**), and **Copies** (1–99). Check the live
   preview and use the arrow buttons to move between sides/sheets.
5. Click **Print** to send one combined job to CUPS (files print in name
   order, each starting on a fresh page/sheet front), or choose
   **Save as PDF…** in the printer list and click **Save PDF…**.

After a print job is submitted, a confirmation toast appears and the window
closes automatically. A PDF save keeps the dialog open and shows a toast
with the file name and page count.

## Use from the command line

The installed launcher is `print-pdfs`; it can also be run directly as
`./bin/print-pdfs`.

```bash
# Open the dialog with specific PDFs
print-pdfs ~/Documents/report.pdf ~/Documents/invoice.pdf

# Start the dialog with 3 copies selected
print-pdfs --copies 3 ~/Documents/report.pdf

# Pass a folder: PDF files inside it are collected and sorted naturally
print-pdfs ~/Documents

# Launch with no arguments to pick PDFs in a file chooser
print-pdfs

# List CUPS printers, duplex support and paper sizes, then exit
print-pdfs --list-printers

# Show version
print-pdfs --version
```

Folders are expanded using a `.pdf` extension filter. Files passed
explicitly are always attempted, so unusual names are not blocked.
`file://` URIs are accepted, duplicates are removed, and PDFs are sorted
naturally by file name (`doc_2.pdf` before `doc_10.pdf`).

## The dialog at a glance

| Area | What it does |
| --- | --- |
| **Header bar** | App icon/title and a live subtitle: PDFs selected, PDFs ready, skipped count, or "No printable PDFs". |
| **Warning banner** | Appears when some files could not be opened; **Details** lists each skipped file and the reason. |
| **Printer** | Dropdown of CUPS printers (default first) and **Save as PDF…**; refresh button re-queries CUPS; status line shows a green/blue/amber dot and state such as "Ready · USB · Duplex" or "Stopped". |
| **Sides** | **Simplex** or **Duplex** toggle buttons (Duplex greys out on one-sided printers). Choosing Duplex reveals the **Binding** row: **Long edge** or **Short edge** (each greys out if unsupported). |
| **Orientation** | **Portrait** and **Landscape** toggle buttons with icons. |
| **Pages per side** | **1**, **2**, **3**, **4** toggle buttons with layout icons. |
| **Paper size** | Paper sizes supported by the chosen printer; the PPD default is preferred, then A4, then Letter. The **Save as PDF…** destination offers all standard sizes. |
| **Page range** | One **From**/**To** row per loaded PDF, bounded by that PDF's own page count (default 1 to all pages). Raising **From** past **To** moves **To** along, and lowering **To** below **From** moves **From** back. |
| **Copies** | Spin button for 1–99 copies (default 1). |
| **Hint box** | Explains the fresh-page rule for the current duplex/simplex mode. |
| **Summary card** | PDF count, sheet count (duplex) or page count (simplex), copy count (when above one), and a paper/orientation/sides summary. Hovering lists the full print order, including blank separator sides. |
| **Preview** | Live rendered sheet with pages positioned exactly as they will print, including dashed unused slots and the "Blank back side" notice. The top bar shows the current settings plus side navigation ("Page 2 of 5" / "Sheet 1 of 3 · Back"). |
| **Footer actions** | **Cancel** and **Print** (changes to **Save PDF…** when the virtual PDF destination is selected). |

## How printing works

1. **Layout.** `layout.py` computes the N-up grid (`grid_for`), equal-sized
   cells, margins (scaling gently with the paper's short side) and gaps for
   the chosen paper/orientation. `build_plan` then paginates every PDF
   independently, optionally applying an inclusive **page range per PDF**:
   each PDF starts at the beginning of a new side, selected pages keep their
   original zero-based indices into the source PDF, and with duplex a blank
   separator side is inserted after any file (except the last) that occupies
   an odd number of sides, so the next file starts on a sheet front. The
   original source page count stays on the file plan for composition-time
   validation. The preview and the composed PDF share this exact plan.
2. **PDF composition.** `compose.py` opens every source with pypdf, bakes
   any `/Rotate` into the content, and merges each source page (crop box)
   into its cell with `merge_transformed_page` — vector overlays, so text
   and graphics stay sharp. Pages rotate 90° only when source and cell
   orientations differ. The chosen paper/orientation becomes the output
   MediaBox and descriptive metadata (title, subject) is added. Output is
   written to a temporary file beside the destination and moved into place
   only on success, so a failed build never truncates an existing PDF.
3. **Sending to CUPS.** `printers.py` checks the printer state and
   accepting status, then submits the composed PDF with
   `cups.Connection().printFile(...)` using `number-up=1` (the PDF already
   contains the N-up layout), the PPD's own paper value as `media`,
   `sides=one-sided|two-sided-long-edge|two-sided-short-edge`, and `copies`
   when more than one copy is selected. The temporary PDF is removed after
   submission.
4. **Save as PDF.** The same composer writes directly to the destination
   chosen in the file dialog and repeats the complete output sequence for the
   selected copy count; no CUPS job is created.

PDF generation and printing run on a background thread, and PDF metadata /
preview rendering happen on worker threads, so the window stays responsive.
While a job is being built/sent the controls are disabled and the Print
button shows a spinner; closing is blocked until the worker finishes.

## Behaviour details

- **File order.** Files are de-duplicated and sorted naturally by base name.
- **Fresh page per file.** Leftover N-up slots on a file's last side stay
  blank; the next file never shares that side. Duplex additionally pads
  with a blank back side when needed (never after the last file).
- **Page ranges.** Defaults are **From 1** to **To** the PDF's last page,
  using inclusive 1-based page numbers bounded to each PDF's own page count.
  Ranges are independent per PDF, so a 10-page PDF and a 3-page PDF can
  print e.g. pages 2–5 and page 2 respectively. Duplex separator padding,
  preview side counts, copies and **Save as PDF** are all based on the
  selected pages. Controls are rebuilt when PDFs finish loading, reset to
  all pages, and are disabled while a job is running.
- **Printer order.** The CUPS default printer is listed first, then the
  rest alphabetically. If no CUPS default exists, the first available
  printer is selected; if CUPS has no printers or cannot be reached,
  **Save as PDF…** is selected.
- **Duplex fallback.** Switching to a printer without duplex while Duplex
  is selected falls back to Simplex; an unsupported binding falls back to
  the supported edge. **Save as PDF…** always allows both bindings.
- **Copies.** Default is 1 copy; the range is 1–99. Printer jobs send the
  standard CUPS `copies` option (only when above one). **Save as PDF** repeats
  all composed pages, including any blank duplex-separator sides, for each
  copy.
- **Paper defaults.** The printer PPD's `*DefaultPageSize` is used when it
  matches a known size; otherwise A4, then Letter, then the first supported
  size. Paper selection is preserved across printer switches when possible.
- **Skipped files.** Files that fail to open (missing, empty, not a PDF,
  password-protected, unreadable page tree) are skipped and listed under
  **Details** (up to 20 entries, with a remaining count). If nothing can be
  opened, the window shows an error overlay and disables Print.
- **Save as PDF naming.** Suggested name is `print-pdfs-N-files.pdf`, or
  `<document>-print.pdf` for a single PDF. A `.pdf` extension is appended
  if missing, with overwrite confirmation; the default folder is your
  Documents directory (falling back to the first document's folder, then
  home).
- **No single-instance lock:** each launch opens its own window.

## Project layout

```
PrintPDFs/
├── bin/
│   └── print-pdfs              # CLI / GUI launcher (resolves symlinks)
├── printpdfs/
│   ├── __init__.py             # app name and version
│   ├── cli.py                  # arguments, folder expansion, file chooser, --list-printers
│   ├── layout.py               # paper sizes, N-up geometry, multi-file plan (shared by preview/PDF)
│   ├── pdfutil.py              # safe PDF loading: page counts/sizes, friendly errors
│   ├── compose.py              # vector N-up PDF builder (atomic output)
│   ├── preview.py              # pdftoppm page rendering for the live preview
│   ├── printers.py             # CUPS discovery, PPD/IPP capability parsing, job submission
│   ├── ui.py                   # GTK 3 window, Cairo preview, background workers
│   └── style.css               # custom dark theme
├── assets/
│   ├── print-pdfs.svg          # app icon (teal document with page grid)
│   ├── portrait.svg / landscape.svg        # orientation icons
│   ├── simplex.svg / duplex.svg            # sides icons
│   └── pages-1.svg … pages-4.svg           # pages-per-side icons
├── docs/
│   └── screenshot.png          # screenshot used in this README
├── samples/                    # three demo PDFs (report, invoice, meeting notes)
├── tools/
│   └── make_samples.py         # regenerate the sample PDFs (needs ReportLab)
├── tests/                      # unittest suite (123 tests)
├── install.sh                  # per-user install and dependency check
├── uninstall.sh                # remove Nemo/Dolphin/menu/launcher integration
└── README.md
```

## How the code is organised

- **`layout.py`** is pure geometry with no GUI, PDF or CUPS imports. It
  defines `MediaOption`, paper templates and PPD aliases, `PrintSettings` /
  `grid_for` / `grid_cells` / `content_rotation` / `fit_rotated`, copy
  validation (1–99), page-range validation (`validate_page_range`), the
  `Slot`/`OutputSide`/`FilePlan`/`PrintPlan` plan built by `build_plan`
  (including optional per-PDF page ranges), and natural sort keys. Sharing
  one plan guarantees the preview matches the printed page.
- **`pdfutil.py`** provides `load_pdf_document()` (page count plus upright
  page sizes) and `open_pdf_reader()`, raising `PdfLoadError` with a
  human-readable message for missing/empty/corrupt/encrypted files.
- **`compose.py`** implements
  `build_output_pdf(paths, output_path, settings, plan, ..., copies=1)`
  using pypdf `merge_transformed_page` overlays (repeating the complete
  sequence once per copy when `copies > 1`), validates each source PDF
  against its original page count in the plan, records applied page ranges in
  metadata, and provides `placement_transform` for the rotation/scale/
  centring maths.
- **`preview.py`** renders one source page to PNG bytes via `pdftoppm`
  (crop box, `/Rotate` honoured) and wraps subprocess failures in
  `PreviewError`.
- **`printers.py`** builds `PrinterInfo` objects from CUPS, parses PPDs
  (`parse_ppd`) for paper sizes and duplex modes, prefers IPP
  `sides-supported`, exposes the virtual `pdf_printer()`, maps settings and
  copies to CUPS options (`build_cups_options`), and wraps submission errors
  in `PrintJobError`.
- **`ui.py`** builds the GTK 3 window, loads PDF metadata asynchronously,
  renders the Cairo preview from the shared plan (rasterising missing
  pages lazily in the background), runs PDF export/print jobs on worker
  threads, and handles dialogs, toasts and keyboard shortcuts.
- **`cli.py`** parses arguments (including `--copies`), collects and sorts
  paths, handles launching with no files via `Gtk.FileChooserDialog`, and
  implements `--list-printers`/`--version`.

## Development and tests

Run the test suite from the project folder:

```bash
python3 -m unittest discover -s tests -v
```

There are **123 tests**, all offline and safe to run repeatedly — nothing
is sent to a printer:

- `test_layout.py` — paper sizes and PPD aliases/defaults, orientation
  swapping, grid geometry and rotation rules, copy validation (1–99),
  per-PDF page-range validation and planning, simplex/duplex planning (fresh
  page per file, blank separator sides, sheet labels), natural sorting.
- `test_pdfutil.py` — page counts/sizes, rotated pages, missing/folder/
  empty/garbage/password-protected files, error wrapping.
- `test_compose.py` — multi-file page counts, per-PDF page-range selection,
  copy repetition, MediaBox sizes, metadata, change detection with atomic
  replace (an existing file survives a failed build), placement transforms,
  and pixel-checked rendering of 2/3/4-up, selected page ranges, landscape
  rotation and blank duplex separators (skipped when ReportLab, Pillow or
  `pdftoppm` is unavailable).
- `test_printers.py` — virtual PDF printer, status labels, CUPS option
  mapping (`number-up=1`, `media`, `sides`, and `copies` when above one),
  PPD parsing, discovery sorting and IPP-over-PPD precedence, stopped/paused
  rejection and error wrapping with a mocked CUPS connection.
- `test_preview.py` — `pdftoppm` command construction, `-scale-to`
  clamping, and timeout/error/empty-output handling with a mocked
  subprocess (plus one real render when `pdftoppm` is installed).
- `test_cli.py` — folder expansion, natural ordering, de-duplication,
  `file://` URIs, `--copies` parsing/validation, version output and
  `--list-printers` output.

Regenerate the demo PDFs in `samples/` with:

```bash
python3 tools/make_samples.py   # needs python3-reportlab
```

## Troubleshooting

- **No printers shown / "CUPS unavailable".** Check `lpstat -p` and
  `print-pdfs --list-printers` as your user. **Save as PDF…** remains
  available even when CUPS cannot be reached.
- **Preview shows "Preview unavailable".** Install `poppler-utils`
  (`pdftoppm`); printing itself does not need it.
- **Duplex is greyed out.** The selected printer does not report duplex
  (IPP) or PPD duplex support — check with `print-pdfs --list-printers`.
  **Save as PDF…** always allows duplex.
- **Nemo or Dolphin action does not appear.** In Nemo, confirm
  `~/.local/share/nemo/actions/print-pdfs.nemo_action` exists and
  `print-pdfs-launcher` next to it is executable, then restart Nemo. In
  Dolphin, confirm `~/.local/share/kio/servicemenus/print-pdfs.desktop`
  exists and `print-pdfs-launcher` next to it is executable, then run
  `kbuildsycoca6` (or `kbuildsycoca5`) and restart Dolphin. The action only
  shows when the selection contains a PDF file.
- **Nothing prints.** The dialog reports CUPS submission errors; check the
  printer state (stopped, paused, not accepting jobs) and the CUPS queue
  with `lpstat -p -o`.
- **A file is skipped.** The warning banner's **Details** dialog names the
  file and reason (not found, empty, not a valid PDF, password-protected,
  or a read error).

## Uninstall

```bash
./uninstall.sh
```

Removes the Nemo action, the Dolphin service menu, their launchers/icons, the
`~/.local/bin/print-pdfs` symlink and the applications menu entry. The project
folder itself is untouched.
