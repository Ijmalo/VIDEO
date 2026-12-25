#!/usr/bin/env python3
"""FFmpeg, libmpv y ExifTool con la versión fijada en `packaging/componentes.json` (0.16.3).

Hasta la 0.16.2 cada compilación bajaba «lo último» que hubiera ese día: dos compilaciones del mismo código podían llevar
componentes distintos, y uno nuevo trajo un fallo que dejaba exportaciones sin terminar. Ahora se baja siempre lo mismo y
se comprueba su huella SHA-256: si no coincide, no se compila.

    python scripts/componentes.py bajar windows ffmpeg carpeta     (escribe la ruta del archivo)
    python scripts/componentes.py guardar macos todo archivo       (lo deja en la copia propia)

Quien publica esas compilaciones borra las antiguas a las pocas semanas. Por eso se guarda una copia en este mismo
repositorio, en la publicación «componentes», y se mira primero ahí. Cómo cambiar de versión: docs/desarrollo/COMPONENTES.md
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

LIST = Path(__file__).resolve().parent.parent / "packaging" / "componentes.json"
TAG = "componentes"
API = "https://api.github.com"


class _NoAuthOnRedirect(urllib.request.HTTPRedirectHandler):
    """GitHub redirige la descarga a otro servidor, que no debe recibir la clave (y que la rechaza)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlsplit(newurl).hostname != urllib.parse.urlsplit(req.full_url).hostname:
            new.remove_header("Authorization")
        return new


_open = urllib.request.build_opener(_NoAuthOnRedirect).open


def say(text: str):
    print(text, file=sys.stderr, flush=True)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while buf := f.read(1 << 20):
            h.update(buf)
    return h.hexdigest()


def _api(url: str, method: str = "GET", data=None, **headers):
    base = {"Accept": "application/vnd.github+json", "User-Agent": "visorpericial-build",
            "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}"}
    return _open(urllib.request.Request(url, data=data, method=method, headers={**base, **headers}), timeout=300)


def _repo() -> str | None:
    return os.environ.get("GITHUB_REPOSITORY") if os.environ.get("GITHUB_TOKEN") else None


def _release(create: bool = False) -> dict | None:
    """La publicación de este repositorio donde se guardan las copias."""
    try:
        with _api(f"{API}/repos/{_repo()}/releases/tags/{TAG}") as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        if not create:
            return None
    body = {"tag_name": TAG, "name": "Componentes (no es una versión de Visor Pericial)", "prerelease": True,
            "body": "Copia de FFmpeg, libmpv y ExifTool con las versiones que usa la compilación. No la borre: quien los "
                    "publica elimina las versiones antiguas. Ver docs/desarrollo/COMPONENTES.md."}
    with _api(f"{API}/repos/{_repo()}/releases", "POST", json.dumps(body).encode(),
              **{"Content-Type": "application/json"}) as r:
        return json.load(r)


def _save(response, dest: Path):
    with response as r, open(dest, "wb") as f:
        while buf := r.read(1 << 20):
            f.write(buf)


def _own_copy(name: str, dest: Path) -> bool:
    if not _repo():
        return False
    asset = next((a for a in (_release() or {}).get("assets", []) if a["name"] == name and a["state"] == "uploaded"), None)
    if asset is None:
        return False
    _save(_api(asset["url"], Accept="application/octet-stream"), dest)
    return True


def store(path: Path, name: str) -> bool:
    """Guarda una copia en este repositorio. Si no se puede, se avisa y se sigue: la compilación no depende de ello."""
    if not _repo():
        return False
    try:
        rel = _release(create=True)
        if any(a["name"] == name for a in rel.get("assets", [])):
            return True
        url = rel["upload_url"].split("{")[0] + "?" + urllib.parse.urlencode({"name": name})
        with open(path, "rb") as f:
            _api(url, "POST", f, **{"Content-Type": "application/octet-stream",
                                    "Content-Length": str(path.stat().st_size)}).close()
        say(f"{name}: guardado en la publicación «{TAG}»")
        return True
    except (urllib.error.URLError, OSError) as e:
        say(f"::warning title=componentes::No se ha podido guardar la copia de {name}: {e}")
        return False


def fetch(system: str, key: str, folder: Path) -> Path | None:
    """Baja un componente y comprueba su huella. None si hay que prepararlo (solo Mac: la primera vez,
    o al compilar en un equipo propio, sin acceso a la copia guardada)."""
    c = json.loads(LIST.read_text(encoding="utf-8"))[system][key]
    name, want = c["archivo"], c["sha256"]
    folder.mkdir(parents=True, exist_ok=True)
    dest, why = folder / name, []
    sources = [("la copia propia", lambda: _own_copy(name, dest))]
    if c["url"]:
        sources += [("su página", lambda: _save(_open(urllib.request.Request(
            c["url"], headers={"User-Agent": "Wget"}), timeout=300), dest) or True)] * 3
    for n, (where, get) in enumerate(sources):
        try:
            if not get():
                continue
            got = sha256(dest)
            if want and got != want:
                why.append(f"{where}: la huella no coincide ({got})")
                dest.unlink()
                continue
            say(f"{key}: {name} (de {where})\n  SHA-256 {got}")
            if where != "la copia propia":
                store(dest, name)
            return dest
        except (urllib.error.URLError, OSError) as e:
            why.append(f"{where}: {e}")
            if n and n < len(sources) - 1:
                time.sleep(20)
    if not c["url"] and (not want or not _repo()):
        if want:
            say(f"Sin acceso a la copia guardada de {name}: se prepara con lo último, que puede ser otra versión")
        return None
    raise SystemExit(f"No se ha podido bajar {name}:\n  " + "\n  ".join(why or ["no está"])
                     + "\nVea docs/desarrollo/COMPONENTES.md para elegir otra versión.")


def main(argv: list[str]) -> int:
    if len(argv) != 4 or argv[0] not in ("bajar", "guardar"):
        say(__doc__ or "")
        return 2
    order, system, key, path = argv
    if order == "bajar":
        got = fetch(system, key, Path(path))
        if got:
            print(got)
        return 0
    name = json.loads(LIST.read_text(encoding="utf-8"))[system][key]["archivo"]
    say(f"{name}: SHA-256 {sha256(Path(path))}")
    store(Path(path), name)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
