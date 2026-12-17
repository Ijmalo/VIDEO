"""Manifiesto de derivados del caso y verificador local (F6).

El manifiesto se construye a partir del registro de custodia: cada salida registrada con su SHA-256,
ruta relativa al caso si está dentro de él, acción, fecha y origen. El verificador vuelve a calcular las
huellas sin depender de la sesión del programa y dice qué coincide, qué ha cambiado y qué falta."""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

SCHEMA = 1


def build(case, out: Path) -> dict:
    root = Path(case.root).resolve()
    items = []
    seen = set()
    for e in case.entries():
        for o in e.get("salidas") or []:
            p, sha = o.get("archivo"), o.get("sha256")
            if not p or not sha or p in seen:
                continue
            seen.add(p)
            ap = Path(p)
            try:
                rel = os.path.relpath(ap.resolve(), root) if os.path.commonpath([str(ap.resolve()), str(root)]) == str(root) else None
            except ValueError:
                rel = None
            items.append({"archivo": rel or str(ap), "relativa_al_caso": rel is not None, "sha256": sha,
                          "accion": e.get("accion"), "fecha": e.get("fecha"),
                          "origen": Path(e["entrada"]).name if e.get("entrada") else None,
                          "origen_sha256": e.get("entrada_sha256")})
    data = {"schema": SCHEMA, "caso": root.name, "creado": datetime.now().astimezone().isoformat(timespec="seconds"),
            "derivados": items,
            "nota": "Huellas tomadas del registro de custodia. Verificar con «Caso ▸ Verificar manifiesto…»."}
    out = Path(out)
    tmp = out.with_name(f".{out.name}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, out)
    return data


def verify(manifest_path: Path, progress=None, cancelled=None) -> dict:
    from ..hashing import sha256
    mp = Path(manifest_path)
    d = json.loads(mp.read_text(encoding="utf-8"))
    if d.get("schema") != SCHEMA:
        raise RuntimeError(f"Manifiesto con esquema {d.get('schema')} no compatible.")
    base = mp.parent
    ok, changed, missing = [], [], []
    items = d.get("derivados", [])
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
    return {"total": len(items), "coinciden": ok, "cambiados": changed, "faltan": missing}
