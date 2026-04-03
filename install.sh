#!/usr/bin/env bash
# BookDownloader macOS installer
# Usage: curl -fsSL https://raw.githubusercontent.com/sudhirpatil/BookDownloader/main/install.sh | bash
set -e

echo "=== BookDownloader Installer ==="
echo ""

# ── 1. Check Python 3.10+ ────────────────────────────────────────────────────
if ! command -v python3 &>/dev/null; then
    echo "Error: python3 not found."
    echo "Install it with: brew install python"
    exit 1
fi

PY_VERSION=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
PY_MAJOR=$(python3 -c 'import sys; print(sys.version_info.major)')
PY_MINOR=$(python3 -c 'import sys; print(sys.version_info.minor)')

if [ "$PY_MAJOR" -lt 3 ] || { [ "$PY_MAJOR" -eq 3 ] && [ "$PY_MINOR" -lt 10 ]; }; then
    echo "Error: Python 3.10+ required (found $PY_VERSION)."
    echo "Upgrade with: brew install python"
    exit 1
fi

echo "Python $PY_VERSION found."

# ── 2. Ensure pipx ───────────────────────────────────────────────────────────
if ! command -v pipx &>/dev/null; then
    echo "pipx not found — installing..."
    if command -v brew &>/dev/null; then
        brew install pipx
        pipx ensurepath
    else
        python3 -m pip install --user pipx
        python3 -m pipx ensurepath
    fi
    echo ""
    echo "Note: You may need to restart your terminal or run:"
    echo "  export PATH=\"\$PATH:\$HOME/.local/bin\""
    export PATH="$PATH:$HOME/.local/bin"
fi

echo "pipx found."

# ── 3. Install bookdownloader ─────────────────────────────────────────────────
echo ""
echo "Installing BookDownloader..."
pipx install bookdownloader

# ── 4. Install Chromium browser ──────────────────────────────────────────────
echo ""
echo "Installing Chromium browser for Playwright (one-time, ~130 MB)..."
bookdownloader-setup

echo ""
echo "=== Installation complete! ==="
echo ""
echo "Three commands are now available:"
echo "  bookdownloader       — search & download books"
echo "  pdf-cleaner          — remove copyright text from a PDF"
echo "  bookdownloader-all   — download + auto-clean in one step"
