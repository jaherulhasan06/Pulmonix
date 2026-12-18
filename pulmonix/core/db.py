"""Local SQLite storage for patients and saved analyses."""
from __future__ import annotations

import json
import shutil
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from .constants import FINDINGS

SCHEMA = """
CREATE TABLE IF NOT EXISTS patients (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pid TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    age INTEGER,
    sex TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS analyses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    image_file TEXT NOT NULL,
    view TEXT NOT NULL DEFAULT '',
    model_version TEXT NOT NULL DEFAULT '',
    scores_json TEXT NOT NULL,
    flags_json TEXT NOT NULL,
    gate_json TEXT NOT NULL DEFAULT '{}',
    heatmap_label TEXT NOT NULL DEFAULT '',
    heatmap_file TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    ref_physician TEXT NOT NULL DEFAULT '',
    appointment_id TEXT NOT NULL DEFAULT '',
    rep_findings TEXT NOT NULL DEFAULT '',
    rep_impression TEXT NOT NULL DEFAULT '',
    rep_advice TEXT NOT NULL DEFAULT '',
    rep_review TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_analyses_created ON analyses(created_at);
CREATE INDEX IF NOT EXISTS idx_analyses_patient ON analyses(patient_id);
"""

RANGES = {"All time": None, "Last 7 days": 7, "Last 30 days": 30, "Last 12 months": 365}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def since_for(range_name: str):
    days = RANGES.get(range_name)
    return (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds") if days else None


class DuplicatePatient(ValueError):
    pass


class Database:
    def __init__(self, path):
        self.path = Path(path)
        self.images_dir = self.path.parent / "images"
        self.images_dir.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.executescript(SCHEMA)
            cols = {r["name"] for r in c.execute("PRAGMA table_info(analyses)")}
            for col in ("heatmap_file", "source", "ref_physician", "appointment_id", "rep_findings", "rep_impression",
                        "rep_advice", "rep_review"):  # databases created by earlier phases
                if col not in cols:
                    c.execute(f"ALTER TABLE analyses ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def image_path(self, file_name: str) -> Path:
        return self.images_dir / file_name

    def _remove_files(self, *names):
        for n in names:
            if n:
                try:
                    self.image_path(n).unlink(missing_ok=True)
                except OSError:
                    pass

    # ---------------------------------------------------------------- patients
    def next_pid(self) -> str:
        with self._conn() as c:
            rows = c.execute("SELECT pid FROM patients WHERE pid LIKE 'PTR-%'").fetchall()
        nums = [int(r["pid"][4:]) for r in rows if r["pid"][4:].isdigit()]
        return f"PTR-{(max(nums) + 1) if nums else 1:04d}"

    def upsert_patient(self, pid: str, name: str = "", age=None, sex: str = "", notes: str = "", phone=None) -> int:
        """phone=None leaves an existing phone number untouched."""
        with self._conn() as c:
            row = c.execute("SELECT id FROM patients WHERE pid = ?", (pid,)).fetchone()
            if row:
                c.execute("UPDATE patients SET name=?, age=?, sex=?, notes=? WHERE id=?", (name, age, sex, notes, row["id"]))
                if phone is not None:
                    c.execute("UPDATE patients SET phone=? WHERE id=?", (phone, row["id"]))
                return row["id"]
            cur = c.execute("INSERT INTO patients (pid, name, age, sex, phone, notes, created_at) VALUES (?,?,?,?,?,?,?)",
                            (pid, name, age, sex, phone or "", notes, _now()))
            return cur.lastrowid

    def create_patient(self, pid, name="", age=None, sex="", phone="", notes="") -> int:
        with self._conn() as c:
            if c.execute("SELECT 1 FROM patients WHERE pid = ?", (pid,)).fetchone():
                raise DuplicatePatient(pid)
            cur = c.execute("INSERT INTO patients (pid, name, age, sex, phone, notes, created_at) VALUES (?,?,?,?,?,?,?)",
                            (pid, name, age, sex, phone, notes, _now()))
            return cur.lastrowid

    def update_patient(self, patient_id, name, age, sex, phone, notes):
        with self._conn() as c:
            c.execute("UPDATE patients SET name=?, age=?, sex=?, phone=?, notes=? WHERE id=?",
                      (name, age, sex, phone, notes, patient_id))

    def get_patient(self, patient_id) -> dict | None:
        with self._conn() as c:
            r = c.execute("SELECT * FROM patients WHERE id = ?", (patient_id,)).fetchone()
        return dict(r) if r else None

    def delete_patient(self, patient_id):
        with self._conn() as c:
            files = [(r["image_file"], r["heatmap_file"]) for r in
                     c.execute("SELECT image_file, heatmap_file FROM analyses WHERE patient_id = ?", (patient_id,))]
            c.execute("DELETE FROM patients WHERE id = ?", (patient_id,))
        for f in files:
            self._remove_files(*f)

    @staticmethod
    def _patient_where(search):
        if not search:
            return "", []
        like = f"%{search.lower()}%"
        return ("WHERE (lower(p.pid) LIKE ? OR lower(p.name) LIKE ? OR lower(p.phone) LIKE ?)", [like, like, like])

    def patients_count(self, search="") -> int:
        where, params = self._patient_where(search)
        with self._conn() as c:
            return c.execute(f"SELECT COUNT(*) FROM patients p {where}", params).fetchone()[0]

    def patients_list(self, search="", order="recent", limit=10, offset=0) -> list:
        where, params = self._patient_where(search)
        order_sql = {"recent": "COALESCE(MAX(a.created_at), p.created_at) DESC",
                     "name": "lower(p.name) ASC, p.pid ASC", "id": "p.pid ASC"}.get(order, "p.pid ASC")
        sql = (f"SELECT p.*, COUNT(a.id) AS n, MAX(a.created_at) AS last_at, "
               f"COALESCE(SUM(CASE WHEN a.flags_json LIKE '%true%' THEN 1 ELSE 0 END), 0) AS n_flagged "
               f"FROM patients p LEFT JOIN analyses a ON a.patient_id = p.id {where} "
               f"GROUP BY p.id ORDER BY {order_sql} LIMIT ? OFFSET ?")
        with self._conn() as c:
            return [dict(r) for r in c.execute(sql, params + [limit, offset])]

    # ---------------------------------------------------------------- analyses
    def save_analysis(self, patient_id: int, image_path: str, analysis, heatmap_label: str = "",
                      heatmap_rgb=None, pil_image=None, source: str = "", ref_physician: str = "",
                      appointment_id: str = "") -> int:
        """pil_image (e.g. a DICOM rendition) is stored as PNG instead of copying image_path, so the saved
        record never holds the original DICOM header."""
        if pil_image is not None:
            dest = self.images_dir / f"{uuid.uuid4().hex}.png"
            pil_image.convert("RGB").save(dest)
        else:
            src = Path(image_path)
            dest = self.images_dir / f"{uuid.uuid4().hex}{src.suffix.lower() or '.png'}"
            shutil.copy2(src, dest)
        heat_name = ""
        if heatmap_rgb is not None:
            from PIL import Image
            heat_name = f"{uuid.uuid4().hex}_cam.png"
            Image.fromarray(heatmap_rgb).save(self.images_dir / heat_name)
        view = "lateral" if analysis.gate.is_lateral else "frontal"
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO analyses (patient_id, created_at, image_file, view, model_version, scores_json, "
                "flags_json, gate_json, heatmap_label, heatmap_file, source, ref_physician, appointment_id) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (patient_id, _now(), dest.name, view, analysis.model_version,
                 json.dumps(analysis.scores), json.dumps(analysis.flags),
                 json.dumps(analysis.gate.to_dict()), heatmap_label, heat_name, source, ref_physician, appointment_id))
            return cur.lastrowid

    @staticmethod
    def _analysis_where(search, flagged, since, patient_id):
        clauses, params = [], []
        if search:
            s = search.lower()
            parts, params = ["lower(p.pid) LIKE ?", "lower(p.name) LIKE ?"], [f"%{s}%", f"%{s}%"]
            for lab in FINDINGS:
                if s in lab.lower():
                    parts.append("a.flags_json LIKE ?")
                    params.append(f'%"{lab}": true%')
            clauses.append("(" + " OR ".join(parts) + ")")
        if flagged is True:
            clauses.append("a.flags_json LIKE '%true%'")
        elif flagged is False:
            clauses.append("a.flags_json NOT LIKE '%true%'")
        if since:
            clauses.append("a.created_at >= ?")
            params.append(since)
        if patient_id:
            clauses.append("a.patient_id = ?")
            params.append(patient_id)
        return ("WHERE " + " AND ".join(clauses)) if clauses else "", params

    def analyses_counts(self, search="", since=None, patient_id=None) -> dict:
        out = {}
        for key, flag in (("all", None), ("flagged", True), ("none", False)):
            where, params = self._analysis_where(search, flag, since, patient_id)
            with self._conn() as c:
                out[key] = c.execute("SELECT COUNT(*) FROM analyses a JOIN patients p ON p.id = a.patient_id "
                                     + where, params).fetchone()[0]
        return out

    def analyses_list(self, search="", flagged=None, since=None, patient_id=None, limit=10, offset=0) -> list:
        where, params = self._analysis_where(search, flagged, since, patient_id)
        sql = ("SELECT a.id, a.created_at, a.image_file, a.heatmap_file, a.flags_json, a.scores_json, a.view, "
               "p.id AS patient_id, p.pid, p.name, p.age, p.sex FROM analyses a JOIN patients p ON p.id = a.patient_id "
               + where + " ORDER BY a.created_at DESC, a.id DESC LIMIT ? OFFSET ?")
        with self._conn() as c:
            rows = c.execute(sql, params + [limit, offset]).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["flags"] = json.loads(d.pop("flags_json"))
            d["scores"] = json.loads(d.pop("scores_json"))
            d["flagged"] = [k for k, v in d["flags"].items() if v]
            out.append(d)
        return out

    def get_analysis(self, analysis_id) -> dict | None:
        with self._conn() as c:
            r = c.execute("SELECT a.*, p.pid, p.name, p.age, p.sex, p.phone, p.notes AS patient_notes "
                          "FROM analyses a JOIN patients p ON p.id = a.patient_id WHERE a.id = ?",
                          (analysis_id,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["scores"], d["flags"] = json.loads(d.pop("scores_json")), json.loads(d.pop("flags_json"))
        d["gate"] = json.loads(d.pop("gate_json") or "{}")
        d["flagged"] = [k for k, v in d["flags"].items() if v]
        return d

    def update_report_text(self, analysis_id, findings="", impression="", advice="", review=""):
        """Text a clinician writes for the report (page 1 and the review box of page 2)."""
        with self._conn() as c:
            c.execute("UPDATE analyses SET rep_findings=?, rep_impression=?, rep_advice=?, rep_review=? WHERE id=?",
                      (findings, impression, advice, review, analysis_id))

    def analysis_position(self, analysis_id):
        """Zero-based index of an analysis in the unfiltered history list (newest first), or None."""
        with self._conn() as c:
            r = c.execute("SELECT created_at FROM analyses WHERE id = ?", (analysis_id,)).fetchone()
            if not r:
                return None
            return c.execute("SELECT COUNT(*) FROM analyses WHERE created_at > ? OR (created_at = ? AND id > ?)",
                             (r["created_at"], r["created_at"], analysis_id)).fetchone()[0]

    def images_size(self) -> int:
        """Total bytes used by saved images and heatmaps."""
        total = 0
        for f in self.images_dir.iterdir():
            try:
                total += f.stat().st_size
            except OSError:
                pass
        return total

    def clear_all(self):
        """Delete every patient, analysis and saved image, then compact the file so deleted rows are not recoverable."""
        with self._conn() as c:
            c.execute("DELETE FROM analyses")
            c.execute("DELETE FROM patients")
            c.execute("DELETE FROM sqlite_sequence WHERE name IN ('patients', 'analyses')")
        for f in self.images_dir.iterdir():
            if f.is_file():
                f.unlink(missing_ok=True)
        conn = sqlite3.connect(self.path, isolation_level=None)
        try:
            conn.execute("VACUUM")
        finally:
            conn.close()

    def delete_analysis(self, analysis_id):
        with self._conn() as c:
            r = c.execute("SELECT image_file, heatmap_file FROM analyses WHERE id = ?", (analysis_id,)).fetchone()
            c.execute("DELETE FROM analyses WHERE id = ?", (analysis_id,))
        if r:
            self._remove_files(r["image_file"], r["heatmap_file"])

    # ------------------------------------------------------------------- stats
    def stats(self) -> dict:
        week_ago = (datetime.now() - timedelta(days=7)).isoformat(timespec="seconds")
        with self._conn() as c:
            patients = c.execute("SELECT COUNT(*) FROM patients").fetchone()[0]
            analyses = c.execute("SELECT COUNT(*) FROM analyses").fetchone()[0]
            recent = c.execute("SELECT COUNT(*) FROM analyses WHERE created_at >= ?", (week_ago,)).fetchone()[0]
        return {"patients": patients, "analyses": analyses, "last7": recent}

    def recent(self, limit: int = 5) -> list:
        rows = self.analyses_list(limit=limit)
        return [{"id": r["id"], "created_at": r["created_at"], "image_file": r["image_file"], "pid": r["pid"],
                 "name": r["name"], "flagged": r["flagged"]} for r in rows]
