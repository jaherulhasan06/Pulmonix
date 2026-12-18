"""Offscreen checks for Phase 3 (PDF reports).   python tests/test_phase3.py"""
import re
import shutil
import subprocess
import sys
import traceback
from pathlib import Path

from support import FakeEngine, make_analysis, make_xray, pump, seed_demo, temp_env, wait_until  # noqa: E402

from PySide6.QtGui import QPageSize  # noqa: E402
from PySide6.QtPrintSupport import QPrinter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pulmonix.core import report  # noqa: E402
from pulmonix.core.constants import FINDINGS  # noqa: E402
from pulmonix.ui.pages import reports as reports_mod  # noqa: E402
from pulmonix.ui.theme import THEME  # noqa: E402

app = QApplication.instance() or QApplication(sys.argv)
app.setStyle("Fusion")
THEME.set_mode("dark", app)
RESULTS = []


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


def pdf_ok(path):
    b = Path(path).read_bytes()
    assert b.startswith(b"%PDF") and b.rstrip().endswith(b"%%EOF") and len(b) > 20_000, len(b)


def pdf_info(path):
    if not shutil.which("pdfinfo"):
        return None
    out = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True).stdout
    return dict(line.split(":", 1) for line in out.splitlines() if ":" in line)


@check("pdf: every demo analysis -> valid two-page A4 PDF, correct wording")
def t_pdf():
    tmp, db = temp_env()
    ids = seed_demo(db, tmp.name)
    for aid in ids:
        out = Path(tmp.name) / f"r{aid}.pdf"
        report.save_pdf(report.build_report_data(db, aid), out)
        pdf_ok(out)
    info = pdf_info(out)
    if info:
        assert info["Pages"].strip() == "2" and "595" in info["Page size"] and "842" in info["Page size"], info
    if shutil.which("pdftotext"):
        txt = subprocess.run(["pdftotext", str(out), "-"], capture_output=True, text=True).stdout
        for word in ("CHEST X-RAY REPORT", "AI ANALYSIS & CLINICAL REVIEW", "Model score", "Flagged", "decision threshold", "Research prototype",
                     "attribution aid", "Date Registered", "Date Reported", "Ref. Physician", "Radiologic Technologist", "Page 2 of 2"):
            clean = lambda t: re.sub(r'[-\ue000-\uf8ff]', '', t)      # this sandbox's fonts export hyphens as private-use glyphs
            assert clean(word) in clean(txt), word
        for bad in ("Positive", "Negative", "Abnormal", "Normal", "Uncertain", "Probability"):
            assert bad not in txt, bad


@check("pdf: robust to missing heatmap, missing image, very long text, odd names")
def t_pdf_edge():
    tmp, db = temp_env()
    pk = db.upsert_patient("PTR-0200/odd name*", "N" * 120, 70, "Male", "very long note " * 80)
    img = make_xray(Path(tmp.name) / "x.png", seed=3)
    a = make_analysis({l: 0.99 for l in FINDINGS}, gate_status="warn", gate_score=600.0,
                      notes=["Image differs from typical chest X-rays. " * 6])
    aid = db.save_analysis(pk, img, a, "", heatmap_rgb=None)          # no heatmap saved
    d = report.build_report_data(db, aid)
    assert d["heatmap_path"] is None
    out = Path(tmp.name) / "edge.pdf"
    report.save_pdf(d, out)
    pdf_ok(out)
    name = report.default_file_name(d)
    assert name.endswith(".pdf") and "/" not in name and "*" not in name and " " not in name, name
    db.image_path(db.get_analysis(aid)["image_file"]).unlink()         # original image file gone
    report.save_pdf(report.build_report_data(db, aid), out)
    assert not report.render_image(report.build_report_data(db, aid), 300).isNull()
    assert report.build_report_data(db, 99999) is None


@check("print path: QPrinter (PDF output) uses the same drawing")
def t_printer():
    tmp, db = temp_env()
    ids = seed_demo(db, tmp.name)
    pr = QPrinter(QPrinter.HighResolution)
    pr.setOutputFormat(QPrinter.PdfFormat)
    pr.setOutputFileName(str(Path(tmp.name) / "printed.pdf"))
    pr.setPageSize(QPageSize(QPageSize.A4))
    report.paint_to_printer(pr, report.build_report_data(db, ids[0]))
    pdf_ok(Path(tmp.name) / "printed.pdf")


@check("reports page: list, focus, preview, save PDF, empty state")
def t_page():
    tmp, db = temp_env()
    empty = reports_mod.ReportsPage(db)
    assert not empty.empty.isHidden() and not empty.btn_save.isEnabled() and "No saved analyses yet" in empty.empty.text()
    ids = seed_demo(db, tmp.name)
    page = reports_mod.ReportsPage(db, lambda: FakeEngine())
    assert len(page.records) == 10 and page.selected_id == page.records[0]["id"]
    assert page.btn_save.isEnabled() and all(not lab.pixmap().isNull() for lab in page.previews) and len(page.previews) == 2
    assert page.who.text().startswith(f"PMX-{page.selected_id:05d}")
    page.search.setText("PTR-0003")
    page.apply_filters()
    assert {r["pid"] for r in page.records} == {"PTR-0003"}
    page.search.setText("")
    page.apply_filters()
    page.focus_analysis(ids[-1])
    assert page.selected_id == ids[-1] and page.pager.page == 1
    out = Path(tmp.name) / "chosen.pdf"
    reports_mod.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(out), ""))
    page.save_dialog()
    pdf_ok(out)
    assert page.last_pdf == out and page.status.text() == "Saved chosen.pdf" and not page.btn_open_pdf.isHidden()
    page.save_pdf_to(Path(tmp.name) / "noext")                           # .pdf appended
    pdf_ok(Path(tmp.name) / "noext.pdf")


@check("window wiring: History / results 'Report' buttons open the Reports page")
def t_wiring():
    from pulmonix.ui.main_window import MainWindow
    tmp, db = temp_env()
    ids = seed_demo(db, tmp.name)
    win = MainWindow(db, engine_loader=FakeEngine)
    win.show()
    assert wait_until(app, lambda: win.engine is not None)
    win.show_page("history")
    hist = win.pages["history"]
    hist.focus_analysis(ids[3])
    hist.btn_report.click()
    assert win.stack.currentWidget() is win.pages["reports"] and win.pages["reports"].selected_id == ids[3]
    win.open_saved(ids[0])
    res = win.pages["new"].results
    assert res.btn_report.isEnabled()
    res.btn_report.click()
    assert win.pages["reports"].selected_id == ids[0]
    # a fresh, unsaved analysis cannot request a report until it is saved
    res.show_result(make_analysis({l: 0.2 for l in FINDINGS}), __import__("PIL.Image", fromlist=["x"]).open(
        make_xray(Path(tmp.name) / "n.png", 5)).convert("RGB"), {"pid": "N", "name": "", "age": None, "sex": "", "notes": ""},
        str(Path(tmp.name) / "n.png"))
    assert not res.btn_report.isEnabled()
    win.set_theme("light")
    win.show_page("reports")
    pump(app, 0.05)
    win.close()


for fn in (t_pdf, t_pdf_edge, t_printer, t_page, t_wiring):
    fn()
bad = 0
for name, ok, err in RESULTS:
    print(("PASS  " if ok else "FAIL  ") + name)
    if not ok:
        bad += 1
        print(err)
print(f"\n{len(RESULTS) - bad}/{len(RESULTS)} passed")
sys.exit(1 if bad else 0)
