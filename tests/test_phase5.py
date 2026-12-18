"""Offscreen checks for Phase 5 (settings, backup / restore, system check).   python tests/test_phase5.py"""
import json
import shutil
import sqlite3
import subprocess
import sys
import traceback
import zipfile
from pathlib import Path

from support import FakeEngine, seed_demo, temp_env, wait_until  # noqa: E402

from PySide6.QtWidgets import QApplication  # noqa: E402

from pulmonix.core import backup, diagnostics, report  # noqa: E402
from pulmonix.core.db import Database  # noqa: E402
from pulmonix.core.settings import AppSettings, MAX_TEXT  # noqa: E402
from pulmonix.paths import model_dir  # noqa: E402
from pulmonix.ui.pages import settings as settings_mod  # noqa: E402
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


def pdf_text(path):
    return subprocess.run(["pdftotext", str(path), "-"], capture_output=True, text=True).stdout if shutil.which("pdftotext") else None


@check("settings file: defaults, persistence, limits, corrupt file")
def t_settings():
    tmp, _ = temp_env()
    p = Path(tmp.name) / "settings.json"
    s = AppSettings(p)
    o = s.report_options()
    assert o["institution"] == "" and o["unit"] == "" and o["prepared_by"] == "" and o["include_name"] is True
    assert all(o[k] == "" for k in ("phone", "email", "website", "address", "services", "sig_tech", "sig_rad", "sig_cons"))
    s.set("institution", "  Test College  ")
    s.set("report_include_name", False)
    s.set("prepared_by", "x" * 500)
    s2 = AppSettings(p)
    assert s2.get("institution") == "Test College" and s2.get("report_include_name") is False
    assert len(s2.get("prepared_by")) == MAX_TEXT
    try:
        s.set("nonsense", 1)
        raise AssertionError("unknown key accepted")
    except KeyError:
        pass
    p.write_text("{ this is not json")
    s3 = AppSettings(p)
    assert s3.get("institution") == "" and p.with_suffix(".bad").exists()
    p.write_text(json.dumps({"institution": 5, "report_include_name": "yes", "extra": 1}))
    s4 = AppSettings(p)
    assert s4.get("institution") == "" and s4.get("report_include_name") is True      # wrong types fall back


@check("report options: institution, prepared by, hidden patient name")
def t_report_opts():
    tmp, db = temp_env()
    ids = seed_demo(db, tmp.name)
    aid = next(i for i in ids if db.get_analysis(i)["name"] == "Rohan Mehta")
    plain = Path(tmp.name) / "plain.pdf"
    full = Path(tmp.name) / "full.pdf"
    report.save_pdf(report.build_report_data(db, aid), plain)
    opts = {"institution": "Demo Institute", "unit": "Radiology Unit", "prepared_by": "Dr A. Tester", "include_name": False}
    report.save_pdf(report.build_report_data(db, aid, options=opts), full)
    a, b = pdf_text(plain), pdf_text(full)
    if a is not None:
        assert "Rohan Mehta" in a and "DEMO INSTITUTE" not in a.upper() and "Prepared by" not in a
        assert "DEMO INSTITUTE" in b.upper() and "RADIOLOGY UNIT" in b.upper() and "Prepared by Dr A. Tester" in b
        assert "Rohan Mehta" not in b and "Not included" in b
    assert not report.render_image(report.build_report_data(db, aid, options=opts), 400).isNull()


@check("backup: create, inspect, restore into a different install; safety copy kept")
def t_backup():
    tmp, db = temp_env()
    ids = seed_demo(db, tmp.name)
    sp = Path(tmp.name) / "settings.json"
    s = AppSettings(sp)
    s.set("institution", "Backed Up College")
    zp = Path(tmp.name) / "b" / "full.zip"
    m = backup.create_backup(db, zp, sp)
    assert zp.exists() and m["analyses"] == len(ids) and m["images"] == 2 * len(ids) and m["size"] > 1000
    info = backup.inspect_backup(zp)
    assert info["patients"] == 9 and info["analyses"] == len(ids) and info["images"] == 2 * len(ids)
    tmp2, db2 = temp_env()                                    # a different, non-empty install
    seed_demo(db2, tmp2.name)
    db2.delete_analysis(db2.analyses_list(limit=1)[0]["id"])
    db2.create_patient("ONLY-IN-OLD", "Old")
    sp2 = Path(tmp2.name) / "settings.json"
    done = backup.restore_backup(db2, zp, sp2)
    assert db2.stats() == db.stats() and db2.get_patient(1) is not None
    assert db2.patients_count("ONLY-IN-OLD") == 0
    assert len(list(db2.images_dir.iterdir())) == 2 * len(ids)
    for a in db2.analyses_list(limit=-1):
        assert db2.image_path(a["image_file"]).exists()
    assert AppSettings(sp2).get("institution") == "Backed Up College"
    safety = Path(done["safety_copy"])
    assert safety.exists() and backup.inspect_backup(safety)["patients"] == 10          # old data was kept
    assert not (Path(tmp2.name) / ".restore_tmp").exists()


@check("backup: bad files are refused; malicious ZIP cannot escape; old-schema backup is upgraded")
def t_backup_safety():
    tmp, db = temp_env()
    seed_demo(db, tmp.name)
    root = Path(tmp.name)
    for name, make in (("notzip.zip", lambda p: p.write_text("hello")),
                       ("empty.zip", lambda p: zipfile.ZipFile(p, "w").close()),
                       ("other.zip", lambda p: zipfile.ZipFile(p, "w").writestr("a.txt", "x"))):
        p = root / name
        make(p)
        try:
            backup.inspect_backup(p)
            raise AssertionError(name + " accepted")
        except backup.BackupError as exc:
            assert len(str(exc)) > 15
    good = root / "good.zip"
    backup.create_backup(db, good)
    bad_db = root / "baddb.zip"                                   # valid manifest, damaged database
    with zipfile.ZipFile(good) as zf, zipfile.ZipFile(bad_db, "w") as out:
        for n in zf.namelist():
            out.writestr(n, b"garbage garbage garbage" * 50 if n == "pulmonix.db" else zf.read(n))
    try:
        backup.inspect_backup(bad_db)
        raise AssertionError("damaged database accepted")
    except backup.BackupError:
        pass
    evil = root / "evil.zip"                                       # path-traversal names added to a real backup
    with zipfile.ZipFile(good) as zf, zipfile.ZipFile(evil, "w") as out:
        for n in zf.namelist():
            out.writestr(n, zf.read(n))
        for n in ("images/../../evil_a.txt", "../evil_b.txt", "images/..\\evil_c.txt", "images/sub/evil_d.txt", "/abs/evil_e.txt", "images/.hidden"):
            out.writestr(n, "pwned")
    tmp2, db2 = temp_env()
    backup.restore_backup(db2, evil, Path(tmp2.name) / "settings.json")
    for base in (Path(tmp2.name), Path(tmp2.name).parent, Path(tmp2.name) / "images"):
        assert not any(base.glob("evil*")) and not (base / ".hidden").exists()
    assert not list((Path(tmp2.name).parent).glob("evil*"))
    assert len(list(db2.images_dir.iterdir())) == len(list(db.images_dir.iterdir()))
    # backup made by an older version (no 'source' column) restores and is upgraded
    old = root / "old.db"
    con = sqlite3.connect(old)
    con.executescript("""CREATE TABLE patients (id INTEGER PRIMARY KEY AUTOINCREMENT, pid TEXT UNIQUE NOT NULL, name TEXT NOT NULL DEFAULT '',
        age INTEGER, sex TEXT NOT NULL DEFAULT '', phone TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
        CREATE TABLE analyses (id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id INTEGER NOT NULL, created_at TEXT NOT NULL,
        image_file TEXT NOT NULL, view TEXT NOT NULL DEFAULT '', model_version TEXT NOT NULL DEFAULT '', scores_json TEXT NOT NULL,
        flags_json TEXT NOT NULL, gate_json TEXT NOT NULL DEFAULT '{}', heatmap_label TEXT NOT NULL DEFAULT '');
        INSERT INTO patients (pid, created_at) VALUES ('OLD-1', '2026-01-01T00:00:00');""")
    con.commit()
    con.close()
    oldzip = root / "oldver.zip"
    with zipfile.ZipFile(oldzip, "w") as zf:
        zf.writestr("manifest.json", json.dumps({"app": "Pulmonix", "format": 1, "created": "2026-01-01T00:00:00"}))
        zf.write(old, "pulmonix.db")
    tmp3, db3 = temp_env()
    backup.restore_backup(db3, oldzip, None)
    assert db3.patients_count("OLD-1") == 1
    with db3._conn() as c:
        assert "source" in {r["name"] for r in c.execute("PRAGMA table_info(analyses)")}


@check("clear_all: everything gone, files removed, numbering restarts")
def t_clear():
    tmp, db = temp_env()
    seed_demo(db, tmp.name)
    assert db.images_size() > 0
    before = db.path.stat().st_size
    db.clear_all()
    assert db.stats()["patients"] == 0 and db.stats()["analyses"] == 0
    assert list(db.images_dir.iterdir()) == [] and db.next_pid() == "PTR-0001"
    assert db.path.stat().st_size < before                       # compacted (VACUUM)
    pk = db.create_patient("NEW-1")
    assert pk == 1


@check("diagnostics: versions, missing files flagged, no patient data")
def t_diag():
    tmp, db = temp_env()
    seed_demo(db, tmp.name)
    rows = diagnostics.collect(db, None, model_dir(), "")
    d = {k: (v, lvl) for k, v, lvl in rows}
    assert d["PySide6"][1] == "ok" and d["Pillow"][1] == "ok" and d["NumPy"][1] == "ok"
    assert d["model_a_card.json"][1] == "ok" and d["model_a_config.json"][1] == "ok"
    assert d["model_a_weights.pt"][1] == "fail" and "missing" in d["model_a_weights.pt"][0]     # not in this repo copy
    assert d["gate_view_params.npz"][1] == "warn" and d["Data folder"][1] == "ok" and d["Database"][1] == "ok"
    assert d["AI model"][1] == "info"
    assert diagnostics.collect(db, FakeEngine(), model_dir(), "")[[r[0] for r in rows].index("AI model")][2] == "ok"
    assert [r for r in diagnostics.collect(db, None, model_dir(), "boom") if r[0] == "AI model"][0][2] == "fail"
    text = diagnostics.as_text(rows)
    assert "[FAIL] model_a_weights.pt" in text and "Rohan" not in text and "PTR-" not in text
    (db.path.parent / "error.log").write_text("x" * 2000)
    assert any(r[0] == "error.log" and r[2] == "warn" for r in diagnostics.collect(db, None, model_dir()))


@check("settings page: report fields, backup / restore / delete flows, model table, system check")
def t_page():
    from pulmonix.ui.main_window import MainWindow
    tmp, db = temp_env()
    ids = seed_demo(db, tmp.name)
    win = MainWindow(db, engine_loader=FakeEngine)
    win.show()
    assert wait_until(app, lambda: win.engine is not None)
    assert win.persist_window is False
    win.show_page("settings")
    sp = win.pages["settings"]
    # report fields
    sp.f_inst.setText("Page Test College")
    sp.f_inst.editingFinished.emit()
    sp.c_name.setChecked(False)
    assert win.settings.get("institution") == "Page Test College" and win.settings.get("report_include_name") is False
    assert AppSettings(win.settings.path).get("institution") == "Page Test College"
    assert win.settings.report_options()["include_name"] is False
    # reports page uses them
    win.show_page("reports")
    assert win.pages["reports"].get_options()["institution"] == "Page Test College"
    win.show_page("settings")
    # model table
    labels = {l.text() for l in sp.model_card.findChildren(type(sp.st_path))}
    assert "Atelectasis*" in labels and "Pneumothorax" in labels and "0.383" in labels
    # system check
    assert len(sp._rows) >= 14 and sp.sys_body.count() == len(sp._rows)
    sp.copy_diagnostics()
    clip = QApplication.clipboard().text()
    assert clip.startswith("Pulmonix diagnostics") and "Rohan" not in clip
    # backup
    out = Path(tmp.name) / "page_backup.zip"
    settings_mod.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(out), ""))
    sp.create_backup()
    assert out.exists() and "Backup saved: page_backup.zip" in sp.data_state.text()
    n_an, n_pt = db.stats()["analyses"], db.stats()["patients"]
    # delete all: cancelled first
    got = []
    win.pages["settings"].dataChanged.connect(lambda: got.append(1))
    settings_mod.confirm = lambda *a, **k: True
    settings_mod.QInputDialog.getText = staticmethod(lambda *a, **k: ("nope", True))
    sp.delete_all()
    assert db.stats()["analyses"] == n_an and "Nothing was deleted" in sp.data_state.text() and not got
    settings_mod.confirm = lambda *a, **k: False
    sp.delete_all()
    assert db.stats()["analyses"] == n_an
    settings_mod.confirm = lambda *a, **k: True
    settings_mod.QInputDialog.getText = staticmethod(lambda *a, **k: ("DELETE", True))
    sp.delete_all()
    assert db.stats()["analyses"] == 0 and got == [1]
    assert win.pages["history"].records == [] and win.pages["patients"].records == []      # other pages reloaded
    assert win.pages["dashboard"] is not None
    # restore
    settings_mod.QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (str(out), ""))
    sp.restore_backup()
    assert db.stats() == {**db.stats(), "analyses": n_an, "patients": n_pt} and got == [1, 1]
    assert "Restored" in sp.data_state.text() and len(win.pages["history"].records) == 10
    assert (db.path.parent / "backups").exists()
    # restoring garbage shows a warning, nothing changes
    junk = Path(tmp.name) / "junk.zip"
    junk.write_text("not a zip")
    shown = []
    settings_mod.QMessageBox.warning = staticmethod(lambda *a, **k: shown.append(a[2]))
    settings_mod.QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (str(junk), ""))
    sp.restore_backup()
    assert shown and db.stats()["analyses"] == n_an
    win.set_theme("light")
    win.show_page("settings")
    win.close()


for fn in (t_settings, t_report_opts, t_backup, t_backup_safety, t_clear, t_diag, t_page):
    fn()
bad = 0
for name, ok, err in RESULTS:
    print(("PASS  " if ok else "FAIL  ") + name)
    if not ok:
        bad += 1
        print(err)
print(f"\n{len(RESULTS) - bad}/{len(RESULTS)} passed")
sys.exit(1 if bad else 0)
