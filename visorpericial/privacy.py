"""Modo privacidad: un único punto que decide cómo se muestra una ruta en la interfaz (ayudas de pestañas, lista,
marcadores, avisos). Con el modo activo solo se ve el nombre del archivo; las rutas completas siguen en el
registro de custodia (revisión 0.11.0, R08)."""
from __future__ import annotations

from pathlib import Path

ON = False


def shown(path) -> str:
    if path is None:
        return ""
    return Path(str(path)).name if ON else str(path)


def shown_lines(items) -> str:
    """Lista de rutas o de «ruta: motivo» para una ayuda."""
    out = []
    for it in items:
        s = str(it)
        if ON:
            head, sep, tail = s.partition(": ")
            s = Path(head).name + sep + tail
        out.append(s)
    return "\n".join(out)
