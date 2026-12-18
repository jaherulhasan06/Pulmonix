"""Build the one-folder Windows app and check it.

    python tools/build.py [--image XRAY ...] [--zip] [--no-selftest] [--allow-incomplete]

1. checks the environment (Python, packages, model files)   2. makes the icon and version resource
3. runs PyInstaller with Pulmonix.spec                      4. runs the packaged app's --selftest
5. (--image) analyses the same images in this environment and in the package: the scores must match
6. (--zip) writes dist/Pulmonix_v<version>_<os>.zip
Exit code 0 = built and every check passed.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pulmonix.paths import APP_NAME, APP_VERSION  # noqa: E402

WIN = sys.platform == "win32"
EXE = APP_NAME + (".exe" if WIN else "")
EXE_DEBUG = APP_NAME + "_debug" + (".exe" if WIN else "")
MODEL = ROOT / "model"


def say(msg=""):
    print(msg, flush=True)


def have(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


def check_environment(allow_incomplete: bool):
    errors, warnings = [], []
    if sys.version_info[:2] != (3, 12):
        warnings.append(f"Python {sys.version.split()[0]} in use; the project was tested with Python 3.12.")
    for mod, pip in (("PySide6", "PySide6"), ("numpy", "numpy"), ("PIL", "pillow"), ("pydicom", "pydicom"),
                     ("segno", "segno"), ("PyInstaller", "pyinstaller")):
        if not have(mod):
            errors.append(f"Python package missing: {pip}")
    for mod in ("torch", "torchvision"):
        if not have(mod):
            (warnings if allow_incomplete else errors).append(f"Python package missing: {mod} (CPU build, see BUILD.md)")
    for name in ("model_a_weights.pt", "model_a_config.json"):
        if not (MODEL / name).exists():
            (warnings if allow_incomplete else errors).append(f"Missing model file: model/{name}")
    for name in ("model_a_card.json", "gate_view_params.npz"):
        if not (MODEL / name).exists():
            (warnings if allow_incomplete else errors).append(f"Missing model file: model/{name}")
    return errors, warnings


def run(cmd, **kw):
    say("> " + " ".join(str(c) for c in cmd))
    return subprocess.run([str(c) for c in cmd], cwd=ROOT, **kw)


def folder_size(p: Path) -> int:
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def parity(images, selftest_json, tol=1e-5) -> bool:
    """Same images through this environment's engine and through the package: scores must agree."""
    from pulmonix.selftest import SelfTest
    t = SelfTest(images)
    t.load_engine()
    t.real_images()
    ok = True
    say("\nParity check (this environment vs the packaged app):")
    for path, dev in t.image_scores.items():
        pkg = selftest_json.get("images", {}).get(path)
        if pkg is None:
            say(f"  {Path(path).name}: not analysed by the package")
            ok = False
            continue
        worst = max(abs(dev["scores"][k] - pkg["scores"][k]) for k in dev["scores"])
        same = dev["flags"] == pkg["flags"] and dev["gate"] == pkg["gate"]
        good = worst <= tol and same
        ok &= good
        say(f"  {Path(path).name}: max score difference {worst:.2e}, flags/gate {'same' if same else 'DIFFERENT'}  -> "
            + ("OK" if good else "MISMATCH"))
    return ok


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", action="append", default=[], help="X-ray (jpg/png/dcm) for the parity check; repeatable")
    ap.add_argument("--zip", action="store_true", help="also create a ZIP of the finished folder")
    ap.add_argument("--no-selftest", action="store_true")
    ap.add_argument("--allow-incomplete", action="store_true", help="build without torch / weights (UI testing only)")
    args = ap.parse_args()
    t0 = time.time()

    say(f"=== {APP_NAME} v{APP_VERSION} build ({sys.platform}) ===")
    errors, warnings = check_environment(args.allow_incomplete)
    for w in warnings:
        say("WARNING: " + w)
    if errors:
        say()
        for e in errors:
            say("ERROR: " + e)
        say("\nFix the problems above and run the build again (see BUILD.md).")
        return 1

    if not (ROOT / "assets" / "pulmonix.ico").exists():
        run([sys.executable, "tools/make_icon.py"], check=True)
    run([sys.executable, "tools/make_version_info.py"], check=True)
    shutil.rmtree(ROOT / "dist" / APP_NAME, ignore_errors=True)
    env = dict(os.environ)
    if args.allow_incomplete:
        env["PULMONIX_ALLOW_INCOMPLETE"] = "1"
    if run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "Pulmonix.spec"], env=env).returncode != 0:
        say("\nERROR: PyInstaller failed. Scroll up for the first error message.")
        return 1

    out = ROOT / "dist" / APP_NAME
    if not (out / EXE).exists() or not (out / EXE_DEBUG).exists():
        say(f"\nERROR: {EXE} was not produced in {out}")
        return 1
    if not args.allow_incomplete and not any(out.rglob("model_a_weights.pt")):
        say("\nERROR: model_a_weights.pt is not inside the packaged folder")
        return 1
    say(f"\nBuilt {out}  ({folder_size(out) / 1e6:.0f} MB, {sum(1 for _ in out.rglob('*') if _.is_file())} files)")

    ok = True
    if not args.no_selftest:
        say("\nRunning the packaged app's self-test (this loads the model; it can take a minute)...")
        tmp = Path(tempfile.mkdtemp(prefix="pmx_selftest_"))
        env = dict(os.environ)
        if not WIN and not env.get("DISPLAY"):
            env["QT_QPA_PLATFORM"] = "offscreen"
        images = [str(Path(p).resolve()) for p in args.image]
        try:
            res = subprocess.run([str(out / EXE_DEBUG), "--selftest", "--out", str(tmp), *images], cwd=out, env=env,
                                 timeout=900, capture_output=True, text=True)
        except subprocess.TimeoutExpired:
            say("ERROR: the self-test did not finish within 15 minutes.")
            return 1
        report = tmp / "selftest.txt"
        say(report.read_text(encoding="utf-8") if report.exists() else
            f"ERROR: the self-test produced no report.\n{res.stdout[-2000:]}\n{res.stderr[-2000:]}")
        data = json.loads((tmp / "selftest.json").read_text(encoding="utf-8")) if (tmp / "selftest.json").exists() else {}
        ok = bool(data.get("ok")) and res.returncode == 0
        if ok and images:
            ok = parity(images, data)

    if args.zip and (ok or args.allow_incomplete):
        zname = ROOT / "dist" / f"{APP_NAME}_v{APP_VERSION}_{'win64' if WIN else sys.platform}"
        say(f"\nCreating {zname.name}.zip ...")
        shutil.make_archive(str(zname), "zip", ROOT / "dist", APP_NAME)

    say(f"\nFinished in {time.time() - t0:.0f} s: " + ("EVERYTHING PASSED" if ok else "THERE WERE PROBLEMS (see above)"))
    say(f"Run the app:  {out / EXE}")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
