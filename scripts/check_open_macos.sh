#!/usr/bin/env bash
# Comprueba en un Mac que la aplicación empaquetada abre los archivos que le manda el sistema, como «Abrir
# con» o el doble clic del Finder (`open -a` envía el mismo aviso de apertura). Dos casos: con la aplicación
# cerrada y con ella ya abierta. Se mira que el archivo llega (lista de recientes) y que se ve (color en pantalla).
# Uso: scripts/check_open_macos.sh "<ruta>/Visor Pericial.app"   (pensado para GitHub Actions)
set -euo pipefail
APP="$(cd "$1" && pwd)"
FF="$APP/Contents/Frameworks/tools/ffmpeg"
CONF="$HOME/Library/Application Support/VisorPericial/settings.ini"
if [ -e "$CONF" ]; then
  echo "Ya hay una configuración de Visor Pericial en este Mac: no se toca. Use un usuario de pruebas." >&2
  exit 2
fi
T="$(mktemp -d)"
mkdir -p "$T/caso" "$(dirname "$CONF")"
printf '[General]\ncase_dir=%s\n' "$T/caso" > "$CONF"
"$FF" -v error -f lavfi -i "color=c=0xFF00FF:s=704x576:r=25:d=20" -vf setsar=16/11 -c:v libx264 -pix_fmt yuv420p "$T/cerrada magenta ñ.mp4"
"$FF" -v error -f lavfi -i "color=c=0x00FF00:s=704x576:r=25:d=20" -vf setsar=16/11 -c:v libx264 -pix_fmt yuv420p "$T/abierta verde.mp4"

app_pid() { pgrep -f "$APP/Contents/MacOS/VisorPericial" | head -1 || true; }
cleanup() { local p; p="$(app_pid)"; if [ -n "$p" ]; then kill "$p" || true; fi; }
trap cleanup EXIT

# $1: magenta|verde. Espera a que ese color ocupe una parte apreciable de la pantalla.
wait_color() {
  local r=""
  for _ in $(seq 1 45); do
    sleep 2
    screencapture -x "$T/pantalla.png" || true
    if r="$(python3 - "$T/pantalla.png" "$1" <<'PY'
import sys
import numpy as np
from PIL import Image
a = np.asarray(Image.open(sys.argv[1]).convert("RGB")).astype(int)
r, g, b = a[..., 0], a[..., 1], a[..., 2]
m = (r > 170) & (b > 170) & (g < 110) if sys.argv[2] == "magenta" else (g > 170) & (r < 150) & (b < 110)
ys, xs = np.nonzero(m)
part = m.mean()
if part:
    x0, x1 = np.percentile(xs, [1, 99])
    y0, y1 = np.percentile(ys, [1, 99])
    print(f"{part:.1%} de la pantalla, proporción {(x1 - x0) / max(1, y1 - y0):.2f}")
else:
    print("no se ve el color")
sys.exit(0 if part > 0.05 else 1)
PY
)"; then echo "$r"; return 0; fi
  done
  echo "$r"; return 1
}

check() { # $1: título, $2: archivo, $3: color
  open -a "$APP" "$2"
  local seen rc=0
  seen="$(wait_color "$3")" || rc=1
  local n; n="$(pgrep -f "$APP/Contents/MacOS/VisorPericial" | wc -l | tr -d ' ')"
  # Qt escribe la ñ codificada en el .ini: se busca la parte del nombre sin acentos
  local key; key="$(basename "$2" | cut -d' ' -f1-2 | sed 's/\.mp4$//')"
  local rec=no; if grep '^recent=' "$CONF" | grep -qF "$key"; then rec=sí; fi
  echo "::notice title=$1::imagen: $seen · en recientes: $rec · procesos: $n"
  if [ "$rc" != 0 ] || [ "$rec" != sí ] || [ "$n" != 1 ]; then
    echo "::error title=$1::el archivo no se ha abierto como se esperaba"
    cat "$CONF"
    return 1
  fi
}

[ -z "$(app_pid)" ] || { echo "La aplicación ya estaba abierta" >&2; exit 2; }
check "Abrir un archivo con la aplicación cerrada" "$T/cerrada magenta ñ.mp4" magenta
check "Abrir otro con la aplicación ya abierta" "$T/abierta verde.mp4" verde
