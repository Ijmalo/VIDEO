"""Registro de cadena de custodia: cada operación queda anotada en la carpeta del caso
(registro_custodia.jsonl) con fecha, usuario, equipo, archivos, huellas y comando exacto."""
from __future__ import annotations

import csv
import getpass
import hashlib
import json
import os
import platform
import socket
from datetime import datetime
from pathlib import Path

from . import APP_NAME, APP_VERSION, tools

LOG_NAME = "registro_custodia.jsonl"



_HW_MARKERS = ("-hwaccel", "videotoolbox", "nvenc", "_qsv", "_amf", "vaapi", "d3d11va", "cuvid", "_vulkan")


def effective_engine(command: str) -> str:
    """Motor efectivo de una operación según su comando: «tarjeta gráfica (…)» solo si el comando pide
    decodificación o codificación por hardware; si no, «procesador». Así el registro no depende del
    modo elegido en el programa, que es solo una preferencia."""
    low = (command or "").lower()
    hits = sorted({m.strip("-_") for m in _HW_MARKERS if m in low})
    return f"tarjeta gráfica ({', '.join(hits)})" if hits else "procesador"

class CaseFolder:
    def __init__(self, root: str | Path, later: bool = False):
        """`later`: la anotación «Caso abierto» de un caso nuevo se escribe con la primera anotación, o al llamar a
        `note_opened()`. Preguntar la versión de FFmpeg y del sistema retrasaba la ventana al arrancar (0.16.2)."""
        self._opened: str | None = None  # fecha de apertura sin anotar todavía
        self.root = Path(root)
        self.log_path = self.root / LOG_NAME
        self.error: str | None = None  # por qué no se puede escribir en la carpeta (permisos, solo lectura…)
        self.pending: list[dict] = []  # anotaciones que aún no se han podido guardar
        self.on_error = None  # función a la que avisar la primera vez que falla
        self.read_problems: list[str] = []  # líneas del registro que no se pudieron leer (última lectura)
        self.queue_failed = 0  # anotaciones que tampoco se pudieron guardar en la cola de disco
        self.recovered_damaged = 0
        self.recovered = 0  # anotaciones pendientes de otra sesión que se han guardado al abrir el caso
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            exists = self.log_path.exists()
        except OSError as e:
            self._fail(e)
            exists = False
        if not exists:
            self._opened = datetime.now().astimezone().isoformat(timespec="seconds")
            if not later:
                self.note_opened()
        self._recover()

    def note_opened(self):
        """Escribe «Caso abierto» (con la hora en que se abrió) si estaba pendiente."""
        when, self._opened = self._opened, None
        if when:
            self.log("Caso abierto", detalles={"carpeta": str(self.root)}, fecha=when)

    # ---- anotaciones que no se pudieron escribir: se guardan también en disco (fuera del caso)
    @property
    def queue_path(self) -> Path:
        from .paths import config_dir
        key = hashlib.sha256(str(self.root.resolve() if self.root.exists() else self.root).encode()).hexdigest()[:16]
        return config_dir() / "pendientes_custodia" / f"{key}.jsonl"

    def _queue(self, entry: dict) -> bool:
        """Guarda la anotación en la cola de disco. Devuelve False si tampoco se pudo (entonces solo queda
        en memoria y el aviso al cerrar lo dice)."""
        try:
            q = self.queue_path
            q.parent.mkdir(parents=True, exist_ok=True)
            with open(q, "a", encoding="utf-8") as f:
                f.write(json.dumps(dict(entry, _caso=str(self.root)), ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
            return True
        except Exception:
            self.queue_failed = getattr(self, "queue_failed", 0) + 1
            return False

    def _recover(self):
        """Al abrir el caso, guarda (una sola vez) lo que quedó pendiente en una sesión anterior.
        Una línea dañada de la cola NO se pierde: se guarda en el registro como «LÍNEA DAÑADA RECUPERADA»
        con su contenido, y se avisa de cuántas hubo."""
        self.recovered_damaged = 0
        try:
            q = self.queue_path
            if not q.exists() or self.error:
                return
            raw = q.read_bytes()
            entries = []
            for n, ln in enumerate(raw.split(b"\n"), 1):
                if not ln.strip():
                    continue
                try:
                    e = json.loads(ln.decode("utf-8"))
                    if not isinstance(e, dict):
                        raise ValueError("no es una anotación")
                    e.pop("_caso", None)
                    e.setdefault("detalles", {})
                    if not isinstance(e["detalles"], dict):
                        e["detalles"] = {"valor": e["detalles"]}
                    e["detalles"]["nota"] = "Anotación recuperada: no se pudo guardar en su momento"
                except Exception:
                    self.recovered_damaged += 1
                    e = {"fecha": datetime.now().astimezone().isoformat(timespec="seconds"),
                         "accion": "⚠ LÍNEA DAÑADA RECUPERADA de la cola de pendientes",
                         "detalles": {"linea": n, "contenido": ln.decode("utf-8", "replace")[:4000]}}
                entries.append(e)
            with open(self.log_path, "a", encoding="utf-8") as f:
                for e in entries:
                    f.write(json.dumps(e, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
            q.unlink()
            self.recovered = len(entries)
        except Exception:
            pass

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
            detalles: dict | None = None, modo: str | None = None, fecha: str | None = None) -> dict:
        from . import operations as _ops
        self.note_opened()
        entry = {
            "fecha": fecha or datetime.now().astimezone().isoformat(timespec="seconds"),
            "accion": accion,
            "usuario": _user(),
            "equipo": socket.gethostname(),
            "sistema": f"{platform.system()} {platform.release()}",
            "software": f"{APP_NAME} {APP_VERSION}",
            "ffmpeg": tools.ffmpeg_version(),
            "modo": _ops.MODE_NAMES.get(modo or _ops.current_mode(), modo or _ops.current_mode()),
        }
        if entrada:
            entry["entrada"] = entrada
        if entrada_sha256:
            entry["entrada_sha256"] = entrada_sha256
        if salidas:
            entry["salidas"] = salidas
        if comando:
            entry["comando"] = comando if isinstance(comando, str) else " ".join(_q(c) for c in comando)
            # el motor que REALMENTE se usó, leído del propio comando (no de la preferencia del programa)
            entry["motor"] = effective_engine(entry["comando"])
            if entry["motor"] == "procesador" and (modo or _ops.current_mode()) == "rapido":
                entry["modo"] = "rápido (preferencia); esta operación usó el procesador"
        if detalles:
            entry["detalles"] = detalles
        self._write(entry)
        return entry

    def _write(self, entry: dict):
        try:
            with open(self.log_path, "a", encoding="utf-8") as f:
                for e in self.pending + [entry]:
                    f.write(json.dumps(e, ensure_ascii=False) + "\n")
            if self.pending:
                try:
                    self.queue_path.unlink(missing_ok=True)
                except Exception:
                    pass
            self.pending = []
            self.error = None
        except OSError as e:
            # Nunca interrumpir el trabajo: se conserva en memoria y en una cola en disco (fuera del caso),
            # se avisa (una vez) y se guarda en el registro en cuanto se pueda o al volver a abrir el caso.
            self.pending.append(entry)
            self._queue(entry)
            self._fail(e)

    def entries(self) -> list[dict]:
        """Todas las anotaciones. Una línea dañada NO se omite: aparece como «LÍNEA DAÑADA» con su
        número y su contenido, y queda en `read_problems` para avisar de que el registro está incompleto."""
        self.note_opened()
        out: list[dict] = []
        problems: list[str] = []
        try:
            if self.log_path.exists():
                with open(self.log_path, "rb") as f:
                    for n, raw in enumerate(f, 1):
                        if not raw.strip():
                            continue
                        try:
                            e0 = json.loads(raw.decode("utf-8"))
                            if not isinstance(e0, dict):
                                raise TypeError("no es una anotación")
                            if not isinstance(e0.get("salidas", []), list) or not all(
                                    isinstance(x, dict) for x in e0.get("salidas") or []):
                                raise TypeError("salidas con formato incorrecto")
                            out.append(e0)
                        except (UnicodeDecodeError, json.JSONDecodeError, TypeError) as e:
                            why = ("codificación no válida" if isinstance(e, UnicodeDecodeError) else
                                   "JSON incompleto o dañado" if isinstance(e, json.JSONDecodeError) else
                                   f"estructura no válida ({e})")
                            problems.append(f"línea {n}: {why}")
                            out.append({"fecha": "", "accion": f"⚠ LÍNEA DAÑADA ({n})",
                                        "detalles": {"linea": n, "problema": why,
                                                     "contenido": raw.decode("utf-8", "replace").strip()[:2000]}})
        except OSError as e:
            problems.append(f"no se puede leer el registro: {e.strerror or e}")
            out.append({"fecha": "", "accion": "⚠ NO SE PUEDE LEER EL REGISTRO", "detalles": {"error": str(e)}})
        self.read_problems = problems
        for e in self.pending:
            out.append(dict(e, detalles=dict(e.get("detalles") or {}, pendiente="aún no guardada en la carpeta del caso")))
        return out

    def integrity_note(self) -> str:
        """Texto de aviso para informes si la última lectura no fue completa."""
        msg = []
        if self.read_problems:
            msg.append("REGISTRO INCOMPLETO O DAÑADO: " + "; ".join(self.read_problems))
        if self.pending:
            msg.append(f"{len(self.pending)} anotación(es) pendientes de guardar en la carpeta del caso")
        return " · ".join(msg)

    def export_csv(self, dest: str) -> None:
        cols = ["fecha", "accion", "usuario", "equipo", "entrada", "entrada_sha256", "salidas", "comando",
                "detalles", "modo", "motor", "software", "ffmpeg", "sistema"]
        with open(dest, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=";")
            entries = self.entries()
            if self.integrity_note():
                w.writerow(["AVISO: " + self.integrity_note()])
            w.writerow(cols)
            for e in entries:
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
