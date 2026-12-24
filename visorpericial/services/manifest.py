"""Manifiesto de derivados del caso y verificador local (F6).

El manifiesto se construye a partir del registro de custodia: cada salida registrada con su SHA-256,
ruta relativa a la CARPETA DEL CASO (que se guarda en el propio manifiesto, `caso_raiz`), acción, fecha y
origen. Si un archivo se registró varias veces (se volvió a exportar con el mismo nombre), vale la última
versión y las anteriores quedan como «sustituidas». El propio manifiesto nunca se incluye. Se dice también
qué no se pudo incluir: líneas dañadas del registro y salidas sin huella.
El verificador vuelve a calcular las huellas sin depender de la sesión del programa y dice qué coincide,
qué ha cambiado y qué falta. Si la carpeta del caso se movió, se le puede indicar dónde está."""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

SCHEMA = 2


def _rel(p: Path, root: Path) -> str | None:
    try:
        rp = p.resolve()
        return os.path.relpath(rp, root) if os.path.commonpath([str(rp), str(root)]) == str(root) else None
    except (ValueError, OSError):
        return None


def build(case, out: Path) -> dict:
    from . import guard
    root = Path(case.root).resolve()
    out = Path(out)
    # la misma barrera que el resto de salidas, también si se llama sin pasar por el diálogo (A04)
    guard.check_dest(out)
    try:
        out_res = out.resolve()
    except OSError:
        out_res = out
    current: dict[str, dict] = {}
    history: list[dict] = []
    no_hash: list[dict] = []
    entries = case.entries()
    damaged = list(getattr(case, "read_problems", []) or [])
    for e in entries:
        for o in e.get("salidas") or []:
            p = o.get("archivo")
            if not p:
                continue
            ap = Path(p)
            try:
                if ap.resolve() == out_res:
                    continue  # el manifiesto no se describe a sí mismo
            except OSError:
                pass
            rel = _rel(ap, root)
            sha = o.get("sha256")
            if not sha:
                no_hash.append({"archivo": rel or str(ap), "accion": e.get("accion"), "fecha": e.get("fecha")})
                continue
            key = os.path.normcase(str(ap.resolve()) if rel is None else rel)
            item = {"archivo": rel or str(ap), "relativa_al_caso": rel is not None, "sha256": sha,
                    "accion": e.get("accion"), "fecha": e.get("fecha"),
                    "origen": Path(e["entrada"]).name if e.get("entrada") else None,
                    "origen_sha256": e.get("entrada_sha256")}
            if key in current:
                old = current.pop(key)
                history.append(dict(old, sustituida_por=item["fecha"]))
            current[key] = item
    items = list(current.values())
    data = {"schema": SCHEMA, "caso": root.name, "caso_raiz": str(root),
            "creado": datetime.now().astimezone().isoformat(timespec="seconds"),
            "derivados": items, "versiones_sustituidas": history,
            "sin_huella": no_hash, "registro_danado": damaged,
            "nota": "Huellas tomadas del registro de custodia (última versión registrada de cada archivo). Rutas "
                    "relativas a la carpeta del caso. Verificar con «Caso › Verificar manifiesto…»."}
    # temporal exclusivo (no pisa otro temporal ni sigue enlaces) y destino comprobado de nuevo justo antes
    # de publicar: pudo pasar a estar protegido mientras se preparaba
    import tempfile
    fd, tmp_name = tempfile.mkstemp(prefix=f".{out.name}.", suffix=".tmp", dir=str(out.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data, ensure_ascii=False, indent=1))
        guard.check_dest(out)
        os.replace(tmp, out)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return data


def case_root_of(manifest_path: Path) -> Path | None:
    """Carpeta del caso a la que se refieren las rutas relativas, si existe (None si hay que localizarla)."""
    mp = Path(manifest_path)
    d = json.loads(mp.read_text(encoding="utf-8"))
    if d.get("schema") == 1:
        return mp.parent  # versiones anteriores: relativas a la carpeta del manifiesto
    r = d.get("caso_raiz")
    if r and Path(r).is_dir():
        return Path(r)
    if mp.parent.name == d.get("caso"):
        return mp.parent
    return None


def verify(manifest_path: Path, progress=None, cancelled=None, case_root: Path | None = None) -> dict:
    from ..hashing import sha256
    mp = Path(manifest_path)
    d = json.loads(mp.read_text(encoding="utf-8"))
    if d.get("schema") not in (1, SCHEMA):
        raise RuntimeError(f"Manifiesto con esquema {d.get('schema')} no compatible.")
    base = Path(case_root) if case_root else case_root_of(mp)
    items = d.get("derivados", [])
    if base is None and any(it.get("relativa_al_caso") for it in items):
        raise FileNotFoundError(f"No se encuentra la carpeta del caso «{d.get('caso')}» "
                                f"({d.get('caso_raiz')}). Indique dónde está.")
    ok, changed, missing = [], [], []
    for k, it in enumerate(items):
        if cancelled and cancelled():
            raise RuntimeError("Operación cancelada")
        p = (base / it["archivo"]) if it.get("relativa_al_caso") else Path(it["archivo"])
        if not p.is_file():
            missing.append(it["archivo"])
        elif sha256(str(p)) == it["sha256"]:
            ok.append(it["archivo"])
        else:
            changed.append(it["archivo"])
        if progress:
            progress((k + 1) / max(1, len(items)))
    avisos = []
    if not items:
        avisos.append("El manifiesto no contiene ningún derivado: no hay nada que comprobar.")
    if d.get("registro_danado"):
        avisos.append("El registro tenía líneas dañadas al crear el manifiesto: " + "; ".join(d["registro_danado"]))
    if d.get("sin_huella"):
        avisos.append(f"{len(d['sin_huella'])} salida(s) registradas sin huella no se pudieron incluir.")
    if d.get("schema") == 1:
        avisos.append("Manifiesto de una versión anterior: rutas relativas a su propia carpeta.")
    return {"total": len(items), "coinciden": ok, "cambiados": changed, "faltan": missing,
            "sustituidas": len(d.get("versiones_sustituidas") or []), "avisos": avisos,
            "caso_raiz": str(base) if base else None}
