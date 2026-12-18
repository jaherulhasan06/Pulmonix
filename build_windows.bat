@echo off
REM Builds dist\Pulmonix\Pulmonix.exe (one-folder app) in a clean Python 3.12 virtual environment.
REM Before running: model\ must contain model_a_weights.pt and gate_view_params.npz.
REM Extra options are passed on:  build_windows.bat --image C:\xrays\case1.jpg --zip
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if errorlevel 1 (
  echo Python launcher "py" not found. Install Python 3.12 from python.org first.
  exit /b 1
)
if not exist .venv-build\Scripts\python.exe (
  echo Creating virtual environment .venv-build with Python 3.12 ...
  py -3.12 -m venv .venv-build
  if errorlevel 1 ( echo Could not create the environment. Is Python 3.12 installed? & exit /b 1 )
)
call .venv-build\Scripts\activate.bat

python -m pip install --upgrade pip
if errorlevel 1 goto fail
echo Installing PyTorch (CPU build) ...
python -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
if errorlevel 1 goto fail
python -m pip install -r requirements-build.txt
if errorlevel 1 goto fail

python tools\build.py %*
set RC=%ERRORLEVEL%
if %RC%==0 ( echo. & echo Done: dist\Pulmonix\Pulmonix.exe ) else ( echo. & echo Build finished with problems, see above. )
exit /b %RC%

:fail
echo Installing the packages failed. Check the internet connection and the messages above.
exit /b 1
