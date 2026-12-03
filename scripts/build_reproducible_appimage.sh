#!/usr/bin/env bash
# dkb-ps5-recomp — 100% Reproducible AppImage Builder from a Clean Git Clone (Linux x86_64)
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

echo "[1/5] Checking vendored upstream PC port (third_party/dkb-pc-recomp) & UFS2Tool..."
if [ ! -f "$ROOT_DIR/third_party/dkb-pc-recomp/recomp/gen.py" ]; then
    echo "ERROR: Missing third_party/dkb-pc-recomp/ (expected inside repository)." >&2
    exit 1
fi
if [ ! -f "$ROOT_DIR/tools/ufs2tool/UFS2Tool.dll" ]; then
    echo "ERROR: Missing tools/ufs2tool/UFS2Tool.dll (expected inside repository)." >&2
    exit 1
fi

echo "[2/5] Ensuring PS5 SDK (third_party/ps5-sdk)..."
if [ ! -f "$ROOT_DIR/third_party/ps5-sdk/kit/kit.json" ]; then
    python3 "$ROOT_DIR/scripts/setup_ps5_sdk.py" --download
else
    python3 "$ROOT_DIR/scripts/setup_ps5_sdk.py"
fi

echo "[3/5] Checking Python environment (PyQt6, Pillow, pytest, zstandard, lz4, numpy, capstone, cryptography)..."
PYTHON_BIN="python3"
if ! python3 -c "import PyQt6, PIL, pytest, zstandard, lz4, numpy, capstone, cryptography" >/dev/null 2>&1; then
    VENV_DIR="$ROOT_DIR/.venv"
    if [ ! -x "$VENV_DIR/bin/python" ]; then
        python3 -m venv "$VENV_DIR"
    fi
    "$VENV_DIR/bin/pip" install --upgrade pip >/dev/null
    "$VENV_DIR/bin/pip" install -r "$ROOT_DIR/requirements.txt"
    PYTHON_BIN="$VENV_DIR/bin/python"
fi

echo "[4/5] Ensuring appimagetool..."
if ! command -v appimagetool >/dev/null 2>&1 && [ ! -x "$HOME/.local/bin/appimagetool" ]; then
    mkdir -p "$ROOT_DIR/.local/bin"
    if [ ! -x "$ROOT_DIR/.local/bin/appimagetool" ]; then
        curl -fL "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage" \
            -o "$ROOT_DIR/.local/bin/appimagetool"
        chmod +x "$ROOT_DIR/.local/bin/appimagetool"
    fi
    export PATH="$ROOT_DIR/.local/bin:$PATH"
fi

echo "[5/5] Bootstrapping tools/runtime, building AppImage, and running test suite..."
"$PYTHON_BIN" "$ROOT_DIR/scripts/make_appimage.py" --prepare-all "$@"
"$PYTHON_BIN" -m pytest -q
