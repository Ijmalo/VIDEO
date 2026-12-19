"""Protección de los originales frente a cualquier escritura (auditoría 0.10.0, hallazgo 01).

Todas las salidas (imágenes, hojas, páginas numeradas, fichas, manifiestos, CSV…) pasan por
`check_dest` antes de crearse y justo antes de publicarse. Se rechaza el destino si es el mismo archivo
que una de las fuentes de la operación o que cualquier original conocido en la sesión (pestañas abiertas
y lista de archivos), comparando la ruta resuelta (enlaces simbólicos, mayúsculas en sistemas que no las
distinguen) y la identidad en disco (enlaces físicos)."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Callable, Iterable

_providers: list[Callable[[], Iterable[str]]] = []
_extra: set[str] = set()


class ProtectedDestination(ValueError, RuntimeError):
    pass


def add_provider(fn: Callable[[], Iterable[str]]) -> None:
    """La ventana principal registra aquí una función que devuelve los originales que conoce."""
    _providers.append(fn)


def remove_provider(fn) -> None:
    if fn in _providers:
        _providers.remove(fn)


def register(*paths: str) -> None:
    for p in paths:
        if p:
            _extra.add(str(p))


def known() -> list[str]:
    out = list(_extra)
    for fn in list(_providers):
        try:
            out += [str(p) for p in fn() if p]
        except Exception:  # un proveedor caído no debe impedir comprobar el resto
            continue
    return out


def _norm(p) -> str:
    try:
        r = Path(p).expanduser().resolve()
    except OSError:
        r = Path(os.path.abspath(str(p)))
    return os.path.normcase(str(r))


def same_file(a, b) -> bool:
    if not a or not b:
        return False
    if _norm(a) == _norm(b):
        return True
    # enlaces físicos y, en macOS y Windows, el mismo nombre con otras mayúsculas
    try:
        return os.path.exists(a) and os.path.exists(b) and os.path.samefile(a, b)
    except OSError:
        return False


def _ident(st) -> tuple[int, int] | None:
    return (st.st_dev, st.st_ino) if st.st_ino else None  # algunas unidades de red no dan identidad


def is_protected(dest, sources: Iterable[str | None] = (), include_known: bool = True) -> bool:
    """Mismo criterio que `same_file` contra cada candidato, pero sin resolver miles de rutas cada vez
    (auditoría de rendimiento 0.11.0: 5.000 originales costaban 316 ms por comprobación):
    - destino que existe: se compara su identidad en disco (dispositivo e i-nodo, como `samefile`) con la de
      cada original; si la unidad no da identidad, la comparación completa de siempre;
    - destino que aún no existe: solo puede coincidir por ruta; se compara la ruta absoluta y solo se resuelven
      (enlaces, mayúsculas) los candidatos con el mismo nombre o que son enlaces."""
    cands = [str(s) for s in sources if s]
    if include_known:
        cands += known()
    if not cands:
        return False
    dest = str(dest)
    try:
        dst = os.stat(dest)
    except OSError:
        dst = None
    if dst is not None:
        di = _ident(dst)
        if di is None:
            return any(same_file(dest, c) for c in cands)
        for c in cands:
            try:
                st = os.stat(c)
            except OSError:
                continue
            ci = _ident(st)
            if ci == di or (ci is None and same_file(dest, c)):
                return True
        return False
    d_abs = os.path.normcase(os.path.abspath(dest))
    d_norm = _norm(dest)
    names = {os.path.normcase(os.path.basename(d_abs)), os.path.normcase(os.path.basename(d_norm))}
    for c in cands:
        if os.path.normcase(os.path.abspath(c)) == d_abs:
            return True
        if os.path.normcase(os.path.basename(c)) in names or os.path.islink(c):
            if _norm(c) == d_norm:
                return True
    return False


def check_dest(dest, sources: Iterable[str | None] = (), include_known: bool = True) -> None:
    if is_protected(dest, sources, include_known):
        raise ProtectedDestination(f"El destino «{Path(str(dest)).name}» es un archivo original (o el mismo archivo "
                                   "con otro nombre o enlace): no se puede escribir encima. Elija otro nombre.")
