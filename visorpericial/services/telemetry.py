"""Datos que graba la cámara junto al vídeo: velocidad, posición, hora GPS y acelerómetro (0.16.0).

Los lee ExifTool («-ee3»), que conoce los formatos de las GoPro y de decenas de cámaras de coche. Aquí se colocan en el
tiempo del vídeo y se comprueban: la velocidad que declara la cámara se compara con la que sale de sus propias
posiciones, porque no todas anotan las mismas unidades. Nada se interpola: para cada instante se da la medida más
cercana y a cuánto tiempo está."""
from __future__ import annotations

import csv
import json
import math
import re
import statistics
from bisect import bisect_left
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from .. import tools

G = 9.80665
MAX_AGE = 2.0          # a más de estos segundos de la medida más cercana no se da ningún dato
_TAGS = ("SampleTime", "SampleDuration", "GPSDateTime", "GPSLatitude", "GPSLongitude", "GPSAltitude", "GPSSpeed",
         "GPSSpeedRef", "GPSSpeedX", "GPSSpeedY", "GPSTrack", "GPSMeasureMode", "GPSHPositioningError", "GPSDOP")
_REF = {"K": 1.0, "M": 1.609344, "N": 1.852, "km/h": 1.0, "mph": 1.609344, "knots": 1.852}


@dataclass
class Point:
    t: float                        # segundos desde el inicio del vídeo
    lat: float
    lon: float
    alt: float | None = None
    speed: float | None = None      # km/h, según la cámara
    calc: float | None = None       # km/h, calculada con las posiciones
    track: float | None = None
    when: datetime | None = None    # hora GPS (UTC)
    dist: float = 0.0               # metros recorridos desde el principio


@dataclass
class Telemetry:
    points: list[Point] = field(default_factory=list)
    accel: list[tuple[float, float]] = field(default_factory=list)   # (segundo, g): módulo de la aceleración
    exact: bool = True              # ¿los tiempos los da el archivo, o se han deducido de la hora GPS?
    device: str = ""
    no_fix: int = 0                 # medidas descartadas porque el receptor no tenía posición
    notes: list[str] = field(default_factory=list)

    def __post_init__(self):
        self._t = [p.t for p in self.points]
        self._ta = [t for t, _g in self.accel]

    def __bool__(self) -> bool:
        return bool(self.points or self.accel)

    def at(self, t: float) -> Point | None:
        i = _nearest(self._t, t)
        return self.points[i] if i is not None and abs(self._t[i] - t) <= MAX_AGE else None

    def accel_at(self, t: float) -> float | None:
        i = _nearest(self._ta, t)
        return self.accel[i][1] if i is not None and abs(self._ta[i] - t) <= 0.1 else None

    @property
    def peak(self) -> tuple[float, float] | None:
        """Instante de la mayor aceleración."""
        return max(self.accel, key=lambda x: x[1]) if self.accel else None

    def text_at(self, t: float) -> str:
        """Una línea para poner sobre el vídeo o en los datos impresos."""
        p = self.at(t)
        if not p:
            return ""
        out = [f"{p.speed:.1f} km/h"] if p.speed is not None else []
        out.append(f"{p.lat:.6f}, {p.lon:.6f}")
        if p.when:
            out.append(f"{p.when:%d/%m/%Y %H:%M:%S} UTC")
        return " · ".join(out)


def _nearest(ts: list[float], t: float) -> int | None:
    if not ts:
        return None
    i = bisect_left(ts, t)
    if i == 0:
        return 0
    return i if i < len(ts) and ts[i] - t < t - ts[i - 1] else i - 1


def meters(a: Point, b: Point) -> float:
    """Distancia sobre el terreno entre dos posiciones."""
    la, lb = math.radians(a.lat), math.radians(b.lat)
    h = math.sin((lb - la) / 2) ** 2 + math.cos(la) * math.cos(lb) * math.sin(math.radians(b.lon - a.lon) / 2) ** 2
    return 2 * 6371008.8 * math.asin(min(1.0, math.sqrt(h)))


def _num(v: str) -> float | None:
    try:
        x = float(v)
    except ValueError:
        return None
    return x if math.isfinite(x) else None


def _when(v: str) -> datetime | None:
    v = v.strip().rstrip("Z")
    for fmt in ("%Y:%m:%d %H:%M:%S.%f", "%Y:%m:%d %H:%M:%S"):
        try:
            d = datetime.strptime(v[:26], fmt)
            return d if d.year >= 1990 else None
        except ValueError:
            continue
    return None


def read(path: str, duration: float | None = None, progress=None, cancelled=None) -> Telemetry:
    """Todas las medidas del archivo (vacío si la cámara no graba ninguna)."""
    cmd = tools.find_exiftool()
    if not cmd:
        raise RuntimeError("Falta ExifTool: sin él no se pueden leer los datos de la cámara.")
    if progress:
        progress(0.05)
    base = cmd + ["-ee3", "-n", "-a", "-api", "largefilesupport=1", "-charset", "filename=utf8"]
    r = tools.run(base + ["-G0:1:3", "-s", "-Model", "-DeviceName"] + [f"-{t}" for t in _TAGS] + [str(path)], timeout=1800, check=False)
    docs, device = _parse(r.stdout.decode("utf-8", "replace"))
    if progress:
        progress(0.6)
    r = tools.run(base + ["-j", "-b", "-G1:3", "-SampleTime", "-SampleDuration", "-Accelerometer", str(path)], timeout=1800,
                  check=False)
    accel, note = _accelerations(r.stdout)
    tel = build(docs, duration, accel, device)
    if note:
        tel.notes.append(note)
    return tel


_LOADED: dict[tuple, Telemetry] = {}


def _ident(path: str) -> tuple | None:
    try:
        st = Path(path).stat()
    except OSError:
        return None
    return str(path), st.st_size, st.st_mtime_ns


def loaded(path: str | None) -> Telemetry | None:
    """Los datos de este archivo, si ya se han leído en esta sesión."""
    return _LOADED.get(_ident(path)) if path else None


def load(path: str, duration: float | None = None, progress=None, cancelled=None) -> Telemetry:
    """Como `read`, pero sin volver a leer un archivo que no ha cambiado."""
    key = _ident(path)
    if key not in _LOADED:
        tel = read(path, duration, progress, cancelled)
        while len(_LOADED) >= 8:
            _LOADED.pop(next(iter(_LOADED)))
        _LOADED[key] = tel
    return _LOADED[key]


def _parse(text: str) -> tuple[dict[str, dict], str]:
    """Las líneas «[grupo:Doc12]  Etiqueta  : valor» de ExifTool, por bloque de datos y en su orden."""
    docs: dict[str, dict] = {}
    device = ""
    for ln in text.splitlines():
        head, sep, value = ln.partition(": ")
        if not sep or not head.startswith("["):
            continue
        group, _x, tag = head[1:].partition("]")
        family, _x, doc = group.rpartition(":")
        tag, value = tag.strip(), value.strip()
        if tag in ("DeviceName", "Model"):
            if not device and not re.search(r"^Camera$|Settings|Calibration", value):
                device = value
            continue
        if not doc.startswith("Doc"):
            continue
        d = docs.setdefault(doc, {"gopro": False})
        d["gopro"] = d["gopro"] or family.startswith("GoPro")
        d.setdefault(tag, []).append(value)
    return docs, device


def build(docs: dict[str, dict], duration: float | None = None, accel=None, device: str = "") -> Telemetry:
    """Coloca las medidas en el tiempo del vídeo. Cada bloque puede llevar varias, repartidas en su duración."""
    raw: list[tuple[float | None, Point]] = []
    no_fix = 0
    timed = False
    for doc in sorted(docs, key=lambda x: [int(n) for n in x[3:].split("-") if n.isdigit()]):
        d = docs[doc]
        lat, lon = d.get("GPSLatitude", []), d.get("GPSLongitude", [])
        n = min(len(lat), len(lon))
        if not n:
            continue
        t0 = _num(d["SampleTime"][0]) if d.get("SampleTime") else None
        span = (_num(d["SampleDuration"][0]) if d.get("SampleDuration") else None) or 0.0
        timed = timed or t0 is not None

        def col(tag, i, many=n):
            v = d.get(tag, [])
            return v[i] if len(v) == many else v[0] if len(v) == 1 else None  # noqa: B023

        for i in range(n):
            la, lo = _num(lat[i]), _num(lon[i])
            mode = col("GPSMeasureMode", i)
            if la is None or lo is None or not (-90 <= la <= 90 and -180 <= lo <= 180) or (la == 0 and lo == 0) \
                    or mode == "0":
                no_fix += 1
                continue
            p = Point(0.0, la, lo)
            p.alt = _num(col("GPSAltitude", i) or "")
            v = _num(col("GPSSpeed", i) or "")
            if v is not None:
                # las GoPro la guardan en metros por segundo; para las demás cámaras ExifTool la da ya en km/h
                p.speed = v * (3.6 if d.get("gopro") else _REF.get(col("GPSSpeedRef", i) or "K", 1.0))
            else:  # drones: velocidad por ejes, en m/s
                x, y = _num(col("GPSSpeedX", i) or ""), _num(col("GPSSpeedY", i) or "")
                if x is not None and y is not None:
                    p.speed = math.hypot(x, y) * 3.6
            p.track = _num(col("GPSTrack", i) or "")
            whens = d.get("GPSDateTime", [])
            if len(whens) == n:
                p.when = _when(whens[i])
            elif whens and (w := _when(whens[0])):  # una hora para todo el bloque: es la de su primera medida
                p.when = w + timedelta(seconds=span * i / n)
            raw.append((None if t0 is None else t0 + span * i / n, p))
    tel_notes: list[str] = []
    if not timed and raw:
        _deduce_times(raw, duration, tel_notes)
    pts = []
    for t, p in raw:
        if t is not None:
            p.t = t
            pts.append(p)
    pts.sort(key=lambda p: p.t)
    out = Telemetry(pts, accel or [], timed or not raw, device, no_fix, tel_notes)
    _derive(out)
    return out


def _deduce_times(raw: list, duration: float | None, notes: list[str]):
    """Muchas cámaras de coche no dicen a qué instante del vídeo corresponde cada medida. Se supone que la primera es del
    principio y se usa la hora GPS (o, sin ella, se reparten por igual)."""
    first = next((p.when for _t, p in raw if p.when), None)
    last = next((p.when for _t, p in reversed(raw) if p.when), None)
    if first and last and last > first and all(p.when for _t, p in raw):
        for i, (_t, p) in enumerate(raw):
            raw[i] = ((p.when - first).total_seconds(), p)
        notes.append("El archivo no dice a qué instante del vídeo corresponde cada medida. Se ha supuesto que la primera es "
                     "del principio y se ha seguido la hora GPS: puede haber un desfase de uno o dos segundos.")
    else:
        step = duration / len(raw) if duration else 1.0
        for i, (_t, p) in enumerate(raw):
            raw[i] = (i * step, p)
        notes.append("El archivo no dice a qué instante del vídeo corresponde cada medida ni trae la hora: se han repartido "
                     "por igual a lo largo del vídeo. La posición en el tiempo es aproximada.")


def _derive(tel: Telemetry):
    """Distancia recorrida, velocidad según las posiciones y comprobación de las unidades de la declarada."""
    pts = tel.points
    if len(pts) < 2:
        return
    last = pts[0]
    for a, b in zip(pts, pts[1:]):
        step = meters(last, b)
        # parado, el GPS «baila» unos decímetros alrededor del punto: eso no es distancia recorrida
        if step > 1.5:
            b.dist, last = a.dist + step, b
        else:
            b.dist = a.dist
    lo = hi = 0
    for i, p in enumerate(pts):
        while pts[lo].t < p.t - 1.0:
            lo += 1
        while hi + 1 < len(pts) and pts[hi].t < p.t + 1.0:
            hi += 1
        dt = pts[hi].t - pts[lo].t
        if dt >= 0.9:
            # en línea recta entre los extremos: sumar los saltos del GPS parado daría una velocidad que no existe
            p.calc = meters(pts[lo], pts[hi]) / dt * 3.6
    pairs = [(p.speed, p.calc) for p in pts if p.speed is not None and p.calc is not None and p.calc > 15]
    if len(pairs) >= 5:
        ratio = statistics.median(a / b for a, b in pairs)
        if abs(ratio * 3.6 - 1) < 0.12:
            _scale(pts, 3.6)
            tel.notes.append("La cámara anota la velocidad en metros por segundo: se ha pasado a km/h (lo confirman sus "
                             "posiciones).")
        elif ratio < 0.45:
            tel.notes.append("Las posiciones saltan mucho más de lo que corresponde a la velocidad: el GPS estaba buscando señal. "
                             "El recorrido y la distancia no son fiables.")
        elif not 0.85 <= ratio <= 1.18:
            tel.notes.append(f"¡Atención! La velocidad que declara la cámara es {ratio:.2f} veces la que sale de sus propias "
                             "posiciones. Puede estar en otra unidad (millas, nudos) o ser errónea: no la use sin comprobarla.")
        else:
            tel.notes.append("La velocidad que declara la cámara concuerda con la calculada a partir de sus posiciones.")
    if tel.no_fix:
        tel.notes.append(f"Se han dejado fuera {tel.no_fix} medidas en las que el receptor GPS no tenía posición.")


def _scale(pts: list[Point], k: float):
    for p in pts:
        if p.speed is not None:
            p.speed *= k


def _accelerations(raw: bytes) -> tuple[list[tuple[float, float]], str]:
    """Módulo de la aceleración, en g, con su tiempo; y una nota si no se sabe interpretar."""
    try:
        data = json.loads(raw.decode("utf-8", "replace"))[0]
    except (ValueError, IndexError, TypeError):
        return [], ""
    docs: dict[str, dict] = {}
    for key, v in data.items():
        parts = key.split(":")
        doc = next((p for p in parts if p.startswith("Doc")), None)
        if doc:
            docs.setdefault(doc, {})[parts[-1]] = v
    out: list[tuple[float, float]] = []
    for d in docs.values():
        t0, val = d.get("SampleTime"), d.get("Accelerometer")
        if t0 is None or val is None:
            continue
        xs = val if isinstance(val, list) else str(val).split()
        try:
            xs = [float(x) for x in xs]
        except (TypeError, ValueError):
            continue
        n = len(xs) // 3
        span = float(d.get("SampleDuration") or 0)
        out += [(float(t0) + span * i / n, math.sqrt(sum(c * c for c in xs[3 * i:3 * i + 3]))) for i in range(n)]
    if len(out) < 3:
        return [], ""
    out.sort()
    # en reposo, el acelerómetro marca siempre 1 g: eso dice en qué unidad está
    mid = statistics.median(g for _t, g in out)
    if 8 <= mid <= 12:
        return [(t, g / G) for t, g in out], ""
    if 0.75 <= mid <= 1.3:
        return out, ""
    return [], "La cámara graba también un acelerómetro, pero en una unidad que no se reconoce: no se muestra."


# --------------------------------------------------------------------------- exportar

def write_csv(tel: Telemetry, dest: str, frame_of=None):
    """Una fila por medida. `frame_of(t)` da el fotograma que se ve en ese instante."""
    with open(dest, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["tiempo_s", "fotograma", "latitud", "longitud", "altitud_m", "velocidad_camara_kmh",
                    "velocidad_por_posiciones_kmh", "rumbo_grados", "distancia_recorrida_m", "hora_gps_utc", "aceleracion_g"])
        num = lambda v, n: "" if v is None else f"{v:.{n}f}"  # noqa: E731
        for p in tel.points:
            w.writerow([f"{p.t:.3f}", frame_of(p.t) if frame_of else "", f"{p.lat:.7f}", f"{p.lon:.7f}", num(p.alt, 1),
                        num(p.speed, 2), num(p.calc, 2), num(p.track, 1), f"{p.dist:.1f}",
                        p.when.isoformat(timespec="milliseconds") + "Z" if p.when else "", num(tel.accel_at(p.t), 2)])


def write_gpx(tel: Telemetry, dest: str, name: str):
    from xml.sax.saxutils import escape
    rows = []
    for p in tel.points:
        rows.append(f'<trkpt lat="{p.lat:.7f}" lon="{p.lon:.7f}">' + (f"<ele>{p.alt:.1f}</ele>" if p.alt is not None else "")
                    + (f"<time>{p.when.isoformat(timespec='milliseconds')}Z</time>" if p.when else "") + "</trkpt>")
    Path(dest).write_text('<?xml version="1.0" encoding="UTF-8"?>\n<gpx version="1.1" creator="Visor Pericial" '
                          'xmlns="http://www.topografix.com/GPX/1/1">\n<trk><name>' + escape(name) + "</name><trkseg>\n"
                          + "\n".join(rows) + "\n</trkseg></trk>\n</gpx>\n", encoding="utf-8")


def summary(tel: Telemetry) -> list[tuple[str, str]]:
    """Resumen para la ventana, el informe del caso y el registro."""
    from ..media import human_time
    rows: list[tuple[str, str]] = []
    if tel.device:
        rows.append(("Cámara", tel.device))
    pts = tel.points
    if pts:
        gap = statistics.median(b.t - a.t for a, b in zip(pts, pts[1:])) if len(pts) > 1 else 0
        rows.append(("Medidas", f"{len(pts)}" + (f" (unas {1 / gap:.0f} por segundo)" if 0 < gap < 0.7 else
                                                 f" (una cada {gap:.1f} s)" if gap else "")))
        fast = max((p for p in pts if p.speed is not None), key=lambda p: p.speed, default=None)
        if fast:
            rows.append(("Velocidad máxima", f"{fast.speed:.1f} km/h, en {human_time(fast.t)}"))
        rows.append(("Distancia recorrida", f"{pts[-1].dist:.0f} m"))
        whens = [p.when for p in pts if p.when]
        if whens:
            rows.append(("Hora GPS (UTC)", f"de {whens[0]:%d/%m/%Y %H:%M:%S} a {whens[-1]:%H:%M:%S}"))
    if tel.peak:
        rows.append(("Aceleración máxima", f"{tel.peak[1]:.1f} g, en {human_time(tel.peak[0])}"))
    return rows
