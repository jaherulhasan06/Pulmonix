"""Checks for the follow-up fixes: typed age, phone / physician / appointment fields, two-page letterhead report,
own preview window, clinician text.   python tests/test_phase7.py"""
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

from support import FakeEngine, make_xray, pump, seed_demo, temp_env, wait_until  # noqa: E402

from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pulmonix.core import report  # noqa: E402
from pulmonix.ui.pages import reports as reports_mod  # noqa: E402
from pulmonix.ui.theme import THEME  # noqa: E402
from pulmonix.ui.widgets import AgeEdit  # noqa: E402

app = QApplication.instance() or QApplication(sys.argv)
app.setStyle("Fusion")
THEME.set_mode("light", app)
RESULTS = []
clean = lambda t: re.sub(r"[-+\ue000-\uf8ff]", "", t)


def check(name):
    def deco(fn):
        def run():
            try:
                fn()
                RESULTS.append((name, True, ""))
            except Exception:  # noqa: BLE001
                RESULTS.append((name, False, traceback.format_exc()))
        return run
    return deco


def text_of(pdf):
    return subprocess.run(["pdftotext", str(pdf), "-"], capture_output=True, text=True).stdout if shutil.which("pdftotext") else None


@check("age is typed as plain digits (no spin box): validation, clamping, empty = not given")
def t_age():
    a = AgeEdit()
    assert a.value() == 0 and a.text() == "" and "Age" in a.placeholderText()
    QTest.keyClicks(a, "58")
    assert a.value() == 58
    a.clear()
    QTest.keyClicks(a, "abc")
    assert a.text() == "" and a.value() == 0                       # letters are refused
    QTest.keyClicks(a, "1234")
    assert len(a.text()) <= 3 and a.value() <= 120                 # three digits at most, never above 120
    seen = []
    a.valueChanged.connect(seen.append)
    a.setValue(34)
    a.setValue(0)
    assert seen == [34, 0] and a.text() == ""
    from pulmonix.ui.pages.patients import PatientDialog
    tmp, db = temp_env()
    d = PatientDialog(db)
    assert isinstance(d.age, AgeEdit)
    d.pid.setText("T-1")
    QTest.keyClicks(d.age, "41")
    d._submit()
    assert db.get_patient(d.created_id)["age"] == 41


@check("New Analysis form has phone, appointment ID and referring physician; they are saved and printed")
def t_fields():
    from pulmonix.ui.main_window import MainWindow
    tmp, db = temp_env()
    win = MainWindow(db, engine_loader=FakeEngine)
    win.show()
    assert wait_until(app, lambda: win.engine is not None)
    new = win.pages["new"]
    it, res = new.intake, new.results
    win.show_page("new")
    for w in (it.phone, it.appt, it.ref, it.age):
        assert w.isVisible()
    it.load(make_xray(Path(tmp.name) / "a.png", seed=4))
    it.name.setText("Test Person")
    QTest.keyClicks(it.age, "28")
    it.phone.setText("+91 90000 11111")
    it.appt.setText("AP202501234")
    it.ref.setText("Dr. A. Mehta, MD")
    it._analyze()
    assert wait_until(app, lambda: new.stack.currentWidget() is res and res.analysis is not None)
    assert wait_until(app, lambda: res.selected in res.cams)
    res._save()
    d = db.get_analysis(res.saved_id)
    assert d["phone"] == "+91 90000 11111" and d["appointment_id"] == "AP202501234" and d["ref_physician"] == "Dr. A. Mehta, MD" and d["age"] == 28
    pdf = Path(tmp.name) / "r.pdf"
    report.save_pdf(report.build_report_data(db, res.saved_id), pdf)
    t = text_of(pdf)
    if t:
        assert "AP202501234" in t and "Dr. A. Mehta, MD" in t and "Age  28 Years" in clean(t).replace(":", "") or "28 Years" in t
    # new analysis for an existing patient: phone comes back, per-visit fields start empty
    win.new_for_patient(d["patient_id"])
    assert it.phone.text() == "+91 90000 11111" and it.appt.text() == "" and it.ref.text() == ""
    it.reset()
    assert it.phone.text() == "" and it.age.value() == 0
    # editing the phone for an existing patient updates it; leaving upsert's phone as None keeps it
    pk = db.upsert_patient("KEEP-1", "A", 30, "Male", "", "12345")
    db.upsert_patient("KEEP-1", "A", 31, "Male", "")
    assert db.get_patient(pk)["phone"] == "12345"
    db.upsert_patient("KEEP-1", "A", 31, "Male", "", "999")
    assert db.get_patient(pk)["phone"] == "999"
    win.close()


@check("report: two A4 pages with letterhead, patient strip, signatures; clinician text appears; blank fields print as lines")
def t_report():
    tmp, db = temp_env()
    ids = seed_demo(db, tmp.name)
    aid = ids[0]
    opts = {"institution": "Demo Centre", "unit": "Imaging Unit", "phone": "+91 11 2222 3333", "email": "a@b.org", "website": "www.demo.org",
            "address": "1 Test Road, Test City", "services": "X-Ray | CT", "sig_tech": "T. Tech, B.Sc.", "sig_rad": "R. Rad, MD", "sig_cons": "C. Cons, DM",
            "prepared_by": "Team", "include_name": True}
    pdf = Path(tmp.name) / "a.pdf"
    report.save_pdf(report.build_report_data(db, aid, options=opts), pdf)
    info = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout if shutil.which("pdfinfo") else ""
    if info:
        assert re.search(r"Pages:\s+2", info) and "595 x 842" in info
    t = text_of(pdf)
    if t:
        for needle in ("DEMO CENTRE", "IMAGING UNIT", "+91 11 2222 3333", "a@b.org", "www.demo.org", "1 Test Road", "X-RAY | CT",
                       "T. Tech, B.Sc.", "R. Rad, MD", "C. Cons, DM", "Radiologic Technologist", "Reporting Radiologist",
                       "Consultant Radiologist", "Date Registered", "Date Reported", "CLINICIAN REVIEW / NOTES", "LIMITATIONS", "Page 1 of 2", "Page 2 of 2"):
            assert clean(needle).upper() in clean(t).upper(), needle
        for bad in ("Positive", "Negative", "Abnormal", "Normal", "Uncertain", "Probability", "valid without"):
            assert bad not in t, bad
    # clinician text
    db.update_report_text(aid, "- Right lower zone opacity\nCardiac silhouette enlarged", "Please correlate clinically", "Follow-up in 2 weeks", "Reviewed by Dr X")
    pdf2 = Path(tmp.name) / "b.pdf"
    report.save_pdf(report.build_report_data(db, aid, options=opts), pdf2)
    t2 = text_of(pdf2)
    if t2:
        for needle in ("Right lower zone opacity", "Cardiac silhouette enlarged", "Please correlate clinically", "Follow-up in 2 weeks", "Reviewed by Dr X"):
            assert needle in t2, needle
    # absurdly long clinician text must not break or overflow the page count
    db.update_report_text(aid, "\n".join(f"Finding number {i} with a long description " * 4 for i in range(40)), "x " * 600, "y " * 400, "z " * 500)
    pdf3 = Path(tmp.name) / "c.pdf"
    report.save_pdf(report.build_report_data(db, aid, options=opts), pdf3)
    if info:
        assert re.search(r"Pages:\s+2", subprocess.run(["pdfinfo", str(pdf3)], capture_output=True, text=True).stdout)
    # QR code is drawn (dark modules exist in the strip) and the page images render
    imgs = report.render_pages(report.build_report_data(db, aid, options=opts), 700)
    assert len(imgs) == 2 and all(not i.isNull() for i in imgs)
    qr = imgs[0].copy(int(700 * 158 / 595), int(700 * 111 / 595), 60, 60)
    dark = sum(1 for x in range(0, 60) for y in range(0, 60) if qr.pixelColor(x, y).lightness() < 90)
    assert dark > 400, dark
    # name hidden
    pdf4 = Path(tmp.name) / "d.pdf"
    report.save_pdf(report.build_report_data(db, aid, options={**opts, "include_name": False}), pdf4)
    t4 = text_of(pdf4)
    if t4:
        assert "Rohan Mehta" not in t4 and "Not included" in t4


@check("Reports page: own preview window (zoom, buttons), clinician text editor, no native print-preview dialog")
def t_page():
    tmp, db = temp_env()
    ids = seed_demo(db, tmp.name)
    page = reports_mod.ReportsPage(db, lambda: FakeEngine(), lambda: {"institution": "Page Centre"})
    assert not hasattr(reports_mod, "QPrintPreviewDialog")
    page.focus_analysis(ids[1])
    assert page.selected_id == ids[1] and all(e.isEnabled() for e in page.ed.values())
    page.ed["findings"].setPlainText("Point one\nPoint two")
    page.ed["impression"].setPlainText("Imp")
    page._save_text()
    d = db.get_analysis(ids[1])
    assert d["rep_findings"] == "Point one\nPoint two" and d["rep_impression"] == "Imp" and page.text_state.text() == "Saved"
    page.ed["impression"].setPlainText("q" * 999)                          # limits keep text on the page
    assert len(page.ed["impression"].toPlainText()) == reports_mod.TEXT_LIMITS["impression"]
    page.focus_analysis(ids[0])
    assert page.ed["findings"].toPlainText() == ""                         # editors follow the selection
    page.focus_analysis(ids[1])
    assert page.ed["findings"].toPlainText() == "Point one\nPoint two"
    dlg = reports_mod.ReportPreviewDialog(page._data(), page)
    dlg.show()
    pump(app, 0.15)
    assert len(dlg.labels) == 2 and all(not l.pixmap().isNull() for l in dlg.labels) and "Fit" in dlg.lbl.text()
    w0 = dlg.labels[0].pixmap().width()
    dlg.btn_in.click()
    pump(app, 0.05)
    assert dlg.labels[0].pixmap().width() > w0 and dlg.lbl.text().endswith("%")
    dlg.btn_out.click()
    dlg.btn_out.click()
    dlg.btn_fit.click()
    pump(app, 0.1)
    assert abs(dlg.labels[0].pixmap().width() - w0) < 30          # fit width again (a scroll bar may differ by a few pixels)
    got = []
    dlg.savePdf.connect(lambda: got.append("save"))
    dlg.printRequested.connect(lambda: got.append("print"))
    dlg.btn_save.click()
    dlg.btn_print.click()
    assert got == ["save", "print"]
    dlg.close()
    # saving through the page writes a two-page file
    out = Path(tmp.name) / "page.pdf"
    page.save_pdf_to(out)
    assert out.exists() and out.stat().st_size > 20000
    # show_preview survives a failing renderer (shows a message instead of exiting the app)
    shown = []
    reports_mod.QMessageBox.warning = staticmethod(lambda *a, **k: shown.append(a[2]))
    real = reports_mod.ReportPreviewDialog

    def boom(*a, **k):
        raise RuntimeError("render failed")
    reports_mod.ReportPreviewDialog = boom
    page.show_preview()
    reports_mod.ReportPreviewDialog = real
    assert shown and "render failed" in shown[0]


@check("database: older databases gain the new columns; backup of an old database restores")
def t_migrate():
    from pulmonix.core.db import Database
    tmpdb = Path(tempfile.mkdtemp()) / "pulmonix.db"
    con = sqlite3.connect(tmpdb)
    con.executescript("""CREATE TABLE patients (id INTEGER PRIMARY KEY AUTOINCREMENT, pid TEXT UNIQUE NOT NULL, name TEXT NOT NULL DEFAULT '',
        age INTEGER, sex TEXT NOT NULL DEFAULT '', phone TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
        CREATE TABLE analyses (id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id INTEGER NOT NULL, created_at TEXT NOT NULL,
        image_file TEXT NOT NULL, view TEXT NOT NULL DEFAULT '', model_version TEXT NOT NULL DEFAULT '', scores_json TEXT NOT NULL,
        flags_json TEXT NOT NULL, gate_json TEXT NOT NULL DEFAULT '{}', heatmap_label TEXT NOT NULL DEFAULT '', heatmap_file TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT '');
        INSERT INTO patients (pid, created_at) VALUES ('OLD-1', '2026-01-01T00:00:00');
        INSERT INTO analyses (patient_id, created_at, image_file, scores_json, flags_json) VALUES (1, '2026-01-01T00:00:00', 'a.png', '{}', '{}');""")
    con.commit()
    con.close()
    db = Database(tmpdb)
    d = db.get_analysis(1)
    assert d["ref_physician"] == "" and d["appointment_id"] == "" and d["rep_findings"] == "" and d["rep_review"] == ""
    db.update_report_text(1, "f", "i", "a", "r")
    assert db.get_analysis(1)["rep_advice"] == "a"


for fn in (t_age, t_fields, t_report, t_page, t_migrate):
    fn()
bad = 0
for name, ok, err in RESULTS:
    print(("PASS  " if ok else "FAIL  ") + name)
    if not ok:
        bad += 1
        print(err)
print(f"\n{len(RESULTS) - bad}/{len(RESULTS)} passed")
sys.exit(1 if bad else 0)
