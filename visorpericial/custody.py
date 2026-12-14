"""Registro de cadena de custodia: cada operación queda anotada en la carpeta del caso
(registro_custodia.jsonl) con fecha, usuario, equipo, archivos, huellas y comando exacto."""
from __future__ import annotations

import csv
import getpass
import json
import os
import platform
import socket
from datetime import datetime
from pathlib import Path

from . import APP_NAME, APP_VERSION, tools

LOG_NAME = "registro_custodia.jsonl"


class CaseFolder:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.log_path = self.root / LOG_NAME
        self.error: str | None = None  # por qué no se puede escribir en la carpeta (permisos, solo lectura…)
        self.pending: list[dict] = []  # anotaciones que aún no se han podido guardar
        self.on_error = None  # función a la que avisar la primera vez que falla
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            exists = self.log_path.exists()
        except OSError as e:
            self._fail(e)
            exists = False
        if not exists:
            self.log("Caso abierto", detalles={"carpeta": str(self.root)})

    def _fail(self, e: Exception):
        first = self.error is None
        self.error = f"{e.strerror or e}" if isinstance(e, OSError) else str(e)
        if first and self.on_error:
            self.on_error(self.error)

    @property
    def writable(self) -> bool:
        return self.error is None

    def sub(self, name: str) -> Path:
        d = self.root / name
        try:
            d.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            self._fail(e)
        return d

    def adopt(self, entries: list[dict]):
        """Guarda en este caso las anotaciones que no se pudieron escribir en el anterior."""
        for e in entries:
            e = dict(e)
            e.setdefault("detalles", {})["nota"] = "Anotación recuperada: no se pudo guardar en la carpeta anterior"
            self._write(e)

    def log(self, accion: str, entrada: str | None = None, entrada_sha256: str | None = None,
            salidas: list[dict] | None = None, comando: list[str] | str | None = None,
            detalles: dict | None = None) -> dict:
        entry = {
            "fecha": datetime.now().astimezone().isoformat(timespec="seconds"),
            "accion": accion,
            "usuario": _user(),
            "equipo": socket.gethostname(),
            "sistema": f"{platform.system()} {platform.release()}",
            "software": f"{APP_NAME} {APP_VERSION}",
            "ffmpeg": tools.ffmpeg_version(),
        }
        if entrada:
            entry["entrada"] = entrada
        if entrada_sha256:
            entry["entrada_sha256"] = entrada_sha256
        if salidas:
            entry["salidas"] = salidas
        if comando:
            entry["comando"] = comando if isinstance(comando, str) else " ".join(_q(c) for c in comando)
        if detalles:
            entry["detalles"] = detalles
        self._write(entry)
        return entry

    def _write(self, entry: dict):
        try:
            with open(self.log_path, "a", encoding="utf-8") as f:
                for e in self.pending + [entry]:
                    f.write(json.dumps(e, ensure_ascii=False) + "\n")
            self.pending = []
            self.error = None
        except OSError as e:
            # Nunca interrumpir el trabajo: se conserva en memoria y se avisa (una vez) para elegir otra carpeta.
            self.pending.append(entry)
            self._fail(e)

    def entries(self) -> list[dict]:
        out = []
        try:
            if self.log_path.exists():
                with open(self.log_path, encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line:
                            try:
                                out.append(json.loads(line))
                            except json.JSONDecodeError:
                                pass
        except OSError:
            pass
        return out + list(self.pending)

    def export_csv(self, dest: str) -> None:
        cols = ["fecha", "accion", "usuario", "equipo", "entrada", "entrada_sha256", "salidas", "comando",
                "detalles", "software", "ffmpeg", "sistema"]
        with open(dest, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(cols)
            for e in self.entries():
                row = []
                for c in cols:
                    v = e.get(c, "")
                    if c == "salidas" and v:
                        v = " | ".join(f"{s.get('archivo')} (SHA-256 {s.get('sha256')})" for s in v)
                    elif isinstance(v, (dict, list)):
                        v = json.dumps(v, ensure_ascii=False)
                    row.append(v)
                w.writerow(row)


def _user() -> str:
    try:
        return getpass.getuser()
    except Exception:
        return os.environ.get("USERNAME") or os.environ.get("USER") or "desconocido"


def _q(s: str) -> str:
    s = str(s)
    return f'"{s}"' if (" " in s or not s) else s
