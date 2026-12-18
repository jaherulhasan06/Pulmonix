"""Backup / restore of everything the app stores: database, saved images and settings, in one ZIP file.

Restore never uses extractall: only known file names are read, each into a fixed location, so a crafted ZIP
cannot write outside the data folder. The current data is saved to backups/pre-restore_*.zip first.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from ..paths import APP_NAME, APP_VERSION
from .db import Database

MANIFEST, DB_NAME, SETTINGS_NAME, IMG_PREFIX = "manifest.json", "pulmonix.db", "settings.json", "images/"
FORMAT = 1
REQUIRED_TABLES = {"patients", "analyses"}


class BackupError(Exception):
    """A problem that can be shown to the person as-is."""


def _safe_image_name(name: str) -> bool:
    base = name[len(IMG_PREFIX):]
    return (name.startswith(IMG_PREFIX) and base != "" and "/" not in base and "\\" not in base
            and not base.startswith(".") and ".." not in base and ":" not in base)


def _snapshot_db(src: Path, dest: Path):
    """Consistent copy of the live database (works while it is in use)."""
    s, d = sqlite3.connect(src), sqlite3.connect(dest)
    try:
        s.backup(d)
    finally:
        d.close()
        s.close()


def create_backup(db: Database, dest, settings_path=None) -> dict:
    dest = Path(dest)
    stats = db.stats()
    images = sorted(p for p in db.images_dir.iterdir() if p.is_file())
    manifest = {"app": APP_NAME, "app_version": APP_VERSION, "format": FORMAT,
                "created": datetime.now().isoformat(timespec="seconds"),
                "patients": stats["patients"], "analyses": stats["analyses"], "images": len(images)}
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_zip = dest.with_name(dest.name + ".part")
    with tempfile.TemporaryDirectory(prefix="pmx_bk_") as td:
        snap = Path(td) / DB_NAME
        _snapshot_db(db.path, snap)
        try:
            with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr(MANIFEST, json.dumps(manifest, indent=2))
                zf.write(snap, DB_NAME)
                for p in images:
                    zf.write(p, IMG_PREFIX + p.name, compress_type=zipfile.ZIP_STORED)   # already compressed
                if settings_path and Path(settings_path).exists():
                    zf.write(settings_path, SETTINGS_NAME)
            os.replace(tmp_zip, dest)
        finally:
            tmp_zip.unlink(missing_ok=True)
    manifest["size"] = dest.stat().st_size
    return manifest


def _check_db(path: Path) -> dict:
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise BackupError("The database inside this backup is damaged.")
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not REQUIRED_TABLES <= tables:
                raise BackupError("This backup does not contain Pulmonix data.")
            return {"patients": con.execute("SELECT COUNT(*) FROM patients").fetchone()[0],
                    "analyses": con.execute("SELECT COUNT(*) FROM analyses").fetchone()[0]}
        finally:
            con.close()
    except sqlite3.DatabaseError as exc:
        raise BackupError("The database inside this backup could not be read.") from exc


def inspect_backup(path) -> dict:
    """Validate a backup file and return its manifest (with counts taken from the database itself)."""
    path = Path(path)
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise BackupError("This is not a valid Pulmonix backup file.") from exc
    with zf:
        names = set(zf.namelist())
        if MANIFEST not in names or DB_NAME not in names:
            raise BackupError("This is not a Pulmonix backup (manifest or database missing).")
        try:
            manifest = json.loads(zf.read(MANIFEST))
        except ValueError as exc:
            raise BackupError("The backup manifest is unreadable.") from exc
        if manifest.get("app") != APP_NAME or int(manifest.get("format", 0)) > FORMAT:
            raise BackupError("This backup was made by an incompatible version of the app.")
        with tempfile.TemporaryDirectory(prefix="pmx_chk_") as td:
            probe = Path(td) / DB_NAME
            with zf.open(DB_NAME) as src, open(probe, "wb") as out:
                shutil.copyfileobj(src, out)
            counts = _check_db(probe)
        manifest.update(counts)
        manifest["images"] = sum(1 for n in names if _safe_image_name(n))
    manifest["size"] = path.stat().st_size
    return manifest


def restore_backup(db: Database, path, settings_path=None) -> dict:
    """Replace ALL current data with the backup. Returns the manifest plus 'safety_copy' (path of the old data)."""
    info = inspect_backup(path)
    root = db.path.parent
    safety = root / "backups" / f"pre-restore_{datetime.now():%Y%m%d_%H%M%S}.zip"
    create_backup(db, safety, settings_path)

    staging = root / ".restore_tmp"
    shutil.rmtree(staging, ignore_errors=True)
    (staging / "images").mkdir(parents=True)
    try:
        with zipfile.ZipFile(path) as zf:
            names = set(zf.namelist())
            with zf.open(DB_NAME) as src, open(staging / DB_NAME, "wb") as out:
                shutil.copyfileobj(src, out)
            for n in sorted(names):
                if _safe_image_name(n):
                    with zf.open(n) as src, open(staging / "images" / n[len(IMG_PREFIX):], "wb") as out:
                        shutil.copyfileobj(src, out)
            if SETTINGS_NAME in names and settings_path:
                with zf.open(SETTINGS_NAME) as src, open(staging / SETTINGS_NAME, "wb") as out:
                    shutil.copyfileobj(src, out)
        # swap in: images first, then the database, then settings
        for p in db.images_dir.iterdir():
            if p.is_file():
                p.unlink()
        for p in (staging / "images").iterdir():
            shutil.move(str(p), db.images_dir / p.name)
        os.replace(staging / DB_NAME, db.path)
        if (staging / SETTINGS_NAME).exists():
            os.replace(staging / SETTINGS_NAME, settings_path)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    Database(db.path)          # runs the schema upgrade for backups made by older versions
    info["safety_copy"] = str(safety)
    return info
