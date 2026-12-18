"""Patients: searchable list, add / edit / delete, per-patient stats and recent analyses."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QScrollArea,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from ...core.constants import PAGE_SIZE, SEX_OPTIONS
from ...core.db import DuplicatePatient
from ..utils import cached_thumb, fmt_when
from ..widgets import (
    AgeEdit, Card, ClickableFrame, IconButton, Notice, Pager, badge, clear_layout, confirm, make_table,
)
from .new_analysis import DISCLAIMER, label_for

SORTS = [("Recent activity", "recent"), ("Name (A-Z)", "name"), ("Patient ID", "id")]


def _sex_combo() -> QComboBox:
    c = QComboBox()
    c.addItems(SEX_OPTIONS)
    return c


def _age_spin() -> AgeEdit:
    return AgeEdit()


class PatientDialog(QDialog):
    """Add a patient. `created_id` is set after a successful save."""

    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.db, self.created_id = db, None
        self.setWindowTitle("Add Patient")
        self.setModal(True)
        self.setMinimumWidth(440)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(8)
        h = QLabel("Add Patient")
        h.setObjectName("H2")
        lay.addWidget(h)

        lay.addWidget(label_for("Patient ID *", "H3"))
        self.pid = QLineEdit(db.next_pid())
        lay.addWidget(self.pid)
        lay.addWidget(label_for("Full name (optional)", "H3"))
        self.name = QLineEdit()
        self.name.setPlaceholderText("Leave blank to keep the record anonymous")
        lay.addWidget(self.name)
        row = QHBoxLayout()
        c1, c2 = QVBoxLayout(), QVBoxLayout()
        c1.addWidget(label_for("Age", "H3"))
        self.age = _age_spin()
        c1.addWidget(self.age)
        c2.addWidget(label_for("Sex", "H3"))
        self.sex = _sex_combo()
        c2.addWidget(self.sex)
        row.addLayout(c1, 1)
        row.addLayout(c2, 1)
        lay.addLayout(row)
        lay.addWidget(label_for("Phone (optional)", "H3"))
        self.phone = QLineEdit()
        lay.addWidget(self.phone)
        lay.addWidget(label_for("Clinical notes (optional)", "H3"))
        self.notes = QPlainTextEdit()
        self.notes.setFixedHeight(84)
        lay.addWidget(self.notes)
        self.notice = Notice()
        lay.addWidget(self.notice)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = IconButton("Cancel", "", "text")
        cancel.clicked.connect(self.reject)
        self.btn_add = IconButton("  Add Patient", "user_plus", "#FFFFFF", "#FFFFFF", 18)
        self.btn_add.setProperty("kind", "primary")
        self.btn_add.clicked.connect(self._submit)
        btns.addWidget(cancel)
        btns.addWidget(self.btn_add)
        lay.addSpacing(4)
        lay.addLayout(btns)

    def _submit(self):
        pid = self.pid.text().strip()
        if not pid:
            self.notice.show_message("Enter a Patient ID.", "error")
            return
        sex = self.sex.currentText()
        try:
            self.created_id = self.db.create_patient(
                pid, self.name.text().strip(), self.age.value() or None,
                "" if sex == SEX_OPTIONS[0] else sex, self.phone.text().strip(),
                self.notes.toPlainText().strip())
        except DuplicatePatient:
            self.notice.show_message(f"A patient with ID {pid} already exists.", "error")
            return
        self.accept()


class PatientsPage(QWidget):
    title = "Patients"
    subtitle = "Manage patient profiles and records"
    newAnalysisFor = Signal(int)
    openAnalysis = Signal(int)
    changed = Signal()

    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.db = db
        self.records: list = []
        self.selected_id = None
        self._loading = False

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(18)

        # ------------------------------------------------------------- left: list
        left = Card()
        left.body.setSpacing(10)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search by patient ID, name or phone...")
        self.search.setClearButtonEnabled(True)
        self.sort = QComboBox()
        self.sort.addItems([t for t, _ in SORTS])
        self.btn_add = IconButton("  Add Patient", "user_plus", "#FFFFFF", "#FFFFFF", 18)
        self.btn_add.setProperty("kind", "primary")
        bar.addWidget(self.search, 1)
        bar.addWidget(self.sort)
        bar.addWidget(self.btn_add)
        left.body.addLayout(bar)

        self.table = make_table(["Patient ID", "Name", "Age / Sex", "Analyses", "Last analysis"], stretch=(1,))
        for col, w in ((0, 100), (2, 96), (3, 80), (4, 180)):
            self.table.setColumnWidth(col, w)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setDefaultSectionSize(46)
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
        self.form_card = Card("Patient Details", "users")
        self.form_card.body.setSpacing(6)
        self.pid_label = QLineEdit()
        self.pid_label.setReadOnly(True)
        self.name = QLineEdit()
        self.age = _age_spin()
        self.sex = _sex_combo()
        self.phone = QLineEdit()
        self.notes = QPlainTextEdit()
        self.notes.setFixedHeight(76)
        for text, w in (("Patient ID", self.pid_label), ("Full name", self.name)):
            self.form_card.body.addWidget(label_for(text, "H3"))
            self.form_card.body.addWidget(w)
        row = QHBoxLayout()
        c1, c2 = QVBoxLayout(), QVBoxLayout()
        c1.addWidget(label_for("Age", "H3"))
        c1.addWidget(self.age)
        c2.addWidget(label_for("Sex", "H3"))
        c2.addWidget(self.sex)
        row.addLayout(c1, 1)
        row.addLayout(c2, 1)
        self.form_card.body.addLayout(row)
        for text, w in (("Phone", self.phone), ("Clinical notes", self.notes)):
            self.form_card.body.addWidget(label_for(text, "H3"))
            self.form_card.body.addWidget(w)
        srow = QHBoxLayout()
        self.save_state = label_for("", "Small")
        self.btn_save = IconButton("  Save changes", "save", "#FFFFFF", "#FFFFFF", 16)
        self.btn_save.setProperty("kind", "primary")
        srow.addWidget(self.save_state, 1)
        srow.addWidget(self.btn_save)
        self.form_card.body.addLayout(srow)

        self.stats_box = QHBoxLayout()
        self.stats_box.setSpacing(10)
        self.recent_card = Card("Recent Analyses", "history")
        self.recent_list = QVBoxLayout()
        self.recent_list.setSpacing(8)
        self.recent_card.body.addLayout(self.recent_list)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        il = QVBoxLayout(inner)
        il.setContentsMargins(0, 0, 10, 0)
        il.setSpacing(12)
        il.addWidget(self.form_card)
        il.addLayout(self.stats_box)
        il.addWidget(self.recent_card)
        il.addStretch(1)
        scroll.setWidget(inner)
        self.placeholder = Card()
        msg = label_for("Select a patient from the list, or add a new one.", "Muted")
        msg.setAlignment(Qt.AlignCenter)
        msg.setWordWrap(True)
        self.placeholder.body.addStretch(1)
        self.placeholder.body.addWidget(msg)
        self.placeholder.body.addStretch(1)
        self.detail_widget = scroll
        right.addWidget(scroll, 1)
        right.addWidget(self.placeholder, 1)

        btns = QHBoxLayout()
        self.btn_new = IconButton("  New analysis for this patient", "scan", "#FFFFFF", "#FFFFFF", 18)
        self.btn_new.setProperty("kind", "primary")
        self.btn_delete = IconButton("Delete", "", "text")
        self.btn_delete.setProperty("kind", "danger")
        btns.addWidget(self.btn_new, 1)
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
        self.sort.currentIndexChanged.connect(lambda _: self.apply_filters())
        self.btn_add.clicked.connect(self.add_patient)
        self.btn_save.clicked.connect(self._save)
        self.btn_new.clicked.connect(lambda: self.selected_id is not None and self.newAnalysisFor.emit(self.selected_id))
        self.btn_delete.clicked.connect(self._delete)
        for w in (self.name, self.phone):
            w.textChanged.connect(self._mark_dirty)
        self.notes.textChanged.connect(self._mark_dirty)
        self.age.valueChanged.connect(self._mark_dirty)
        self.sex.currentIndexChanged.connect(self._mark_dirty)
        self.reload()

    # ------------------------------------------------------------------ list state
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
        order = SORTS[self.sort.currentIndex()][1]
        total = self.db.patients_count(search)
        page = max(0, min(self.pager.page, -(-total // PAGE_SIZE) - 1)) if total else 0
        self.records = self.db.patients_list(search, order, PAGE_SIZE, page * PAGE_SIZE)
        self.pager.set_state(page, total)

        t = self.table
        t.blockSignals(True)
        t.setRowCount(len(self.records))
        for i, r in enumerate(self.records):
            age_sex = " / ".join(x for x in (str(r["age"]) if r["age"] else "", r["sex"]) if x) or "-"
            cells = (r["pid"], r["name"] or "-", age_sex, str(r["n"]),
                     fmt_when(r["last_at"]) if r["last_at"] else "No analyses")
            for col, text in enumerate(cells):
                it = QTableWidgetItem(text)
                it.setData(Qt.UserRole, r["id"])
                t.setItem(i, col, it)
        t.blockSignals(False)
        if total == 0:
            self.empty.setText("No patients match this search." if self.db.patients_count() else
                               "No patients yet. Add one here, or save a new analysis to create a record.")
        self.empty.setVisible(total == 0)
        t.setVisible(total > 0)

        ids = [r["id"] for r in self.records]
        if self.selected_id not in ids:
            self.selected_id = ids[0] if ids else None
        self._select_row_for(self.selected_id)
        self._show_detail()

    def _select_row_for(self, patient_id):
        self.table.blockSignals(True)
        self.table.clearSelection()
        for i, r in enumerate(self.records):
            if r["id"] == patient_id:
                self.table.selectRow(i)
        self.table.blockSignals(False)

    def _on_select(self):
        rows = self.table.selectionModel().selectedRows()
        self.selected_id = self.records[rows[0].row()]["id"] if rows else None
        self._show_detail()

    # --------------------------------------------------------------------- details
    def _current(self):
        return next((r for r in self.records if r["id"] == self.selected_id), None)

    def _show_detail(self):
        rec = self._current()
        has = rec is not None
        self.detail_widget.setVisible(has)
        self.placeholder.setVisible(not has)
        for b in (self.btn_new, self.btn_delete):
            b.setEnabled(has)
        clear_layout(self.stats_box)
        clear_layout(self.recent_list)
        if not has:
            return
        p = self.db.get_patient(rec["id"])
        self._loading = True
        self.pid_label.setText(p["pid"])
        self.name.setText(p["name"])
        self.age.setValue(p["age"] or 0)
        i = self.sex.findText(p["sex"] or SEX_OPTIONS[0])
        self.sex.setCurrentIndex(max(i, 0))
        self.phone.setText(p["phone"])
        self.notes.setPlainText(p["notes"])
        self._loading = False
        self.save_state.setText("")
        self.btn_save.setEnabled(False)

        for title, value in (("Analyses", str(rec["n"])), ("With flagged findings", str(rec["n_flagged"])),
                             ("Last analysis", fmt_when(rec["last_at"]) if rec["last_at"] else "-")):
            f = QFrame()
            f.setObjectName("MiniStat")
            fl = QVBoxLayout(f)
            fl.setContentsMargins(12, 10, 12, 10)
            fl.setSpacing(2)
            v = QLabel(value)
            v.setObjectName("H2")
            v.setWordWrap(True)
            fl.addWidget(label_for(title, "Small"))
            fl.addWidget(v)
            self.stats_box.addWidget(f, 1)

        rows = self.db.analyses_list(patient_id=rec["id"], limit=5)
        if not rows:
            lab = label_for("No analyses saved for this patient yet.", "Muted")
            lab.setWordWrap(True)
            self.recent_list.addWidget(lab)
        for r in rows:
            f = ClickableFrame()
            f.setObjectName("ActivityRow")
            lay = QHBoxLayout(f)
            lay.setContentsMargins(8, 6, 10, 6)
            lay.setSpacing(10)
            th = QLabel()
            th.setPixmap(cached_thumb(self.db.image_path(r["image_file"]), 40))
            th.setFixedSize(40, 40)
            col = QVBoxLayout()
            col.setSpacing(0)
            col.addWidget(label_for(fmt_when(r["created_at"]), "H3"))
            col.addWidget(label_for(", ".join(r["flagged"]) if r["flagged"] else "No finding flagged", "Small"))
            n = len(r["flagged"])
            lay.addWidget(th)
            lay.addLayout(col, 1)
            lay.addWidget(badge(f"{n} flagged" if n else "None flagged", "pos" if n else "ok"))
            f.clicked.connect(lambda aid=r["id"]: self.openAnalysis.emit(aid))
            self.recent_list.addWidget(f)

    def _mark_dirty(self, *_):
        if self._loading or self._current() is None:
            return
        self.btn_save.setEnabled(True)
        self.save_state.setText("Unsaved changes")

    # --------------------------------------------------------------------- actions
    def add_patient(self) -> int | None:
        dlg = PatientDialog(self.db, self)
        if dlg.exec() != QDialog.Accepted:
            return None
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.selected_id = dlg.created_id
        pos = next((i for i, r in enumerate(self.db.patients_list(order=SORTS[self.sort.currentIndex()][1],
                                                                  limit=-1, offset=0))
                    if r["id"] == dlg.created_id), 0)
        self.pager.page = pos // PAGE_SIZE
        self.reload()
        self.changed.emit()
        return dlg.created_id

    def _save(self):
        rec = self._current()
        if rec is None:
            return
        sex = self.sex.currentText()
        self.db.update_patient(rec["id"], self.name.text().strip(), self.age.value() or None,
                               "" if sex == SEX_OPTIONS[0] else sex, self.phone.text().strip(),
                               self.notes.toPlainText().strip())
        self.reload()
        self.save_state.setText("Saved")
        self.changed.emit()

    def _delete(self):
        rec = self._current()
        if rec is None:
            return
        who = rec["pid"] + (f' ({rec["name"]})' if rec["name"] else "")
        n = rec["n"]
        extra = (f"\n\nThis also deletes their {n} saved analys{'is' if n == 1 else 'es'} and images."
                 if n else "")
        if not confirm(self, "Delete patient", f"Permanently delete {who}?{extra}\n\nThis cannot be undone."):
            return
        self.db.delete_patient(rec["id"])
        self.selected_id = None
        self.reload()
        self.changed.emit()
