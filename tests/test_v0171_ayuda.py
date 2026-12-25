"""Versión 0.17.1: la ayuda está al día con los menús, sus enlaces funcionan y el buscador encuentra lo que se pide."""
from __future__ import annotations

import re

from test_v0110_auditoria import _pump, _video, win  # noqa: F401  (fixture)

from visorpericial import help as H
from visorpericial.glossary import GLOSSARY


def _norm(text: str) -> str:
    return " ".join(text.replace("&", "").split())


def _menu_tree(w) -> list[list[str]]:
    """Todas las opciones de todos los menús, se vean o no en el modo actual, con su ruta."""
    out = []

    def walk(menu, path):
        for a in menu.actions():
            if a.isSeparator() or not a.text():
                continue
            here = path + [_norm(a.text())]
            if a.menu() is not None:
                out.append(here)
                walk(a.menu(), here)
            else:
                out.append(here)
    for top in w.menuBar().actions():
        if top.menu() is not None:
            walk(top.menu(), [_norm(top.text())])
    walk(w.batch_btn.menu(), ["En lote"])
    return out


def _starts(path: list[str], named: list[str]) -> bool:
    return len(path) >= len(named) and path[0] == named[0] and all(p.startswith(n) for p, n in zip(path, named))


def test_every_menu_named_in_the_help_exists(win):
    w, _app, _ = win
    tree = _menu_tree(w)
    missing = [" > ".join(n) for n in H.menu_paths() if not any(_starts(p, n) for p in tree)]
    assert not missing, f"La ayuda nombra menús que no existen: {missing}"


# Se explican solas, o la ayuda las explica con su tecla y no con su ruta
_SELF_EXPLAINED = {
    "Archivo > Abrir…", "Archivo > Abrir en pestaña nueva…", "Archivo > Cerrar pestaña", "Archivo > Pestaña siguiente",
    "Archivo > Pestaña anterior", "Archivo > Buscar archivo en la lista", "Archivo > Salir",
    "Reproducir > Reproducir / pausa (Espacio)", "Reproducir > Cámara lenta mientras se mantiene pulsada S",
    "Reproducir > Ir a fotograma…", "Reproducir > Ir a un tiempo…", "Reproducir > Fotograma clave anterior",
    "Reproducir > Fotograma clave siguiente", "Reproducir > Repetir los últimos segundos (R)",
    "Audio > Subir volumen", "Audio > Bajar volumen", "Ayuda > Ayuda de Visor Pericial (con buscador)",
    "Ayuda > ¿Qué es cada cosa? (glosario)",
    # la misma casilla en los demás menús de copias
    "Editar vídeo > Limpiar metadatos en todas las copias (se queda activado)",
    "En lote > Limpiar metadatos en todas las copias (se queda activado)",
}


def test_every_menu_option_is_explained_in_the_help(win):
    """REGLA (CLAUDE.md): la ayuda se actualiza con cada versión. Una opción nueva se explica en `help.py` con su ruta
    ({{Menú > Opción}}); nombrar un submenú vale para todo lo que lleva dentro."""
    w, _app, _ = win
    named = H.menu_paths()
    tree = _menu_tree(w)
    parents = {tuple(p[:-1]) for p in tree}
    left = [" > ".join(p) for p in tree if tuple(p) not in parents and not any(_starts(p, n) for n in named)]
    # «Ver» ofrece los modos: tienen su apartado
    left = [t for t in left if t not in _SELF_EXPLAINED and not re.match(r"Ver > Modo > (Ver|Editar|Pericial):", t)]
    assert not left, f"Opciones de menú sin explicar en la ayuda: {left}"
    texts = {" > ".join(p) for p in tree}
    assert not (_SELF_EXPLAINED - texts), "Opciones que ya no existen: quítelas de la lista"


def test_every_link_leads_to_a_topic():
    from PySide6.QtCore import QUrl
    bodies = {t: b for _g, items in H.contents(GLOSSARY) for t, b in items}
    assert len(bodies) == sum(len(items) for _g, items in H.contents(GLOSSARY)), "títulos repetidos"
    links = 0
    for title, body in bodies.items():
        assert "[[" not in body and "{{" not in body, title
        for href in re.findall(r'href="([^"]+)"', body):
            url = QUrl(href)
            assert url.scheme() == H.SCHEME and url.path(QUrl.FullyDecoded) in bodies, (title, href)
            links += 1
    assert links > 30


def _titles(q: str) -> list[str]:
    return [t for t, _b in H.search(q, GLOSSARY)]


def test_search_puts_the_best_first():
    for q, first in (("cómo recorto un vídeo", "Recortar un tramo sin pérdida"), ("matrículas", "Aclarar una matrícula"),
                     ("no se abre", "Reparar un vídeo"), ("medir velocidad", "Medir tiempos"), ("unir vídeos", "Trabajar en lote"),
                     ("tapar cara", "Anotar la imagen"), ("ctrl+shift+nada recortar", "Recortar")):
        assert _titles(q)[0].startswith(first), (q, _titles(q)[:3])
    assert H.KEYS_TITLE in _titles("ctrl+k") or H.KEYS_TITLE in _titles("cmd+k")
    assert _titles("fotograma b")[0] == "Glosario: Fotograma B"  # justo esa palabra
    assert not _titles("ruido")[0].startswith("Glosario")
    # las novedades nombran casi todo: no tapan la explicación
    assert not any(t.startswith("Novedades") for t in _titles("proporción")[:2])
    assert _titles("novedades")[0].startswith("Novedades de la")
    assert not _titles("zzzqqq") and not _titles("zzzqqq xxxyyy recortar")


def test_highlight_marks_words_and_keeps_the_html():
    out = H.highlight('<p class="camara">La <b>Cámara</b> y las cámaras &gt; fin</p>', "camara", "x")
    assert out == ('<p class="camara">La <b><span style="x">Cámara</span></b> y las <span style="x">cámaras</span> &gt; '
                   'fin</p>')


def test_mac_shows_cmd(monkeypatch):
    monkeypatch.setattr(H, "IS_MAC", True)
    assert H._keys("Ctrl+K, Ctrl + ← y Ctrl+Tab, Ctrl+Mayús+Tab") == "Cmd+K, Cmd + ← y Ctrl+Tab, Ctrl+Mayús+Tab"


def test_help_window_links_and_back(win):
    from PySide6.QtCore import QUrl
    w, app, _ = win
    w.show_help("recortar")
    d = w._help_dlg
    assert d.current_topic() == "Recortar un tramo sin pérdida" and "background-color" in d.view.toHtml()
    assert not d.back_btn.isEnabled()
    d._link(QUrl(H._url("¿Hay que repetir algo hecho con otra versión?")))
    assert d.current_topic().startswith("¿Hay que repetir") and d.search.text() == ""
    assert "0.16.3" in d.view.toPlainText()
    d.go_back()
    assert d.search.text() == "recortar" and d.current_topic() == "Recortar un tramo sin pérdida"
    assert not d.back_btn.isEnabled()
    d.search.clear()
    assert d.current_topic() == "¿Qué quiere hacer?" and d.topics.count() > len(d._bodies)  # con los títulos de grupo
    d.close()


def test_repair_is_available_with_an_unreadable_video(win, media_dir):
    """Estaba desactivado justo cuando hace falta."""
    w, app, _ = win
    _video(w, app, media_dir)
    w._menu_state()
    assert w.repair_act.isEnabled()
    w.state.unreadable = True
    w._menu_state()
    assert w.repair_act.isEnabled()
    others = [a for a in w._video_acts if a is not w.repair_act]
    assert others and not any(a.isEnabled() for a in others)
