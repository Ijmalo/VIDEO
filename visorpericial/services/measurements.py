"""Mediciones A/B múltiples con sensibilidad (F6).

Δt = |PTS_B − PTS_A| con los tiempos reales del archivo (nunca la frecuencia nominal si hay PTS válidos) y
velocidad media en km/h = 3,6 × distancia (m) / Δt. Si Δt es nulo no se calcula velocidad.
La sensibilidad recalcula moviendo A y B por separado ±k fotogramas con sus PTS verdaderos: muestra cómo
cambia el resultado al equivocarse de fotograma; no es una incertidumbre formal.
Una línea en píxeles no da metros: la distancia la aporta el perito (medida o calibración aparte)."""
from __future__ import annotations

import json
import os
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

SCHEMA = 1
FILE = "mediciones.json"
COLORS = ["#22d3ee", "#f472b6", "#a3e635", "#fbbf24", "#c084fc", "#fb7185"]


def speed_kmh(dist_m: float | None, dt: float | None) -> float | None:
    if not dist_m or dt is None or dt <= 0:
        return None
    return 3.6 * float(dist_m) / float(dt)


def evaluate(times: list[float], a: int, b: int, dist_m: float | None = None, near_dup=None,
             exact_index: bool = True) -> dict:
    """Resultado de una medición con sus advertencias."""
    n = len(times)
    if not (0 <= a < n and 0 <= b < n):
        return {"ok": False, "motivo": "A o B fuera del vídeo"}
    lo, hi = sorted((a, b))
    dt = abs(times[b] - times[a])
    warn = []
    if dt <= 0:
        warn.append("A y B tienen el mismo tiempo (PTS iguales): no se puede calcular una velocidad.")
    seg = [times[i + 1] - times[i] for i in range(lo, hi)]
    if any(x <= 0 for x in seg):
        warn.append("Hay fotogramas con el mismo tiempo entre A y B.")
    cad = local_cadence(times, lo, hi)
    if seg and cad:
        odd = [x for x in seg if x > 0 and (x > cad * 1.5 or x < cad * 0.5)]
        if odd:
            big = max(odd, key=lambda x: abs(x - cad))
            warn.append(f"Hay saltos de tiempo: {len(odd)} intervalo(s) atípico(s) entre A y B (p. ej. {big * 1000:.1f} ms frente a una "
                        f"cadencia local de {cad * 1000:.1f} ms): tiempos irregulares o huecos. Por sí solo no prueba "
                        "que se perdieran fotogramas.")
    if near_dup is not None and hi < len(near_dup) and any(near_dup[i] for i in range(lo + 1, hi + 1)):
        warn.append("Hay imágenes repetidas entre A y B: el movimiento pudo no registrarse en cada fotograma.")
    if not exact_index:
        warn.append("Índice provisional (análisis sin terminar): los tiempos pueden cambiar al verificarlo.")
    return {"ok": True, "a": a, "b": b, "ta": times[a], "tb": times[b], "intervalos": hi - lo, "dt": dt,
            "sentido": "B posterior a A" if b > a else ("B anterior a A" if b < a else "mismo fotograma"),
            "kmh": speed_kmh(dist_m, dt), "ms": (dist_m / dt) if dist_m and dt > 0 else None, "avisos": warn}


def local_cadence(times: list[float], lo: int, hi: int, window: int = 12) -> float | None:
    """Cadencia típica alrededor del tramo A–B: mediana de los intervalos positivos de los fotogramas
    vecinos (hasta `window` a cada lado) y del propio tramo. Robusta frente a un hueco aislado, que en la
    mediana del tramo solo (o con un único intervalo) pasaría desapercibido."""
    n = len(times)
    i0, i1 = max(0, lo - window), min(n - 1, hi + window)
    d = sorted(times[i + 1] - times[i] for i in range(i0, i1) if times[i + 1] > times[i])
    if not d:
        return None
    m = len(d) // 2
    return d[m] if len(d) % 2 else (d[m - 1] + d[m]) / 2


def check_saved(m, times: list[float], sha: str | None) -> dict:
    """Comprueba una medición guardada contra el archivo abierto, SIN recalcularla en silencio.
    estado: «ok», «sin_huella» (no se puede comprobar el contenido), «huella» (otro contenido: solo
    revisión), «indice» (el índice no llega a A/B) o «tiempos» (los PTS de A/B ya no son los guardados)."""
    n = len(times)
    if m.sha256 and sha and m.sha256 != sha:
        return {"estado": "huella", "motivo": "el archivo abierto tiene otro contenido (SHA-256 distinto)"}
    if not (0 <= m.a < n and 0 <= m.b < n):
        return {"estado": "indice", "motivo": "el índice de fotogramas aún no cubre esta medición"}
    da, db = times[m.a] - m.ta, times[m.b] - m.tb
    if abs(da) > 1e-6 or abs(db) > 1e-6:
        return {"estado": "tiempos", "motivo": "los tiempos de A o B no coinciden con los guardados",
                "ta_ahora": times[m.a], "tb_ahora": times[m.b], "da": da, "db": db}
    if not (m.sha256 and sha):
        return {"estado": "sin_huella", "motivo": "falta la huella para comprobar que es el mismo archivo"}
    return {"estado": "ok"}


def sensitivity(times: list[float], a: int, b: int, dist_m: float | None, k: int = 1) -> dict:
    """Todas las combinaciones A±i, B±j (|i|,|j| ≤ k) con sus PTS verdaderos. Excluye las que salen del vídeo
    o dan Δt nulo, y lo dice."""
    rows, excl = [], []
    n = len(times)
    for da in range(-k, k + 1):
        for db in range(-k, k + 1):
            aa, bb = a + da, b + db
            if not (0 <= aa < n and 0 <= bb < n):
                excl.append((da, db, "fuera del vídeo"))
                continue
            dt = abs(times[bb] - times[aa])
            if dt <= 0:
                excl.append((da, db, "Δt nulo"))
                continue
            rows.append({"da": da, "db": db, "a": aa, "b": bb, "dt": dt, "kmh": speed_kmh(dist_m, dt)})
    sp = [r["kmh"] for r in rows if r["kmh"] is not None]
    dts = [r["dt"] for r in rows]
    return {"k": k, "filas": rows, "excluidas": excl,
            "dt_min": min(dts) if dts else None, "dt_max": max(dts) if dts else None,
            "kmh_min": min(sp) if sp else None, "kmh_max": max(sp) if sp else None,
            "nota": "Sensibilidad a la elección de fotograma (±%d); no es una incertidumbre formal." % k}


@dataclass
class Measurement:
    path: str
    a: int
    b: int
    ta: float
    tb: float
    dist_m: float = 0.0
    name: str = ""
    color: str = ""
    notes: str = ""
    sha256: str | None = None
    dist_source: str = ""          # procedencia de la distancia (plano, cinta, calibración…)
    exact_index: bool = False
    created: str = field(default_factory=lambda: datetime.now().astimezone().isoformat(timespec="seconds"))
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])


class MeasureStore:
    def __init__(self, case_root: str | Path):
        self.root = Path(case_root)
        self.path = self.root / FILE
        self.items: list[Measurement] = []
        self.problem: str | None = None
        if self.path.is_file():
            try:
                d = json.loads(self.path.read_text(encoding="utf-8"))
                if d.get("schema") != SCHEMA:
                    raise ValueError(f"esquema {d.get('schema')}")
                known = set(Measurement.__dataclass_fields__)
                self.items = [Measurement(**{k: v for k, v in x.items() if k in known}) for x in d.get("items", [])]
            except Exception as e:  # noqa: BLE001
                self.problem = f"No se pudieron leer las mediciones guardadas ({e}); el archivo se conserva."

    def save(self):
        if self.problem:
            return
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f".{FILE}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"schema": SCHEMA, "items": [asdict(m) for m in self.items]}, ensure_ascii=False,
                                  indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def add(self, m: Measurement) -> Measurement:
        same = [x for x in self.items if os.path.abspath(x.path) == os.path.abspath(m.path)]
        if not m.name:
            m.name = f"Medición {len(same) + 1}"
        if not m.color:
            m.color = COLORS[len(same) % len(COLORS)]
        self.items.append(m)
        self.save()
        return m

    def for_path(self, path: str | None) -> list[Measurement]:
        if not path:
            return []
        p = os.path.abspath(path)
        return [m for m in self.items if os.path.abspath(m.path) == p]

    def get(self, mid: str) -> Measurement | None:
        return next((m for m in self.items if m.id == mid), None)

    def remove(self, mid: str):
        self.items = [m for m in self.items if m.id != mid]
        self.save()
