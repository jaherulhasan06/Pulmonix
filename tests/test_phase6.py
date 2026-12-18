"""Checks for Phase 6 (build tooling and the --selftest mode).   python tests/test_phase6.py

The real PyInstaller build and the packaged .exe cannot be exercised here; this tests everything around them.
"""
import json
import os
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

from support import FakeEngine, ROOT, make_xray  # noqa: E402

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication(sys.argv)
RESULTS = []
sys.path.insert(0, str(ROOT / "tools"))


def check(name):
    def deco(fn):
        def run():
            try:
                fn()
                RESULTS.append((name, True, ""))
            except Exception:  # noqa: BLE001
                RESULTS.append((name, False, traceback.format_exc()))
        return run
    return deco


@check("selftest: every step passes with a model stand-in; reports written; failures give exit code 1")
def t_selftest():
    import pulmonix.core.engine as eng_mod
    from pulmonix import selftest
    real = eng_mod.InferenceEngine
    eng_mod.InferenceEngine = lambda d: FakeEngine()
    try:
        td = Path(tempfile.mkdtemp())
        img = make_xray(td / "case.png", seed=3)
        # model files check uses the real model folder (weights are not in this copy of the project)
        t = selftest.SelfTest([img])
        t.model_files = lambda: "skipped here"
        ok = t.run()
        assert ok, t.text(ok)
        names = [r[1] for r in t.results]
        assert len(names) == 11 and all(r[0] == "PASS" for r in t.results)
        assert img in t.image_scores and set(t.image_scores[img]["scores"]) and t.image_scores[img]["gate"] in ("pass", "warn", "reject")
        # a failing engine load makes dependent steps SKIP and the run fail
        eng_mod.InferenceEngine = lambda d: (_ for _ in ()).throw(RuntimeError("weights corrupt"))
        t2 = selftest.SelfTest([])
        assert t2.run() is False
        st = {r[1]: r[0] for r in t2.results}
        assert st["Model loads; thresholds equal the locked values"] == "FAIL" and st["Grad-CAM"] == "SKIP"
        assert st["DICOM decoding"] == "PASS" and st["SVG icons"] == "PASS"
        rc = selftest.run([], td / "out")
        assert rc == 1 and (td / "out" / "selftest.txt").exists()
        data = json.loads((td / "out" / "selftest.json").read_text())
        assert data["ok"] is False and len(data["checks"]) == 10
    finally:
        eng_mod.InferenceEngine = real


@check("selftest: a threshold that differs from the locked value is caught")
def t_threshold():
    import pulmonix.core.engine as eng_mod
    from pulmonix import selftest
    real = eng_mod.InferenceEngine

    def bad(_):
        e = FakeEngine()
        e.thresholds["Edema"] = 0.5
        return e
    eng_mod.InferenceEngine = bad
    try:
        t = selftest.SelfTest([])
        t.step("load", t.load_engine)
        assert t.results[0][0] == "FAIL" and "locked value" in t.results[0][3]
    finally:
        eng_mod.InferenceEngine = real


@check("parity check: matching and mismatching scores")
def t_parity():
    import build
    from pulmonix import selftest
    scores = {"Edema": 0.5, "Atelectasis": 0.25}
    entry = {"gate": "pass", "scores": scores, "flags": {"Edema": False, "Atelectasis": False}}

    class Stub:
        def __init__(self, images):
            self.image_scores = {str(p): entry for p in images}

        def load_engine(self):
            pass

        def real_images(self):
            pass
    real = selftest.SelfTest
    selftest.SelfTest = Stub
    try:
        same = {"images": {"/x/a.png": {**entry}}}
        assert build.parity(["/x/a.png"], same) is True
        drift = {"images": {"/x/a.png": {**entry, "scores": {"Edema": 0.5001, "Atelectasis": 0.25}}}}
        assert build.parity(["/x/a.png"], drift) is False
        flip = {"images": {"/x/a.png": {**entry, "flags": {"Edema": True, "Atelectasis": False}}}}
        assert build.parity(["/x/a.png"], flip) is False
        assert build.parity(["/x/a.png"], {"images": {}}) is False
    finally:
        selftest.SelfTest = real


@check("build tooling: environment check, version resource, spec sanity")
def t_build():
    import build
    import make_version_info
    errors, warnings = build.check_environment(allow_incomplete=True)
    assert errors == [] and isinstance(warnings, list)          # only warnings when incomplete builds are allowed
    errors, _ = build.check_environment(allow_incomplete=False)
    assert any("model_a_weights.pt" in e for e in errors)         # weights are not in this copy -> build refuses
    make_version_info.main()
    txt = (ROOT / "build" / "version_info.txt").read_text()
    assert "filevers=(1, 0, 0, 0)" in txt and "Pulmonix.exe" in txt
    spec = (ROOT / "Pulmonix.spec").read_text()
    compile(spec, "Pulmonix.spec", "exec")                         # valid Python
    for needle in ('"model"', "Pulmonix_debug" if False else "_debug", "upx=False", "collect_submodules(\"pydicom\")",
                   "PULMONIX_ALLOW_INCOMPLETE", "console"):
        assert needle in spec, needle
    assert (ROOT / "assets" / "pulmonix.ico").stat().st_size > 5000
    assert "pydicom" in (ROOT / "requirements-build.txt").read_text()
    bat = (ROOT / "build_windows.bat").read_text()
    assert "py -3.12" in bat and "download.pytorch.org/whl/cpu" in bat and "tools\\build.py" in bat


@check("main.py: --selftest runs without a window; a missing console does not crash start-up")
def t_main():
    td = Path(tempfile.mkdtemp())
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    res = subprocess.run([sys.executable, str(ROOT / "main.py"), "--selftest", "--out", str(td)], cwd=ROOT, env=env,
                         capture_output=True, text=True, timeout=300)
    txt = (td / "selftest.txt").read_text()
    assert "self-test" in txt and "[PASS] DICOM decoding" in txt and "RESULT:" in txt
    assert res.returncode == (0 if "ALL CHECKS PASSED" in txt else 1)
    sys.argv = ["main.py"]
    import importlib
    main = importlib.import_module("main")
    saved = sys.stdout, sys.stderr
    sys.stdout = sys.stderr = None
    try:
        main._prepare_process()
        assert sys.stdout is not None and sys.stderr is not None
        print("harmless")
        print("harmless", file=sys.stderr)
    finally:
        sys.stdout, sys.stderr = saved


for fn in (t_selftest, t_threshold, t_parity, t_build, t_main):
    fn()
bad = 0
for name, ok, err in RESULTS:
    print(("PASS  " if ok else "FAIL  ") + name)
    if not ok:
        bad += 1
        print(err)
print(f"\n{len(RESULTS) - bad}/{len(RESULTS)} passed")
sys.exit(1 if bad else 0)
