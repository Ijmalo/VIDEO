#!/usr/bin/env bash
# Reúne libmpv, FFmpeg y exiftool (de Homebrew) con todas sus bibliotecas en una carpeta
# autocontenida, con rutas relativas (@loader_path) para meterla dentro del .app.
# Uso: scripts/fetch_tools_macos.sh <destino>
set -euo pipefail
DEST="$1"
mkdir -p "$DEST"
brew install mpv ffmpeg exiftool dylibbundler >/dev/null
cp "$(brew --prefix ffmpeg)/bin/ffmpeg" "$(brew --prefix ffmpeg)/bin/ffprobe" "$DEST/"
cp "$(brew --prefix mpv)/lib/libmpv.2.dylib" "$DEST/"
chmod u+w "$DEST"/*
dylibbundler -of -cd -b \
  -x "$DEST/ffmpeg" -x "$DEST/ffprobe" -x "$DEST/libmpv.2.dylib" \
  -d "$DEST/" -p "@loader_path/" -s "$(brew --prefix)/lib"
install_name_tool -id "@loader_path/libmpv.2.dylib" "$DEST/libmpv.2.dylib"
# exiftool es un script Perl (macOS incluye perl)
mkdir -p "$DEST/exiftool"
cp -R "$(brew --prefix exiftool)/libexec/"* "$DEST/exiftool/"
# firma ad hoc (obligatoria en Apple Silicon tras modificar binarios)
find "$DEST" -type f \( -name "*.dylib" -o -name "ffmpeg" -o -name "ffprobe" \) -exec codesign --force -s - {} \;
ls -la "$DEST" | head -50
