"""Post-install helper: downloads the Playwright Chromium browser."""

import subprocess
import sys


def main() -> None:
    print("Installing Chromium browser for Playwright (one-time setup, ~130 MB)...")
    result = subprocess.run(
        [sys.executable, "-m", "playwright", "install", "chromium"],
        check=False,
    )
    if result.returncode == 0:
        print("\nDone! You can now run:")
        print("  bookdownloader        — search & download books")
        print("  pdf-cleaner           — remove copyright text from a PDF")
        print("  bookdownloader-all    — download + clean in one step")
    else:
        print("\nChromium install failed. Try running manually:")
        print("  playwright install chromium")
        sys.exit(result.returncode)


if __name__ == "__main__":
    main()
