"""System check shown in Settings: what is installed and whether the files the app needs are present.
Contains no patient data (only counts and file names)."""
from __future__ import annotations

import platform
import shutil
import sqlite3
import sys
from importlib import metadata
from pathlib import Path

from ..paths import APP_NAME, APP_VERSION

OK, WARN, FAIL, INFO = "ok", "warn", "fail", "info"
MODEL_FILES = (("model_a_weights.pt", FAIL, "model cannot run"), ("model_a_config.json", FAIL, "model cannot run"),
               ("model_a_card.json", WARN, "evaluation numbers will not be shown"),
               ("gate_view_params.npz", WARN, "image check is off; images are not verified as chest X-rays"))


def _version(pkg: str):
    try:
        return metadata.version(pkg)
    except metadata.PackageNotFoundError:
        return None


def collect(db, engine, model_dir, engine_error: str = "") -> list:
    """Returns [(label, value, level)]."""
    rows = [("Pulmonix", f"v{APP_VERSION}", INFO), ("Python", sys.version.split()[0], INFO),
            ("System", platform.platform(), INFO)]
    for label, pkg, level, hint in (("PySide6", "PySide6", FAIL, "the app cannot start"),
                                    ("PyTorch", "torch", FAIL, "the model cannot run"),
                                    ("torchvision", "torchvision", FAIL, "the model cannot run"),
                                    ("pydicom", "pydicom", WARN, "DICOM files cannot be opened"),
                                    ("segno", "segno", WARN, "the QR code on reports is left out"),
                                    ("Pillow", "pillow", FAIL, "images cannot be read"),
                                    ("NumPy", "numpy", FAIL, "the app cannot run")):
        v = _version(pkg)
        rows.append((label, v if v else f"not installed ({hint})", OK if v else level))
    model_dir = Path(model_dir)
    for name, level, hint in MODEL_FILES:
        f = model_dir / name
        rows.append((name, f"found ({f.stat().st_size / 1e6:.1f} MB)" if f.exists() else f"missing ({hint})",
                     OK if f.exists() else level))
    if engine is not None:
        rows.append(("AI model", "loaded", OK))
    else:
        rows.append(("AI model", f"not loaded{': ' + engine_error if engine_error else ' (still loading)'}",
                     FAIL if engine_error else INFO))
    root = db.path.parent
    try:
        probe = root / ".write_test"
        probe.write_text("ok")
        probe.unlink()
        rows.append(("Data folder", f"{root}  (writable)", OK))
    except OSError as exc:
        rows.append(("Data folder", f"{root}  (NOT writable: {exc})", FAIL))
    free = shutil.disk_usage(root).free
    rows.append(("Free disk space", f"{free / 1e9:.1f} GB", OK if free > 5e8 else WARN))
    try:
        con = sqlite3.connect(db.path)
        res = con.execute("PRAGMA quick_check").fetchone()[0]
        con.close()
        s = db.stats()
        rows.append(("Database", f"{s['patients']} patients, {s['analyses']} analyses, check: {res}",
                     OK if res == "ok" else FAIL))
    except sqlite3.DatabaseError as exc:
        rows.append(("Database", f"error: {exc}", FAIL))
    log = root / "error.log"
    if log.exists() and log.stat().st_size > 0:
        rows.append(("error.log", f"{log.stat().st_size / 1e3:.0f} KB of recorded errors", WARN))
    return rows


def as_text(rows) -> str:
    tag = {OK: "[ OK ]", WARN: "[WARN]", FAIL: "[FAIL]", INFO: "[ -- ]"}
    return "\n".join([f"{APP_NAME} diagnostics (no patient data)"] + [f"{tag[l]} {k}: {v}" for k, v, l in rows])
