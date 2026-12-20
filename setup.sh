#!/usr/bin/env bash
# One-command setup for the Content Automation Suite editor.
# Creates a virtualenv, installs the editor dependencies, and prepares .env.
# Usage:  bash setup.sh
set -euo pipefail
cd "$(dirname "$0")"

echo "==> Creating virtual environment (.venv)"
python3 -m venv .venv

echo "==> Upgrading pip"
.venv/bin/python -m pip install --upgrade pip >/dev/null

echo "==> Installing editor dependencies (fast, no AI compilation)"
.venv/bin/python -m pip install -r requirements-editor.txt

if [ ! -f .env ]; then
  echo "==> Creating .env from template (fill in keys only if you want AI features)"
  cp .env.example .env
fi

echo ""
echo "Setup complete. Start the app with:"
echo "    .venv/bin/python app.py"
echo "Then open  http://127.0.0.1:5000/editor  in your browser."
echo ""
echo "Optional: for AI generator features (reels, AI images, auto-transcribe):"
echo "    .venv/bin/python -m pip install -r requirements.txt"
