# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec: one-folder build.   Use build_windows.bat (or python tools/build.py), not this file directly.
#   dist/Pulmonix/Pulmonix.exe         the app (no console window)
#   dist/Pulmonix/Pulmonix_debug.exe   the same app with a console window, for troubleshooting
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH)
sys.path.insert(0, str(ROOT))
from pulmonix.paths import APP_NAME  # noqa: E402

MODEL = ROOT / "model"
REQUIRED = ["model_a_weights.pt", "model_a_config.json"]
OPTIONAL = ["model_a_card.json", "gate_view_params.npz"]
missing = [n for n in REQUIRED if not (MODEL / n).exists()]
if missing and not os.environ.get("PULMONIX_ALLOW_INCOMPLETE"):
    raise SystemExit(f"\nBUILD STOPPED: these model files are missing in {MODEL}:\n  " + "\n  ".join(missing) +
                     "\nCopy model_a_weights.pt and gate_view_params.npz into the model folder, then build again.\n")
for n in OPTIONAL:
    if not (MODEL / n).exists():
        print(f"WARNING: {n} is not in {MODEL}; the packaged app will lack it.")

datas = [(str(MODEL), "model")]
# pydicom's data folder holds large test files the app never reads
datas += collect_data_files("pydicom", excludes=["data/test_files/*", "data/test_files/**/*"])

hiddenimports = collect_submodules("pydicom") + [
    "PySide6.QtSvg", "PySide6.QtPrintSupport", "PIL.Image", "PIL.ImageOps", "segno",
    "torchvision.models.densenet", "torchvision.transforms",
]

excludes = [
    "matplotlib", "tkinter", "IPython", "jupyter", "notebook", "pytest", "pandas", "scipy", "sklearn",
    "PyQt5", "PyQt6", "PySide2", "cv2", "tensorboard", "onnx", "onnxruntime", "caffe2", "triton",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.Qt3DCore",
    "PySide6.QtMultimedia", "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtBluetooth",
]

icon = ROOT / "assets" / "pulmonix.ico"
version = ROOT / "build" / "version_info.txt"
win = sys.platform == "win32"

a = Analysis(
    [str(ROOT / "main.py")], pathex=[str(ROOT)], binaries=[], datas=datas, hiddenimports=hiddenimports,
    hookspath=[], runtime_hooks=[], excludes=excludes, noarchive=False,
)
pyz = PYZ(a.pure)


def make_exe(name, console):
    return EXE(
        pyz, a.scripts, [], exclude_binaries=True, name=name, console=console, upx=False, debug=False,
        icon=str(icon) if (win and icon.exists()) else None,
        version=str(version) if (win and version.exists()) else None,
        disable_windowed_traceback=False,
    )


exe = make_exe(APP_NAME, False)
exe_debug = make_exe(APP_NAME + "_debug", True)
coll = COLLECT(exe, exe_debug, a.binaries, a.datas, strip=False, upx=False, name=APP_NAME)
