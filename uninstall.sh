#!/usr/bin/env bash
# Remove the per-user Print PDFs integration (the project folder stays).
set -euo pipefail

DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
ACTIONS_DIR="$DATA_HOME/nemo/actions"
APPLICATIONS_DIR="$DATA_HOME/applications"
BIN_DIR="$HOME/.local/bin"

rm -f "$ACTIONS_DIR/print-pdfs.nemo_action" \
      "$ACTIONS_DIR/print-pdfs-launcher" \
      "$ACTIONS_DIR/print-pdfs.svg" \
      "$APPLICATIONS_DIR/print-pdfs.desktop" \
      "$BIN_DIR/print-pdfs"

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APPLICATIONS_DIR" >/dev/null 2>&1 || true
fi

echo "Print PDFs integration removed from Nemo and the applications menu."
