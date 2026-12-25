"""0.11: prueba de TODOS los botones y opciones de menú de la ventana principal, en los dos modos y con
una foto y un vídeo abiertos. Cada uno se pulsa con los diálogos respondidos automáticamente («Cancelar»)
y se comprueba que:
  - tiene algo conectado (un botón sin nada conectado no hace nada al pulsarlo),
  - no lanza ninguna excepción,
  - los conmutadores reflejan su estado (pulsar dos veces vuelve al estado inicial).
"""
from __future__ import annotations

import subprocess
import sys

import pytest
from PIL import Image

# botones que cierran o reinician la aplicación (se prueban por separado o no tiene sentido pulsarlos aquí)
SKIP_TEXT = {"Salir", "Acerca de Visor Pericial"}


@pytest.fixture()
def win(tmp_path, monkeypatch):
    from PySide6.QtWidgets import (QApplication, QColorDialog, QDialog, QFileDialog, QInputDialog, QMenu,
                                   QMessageBox)
    from PySide6.QtGui import QColor
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    try:
        from visorpericial.mainwindow import MainWindow
        from visorpericial import tools
    except Exception as e:  # pragma: no cover - sin libmpv
        pytest.skip(str(e))
    # todos los diálogos se responden «Cancelar» / vacío
    for name in ("question", "warning", "information", "critical"):
        monkeypatch.setattr(QMessageBox, name, staticmethod(lambda *a, **k: QMessageBox.Cancel))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: ("", "")))
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", staticmethod(lambda *a, **k: ([], "")))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: ("", "")))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: ""))
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("", False)))
    monkeypatch.setattr(QInputDialog, "getInt", staticmethod(lambda *a, **k: (0, False)))
    monkeypatch.setattr(QInputDialog, "getDouble", staticmethod(lambda *a, **k: (0.0, False)))
    monkeypatch.setattr(QInputDialog, "getItem", staticmethod(lambda *a, **k: ("", False)))
    monkeypatch.setattr(QColorDialog, "getColor", staticmethod(lambda *a, **k: QColor()))
    monkeypatch.setattr(QMenu, "exec", lambda self, *a, **k: None)
    import webbrowser
    monkeypatch.setattr(webbrowser, "open", lambda *a, **k: True)
    from PySide6.QtGui import QDesktopServices
    monkeypatch.setattr(QDesktopServices, "openUrl", staticmethod(lambda *a, **k: True))

    photo = tmp_path / "foto.png"
    Image.new("RGB", (320, 240), (30, 120, 90)).save(photo)
    video = tmp_path / "video.mp4"
    subprocess.run([tools.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=d=2:s=320x240:r=25",
                    "-f", "lavfi", "-i", "sine=d=2", "-c:v", "libx264", "-c:a", "aac", "-shortest", str(video)],
                   check=True)
    # red de seguridad: los parches de clase no siempre alcanzan a los exec() de PySide, así que un
    # temporizador cierra cualquier menú emergente o diálogo modal que quede abierto
    from PySide6.QtCore import QTimer

    def _dismiss():
        p = app.activePopupWidget()
        if p is not None:
            p.close()
        m = app.activeModalWidget()
        try:
            if m is None or _close_via_button(m) or not m.isVisible():
                return
        except RuntimeError:
            return
        if isinstance(m, QDialog):
            m.reject()
        else:
            m.close()
    killer = QTimer()
    killer.timeout.connect(_dismiss)
    killer.start(30)
    STUCK.clear()
    w = MainWindow()
    w.resize(1500, 900)
    w.show()
    app.processEvents()
    yield w, app, photo, video
    assert not STUCK, "ventanas que no se cierran con su botón:\n" + "\n".join(STUCK)
    killer.stop()
    w.close()
    app.processEvents()


def _trace(msg):
    import os
    f = os.environ.get("VP_TRACE")
    if f:
        with open(f, "a") as fh:
            fh.write(msg + "\n")


def _pump(app, n=20):
    import time
    for _ in range(n):
        app.processEvents()
        time.sleep(0.005)


CLOSE_TEXTS = ("Cerrar", "Cancelar", "Close", "Cancel")
STUCK: list[str] = []


def _close_via_button(d) -> bool:
    """Cierra una ventana con su propio botón «Cerrar»/«Cancelar», como lo haría el usuario. Si el botón
    existe pero la ventana sigue abierta, se apunta en STUCK (es el fallo que tenía el editor de marcas)."""
    from PySide6.QtWidgets import QApplication, QPushButton
    for b in d.findChildren(QPushButton):
        t = b.text().replace("&", "").strip()
        if t in CLOSE_TEXTS and b.isVisibleTo(d) and b.isEnabled():
            _trace(f"  cierra {type(d).__name__} con «{t}»")
            b.click()
            for _ in range(5):
                QApplication.processEvents()
            try:
                still = d.isVisible()
            except RuntimeError:  # se cerró y se destruyó (WA_DeleteOnClose)
                return True
            if still:
                STUCK.append(f"{type(d).__name__} «{d.windowTitle()}»: «{t}» no la cierra")
                return False
            return True
    return False


def _close_others(app, w):
    for t in app.topLevelWidgets():
        try:
            if t is not w and t.isVisible() and t.isWindow() and type(t).__name__ not in ("QMenu", "_Toast",
                                                                                        "Toast"):
                if not _close_via_button(t):
                    t.close()
        except RuntimeError:
            pass


def _connected(b) -> bool:
    from PySide6.QtCore import SIGNAL
    if b.menu() is not None if hasattr(b, "menu") else False:
        return True
    if getattr(b, "defaultAction", lambda: None)() is not None:
        return True
    if b.group() is not None if hasattr(b, "group") else False:
        return True
    return any(b.receivers(SIGNAL(sig)) > 0 for sig in ("clicked()", "clicked(bool)", "toggled(bool)",
                                                         "pressed()", "released()"))


def _own_buttons(w):
    """Botones propios de la ventana (no los internos de Qt: barras de desplazamiento, pestañas, etc.)."""
    from PySide6.QtWidgets import (QAbstractButton, QAbstractSpinBox, QComboBox, QDockWidget, QScrollBar,
                                   QTabBar, QToolBar)
    out = []
    for b in w.findChildren(QAbstractButton):
        if not b.isVisibleTo(w) or not b.isEnabled():
            continue
        p, internal = b.parent(), False
        while p is not None and p is not w:
            if isinstance(p, (QScrollBar, QAbstractSpinBox, QComboBox)) or (
                    isinstance(p, QTabBar) and not b.toolTip()) or (isinstance(p, QDockWidget) and b.parent() is p):
                internal = True
                break
            p = p.parent()
        if internal or b.objectName().startswith("qt_") or isinstance(b.parent(), QToolBar) and \
                b.objectName() == "qt_toolbar_ext_button":
            continue
        if (b.text() or "").strip() in SKIP_TEXT:
            continue
        out.append(b)
    return out


def _label(b):
    return (b.text() or b.toolTip() or b.accessibleName() or b.objectName()).strip()[:60]


def _exercise(w, app, where: str):
    errors = []
    hook = sys.excepthook
    sys.excepthook = lambda t, v, tb: errors.append(f"{where}: {t.__name__}: {v}")
    try:
        from shiboken6 import isValid
        for b in _own_buttons(w):
            if not isValid(b) or not b.isVisibleTo(w):  # lo cerró o lo quitó un botón anterior (avisos, listas)
                continue
            name = _label(b)
            assert _connected(b), f"{where}: el botón «{name}» no tiene nada conectado"
            before = b.isChecked() if b.isCheckable() else None
            _trace(f"{where} btn {name}")
            try:
                b.click()
                _pump(app, 4)
                if b.isCheckable() and b.isVisibleTo(w) and b.isEnabled():
                    b.click()  # los conmutadores: dos veces deja el estado como estaba
                    _pump(app, 4)
                    if b.group() is None and b.objectName() != "modeBtn":
                        assert b.isChecked() == before, f"{where}: el conmutador «{name}» no vuelve a su estado"
            except AssertionError:
                raise
            except Exception as e:  # noqa: BLE001
                errors.append(f"{where}: «{name}»: {type(e).__name__}: {e}")
            _close_others(app, w)
    finally:
        sys.excepthook = hook
    return errors


def _menu_actions(menu, out):
    for a in menu.actions():
        if a.isSeparator() or not a.isVisible() or not a.isEnabled():
            continue
        if a.menu() is not None:
            _menu_actions(a.menu(), out)
        else:
            out.append(a)
    return out


def _exercise_menus(w, app, where: str):
    errors = []
    hook = sys.excepthook
    sys.excepthook = lambda t, v, tb: errors.append(f"{where}: {t.__name__}: {v}")
    try:
        acts = []
        for top in w.menuBar().actions():
            if top.isVisible() and top.menu() is not None:
                _menu_actions(top.menu(), acts)
        # y los desplegables de los botones de la barra superior (Editar vídeo, Exportar, En lote, Caso…)
        # (también los que van al desplegable «»» de la barra cuando la pantalla es estrecha)
        from PySide6.QtWidgets import QToolBar, QToolButton
        for tb in w.findChildren(QToolBar):
            for a in tb.actions():
                b = tb.widgetForAction(a)
                if a.isVisible() and isinstance(b, QToolButton) and b.menu() is not None:
                    _menu_actions(b.menu(), acts)
        seen = set()
        acts = [a for a in acts if not (id(a) in seen or seen.add(id(a)))]
        for a in acts:
            text = a.text().replace("&", "")
            if text in SKIP_TEXT or text.startswith("Cerrar pestaña"):
                continue
            from PySide6.QtCore import SIGNAL
            assert a.receivers(SIGNAL("triggered(bool)")) + a.receivers(SIGNAL("triggered()")) + \
                a.receivers(SIGNAL("toggled(bool)")) > 0 or a.actionGroup() is not None, \
                f"{where}: la opción de menú «{text}» no tiene nada conectado"
            _trace(f"{where} menu {text}")
            try:
                a.trigger()
                _pump(app, 3)
                if a.isCheckable() and a.actionGroup() is None and a.isVisible():
                    a.trigger()
                    _pump(app, 3)
            except Exception as e:  # noqa: BLE001
                errors.append(f"{where}: menú «{text}»: {type(e).__name__}: {e}")
            _close_others(app, w)
            if not w.isVisible():
                w.show()
    finally:
        sys.excepthook = hook
    return errors


@pytest.mark.parametrize("mode", ["ver", "editar", "pericial"])
def test_every_button_with_photo_and_video(win, mode):
    w, app, photo, video = win
    w.set_ui_mode(mode, quiet=True)
    errors = []
    w.open_file(str(photo))
    _pump(app, 40)
    errors += _exercise(w, app, f"{mode}/foto")
    w.set_ui_mode(mode, quiet=True)
    w.open_file(str(video), new_tab=True)
    _pump(app, 60)
    errors += _exercise(w, app, f"{mode}/vídeo")
    assert not errors, "\n".join(errors)


@pytest.mark.parametrize("mode", ["ver", "editar", "pericial"])
def test_every_menu_option(win, mode):
    w, app, photo, video = win
    w.set_ui_mode(mode, quiet=True)
    w.open_file(str(video))
    _pump(app, 60)
    errors = _exercise_menus(w, app, f"{mode}/menús")
    assert not errors, "\n".join(errors)


def test_marcar_opens_editor_and_cerrar_closes_it(win):
    """El caso que Lucas encontró: «Marcar» abre el editor y su botón «Cerrar» lo cierra."""
    import time
    from visorpericial.dialogs.annotate_dialog import MarksEditor
    w, app, photo, video = win
    w.set_ui_mode("pericial", quiet=True)
    w.open_file(str(photo))
    _pump(app, 40)
    w.mark_btn.click()
    ed = None
    t0 = time.time()
    while ed is None and time.time() - t0 < 20:
        _pump(app, 5)
        ed = next((t for t in app.topLevelWidgets() if isinstance(t, MarksEditor) and t.isVisible()), None)
    assert ed is not None, "«Marcar» no abrió el editor"
    assert _close_via_button(ed), "el editor no tiene botón «Cerrar»"
    assert not STUCK


def test_u03_every_dialog_fits_screen_with_buttons_reachable(win, monkeypatch):
    """Auditoría 0.10.1, U03: cada diálogo que se abre desde los menús y la barra cabe en la pantalla
    (800 px de ancho en la plataforma de pruebas) y su botón de Cancelar/Cerrar queda dentro."""
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QPushButton
    from visorpericial.ui import fit as F
    w, app, photo, video = win
    state, seen = {}, set()
    real = F.fit_window

    def rec(d):
        """Se queda con el resultado de la ÚLTIMA pasada de ajuste de cada diálogo (la primera ocurre antes de
        que el sistema coloque la ventana)."""
        real(d)
        try:
            av = d.screen().availableGeometry()
            name = type(d).__name__ + " «" + d.windowTitle()[:30] + "»"
            seen.add(name)
            issues = []
            if not av.contains(d.frameGeometry()):
                issues.append(f"{name}: {d.frameGeometry()} fuera de {av}")
            for b in d.findChildren(QPushButton):
                if b.text().replace("&", "") in CLOSE_TEXTS and b.isVisibleTo(d):
                    g = QRect(b.mapToGlobal(b.rect().topLeft()), b.size())
                    if not av.contains(g):
                        issues.append(f"{name}: «{b.text()}» fuera de la pantalla")
            state[name] = issues
        except RuntimeError:
            pass
    monkeypatch.setattr(F, "fit_window", rec)
    w.set_ui_mode("pericial", quiet=True)
    w.open_file(str(video))
    _pump(app, 60)
    _exercise_menus(w, app, "vídeo")
    w.open_file(str(photo))
    _pump(app, 40)
    _exercise_menus(w, app, "foto")
    assert len(seen) >= 20, seen
    bad = [i for v in state.values() for i in v]
    assert not bad, "\n".join(bad)


def test_editor_buttons_all_work_and_export_opens_dialog(win, monkeypatch):
    """Lucas (18-12-2026): en el editor de una foto con formas, «Exportar copia» no hacía nada. El botón le
    pasaba a export_copy el «checked» de Qt como si fueran las opciones y fallaba en silencio. Se pulsan todos
    los botones del editor y se comprueba que «Exportar copia» abre su ventana de opciones."""
    import time
    from shiboken6 import isValid
    from visorpericial.dialogs import annotate_dialog as AD
    w, app, photo, video = win
    w.set_ui_mode("pericial", quiet=True)
    w.open_file(str(photo))
    _pump(app, 40)
    w.mark_btn.click()
    ed, t0 = None, time.time()
    while ed is None and time.time() - t0 < 20:
        _pump(app, 5)
        ed = next((t for t in app.topLevelWidgets() if isinstance(t, AD.MarksEditor) and t.isVisible()), None)
    assert ed is not None
    opened = []
    monkeypatch.setattr(AD.ExportDialog, "exec", lambda self: opened.append(1) or 0)
    errors = []
    hook = sys.excepthook
    sys.excepthook = lambda t, v, tb: errors.append(f"{t.__name__}: {v}")
    try:
        ed.export_btn.click()
        _pump(app, 4)
        assert opened, "«Exportar copia» no abre sus opciones"
        for b in _own_buttons(ed):
            if not isValid(b) or not b.isVisibleTo(ed) or _label(b) in ("Cerrar", "Volver al visor"):
                continue
            assert _connected(b), f"el botón «{_label(b)}» del editor no tiene nada conectado"
            b.click()
            _pump(app, 3)
            if b.isCheckable() and isValid(b) and b.isEnabled() and b.isVisibleTo(ed):
                b.click()
                _pump(app, 3)
        acts = []
        from PySide6.QtWidgets import QToolButton
        for tb in ed.findChildren(QToolButton):
            if tb.menu() is not None:
                _menu_actions(tb.menu(), acts)
        for a in acts:
            a.trigger()
            _pump(app, 3)
    finally:
        sys.excepthook = hook
    assert not errors, "\n".join(errors)
    assert _close_via_button(ed)


def test_no_button_passes_checked_as_an_argument():
    """Revisión estática: `clicked`/`triggered` de Qt envían «checked» (False) al método conectado. Si ese
    método tiene parámetros opcionales (opciones, destino, índice…) recibe False en vez de su valor por defecto y
    falla o hace otra cosa. Hay que conectarlos con lambda."""
    import ast
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "visorpericial"
    bad = []
    trees = {f: ast.parse(f.read_text(encoding="utf-8")) for f in root.rglob("*.py")}

    def is_window(cls):  # la ventana principal está repartida: un botón de una parte llama a métodos de otra (0.16.4)
        return cls.name == "MainWindow" or cls.name.endswith("Mixin")

    def own(cls):
        return {m.name: m for m in cls.body if isinstance(m, ast.FunctionDef)}
    window = {}
    for tree in trees.values():
        for cls in [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and is_window(n)]:
            window.update(own(cls))
    assert {"_build_menu", "toggle_play", "export_frame"} <= set(window)
    for f, tree in trees.items():
        for cls in [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]:
            methods = window if is_window(cls) else own(cls)
            for node in ast.walk(cls):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr == "connect" and node.args):
                    continue
                sig = node.func.value
                if not (isinstance(sig, ast.Attribute) and sig.attr in ("clicked", "triggered")):
                    continue
                a = node.args[0]
                if isinstance(a, ast.Attribute) and isinstance(a.value, ast.Name) and a.value.id == "self" \
                        and a.attr in methods:
                    params = [x.arg for x in methods[a.attr].args.args[1:]]
                    if params and params[0] not in ("checked", "on", "_checked", "_", "ix", "index"):  # vistas: índice
                        bad.append(f"{f.name}:{node.lineno} {sig.attr} → {a.attr}({', '.join(params)})")
    assert not bad, "\n".join(bad)
