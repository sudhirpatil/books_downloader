"""Cross-platform Chrome profile path detection."""

import os
import sys
from pathlib import Path


def get_chrome_profile() -> Path:
    """Return the default Chrome user profile directory for the current OS."""
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Google/Chrome/Default"
    elif sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA", "")
        return Path(local) / "Google/Chrome/User Data/Default"
    else:  # linux
        return Path.home() / ".config/google-chrome/Default"
