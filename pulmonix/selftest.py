"""Self-test for a packaged (or development) install.

    Pulmonix.exe --selftest [--out FOLDER] [image_or_dicom ...]

Checks, without opening a window, that everything the app needs works *inside the package*: model files and
thresholds, model loading, analysis and Grad-CAM, DICOM decoding, the database / backup, PDF creation, printing
support and the SVG icons. Results go to selftest.txt and selftest.json in FOLDER (default: the data folder), and
the exit code is 0 only if every check passed. Images given on the command line are analysed too, so the scores
can be compared with `python tools/smoke_test.py` (they must match).
"""
from __future__ import annotations

import json
import sys
import tempfile
import time
import traceback
from pathlib import Path

import numpy as np
from PIL import Image

from .core.constants import DEFAULT_THRESHOLDS, FINDINGS
from .paths import APP_NAME, APP_VERSION, data_dir, model_dir, resource_dir


def _synthetic_xray(size: int = 512) -> Image.Image:
    """Chest-like picture (two dark 'lungs', bright 'spine'). Not a real radiograph: only used to exercise the code."""
    rng = np.random.default_rng(1)
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    img = np.full((size, size), 0.55, np.float32)
    for cx in (0.31, 0.69):
        img -= 0.38 * np.exp(-(((xx / size - cx) / 0.15) ** 2 + ((yy / size - 0.5) / 0.30) ** 2) ** 2)
    img += 0.25 * np.exp(-((xx / size - 0.5) / 0.035) ** 2) + rng.normal(0, 0.02, img.shape)
    return Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8)).convert("RGB")


def _write_dicom(path: Path, pil: Image.Image):
    import pydicom
    from pydicom.dataset import FileDataset, FileMetaDataset
    from pydicom.uid import ExplicitVRLittleEndian, generate_uid

    arr = (np.asarray(pil.convert("L"), np.float32) / 255 * 4095).astype(np.uint16)
    meta = FileMetaDataset()
    meta.MediaStorageSOPClassUID = "1.2.840.10008.5.1.4.1.1.1.1"
    meta.MediaStorageSOPInstanceUID = generate_uid()
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    ds = FileDataset(str(path), {}, file_meta=meta, preamble=b"\0" * 128)
    ds.SOPClassUID, ds.SOPInstanceUID = meta.MediaStorageSOPClassUID, meta.MediaStorageSOPInstanceUID
    ds.Modality, ds.ViewPosition, ds.BodyPartExamined = "DX", "PA", "CHEST"
    ds.PhotometricInterpretation, ds.SamplesPerPixel = "MONOCHROME1", 1
    ds.Rows, ds.Columns = arr.shape
    ds.BitsAllocated, ds.BitsStored, ds.HighBit, ds.PixelRepresentation = 16, 12, 11, 0
    ds.PixelData = (4095 - arr).tobytes()
    ds["PixelData"].VR = "OW"
    ds.save_as(str(path))
    assert pydicom.__version__


class SelfTest:
    def __init__(self, images):
        self.images = [Path(p) for p in images]
        self.results: list = []          # (status, name, seconds, detail)
        self.engine = None
        self.analysis = None
        self.image_scores: dict = {}

    def step(self, name, fn, needs_engine=False):
        if needs_engine and self.engine is None:
            self.results.append(("SKIP", name, 0.0, "model did not load"))
            return
        t0 = time.time()
        try:
            detail = fn() or ""
            self.results.append(("PASS", name, time.time() - t0, str(detail)))
        except Exception:  # noqa: BLE001
            self.results.append(("FAIL", name, time.time() - t0, traceback.format_exc(limit=4)))

    # ------------------------------------------------------------------ checks
    def paths(self):
        frozen = bool(getattr(sys, "frozen", False))
        assert model_dir().is_dir(), f"model folder not found: {model_dir()}"
        return f"frozen={frozen}, resources={resource_dir()}, data={data_dir()}"

    def model_files(self):
        need = ("model_a_weights.pt", "model_a_config.json", "model_a_card.json", "gate_view_params.npz")
        missing = [n for n in need if not (model_dir() / n).exists()]
        assert not missing, "missing: " + ", ".join(missing)
        return ", ".join(f"{n} ({(model_dir() / n).stat().st_size / 1e6:.1f} MB)" for n in need)

    def load_engine(self):
        from .core.engine import InferenceEngine
        self.engine = InferenceEngine(model_dir())
        e = self.engine
        assert list(e.labels) == FINDINGS, f"labels differ: {e.labels}"
        for l in FINDINGS:
            assert abs(e.thresholds[l] - DEFAULT_THRESHOLDS[l]) < 1e-9, \
                f"threshold for {l} in model_a_config.json ({e.thresholds[l]}) differs from the locked value ({DEFAULT_THRESHOLDS[l]})"
        assert e.gate is not None, "image-check (gate) files were not loaded"
        return f"{e.version}; thresholds match the locked values; gate pass<={e.gate['pass']:.0f}, reject>{e.gate['reject']:.0f}"

    def analyze(self):
        a = self.engine.analyze(_synthetic_xray())
        self.analysis = a
        assert set(a.scores) == set(FINDINGS) and all(np.isfinite(v) and 0 <= v <= 1 for v in a.scores.values())
        return "gate=" + a.gate.status + ", scores " + ", ".join(f"{k[:4]}={v:.3f}" for k, v in a.scores.items())

    def gradcam(self):
        cam = self.engine.gradcam(_synthetic_xray(), "Edema")
        assert cam.ndim == 2 and np.isfinite(cam).all() and 0 <= cam.min() and cam.max() <= 1.0001
        return f"{cam.shape[0]}x{cam.shape[1]} map"

    def real_images(self):
        from PIL import ImageOps
        from .core.dicom import is_dicom, load_dicom
        lines = []
        for p in self.images:
            pil = load_dicom(p).pil if is_dicom(p) else ImageOps.exif_transpose(Image.open(p)).convert("RGB")
            a = self.engine.analyze(pil)
            self.image_scores[str(p)] = {"gate": a.gate.status, "scores": a.scores, "flags": a.flags}
            lines.append(f"{p.name}: gate={a.gate.status}, flagged={a.flagged() or 'none'}")
        return "; ".join(lines)

    def dicom(self):
        from .core.dicom import load_dicom
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "t.dcm"
            _write_dicom(f, _synthetic_xray(256))
            d = load_dicom(f)
        assert d.pil.size == (256, 256) and any("inverted" in i for i in d.infos)
        return "decoded 256x256, MONOCHROME1 inverted"

    def database_backup(self):
        from .core import backup
        from .core.db import Database
        from .core.engine import Analysis, GateResult
        with tempfile.TemporaryDirectory() as td:
            db = Database(Path(td) / "pulmonix.db")
            pk = db.upsert_patient("SELF-TEST", "", 40, "Female")
            scores = {l: 0.1 for l in FINDINGS}
            a = self.analysis or Analysis(list(FINDINGS), scores, dict(DEFAULT_THRESHOLDS), {l: False for l in FINDINGS},
                                         GateResult("pass", 100.0, 0.05, []), "self-test")
            img = Path(td) / "x.png"
            _synthetic_xray(128).save(img)
            aid = db.save_analysis(pk, str(img), a, "", None)
            self._db_for_report = (db, aid, Path(td))
            zp = Path(td) / "b.zip"
            m = backup.create_backup(db, zp)
            info = backup.inspect_backup(zp)
            assert info["analyses"] == 1 and m["patients"] == 1
            self._report_pdf(db, aid, Path(td))
        return "save, backup and inspect worked"

    def _report_pdf(self, db, aid, td):
        from .core import report
        out = td / "r.pdf"
        report.save_pdf(report.build_report_data(db, aid), out)
        b = out.read_bytes()
        assert b.startswith(b"%PDF") and len(b) > 15_000, f"PDF too small ({len(b)} bytes)"

    def printing(self):
        from PySide6.QtPrintSupport import QPrinter
        pr = QPrinter(QPrinter.HighResolution)
        assert pr.pageRect(pr.Unit.DevicePixel).width() > 0
        return "print support loaded"

    def icons(self):
        from .ui.icons import logo_pixmap, pixmap
        assert not logo_pixmap(64).isNull() and not pixmap("lungs", "#FFFFFF", 24).isNull(), "SVG rendering failed (QtSvg plugin?)"
        return "SVG icons render"

    def images_io(self):
        with tempfile.TemporaryDirectory() as td:
            for ext in ("png", "jpg", "bmp"):
                f = Path(td) / f"t.{ext}"
                _synthetic_xray(64).save(f)
                assert Image.open(f).size == (64, 64)
        return "PNG, JPEG, BMP read and write"

    # ------------------------------------------------------------------ run
    def run(self):
        self.step("Paths and bundled folders", self.paths)
        self.step("Model, config, card and gate files present", self.model_files)
        self.step("Model loads; thresholds equal the locked values", self.load_engine)
        self.step("Analysis on a synthetic image", self.analyze, True)
        self.step("Grad-CAM", self.gradcam, True)
        if self.images:
            self.step("Analysis of the images given on the command line", self.real_images, True)
        self.step("DICOM decoding", self.dicom)
        self.step("Database, backup and PDF report", self.database_backup)
        self.step("Print support", self.printing)
        self.step("SVG icons", self.icons)
        self.step("Image formats", self.images_io)
        return all(r[0] == "PASS" for r in self.results)

    def text(self, ok: bool) -> str:
        lines = [f"{APP_NAME} v{APP_VERSION} self-test   ({time.strftime('%Y-%m-%d %H:%M:%S')})",
                 f"Python {sys.version.split()[0]}, frozen={bool(getattr(sys, 'frozen', False))}", ""]
        for status, name, secs, detail in self.results:
            lines.append(f"[{status}] {name}  ({secs:.1f} s)")
            if detail:
                lines += ["       " + ln for ln in detail.rstrip().splitlines()]
        lines += ["", "RESULT: ALL CHECKS PASSED" if ok else "RESULT: SOME CHECKS FAILED"]
        return "\n".join(lines)


def run(images=(), out_dir=None) -> int:
    t = SelfTest(images)
    ok = t.run()
    out = Path(out_dir) if out_dir else data_dir() / "selftest"
    out.mkdir(parents=True, exist_ok=True)
    text = t.text(ok)
    (out / "selftest.txt").write_text(text, encoding="utf-8")
    (out / "selftest.json").write_text(json.dumps(
        {"ok": ok, "checks": [{"status": s, "name": n, "seconds": round(sec, 2), "detail": d} for s, n, sec, d in t.results],
         "images": t.image_scores}, indent=2), encoding="utf-8")
    try:
        print(text)
    except (OSError, ValueError):
        pass
    return 0 if ok else 1
