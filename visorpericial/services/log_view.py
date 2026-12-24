"""El registro de custodia, contado para leerlo (0.15.0).

El registro guarda cada operación completa (programa, equipo, comando, filtros…). Leído tal cual son decenas de
páginas de nombres técnicos. Aquí se prepara un resumen de una línea por operación, los datos que se repiten en
todas se dicen una sola vez, y el resto queda en un anexo numerado igual. No se omite nada: un dato que no tenga
nombre conocido sale con el suyo, y las líneas dañadas aparecen en su sitio."""
from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime
from pathlib import PurePosixPath, PureWindowsPath

DAMAGED = "⚠"
# datos de la sesión: iguales en casi todas las anotaciones
COMMON = {"usuario": "Usuario", "equipo": "Equipo", "sistema": "Sistema", "software": "Programa", "ffmpeg": "FFmpeg",
          "modo": "Modo de trabajo"}
LABELS = {
    **COMMON, "motor": "Decodificado y codificado por", "entrada_sha256": "Huella SHA-256 del archivo",
    "comando": "Orden de FFmpeg", "md5": "Huella MD5", "tamaño_bytes": "Tamaño (bytes)",
    "sha256_al_abrir": "Huella SHA-256 al abrirlo", "coincide": "¿Coincide?", "carpeta": "Carpeta",
    "frames": "Fotogramas", "fotograma": "Fotograma", "tiempo": "Tiempo (s)", "pts": "PTS (s)",
    "nominal_fps": "Fotogramas por segundo declarados", "real_fps": "Fotogramas por segundo reales",
    "avg_fps_container": "Fotogramas por segundo medios", "effective_fps": "Fotogramas distintos por segundo",
    "cfr": "Cadencia constante", "origen": "Origen",
    "fps_from_median": "Fotogramas por segundo según el intervalo habitual", "exact_duplicates": "Fotogramas idénticos al anterior",
    "near_duplicates": "Fotogramas repetidos (sin cambios)", "gaps": "Saltos de tiempo",
    "irregular_pct": "Intervalos irregulares (%)", "veredicto": "Resultado del análisis",
    "a": "Fotograma A", "b": "Fotograma B", "ta": "Tiempo de A (s)", "tb": "Tiempo de B (s)",
    "dt": "Tiempo entre A y B (s)", "sentido": "Orden de los puntos", "dt_nominal": "Tiempo según los fps declarados (s)",
    "fps": "Fotogramas por segundo", "distinct": "Fotogramas distintos entre A y B", "dist": "Distancia (m)",
    "ms": "Velocidad media (m/s)", "umbral": "Umbral", "cambios": "Cambios de escena", "tiempos": "Tiempos (s)",
    "tramos": "Tramos (s)", "comparado_con": "Comparado con", "perfil": "Perfil", "formato": "Formato",
    "calidad": "Calidad", "exif": "EXIF conservado", "metadatos": "Metadatos", "nota": "Nota", "pendiente": "Pendiente",
    "linea": "Línea del registro", "problema": "Problema", "contenido": "Contenido", "error": "Error",
    "filtros": "Filtros", "ajustes": "Ajustes de imagen", "proporcion": "Proporción de la imagen",
    "copia_proporcion": "Copia con la proporción corregida", "copia_mejorada": "Copia mejorada",
    "datos_impresos": "Datos impresos en la imagen", "posicion_datos": "Posición de los datos impresos",
    "nota_impresa": "Nota impresa en la imagen", "extraccion": "Forma de extracción", "color": "Color",
    "mismo_pts_que_anteriores": "Mismo tiempo que los anteriores", "pistas": "Pistas", "zona": "Zona",
    "manifiesto": "Manifiesto", "total": "Total", "coinciden": "Coinciden", "cambiados": "Cambiados",
    "faltan": "Faltan", "avisos": "Avisos", "carpeta_del_caso": "Carpeta del caso", "derivados": "Copias derivadas",
    "sustituidas": "Versiones sustituidas", "sin_huella": "Sin huella", "registro_danado": "Registro dañado",
    "camaras": "Cámaras", "imagenes": "Imágenes", "marcas": "Anotaciones", "ocultaciones": "Ocultaciones",
    "ajustes_editor": "Ajustes del editor", "reparar_marcas": "Marcas de tiempo reparadas",
    "hora_segun_grabador": "Hora según el grabador",
    "notas": "Notas", "tiempos_del_archivo": "Tiempos escritos por la cámara", "busqueda": "Búsqueda", "zona_px": "Zona (píxeles)",
    "momentos": "Momentos con movimiento (s)", "imagenes_incluidas": "Imágenes incluidas",
    "huellas_comprobadas": "Huellas comprobadas", "con_problemas": "Archivos con problemas", "mejora": "Mejora del audio",
    "pista": "Pista", "filtros_de_audio": "Filtros de audio", "nivel_del_ruido_por_bandas_db": "Nivel del ruido por bandas (dB)",
    "sin_recodificar": "Sin recodificar", "fotogramas_recuperados": "Fotogramas recuperados", "con_sonido": "Con sonido",
    "bytes_sin_interpretar": "Bytes sin interpretar", "video_de_referencia": "Vídeo de referencia",
}


def label(key: str) -> str:
    return LABELS.get(key) or (key[:1].upper() + key[1:]).replace("_", " ")


def file_name(path) -> str:
    """Nombre de un archivo, venga de Windows o de Mac/Linux (un caso puede abrirse en otro equipo)."""
    s = str(path or "")
    return (PureWindowsPath(s) if "\\" in s else PurePosixPath(s)).name or s


def when(iso) -> str:
    """«23/12/2026 14:05:09». Si no se entiende, tal como esté escrito."""
    try:
        return datetime.fromisoformat(str(iso)).strftime("%d/%m/%Y %H:%M:%S")
    except ValueError:
        return str(iso or "")


def value(v) -> str:
    """Un dato en texto llano: sin llaves ni comillas de programador."""
    if v is None or v == "":
        return "—"
    if isinstance(v, bool):
        return "Sí" if v else "No"
    if isinstance(v, dict):
        return "; ".join(f"{label(str(k))}: {value(x)}" for k, x in v.items()) or "—"
    if isinstance(v, (list, tuple)):
        if v and all(isinstance(x, (list, tuple)) and len(x) == 2 for x in v):  # tramos [inicio, fin]
            return "; ".join(f"{value(a)} a {value(b)}" for a, b in v)
        return (" · " if any(isinstance(x, dict) for x in v) else ", ").join(value(x) for x in v) or "ninguno"
    if isinstance(v, float):
        return f"{v:.6f}".rstrip("0").rstrip(".")
    return str(v)


def _details(e: dict) -> dict:
    d = e.get("detalles")
    return d if isinstance(d, dict) else {"nota": d} if d else {}


def result(e: dict) -> str:
    """Qué salió de la operación, en una línea."""
    d, outs = _details(e), e.get("salidas") or []
    if str(e.get("accion") or "").startswith(DAMAGED):
        return str(d.get("problema") or d.get("error") or "Vea el contenido en el anexo")
    if isinstance(d.get("coincide"), bool):
        return "La huella coincide: no ha cambiado" if d["coincide"] else "⚠ LA HUELLA NO COINCIDE"
    if "manifiesto" in d and "total" in d:
        bad = [f"{len(d[k])} {t}" for k, t in (("cambiados", "cambiado(s)"), ("faltan", "que falta(n)"))
               if isinstance(d.get(k), list) and d[k]]
        return ("⚠ " if bad else "") + f"Coinciden {value(d.get('coinciden'))} de {value(d['total'])}" + \
            (": " + ", ".join(bad) if bad else "")
    if outs:
        names = [file_name(s.get("archivo")) or "archivo sin nombre" for s in outs]
        text = names[0] if len(names) == 1 else f"{len(names)} archivos: {', '.join(names[:3])}" + (
            f" y {len(names) - 3} más" if len(names) > 3 else "")
        if any(str(s.get("estado") or "").startswith("sin verificar") for s in outs):
            text += " (⚠ alguno sin verificar)"
        return text
    if isinstance(d.get("dt"), (int, float)):
        text = f"{value(d.get('frames'))} intervalos, {d['dt']:.3f} s"
        if isinstance(d.get("ms"), (int, float)):
            text += f", {d['ms'] * 3.6:.1f} km/h de media"
        return text
    if "cambios" in d:
        return f"{value(d['cambios'])} cambio(s) de escena"
    if isinstance(d.get("tramos"), list):
        return f"{len(d['tramos'])} tramo(s)" if d["tramos"] else "Ninguno"
    if d.get("comparado_con"):
        return f"Con {file_name(d['comparado_con'])}"
    if d.get("veredicto"):
        return value(d["veredicto"])
    if "frames" in d:
        bits = [f"{value(d['frames'])} fotogramas"]
        if isinstance(d.get("real_fps"), (int, float)):
            bits.append(f"{d['real_fps']:.3f} por segundo")
        if d.get("near_duplicates"):
            bits.append(f"{value(d['near_duplicates'])} repetidos")
        if d.get("gaps"):
            bits.append(f"{value(d['gaps'])} saltos de tiempo")
        return ", ".join(bits)
    if d.get("carpeta"):
        return file_name(d["carpeta"])
    if e.get("entrada_sha256"):
        return "Huella anotada"
    return value(d["nota"]) if d.get("nota") else "Anotado"


def _inputs(e: dict) -> list[str]:
    return [p for p in re.split(r" \| ", str(e.get("entrada") or "")) if p]


def summary(entries: list[dict]) -> list[dict]:
    """Una fila por anotación: número, fecha, acción, archivo, resultado y si la línea está dañada."""
    out = []
    for n, e in enumerate(entries, 1):
        files = [file_name(p) for p in _inputs(e)]
        out.append({"n": n, "fecha": when(e.get("fecha")), "accion": str(e.get("accion") or "—"),
                    "archivo": (", ".join(files[:2]) + (f" y {len(files) - 2} más" if len(files) > 2 else "")) or "—",
                    "resultado": result(e), "danada": str(e.get("accion") or "").startswith(DAMAGED)})
    return out


def common(entries: list[dict]) -> list[tuple[str, str]]:
    """Datos de la sesión para la cabecera. Si alguno cambió a lo largo del caso (otra versión, otro equipo) se
    dicen todos, con el número de anotaciones de cada uno."""
    rows = []
    for key, text in COMMON.items():
        seen = Counter(str(e[key]) for e in entries if e.get(key))
        if len(seen) == 1:
            rows.append((text, next(iter(seen))))
        elif seen:
            rows.append((text, " · ".join(f"{v} ({n} anotaciones)" if n > 1 else f"{v} (1 anotación)"
                                          for v, n in seen.items())))
    return rows


def annex(e: dict, constant: set[str] = frozenset()) -> list[tuple[str, str]]:
    """Todo lo que guarda la anotación. `constant`: datos que ya dice la cabecera porque son iguales en todas."""
    rows = []
    files = _inputs(e)
    if e.get("fecha"):
        rows.append(("Fecha exacta", str(e["fecha"])))  # con su diferencia horaria, como se anotó
    if files:
        rows.append(("Archivo" if len(files) == 1 else "Archivos", "\n".join(files)))
    if e.get("entrada_sha256"):
        rows.append((LABELS["entrada_sha256"], str(e["entrada_sha256"])))
    for n, s in enumerate(e.get("salidas") or [], 1):
        text = f"{s.get('archivo')}\nSHA-256: {s.get('sha256') or 'sin calcular'}"
        text += "".join(f"\n{label(k)}: {value(v)}" for k, v in s.items() if k not in ("archivo", "sha256"))
        rows.append((f"Resultado {n}" if len(e["salidas"]) > 1 else "Resultado", text))
    d = _details(e)  # en una medición, «frames» son los intervalos entre A y B
    rows += [("Intervalos de fotograma" if k == "frames" and "dt" in d else label(k), value(v)) for k, v in d.items()]
    done = {"fecha", "accion", "entrada", "entrada_sha256", "salidas", "detalles", "comando"}
    rows += [(label(k), value(v)) for k, v in e.items() if k not in done and k not in constant]
    if e.get("comando"):
        rows.append((LABELS["comando"], str(e["comando"])))
    return rows


def constant_keys(entries: list[dict]) -> set[str]:
    """Datos de la sesión iguales en todas las anotaciones que los llevan."""
    return {k for k in COMMON if len({json.dumps(e[k], ensure_ascii=False) for e in entries if e.get(k)}) == 1}


def pdf_body(entries: list[dict], root, note: str = "") -> str:
    """Cuerpo del informe: datos comunes, resumen y anexo técnico."""
    from ..report import _esc, html_table
    rows = summary(entries)
    dates = [r["fecha"] for r in rows if r["fecha"]]
    head = [("Carpeta del caso", str(root)), ("Anotaciones", str(len(entries)))]
    if dates:
        head.append(("Periodo", f"Del {dates[0]} al {dates[-1]}"))
    body = []
    if note:
        body.append(f"<p style='color:#b00;font-weight:bold'>⚠ {_esc(note)}</p>")
    body.append(html_table(head + common(entries), ["Dato", "Valor"], widths=(28, 72)))
    body.append("<h2>Resumen</h2><p>Una línea por operación, en el orden en que se hicieron. El número lleva a su detalle "
                "en el anexo. Los originales se abren siempre en solo lectura.</p>")
    body.append(html_table([(r["n"], r["fecha"], r["accion"], r["archivo"], r["resultado"]) for r in rows],
                           ["Nº", "Fecha", "Operación", "Archivo", "Resultado"], widths=(6, 17, 24, 24, 29),
                           alert={i for i, r in enumerate(rows) if r["danada"] or r["resultado"].startswith("⚠")}))
    const = constant_keys(entries)
    body.append("<h2 style='page-break-before:always'>Anexo: detalle técnico de cada operación</h2><p>Rutas completas, "
                "huellas, valores y órdenes ejecutadas."
                + (" Lo que es igual en todas las operaciones está en la tabla del principio." if const else "") + "</p>")
    for r, e in zip(rows, entries):
        body.append(f"<h3>{r['n']}. {_esc(r['accion'])}" + (f" · {_esc(r['fecha'])}" if r["fecha"] else "") + "</h3>")
        body.append(html_table(annex(e, const), ["Dato", "Valor"], widths=(28, 72)))
    return "\n".join(body)
