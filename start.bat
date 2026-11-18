@echo off
REM Windows: double-click to start HorizonScan.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo First start: creating a virtual environment.
  echo The first install downloads several GB, mostly PyTorch for Docling, and takes several minutes.
  py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" || (echo HorizonScan needs Python 3.11 or later. & pause & exit /b 1)
  py -3 -m venv .venv
  .venv\Scripts\python -m pip install --upgrade pip
  .venv\Scripts\python -m pip install -e .[dev]
)
if not exist .env (
  copy .env.example .env >nul
  echo Created an empty .env file. Paste your keys on the Setup page.
)
if exist .git (
  if not exist .git\hooks\pre-commit .venv\Scripts\pre-commit install
) else (
  echo Notice: this folder is not a git clone, so the secret-scan hook is skipped.
)
.venv\Scripts\python -m horizonscan.cli web --open
pause
