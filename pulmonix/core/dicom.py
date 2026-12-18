"""DICOM chest radiograph loading: pixel data -> 8-bit RGB picture the model and the viewer can use.

Steps: decode, first frame, rescale slope / intercept, display window (from the file, else automatic percentiles),
MONOCHROME1 inversion so air is dark and bone bright as in the training images, then RGB.
Only a few header fields are read; nothing is sent anywhere. Patient fields are returned so the person can choose
to use them, they are never applied automatically.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image

DICOM_EXTS = (".dcm", ".dicom", ".dic")
CHEST_PARTS = {"CHEST", "THORAX", "LUNG", "LUNGS", "THORACIC", "CHESTABDOMEN", "CHEST_ABDOMEN"}
LATERAL_VIEWS = {"LL", "RL", "LAT", "LATERAL", "LLD", "RLD"}


class DicomError(Exception):
    """A problem that can be shown to the person as-is."""


@dataclass
class DicomImage:
    pil: Image.Image
    meta: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)   # things that may make the result unreliable
    infos: list = field(default_factory=list)      # what was done to the image


def is_dicom(path) -> bool:
    """Known DICOM extension, or the 'DICM' marker at byte 128 (files without an extension)."""
    p = Path(path)
    if p.suffix.lower() in DICOM_EXTS:
        return True
    try:
        with open(p, "rb") as fh:
            fh.seek(128)
            return fh.read(4) == b"DICM"
    except OSError:
        return False


def source_label(meta: dict) -> str:
    extra = ", ".join(x for x in (meta.get("modality", ""), meta.get("view_position", "")) if x)
    return f"DICOM ({extra})" if extra else "DICOM"


# ------------------------------------------------------------------------------ header helpers
def _first(value, default=None):
    if value is None:
        return default
    try:
        if not isinstance(value, (str, bytes)) and hasattr(value, "__iter__"):
            value = list(value)[0]
        return float(value)
    except (TypeError, ValueError, IndexError):
        return default


def _text(ds, name: str) -> str:
    v = ds.get(name, "")
    return "" if v is None else str(v).strip()


def _patient_name(raw: str) -> str:
    parts = [p.strip() for p in raw.split("^")]
    family, given = (parts + ["", ""])[:2]
    return " ".join(x for x in (given, family) if x)


def _age_years(ds) -> int | None:
    m = re.fullmatch(r"(\d{1,3})([DWMY])", _text(ds, "PatientAge").upper())
    if m:
        n, unit = int(m.group(1)), m.group(2)
        return n if unit == "Y" else 0
    try:
        born = datetime.strptime(_text(ds, "PatientBirthDate")[:8], "%Y%m%d")
        seen = datetime.strptime((_text(ds, "StudyDate") or _text(ds, "AcquisitionDate"))[:8], "%Y%m%d")
        years = seen.year - born.year - ((seen.month, seen.day) < (born.month, born.day))
        return years if 0 <= years <= 120 else None
    except ValueError:
        return None


def _meta(ds, frames: int, photometric: str) -> dict:
    sex = {"M": "Male", "F": "Female", "O": "Other"}.get(_text(ds, "PatientSex").upper(), "")
    return {
        "modality": _text(ds, "Modality").upper(), "view_position": _text(ds, "ViewPosition").upper(),
        "body_part": _text(ds, "BodyPartExamined").upper(), "patient_id": _text(ds, "PatientID"),
        "patient_name": _patient_name(_text(ds, "PatientName")), "age": _age_years(ds), "sex": sex,
        "frames": frames, "photometric": photometric,
    }


# ------------------------------------------------------------------------------ pixel handling
def _to_u8_percentile(x: np.ndarray) -> np.ndarray:
    lo, hi = np.percentile(x, [0.5, 99.5])
    if hi <= lo:
        lo, hi = float(x.min()), float(x.max())
    if hi <= lo:
        return np.zeros(x.shape, np.uint8)
    return (np.clip((x - lo) / (hi - lo), 0, 1) * 255 + 0.5).astype(np.uint8)


def _window_to_u8(ds, x: np.ndarray) -> tuple[np.ndarray, str]:
    """Display window from the file when it is usable, otherwise percentile stretch. Returns (uint8, 'file'|'auto')."""
    c, w = _first(ds.get("WindowCenter")), _first(ds.get("WindowWidth"))
    if c is not None and w is not None and w >= 1:
        lo, hi = c - w / 2.0, c + w / 2.0
        inside = float(((x > lo) & (x < hi)).mean())
        if inside >= 0.05:                      # a window that misses the data would give a blank picture
            return (np.clip((x - lo) / (hi - lo), 0, 1) * 255 + 0.5).astype(np.uint8), "file"
    return _to_u8_percentile(x), "auto"


def load_dicom(path) -> DicomImage:
    import pydicom

    try:
        ds = pydicom.dcmread(str(path), force=True)
    except Exception as exc:  # noqa: BLE001
        raise DicomError(f"This file could not be read as DICOM ({type(exc).__name__}).") from exc
    if "PixelData" not in ds:
        raise DicomError("This file does not contain DICOM image data (no pixel data found).")
    photometric = _text(ds, "PhotometricInterpretation").upper() or "MONOCHROME2"
    if photometric in ("PALETTE COLOR", "ARGB", "CMYK"):
        raise DicomError(f"DICOM images with photometric interpretation {photometric} are not supported.")
    try:
        arr = np.asarray(ds.pixel_array)
    except Exception as exc:  # noqa: BLE001
        raise DicomError("The image data in this DICOM file could not be decoded "
                         f"({type(exc).__name__}). Compressed files may need extra decoder packages.") from exc

    frames = int(_first(ds.get("NumberOfFrames"), 1) or 1)
    rgb = int(_first(ds.get("SamplesPerPixel"), 1) or 1) == 3
    infos, warnings = [], []
    if frames > 1:
        arr = arr[0]
        warnings.append(f"This DICOM file has {frames} frames. Only the first frame is analysed.")

    if rgb:
        if photometric.startswith("YBR"):
            from pydicom.pixels import convert_color_space
            arr = convert_color_space(arr, photometric, "RGB")
        img8 = arr if arr.dtype == np.uint8 else _to_u8_percentile(arr.astype(np.float32))
        pil = Image.fromarray(np.ascontiguousarray(img8[..., :3]), "RGB")
        window = "none"
        warnings.append("This is a colour DICOM image (often a screen capture), not a standard digital radiograph.")
    else:
        if arr.ndim != 2:
            raise DicomError("Unexpected image shape in this DICOM file.")
        x = arr.astype(np.float32) * float(_first(ds.get("RescaleSlope"), 1.0)) + float(_first(ds.get("RescaleIntercept"), 0.0))
        u8, window = _window_to_u8(ds, x)
        shape = _text(ds, "PresentationLUTShape").upper()
        if photometric == "MONOCHROME1" or (photometric == "MONOCHROME2" and shape == "INVERSE"):
            u8 = 255 - u8
            infos.append("The image was stored inverted (white = air); it was flipped so air appears dark, as the model expects.")
        pil = Image.fromarray(u8).convert("RGB")

    meta = _meta(ds, frames, photometric)
    meta["window"] = window
    if meta["modality"] and meta["modality"] not in ("CR", "DX"):
        warnings.append(f"Modality is {meta['modality']}. This model was trained on chest radiographs (CR / DX).")
    if meta["body_part"] and meta["body_part"].replace(" ", "") not in CHEST_PARTS:
        warnings.append(f"Body part is listed as {meta['body_part'].title()}, not chest.")
    if meta["view_position"] in LATERAL_VIEWS:
        warnings.append(f"The file marks this as a lateral view ({meta['view_position']}). The model was validated on frontal views.")
    return DicomImage(pil, meta, warnings, infos)
