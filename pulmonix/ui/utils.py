from __future__ import annotations

from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap


def np_to_qimage(arr: np.ndarray) -> QImage:
    arr = np.ascontiguousarray(arr, dtype=np.uint8)
    h, w = arr.shape[:2]
    return QImage(arr.data, w, h, 3 * w, QImage.Format_RGB888).copy()


def pil_to_qimage(pil: Image.Image) -> QImage:
    return np_to_qimage(np.asarray(pil.convert("RGB")))


def display_copy(pil: Image.Image, max_side: int = 1400) -> Image.Image:
    """RGB copy limited to max_side so viewers and slider updates stay fast."""
    img = pil.convert("RGB")
    if max(img.size) > max_side:
        img.thumbnail((max_side, max_side), Image.LANCZOS)
    return img


def thumb_pixmap(path, size: int = 46) -> QPixmap:
    pm = QPixmap(str(path))
    if pm.isNull():
        pm = QPixmap(size, size)
        pm.fill(Qt.darkGray)
        return pm
    return pm.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation).copy(0, 0, size, size)


_THUMBS: dict = {}


def cached_thumb(path, size: int = 46) -> QPixmap:
    """thumb_pixmap with a small cache so paging through tables does not reload large X-rays."""
    p = Path(path)
    try:
        key = (str(p), p.stat().st_mtime_ns, size)
    except OSError:
        key = (str(p), 0, size)
    pm = _THUMBS.get(key)
    if pm is None:
        if len(_THUMBS) > 400:
            _THUMBS.clear()
        pm = _THUMBS[key] = thumb_pixmap(p, size)
    return pm


def fmt_bytes(n: int) -> str:
    return f"{n / 1e6:.1f} MB" if n >= 1e6 else f"{n / 1e3:.0f} KB"


def fmt_when(iso: str) -> str:
    try:
        t = datetime.fromisoformat(iso)
    except ValueError:
        return iso
    now = datetime.now()
    clock = t.strftime("%I:%M %p").lstrip("0")
    if t.date() == now.date():
        return f"Today, {clock}"
    if (now.date() - t.date()).days == 1:
        return f"Yesterday, {clock}"
    return f"{t.strftime('%d %b %Y')}, {clock}"


def human_size(path) -> str:
    n = Path(path).stat().st_size
    return f"{n / 1e6:.1f} MB" if n >= 1e6 else f"{n / 1e3:.0f} KB"
