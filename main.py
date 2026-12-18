"""Pulmonix - AI-assisted chest X-ray analysis (research prototype)."""
import argparse
import faulthandler
import multiprocessing
import os
import sys
import traceback

from PySide6.QtCore import QSettings
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from pulmonix.core.db import Database
from pulmonix.paths import APP_NAME, data_dir
from pulmonix.ui.main_window import MainWindow
from pulmonix.ui.icons import logo_pixmap
from pulmonix.ui.theme import THEME


def _excepthook(kind, value, tb):
    text = "".join(traceback.format_exception(kind, value, tb))
    try:
        (data_dir() / "error.log").open("a", encoding="utf-8").write(text + "\n")
    except OSError:
        pass
    sys.__excepthook__(kind, value, tb)
    QMessageBox.critical(None, APP_NAME, f"An unexpected error occurred:\n\n{value}\n\nDetails saved to error.log")


def _prepare_process():
    """A windowed .exe has no console: give print / warnings somewhere harmless to write, and log native crashes."""
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
    try:
        faulthandler.enable(open(data_dir() / "crash.log", "a", encoding="utf-8"))
    except (OSError, RuntimeError, ValueError):
        pass
    if os.name == "nt":      # own taskbar identity / icon instead of python.exe's
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Pulmonix.ChestXrayAnalysis")
        except (AttributeError, OSError):
            pass


def main() -> int:
    multiprocessing.freeze_support()
    _prepare_process()
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--out")
    parser.add_argument("images", nargs="*")
    args, _ = parser.parse_known_args()
    sys.excepthook = _excepthook
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    if args.selftest:                      # headless check of the installation, no window
        from pulmonix.selftest import run
        return run(args.images, args.out)
    app.setWindowIcon(QIcon(logo_pixmap(256)))
    app.setStyle("Fusion")
    font = QFont("Segoe UI", 10)
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    app.setFont(font)
    THEME.set_mode(str(QSettings().value("theme", "dark")), app)
    window = MainWindow(Database(data_dir() / "pulmonix.db"))
    window.persist_window = True
    saved = QSettings().value("geometry")
    if saved:
        window.restoreGeometry(saved)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
