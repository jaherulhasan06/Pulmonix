"""Check the model + gate files on this computer without opening the app.

    python tools/smoke_test.py path/to/chest_xray.jpg [more images...]

Prints the image-check result (pass / warn / reject, view) and the six finding scores.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image, ImageOps  # noqa: E402

from pulmonix.core.engine import InferenceEngine  # noqa: E402
from pulmonix.paths import model_dir  # noqa: E402


def main(paths):
    engine = InferenceEngine(model_dir())
    print(f"Model: {engine.version} | gate installed: {engine.gate is not None}")
    if engine.gate:
        print(f"Gate thresholds: pass <= {engine.gate['pass']:.0f}, reject > {engine.gate['reject']:.0f}")
    for p in paths:
        img = ImageOps.exif_transpose(Image.open(p)).convert("RGB")
        a = engine.analyze(img)
        g = a.gate
        score = f"{g.score:.0f}" if g.score is not None else "n/a"
        lat = f"{g.lateral_prob:.3f}" if g.lateral_prob is not None else "n/a"
        print(f"\n{p}\n  gate: {g.status} (score {score}, lateral prob {lat})")
        for n in g.notes:
            print("   note:", n)
        for lab in a.labels:
            mark = "FLAGGED" if a.flags[lab] else "-"
            print(f"  {lab:17s} {a.scores[lab]:.3f}  (threshold {a.thresholds[lab]:.3f})  {mark}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1:])
