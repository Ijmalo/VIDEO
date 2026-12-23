"""Lo marcado en cada vídeo (tramo, segmentos, puntos A y B, distancia, proporción), guardado en el caso (0.14.1).

Antes solo vivía en la pestaña: al pasar a otro archivo de la lista o cerrar el programa se perdía sin aviso. Se
guardan el número de fotograma y su TIEMPO: si el índice cambia (provisional o exacto), manda el tiempo. En modo
privacidad se conserva solo en memoria."""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from .case_state import _load, _save

FILE = "trabajo.json"
FIELDS = ("in", "out", "segments", "a", "b", "dist", "src", "aspect")


def is_empty(work: dict) -> bool:
    return not any(work.get(k) for k in FIELDS)


class WorkStore:
    def __init__(self, case_root: str | Path):
        self.path = Path(case_root) / FILE
        d, self.problem = _load(self.path)
        files = d.get("files", {})
        self.files: dict[str, dict] = files if isinstance(files, dict) else {}
        self._memory: dict[str, dict] = {}  # modo privacidad: no se escribe
        self.last_error: str | None = None

    @staticmethod
    def _key(path: str) -> str:
        return os.path.abspath(path)

    def get(self, path: str) -> dict | None:
        k = self._key(path)
        w = self._memory.get(k) or self.files.get(k)
        return w if isinstance(w, dict) else None

    def put(self, path: str, sig: str | None, work: dict, private: bool = False) -> bool:
        """Guarda lo marcado (o lo quita si no hay nada). False si no se pudo escribir."""
        self.last_error = None
        k = self._key(path)
        old = self.get(path)
        new = {f: work.get(f) for f in FIELDS}
        if is_empty(new):
            if old is None or old.get("sig") != sig:
                return True  # nada que quitar, o es de otra versión del archivo: no se toca
            new = None
        elif old and old.get("sig") == sig and all(old.get(f) == new[f] for f in FIELDS):
            return True  # sin cambios: no se escribe
        else:
            new.update(sig=sig, when=datetime.now().astimezone().isoformat(timespec="seconds"))
        if private:
            self._memory[k] = new or {"sig": sig}
            return True
        self._memory.pop(k, None)
        if new is None:
            self.files.pop(k, None)
        else:
            self.files[k] = new
        if self.problem:
            self.last_error = f"No se guardó lo marcado en el vídeo: {self.problem}."
            return False
        try:
            _save(self.path, {"files": self.files})
        except OSError as ex:
            self.last_error = f"No se pudo guardar lo marcado en la carpeta del caso: {ex}"
            return False
        return True
