"""Small numpy colormap + overlay helpers (avoids shipping matplotlib in the .exe)."""
import numpy as np
from PIL import Image


def jet(x) -> np.ndarray:
    x = np.clip(np.asarray(x, dtype=np.float32), 0.0, 1.0)
    r = np.clip(1.5 - np.abs(4 * x - 3), 0, 1)
    g = np.clip(1.5 - np.abs(4 * x - 2), 0, 1)
    b = np.clip(1.5 - np.abs(4 * x - 1), 0, 1)
    return (np.stack([r, g, b], axis=-1) * 255).astype(np.uint8)


def resize_cam(cam: np.ndarray, width: int, height: int) -> np.ndarray:
    u8 = (np.clip(cam, 0, 1) * 255).astype(np.uint8)
    return np.asarray(Image.fromarray(u8).resize((width, height), Image.BILINEAR)).astype(np.float32) / 255.0


def blend(base_rgb: np.ndarray, cam: np.ndarray, alpha: float) -> np.ndarray:
    """base_rgb: uint8 HxWx3, cam: float HxW in [0,1] (any size). Returns uint8 HxWx3."""
    h, w = base_rgb.shape[:2]
    heat = jet(resize_cam(cam, w, h)).astype(np.float32)
    out = (1.0 - alpha) * base_rgb.astype(np.float32) + alpha * heat
    return np.clip(out, 0, 255).astype(np.uint8)
