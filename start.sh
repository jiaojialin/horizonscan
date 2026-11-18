#!/usr/bin/env bash
# HorizonScan start script (Linux; macOS start.command calls this).
# First start: makes a virtual environment, installs everything, turns on the
# secret-scan hook (git clones only), creates an empty .env, then opens the web app.
set -euo pipefail
cd "$(dirname "$0")"

find_python() {
  for p in python3.13 python3.12 python3.11 python3; do
    if command -v "$p" >/dev/null 2>&1; then
      if "$p" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then
        echo "$p"; return 0
      fi
    fi
  done
  return 1
}

if [ ! -x .venv/bin/python ]; then
  PY=$(find_python) || { echo "HorizonScan needs Python 3.11 or later. Install it from https://www.python.org/downloads/ and try again."; exit 1; }
  echo "First start: creating a virtual environment with $PY."
  echo "The first install downloads several GB (mostly PyTorch for Docling) and takes several minutes."
  "$PY" -m venv .venv
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/python -m pip install -e '.[dev]'
fi

if [ ! -f .env ]; then
  cp .env.example .env
  chmod 600 .env
  echo "Created an empty .env file. Paste your keys on the Setup page."
fi

if [ -d .git ]; then
  if [ ! -f .git/hooks/pre-commit ]; then
    .venv/bin/pre-commit install >/dev/null && echo "Secret-scan hook (gitleaks) is on."
  fi
else
  echo "Notice: this folder is not a git clone, so the secret-scan hook is skipped."
fi

exec .venv/bin/python -m horizonscan.cli web --open
