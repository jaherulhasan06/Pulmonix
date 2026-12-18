"""Inference engine: image check (gate + view), six finding scores, Grad-CAM.

Everything here is independent of the UI so it can be tested on its own.
"""
from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image

# Findings whose validation performance varied a lot across evaluation sets.
LOW_RELIABILITY = {
    "Atelectasis": "Lower reliability: performance varied across evaluation sets and the "
                   "flag fires more often than the other findings.",
}

MSG_REJECT = "This image does not appear to be a chest X-ray and cannot be analysed."
MSG_WARN = "This image differs from typical chest X-rays in the training data. Results may be unreliable."
MSG_LATERAL = "Lateral view detected. The model was validated on frontal views; results may be unreliable."
MSG_NO_GATE = "Image-type check is not installed (gate files missing); the image was not verified as a chest X-ray."


@dataclass
class GateResult:
    status: str                       # pass | warn | reject | unavailable
    score: float | None = None
    lateral_prob: float | None = None
    notes: list = field(default_factory=list)

    @property
    def blocked(self) -> bool:
        return self.status == "reject"

    @property
    def is_lateral(self) -> bool:
        return self.lateral_prob is not None and self.lateral_prob >= 0.5

    def to_dict(self) -> dict:
        return {"status": self.status, "score": self.score, "lateral_prob": self.lateral_prob, "notes": self.notes}


@dataclass
class Analysis:
    labels: list
    scores: dict
    thresholds: dict
    flags: dict
    gate: GateResult
    model_version: str

    def flagged(self) -> list:
        return [l for l in self.labels if self.flags[l]]


class InferenceEngine:
    def __init__(self, model_dir, device: str = "cpu"):
        import torch
        import torch.nn as nn
        import torch.nn.functional as F
        from torchvision import models, transforms

        self.torch, self.F = torch, F
        self._lock = threading.Lock()
        model_dir = Path(model_dir)
        self.cfg = json.loads((model_dir / "model_a_config.json").read_text(encoding="utf-8"))
        card = model_dir / "model_a_card.json"
        self.card = json.loads(card.read_text(encoding="utf-8")) if card.exists() else {}
        self.labels = list(self.cfg["labels"])
        self.thresholds = {l: float(self.cfg["thresholds"][l]) for l in self.labels}
        self.version = "Model A (DenseNet121, 6 findings)"

        torch.set_num_threads(max(1, min(4, os.cpu_count() or 1)))
        self.device = torch.device(device)
        net = models.densenet121(weights=None)
        net.classifier = nn.Linear(1024, len(self.labels))
        state = torch.load(model_dir / "model_a_weights.pt", map_location="cpu")
        net.load_state_dict(state, strict=True)
        self.model = net.to(self.device).eval()

        size = int(self.cfg["input_size"])
        self._tf = transforms.Compose([
            transforms.Resize((size, size)),
            transforms.ToTensor(),
            transforms.Normalize(self.cfg["mean"], self.cfg["std"]),
        ])

        self.gate = None
        gp = model_dir / "gate_view_params.npz"
        if gp.exists():
            z = np.load(gp)
            thr = float(z["gate_threshold"])
            self.gate = {
                "mu": z["gate_mu"].astype(np.float32),
                "prec": z["gate_prec"].astype(np.float32),
                "pass": thr,
                "reject": float(z["gate_reject_threshold"]) if "gate_reject_threshold" in z.files else 2 * thr,
                "w": z["view_w"].astype(np.float32),
                "b": float(z["view_b"]),
            }

    # ------------------------------------------------------------------ helpers
    def preprocess(self, pil: Image.Image):
        return self._tf(pil.convert("RGB")).unsqueeze(0).to(self.device)

    def _features(self, x):
        f = self.model.features(x)
        pooled = self.F.adaptive_avg_pool2d(self.F.relu(f), 1).flatten(1)
        return f, pooled

    def _assess(self, pooled: np.ndarray) -> GateResult:
        g = self.gate
        if g is None:
            return GateResult("unavailable", notes=[MSG_NO_GATE])
        d = pooled - g["mu"]
        score = float(d @ g["prec"] @ d)
        lateral = float(1.0 / (1.0 + np.exp(-(float(pooled @ g["w"]) + g["b"]))))
        notes = []
        if score > g["reject"]:
            return GateResult("reject", score, lateral, [MSG_REJECT])
        status = "pass"
        if score > g["pass"]:
            status = "warn"
            notes.append(MSG_WARN)
        if lateral >= 0.5:
            notes.append(MSG_LATERAL)
        return GateResult(status, score, lateral, notes)

    # --------------------------------------------------------------------- API
    def analyze(self, pil: Image.Image) -> Analysis:
        torch = self.torch
        x = self.preprocess(pil)
        with self._lock, torch.no_grad():
            _, pooled = self._features(x)
            probs = torch.sigmoid(self.model.classifier(pooled))[0].cpu().numpy()
        gate = self._assess(pooled[0].cpu().numpy())
        scores = {l: float(probs[i]) for i, l in enumerate(self.labels)}
        flags = {l: scores[l] >= self.thresholds[l] for l in self.labels}
        return Analysis(self.labels, scores, dict(self.thresholds), flags, gate, self.version)

    def gradcam(self, pil: Image.Image, label: str) -> np.ndarray:
        """Class-specific Grad-CAM at the last DenseNet feature map, returned as HxW floats in [0, 1]."""
        torch, F = self.torch, self.F
        j = self.labels.index(label)
        x = self.preprocess(pil)
        with self._lock, torch.enable_grad():
            f = self.model.features(x)
            pooled = F.adaptive_avg_pool2d(F.relu(f), 1).flatten(1)
            score = self.model.classifier(pooled)[0, j]
            grads = torch.autograd.grad(score, f)[0]
            weights = grads.mean(dim=(2, 3), keepdim=True)
            cam = F.relu((weights * f).sum(dim=1, keepdim=True))
            cam = F.interpolate(cam, size=x.shape[-2:], mode="bilinear", align_corners=False)[0, 0]
            cam = (cam - cam.min()) / (cam.max() - cam.min() + 1e-8)
        return cam.detach().cpu().numpy()
