#!/usr/bin/env bash
# One-shot launcher: sets up venv on first run, then starts the overlay.
set -euo pipefail
cd "$(dirname "$0")"

VENV=".venv"
STAMP="$VENV/.installed"

find_python() {
    for cmd in python3.13 python3.12 python3.11 python3.10; do
        if command -v "$cmd" >/dev/null 2>&1; then
            echo "$cmd"
            return 0
        fi
    done
    # Last resort: python3 if it's >=3.10
    if command -v python3 >/dev/null 2>&1; then
        if python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)'; then
            echo python3
            return 0
        fi
    fi
    return 1
}

if [ ! -d "$VENV" ]; then
    PY="$(find_python)" || {
        echo "[run] need Python >= 3.10; install with: brew install python@3.12" >&2
        exit 1
    }
    echo "[run] creating venv with $PY..."
    "$PY" -m venv "$VENV"
fi

# shellcheck disable=SC1091
source "$VENV/bin/activate"

# Install/refresh deps when pyproject.toml is newer than the stamp.
if [ ! -f "$STAMP" ] || [ pyproject.toml -nt "$STAMP" ]; then
    echo "[run] installing deps..."
    pip install -q --upgrade pip --trusted-host pypi.org --trusted-host files.pythonhosted.org
    pip install -q -e . --trusted-host pypi.org --trusted-host files.pythonhosted.org
    touch "$STAMP"
fi

if [ ! -f .env ]; then
    if [ -f .env.example ]; then
        cp .env.example .env
    fi
    echo "[run] .env created — open it and set DASHSCOPE_API_KEY, then re-run." >&2
    exit 1
fi

if ! grep -qE '^DASHSCOPE_API_KEY=.+' .env; then
    echo "[run] DASHSCOPE_API_KEY is empty in .env — fill it in and re-run." >&2
    exit 1
fi

exec python -m translator.main "$@"
