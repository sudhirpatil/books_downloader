@echo off
setlocal enabledelayedexpansion

echo === BookDownloader Installer ===
echo.

:: ── 1. Check Python 3.10+ ──────────────────────────────────────────────────
where python >nul 2>&1
if errorlevel 1 (
    echo Error: python not found.
    echo Download it from https://www.python.org/downloads/
    echo Make sure to check "Add Python to PATH" during installation.
    pause
    exit /b 1
)

for /f "tokens=2 delims= " %%v in ('python --version 2^>^&1') do set PY_VERSION=%%v
for /f "tokens=1,2 delims=." %%a in ("!PY_VERSION!") do (
    set PY_MAJOR=%%a
    set PY_MINOR=%%b
)

if !PY_MAJOR! LSS 3 (
    echo Error: Python 3.10+ required ^(found !PY_VERSION!^).
    echo Download the latest Python from https://www.python.org/downloads/
    pause
    exit /b 1
)
if !PY_MAJOR! EQU 3 if !PY_MINOR! LSS 10 (
    echo Error: Python 3.10+ required ^(found !PY_VERSION!^).
    echo Download the latest Python from https://www.python.org/downloads/
    pause
    exit /b 1
)

echo Python !PY_VERSION! found.

:: ── 2. Ensure pipx ─────────────────────────────────────────────────────────
where pipx >nul 2>&1
if errorlevel 1 (
    echo pipx not found - installing...
    python -m pip install pipx
    python -m pipx ensurepath
    echo.
    echo Note: You may need to restart this window for PATH changes to take effect.
)

echo pipx found.

:: ── 3. Install bookdownloader ───────────────────────────────────────────────
echo.
echo Installing BookDownloader...
pipx install bookdownloader
if errorlevel 1 (
    echo Error: pipx install failed.
    pause
    exit /b 1
)

:: ── 4. Install Chromium browser ─────────────────────────────────────────────
echo.
echo Installing Chromium browser for Playwright (one-time, ~130 MB)...
bookdownloader-setup
if errorlevel 1 (
    echo Warning: Chromium install failed. Run manually: playwright install chromium
)

echo.
echo === Installation complete! ===
echo.
echo Three commands are now available:
echo   bookdownloader       - search ^& download books
echo   pdf-cleaner          - remove copyright text from a PDF
echo   bookdownloader-all   - download + auto-clean in one step
echo.
pause
