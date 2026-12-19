"""Datos del caso que no son registro de custodia (F5): clasificación de archivos (favorito, estado, nota)
e historial de archivos y posiciones. Se guardan en la carpeta del caso, sin tocar los originales, con
escritura atómica. Con el modo privacidad activado no se escribe el historial."""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

SCHEMA = 1


def _load(path: Path) -> tuple[dict, str | None]:
    """(datos, problema). Que falte el archivo no es un problema; dañado o de una versión posterior sí, y
    entonces ese archivo NO se vuelve a escribir (se conserva tal cual)."""
    if not path.exists():
        return {}, None
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        return {}, f"{path.name} no se puede leer ({e}); se conserva sin cambios"
    if not isinstance(d, dict):
        return {}, f"{path.name} no tiene el formato esperado; se conserva sin cambios"
    sc = d.get("schema")
    if isinstance(sc, int) and sc > SCHEMA:
        return {}, f"{path.name} es de una versión posterior del programa (esquema {sc}); se conserva sin cambios"
    if sc != SCHEMA:
        return {}, f"{path.name} tiene un esquema no compatible ({sc}); se conserva sin cambios"
    return d, None


def _save(path: Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(dict(data, schema=SCHEMA), ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


class CaseState:
    def __init__(self, case_root: str | Path):
        self.root = Path(case_root)
        self.cls_path = self.root / "clasificacion.json"
        self.hist_path = self.root / "historial.json"
        d, self.cls_problem = _load(self.cls_path)
        self.cls: dict[str, dict] = d.get("files", {}) if isinstance(d.get("files", {}), dict) else {}
        h, self.hist_problem = _load(self.hist_path)
        self.history: list[dict] = h.get("items", []) if isinstance(h.get("items", []), list) else []
        self.last_error: str | None = None

    @property
    def problems(self) -> list[str]:
        return [p for p in (self.cls_problem, self.hist_problem) if p]

    @staticmethod
    def _key(path: str) -> str:
        return os.path.abspath(path)

    def apply(self, e):
        """Aplica la clasificación del caso partiendo de cero (nada se hereda de otro caso: tampoco la nota)."""
        e.favorite, e.status, e.note = False, "sin_revisar", ""
        c = self.cls.get(self._key(e.path))
        if c:
            e.favorite = bool(c.get("favorite", False))
            e.status = c.get("status") or "sin_revisar"
            e.note = c.get("note") or ""

    def store(self, e) -> bool:
        if self.cls_problem:
            self.last_error = f"No se guardó la clasificación: {self.cls_problem}."
            return False
        k = self._key(e.path)
        if not e.favorite and e.status == "sin_revisar" and not e.note:
            self.cls.pop(k, None)
        else:
            self.cls[k] = {"favorite": bool(e.favorite), "status": e.status, "note": e.note or ""}
        try:
            _save(self.cls_path, {"files": self.cls})
        except OSError as ex:
            self.last_error = f"No se pudo guardar la clasificación en la carpeta del caso: {ex}"
            return False
        self.last_error = None
        return True

    def visit(self, path: str, t: float | None, private: bool) -> bool:
        if private or not path or self.hist_problem:
            return not self.hist_problem
        k = self._key(path)
        self.history = [h for h in self.history if h.get("path") != k][-199:]
        self.history.append({"path": k, "t": None if t is None else round(float(t), 6),
                             "when": datetime.now().astimezone().isoformat(timespec="seconds")})
        try:
            _save(self.hist_path, {"items": self.history})
        except OSError as ex:
            self.last_error = f"No se pudo guardar el historial en la carpeta del caso: {ex}"
            return False
        return True

    def clear_history(self) -> bool:
        self.history = []
        if self.hist_problem:
            return False  # un historial ilegible o de otra versión no se borra
        try:
            self.hist_path.unlink(missing_ok=True)
        except OSError as ex:
            self.last_error = f"No se pudo borrar el historial: {ex}"
            return False
        return True
