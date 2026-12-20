"""0.13.2: en Windows las pruebas corren sin faulthandler (con él, las excepciones internas de LuaJIT de
libmpv provocaban volcados de pila inseguros y Python se cerraba de golpe)."""
from __future__ import annotations

import faulthandler
import sys

import pytest


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="solo Windows")
def test_faulthandler_off_on_windows():
    assert not faulthandler.is_enabled()


def test_app_does_not_enable_faulthandler():
    # La aplicación no lo activa: el cierre afectaba solo a las pruebas
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    code = "".join(p.read_text(encoding="utf-8") for p in (root / "visorpericial").rglob("*.py"))
    assert "faulthandler.enable" not in code
