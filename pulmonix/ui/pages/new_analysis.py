from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageOps
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QSizePolicy, QScrollArea, QSlider, QStackedWidget, QVBoxLayout, QWidget,
)

from ...core.colormap import blend
from ...core.constants import DEFAULT_THRESHOLDS, FINDINGS, SEX_OPTIONS
from ...core.dicom import DicomError, is_dicom, load_dicom, source_label
from ...core.engine import LOW_RELIABILITY, Analysis, GateResult
from ..theme import THEME
from ..utils import display_copy, fmt_when, human_size, np_to_qimage
from ..widgets import (
    AgeEdit,
    Card, DropZone, IconButton, IconLabel, ImageViewer, Notice, ScoreBar, StepBar, badge, clear_layout, repolish, set_badge,
)
from ..workers import run_async

STEPS = ["Patient Details", "Upload & Preview", "Analyse", "View Results", "Save"]
DISCLAIMER = ("Research prototype - not a medical device. Scores are model outputs, not diagnoses or probabilities "
              "of disease, and must be reviewed by a qualified clinician.")


def label_for(text: str, obj: str = "Muted") -> QLabel:
    lab = QLabel(text)
    lab.setObjectName(obj)
    return lab


def load_image(path: str) -> Image.Image:
    img = Image.open(path)
    img = ImageOps.exif_transpose(img)
    img.load()
    return img.convert("RGB")


class IntakeView(QWidget):
    stepChanged = Signal(int)
    analysisReady = Signal(object, object, dict, str, str)

    def __init__(self, db, get_engine, parent=None):
        super().__init__(parent)
        self.db, self.get_engine = db, get_engine
        self.pil, self.path = None, None
        self.dicom = None          # DicomImage when the loaded file is DICOM
        self._prefilled = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(14)
        cols = QHBoxLayout()
        cols.setSpacing(18)

        # ---- patient card
                # ---- patient card
        pc = Card("Patient Information", "users")
        pc.setSizePolicy(
            QSizePolicy.Expanding,
            QSizePolicy.Preferred
        )
        pc.body.setSpacing(10)
        pc.body.addWidget(label_for("Patient ID *", "H3"))
        row = QHBoxLayout()
        self.pid = QLineEdit()
        self.pid.setPlaceholderText("e.g. PTR-0001")
        self.btn_regen = IconButton("", "rotate", "text", size=16)
        self.btn_regen.setProperty("kind", "ghost")
        self.btn_regen.setToolTip("Generate the next patient ID")
        self.btn_regen.clicked.connect(self._new_pid)
        row.addWidget(self.pid, 1)
        row.addWidget(self.btn_regen)
        pc.body.addLayout(row)
        self.auto = QCheckBox("Auto-generate Patient ID")
        self.auto.setChecked(True)
        self.auto.toggled.connect(self._auto_toggled)
        pc.body.addWidget(self.auto)
        pc.body.addWidget(label_for("Full name (optional)", "H3"))
        self.name = QLineEdit()
        self.name.setPlaceholderText("Leave blank to keep the record anonymous")
        pc.body.addWidget(self.name)
                # ---- Age and Sex
        r2 = QHBoxLayout()
        r2.setSpacing(12)

        c1, c2 = QVBoxLayout(), QVBoxLayout()
        c1.setSpacing(6)
        c2.setSpacing(6)

        c1.addWidget(label_for("Age", "H3"))

        self.age = AgeEdit()
        self.age.setMinimumHeight(38)
        self.age.setSizePolicy(
            QSizePolicy.Expanding,
            QSizePolicy.Fixed
        )
        c1.addWidget(self.age)

        c2.addWidget(label_for("Sex", "H3"))

        self.sex = QComboBox()
        self.sex.addItems(SEX_OPTIONS)
        self.sex.setMinimumHeight(38)
        self.sex.setSizePolicy(
            QSizePolicy.Expanding,
            QSizePolicy.Fixed
        )
        c2.addWidget(self.sex)

        r2.addLayout(c1, 1)
        r2.addLayout(c2, 1)
        pc.body.addLayout(r2)
                # ---- Phone and Appointment ID
        r3 = QHBoxLayout()
        r3.setSpacing(12)

        d1, d2 = QVBoxLayout(), QVBoxLayout()
        d1.setSpacing(6)
        d2.setSpacing(6)

        d1.addWidget(label_for("Phone (optional)", "H3"))

        self.phone = QLineEdit()
        self.phone.setPlaceholderText("Phone number")
        self.phone.setMinimumHeight(38)
        self.phone.setSizePolicy(
            QSizePolicy.Expanding,
            QSizePolicy.Fixed
        )
        d1.addWidget(self.phone)

        d2.addWidget(label_for("Appointment ID", "H3"))

        self.appt = QLineEdit()
        self.appt.setPlaceholderText("Optional")
        self.appt.setMinimumHeight(38)
        self.appt.setSizePolicy(
            QSizePolicy.Expanding,
            QSizePolicy.Fixed
        )
        d2.addWidget(self.appt)

        r3.addLayout(d1, 1)
        r3.addLayout(d2, 1)
        pc.body.addLayout(r3)
        pc.body.addWidget(label_for("Referring physician (optional)", "H3"))
        self.ref = QLineEdit()
        self.ref.setPlaceholderText("e.g. Dr. A. Mehta, MD")
        pc.body.addWidget(self.ref)
        pc.body.addWidget(label_for("Clinical notes (optional)", "H3"))
        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText("History, symptoms...")
        self.notes.setFixedHeight(64)
        pc.body.addWidget(self.notes)
        pc.body.addStretch(1)

        priv = label_for(
            "Records are stored only on this computer. "
            "Use de-identified data for demonstrations.",
            "Small"
        )
        priv.setWordWrap(True)
        pc.body.addWidget(priv)

        # ---- Responsive patient information panel
        patient_scroll = QScrollArea()
        patient_scroll.setWidgetResizable(True)
        patient_scroll.setFrameShape(QFrame.NoFrame)

        patient_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarAlwaysOff
        )
        patient_scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarAsNeeded
        )

        patient_scroll.setMinimumWidth(380)
        patient_scroll.setMaximumWidth(440)

        patient_scroll.setSizePolicy(
            QSizePolicy.Preferred,
            QSizePolicy.Expanding
        )

        patient_scroll.setWidget(pc)
        cols.addWidget(patient_scroll, 1)

        # ---- upload / preview card
        uc = Card("Upload Chest X-Ray", "upload")
        self.stack = QStackedWidget()
        self.drop = DropZone()
        self.drop.fileChosen.connect(self.load)
        self.drop.browseRequested.connect(self.browse)
        self.stack.addWidget(self.drop)
        prev = QWidget()
        pl = QVBoxLayout(prev)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(10)
        tools = QHBoxLayout()
        tools.setSpacing(4)
        self.viewer = ImageViewer()
        for name, tip, fn in [("zoom_in", "Zoom in", lambda: self.viewer.zoom(1.25)),
                              ("zoom_out", "Zoom out", lambda: self.viewer.zoom(0.8)),
                              ("fit", "Fit to window", self.viewer.fit),
                              ("rotate", "Rotate 90 degrees", self.viewer.rotate_cw)]:
            b = IconButton("", name, "text", size=18)
            b.setProperty("kind", "ghost")
            b.setToolTip(tip)
            b.clicked.connect(fn)
            tools.addWidget(b)
        tools.addSpacing(10)
        self.info = label_for("", "Muted")
        self.info.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)   # long names get cut, never push buttons
        tools.addWidget(self.info, 1)
        self.btn_dicom = IconButton("From DICOM", "user_plus", "text", size=16)
        self.btn_dicom.setToolTip("Fill the patient form from the patient fields stored in the DICOM file")
        self.btn_dicom.clicked.connect(self._use_dicom_details)
        self.btn_dicom.hide()
        tools.addWidget(self.btn_dicom)
        self.btn_replace = IconButton("Replace image", "image", "text", size=16)
        self.btn_replace.clicked.connect(self.browse)
        tools.addWidget(self.btn_replace)
        pl.addLayout(tools)
        vf = QFrame()
        vf.setObjectName("Viewer")
        vl = QVBoxLayout(vf)
        vl.setContentsMargins(2, 2, 2, 2)
        vl.addWidget(self.viewer)
        pl.addWidget(vf, 1)
        self.stack.addWidget(prev)
        uc.body.addWidget(self.stack, 1)
        cols.addWidget(uc, 2)
        root.addLayout(cols, 1)

        # ---- bottom bar
        self.notice = Notice()
        root.addWidget(self.notice)
        bar = QHBoxLayout()
        self.status = label_for("", "Muted")
        bar.addWidget(self.status, 1)
        self.btn_clear = IconButton("Clear", "", "text")
        self.btn_clear.clicked.connect(self.reset)
        self.btn_analyze = IconButton("  Analyse X-Ray", "pulse", "#FFFFFF", "#FFFFFF", 18)
        self.btn_analyze.setProperty("kind", "primary")
        self.btn_analyze.setMinimumWidth(190)
        self.btn_analyze.clicked.connect(self._analyze)
        bar.addWidget(self.btn_clear)
        bar.addWidget(self.btn_analyze)
        root.addLayout(bar)

        self.pid.textChanged.connect(lambda _: self.refresh_state())
        self.reset()

    # ----------------------------------------------------------------- patient
    def _new_pid(self):
        self.pid.setText(self.db.next_pid())

    def _auto_toggled(self, on: bool):
        self.pid.setReadOnly(on)
        self.btn_regen.setEnabled(on)
        if on:
            self._new_pid()

    # ------------------------------------------------------------------- image
    def browse(self):
        p, _ = QFileDialog.getOpenFileName(self, "Select chest X-ray", "",
                                           "Chest X-ray (*.jpg *.jpeg *.png *.bmp *.dcm *.dicom);;All files (*)")
        if p:
            self.load(p)

    def load(self, path: str):
        self.notice.hide()
        dicom = None
        try:
            if is_dicom(path):
                dicom = load_dicom(path)
                pil = dicom.pil
            else:
                pil = load_image(path)
        except DicomError as exc:
            self.notice.show_message(str(exc), "error")
            return
        except Exception as exc:  # noqa: BLE001
            self.notice.show_message(f"Could not open this file as an image ({exc}).", "error")
            return
        self.pil, self.path, self.dicom = pil, path, dicom
        disp = display_copy(self.pil)
        self.viewer.set_image(np_to_qimage(np.asarray(disp)))
        self.stack.setCurrentIndex(1)
        w, h = self.pil.size
        text = (f"{Path(path).name}   |   {w} x {h} px   |   {source_label(dicom.meta)}" if dicom
                else f"{Path(path).name}   |   {w} x {h} px   |   {human_size(path)}")
        self.info.setText(text)
        self.info.setToolTip(f"{path}\n{human_size(path)}")
        if dicom:
            if dicom.warnings:
                self.notice.show_message(dicom.warnings + dicom.infos, "warn")
            elif dicom.infos:
                self.notice.show_message(dicom.infos, "info")
        m = dicom.meta if dicom else {}
        self.btn_dicom.setVisible(bool(dicom) and not self._prefilled and any(
            m.get(k) for k in ("patient_id", "patient_name", "age", "sex")))
        self.refresh_state()

    def _use_dicom_details(self):
        """Copy the patient fields stored in the DICOM file into the form (the person confirms by pressing Analyse)."""
        m = self.dicom.meta if self.dicom else {}
        if m.get("patient_id"):
            self.auto.setChecked(False)          # lets the ID be edited
            self.pid.setText(m["patient_id"])
        self.name.setText(m.get("patient_name") or "")
        self.age.setValue(m.get("age") or 0)
        self.sex.setCurrentIndex(max(self.sex.findText(m.get("sex") or SEX_OPTIONS[0]), 0))
        self.btn_dicom.hide()
        self.refresh_state()

    # ------------------------------------------------------------------- state
    def refresh_state(self):
        engine = self.get_engine()
        has_img = self.pil is not None
        has_pid = bool(self.pid.text().strip())
        self.btn_analyze.setEnabled(has_img and has_pid and engine is not None)
        self.btn_clear.setEnabled(has_img)
        if engine is None:
            self.status.setText("Loading the AI model...")
        elif not has_pid:
            self.status.setText("Enter a Patient ID to continue.")
        elif not has_img:
            self.status.setText("Add a chest X-ray to continue.")
        else:
            self.status.setText("Ready to analyse.")
        self.stepChanged.emit(1 if has_img and has_pid else 0)

    def prefill(self, p: dict):
        """Start an analysis for an existing patient: details filled in, ID locked to that patient."""
        self._prefilled = True
        self.auto.blockSignals(True)
        self.auto.setChecked(False)
        self.auto.blockSignals(False)
        self.auto.setEnabled(False)
        self.btn_regen.setEnabled(False)
        self.pid.setReadOnly(True)
        self.pid.setText(p["pid"])
        self.name.setText(p.get("name") or "")
        self.age.setValue(p.get("age") or 0)
        self.sex.setCurrentIndex(max(self.sex.findText(p.get("sex") or SEX_OPTIONS[0]), 0))
        self.notes.setPlainText(p.get("notes") or "")
        self.phone.setText(p.get("phone") or "")
        self.refresh_state()

    def reset(self):
        if self._prefilled:  # leave "analysis for an existing patient" mode
            self._prefilled = False
            self.auto.setEnabled(True)
            self.auto.blockSignals(True)
            self.auto.setChecked(True)
            self.auto.blockSignals(False)
            self.pid.clear()
        self.pil, self.path, self.dicom = None, None, None
        self.btn_dicom.hide()
        self.viewer.clear()
        self.stack.setCurrentIndex(0)
        self.notice.hide()
        self.name.clear()
        self.notes.clear()
        self.phone.clear()
        self.appt.clear()
        self.ref.clear()
        self.age.setValue(0)
        self.sex.setCurrentIndex(0)
        self.btn_analyze.setText("  Analyse X-Ray")
        if self.auto.isChecked():
            self._new_pid()
        self.pid.setReadOnly(self.auto.isChecked())
        self.btn_regen.setEnabled(self.auto.isChecked())
        self.refresh_state()

    # ----------------------------------------------------------------- analyse
    def _analyze(self):
        engine = self.get_engine()
        if engine is None or self.pil is None:
            return
        self.notice.hide()
        self.btn_analyze.setEnabled(False)
        self.btn_analyze.setText("  Analysing...")
        self.stepChanged.emit(2)
        pil = self.pil
        run_async(self, lambda: engine.analyze(pil), self._done, self._failed)

    def _done(self, analysis):
        self.btn_analyze.setText("  Analyse X-Ray")
        if analysis.gate.blocked:
            self.notice.show_message(analysis.gate.notes, "error")
            self.refresh_state()
            self.status.setText("Image not accepted. Choose a different file.")
            return
        sex = self.sex.currentText()
        patient = {"pid": self.pid.text().strip(), "name": self.name.text().strip(),
                   "age": self.age.value() or None, "sex": "" if sex == "Not specified" else sex,
                   "notes": self.notes.toPlainText().strip(), "phone": self.phone.text().strip(),
                   "ref_physician": self.ref.text().strip(), "appointment_id": self.appt.text().strip()}
        self.analysisReady.emit(analysis, self.pil, patient, self.path, source_label(self.dicom.meta) if self.dicom else "")

    def _failed(self, msg: str):
        self.btn_analyze.setText("  Analyse X-Ray")
        self.notice.show_message(f"Analysis failed: {msg}", "error")
        self.refresh_state()


class FindingRow(QFrame):
    clicked = Signal(str)

    def __init__(self, label: str, parent=None):
        super().__init__(parent)
        self.label = label
        self.setObjectName("FindingRow")
        self.setCursor(Qt.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(10)
        col = QVBoxLayout()
        col.setSpacing(0)
        nm = QLabel(label)
        nm.setObjectName("H3")
        col.addWidget(nm)
        if label in LOW_RELIABILITY:
            note = QLabel("lower reliability")
            note.setObjectName("Small")
            col.addWidget(note)
            self.setToolTip(LOW_RELIABILITY[label])
        holder = QWidget()
        holder.setLayout(col)
        holder.setFixedWidth(136)
        self.bar = ScoreBar()
        self.score = QLabel("0.000")
        self.score.setFixedWidth(46)
        self.score.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.badge = badge("", "neg")
        self.badge.setFixedWidth(100)
        lay.addWidget(holder)
        lay.addWidget(self.bar, 1)
        lay.addWidget(self.score)
        lay.addWidget(self.badge)

    def set_data(self, score: float, thr: float, flagged: bool):
        self.bar.set_data(score, thr, flagged)
        self.score.setText(f"{score:.3f}")
        set_badge(self.badge, "Flagged" if flagged else "Not flagged", "pos" if flagged else "neg")

    def set_selected(self, sel: bool):
        self.setProperty("selected", sel)
        repolish(self)

    def mousePressEvent(self, e):
        self.clicked.emit(self.label)


class ResultsView(QWidget):
    newRequested = Signal()
    saved = Signal(int)
    reportRequested = Signal(int)

    def __init__(self, db, get_engine, parent=None):
        super().__init__(parent)
        self.db, self.get_engine = db, get_engine
        self.analysis = self.pil = self.disp = self.patient = self.path = None
        self.cams, self.selected, self._req, self.saved_id = {}, None, 0, None
        self.rows = {}
        self._pending = None  # finding whose heatmap is waiting for the model to finish loading

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(18)

        # ---------------- left: viewers
        left = QVBoxLayout()
        left.setSpacing(10)
        self.summary = label_for("", "H3")
        self.view_chip = badge("", "ok")
        top = QHBoxLayout()
        top.addWidget(self.summary, 1)
        top.addWidget(self.view_chip)
        left.addLayout(top)

        tb = QHBoxLayout()
        tb.setSpacing(4)
        self.v_orig, self.v_cam = ImageViewer(), ImageViewer()
        both = lambda fn: (lambda: [fn(v) for v in (self.v_orig, self.v_cam)])
        for name, tip, fn in [("zoom_in", "Zoom in", both(lambda v: v.zoom(1.25))),
                              ("zoom_out", "Zoom out", both(lambda v: v.zoom(0.8))),
                              ("fit", "Fit to window", both(lambda v: v.fit())),
                              ("rotate", "Rotate 90 degrees", both(lambda v: v.rotate_cw()))]:
            b = IconButton("", name, "text", size=18)
            b.setProperty("kind", "ghost")
            b.setToolTip(tip)
            b.clicked.connect(fn)
            tb.addWidget(b)
        tb.addStretch(1)
        self.seg = QButtonGroup(self)
        self.b_side = IconButton("Side by Side", "")
        self.b_over = IconButton("Overlay", "")
        for b in (self.b_side, self.b_over):
            b.setCheckable(True)
            b.setProperty("kind", "segment")
            self.seg.addButton(b)
            tb.addWidget(b)
        self.b_side.setChecked(True)
        self.b_side.clicked.connect(lambda: self._set_mode("side"))
        self.b_over.clicked.connect(lambda: self._set_mode("overlay"))
        left.addLayout(tb)

        views = QHBoxLayout()
        views.setSpacing(12)
        self.col_orig = self._viewer_column("Original X-Ray", self.v_orig)
        self.tag_cam = label_for("Grad-CAM", "H3")
        self.col_cam = self._viewer_column(None, self.v_cam, self.tag_cam)
        views.addWidget(self.col_orig, 1)
        views.addWidget(self.col_cam, 1)
        left.addLayout(views, 1)
        bottom = QHBoxLayout()
        bottom.setSpacing(10)
        bottom.addWidget(label_for("Heatmap opacity", "Muted"))
        self.opacity = QSlider(Qt.Horizontal)
        self.opacity.setRange(0, 100)
        self.opacity.setValue(55)
        self.opacity.setFixedWidth(220)
        self.opacity_read = QLabel("55%")
        self.opacity_read.setFixedWidth(40)
        self.opacity.valueChanged.connect(lambda v: (self.opacity_read.setText(f"{v}%"), self._render()))
        bottom.addWidget(self.opacity)
        bottom.addWidget(self.opacity_read)
        bottom.addSpacing(12)
        self.cam_status = label_for("", "Small")
        bottom.addWidget(self.cam_status, 1)
        left.addLayout(bottom)
        root.addLayout(left, 1)

        # ---------------- right: findings & controls
        right = QVBoxLayout()
        right.setSpacing(10)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        il = QVBoxLayout(inner)
        il.setContentsMargins(0, 0, 12, 0)
        il.setSpacing(12)
        self.gate_notice = Notice()
        il.addWidget(self.gate_notice)

        fc = Card("Findings (6 target conditions)", "pulse")
        self.rows_box = QVBoxLayout()
        self.rows_box.setSpacing(2)
        fc.body.addLayout(self.rows_box)
        leg = label_for("Bar marker = decision threshold. Click a row to show its Grad-CAM heatmap.", "Small")
        leg.setWordWrap(True)
        fc.body.addWidget(leg)
        il.addWidget(fc)

        tc = Card("Image Tools", "settings")
        self.bright = self._slider(tc, "Brightness", -100, 100, 0, "")
        self.contrast = self._slider(tc, "Contrast", 50, 200, 100, "%")
        rb = IconButton("Reset image tools", "rotate", "text", size=16)
        rb.setProperty("kind", "ghost")
        rb.clicked.connect(self._reset_tools)
        tc.body.addWidget(rb, 0, Qt.AlignLeft)
        il.addWidget(tc)

        ic = Card("Interpretation", "info")
        self.interp = label_for("", "Muted")
        self.interp.setWordWrap(True)
        self.interp.setTextFormat(Qt.PlainText)
        ic.body.addWidget(self.interp)
        il.addWidget(ic)
        il.addStretch(1)
        scroll.setWidget(inner)
        right.addWidget(scroll, 1)

        btns = QHBoxLayout()
        self.btn_new = IconButton("New analysis", "plus", "text")
        self.btn_new.clicked.connect(self.newRequested)
        self.btn_save = IconButton("  Save to History", "save", "#FFFFFF", "#FFFFFF")
        self.btn_save.setProperty("kind", "primary")
        self.btn_save.clicked.connect(self._save)
        self.btn_report = IconButton("  Report", "report", "text", size=16)
        self.btn_report.setToolTip("Create a PDF report (available after the analysis is saved)")
        self.btn_report.clicked.connect(lambda: self.saved_id is not None and self.reportRequested.emit(self.saved_id))
        btns.addWidget(self.btn_new)
        btns.addWidget(self.btn_save, 1)
        btns.addWidget(self.btn_report)
        right.addLayout(btns)
        disc = label_for(DISCLAIMER, "Small")
        disc.setWordWrap(True)
        right.addWidget(disc)
        wrap = QWidget()
        wrap.setLayout(right)
        wrap.setFixedWidth(470)
        root.addWidget(wrap)

    # ------------------------------------------------------------------ build
    def _viewer_column(self, title, viewer, tag=None):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(tag if tag is not None else label_for(title, "H3"))
        f = QFrame()
        f.setObjectName("Viewer")
        fl = QVBoxLayout(f)
        fl.setContentsMargins(2, 2, 2, 2)
        fl.addWidget(viewer)
        lay.addWidget(f, 1)
        return w

    def _slider(self, card, title, lo, hi, val, unit):
        row = QHBoxLayout()
        name = label_for(title, "Muted")
        name.setFixedWidth(120)
        s = QSlider(Qt.Horizontal)
        s.setRange(lo, hi)
        s.setValue(val)
        s.setProperty("default", val)
        read = QLabel(f"{val}{unit}")
        read.setFixedWidth(46)
        read.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        s.valueChanged.connect(lambda v: (read.setText(f"{v}{unit}"), self._render()))
        row.addWidget(name)
        row.addWidget(s, 1)
        row.addWidget(read)
        card.body.addLayout(row)
        return s

    def _reset_tools(self):
        for s in (self.bright, self.contrast):
            s.setValue(s.property("default"))

    def _set_mode(self, mode: str):
        self.col_orig.setVisible(mode == "side")
        for v in (self.v_orig, self.v_cam):
            v.fit()

    # ------------------------------------------------------------------ result
    def show_result(self, analysis, pil, patient: dict, path: str, saved_id=None, heatmap_label: str = "", source: str = ""):
        """saved_id set = a saved analysis reopened read-only (the Save button is locked)."""
        self.analysis, self.pil, self.patient, self.path = analysis, pil, patient, path
        self.disp = display_copy(pil)
        self.cams, self.saved_id, self._pending, self.source = {}, saved_id, None, source
        self.cam_status.setText("")
        self.btn_report.setEnabled(saved_id is not None)
        if saved_id is not None:
            self.btn_save.setEnabled(False)
            self.btn_save.setText(f"  Saved  (analysis #{saved_id})")
        else:
            self.btn_save.setEnabled(True)
            self.btn_save.setText("  Save to History")

        bits = [patient["pid"]]
        if patient["name"]:
            bits.append(patient["name"])
        extra = ", ".join(x for x in [f'{patient["age"]} yrs' if patient["age"] else "", patient["sex"]] if x)
        if extra:
            bits.append(extra)
        self.summary.setText("   |   ".join(bits))
        lat = analysis.gate.is_lateral
        set_badge(self.view_chip, "Lateral view" if lat else "Frontal view", "warn" if lat else "ok")
        self.gate_notice.show_message(analysis.gate.notes, "warn")

        clear_layout(self.rows_box)
        self.rows = {}
        for lab in analysis.labels:
            r = FindingRow(lab)
            r.set_data(analysis.scores[lab], analysis.thresholds[lab], analysis.flags[lab])
            r.clicked.connect(self._select)
            self.rows[lab] = r
            self.rows_box.addWidget(r)

        ratio = {l: analysis.scores[l] / analysis.thresholds[l] for l in analysis.labels}
        pool = analysis.flagged() or analysis.labels
        self.selected = None
        self._reset_tools()
        self.col_orig.setVisible(self.b_side.isChecked())
        self._select(heatmap_label if heatmap_label in analysis.labels else max(pool, key=lambda l: ratio[l]))

    def engine_ready(self):
        """The model finished loading: compute the heatmap that was waiting for it."""
        if self._pending and self.analysis is not None:
            self._select(self._pending)

    def _select(self, label: str):
        self.selected = label
        for lab, row in self.rows.items():
            row.set_selected(lab == label)
        self._update_text()
        if label in self.cams:
            self.cam_status.setText("")
            self._render()
            return
        self._render()
        engine = self.get_engine()
        if engine is None:
            self._pending = label
            self.cam_status.setText("The AI model is still loading. The heatmap will appear when it is ready.")
            return
        self._pending = None
        self._req += 1
        req, pil = self._req, self.pil
        self.cam_status.setText(f"Computing Grad-CAM for {label}...")
        run_async(self, lambda: engine.gradcam(pil, label),
                  lambda cam: self._cam_ready(label, cam, req),
                  lambda msg: self.cam_status.setText(f"Grad-CAM failed: {msg}"))

    def _cam_ready(self, label, cam, req):
        self.cams[label] = cam
        if req == self._req and label == self.selected:
            self.cam_status.setText("")
            self._render()

    def _base(self) -> np.ndarray:
        a = np.asarray(self.disp).astype(np.float32)
        a = (a - 128.0) * (self.contrast.value() / 100.0) + 128.0 + self.bright.value()
        return np.clip(a, 0, 255).astype(np.uint8)

    def _render(self):
        if self.disp is None:
            return
        base = self._base()
        self.v_orig.set_image(np_to_qimage(base), keep_view=True)
        cam = self.cams.get(self.selected)
        img = blend(base, cam, self.opacity.value() / 100.0) if cam is not None else base
        self.v_cam.set_image(np_to_qimage(img), keep_view=True)
        self.tag_cam.setText(f"Grad-CAM  -  {self.selected}" if cam is not None else "Grad-CAM")

    def _update_text(self):
        a = self.analysis
        fl = a.flagged()
        s = ("Model scores exceeded the decision threshold for: " + ", ".join(fl) + "."
             if fl else "No finding exceeded its decision threshold among the six target conditions.")
        s += (f"\n\nThe heatmap shows image regions that influenced the model's score for {self.selected}. "
              "It is an attribution aid, not a lesion location, and does not confirm a finding.")
        for lab in fl:
            if lab in LOW_RELIABILITY:
                s += f"\n\n{lab}: {LOW_RELIABILITY[lab]}"
        self.interp.setText(s)

    # -------------------------------------------------------------------- save
    def _save(self):
        if self.saved_id is not None or self.analysis is None:
            return
        p = self.patient
        try:
            pid = self.db.upsert_patient(p["pid"], p["name"], p["age"], p["sex"], p["notes"], p.get("phone", ""))
            cam = self.cams.get(self.selected)
            heat = blend(np.asarray(self.disp), cam, self.opacity.value() / 100.0) if cam is not None else None
            self.saved_id = self.db.save_analysis(
                pid, self.path, self.analysis, self.selected if cam is not None else "", heatmap_rgb=heat,
                pil_image=self.pil if is_dicom(self.path) else None, source=self.source,
                ref_physician=p.get("ref_physician", ""), appointment_id=p.get("appointment_id", ""))
        except Exception as exc:  # noqa: BLE001
            self.cam_status.setText(f"Could not save: {exc}")
            return
        self.btn_save.setEnabled(False)
        self.btn_report.setEnabled(True)
        self.btn_save.setText(f"  Saved  (analysis #{self.saved_id})")
        self.saved.emit(self.saved_id)


class NewAnalysisPage(QWidget):
    title = "New Analysis"
    subtitle = "Upload a chest X-ray and analyse it with the AI model"
    saved = Signal()
    reportRequested = Signal(int)

    def __init__(self, db, get_engine, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.db, self.get_engine = db, get_engine
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)
        self.steps = StepBar(STEPS)
        root.addWidget(self.steps)
        self.stack = QStackedWidget()
        self.intake = IntakeView(db, get_engine)
        self.results = ResultsView(db, get_engine)
        self.stack.addWidget(self.intake)
        self.stack.addWidget(self.results)
        root.addWidget(self.stack, 1)
        self.intake.stepChanged.connect(self._intake_step)
        self.intake.analysisReady.connect(self._show_results)
        self.results.newRequested.connect(self.start_over)
        self.results.saved.connect(self._on_saved)
        self.results.reportRequested.connect(self.reportRequested)

    def _intake_step(self, i):
        if self.stack.currentIndex() == 0:
            self.steps.set_step(i)

    def _show_results(self, analysis, pil, patient, path, source="", saved_id=None, heatmap_label=""):
        self.results.show_result(analysis, pil, patient, path, saved_id, heatmap_label, source)
        self.stack.setCurrentIndex(1)
        self.steps.set_step(4 if saved_id is not None else 3)

    def _on_saved(self, _id):
        self.steps.set_step(4)
        self.saved.emit()

    def start_over(self):
        self.stack.setCurrentIndex(0)
        self.intake.reset()

    def start_for_patient(self, patient_id: int):
        p = self.db.get_patient(patient_id)
        if p is None:
            return
        self.intake.reset()
        self.intake.prefill(p)
        self.stack.setCurrentIndex(0)
        self.steps.set_step(0)

    def open_saved(self, analysis_id: int) -> bool:
        """Reopen a saved analysis read-only, rebuilt from the database. Returns False if it cannot be shown."""
        d = self.db.get_analysis(analysis_id)
        if d is None:
            QMessageBox.warning(self, "Analysis not found", "This analysis no longer exists.")
            return False
        path = self.db.image_path(d["image_file"])
        try:
            pil = load_image(str(path))
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Image missing", f"The saved X-ray image could not be opened ({exc}).")
            return False
        g = d["gate"] or {}
        gate = GateResult(g.get("status", "unavailable"), g.get("score"), g.get("lateral_prob"), list(g.get("notes", [])))
        labels = [l for l in FINDINGS if l in d["scores"]] + [l for l in d["scores"] if l not in FINDINGS]
        eng = self.get_engine()
        thr = eng.thresholds if eng is not None else DEFAULT_THRESHOLDS
        analysis = Analysis(labels, d["scores"], {l: thr.get(l, DEFAULT_THRESHOLDS.get(l, 0.5)) for l in labels},
                            {l: bool(d["flags"].get(l)) for l in labels}, gate, d["model_version"] or "")
        patient = {"pid": d["pid"], "name": d["name"], "age": d["age"], "sex": d["sex"], "notes": d["patient_notes"],
                   "phone": d["phone"], "ref_physician": d["ref_physician"], "appointment_id": d["appointment_id"]}
        self._show_results(analysis, pil, patient, str(path), d["source"], analysis_id, d["heatmap_label"])
        return True

    def engine_ready(self):
        self.intake.refresh_state()
        self.results.engine_ready()
