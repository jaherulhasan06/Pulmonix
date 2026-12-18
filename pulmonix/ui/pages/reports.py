"""Reports: pick a saved analysis, preview the one-page report, save it as PDF or print it."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QMarginsF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon, QPageSize, QPixmap
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QScrollArea,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from ...core import report
from ...core.constants import PAGE_SIZE
from ...core.db import RANGES, since_for
from ..theme import THEME
from ..utils import cached_thumb, fmt_when
from ..widgets import Card, IconButton, Pager, make_table
from .new_analysis import DISCLAIMER, label_for

PREVIEW_W = 176          # width of one page thumbnail; the report has two pages shown side by side
TEXT_LIMITS = {"findings": 600, "impression": 240, "advice": 160, "review": 300}


class ReportPreviewDialog(QDialog):
    """Own preview window (both pages, zoom, Save PDF, Print). Replaces Qt's native print-preview dialog."""
    savePdf = Signal()
    printRequested = Signal()

    def __init__(self, data: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Report preview - {data['report_id']}")
        self.resize(960, 880)
        self._zoom = None                      # None = fit to width
        self._images = report.render_pages(data, 1400)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)
        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.btn_out = IconButton("", "zoom_out", "text", size=16)
        self.btn_in = IconButton("", "zoom_in", "text", size=16)
        self.btn_fit = IconButton("  Fit width", "fit", "text", size=16)
        self.lbl = label_for("", "Muted")
        for b in (self.btn_out, self.btn_in, self.btn_fit):
            bar.addWidget(b)
        bar.addWidget(self.lbl)
        bar.addStretch(1)
        self.btn_save = IconButton("  Save PDF", "save", "#FFFFFF", "#FFFFFF", 16)
        self.btn_save.setProperty("kind", "primary")
        self.btn_print = IconButton("  Print", "report", "text", size=16)
        self.btn_close = IconButton("Close", "", "text")
        for b in (self.btn_save, self.btn_print, self.btn_close):
            bar.addWidget(b)
        lay.addLayout(bar)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        inner = QWidget()
        self.col = QVBoxLayout(inner)
        self.col.setContentsMargins(20, 14, 20, 14)
        self.col.setSpacing(18)
        self.labels = []
        for i in range(len(self._images)):
            lab = QLabel()
            lab.setAlignment(Qt.AlignCenter)
            lab.setStyleSheet("border: 1px solid rgba(128,150,190,110); background: #FFFFFF;")
            self.col.addWidget(lab, 0, Qt.AlignHCenter)
            self.labels.append(lab)
        self.col.addStretch(1)
        self.scroll.setWidget(inner)
        lay.addWidget(self.scroll, 1)
        self.btn_in.clicked.connect(lambda: self._step(1.25))
        self.btn_out.clicked.connect(lambda: self._step(0.8))
        self.btn_fit.clicked.connect(lambda: self._set_zoom(None))
        self.btn_save.clicked.connect(self.savePdf)
        self.btn_print.clicked.connect(self.printRequested)
        self.btn_close.clicked.connect(self.accept)
        self._apply()

    def _width(self) -> int:
        fit = max(300, self.scroll.viewport().width() - 70)
        return fit if self._zoom is None else int(fit * self._zoom)

    def _step(self, k):
        self._set_zoom(min(3.0, max(0.4, (self._zoom or 1.0) * k)))

    def _set_zoom(self, z):
        self._zoom = z
        self._apply()

    def _apply(self):
        w = self._width()
        for lab, img in zip(self.labels, self._images):
            lab.setPixmap(QPixmap.fromImage(img).scaledToWidth(w, Qt.SmoothTransformation))
        self.lbl.setText("Fitted" if self._zoom is None else f"{round(self._zoom * 100)}%")

    def _later(self):
        QTimer.singleShot(0, self._apply)      # after the layout has given the scroll area its final size

    def showEvent(self, e):
        super().showEvent(e)
        self._later()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._zoom is None and self.labels:
            self._later()


class ReportsPage(QWidget):
    title = "Reports"
    subtitle = "View, manage and export analysis reports"

    def __init__(self, db, get_engine=None, get_options=None, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.db, self.get_engine = db, get_engine or (lambda: None)
        self.get_options = get_options or (lambda: None)
        self.records: list = []
        self.selected_id = None
        self.last_pdf: Path | None = None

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
        bar.addWidget(self.search, 1)
        bar.addWidget(self.range)
        left.body.addLayout(bar)
        hint = label_for("A report can be created for any saved analysis. Pick one to preview it.", "Small")
        left.body.addWidget(hint)
        self.table = make_table(["", "Patient", "Date & time", "Report ID"], stretch=(1,))
        self.table.setColumnWidth(0, 62)
        self.table.setColumnWidth(2, 190)
        self.table.setColumnWidth(3, 110)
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

        # ------------------------------------------------------------ right: preview + actions
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFixedWidth(420)
        inner = QWidget()
        il = QVBoxLayout(inner)
        il.setContentsMargins(0, 0, 10, 0)
        il.setSpacing(12)

        ac = Card("Report", "report")
        self.who = label_for("Select an analysis from the list.", "Muted")
        self.who.setWordWrap(True)
        ac.body.addWidget(self.who)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.btn_preview = IconButton("  Preview", "scan", "text", size=16)
        self.btn_save = IconButton("  Save PDF", "save", "#FFFFFF", "#FFFFFF", 16)
        self.btn_save.setProperty("kind", "primary")
        self.btn_print = IconButton("  Print", "report", "text", size=16)
        for b in (self.btn_preview, self.btn_save, self.btn_print):
            row.addWidget(b, 1)
        ac.body.addLayout(row)
        srow = QHBoxLayout()
        self.status = label_for("", "Small")
        self.status.setWordWrap(True)
        self.btn_open_pdf = IconButton("Open PDF", "arrow", "text", size=14)
        self.btn_open_pdf.setProperty("kind", "ghost")
        self.btn_open_pdf.setVisible(False)
        srow.addWidget(self.status, 1)
        srow.addWidget(self.btn_open_pdf)
        ac.body.addLayout(srow)
        il.addWidget(ac)

        tc = Card("Clinician text for the report", "report")
        tc.body.setSpacing(4)
        hint = label_for("Written by the reporting clinician. Printed on page 1 (and the review box on page 2). "
                         "Empty fields print as ruled lines for handwriting.", "Small")
        hint.setWordWrap(True)
        tc.body.addWidget(hint)
        self.ed = {}
        for key, title, h in (("findings", "Findings (one point per line)", 92), ("impression", "Impression", 54),
                              ("advice", "Advice", 40), ("review", "Clinician review / notes (page 2)", 54)):
            tc.body.addWidget(label_for(title, "H3"))
            e = QPlainTextEdit()
            e.setFixedHeight(h)
            e.textChanged.connect(lambda k=key: self._limit(k))
            self.ed[key] = e
            tc.body.addWidget(e)
        trow = QHBoxLayout()
        self.text_state = label_for("", "Small")
        self.btn_text = IconButton("  Save text", "save", "#FFFFFF", "#FFFFFF", 16)
        self.btn_text.setProperty("kind", "primary")
        trow.addWidget(self.text_state, 1)
        trow.addWidget(self.btn_text)
        tc.body.addLayout(trow)
        il.addWidget(tc)

        pc = Card("Preview (page 1 and page 2)", "image")
        prow = QHBoxLayout()
        prow.setSpacing(8)
        self.previews = []
        for _ in range(report.PAGES):
            lab = QLabel()
            lab.setAlignment(Qt.AlignCenter)
            lab.setFixedSize(PREVIEW_W, round(PREVIEW_W * report.PAGE_H / report.PAGE_W))
            lab.setStyleSheet("border: 1px solid rgba(128,150,190,90); background: #FFFFFF;")
            prow.addWidget(lab)
            self.previews.append(lab)
        pc.body.addLayout(prow)
        il.addWidget(pc)
        disc = label_for(DISCLAIMER, "Small")
        disc.setWordWrap(True)
        il.addWidget(disc)
        il.addStretch(1)
        scroll.setWidget(inner)
        root.addWidget(scroll)

        # ------------------------------------------------------------------ wiring
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self.apply_filters)
        self.search.textChanged.connect(lambda _: self._timer.start())
        self.range.currentIndexChanged.connect(lambda _: self.apply_filters())
        self.btn_preview.clicked.connect(self.show_preview)
        self.btn_save.clicked.connect(self.save_dialog)
        self.btn_print.clicked.connect(self.print_report)
        self.btn_open_pdf.clicked.connect(self._open_pdf)
        self.btn_text.clicked.connect(self._save_text)
        THEME.changed.connect(self._restyle)
        self.reload()

    # ------------------------------------------------------------------ list
    def apply_filters(self):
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
        total = self.db.analyses_counts(search, since)["all"]
        page = max(0, min(self.pager.page, -(-total // PAGE_SIZE) - 1)) if total else 0
        self.records = self.db.analyses_list(search, None, since, None, PAGE_SIZE, page * PAGE_SIZE)
        self.pager.set_state(page, total)
        self._fill_table()
        if total == 0:
            anything = self.db.stats()["analyses"] > 0
            self.empty.setText("No saved analyses match this search." if anything else
                               "No saved analyses yet. Save an analysis to create a report for it.")
        self.empty.setVisible(total == 0)
        self.table.setVisible(total > 0)
        ids = [r["id"] for r in self.records]
        if self.selected_id not in ids:
            self.selected_id = ids[0] if ids else None
        self._select_row_for(self.selected_id)
        self._show_selected()

    def _fill_table(self):
        t = self.table
        t.blockSignals(True)
        t.setRowCount(len(self.records))
        for i, r in enumerate(self.records):
            thumb = QTableWidgetItem()
            thumb.setIcon(QIcon(cached_thumb(self.db.image_path(r["image_file"]), 44)))
            cells = (thumb, QTableWidgetItem(r["pid"] + (f'   {r["name"]}' if r["name"] else "")),
                     QTableWidgetItem(fmt_when(r["created_at"])), QTableWidgetItem(f"PMX-{r['id']:05d}"))
            for col, it in enumerate(cells):
                it.setData(Qt.UserRole, r["id"])
                t.setItem(i, col, it)
        t.blockSignals(False)

    def _restyle(self):
        self._show_selected()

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
        self.status.setText("")
        self._show_selected()

    def focus_analysis(self, analysis_id: int):
        """Clear the filters and select this analysis (used by the 'Create report' buttons)."""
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
        self.pager.page = pos // PAGE_SIZE
        self.selected_id = analysis_id
        self.status.setText("")
        self.reload()

    # ------------------------------------------------------------------ report
    def _data(self):
        if self.selected_id is None:
            return None
        eng = self.get_engine()
        return report.build_report_data(self.db, self.selected_id, eng.thresholds if eng is not None else None,
                                        self.get_options())

    def _show_selected(self):
        data = self._data()
        has = data is not None
        for b in (self.btn_preview, self.btn_save, self.btn_print, self.btn_text):
            b.setEnabled(has)
        if not has:
            for lab in self.previews:
                lab.setPixmap(QPixmap())
            for e in self.ed.values():
                e.setEnabled(False)
            self.who.setText("Select an analysis from the list.")
            return
        a = data["a"]
        self._loading_text = True
        for key, e in self.ed.items():
            e.setEnabled(True)
            e.setPlainText(a["rep_" + key])
        self._loading_text = False
        self.text_state.setText("")
        self.who.setText(f"{data['report_id']}   |   {a['pid']}" + (f"   {a['name']}" if a["name"] else "")
                         + f"   |   {fmt_when(a['created_at'])}")
        self._render_thumbs(data)

    def _render_thumbs(self, data):
        for i, lab in enumerate(self.previews):
            img = report.render_image(data, PREVIEW_W * 3, i)
            lab.setPixmap(QPixmap.fromImage(img).scaled(lab.width(), lab.height(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    _loading_text = False

    def _limit(self, key):
        e, n = self.ed[key], TEXT_LIMITS[key]
        if len(e.toPlainText()) > n:
            e.blockSignals(True)
            e.setPlainText(e.toPlainText()[:n])
            e.moveCursor(e.textCursor().MoveOperation.End)
            e.blockSignals(False)
        if not self._loading_text and self.selected_id is not None:
            self.text_state.setText("Unsaved text")

    def _save_text(self):
        if self.selected_id is None:
            return
        self.db.update_report_text(self.selected_id, *(self.ed[k].toPlainText().strip() for k in ("findings", "impression", "advice", "review")))
        self.text_state.setText("Saved")
        data = self._data()
        if data is not None:
            self._render_thumbs(data)

    @staticmethod
    def _printer() -> QPrinter:
        pr = QPrinter(QPrinter.HighResolution)
        pr.setPageSize(QPageSize(QPageSize.A4))
        pr.setPageMargins(QMarginsF(0, 0, 0, 0))
        return pr

    def show_preview(self):
        data = self._data()
        if data is None:
            return
        try:
            dlg = ReportPreviewDialog(data, self)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Preview failed", f"The preview could not be created:\n{exc}")
            return
        dlg.savePdf.connect(self.save_dialog)
        dlg.printRequested.connect(self.print_report)
        dlg.exec()

    def print_report(self):
        data = self._data()
        if data is None:
            return
        try:
            pr = self._printer()
            if QPrintDialog(pr, self).exec() == QPrintDialog.Accepted:
                report.paint_to_printer(pr, data)
                self.status.setText("Sent to the printer.")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Printing failed", f"The report could not be printed:\n{exc}")

    def save_dialog(self):
        data = self._data()
        if data is None:
            return
        folder = self.db.path.parent / "reports"
        folder.mkdir(parents=True, exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(self, "Save report as PDF", str(folder / report.default_file_name(data)),
                                              "PDF files (*.pdf)")
        if path:
            self.save_pdf_to(path, data)

    def save_pdf_to(self, path, data=None) -> bool:
        data = data or self._data()
        path = str(path)
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        try:
            report.save_pdf(data, path)
        except OSError as exc:
            QMessageBox.warning(self, "Could not save", f"The PDF could not be written:\n{exc}")
            return False
        self.last_pdf = Path(path)
        self.status.setText(f"Saved {self.last_pdf.name}")
        self.btn_open_pdf.setVisible(True)
        return True

    def _open_pdf(self):
        if self.last_pdf and self.last_pdf.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.last_pdf)))
