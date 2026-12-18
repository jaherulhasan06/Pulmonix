"""Helpers shared by the offscreen tests and the demo-screenshot tool.

FakeEngine mimics InferenceEngine (analyze / gradcam / thresholds / card) without torch or the weights, so the
UI can be exercised anywhere. The demo X-rays are SYNTHETIC pictures, not real radiographs.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PIL import Image, ImageFilter  # noqa: E402

from pulmonix.core.constants import DEFAULT_THRESHOLDS, FINDINGS  # noqa: E402
from pulmonix.core.engine import Analysis, GateResult  # noqa: E402


def make_xray(path, seed: int = 0, size: int = 640) -> str:
    """Synthetic chest-like grayscale picture (two dark 'lung' ellipses, bright 'spine', noise)."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    img = np.full((size, size), 0.55, np.float32)
    for cx in (0.31, 0.69):
        img -= 0.38 * np.exp(-(((xx / size - cx) / 0.15) ** 2 + ((yy / size - 0.5) / 0.30) ** 2) ** 2)
    img += 0.25 * np.exp(-((xx / size - 0.5) / 0.035) ** 2)
    img += 0.12 * np.exp(-(((xx / size - 0.5) / 0.22) ** 2 + ((yy / size - 0.72) / 0.12) ** 2))
    img += rng.normal(0, 0.025, img.shape)
    pic = Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(2))
    pic.save(path)
    return str(path)


def fake_cam(seed: int, size: int = 56) -> np.ndarray:
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32) / size
    cx, cy = rng.uniform(0.25, 0.75, 2)
    cam = np.exp(-(((xx - cx) / 0.18) ** 2 + ((yy - cy) / 0.22) ** 2))
    return (cam / cam.max()).astype(np.float32)


def make_analysis(scores: dict, lateral: float = 0.04, gate_status: str = "pass", gate_score: float = 310.0,
                  notes=None) -> Analysis:
    thr = dict(DEFAULT_THRESHOLDS)
    flags = {l: scores[l] >= thr[l] for l in FINDINGS}
    gate = GateResult(gate_status, gate_score, lateral, list(notes or []))
    return Analysis(list(FINDINGS), scores, thr, flags, gate, "Model A (DenseNet121, 6 findings)")


class FakeEngine:
    labels = list(FINDINGS)
    version = "Model A (DenseNet121, 6 findings) [test double]"
    cfg = {"input_size": 224}
    gate = {"pass": 465.0, "reject": 668.0}

    def __init__(self):
        self.thresholds = dict(DEFAULT_THRESHOLDS)
        card = ROOT / "model" / "model_a_card.json"
        self.card = json.loads(card.read_text(encoding="utf-8")) if card.exists() else {}
        self.cam_calls = 0

    def analyze(self, pil):
        h = int(hashlib.md5(np.asarray(pil.convert("L").resize((16, 16))).tobytes()).hexdigest()[:8], 16)
        rng = np.random.default_rng(h)
        scores = {l: float(rng.uniform(0.05, 0.99)) for l in FINDINGS}
        return make_analysis(scores)

    def gradcam(self, pil, label):
        self.cam_calls += 1
        return fake_cam(FINDINGS.index(label) + 1)


def pump(app, seconds: float = 0.05):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.005)


def wait_until(app, cond, timeout: float = 8.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def set_created(db, analysis_id: int, when: datetime):
    conn = sqlite3.connect(db.path)
    conn.execute("UPDATE analyses SET created_at = ? WHERE id = ?", (when.isoformat(timespec="seconds"), analysis_id))
    conn.commit()
    conn.close()


DEMO = [  # pid, name, age, sex, notes, [(days_ago, hour, {finding: score}, lateral)]
    ("PTR-0001", "Rohan Mehta", 58, "Male", "Persistent cough for three weeks, ex-smoker.",
     [(0, 10, {"Lung Opacity": .97, "Edema": .81, "Cardiomegaly": .90}, .03),
      (30, 9, {"Lung Opacity": .62, "Cardiomegaly": .88}, .04)]),
    ("PTR-0002", "Ananya Iyer", 34, "Female", "", [(0, 9, {}, .05)]),
    ("PTR-0003", "", 71, "Female", "Post-operative review. Shortness of breath on exertion.",
     [(1, 16, {"Pleural Effusion": .91, "Atelectasis": .97}, .06),
      (9, 11, {"Pleural Effusion": .83}, .04)]),
    ("PTR-0004", "Imran Qureshi", 45, "Male", "", [(2, 14, {}, .02)]),
    ("PTR-0005", "Meera Nair", 63, "Female", "Known heart failure, follow-up film.",
     [(3, 12, {"Cardiomegaly": .93, "Edema": .86, "Pleural Effusion": .81}, .03)]),
    ("PTR-0006", "", 29, "Male", "Chest pain after a fall.", [(5, 18, {"Pneumothorax": .72}, .05)]),
    ("PTR-0007", "Sunita Rao", 52, "Female", "", [(8, 10, {}, .04), (40, 15, {"Atelectasis": .98}, .04)]),
    ("PTR-0008", "Vikram Singh", 67, "Male", "Lateral film requested by referring physician.",
     [(12, 13, {"Lung Opacity": .96}, .86)]),
    ("PTR-0009", "Kavya Menon", 41, "Female", "", []),
]


def seed_demo(db, workdir) -> list:
    """Fill the database with demo patients / analyses. Returns the saved analysis ids, newest first."""
    from pulmonix.core.colormap import blend

    rng = np.random.default_rng(7)
    now = datetime.now()
    ids = []
    n = 0
    for pid, name, age, sex, notes, runs in DEMO:
        pk = db.upsert_patient(pid, name, age, sex, notes)
        for days_ago, hour, flagged, lat in runs:
            n += 1
            img = make_xray(Path(workdir) / f"demo_{n:02d}.png", seed=n)
            scores = {l: float(rng.uniform(0.04, 0.5) * DEFAULT_THRESHOLDS[l]) for l in FINDINGS}
            scores.update({k: v for k, v in flagged.items()})
            warn = lat >= 0.5
            a = make_analysis(scores, lateral=lat, gate_status="warn" if warn else "pass",
                              gate_score=520.0 if warn else float(rng.uniform(250, 420)),
                              notes=["Lateral view detected. The model was validated on frontal views; results may be unreliable."]
                              if warn else [])
            label = max(a.flagged() or FINDINGS, key=lambda l: scores[l] / DEFAULT_THRESHOLDS[l])
            heat = blend(np.asarray(Image.open(img).convert("RGB")), fake_cam(n), 0.55)
            aid = db.save_analysis(pk, img, a, label, heatmap_rgb=heat)
            set_created(db, aid, (now - timedelta(days=days_ago)).replace(hour=hour, minute=int(rng.integers(0, 59)),
                                                                           second=0, microsecond=0))
            ids.append(aid)
    return sorted(ids, key=lambda i: db.get_analysis(i)["created_at"], reverse=True)


_KEEP = []  # temp folders stay alive until the process ends (pages built earlier may still react to theme changes)


def temp_env():
    """Fresh data dir + Database. Returns (tmpdir object, db)."""
    from pulmonix.core.db import Database
    tmp = tempfile.TemporaryDirectory(prefix="pulmonix_test_")
    _KEEP.append(tmp)
    return tmp, Database(Path(tmp.name) / "pulmonix.db")


def make_dicom(path, seed: int = 0, size: int = 320, photometric: str = "MONOCHROME2", bits: int = 12,
               slope: float = 1.0, intercept: float = 0.0, window=None, modality: str = "DX", view: str = "PA",
               body: str = "CHEST", patient=("PID-77", "Doe^Jane", "058Y", "F"), frames: int = 1, rgb: bool = False,
               compress: bool = False, pixel: bool = True, presentation: str = "") -> str:
    """Write a synthetic DICOM chest-like image. MONOCHROME1 files store the picture inverted, as real ones do."""
    import pydicom
    from pydicom.dataset import FileDataset, FileMetaDataset
    from pydicom.uid import ExplicitVRLittleEndian, RLELossless, generate_uid

    src = make_xray(str(path) + ".src.png", seed=seed, size=size)
    base = np.asarray(Image.open(src).convert("L"), np.float64) / 255.0
    meta = FileMetaDataset()
    meta.MediaStorageSOPClassUID = "1.2.840.10008.5.1.4.1.1.1.1"
    meta.MediaStorageSOPInstanceUID = generate_uid()
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    ds = FileDataset(str(path), {}, file_meta=meta, preamble=b"\0" * 128)
    ds.SOPClassUID, ds.SOPInstanceUID = meta.MediaStorageSOPClassUID, meta.MediaStorageSOPInstanceUID
    ds.Modality, ds.BodyPartExamined, ds.ViewPosition = modality, body, view
    ds.PatientID, ds.PatientName, ds.PatientAge, ds.PatientSex = patient
    ds.PhotometricInterpretation = photometric
    ds.Rows, ds.Columns = base.shape
    ds.PixelRepresentation = 0
    if presentation:
        ds.PresentationLUTShape = presentation
    if rgb:
        arr = np.stack([base * 255] * 3, axis=-1).astype(np.uint8)
        ds.SamplesPerPixel, ds.PlanarConfiguration = 3, 0
        ds.PhotometricInterpretation = "RGB"
        ds.BitsAllocated = ds.BitsStored = 8
        ds.HighBit = 7
    else:
        maxv = 2 ** bits - 1
        value = base * maxv                                    # displayed brightness, 0..maxv
        if photometric == "MONOCHROME1":
            value = maxv - value
        arr = np.clip(np.round((value - intercept) / slope), 0, 65535).astype(np.uint16 if bits > 8 else np.uint8)
        ds.SamplesPerPixel = 1
        ds.BitsAllocated, ds.BitsStored, ds.HighBit = (16 if bits > 8 else 8), bits, bits - 1
        if slope != 1.0 or intercept != 0.0:
            ds.RescaleSlope, ds.RescaleIntercept = slope, intercept
        if window:
            ds.WindowCenter, ds.WindowWidth = window
    if frames > 1:
        arr = np.stack([arr] * frames)
        ds.NumberOfFrames = frames
    if pixel:
        ds.PixelData = arr.tobytes()
        ds["PixelData"].VR = "OW" if ds.BitsAllocated == 16 else "OB"
        if compress:
            ds.compress(RLELossless)
    ds.save_as(str(path))
    return str(path)
