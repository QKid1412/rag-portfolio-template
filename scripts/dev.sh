#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

# Prefer python3, fall back to python, then the Windows launcher.
PYTHON_BIN="$(command -v python3 || command -v python || command -v py || true)"
if [ -z "$PYTHON_BIN" ]; then
  echo "Error: no python3/python found on PATH. Python 3.10+ is required." >&2
  exit 1
fi

if [ ! -d ".venv" ]; then
  echo "Creating .venv..."
  "$PYTHON_BIN" -m venv .venv
fi

# Virtualenv layout differs between platforms: POSIX puts the interpreter in
# bin/, Windows in Scripts/. Detect rather than assume, so Git Bash and WSL
# both work from the same script.
if [ -x ".venv/bin/python" ]; then
  VENV_PY=".venv/bin/python"
elif [ -x ".venv/Scripts/python.exe" ]; then
  VENV_PY=".venv/Scripts/python.exe"
else
  echo "Error: could not find the interpreter inside .venv." >&2
  echo "Delete .venv and re-run this script." >&2
  exit 1
fi

echo "Installing dependencies..."
"$VENV_PY" -m pip install --quiet --upgrade pip

# sentence-transformers pulls in PyTorch (~2 GB) and is only needed when no
# OpenAI key is configured. Install the light set first so the app is usable
# quickly, then add the local embedder unless the caller opted out.
"$VENV_PY" -m pip install --quiet -r backend/requirements.txt

if [ "${SKIP_LOCAL_EMBEDDINGS:-}" = "1" ]; then
  echo "Skipping local embeddings (SKIP_LOCAL_EMBEDDINGS=1)."
  echo "Set OPENAI_API_KEY in .env, or re-run without that variable."
else
  if ! "$VENV_PY" -c "import sentence_transformers" >/dev/null 2>&1; then
    echo
    echo "Installing local embeddings (sentence-transformers + PyTorch)."
    echo "This is a large one-time download (~2 GB) and only needed when you"
    echo "run without an OpenAI API key. Skip it with SKIP_LOCAL_EMBEDDINGS=1."
    echo
  fi
  "$VENV_PY" -m pip install --quiet -r backend/requirements-local.txt
fi

if [ ! -f ".env" ]; then
  cp .env.example .env
  echo
  echo "Created .env from .env.example."
  echo "Set ADMIN_API_KEY to a long random value before deploying."
  echo
fi

export PYTHONPATH="$ROOT/backend"
echo "Starting on http://127.0.0.1:8000  (admin at /admin)"
exec "$VENV_PY" -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
