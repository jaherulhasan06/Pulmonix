"""Where things live: bundled resources (model files) and per-user data (database, images)."""
import os
import sys
from pathlib import Path

APP_NAME = "Pulmonix"
APP_VERSION = "1.0.0"


def resource_dir() -> Path:
    """Folder that contains model/ - next to main.py in development, inside the bundle when frozen."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def model_dir() -> Path:
    return resource_dir() / "model"


def data_dir() -> Path:
    """Per-user writable folder. Override with the PULMONIX_DATA environment variable."""
    override = os.environ.get("PULMONIX_DATA")
    if override:
        base = Path(override)
    elif os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / APP_NAME
    else:
        base = Path.home() / ".local" / "share" / APP_NAME
    (base / "images").mkdir(parents=True, exist_ok=True)
    return base
