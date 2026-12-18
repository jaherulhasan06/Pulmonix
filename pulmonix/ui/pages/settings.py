"""Settings: appearance, report details, data and backup, AI model facts, system check, about."""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QFileDialog, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QMessageBox, QRadioButton, QScrollArea, QVBoxLayout, QWidget,
)

from ...core import backup, diagnostics
from ...core.settings import MAX_TEXT
from ...paths import APP_VERSION, model_dir
from ..theme import THEME
from ..utils import fmt_bytes
from ..widgets import Card, IconButton, clear_layout, confirm
from .new_analysis import DISCLAIMER, label_for

LEVEL_GLYPH = {diagnostics.OK: "\u2713", diagnostics.WARN: "!", diagnostics.FAIL: "\u2717", diagnostics.INFO: "\u00b7"}
LEVEL_COLOR = {diagnostics.OK: "success", diagnostics.WARN: "warn", diagnostics.FAIL: "danger", diagnostics.INFO: "muted"}


class _Busy:
    """Wait cursor around a slow action."""

    def __enter__(self):
        QApplication.setOverrideCursor(Qt.WaitCursor)

    def __exit__(self, *exc):
        QApplication.restoreOverrideCursor()


def _fmt_iso(iso: str) -> str:
    try:
        return f"{datetime.fromisoformat(iso):%d %b %Y, %I:%M %p}"
    except (TypeError, ValueError):
        return iso or "unknown"


class SettingsPage(QWidget):
    title = "Settings"
    subtitle = "Appearance, reports, data and system check"
    themeRequested = Signal(str)
    dataChanged = Signal()        # after a restore or "delete all data": other pages must reload

    def __init__(self, get_engine, db, settings, get_engine_error=None, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.get_engine, self.db, self.settings = get_engine, db, settings
        self.get_engine_error = get_engine_error or (lambda: "")
        self._rows: list = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        inner = QWidget()
        root = QHBoxLayout(inner)
        root.setContentsMargins(0, 0, 10, 0)
        root.setSpacing(18)
        scroll.setWidget(inner)
        left, right = QVBoxLayout(), QVBoxLayout()
        left.setSpacing(14)
        right.setSpacing(14)

        # ----------------------------------------------------------------- appearance
        ap = Card("Appearance", "settings")
        row = QHBoxLayout()
        self.r_dark, self.r_light = QRadioButton("Dark"), QRadioButton("Light")
        grp = QButtonGroup(self)
        for r in (self.r_dark, self.r_light):
            grp.addButton(r)
            row.addWidget(r)
        row.addStretch(1)
        ap.body.addLayout(row)
        self.r_dark.toggled.connect(lambda on: on and self.themeRequested.emit("dark"))
        self.r_light.toggled.connect(lambda on: on and self.themeRequested.emit("light"))
        left.addWidget(ap)

        # ------------------------------------------------------------- report details
        rc = Card("Report letterhead and signatures", "report")
        rc.body.setSpacing(6)
        hint = label_for("Printed in the header and signature blocks of the PDF reports. All fields are optional; "
                         "leave a field empty to leave it out.", "Small")
        hint.setWordWrap(True)
        rc.body.addWidget(hint)
        self.fields = {}
        for title, key, ph in (
                ("Centre or institution name", "institution", "Large header name (default: PULMONIX)"),
                ("Tagline", "unit", "e.g. IMAGING CENTER"),
                ("Phone number(s)", "phone", "e.g. +91 98765 43210  |  +91 22 4012 3456"),
                ("Email", "email", "e.g. info@example.com"),
                ("Website", "website", "e.g. www.example.com"),
                ("Address", "address", "One line"),
                ("Services strip (blue band under the header)", "services", "e.g. Digital X-Ray | CT | MRI | Ultrasound"),
                ("Radiologic technologist (name, qualification)", "sig_tech", "Printed under the first signature line"),
                ("Reporting radiologist (name, qualification)", "sig_rad", "Printed under the second signature line"),
                ("Consultant radiologist (name, qualification)", "sig_cons", "Printed under the third signature line"),
                ("Prepared by", "prepared_by", "Small line above the footer")):
            self.fields[key] = self._field(rc, title, key, ph)
        self.f_inst, self.f_unit, self.f_by = self.fields["institution"], self.fields["unit"], self.fields["prepared_by"]
        self.c_name = QCheckBox("Include the patient name on reports")
        self.c_name.toggled.connect(lambda on: self._save("report_include_name", on))
        rc.body.addWidget(self.c_name)
        self.rep_state = label_for("", "Small")
        rc.body.addWidget(self.rep_state)
        left.addWidget(rc)

        # ------------------------------------------------------------- data and backup
        dc = Card("Data and backup", "save")
        dc.body.setSpacing(6)
        self.st_path = QLabel()
        self.st_path.setWordWrap(True)
        self.st_path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.st_info = label_for("", "Muted")
        self.st_info.setWordWrap(True)
        dc.body.addWidget(self.st_path)
        dc.body.addWidget(self.st_info)
        grid = QGridLayout()
        grid.setSpacing(8)
        self.btn_open = IconButton("  Open data folder", "arrow", "text", size=16)
        self.btn_backup = IconButton("  Create backup...", "save", "text", size=16)
        self.btn_restore = IconButton("  Restore backup...", "upload", "text", size=16)
        self.btn_wipe = IconButton("Delete all data...", "", "text")
        self.btn_wipe.setProperty("kind", "danger")
        for i, b in enumerate((self.btn_open, self.btn_backup, self.btn_restore, self.btn_wipe)):
            grid.addWidget(b, i // 2, i % 2)
        dc.body.addLayout(grid)
        self.data_state = label_for("", "Small")
        self.data_state.setWordWrap(True)
        dc.body.addWidget(self.data_state)
        note = label_for("Records and images are stored only on this computer. Backups contain patient records "
                         "and images: keep them somewhere private.", "Small")
        note.setWordWrap(True)
        dc.body.addWidget(note)
        left.addWidget(dc)
        left.addStretch(1)
        self.btn_open.clicked.connect(self.open_data_folder)
        self.btn_backup.clicked.connect(self.create_backup)
        self.btn_restore.clicked.connect(self.restore_backup)
        self.btn_wipe.clicked.connect(self.delete_all)

        # ----------------------------------------------------------------- AI model
        self.model_card = Card("AI Model", "pulse")
        self.model_body = QVBoxLayout()
        self.model_card.body.addLayout(self.model_body)
        right.addWidget(self.model_card)

        # --------------------------------------------------------------- system check
        sc = Card("System check", "info")
        self.sys_body = QVBoxLayout()
        self.sys_body.setSpacing(3)
        sc.body.addLayout(self.sys_body)
        brow = QHBoxLayout()
        self.btn_copy = IconButton("  Copy diagnostics", "report", "text", size=16)
        self.btn_recheck = IconButton("  Re-run check", "rotate", "text", size=16)
        self.btn_log = IconButton("Open error log", "", "text")
        brow.addWidget(self.btn_copy)
        brow.addWidget(self.btn_recheck)
        brow.addWidget(self.btn_log)
        brow.addStretch(1)
        sc.body.addLayout(brow)
        self.sys_state = label_for("", "Small")
        sc.body.addWidget(self.sys_state)
        sn = label_for("Diagnostics contain versions, file names and counts only, never patient data.", "Small")
        sn.setWordWrap(True)
        sc.body.addWidget(sn)
        right.addWidget(sc)
        self.btn_copy.clicked.connect(self.copy_diagnostics)
        self.btn_recheck.clicked.connect(self.refresh_system)
        self.btn_log.clicked.connect(self.open_error_log)

        # ------------------------------------------------------------------- about
        ab = Card("About", "info")
        for text in (f"Pulmonix  v{APP_VERSION}", "AI-assisted chest X-ray analysis (research use only)", DISCLAIMER):
            lab = label_for(text, "Muted")
            lab.setWordWrap(True)
            lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            ab.body.addWidget(lab)
        right.addWidget(ab)
        right.addStretch(1)

        root.addLayout(left, 1)
        root.addLayout(right, 1)
        THEME.changed.connect(self._restyle)
        self.sync_theme()
        self.load_fields()
        self.refresh_storage()

    # ------------------------------------------------------------------ report fields
    def _field(self, card, title, key, placeholder) -> QLineEdit:
        card.body.addWidget(label_for(title, "H3"))
        e = QLineEdit()
        e.setPlaceholderText(placeholder)
        e.setMaxLength(MAX_TEXT)
        e.editingFinished.connect(lambda k=key, w=e: self._save(k, w.text()))
        card.body.addWidget(e)
        return e

    def _save(self, key, value):
        if self.settings.get(key) == (bool(value) if isinstance(self.settings.get(key), bool) else str(value).strip()):
            return
        try:
            self.settings.set(key, value)
        except OSError as exc:
            self.rep_state.setText(f"Could not save settings: {exc}")
            return
        self.rep_state.setText("Saved")

    def load_fields(self):
        for key, w in self.fields.items():
            w.setText(self.settings.get(key))
        self.c_name.blockSignals(True)
        self.c_name.setChecked(self.settings.get("report_include_name"))
        self.c_name.blockSignals(False)
        self.rep_state.setText("")

    # --------------------------------------------------------------------- theme
    def sync_theme(self):
        r = self.r_dark if THEME.mode == "dark" else self.r_light
        r.blockSignals(True)
        r.setChecked(True)
        r.blockSignals(False)

    def _restyle(self):
        self._render_system()

    # ------------------------------------------------------------------- storage
    def refresh_storage(self):
        s = self.db.stats()
        self.st_path.setText(f"Data folder: {self.db.path.parent}")
        self.st_info.setText(f"{s['patients']} patients, {s['analyses']} saved analyses, "
                             f"{fmt_bytes(self.db.images_size())} of images")

    def open_data_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.db.path.parent)))

    def create_backup(self):
        base = Path.home() / "Documents"
        base = base if base.is_dir() else Path.home()
        default = str(base / f"Pulmonix_backup_{datetime.now():%Y%m%d_%H%M}.zip")
        path, _ = QFileDialog.getSaveFileName(self, "Create backup", default, "Pulmonix backup (*.zip)")
        if not path:
            return
        if not path.lower().endswith(".zip"):
            path += ".zip"
        try:
            with _Busy():
                info = backup.create_backup(self.db, path, self.settings.path)
        except (OSError, sqlite3.Error) as exc:
            QMessageBox.warning(self, "Backup failed", f"The backup could not be created:\n{exc}")
            return
        self.data_state.setText(f"Backup saved: {Path(path).name}  ({fmt_bytes(info['size'])}, "
                                f"{info['patients']} patients, {info['analyses']} analyses)")

    def restore_backup(self):
        path, _ = QFileDialog.getOpenFileName(self, "Restore backup", "", "Pulmonix backup (*.zip)")
        if not path:
            return
        try:
            with _Busy():
                info = backup.inspect_backup(path)
        except backup.BackupError as exc:
            QMessageBox.warning(self, "Cannot restore", str(exc))
            return
        if not confirm(self, "Restore backup",
                       f"Restore this backup?\n\nCreated: {_fmt_iso(str(info.get('created') or ''))}\n"
                       f"Contains: {info['patients']} patients, {info['analyses']} analyses, {info['images']} images\n\n"
                       "This REPLACES all current data. A safety copy of the current data is saved first, "
                       "in the 'backups' folder inside the data folder.", yes="Restore"):
            return
        try:
            with _Busy():
                done = backup.restore_backup(self.db, path, self.settings.path)
        except (backup.BackupError, OSError, sqlite3.Error) as exc:
            QMessageBox.warning(self, "Restore failed", f"The backup could not be restored:\n{exc}")
            return
        self.settings.load()
        self.load_fields()
        self.refresh_storage()
        self.data_state.setText(f"Restored {done['patients']} patients and {done['analyses']} analyses. "
                                f"Previous data saved as {Path(done['safety_copy']).name}.")
        self.dataChanged.emit()

    def delete_all(self):
        s = self.db.stats()
        if not s["patients"] and not s["analyses"]:
            self.data_state.setText("There is no data to delete.")
            return
        if not confirm(self, "Delete all data",
                       f"Permanently delete {s['patients']} patients, {s['analyses']} analyses and all saved images?\n\n"
                       "This cannot be undone. Create a backup first if you may need them.", yes="Continue"):
            return
        text, ok = QInputDialog.getText(self, "Confirm deletion", "Type DELETE to permanently delete all data:")
        if not ok or text.strip() != "DELETE":
            self.data_state.setText("Cancelled. Nothing was deleted.")
            return
        try:
            self.db.clear_all()
        except (OSError, sqlite3.Error) as exc:
            QMessageBox.warning(self, "Delete failed", f"Not everything could be deleted:\n{exc}")
        self.refresh_storage()
        self.data_state.setText("All patients, analyses and images were deleted.")
        self.dataChanged.emit()

    # ------------------------------------------------------------------ AI model
    def refresh_model(self):
        clear_layout(self.model_body)
        eng = self.get_engine()
        if eng is None:
            self.model_body.addWidget(label_for("Model not loaded.", "Muted"))
            return
        card = eng.card or {}
        lines = [("Model", eng.version), ("Input size", f'{eng.cfg["input_size"]} x {eng.cfg["input_size"]}'),
                 ("Image check (gate)", "installed" if eng.gate else "not installed")]
                # Safely read model evaluation metadata
        validation = card.get("validation") or {}
        lt = card.get("locked_test") or {}
        external = card.get("external_check_valid_csv") or {}

        def format_metric(value):
            if isinstance(value, (int, float)):
                return f"{value:.3f}"
            return "Not available"

        val_auc = format_metric(validation.get("macro_auroc"))
        test_auc = format_metric(lt.get("macro_auroc"))
        ext_auc = format_metric(external.get("macro_auroc"))

        ci = lt.get("macro_auroc_ci95")

        if (
            isinstance(ci, (list, tuple))
            and len(ci) == 2
            and all(isinstance(x, (int, float)) for x in ci)
        ):
            test_auc += f" (95% CI {ci[0]:.3f}-{ci[1]:.3f})"

        lines += [
            ("Validation macro AUROC", val_auc),
            ("Locked test macro AUROC", test_auc),
            ("External check (valid.csv)", ext_auc)
        ]
        for k, v in lines:
            r = QHBoxLayout()
            r.setContentsMargins(0, 2, 0, 2)
            a, b = label_for(k, "Muted"), QLabel(v)
            b.setWordWrap(True)
            r.addWidget(a, 1)
            r.addWidget(b, 1)
            w = QWidget()
            w.setLayout(r)
            self.model_body.addWidget(w)

        t = label_for("Per-finding results", "H3")
        self.model_body.addSpacing(6)
        self.model_body.addWidget(t)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(4)
        heads = ("Finding", "AUROC val", "AUROC test", "AUROC ext", "Threshold", "Sens", "Spec")
        for c, h in enumerate(heads):
            grid.addWidget(label_for(h, "Small"), 0, c)

        def by_label(rows):
            return {r["label"]: r for r in (rows or [])}
        test, ext = by_label(card.get("locked_test", {}).get("per_class")), by_label(card.get("external_check_valid_csv", {}).get("per_class"))
        val = card.get("validation", {}).get("per_class_auroc", {})

        def f(x):
            return f"{x:.3f}" if isinstance(x, (int, float)) else "-"
        for i, (lab, thr) in enumerate(eng.thresholds.items(), start=1):
            tr = test.get(lab, {})
            star = "*" if lab == "Atelectasis" else ""
            vals = (lab + star, f(val.get(lab)), f(tr.get("auroc")), f(ext.get(lab, {}).get("auroc")), f"{thr:.3f}",
                    f(tr.get("sens@thr")), f(tr.get("spec@thr")))
            for c, v in enumerate(vals):
                grid.addWidget(QLabel(v) if c == 0 else label_for(v, "Muted"), i, c)
        grid.setColumnStretch(0, 2)
        gw = QWidget()
        gw.setLayout(grid)
        self.model_body.addWidget(gw)
        note = label_for("Thresholds were fixed on validation data and cannot be changed. Sens / Spec are the "
                         "locked test set at the threshold. * Atelectasis: lower reliability (AUROC 0.73-0.82 "
                         "across sets). Frontal views only; lateral views score lower.", "Small")
        note.setWordWrap(True)
        self.model_body.addWidget(note)

    # ------------------------------------------------------------------ system check
    def refresh_system(self):
        self._rows = diagnostics.collect(self.db, self.get_engine(), model_dir(), self.get_engine_error())
        self._render_system()
        self.sys_state.setText("")

    def _render_system(self):
        clear_layout(self.sys_body)
        c = THEME.c
        for label, value, level in self._rows:
            row = QHBoxLayout()
            row.setContentsMargins(0, 1, 0, 1)
            g = QLabel(LEVEL_GLYPH[level])
            g.setFixedWidth(16)
            g.setStyleSheet(f"color: {c[LEVEL_COLOR[level]]}; font-weight: 700;")
            a = label_for(label, "Muted")
            a.setFixedWidth(130)
            b = QLabel(value)
            b.setWordWrap(True)
            b.setTextInteractionFlags(Qt.TextSelectableByMouse)
            row.addWidget(g)
            row.addWidget(a)
            row.addWidget(b, 1)
            w = QWidget()
            w.setLayout(row)
            self.sys_body.addWidget(w)
        self.btn_log.setVisible((self.db.path.parent / "error.log").exists())

    def copy_diagnostics(self):
        if not self._rows:
            self.refresh_system()
        QApplication.clipboard().setText(diagnostics.as_text(self._rows))
        self.sys_state.setText("Copied to the clipboard.")

    def open_error_log(self):
        log = self.db.path.parent / "error.log"
        if log.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(log)))

    # ------------------------------------------------------------------ page refresh
    def refresh(self):
        self.sync_theme()
        self.load_fields()
        self.refresh_storage()
        self.refresh_model()
        self.refresh_system()
