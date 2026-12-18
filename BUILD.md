# Building the Windows app (one-folder .exe)

Result: `dist\Pulmonix\Pulmonix.exe` (no console window) and `Pulmonix_debug.exe` (same app with a console, for
troubleshooting). The folder is self-contained: copy or zip the **whole folder**, not just the .exe. CPU only.

## Before you start
* Windows 10/11 64-bit, **Python 3.12** from python.org (tick "py launcher"), about 6 GB free disk, internet.
* Put the two model files you keep locally into the project's `model\` folder:
  `model_a_weights.pt` and `gate_view_params.npz` (`model_a_config.json` and `model_a_card.json` are already there).
* Build from a short path that is not synced by OneDrive, for example `C:\dev\Pulmonix`.

## Build
Open Command Prompt in the project folder and run:

    build_windows.bat --image C:\xrays\case1.jpg --zip

* First run takes 10-20 minutes (creates `.venv-build`, installs CPU PyTorch and the other packages, runs PyInstaller).
* `--image` (repeatable, jpg / png / dcm): after building, the same image is analysed by this environment and by
  the packaged app; the six scores must match (difference below 0.00001). Use one or two real X-rays.
* `--zip` also writes `dist\Pulmonix_v1.0.0_win64.zip`. `--no-selftest` skips the automatic check.
* The build **stops with a clear message** if the weights or PyTorch are missing, so you never package a half app.

## What is checked automatically
The packaged app is started with `--selftest` and must pass: model files present; model loads and its thresholds
equal the locked values (0.956 / 0.792 / 0.771 / 0.964 / 0.797 / 0.383); analysis and Grad-CAM; DICOM decoding;
database, backup and PDF report; print support; SVG icons; image formats. The report is in the build output and in
`selftest.txt`. You can repeat it any time on any PC:

    dist\Pulmonix\Pulmonix_debug.exe --selftest --out C:\temp\check C:\xrays\case1.jpg

Then open `C:\temp\check\selftest.txt`. A friend's PC passing this means the package is complete there.

## Still check by hand (cannot be automated)
1. Double-click `Pulmonix.exe`: window opens with the lungs icon, badge turns "Model ready".
2. Analyse an image, save it, open History, create a report, Save PDF, open Settings -> System check.
3. Copy the folder to a PC that has no Python and run it there.

## Troubleshooting
| Problem | What to do |
|---|---|
| Nothing happens when opening the app | Run `Pulmonix_debug.exe` from Command Prompt and read the message. Also see `crash.log` / `error.log` in the data folder (Settings -> Data and backup -> Open data folder). |
| "VCRUNTIME140.dll / MSVCP140.dll not found" | Install the Microsoft Visual C++ Redistributable 2015-2022 (x64) on that PC. |
| Windows SmartScreen or antivirus warns | The .exe is unsigned, which is common for PyInstaller apps. Choose More info -> Run anyway, or add an exclusion for the folder. Never build with UPX (disabled here). |
| Slow first start (10-30 s) | Normal: PyTorch loads, and antivirus scans the new files. Later starts are faster. |
| Badge shows "Model error" | Settings -> System check shows which file or package is missing. |
| Build says a package is missing | Run `build_windows.bat` again (it installs them) or `pip install -r requirements-build.txt` inside `.venv-build`. |
| Scores differ in the parity check | Do not ship. Send the printed lines; the usual cause is a different `model_a_weights.pt` than the one used in training. |

## Rebuilding / cleaning
After changing code just run `build_windows.bat` again. For a completely fresh build delete `.venv-build`, `build` and
`dist`. Size is about 0.7-1 GB because PyTorch is included. User data lives in the data folder (not in the app folder),
so replacing the app folder keeps all patients and reports.
