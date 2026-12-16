#!/usr/bin/env bash
# Install Print PDFs for the current user and register it with Nemo
# (Cinnamon) and Dolphin (KDE Plasma).
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
ACTIONS_DIR="$DATA_HOME/nemo/actions"
KIOSERVICEMENUS_DIR="$DATA_HOME/kio/servicemenus"
APPLICATIONS_DIR="$DATA_HOME/applications"
BIN_DIR="$HOME/.local/bin"

echo "Installing Print PDFs from: $APP_DIR"

# --- Check runtime dependencies -------------------------------------------
if ! python3 - <<'PY'
import shutil
import sys

for module, description, package in (
    ("gi", "GTK 3 Python bindings (python3-gi, gir1.2-gtk-3.0)", "python3-gi gir1.2-gtk-3.0"),
    ("cairo", "pycairo (python3-cairo / python3-gi-cairo)", "python3-cairo python3-gi-cairo"),
    ("cups", "pycups (python3-cups)", "python3-cups"),
    ("pypdf", "pypdf (python3-pypdf)", "python3-pypdf"),
):
    try:
        __import__(module)
    except Exception as exc:
        print(f"  - {description}: {exc}", file=sys.stderr)
        sys.exit(1)

try:
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk  # noqa: F401
except Exception as exc:
    print(f"  - GTK 3 runtime (gir1.2-gtk-3.0): {exc}", file=sys.stderr)
    sys.exit(1)

if shutil.which("pdftoppm") is None:
    print("  note: pdftoppm (poppler-utils) is not installed;", file=sys.stderr)
    print("        printing works, but live page previews will be unavailable.", file=sys.stderr)
PY
then
    echo "Please install the missing packages and run ./install.sh again." >&2
    echo "On Linux Mint / Debian: sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-3.0 python3-cairo python3-cups python3-pypdf poppler-utils" >&2
    echo "On Arch Linux: sudo pacman -S gtk3 python-gobject python-cairo python-pycups python-pypdf poppler" >&2
    exit 1
fi

# --- Nemo right-click action ----------------------------------------------
mkdir -p "$ACTIONS_DIR" "$KIOSERVICEMENUS_DIR" "$APPLICATIONS_DIR" "$BIN_DIR"

# A tiny launcher in the actions folder keeps the .nemo_action portable even
# if this project lives in a path containing spaces.
cat > "$ACTIONS_DIR/print-pdfs-launcher" <<EOF
#!/bin/sh
exec "$APP_DIR/bin/print-pdfs" "\$@"
EOF
chmod +x "$ACTIONS_DIR/print-pdfs-launcher"
cp "$APP_DIR/assets/print-pdfs.svg" "$ACTIONS_DIR/print-pdfs.svg"

cat > "$ACTIONS_DIR/print-pdfs.nemo_action" <<'EOF'
[Nemo Action]
Active=true
Name=Print PDFs…
Comment=Print the selected PDF files with N-up and duplex options
Exec=<print-pdfs-launcher %F>
Icon-Name=<print-pdfs.svg>
Selection=notnone
Mimetypes=application/pdf;
Terminal=false
EOF

# --- Dolphin / KDE right-click action (Plasma, e.g. SonicDE) --------------
# KDE file managers read service menus from kio/servicemenus instead of
# Nemo's action format. The same launcher and icon are reused.
cat > "$KIOSERVICEMENUS_DIR/print-pdfs-launcher" <<EOF
#!/bin/sh
exec "$APP_DIR/bin/print-pdfs" "\$@"
EOF
chmod +x "$KIOSERVICEMENUS_DIR/print-pdfs-launcher"

cat > "$KIOSERVICEMENUS_DIR/print-pdfs.desktop" <<EOF
[Desktop Entry]
Type=Service
Name=Print PDFs
ServiceTypes=KonqPopupMenu/Plugin
X-KDE-ServiceTypes=KonqPopupMenu/Plugin
MimeType=application/pdf;
Actions=PrintPdfs;
X-KDE-Priority=TopLevel

[Desktop Action PrintPdfs]
Name=Print PDFs…
Exec="$KIOSERVICEMENUS_DIR/print-pdfs-launcher" %F
Icon=$APP_DIR/assets/print-pdfs.svg
EOF

if command -v kbuildsycoca6 >/dev/null 2>&1; then
    kbuildsycoca6 --noincremental >/dev/null 2>&1 || true
elif command -v kbuildsycoca5 >/dev/null 2>&1; then
    kbuildsycoca5 --noincremental >/dev/null 2>&1 || true
fi

# --- Command line launcher -------------------------------------------------
ln -sfn "$APP_DIR/bin/print-pdfs" "$BIN_DIR/print-pdfs"

# --- Applications menu entry ----------------------------------------------
cat > "$APPLICATIONS_DIR/print-pdfs.desktop" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=Print PDFs
GenericName=PDF Printer
Comment=Print PDF documents with N-up and duplex options
Exec="$APP_DIR/bin/print-pdfs" %F
Icon=$APP_DIR/assets/print-pdfs.svg
Terminal=false
Categories=Office;Graphics;
StartupNotify=true
StartupWMClass=PrintPdfs
MimeType=application/pdf;
EOF

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APPLICATIONS_DIR" >/dev/null 2>&1 || true
fi

echo
echo "Installed:"
echo "  Nemo action  : $ACTIONS_DIR/print-pdfs.nemo_action"
echo "  Dolphin menu : $KIOSERVICEMENUS_DIR/print-pdfs.desktop"
echo "  Launcher     : $BIN_DIR/print-pdfs"
echo "  Menu entry   : $APPLICATIONS_DIR/print-pdfs.desktop"
echo
echo "In Nemo or Dolphin, select one or more PDFs, right-click and choose"
echo "“Print PDFs…”. If the file manager was already open, the action"
echo "appears automatically; otherwise close and reopen its window."
