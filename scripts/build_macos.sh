#!/usr/bin/env bash
# Compila «Visor Pericial.app» en este Mac (sin GitHub Actions).
# Requisitos: Homebrew y Python 3.10+ (python3). Uso: scripts/build_macos.sh [carpeta_salida]
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${1:-$ROOT/../Compilaciones}"
cd "$ROOT"
# Necesita Python 3.10+; el python3 de macOS es 3.9, así que se prefiere el de Homebrew
PY="${PYTHON:-$(command -v python3.12 || command -v python3.13 || command -v python3.11 || echo python3)}"
"$PY" -m venv .venv
. .venv/bin/activate
pip install -q --upgrade pip
pip install -q -r requirements-dev.txt -c packaging/versiones.txt
brew install ffmpeg-full >/dev/null
export PATH="$(brew --prefix ffmpeg-full)/bin:$PATH"
python -m pytest -q tests
pyinstaller --noconfirm --clean packaging/visorpericial.spec
./scripts/fetch_tools_macos.sh "dist/Visor Pericial.app/Contents/Frameworks/tools"
codesign --force --deep -s - "dist/Visor Pericial.app"
"dist/Visor Pericial.app/Contents/MacOS/VisorPericial" --selftest /tmp/visorpericial_selftest.json || { cat /tmp/visorpericial_selftest.json; exit 1; }
cat /tmp/visorpericial_selftest.json
mkdir -p "$OUT"
ARCH="$(uname -m)"
rm -rf "$OUT/Visor Pericial.app"
ditto "dist/Visor Pericial.app" "$OUT/Visor Pericial.app"
(cd dist && ditto -c -k --sequesterRsrc --keepParent "Visor Pericial.app" "$OUT/VisorPericial-macOS-$ARCH.zip")
cp docs/LEEME.txt "$OUT/LEEME.txt"
echo "Listo: $OUT"
