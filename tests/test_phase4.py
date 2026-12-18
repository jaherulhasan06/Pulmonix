"""Offscreen checks for Phase 4 (DICOM).   python tests/test_phase4.py"""
import subprocess
import shutil
import sys
import traceback
from pathlib import Path

import numpy as np
from support import FakeEngine, make_xray, pump, seed_demo, temp_env, wait_until, make_dicom  # noqa: E402

from PIL import Image  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pulmonix.core import dicom as dc, report  # noqa: E402
from pulmonix.ui.theme import THEME  # noqa: E402

app = QApplication.instance() or QApplication(sys.argv)
app.setStyle("Fusion")
THEME.set_mode("dark", app)
RESULTS = []
TMP = Path(__import__("tempfile").mkdtemp(prefix="pmx_dcm_"))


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


def gray(pil):
    return np.asarray(pil.convert("L"), np.float32)


def same_picture(a, b, tol=6.0):
    return a.size == b.size and float(np.abs(gray(a) - gray(b)).mean()) < tol


@check("decode: MONOCHROME2 / MONOCHROME1 / rescale / window / RLE give the same picture")
def t_decode():
    ref = dc.load_dicom(make_dicom(TMP / "ref.dcm", seed=1)).pil
    assert ref.mode == "RGB" and ref.size == (320, 320)
    assert gray(ref)[160, 100] < gray(ref)[160, 160]          # lung (dark) vs spine (bright): air dark, bone bright
    m1 = dc.load_dicom(make_dicom(TMP / "m1.dcm", seed=1, photometric="MONOCHROME1"))
    assert same_picture(ref, m1.pil) and any("inverted" in i for i in m1.infos)
    assert same_picture(ref, dc.load_dicom(make_dicom(TMP / "hu.dcm", seed=1, bits=13, slope=1.0, intercept=-1024)).pil)
    assert same_picture(ref, dc.load_dicom(make_dicom(TMP / "sl.dcm", seed=1, slope=2.0, intercept=-500)).pil)
    win = dc.load_dicom(make_dicom(TMP / "win.dcm", seed=1, window=(2000, 4000)))
    assert win.meta["window"] == "file" and same_picture(ref, win.pil, tol=25)
    bad = dc.load_dicom(make_dicom(TMP / "badwin.dcm", seed=1, window=(60000, 100)))   # window misses the data
    assert bad.meta["window"] == "auto" and gray(bad.pil).std() > 20
    assert same_picture(ref, dc.load_dicom(make_dicom(TMP / "rle.dcm", seed=1, compress=True)).pil)
    inv = dc.load_dicom(make_dicom(TMP / "pls.dcm", seed=1, presentation="INVERSE")).pil   # MONOCHROME2 + inverse shape
    assert gray(inv)[160, 100] > gray(inv)[160, 160]
    assert same_picture(ref, dc.load_dicom(make_dicom(TMP / "b8.dcm", seed=1, bits=8)).pil)


@check("metadata, warnings and special cases")
def t_meta():
    d = dc.load_dicom(make_dicom(TMP / "meta.dcm"))
    m = d.meta
    assert (m["patient_id"], m["patient_name"], m["age"], m["sex"], m["modality"], m["view_position"]) == (
        "PID-77", "Jane Doe", 58, "Female", "DX", "PA") and not d.warnings
    assert dc.source_label(m) == "DICOM (DX, PA)" and dc.source_label({}) == "DICOM"
    assert any("MR" in w for w in dc.load_dicom(make_dicom(TMP / "mr.dcm", modality="MR")).warnings)
    assert any("Abdomen" in w for w in dc.load_dicom(make_dicom(TMP / "ab.dcm", body="ABDOMEN")).warnings)
    assert any("lateral" in w for w in dc.load_dicom(make_dicom(TMP / "lat.dcm", view="LL")).warnings)
    fr = dc.load_dicom(make_dicom(TMP / "fr.dcm", frames=3))
    assert fr.meta["frames"] == 3 and any("3 frames" in w for w in fr.warnings) and fr.pil.size == (320, 320)
    col = dc.load_dicom(make_dicom(TMP / "rgb.dcm", rgb=True))
    assert col.pil.size == (320, 320) and any("colour" in w for w in col.warnings)
    anon = dc.load_dicom(make_dicom(TMP / "anon.dcm", patient=("", "", "", "")))
    assert anon.meta["patient_id"] == "" and anon.meta["age"] is None and anon.meta["sex"] == ""


@check("errors are readable; detection works without an extension")
def t_errors():
    for name, maker, needle in (("nopix.dcm", lambda p: make_dicom(p, pixel=False), "no pixel data"),
                                ("junk.dcm", lambda p: Path(p).write_text("this is not dicom") or p, "")):
        p = TMP / name
        maker(p)
        try:
            dc.load_dicom(p)
            raise AssertionError("should have failed")
        except dc.DicomError as exc:
            assert needle in str(exc) and len(str(exc)) > 20, str(exc)
    pal = make_dicom(TMP / "pal.dcm")
    import pydicom
    ds = pydicom.dcmread(pal)
    ds.PhotometricInterpretation = "PALETTE COLOR"
    ds.save_as(TMP / "pal2.dcm")
    try:
        dc.load_dicom(TMP / "pal2.dcm")
        raise AssertionError("should have failed")
    except dc.DicomError as exc:
        assert "not supported" in str(exc)
    noext = TMP / "noext_file"
    shutil.copy(TMP / "ref.dcm", noext)
    assert dc.is_dicom(noext) and dc.is_dicom(TMP / "x.DCM") and not dc.is_dicom(make_xray(TMP / "p.png"))
    assert dc.is_dicom(noext) and dc.load_dicom(noext).pil.size == (320, 320)


@check("intake: load .dcm, notices, 'Use DICOM details', analyse, save as PNG with source")
def t_ui():
    from pulmonix.ui.main_window import MainWindow
    tmp, db = temp_env()
    seed_demo(db, tmp.name)
    win = MainWindow(db, engine_loader=FakeEngine)
    win.show()
    assert wait_until(app, lambda: win.engine is not None)
    new = win.pages["new"]
    it, res = new.intake, new.results
    win.show_page("new")
    # bad file -> error notice, nothing loaded
    junk = TMP / "bad.dcm"
    junk.write_text("nope")
    it.load(str(junk))
    assert it.pil is None and not it.notice.isHidden() and "DICOM" in it.notice.text.text()
    # warning DICOM
    it.load(make_dicom(TMP / "ui_lat.dcm", seed=4, photometric="MONOCHROME1", view="LL"))
    assert it.pil is not None and it.dicom is not None and not it.notice.isHidden()
    assert "lateral" in it.notice.text.text() and "DICOM (DX, LL)" in it.info.text()
    assert not it.btn_dicom.isHidden()
    # clean DICOM, use its details
    it.reset()
    it.load(make_dicom(TMP / "ui_ok.dcm", seed=5))
    assert it.notice.isHidden() and not it.btn_dicom.isHidden()
    it.btn_dicom.click()
    assert it.btn_dicom.isHidden() and it.pid.text() == "PID-77" and it.name.text() == "Jane Doe"
    assert it.age.value() == 58 and it.sex.currentText() == "Female" and not it.pid.isReadOnly()
    it._analyze()
    assert wait_until(app, lambda: new.stack.currentWidget() is res and res.analysis is not None)
    assert res.source == "DICOM (DX, PA)"
    assert wait_until(app, lambda: res.selected in res.cams)
    res._save()
    d = db.get_analysis(res.saved_id)
    assert d["image_file"].endswith(".png") and db.image_path(d["image_file"]).exists()
    assert d["source"] == "DICOM (DX, PA)" and d["pid"] == "PID-77"
    assert not any(p.suffix == ".dcm" for p in db.images_dir.iterdir())          # no DICOM copy kept
    # history + report show the source; reopening keeps it
    hist = win.pages["history"]
    hist.focus_analysis(res.saved_id)
    assert hist.detail["source"] == "DICOM (DX, PA)"
    out = TMP / "dicom_report.pdf"
    report.save_pdf(report.build_report_data(db, res.saved_id), out)
    if shutil.which("pdftotext"):
        assert "DICOM" in subprocess.run(["pdftotext", str(out), "-"], capture_output=True, text=True).stdout
    win.open_saved(res.saved_id)
    assert res.source == "DICOM (DX, PA)" and res.saved_id == d["id"]
    # prefilled patient: details button is not offered; ordinary images still work
    win.new_for_patient(db.get_analysis(d["id"])["patient_id"])
    it.load(make_dicom(TMP / "ui_pre.dcm", seed=6))
    assert it.btn_dicom.isHidden()
    it.reset()
    it.load(make_xray(TMP / "plain.png", seed=2))
    assert it.dicom is None and it.btn_dicom.isHidden() and it.pil is not None
    assert ".dcm" in it.drop.EXTS
    win.close()


@check("old databases upgrade (adds source column) and legacy rows still work")
def t_migrate():
    import sqlite3
    from pulmonix.core.db import Database
    tmpdb = TMP / "old" / "pulmonix.db"
    tmpdb.parent.mkdir(exist_ok=True)
    con = sqlite3.connect(tmpdb)
    con.executescript("""CREATE TABLE patients (id INTEGER PRIMARY KEY AUTOINCREMENT, pid TEXT UNIQUE NOT NULL, name TEXT NOT NULL DEFAULT '',
        age INTEGER, sex TEXT NOT NULL DEFAULT '', phone TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
        CREATE TABLE analyses (id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id INTEGER NOT NULL, created_at TEXT NOT NULL,
        image_file TEXT NOT NULL, view TEXT NOT NULL DEFAULT '', model_version TEXT NOT NULL DEFAULT '', scores_json TEXT NOT NULL,
        flags_json TEXT NOT NULL, gate_json TEXT NOT NULL DEFAULT '{}', heatmap_label TEXT NOT NULL DEFAULT '');
        INSERT INTO patients (pid, created_at) VALUES ('OLD-1', '2026-01-01T00:00:00');
        INSERT INTO analyses (patient_id, created_at, image_file, scores_json, flags_json) VALUES (1, '2026-01-01T00:00:00', 'a.png', '{}', '{}');""")
    con.commit()
    con.close()
    db = Database(tmpdb)
    d = db.get_analysis(1)
    assert d["source"] == "" and d["heatmap_file"] == ""


for fn in (t_decode, t_meta, t_errors, t_ui, t_migrate):
    fn()
bad = 0
for name, ok, err in RESULTS:
    print(("PASS  " if ok else "FAIL  ") + name)
    if not ok:
        bad += 1
        print(err)
print(f"\n{len(RESULTS) - bad}/{len(RESULTS)} passed")
sys.exit(1 if bad else 0)
