"""Datos del caso que no son registro de custodia (F5): clasificación de archivos (favorito, estado, nota)
e historial de archivos y posiciones. Se guardan en la carpeta del caso, sin tocar los originales, con
escritura atómica. Con el modo privacidad activado no se escribe el historial."""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

SCHEMA = 1


def _load(path: Path) -> dict:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) and d.get("schema") == SCHEMA else {}
    except Exception:
        return {}


def _save(path: Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(dict(data, schema=SCHEMA), ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


class CaseState:
    def __init__(self, case_root: str | Path):
        self.root = Path(case_root)
        self.cls_path = self.root / "clasificacion.json"
        self.hist_path = self.root / "historial.json"
        self.cls: dict[str, dict] = _load(self.cls_path).get("files", {})
        self.history: list[dict] = _load(self.hist_path).get("items", [])

    @staticmethod
    def _key(path: str) -> str:
        return os.path.abspath(path)

    def apply(self, e):
        c = self.cls.get(self._key(e.path))
        if c:
            e.favorite = bool(c.get("favorite", False))
            e.status = c.get("status", e.status) or e.status
            e.note = c.get("note", e.note) or e.note

    def store(self, e):
        k = self._key(e.path)
        if not e.favorite and e.status == "sin_revisar" and not e.note:
            self.cls.pop(k, None)
        else:
            self.cls[k] = {"favorite": bool(e.favorite), "status": e.status, "note": e.note or ""}
        try:
            _save(self.cls_path, {"files": self.cls})
        except OSError:
            pass

    def visit(self, path: str, t: float | None, private: bool):
        if private or not path:
            return
        k = self._key(path)
        self.history = [h for h in self.history if h.get("path") != k][-199:]
        self.history.append({"path": k, "t": None if t is None else round(float(t), 6),
                             "when": datetime.now().astimezone().isoformat(timespec="seconds")})
        try:
            _save(self.hist_path, {"items": self.history})
        except OSError:
            pass

    def clear_history(self):
        self.history = []
        try:
            self.hist_path.unlink(missing_ok=True)
        except OSError:
            pass
