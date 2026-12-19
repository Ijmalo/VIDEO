"""Marcadores temporales y cronología (F5), guardados en el caso (`marcadores.json`, esquema versionado,
escritura atómica). Un marcador es provisional mientras el índice de fotogramas no es exacto o falta la
huella del archivo: así se ve que su ordinal o su identidad aún no están verificados.
Cada archivo (cámara) tiene su propia cronología: nunca se supone que dos relojes coinciden."""
from __future__ import annotations

import json
import os
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

SCHEMA = 1
FILE = "marcadores.json"

CATEGORIES = {
    "evento": ("Evento", "#FFCC00"), "aparicion": ("Aparición", "#34C759"), "frenada": ("Frenada observable", "#FF9500"),
    "semaforo": ("Cambio semafórico", "#AF52DE"), "contacto": ("Primer contacto", "#FF3B30"),
    "separacion": ("Separación", "#0A84FF"), "final": ("Posición final", "#8E8E93"), "otro": ("Otro", "#FFFFFF"),
}


@dataclass
class TemporalMarker:
    path: str
    t: float                       # segundos desde el inicio del archivo
    ordinal: int | None = None     # fotograma (si se conocía)
    pts: float | None = None       # PTS absoluto (como ffprobe)
    name: str = ""
    category: str = "evento"
    color: str = ""
    comment: str = ""
    sha256: str | None = None
    sig: str | None = None
    exact_index: bool = False
    mismatch: str | None = None    # identidad incompatible (otra huella o archivo cambiado): prioritario
    created: str = field(default_factory=lambda: datetime.now().astimezone().isoformat(timespec="seconds"))
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    @property
    def provisional(self) -> bool:
        return bool(self.mismatch) or not (self.exact_index and self.sha256)

    @property
    def colour(self) -> str:
        return self.color or CATEGORIES.get(self.category, CATEGORIES["otro"])[1]

    def status(self) -> str:
        if self.mismatch:
            return "Identidad incompatible (" + self.mismatch + ")"
        if self.provisional:
            why = []
            if not self.exact_index:
                why.append("índice provisional")
            if not self.sha256:
                why.append("sin huella")
            return "Provisional (" + ", ".join(why) + ")"
        return "Verificado"


class MarkerStore:
    def __init__(self, case_root: str | Path):
        self.root = Path(case_root)
        self.path = self.root / FILE
        self.items: list[TemporalMarker] = []
        self.problem: str | None = None
        self.load()

    # rutas relativas al caso cuando es posible (la carpeta del caso se puede mover entera)
    def _rel(self, p: str) -> str:
        try:
            return os.path.relpath(p, self.root) if Path(p).is_absolute() and \
                os.path.commonpath([os.path.abspath(p), str(self.root.resolve())]) == str(self.root.resolve()) else p
        except ValueError:
            return p

    def _abs(self, p: str) -> str:
        return p if Path(p).is_absolute() else str((self.root / p).resolve())

    def load(self):
        self.items = []
        if not self.path.is_file():
            return
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(d, dict) or d.get("schema") != SCHEMA:
                raise ValueError(f"esquema {d.get('schema') if isinstance(d, dict) else '?'} no compatible")
            known = set(TemporalMarker.__dataclass_fields__)
            for x in d.get("markers", []):
                x = {k: v for k, v in x.items() if k in known}
                x["path"] = self._abs(str(x.get("path", "")))
                x["t"] = float(x.get("t", 0.0))
                self.items.append(TemporalMarker(**x))
        except Exception as e:  # noqa: BLE001 - se conserva el archivo, nunca se sobrescribe a ciegas
            self.problem = f"No se pudieron leer los marcadores del caso ({e}). El archivo se conserva."
            self.items = []

    def save(self):
        if self.problem:
            return  # no se pisa un archivo que no se pudo leer
        data = {"schema": SCHEMA, "markers": [dict(asdict(m), path=self._rel(m.path)) for m in self.items]}
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f".{FILE}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def add(self, m: TemporalMarker) -> TemporalMarker:
        if not m.name:
            n = 1 + sum(1 for x in self.items if x.path == m.path)
            m.name = f"{CATEGORIES.get(m.category, CATEGORIES['otro'])[0]} {n}"
        self.items.append(m)
        self.save()
        return m

    def remove(self, mid: str):
        self.items = [m for m in self.items if m.id != mid]
        self.save()

    def get(self, mid: str) -> TemporalMarker | None:
        return next((m for m in self.items if m.id == mid), None)

    def update(self, mid: str, **kw):
        m = self.get(mid)
        if m is None:
            return
        for k, v in kw.items():
            setattr(m, k, v)
        self.save()

    def for_path(self, path: str | None) -> list[TemporalMarker]:
        if not path:
            return []
        p = os.path.abspath(path)
        return sorted((m for m in self.items if os.path.abspath(m.path) == p), key=lambda m: m.t)

    def paths(self) -> set[str]:
        return {os.path.abspath(m.path) for m in self.items}

    def verify(self, path: str, sha: str | None, sig: str | None, exact: bool, times=None):
        """Al conocerse la huella o el índice exacto se actualizan los marcadores de ese archivo.

        La identidad manda: si la huella guardada no coincide, o si el archivo cambió (otra firma) antes de que
        el marcador tuviera huella, el marcador queda en «Identidad incompatible» (estado propio, aparte del
        comentario del perito) y no se le completa nada. Si se vuelve al archivo correcto, se recupera."""
        import bisect
        changed = False

        def setm(m, v):
            nonlocal changed
            if m.mismatch != v:
                m.mismatch, changed = v, True

        for m in self.for_path(path):
            if sha and m.sha256:
                if m.sha256 != sha:
                    setm(m, "la huella SHA-256 del archivo no es la del marcador")
                    continue
                setm(m, None)  # el contenido es el mismo (aunque la fecha cambie)
                if sig and m.sig != sig:
                    m.sig, changed = sig, True
            elif m.sig and sig and m.sig != sig:
                setm(m, "el archivo cambió antes de tener huella; no se puede comprobar")
                continue
            elif m.mismatch:
                continue
            if sha and not m.sha256:
                m.sha256, changed = sha, True
            if sig and not m.sig:
                m.sig, changed = sig, True
            if exact and not m.exact_index and times:
                # el ordinal se recalcula con el índice exacto a partir del tiempo
                i = max(0, bisect.bisect_right(times, m.t + 1e-6) - 1)
                m.ordinal, m.exact_index, changed = i, True, True
        if changed:
            self.save()


# ---------------------------------------------------------------------- cronología
def chronology(markers: list[TemporalMarker], zero_id: str | None = None, times=None) -> list[dict]:
    """Filas de la cronología de UN archivo: tiempo relativo con signo respecto al cero, intervalo con el
    anterior y nº de fotogramas (solo si el índice es exacto y se conoce el ordinal de ambos)."""
    ms = sorted(markers, key=lambda m: m.t)
    zero = next((m for m in ms if m.id == zero_id), ms[0] if ms else None)
    rows = []
    prev = None
    for m in ms:
        r = {"id": m.id, "nombre": m.name, "categoria": CATEGORIES.get(m.category, ("?",))[0], "t": m.t,
             "pts": m.pts, "fotograma": m.ordinal, "estado": m.status(), "comentario": m.comment,
             "rel": (m.t - zero.t) if zero else None, "intervalo": (m.t - prev.t) if prev else None,
             "fotogramas_desde_anterior": None, "cero": zero is not None and m.id == zero.id}
        if prev is not None and m.exact_index and prev.exact_index and m.ordinal is not None and prev.ordinal is not None:
            r["fotogramas_desde_anterior"] = m.ordinal - prev.ordinal
        rows.append(r)
        prev = m
    return rows


def fmt_signed(t: float | None) -> str:
    if t is None:
        return ""
    s = "−" if t < 0 else "+"
    return f"{s}{abs(t):.3f} s"
