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
        self.root.mkdir(parents=True, exist_ok=True)
        self.log_path = self.root / LOG_NAME
        if not self.log_path.exists():
            self.log("Caso abierto", detalles={"carpeta": str(self.root)})

    def sub(self, name: str) -> Path:
        d = self.root / name
        d.mkdir(parents=True, exist_ok=True)
        return d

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
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    def entries(self) -> list[dict]:
        if not self.log_path.exists():
            return []
        out = []
        with open(self.log_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass
        return out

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
