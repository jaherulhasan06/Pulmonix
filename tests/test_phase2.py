"""Offscreen checks for Phase 2 (History, Patients, wiring).   python tests/test_phase2.py"""
import csv
import sys
import traceback
from pathlib import Path

from support import (FakeEngine, ROOT, make_analysis, make_xray, pump, seed_demo, temp_env, wait_until)  # noqa: E402

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

from pulmonix.core.constants import FINDINGS  # noqa: E402
from pulmonix.ui.pages import history as history_mod, patients as patients_mod  # noqa: E402
from pulmonix.ui.theme import THEME  # noqa: E402
from pulmonix.ui.widgets import ScoreRow  # noqa: E402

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
        run.__name__ = fn.__name__
        return run
    return deco


@check("db: position, storage size, delete removes files")
def t_db():
    tmp, db = temp_env()
    ids = seed_demo(db, tmp.name)
    assert [db.analysis_position(i) for i in ids] == list(range(len(ids)))
    assert db.analysis_position(99999) is None and db.images_size() > 0
    d = db.get_analysis(ids[0])
    f1, f2 = db.image_path(d["image_file"]), db.image_path(d["heatmap_file"])
    assert f1.exists() and f2.exists()
    db.delete_analysis(ids[0])
    assert not f1.exists() and not f2.exists() and db.get_analysis(ids[0]) is None


@check("history: chips, search, pagination, details, CSV")
def t_history():
    tmp, db = temp_env()
    ids = seed_demo(db, tmp.name)
    total = len(ids)
    page = history_mod.HistoryPage(db, lambda: None)
    c = db.analyses_counts()
    assert c["all"] == total == c["flagged"] + c["none"]
    assert page.pager.total == total and len(page.records) == 10 and page.pager.pages() == 2
    assert "All (%d)" % total == page.chips["all"].text()
    page._go_page(1)
    assert len(page.records) == total - 10
    page.chips["flagged"].click()                       # filter resets to page 0
    assert page.pager.page == 0 and all(r["flagged"] for r in page.records)
    page.chips["all"].click()
    page.search.setText("edema")
    page.apply_filters()
    assert page.records and all("Edema" in r["flagged"] for r in page.records)
    page.search.setText("PTR-0003")
    page.apply_filters()
    assert {r["pid"] for r in page.records} == {"PTR-0003"}
    page.search.setText("zzz-nothing")
    page.apply_filters()
    assert page.records == [] and not page.empty.isHidden() and not page.btn_open.isEnabled()
    page.search.setText("")
    page.range.setCurrentText("Last 7 days")
    assert all(r["created_at"] >= __import__("pulmonix.core.db", fromlist=["x"]).since_for("Last 7 days") for r in page.records)
    page.range.setCurrentIndex(0)
    # details panel: six score rows, heatmap present
    assert page.selected_id == page.records[0]["id"]
    assert len(page.findChildren(ScoreRow)) == 6
    # focus jumps to the right page
    oldest = ids[-1]
    page.focus_analysis(oldest)
    assert page.selected_id == oldest and page.pager.page == 1
    # CSV
    out = Path(tmp.name) / "h.csv"
    n = history_mod.write_csv(out, db.analyses_list(limit=-1))
    rows = list(csv.reader(open(out, encoding="utf-8-sig")))
    assert n == total and len(rows) == total + 1
    assert "Lung Opacity model score" in rows[0] and "Edema status" in rows[0]
    assert not any("probab" in h.lower() or "positive" in h.lower() for h in rows[0])
    assert {"Flagged", "Not flagged"} >= {v for r in rows[1:] for v in r[13:19]}


@check("history: delete honours confirmation and keeps the patient")
def t_history_delete():
    tmp, db = temp_env()
    ids = seed_demo(db, tmp.name)
    page = history_mod.HistoryPage(db)
    sid = page.selected_id
    pk = db.get_analysis(sid)["patient_id"]
    history_mod.confirm = lambda *a, **k: False
    page._delete()
    assert db.get_analysis(sid) is not None
    history_mod.confirm = lambda *a, **k: True
    page._delete()
    assert db.get_analysis(sid) is None and db.get_patient(pk) is not None
    assert db.analyses_counts()["all"] == len(ids) - 1


@check("history: empty database message")
def t_history_empty():
    tmp, db = temp_env()
    page = history_mod.HistoryPage(db)
    assert not page.empty.isHidden() and "No saved analyses yet" in page.empty.text()
    assert page.pager.info.text() == "No records" and not page.btn_export.isEnabled()


@check("patients: list, search, sort, add (dup rejected), edit, delete cascades")
def t_patients():
    tmp, db = temp_env()
    ids = seed_demo(db, tmp.name)
    page = patients_mod.PatientsPage(db)
    assert db.patients_count() == 9 and len(page.records) == 9
    page.search.setText("meera")
    page.apply_filters()
    assert [r["pid"] for r in page.records] == ["PTR-0005"]
    page.search.setText("")
    page.sort.setCurrentIndex(2)
    assert [r["pid"] for r in page.records] == sorted(r["pid"] for r in page.records)
    # dialog
    dlg = patients_mod.PatientDialog(db)
    dlg.pid.setText("PTR-0001")
    dlg._submit()
    assert dlg.created_id is None and not dlg.notice.isHidden() and "already exists" in dlg.notice.text.text()
    dlg.pid.setText("PTR-0100")
    dlg.name.setText("Test Person")
    dlg.age.setValue(40)
    dlg.sex.setCurrentText("Female")
    dlg._submit()
    assert dlg.created_id and db.get_patient(dlg.created_id)["sex"] == "Female"
    page.selected_id = dlg.created_id
    page.reload()
    assert page.pid_label.text() == "PTR-0100"
    # edit
    page.name.setText("Renamed")
    assert page.btn_save.isEnabled() and "Unsaved" in page.save_state.text()
    page.phone.setText("99999")
    page._save()
    p = db.get_patient(dlg.created_id)
    assert p["name"] == "Renamed" and p["phone"] == "99999" and page.save_state.text() == "Saved"
    # delete with analyses removes files
    page.selected_id = db.patients_list(search="PTR-0001")[0]["id"]
    page.reload()
    files = [db.image_path(a["image_file"]) for a in db.analyses_list(patient_id=page.selected_id)]
    assert files and all(f.exists() for f in files)
    patients_mod.confirm = lambda *a, **k: False
    page._delete()
    assert db.get_patient(page.selected_id) is not None
    patients_mod.confirm = lambda *a, **k: True
    page._delete()
    assert not any(f.exists() for f in files) and db.patients_count() == 9


@check("window wiring: reopen saved read-only, prefill, engine guard, heatmap saved")
def t_wiring():
    from pulmonix.ui.main_window import MainWindow
    tmp, db = temp_env()
    ids = seed_demo(db, tmp.name)
    engine = FakeEngine()
    win = MainWindow(db, engine_loader=lambda: engine)
    win.show()
    assert wait_until(app, lambda: win.engine is not None)
    new, res = win.pages["new"], win.pages["new"].results
    # reopen read-only
    win.open_saved(ids[0])
    assert win.stack.currentWidget() is new and new.stack.currentWidget() is res
    assert res.saved_id == ids[0] and not res.btn_save.isEnabled() and f"#{ids[0]}" in res.btn_save.text()
    d = db.get_analysis(ids[0])
    assert res.selected == d["heatmap_label"] and len(res.rows) == 6
    assert {l: r.badge.text() for l, r in res.rows.items()} == {
        l: ("Flagged" if d["flags"][l] else "Not flagged") for l in FINDINGS}
    assert wait_until(app, lambda: d["heatmap_label"] in res.cams)
    # prefill for an existing patient
    pk = db.get_analysis(ids[0])["patient_id"]
    win.new_for_patient(pk)
    it = new.intake
    assert new.stack.currentWidget() is it and it.pid.text() == d["pid"] and it.pid.isReadOnly()
    assert it.name.text() == d["name"] and it.age.value() == d["age"] and not it.auto.isEnabled()
    it.reset()
    assert it.auto.isEnabled() and it.auto.isChecked() and it.pid.text() == db.next_pid() and it.btn_regen.isEnabled()
    # fresh analysis -> save stores the heatmap overlay
    img = make_xray(Path(tmp.name) / "fresh.png", seed=99)
    it.load(img)
    it.name.setText("Fresh Patient")
    assert it.btn_analyze.isEnabled()
    it._analyze()
    assert wait_until(app, lambda: res.analysis is not None and res.saved_id is None and res.analysis.model_version.startswith("Model A")
                      and new.stack.currentWidget() is res)
    assert wait_until(app, lambda: res.selected in res.cams)
    res._save()
    sid = res.saved_id
    d2 = db.get_analysis(sid)
    assert d2["heatmap_file"] and db.image_path(d2["heatmap_file"]).exists() and d2["heatmap_label"] == res.selected
    # engine-not-loaded guard + retry
    holder = {"e": None}
    from pulmonix.ui.pages.new_analysis import ResultsView
    rv = ResultsView(db, lambda: holder["e"])
    a = make_analysis({l: 0.5 for l in FINDINGS})
    from PIL import Image
    rv.show_result(a, Image.open(img).convert("RGB"), {"pid": "X", "name": "", "age": None, "sex": "", "notes": ""}, img)
    assert rv._pending is not None and "still loading" in rv.cam_status.text() and not rv.cams
    holder["e"] = engine
    rv.engine_ready()
    assert wait_until(app, lambda: rv._pending is None and rv.selected in rv.cams)
    # navigation refreshes pages; dashboard row click focuses history
    win.pages["dashboard"].openAnalysis.emit(ids[-1])
    assert win.stack.currentWidget() is win.pages["history"] and win.pages["history"].selected_id == ids[-1]
    win.show_page("settings")
    assert "saved analyses" in win.pages["settings"].st_info.text()
    # light theme still builds every page
    win.set_theme("light")
    for k in ("dashboard", "new", "patients", "history", "settings"):
        win.show_page(k)
        pump(app, 0.02)
    win.close()


for fn in (t_db, t_history, t_history_delete, t_history_empty, t_patients, t_wiring):
    fn()
bad = 0
for name, ok, err in RESULTS:
    print(("PASS  " if ok else "FAIL  ") + name)
    if not ok:
        bad += 1
        print(err)
print(f"\n{len(RESULTS) - bad}/{len(RESULTS)} passed")
sys.exit(1 if bad else 0)
