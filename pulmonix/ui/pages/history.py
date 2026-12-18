"""Analysis History: search, filter, review, reopen, delete and export saved analyses."""
from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QIcon
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea,
    QStackedWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ...core.constants import DEFAULT_THRESHOLDS, FINDINGS, PAGE_SIZE
from ...core.db import RANGES, since_for
from ...core.engine import LOW_RELIABILITY
from ..theme import THEME
from ..utils import cached_thumb, fmt_when
from ..widgets import (
    Card, IconButton, ImageBox, Notice, Pager, ScoreRow, clear_layout, confirm, make_table,
)
from .new_analysis import DISCLAIMER, label_for

CHIPS = (("all", "All", None), ("flagged", "With flagged findings", True), ("none", "None flagged", False))
GATE_TEXT = {"pass": "Passed", "warn": "Passed with a warning", "reject": "Rejected",
             "unavailable": "Not verified (gate files were not installed)"}


# ------------------------------------------------------------------------------ CSV
def csv_header() -> list:
    return (["Analysis ID", "Date and time", "Patient ID", "Name", "Age", "Sex", "View"]
            + [f"{l} model score" for l in FINDINGS] + [f"{l} status" for l in FINDINGS]
            + ["Flagged findings"])


def csv_row(r: dict) -> list:
    scores, flags = r.get("scores", {}), r.get("flags", {})
    return ([r["id"], r["created_at"], r["pid"], r["name"], r["age"] if r["age"] is not None else "", r["sex"],
             r["view"]]
            + [f"{scores[l]:.4f}" if l in scores else "" for l in FINDINGS]
            + [("Flagged" if flags.get(l) else "Not flagged") if l in flags else "" for l in FINDINGS]
            + ["; ".join(r.get("flagged", []))])


def write_csv(path, records) -> int:
    """UTF-8 with BOM so Excel on Windows reads it correctly. Returns the number of rows written."""
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(csv_header())
        for r in records:
            w.writerow(csv_row(r))
    return len(records)


# ------------------------------------------------------------------------------ page
class HistoryPage(QWidget):
    title = "Analysis History"
    subtitle = "View and manage past analyses"
    openInViewer = Signal(int)
    reportRequested = Signal(int)
    changed = Signal()

    def __init__(self, db, get_engine=None, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.db, self.get_engine = db, get_engine or (lambda: None)
        self.records: list = []
        self.selected_id = None
        self.chip_key = "all"
        self.detail: dict | None = None

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(18)

        # ------------------------------------------------------------- left: list
        left = Card()
        left.body.setSpacing(10)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search by patient ID, name or finding...")
        self.search.setClearButtonEnabled(True)
        self.range = QComboBox()
        self.range.addItems(list(RANGES))
        self.btn_export = IconButton("  Export CSV", "save", "text", size=16)
        bar.addWidget(self.search, 1)
        bar.addWidget(self.range)
        bar.addWidget(self.btn_export)
        left.body.addLayout(bar)

        chips = QHBoxLayout()
        chips.setSpacing(8)
        group = QButtonGroup(self)
        self.chips = {}
        for key, text, _ in CHIPS:
            b = QPushButton(text)
            b.setCheckable(True)
            b.setProperty("kind", "segment")
            b.setCursor(Qt.PointingHandCursor)
            group.addButton(b)
            b.clicked.connect(lambda _=False, k=key: self._set_chip(k))
            self.chips[key] = b
            chips.addWidget(b)
        self.chips["all"].setChecked(True)
        chips.addStretch(1)
        self.note = label_for("", "Small")
        chips.addWidget(self.note)
        left.body.addLayout(chips)

        self.table = make_table(["", "Patient", "Date & time", "Flagged findings"], stretch=(1, 3))
        self.table.setColumnWidth(0, 62)
        self.table.setColumnWidth(2, 190)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setDefaultSectionSize(54)
        self.table.setIconSize(QSize(44, 44))
        self.table.itemSelectionChanged.connect(self._on_select)
        left.body.addWidget(self.table, 1)
        self.empty = label_for("", "Muted")
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignCenter)
        left.body.addWidget(self.empty)
        self.pager = Pager(PAGE_SIZE)
        self.pager.changed.connect(self._go_page)
        left.body.addWidget(self.pager)
        root.addWidget(left, 1)

        # ------------------------------------------------------------ right: details
        right = QVBoxLayout()
        right.setSpacing(10)
        self.stack = QStackedWidget()
        ph = Card()
        msg = label_for("Select an analysis from the list to see its details.", "Muted")
        msg.setAlignment(Qt.AlignCenter)
        msg.setWordWrap(True)
        ph.body.addStretch(1)
        ph.body.addWidget(msg)
        ph.body.addStretch(1)
        self.stack.addWidget(ph)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        self.d_lay = QVBoxLayout(inner)
        self.d_lay.setContentsMargins(0, 0, 10, 0)
        self.d_lay.setSpacing(12)
        scroll.setWidget(inner)
        self.stack.addWidget(scroll)
        right.addWidget(self.stack, 1)

        btns = QHBoxLayout()
        self.btn_open = IconButton("  Open in viewer", "scan", "#FFFFFF", "#FFFFFF", 18)
        self.btn_open.setProperty("kind", "primary")
        self.btn_report = IconButton("  Report", "report", "text", size=16)
        self.btn_delete = IconButton("Delete", "", "text")
        self.btn_delete.setProperty("kind", "danger")
        btns.addWidget(self.btn_open, 1)
        btns.addWidget(self.btn_report)
        btns.addWidget(self.btn_delete)
        right.addLayout(btns)
        disc = label_for(DISCLAIMER, "Small")
        disc.setWordWrap(True)
        right.addWidget(disc)
        wrap = QWidget()
        wrap.setLayout(right)
        wrap.setFixedWidth(420)
        root.addWidget(wrap)

        # ------------------------------------------------------------------ wiring
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self.apply_filters)
        self.search.textChanged.connect(lambda _: self._timer.start())
        self.range.currentIndexChanged.connect(lambda _: self.apply_filters())
        self.btn_export.clicked.connect(self._export)
        self.btn_open.clicked.connect(self._open)
        self.btn_report.clicked.connect(lambda: self.selected_id is not None and self.reportRequested.emit(self.selected_id))
        self.btn_delete.clicked.connect(self._delete)
        THEME.changed.connect(self._restyle)
        self._set_detail_enabled(False)
        self.reload()

    # ------------------------------------------------------------------ list state
    def _flag_filter(self):
        return {k: f for k, _, f in CHIPS}[self.chip_key]

    def _set_chip(self, key: str):
        self.chip_key = key
        self.apply_filters()

    def apply_filters(self):
        """Search text, date range or chip changed: go back to the first page."""
        self._timer.stop()
        self.pager.page = 0
        self.reload()

    def _go_page(self, page: int):
        self.pager.page = page
        self.reload()

    def refresh(self):
        self.reload()

    def reload(self):
        search = self.search.text().strip()
        since = since_for(self.range.currentText())
        counts = self.db.analyses_counts(search, since)
        for key, text, _ in CHIPS:
            self.chips[key].setText(f"{text} ({counts[key]})")
        total = counts[self.chip_key]
        page = max(0, min(self.pager.page, -(-total // PAGE_SIZE) - 1)) if total else 0
        self.records = self.db.analyses_list(search, self._flag_filter(), since, None, PAGE_SIZE, page * PAGE_SIZE)
        self.pager.set_state(page, total)
        self._fill_table()
        if total == 0:
            anything = self.db.stats()["analyses"] > 0
            self.empty.setText("No saved analyses match these filters." if anything else
                               "No saved analyses yet. Run a new analysis and press \"Save to History\" to see it here.")
        self.empty.setVisible(total == 0)
        self.table.setVisible(total > 0)
        self.btn_export.setEnabled(total > 0)

        ids = [r["id"] for r in self.records]
        if self.selected_id not in ids:
            self.selected_id = ids[0] if ids else None
        self._select_row_for(self.selected_id)
        self._show_detail()

    def _fill_table(self):
        c = THEME.c
        t = self.table
        t.blockSignals(True)
        t.setRowCount(len(self.records))
        for i, r in enumerate(self.records):
            thumb = QTableWidgetItem()
            thumb.setIcon(QIcon(cached_thumb(self.db.image_path(r["image_file"]), 44)))
            who = r["pid"] + (f'   {r["name"]}' if r["name"] else "")
            who_item = QTableWidgetItem(who)
            when = QTableWidgetItem(fmt_when(r["created_at"]))
            fl = r["flagged"]
            findings = QTableWidgetItem(", ".join(fl) if fl else "None flagged")
            findings.setForeground(QBrush(QColor(c["danger"] if fl else c["muted"])))
            findings.setToolTip(", ".join(fl) if fl else "No finding exceeded its decision threshold")
            for col, it in enumerate((thumb, who_item, when, findings)):
                it.setData(Qt.UserRole, r["id"])
                t.setItem(i, col, it)
        t.blockSignals(False)

    def _restyle(self):
        self._fill_table()
        self._select_row_for(self.selected_id)

    def _select_row_for(self, analysis_id):
        self.table.blockSignals(True)
        self.table.clearSelection()
        for i, r in enumerate(self.records):
            if r["id"] == analysis_id:
                self.table.selectRow(i)
        self.table.blockSignals(False)

    def _on_select(self):
        rows = self.table.selectionModel().selectedRows()
        self.selected_id = self.records[rows[0].row()]["id"] if rows else None
        self._show_detail()

    def focus_analysis(self, analysis_id: int):
        """Clear all filters and jump to the page that holds this analysis."""
        pos = self.db.analysis_position(analysis_id)
        if pos is None:
            return
        for w in (self.search, self.range):
            w.blockSignals(True)
        self.search.clear()
        self.range.setCurrentIndex(0)
        for w in (self.search, self.range):
            w.blockSignals(False)
        self._timer.stop()
        self.chip_key = "all"
        self.chips["all"].setChecked(True)
        self.pager.page = pos // PAGE_SIZE
        self.selected_id = analysis_id
        self.reload()

    # --------------------------------------------------------------------- details
    def _set_detail_enabled(self, on: bool):
        for b in (self.btn_open, self.btn_report, self.btn_delete):
            b.setEnabled(on)

    def _show_detail(self):
        clear_layout(self.d_lay)
        d = self.db.get_analysis(self.selected_id) if self.selected_id is not None else None
        self.detail = d
        self._set_detail_enabled(d is not None)
        if d is None:
            self.stack.setCurrentIndex(0)
            return
        self.stack.setCurrentIndex(1)
        lay = self.d_lay

        # header
        head = Card()
        head.body.setSpacing(4)
        who = d["pid"] + (f'   -   {d["name"]}' if d["name"] else "")
        t = QLabel(who)
        t.setObjectName("H2")
        t.setWordWrap(True)
        bits = [x for x in (f'{d["age"]} yrs' if d["age"] else "", d["sex"], fmt_when(d["created_at"])) if x]
        head.body.addWidget(t)
        head.body.addWidget(label_for("   |   ".join(bits), "Muted"))
        lay.addWidget(head)

        # images
        ic = Card("Images", "image")
        row = QHBoxLayout()
        row.setSpacing(10)
        for title, file, ph in (("Original", d["image_file"], "Image file missing"),
                                (f'Grad-CAM - {d["heatmap_label"]}' if d["heatmap_file"] and d["heatmap_label"]
                                 else "Grad-CAM", d["heatmap_file"], "No heatmap was saved with this analysis")):
            col = QVBoxLayout()
            col.setSpacing(4)
            col.addWidget(label_for(title, "H3"))
            box = ImageBox(172)
            box.show_file(self.db.image_path(file) if file else None, ph)
            col.addWidget(box)
            row.addLayout(col)
        ic.body.addLayout(row)
        cap = label_for("The heatmap is an attribution aid, not a lesion location.", "Small")
        cap.setWordWrap(True)
        ic.body.addWidget(cap)
        lay.addWidget(ic)

        # findings
        eng = self.get_engine()
        thr = eng.thresholds if eng is not None else DEFAULT_THRESHOLDS
        fc = Card("Findings", "pulse")
        fc.body.setSpacing(2)
        for lab in FINDINGS:
            if lab in d["scores"]:
                fc.body.addWidget(ScoreRow(lab, d["scores"][lab], thr.get(lab, DEFAULT_THRESHOLDS[lab]),
                                           bool(d["flags"].get(lab))))
        leg = label_for("Model scores, not probabilities. Bar marker = decision threshold.", "Small")
        leg.setWordWrap(True)
        fc.body.addWidget(leg)
        for lab in d["flagged"]:
            if lab in LOW_RELIABILITY:
                n = label_for(f"{lab}: {LOW_RELIABILITY[lab]}", "Small")
                n.setWordWrap(True)
                fc.body.addWidget(n)
        lay.addWidget(fc)

        # analysis details
        g = d["gate"] or {}
        status = g.get("status", "unavailable")
        lat = g.get("lateral_prob")
        view = d["view"].capitalize() if d["view"] else "-"
        if lat is not None:
            view += f"  (lateral score {lat:.2f})"
        gate = GATE_TEXT.get(status, status)
        if g.get("score") is not None:
            gate += f"  (score {g['score']:.0f})"
        dc = Card("Analysis details", "info")
        dc.body.setSpacing(4)
        for k, v in (("Model", d["model_version"] or "-"), ("Source", d["source"] or "Image file"), ("View", view),
                     ("Image check", gate), ("Saved", fmt_when(d["created_at"]))):
            r = QHBoxLayout()
            a, b = label_for(k, "Muted"), QLabel(v)
            a.setFixedWidth(92)
            b.setWordWrap(True)
            r.addWidget(a)
            r.addWidget(b, 1)
            dc.body.addLayout(r)
        notice = Notice()
        notice.show_message(g.get("notes", []), "warn")
        dc.body.addWidget(notice)
        lay.addWidget(dc)

        # notes
        nc = Card("Notes", "report")
        notes = QLabel(d["patient_notes"] or "No clinical notes were recorded for this patient.")
        notes.setObjectName("Muted" if not d["patient_notes"] else "")
        notes.setWordWrap(True)
        notes.setTextFormat(Qt.PlainText)
        notes.setTextInteractionFlags(Qt.TextSelectableByMouse)
        nc.body.addWidget(notes)
        lay.addWidget(nc)
        lay.addStretch(1)

    # --------------------------------------------------------------------- actions
    def _open(self):
        if self.selected_id is not None:
            self.openInViewer.emit(self.selected_id)

    def _delete(self):
        d = self.detail
        if d is None:
            return
        who = d["pid"] + (f' ({d["name"]})' if d["name"] else "")
        if not confirm(self, "Delete analysis",
                       f"Permanently delete analysis #{d['id']} for {who}?\n\n"
                       "The saved image and heatmap are removed. The patient record is kept."):
            return
        self.db.delete_analysis(d["id"])
        self.selected_id = None
        self.reload()
        self.changed.emit()

    def _export(self):
        search = self.search.text().strip()
        records = self.db.analyses_list(search, self._flag_filter(), since_for(self.range.currentText()),
                                        None, limit=-1, offset=0)
        if not records:
            return
        default = str(Path.home() / f"pulmonix_history_{datetime.now():%Y%m%d}.csv")
        path, _ = QFileDialog.getSaveFileName(self, "Export history to CSV", default, "CSV files (*.csv)")
        if not path:
            return
        try:
            n = write_csv(path, records)
        except OSError as exc:
            QMessageBox.warning(self, "Export failed", f"Could not write the file:\n{exc}")
            return
        self.note.setText(f"Exported {n} record{'s' if n != 1 else ''} to {Path(path).name}")
