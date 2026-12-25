"""Versión 0.16.4: la ventana principal está repartida en visorpericial/window/. Lo que puede fallar sin dar error es que
una parte tape a otra, o que Qt tape a una parte: estas pruebas lo impiden."""
import ast
import builtins
import dis
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "visorpericial"


def _window():
    try:
        from visorpericial.mainwindow import MainWindow
    except OSError:
        pytest.skip("libmpv no disponible")
    parts = [c for c in MainWindow.__mro__ if c.__name__.endswith("Mixin")]
    return MainWindow, parts


def _own(cls):
    return {k for k in vars(cls) if not (k.startswith("__") and k.endswith("__"))}


def test_every_part_is_in_the_window():
    win, parts = _window()
    defined = {n.name for f in (ROOT / "window").glob("*.py") for n in ast.parse(f.read_text(encoding="utf-8")).body
               if isinstance(n, ast.ClassDef) and n.name.endswith("Mixin")}
    assert defined and defined <= {c.__name__ for c in parts}


def test_no_part_hides_another():
    win, parts = _window()
    owner, bad = {}, []
    for cls in [win, *parts]:
        for name in _own(cls) - {"staticMetaObject"}:
            if name in owner:
                bad.append(f"{name}: {owner[name]} y {cls.__name__}")
            owner[name] = cls.__name__
    assert not bad, bad


def test_qt_does_not_hide_any_part():
    """Las partes van detrás de QMainWindow: si una define «resizeEvent» o «close», se usaría la de Qt."""
    from PySide6.QtWidgets import QMainWindow
    _win, parts = _window()
    qt = set(dir(QMainWindow))
    bad = [f"{c.__name__}.{n}" for c in parts for n in _own(c) & qt]
    assert not bad, bad


def test_qt_events_are_handled_by_the_window():
    win, _parts = _window()
    for name in ("event", "closeEvent", "keyPressEvent", "keyReleaseEvent", "resizeEvent", "showEvent", "dragEnterEvent",
                 "dropEvent"):
        assert name in vars(win), name


def test_every_name_exists():
    """Cada nombre que usa una función tiene que estar en su archivo: si falta una importación, Python no lo dice hasta
    que se pulsa ese botón."""
    win, parts = _window()
    bad = []

    def look(code, names, where):
        for i in dis.get_instructions(code):
            if i.opname in ("LOAD_GLOBAL", "LOAD_NAME") and i.argval not in names and not hasattr(builtins, i.argval):
                bad.append(f"{where}: {i.argval}")
        for c in code.co_consts:
            if isinstance(c, types.CodeType):
                look(c, names, where)
    seen = 0
    for cls in [win, *parts]:
        for name, v in vars(cls).items():
            f = getattr(v, "__func__", v)
            while isinstance(f, types.FunctionType):
                look(f.__code__, f.__globals__, f"{cls.__name__}.{name}")
                seen += 1
                f = getattr(f, "__wrapped__", None)
    assert seen > 300 and not bad, bad


def test_no_file_grows_back():
    """Si un archivo de la ventana pasa de 900 líneas, toca repartirlo."""
    big = {f.name: n for f in [ROOT / "mainwindow.py", *(ROOT / "window").glob("*.py")]
           if (n := len(f.read_text(encoding="utf-8").splitlines())) > 900}
    assert not big, big
