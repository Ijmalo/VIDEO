"""Documento de marcas serializable, sin widgets.

Coordenadas: espacio canónico = imagen decodificada a resolución nativa, ya con la orientación del
origen aplicada (EXIF) y ANTES del giro manual y del recorte. Se guardan normalizadas de 0 a 1 sobre los
bordes de la imagen (x = u·ancho, y = v·alto). Los grosores y tamaños se guardan en proporción al lado
corto de esa base, así la marca se ve igual en la vista reducida del editor y en la salida completa."""
from __future__ import annotations

import copy
import itertools
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

SCHEMA = 1
RENDER_VERSION = 1

# tipo → (nombre visible, número de puntos al crear: 2 = arrastre, 0 = clic a clic / trazo)
KINDS: dict[str, str] = {
    "arrow": "Flecha", "line": "Línea", "curve_arrow": "Flecha curva", "curve": "Curva",
    "rect": "Rectángulo", "rrect": "Rectángulo redondeado", "ellipse": "Elipse", "triangle": "Triángulo",
    "rhombus": "Rombo", "star": "Estrella", "impact": "Impacto", "polygon": "Polígono",
    "freehand": "Dibujo libre", "highlighter": "Resaltador", "text": "Texto", "callout": "Llamada",
    "stamp": "Sello", "pixelate": "Pixelado", "blur": "Desenfoque", "mask": "Cubierta opaca",
    "ruler": "Regla",
}
PRIVACY = frozenset({"pixelate", "blur", "mask"})      # ocultación: se componen antes que las marcas
LINEAR = frozenset({"arrow", "line", "curve_arrow", "curve", "ruler"})
CURVED = frozenset({"curve_arrow", "curve"})
BOXED = frozenset({"rect", "rrect", "ellipse", "triangle", "rhombus", "star", "impact", "text", "callout",
                   "stamp", "pixelate", "blur", "mask"})
PATHS = frozenset({"polygon", "freehand", "highlighter"})
SENSITIVE_TEXT = frozenset({"text", "callout", "stamp"})  # su contenido nunca se recuerda entre casos

DEFAULT_STYLE: dict = {
    "color": "#FFCC00", "width_rel": 0.004, "opacity": 1.0, "halo": True, "halo_color": "#000000",
    "dash": "solid", "head": "end", "fill": None, "font_rel": 0.035, "bold": True, "align": "left",
    "bg": None, "border": False, "shape": "circle", "block_rel": 0.02, "radius_rel": 0.012,
    "mask_shape": "rect", "corner_rel": 0.15, "shadow": False,
    "line": None,      # línea de la caja de texto o llamada (None = sin línea)
    "outline": None,   # línea alrededor de una ocultación (None = ninguna, lo normal)
}
TOOL_STYLE: dict[str, dict] = {
    "highlighter": {"color": "#FFEB3B", "width_rel": 0.02, "opacity": 0.4, "halo": False},
    "mask": {"color": "#000000", "fill": "#000000", "halo": False},
    "pixelate": {"halo": False}, "blur": {"halo": False},
    "ruler": {"color": "#00E5FF", "width_rel": 0.0025, "head": "none"},
    "stamp": {"color": "#FFCC00", "fill": "#000000", "font_rel": 0.03},
    "text": {"color": "#FFFFFF", "bg": "#000000", "halo": False},
    "callout": {"color": "#FFFFFF", "bg": "#000000", "border": True, "halo": False},
    "line": {"head": "none"}, "curve": {"head": "none"},
}

_ids = itertools.count(1)


@dataclass
class Mark:
    kind: str
    pts: list[list[float]] = field(default_factory=list)   # canónicas 0–1
    ctrl: list[float] | None = None                         # control de la Bézier cuadrática
    text: str = ""
    style: dict = field(default_factory=dict)
    name: str = ""
    visible: bool = True
    locked: bool = False
    id: str = ""

    def __post_init__(self):
        if not self.id:
            self.id = f"m{next(_ids)}"
        st = dict(DEFAULT_STYLE)
        st.update(TOOL_STYLE.get(self.kind, {}))
        st.update(self.style or {})
        self.style = st

    @property
    def privacy(self) -> bool:
        return self.kind in PRIVACY

    def label(self) -> str:
        base = self.name or KINDS.get(self.kind, self.kind)
        if self.kind in SENSITIVE_TEXT and self.text and not self.name:
            base += f" «{self.text.splitlines()[0][:18]}»"
        return base

    def bbox(self) -> tuple[float, float, float, float]:
        ps = list(self.pts) + ([self.ctrl] if self.ctrl else [])
        if not ps:
            return (0.0, 0.0, 0.0, 0.0)
        xs, ys = [p[0] for p in ps], [p[1] for p in ps]
        return (min(xs), min(ys), max(xs), max(ys))

    def to_dict(self) -> dict:
        d = {"id": self.id, "kind": self.kind, "name": self.name, "visible": self.visible,
             "locked": self.locked, "points": [[round(a, 7), round(b, 7)] for a, b in self.pts],
             "style": dict(self.style)}
        if self.ctrl is not None:
            d["control"] = [round(self.ctrl[0], 7), round(self.ctrl[1], 7)]
        if self.text:
            d["text"] = self.text
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Mark":
        kind = str(d.get("kind", ""))
        if kind not in KINDS:
            raise ValueError(f"tipo de marca desconocido: {kind!r}")
        pts = [[float(p[0]), float(p[1])] for p in d.get("points", [])]
        ctrl = d.get("control")
        return cls(kind=kind, pts=pts, ctrl=[float(ctrl[0]), float(ctrl[1])] if ctrl else None,
                   text=str(d.get("text", "")), style=dict(d.get("style") or {}), name=str(d.get("name", "")),
                   visible=bool(d.get("visible", True)), locked=bool(d.get("locked", False)),
                   id=str(d.get("id") or ""))

    def clone(self, new_id: bool = False) -> "Mark":
        m = copy.deepcopy(self)
        if new_id:
            m.id = f"m{next(_ids)}"
        return m


@dataclass
class MarkDoc:
    source: dict = field(default_factory=dict)      # kind, path, sha256, file_sig, width, height
    frame: dict | None = None                       # vídeo: stream_index, ordinal, pts, relative_seconds…
    view: dict = field(default_factory=dict)        # rotation, crop, adjustments (visor), filters
    image: dict = field(default_factory=dict)       # correcciones hechas dentro del editor
    marks: list[Mark] = field(default_factory=list)
    case_id: str | None = None
    stamp_next: int = 1                             # siguiente número de sello (no renumera los existentes)

    def to_dict(self) -> dict:
        return {"schema": SCHEMA, "render_version": RENDER_VERSION, "case_id": self.case_id,
                "source": dict(self.source), "frame": copy.deepcopy(self.frame), "view": copy.deepcopy(self.view),
                "image": dict(self.image), "objects": [m.to_dict() for m in self.marks],
                "stamp_next": self.stamp_next}

    @classmethod
    def from_dict(cls, d: dict) -> "MarkDoc":
        if not isinstance(d, dict):
            raise ValueError("el borrador no es un documento de marcas")
        sc = d.get("schema")
        if sc != SCHEMA:
            raise ValueError(f"esquema de borrador no compatible ({sc}); se esperaba {SCHEMA}")
        return cls(source=dict(d.get("source") or {}), frame=d.get("frame"), view=dict(d.get("view") or {}),
                   image=dict(d.get("image") or {}), marks=[Mark.from_dict(x) for x in d.get("objects", [])],
                   case_id=d.get("case_id"), stamp_next=int(d.get("stamp_next", 1) or 1))

    def find(self, mid: str) -> Mark | None:
        return next((m for m in self.marks if m.id == mid), None)

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for m in self.marks:
            if m.visible:
                out[m.kind] = out.get(m.kind, 0) + 1
        return out


def save_json_atomic(path: Path, data: dict):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)
