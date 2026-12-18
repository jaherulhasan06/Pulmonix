"""Create assets/pulmonix.ico and assets/pulmonix.png from the app's own logo.   python tools/make_icon.py"""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pulmonix.ui.icons import logo_pixmap  # noqa: E402


def main():
    app = QApplication.instance() or QApplication(sys.argv)  # noqa: F841
    out = ROOT / "assets"
    out.mkdir(exist_ok=True)
    png = out / "pulmonix.png"
    logo_pixmap(256).scaled(256, 256).save(str(png), "PNG")
    img = Image.open(png).convert("RGBA")
    img.save(out / "pulmonix.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    print("wrote", out / "pulmonix.ico", "and", png)


if __name__ == "__main__":
    main()
