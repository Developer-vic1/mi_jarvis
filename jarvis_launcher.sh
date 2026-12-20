#!/usr/bin/env bash
# Manual launcher for JARVIS on Linux.
set -euo pipefail

JARVIS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_PYTHON="${JARVIS_DIR}/venv/bin/python"
if [ ! -x "$VENV_PYTHON" ]; then
    echo "No se encontró el entorno virtual en $VENV_PYTHON." >&2
    exit 1
fi
cd "$JARVIS_DIR"
exec "$VENV_PYTHON" main.py "$@"
