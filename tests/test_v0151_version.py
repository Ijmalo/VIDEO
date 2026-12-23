"""0.15.1: la versión y el autor se ven siempre, abajo a la izquierda (petición de Lucas)."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from test_v0134_fallos import pump, qtbot_app, wait, win  # noqa: F401
from visorpericial import APP_AUTHOR, APP_SIGNATURE, APP_VERSION

ROOT = Path(__file__).resolve().parent.parent


def _seen(w) -> None:
    """El rótulo está entero, en la esquina inferior izquierda y sin nada encima."""
    from PySide6.QtCore import QPoint
    lbl = w.statusBar().pinned
    assert lbl.isVisible() and lbl.text() == APP_SIGNATURE
    assert lbl.width() >= lbl.sizeHint().width()
    pos = lbl.mapTo(w, QPoint(0, 0))
    assert pos.x() <= 12 and pos.y() + lbl.height() >= w.height() - 4
    assert w.childAt(lbl.mapTo(w, lbl.rect().center())) is lbl


def test_text_has_version_and_author():
    assert APP_AUTHOR == "10815.7 + IA"
    assert APP_VERSION in APP_SIGNATURE and APP_AUTHOR in APP_SIGNATURE


def test_every_place_says_the_same_version():
    assert f'"CFBundleShortVersionString": "{APP_VERSION}"' in (ROOT / "packaging/visorpericial.spec").read_text("utf-8")
    assert f"prototipo {APP_VERSION}" in (ROOT / "README.md").read_text("utf-8")
    leeme = (ROOT / "docs/LEEME.txt").read_text("utf-8")
    assert re.match(rf"VISOR PERICIAL {re.escape(APP_VERSION)} ", leeme) and f"Novedades de la {APP_VERSION}" in leeme


@pytest.mark.parametrize("mode", ["ver", "editar", "pericial"])
@pytest.mark.parametrize("width", [1000, 1440])
def test_visible_in_every_mode(win, mode, width):  # noqa: F811
    win.set_ui_mode(mode, quiet=True)
    win.resize(width, 720)
    pump(0.2)
    _seen(win)


def test_messages_do_not_hide_it(win):  # noqa: F811
    win.set_ui_mode("pericial", quiet=True)
    sb = win.statusBar()
    sb.showMessage("Marcador «prueba» en 00:00:01.000 " * 20)
    pump(0.2)
    _seen(win)
    r = sb.message_rect()
    assert r.left() > sb.pinned.geometry().right()  # el mensaje empieza después del rótulo
    assert r.right() < win.avisos_btn.x() and r.width() > 100
    sb.clearMessage()
    pump(0.2)
    _seen(win)
    assert win.case_lbl.isVisible() and win.case_lbl.x() > sb.pinned.geometry().right()


def test_still_there_with_panels_hidden_and_after_fullscreen(win):  # noqa: F811
    win.toggle_panels()
    pump(0.2)
    _seen(win)
    win.toggle_panels()
    win.toggle_fullscreen()
    pump(0.2)
    win.toggle_fullscreen()
    assert wait(lambda: win.statusBar().isVisible() and not win.isFullScreen())
    pump(0.2)
    _seen(win)


def test_fits_after_changing_theme_or_font(win):  # noqa: F811
    lbl = win.statusBar().pinned
    f = lbl.font()
    lbl.setStyleSheet("font-size: 19px;")
    pump(0.2)
    _seen(win)
    assert win.statusBar().contentsMargins().left() > lbl.geometry().right()
    lbl.setStyleSheet("")
    lbl.setFont(f)


def test_about_shows_the_author(win, monkeypatch):  # noqa: F811
    from visorpericial import mainwindow
    said = []
    monkeypatch.setattr(mainwindow.QMessageBox, "about", lambda *a: said.append(a[-1]))
    win.about()
    assert APP_AUTHOR in said[0] and APP_VERSION in said[0]
