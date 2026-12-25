#!/usr/bin/env bash
# Reúne libmpv y FFmpeg (de Homebrew) y exiftool (de su página) con todas sus bibliotecas en una carpeta
# autocontenida, con rutas relativas (@loader_path) para meterla dentro del .app.
# Homebrew solo ofrece la última versión de cada cosa. Para que todas las compilaciones lleven la misma, el
# conjunto ya preparado se guarda una vez y después se reutiliza tal cual, con su huella comprobada
# (packaging/componentes.json y scripts/componentes.py, 0.16.3).
# Uso: scripts/fetch_tools_macos.sh <destino>
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
DEST="$1"
mkdir -p "$DEST"
WORK="$(mktemp -d)"

# exiftool es un programa en Perl (macOS incluye Perl). El de Homebrew guarda sus módulos en otra carpeta y solo
# funciona instalado: metido en la aplicación, no se encontraba (0.16.3)
add_exiftool() {
  local tgz
  tgz="$(python3 "$HERE/componentes.py" bajar macos exiftool "$WORK")"
  mkdir -p "$WORK/exif"
  tar -xzf "$tgz" -C "$WORK/exif" --strip-components 1
  rm -rf "$DEST/exiftool"
  mkdir -p "$DEST/exiftool"
  cp -R "$WORK/exif/exiftool" "$WORK/exif/lib" "$DEST/exiftool/"
  chmod -R u+w "$DEST/exiftool"
  env -i /usr/bin/perl "$DEST/exiftool/exiftool" -ver
}

SAVED="$(python3 "$HERE/componentes.py" bajar macos todo "$WORK")"
if [ -n "$SAVED" ]; then
  tar -xzf "$SAVED" -C "$DEST"
  add_exiftool
  ls -la "$DEST"
  exit 0
fi
# ffmpeg-full: el ffmpeg normal de Homebrew no trae drawtext (datos incrustados) ni vid.stab (estabilizar)
brew install mpv ffmpeg-full dylibbundler >/dev/null
FF="$(brew --prefix ffmpeg-full)"
cp "$FF/bin/ffmpeg" "$FF/bin/ffprobe" "$DEST/"
cp "$(brew --prefix mpv)/lib/libmpv.2.dylib" "$DEST/"
chmod u+w "$DEST"/*
dylibbundler -of -cd -b \
  -x "$DEST/ffmpeg" -x "$DEST/ffprobe" -x "$DEST/libmpv.2.dylib" \
  -d "$DEST/" -p "@loader_path/" -s "$FF/lib" -s "$(brew --prefix)/lib"
install_name_tool -id "@loader_path/libmpv.2.dylib" "$DEST/libmpv.2.dylib"
# dylibbundler puede añadir dos veces el mismo LC_RPATH y dyld (macOS 15+) rechaza cargar la biblioteca
for f in "$DEST"/ffmpeg "$DEST"/ffprobe "$DEST"/*.dylib; do
  otool -l "$f" | awk '/cmd LC_RPATH/{getline; getline; print $2}' | sort | uniq -d | while read -r rp; do
    while [ "$(otool -l "$f" | awk '/cmd LC_RPATH/{getline; getline; print $2}' | grep -cx "$rp")" -gt 1 ]; do
      install_name_tool -delete_rpath "$rp" "$f"
    done
  done
done
# firma ad hoc (obligatoria en Apple Silicon tras modificar binarios)
find "$DEST" -type f \( -name "*.dylib" -o -name "ffmpeg" -o -name "ffprobe" \) -exec codesign --force -s - {} \;
ls -la "$DEST"
# se guarda para las siguientes compilaciones: hay que copiar la huella que sale aquí en componentes.json
tar -czf "$WORK/todo.tar.gz" -C "$DEST" .
python3 "$HERE/componentes.py" guardar macos todo "$WORK/todo.tar.gz"
add_exiftool
