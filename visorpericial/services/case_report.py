"""Informe del caso en un solo PDF (0.16.0): archivos examinados con sus huellas, imágenes, mediciones, cronología, datos
de la cámara y operaciones. Todo sale de lo que ya está guardado en la carpeta del caso; aquí solo se reúne.

`collect` lee el caso (rápido), `prepare` hace lo lento (huellas, miniaturas, fichas) y `body` escribe el documento."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from .. import media
from ..report import _esc, html_table
from . import log_view, manifest, measurements

FILE = "informe.json"      # datos de la portada, pies de foto y elección, para la próxima vez
SCHEMA = 1
PICTURE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".jxl", ".heic", ".avif"}
BULK = 12                  # una exportación con más imágenes que estas no se marca entera de entrada
PIXELS = (1700, 1700)      # resolución a la que se guardan las imágenes en el PDF
ROOM = (670, 370)          # lo que ocupan como mucho, a 96 puntos por pulgada: el ancho de la hoja, y dos por página
PAGE = 945                 # alto útil de la hoja, con la misma medida

FIELDS = (("titulo", "Título"), ("referencia", "Expediente o autos"), ("perito", "Autor del informe"),
          ("solicitante", "A petición de"))
SECTIONS = (("archivos", "Archivos examinados y sus huellas"), ("imagenes", "Imágenes"), ("mediciones", "Mediciones"),
            ("cronologia", "Marcadores y cronología"), ("camara", "Datos de la cámara (velocidad y GPS)"),
            ("operaciones", "Operaciones realizadas"), ("derivados", "Copias creadas y sus huellas"))


@dataclass
class Picture:
    path: str
    sha256: str | None
    action: str
    source: str            # nombre del archivo del que sale
    when: str
    frame: int | None = None
    t: float | None = None
    chosen: bool = True
    caption: str = ""

    def describe(self) -> str:
        bits = [self.action, f"de {self.source}" if self.source else ""]
        if self.frame is not None:
            bits.append(f"fotograma {self.frame}")
        if self.t is not None:
            bits.append(f"tiempo {media.human_time(self.t)}")
        return " · ".join(b for b in bits if b)


@dataclass
class Original:
    path: str
    sha256: str | None = None
    md5: str | None = None
    size: int | None = None
    first: str = ""        # fecha en que se abrió
    versions: list[str] = field(default_factory=list)  # huellas distintas que ha tenido esa ruta
    # lo que se averigua al preparar el informe
    check: str = ""
    facts: list[tuple[str, str]] = field(default_factory=list)
    camera: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class Data:
    root: Path
    entries: list[dict]
    note: str
    originals: list[Original]
    pictures: list[Picture]
    derived: list[dict]
    measures: list
    markers: list
    warnings: list[str] = field(default_factory=list)


def _same(p: str) -> str:
    return os.path.normcase(os.path.abspath(p))


def collect(case, marker_store=None) -> Data:
    entries = case.entries()
    current: dict[str, tuple[int, dict, dict]] = {}
    for n, e in enumerate(entries):
        for o in e.get("salidas") or []:
            if o.get("archivo"):
                current[_same(o["archivo"])] = (n, e, o)
    originals: dict[str, Original] = {}
    for e in entries:
        if not str(e.get("accion") or "").startswith("Archivo abierto") or not e.get("entrada"):
            continue
        key = _same(e["entrada"])
        if key in current:
            continue  # una copia hecha en el caso y vuelta a abrir: va con las copias, no con los originales
        d = e.get("detalles") if isinstance(e.get("detalles"), dict) else {}
        o = originals.setdefault(key, Original(e["entrada"], first=log_view.when(e.get("fecha"))))
        sha = e.get("entrada_sha256")
        if sha:
            if sha not in o.versions:
                o.versions.append(sha)
            o.sha256, o.md5, o.size = sha, d.get("md5"), d.get("tamaño_bytes")
    # imágenes: la última versión de cada archivo, en el orden en que se hicieron
    pictures: list[Picture] = []
    in_entry: dict[int, set[str]] = {}  # nombres de las imágenes que salieron de cada operación
    for n, e, o in sorted(current.values(), key=lambda x: x[0]):
        if Path(o["archivo"]).suffix.lower() not in PICTURE_EXTS:
            continue
        d = e.get("detalles") if isinstance(e.get("detalles"), dict) else {}
        if n not in in_entry:
            files = [Path(str(x.get("archivo") or "")) for x in e["salidas"]]
            in_entry[n] = {f.stem for f in files if f.suffix.lower() in PICTURE_EXTS}
        names = in_entry[n]
        printed = f"{Path(o['archivo']).stem}_con_datos" in names
        one = d.get("fotograma") if isinstance(d.get("fotograma"), int) else None
        t = d.get("tiempo") if isinstance(d.get("tiempo"), (int, float)) else None
        pictures.append(Picture(o["archivo"], o.get("sha256"), str(e.get("accion") or ""),
                                log_view.file_name(str(e.get("entrada") or "").split(" | ")[0]), log_view.when(e.get("fecha")),
                                one, t, chosen=len(names) <= BULK and not printed and Path(o["archivo"]).is_file()))
    store = measurements.MeasureStore(case.root)
    if marker_store is None:
        from ..library.markers import MarkerStore
        marker_store = MarkerStore(case.root)
    derived = [{"archivo": o["archivo"], "sha256": o.get("sha256"), "accion": e.get("accion"),
                "fecha": log_view.when(e.get("fecha")), "origen": log_view.file_name(str(e.get("entrada") or "").split(" | ")[0]), "op": n}
               for n, e, o in current.values()]
    return Data(Path(case.root), entries, case.integrity_note(), list(originals.values()), pictures, derived,
                list(store.items), list(marker_store.items),
                [p for p in (store.problem, marker_store.problem) if p])


# ---------------------------------------------------------------------- lo que se recuerda para la próxima vez
def load_form(root) -> dict:
    try:
        d = json.loads((Path(root) / FILE).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) and d.get("schema") == SCHEMA else {}
    except (OSError, ValueError):
        return {}


def save_form(root, form: dict) -> None:
    from ..library.case_state import _save
    _save(Path(root) / FILE, form)


# ---------------------------------------------------------------------- trabajo lento (en segundo plano)
def _facts(path: str) -> list[tuple[str, str]]:
    want = {"Formato", "Duración", "Códec", "Resolución", "Frecuencia media (avg_frame_rate)", "Fotogramas declarados",
            "Frecuencia de muestreo", "Canales"}
    short = {"Frecuencia media (avg_frame_rate)": "Fotogramas por segundo"}
    out, seen = [], set()
    if media.is_image(path):
        from .. import operations as ops
        size = ops.image_size(path)
        return [("Tamaño de la imagen", f"{size[0]} × {size[1]} px")] if size else []
    for section, name, value in media.summary(media.probe_cached(path)):
        if name in want and (section, name) not in seen and not (section != "Archivo" and name == "Duración"):
            seen.add((section, name))
            out.append((short.get(name, name) + ("" if section == "Archivo" else f" ({section.split('·')[-1].strip().lower()})"),
                        str(value)))
    return out


def _checked(path: str, sha: str | None, step, cancelled) -> str:
    from ..hashing import sha256_stable
    if not Path(path).is_file():
        return "⚠ No está en su sitio"
    if not sha:
        return "Sin huella anotada"
    try:
        return "Coincide" if sha256_stable(path, step, cancelled) == sha else "⚠ HA CAMBIADO"
    except OSError as e:
        return f"⚠ No se pudo leer ({e.strerror or e})"


def prepare(data: Data, pictures: list[Picture], tmp: Path, verify: bool = True, camera: bool = True, progress=None,
            cancelled=None) -> dict[str, tuple[str, int, int]]:
    """Comprueba las huellas, lee las fichas y reduce las imágenes. De cada imagen devuelve la reducida y su tamaño en la
    hoja."""
    from .. import operations as ops
    from . import telemetry
    jobs = ([(o.path, o.sha256) for o in data.originals] + [(d["archivo"], d["sha256"]) for d in data.derived]) if verify else []
    weight = [max(1, os.path.getsize(p)) if os.path.isfile(p) else 1 for p, _s in jobs]
    total, done, results = sum(weight) + 1, 0, []
    for (p, sha), w in zip(jobs, weight):
        results.append(_checked(p, sha, lambda f, d=done, w=w: progress and progress(.8 * (d + f * w) / total), cancelled))
        done += w
    for o, r in zip(data.originals, results):
        o.check = r
    for d, r in zip(data.derived, results[len(data.originals):]):
        d["comprobacion"] = r
    for o in data.originals:
        if cancelled and cancelled():
            raise RuntimeError("Operación cancelada")
        if not Path(o.path).is_file():
            continue
        try:
            o.facts = _facts(o.path)
        except Exception:  # noqa: BLE001 — un archivo que no se deja leer no impide el informe
            o.facts = [("Ficha técnica", "no se pudo leer")]
        if camera and not media.is_image(o.path):
            try:
                info = media.probe_cached(o.path)
                tel = telemetry.load(o.path, media.fnum(info.get("format", {}).get("duration"), 0.0) or 0.0)
                o.camera = telemetry.summary(tel) if tel else []
                o.camera += [("Nota", n) for n in tel.notes] if tel else []
            except Exception:  # noqa: BLE001
                o.camera = []
    small = {}
    for n, p in enumerate(pictures):
        if cancelled and cancelled():
            raise RuntimeError("Operación cancelada")
        try:
            img = ops.open_image(p.path)
            img = img.convert("RGB")
            img.thumbnail(PIXELS)
            k = min(ROOM[0] / img.width, ROOM[1] / img.height)
            f = tmp / f"img{n:04d}.jpg"
            img.save(f, quality=90)
            small[p.path] = (str(f), round(img.width * k), round(img.height * k))
        except Exception as e:  # noqa: BLE001
            data.warnings.append(f"No se pudo incluir la imagen {Path(p.path).name}: {e}")
        if progress:
            progress(.8 + .2 * (n + 1) / len(pictures))
    return small


# ---------------------------------------------------------------------- el documento
def _kv(rows, alert=frozenset()):
    return html_table(rows, ["Dato", "Valor"], widths=(28, 72), alert=alert)


def _num(v: float, d: int) -> str:
    return f"{v:.{d}f}".replace(".", ",")


def body(data: Data, form: dict, sections: set[str], pictures: list[Picture], small: dict[str, tuple[str, int, int]]) -> str:
    """HTML del informe. `small`: imágenes reducidas; en el documento se llaman como su archivo temporal."""
    out: list[str] = []
    n, after_pictures = 0, False

    def head(text: str, new_page: bool = False):
        nonlocal n, after_pictures
        n += 1
        new_page, after_pictures = new_page or after_pictures, False  # un título suelto bajo la última foto se pierde
        out.append(f"<h2{' style=' + chr(39) + 'page-break-before:always' + chr(39) if new_page else ''}>{n}. {_esc(text)}</h2>")

    rows = [(t, form[k]) for k, t in FIELDS if k != "titulo" and form.get(k)]
    rows += [("Caso", str(data.root)), ("Archivos examinados", str(len(data.originals)))]
    out.append(_kv(rows))
    problems = ([data.note] if data.note else []) + data.warnings
    bad = [Path(o.path).name for o in data.originals if o.check.startswith("⚠")]
    if bad:
        problems.insert(0, "No se ha podido confirmar la huella de: " + ", ".join(bad))
    out += [f"<p style='color:#b00;font-weight:bold'>⚠ {_esc(p)}</p>" for p in problems]
    if form.get("texto"):
        head("Objeto y observaciones")
        out += [f"<p>{_esc(p)}</p>" for p in str(form["texto"]).splitlines() if p.strip()]
    if "archivos" in sections:
        head("Archivos examinados")
        out.append("<p>Se han abierto en solo lectura. La huella SHA-256 identifica el contenido exacto de cada archivo: si "
                   "cambia un solo bit, la huella es otra.</p>")
        if not data.originals:
            out.append("<p>No hay archivos anotados en el registro de este caso.</p>")
        for o in data.originals:
            rows = [("Carpeta", str(Path(o.path).parent)), ("SHA-256", o.sha256 or "sin calcular")]
            if o.md5:
                rows.append(("MD5", o.md5))
            if o.check:
                rows.append(("Comprobación al hacer el informe", o.check))
            if len(o.versions) > 1:
                rows.append(("⚠ Contenido distinto", f"En esta ruta ha habido {len(o.versions)} contenidos diferentes. Los "
                             "anteriores: " + ", ".join(v for v in o.versions if v != o.sha256)))
            if o.size:
                rows.append(("Tamaño", f"{o.size} bytes"))
            rows += [("Abierto por primera vez", o.first)] + o.facts
            out.append(f"<h3>{_esc(Path(o.path).name)}</h3>")
            out.append(_kv(rows, alert={i for i, r in enumerate(rows) if "⚠" in r[0] + str(r[1])}))
    if "imagenes" in sections and pictures:
        head("Imágenes", new_page=True)
        used = 45
        for i, p in enumerate(pictures, 1):
            if p.path not in small:
                continue
            f, w, h = small[p.path]
            need = h + 70 + 16 * (len(p.caption) // 95)
            new_page = used + need > PAGE  # la imagen y su pie van siempre en la misma hoja
            used = need if new_page else used + need
            out.append(f"<p style='{'page-break-before:always;' if new_page else ''}margin-top:14px;margin-bottom:4px'><b>Imagen {i}.</b> {_esc(p.caption or p.describe())}</p>"
                       f"<p align='center'><img src='{Path(f).name}' width='{w}' height='{h}'></p>"
                       f"<p style='font-size:8pt;color:#444;margin-top:2px'>{_esc(p.describe() + ' · ' if p.caption else '')}"
                       f"{_esc(Path(p.path).name)}<br>SHA-256 {_esc(p.sha256 or 'sin calcular')}</p>")
        after_pictures = True
    if "mediciones" in sections and data.measures:
        head("Mediciones entre fotogramas")
        rows = []
        for m in data.measures:
            dt = abs(m.tb - m.ta)
            v = measurements.speed_kmh(m.dist_m, dt)
            rows.append((f"{m.name}\n{Path(m.path).name}", f"A: {m.a} ({_num(m.ta, 4)} s)\nB: {m.b} ({_num(m.tb, 4)} s)",
                         f"{_num(dt, 4)} s", f"{_num(m.dist_m, 3)} m" + (f"\n{m.dist_source}" if m.dist_source else "")
                         if m.dist_m else "—", f"{_num(v, 1)} km/h" if v is not None else "—",
                         " ".join(x for x in (m.notes, "" if m.exact_index else "Índice provisional.") if x) or "—"))
        out.append(html_table(rows, ["Medición", "Fotogramas", "Tiempo", "Distancia", "Velocidad media", "Notas"],
                              widths=(22, 22, 12, 14, 12, 18)))
        out.append("<p>El tiempo es el que hay grabado entre los dos fotogramas. La velocidad es la media entre A y B y depende "
                   "de la distancia indicada; no incluye un margen de incertidumbre.</p>")
    if "cronologia" in sections and data.markers:
        from ..library.markers import chronology, fmt_signed
        head("Cronología")
        out.append("<p>Cada archivo tiene su propio reloj: los tiempos de dos cámaras no son comparables sin sincronizarlas.</p>")
        for path in dict.fromkeys(m.path for m in data.markers):
            rows = [(r["nombre"] or r["categoria"], media.human_time(r["t"]), "—" if r["fotograma"] is None else r["fotograma"],
                     fmt_signed(r["rel"]), r["comentario"] or "—", r["estado"])
                    for r in chronology([m for m in data.markers if m.path == path])]
            out.append(f"<h3>{_esc(Path(path).name)}</h3>")
            out.append(html_table(rows, ["Marcador", "Tiempo", "Fotograma", "Desde el primero", "Comentario", "Estado"],
                                  widths=(22, 16, 12, 14, 22, 14)))
    if "camara" in sections and any(o.camera for o in data.originals):
        head("Datos grabados por la cámara")
        out.append("<p>Son los que anotó la propia cámara o su receptor GPS. El programa los lee, no los calcula ni los "
                   "verifica.</p>")
        for o in data.originals:
            if o.camera:
                out.append(f"<h3>{_esc(Path(o.path).name)}</h3>" + _kv(o.camera))
    if "operaciones" in sections:
        head("Operaciones realizadas")
        out.append("<p>Resumen del registro de custodia. El detalle técnico de cada una (órdenes, valores y rutas) se puede "
                   "exportar aparte desde «Caso ▸ Registro de custodia…».</p>")
        out.append(_kv(log_view.common(data.entries)))
        rows = log_view.summary(data.entries)
        out.append("<p></p>" + html_table(
            [(r["n"], r["fecha"], r["accion"], r["archivo"], r["resultado"]) for r in rows],
            ["Nº", "Fecha", "Operación", "Archivo", "Resultado"], widths=(6, 17, 24, 24, 29),
            alert={i for i, r in enumerate(rows) if r["danada"] or r["resultado"].startswith("⚠")}))
    if "derivados" in sections and data.derived:
        head("Copias creadas")
        out.append("<p>Archivos hechos con el programa a partir de los originales, con la huella que tenían al crearlos.</p>")
        root = data.root.resolve()
        groups: dict[int, list[dict]] = {}
        for d in data.derived:
            groups.setdefault(d["op"], []).append(d)
        rows, many = [], False
        for items in groups.values():
            # cientos de fotogramas de una vez serían páginas de huellas: van en una línea, con los que tengan problemas aparte
            whole = len(items) <= BULK
            bad = [d for d in items if str(d.get("comprobacion") or "").startswith("⚠")]
            if not whole:
                many = True
                where = Path(items[0]["archivo"]).parent
                rows.append((f"{len(items)} archivos en {manifest._rel(where, root) or where}", items[0]["origen"] or "—",
                             "en el manifiesto", "—" if "comprobacion" not in items[0] else
                             f"⚠ {len(bad)} con problemas" if bad else "Coinciden todos"))
            rows += [(manifest._rel(Path(d["archivo"]), root) or d["archivo"], d["origen"] or "—", d["sha256"] or "sin calcular",
                      d.get("comprobacion") or "—") for d in (items if whole else bad)]
        out.append(html_table(rows, ["Archivo", "Hecho a partir de", "SHA-256", "Comprobación"], widths=(31, 18, 34, 17),
                              alert={i for i, r in enumerate(rows) if r[3].startswith("⚠")}))
        if many:
            out.append("<p>Las exportaciones de muchos archivos se resumen en una línea. La huella de cada uno está en el "
                       "registro de custodia y en el manifiesto («Caso ▸ Crear manifiesto de derivados…»).</p>")
    return "\n".join(out)
