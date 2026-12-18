"""Seed demo data (synthetic images) into a temporary folder and save offscreen screenshots of every page.

    python tools/demo_screenshots.py [output_folder]

Uses a test double for the model, so it needs neither torch nor the weights. Your real data is never touched.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tests"))
from support import FakeEngine, make_dicom, pump, seed_demo, temp_env, wait_until  # noqa: E402

from PySide6.QtWidgets import QApplication  # noqa: E402

from pulmonix.ui.main_window import MainWindow  # noqa: E402
from pulmonix.ui.pages.patients import PatientDialog  # noqa: E402
from pulmonix.ui.theme import THEME  # noqa: E402


def main(out: Path):
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    tmp, db = temp_env()
    ids = seed_demo(db, tmp.name)
    win = MainWindow(db, engine_loader=FakeEngine)
    win.resize(1420, 860)
    win.show()
    wait_until(app, lambda: win.engine is not None)
    win.settings.set("institution", "Pulmonix")
    win.settings.set("unit", "Imaging Center")
    win.settings.set("prepared_by", "Project team")
    for k, v in (("phone", "+91 98765 43210  |  +91 22 4012 3456"), ("email", "info@pulmoniximaging.com"), ("website", "www.pulmoniximaging.com"),
                 ("address", "Suite 101-106, Medilink Tower, Healthpark Road, Andheri (E), Mumbai - 400069, India"),
                 ("services", "Digital X-Ray | CT | MRI | Ultrasound | DEXA"), ("sig_tech", "A. Kumar, B.Sc. (RT)"),
                 ("sig_rad", "Dr. R. Shah, MD (Radiology)"), ("sig_cons", "Dr. S. Rao, DM (Radiology)")):
        win.settings.set(k, v)

    def shot(name):
        pump(app, 0.25)
        win.grab().save(str(out / f"{THEME.mode}_{name}.png"))

    for mode in ("dark", "light"):
        win.set_theme(mode)
        win.show_page("dashboard"); shot("1_dashboard")
        win.show_page("history"); shot("2_history")
        hist = win.pages["history"]
        hist.chips["flagged"].click(); hist.search.setText("edema"); hist.apply_filters(); shot("3_history_filtered")
        hist.search.setText(""); hist.chips["all"].click(); hist.apply_filters()
        win.show_page("patients"); shot("4_patients")
        dlg = PatientDialog(db, win); dlg.name.setText("Demo Person"); dlg.age.setValue(34); dlg.phone.setText("+91 90000 11111"); dlg.show(); pump(app, 0.2)
        dlg.grab().save(str(out / f"{mode}_5_add_patient.png")); dlg.close()
        win.open_saved(ids[0]); wait_until(app, lambda: win.pages["new"].results.selected in win.pages["new"].results.cams)
        shot("6_reopened_analysis")
        win.new_for_patient(db.get_analysis(ids[0])["patient_id"]); shot("7_new_for_patient")
        win.show_page("settings"); shot("8_settings")
        db.update_report_text(ids[0], "Cardiomediastinal silhouette appears enlarged.\nPatchy opacity in the right lower zone.\nCostophrenic angles are sharp bilaterally.",
                              "Findings as above; correlation with the AI scores is advised.", "Clinical correlation advised.", "")
        with db._conn() as c:
            c.execute("UPDATE analyses SET ref_physician='Dr. A. Mehta, MD', appointment_id='AP202501234' WHERE id=?", (ids[0],))
        win.open_report(ids[0]); shot("9_reports")
        from pulmonix.ui.pages.reports import ReportPreviewDialog
        pv = ReportPreviewDialog(win.pages["reports"]._data(), win); pv.resize(980, 880); pv.show(); pump(app, 0.5)
        pv.grab().save(str(out / f"{mode}_12_report_preview.png")); pv.close()
        win.show_page("new"); it = win.pages["new"].intake; it.reset()
        it.name.setText("Sample Patient"); it.age.setValue(28); it.phone.setText("+91 98765 43210"); it.ref.setText("Dr. A. Mehta, MD"); it.appt.setText("AP202501234")
        shot("11_new_analysis_form")
        it.load(make_dicom(Path(tmp.name) / "demo_lateral.dcm", seed=3, photometric="MONOCHROME1", view="LL")); shot("10_dicom_loaded")
        it.reset()
    win.close()
    print("saved to", out)


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path("screenshots"))
