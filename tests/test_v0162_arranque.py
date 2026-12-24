"""0.16.2: la ventana aparece antes y ninguna exportación con sonido AAC se queda sin terminar."""
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from test_v0134_fallos import qtbot_app, win  # noqa: F401

from visorpericial import tools

FF = tools.ffmpeg()


def test_the_window_opens_without_loading_the_image_libraries(tmp_path):
    """Pillow y NumPy tardan décimas en cargarse: se cargan con la ventana ya a la vista."""
    code = ("import sys, os; from PySide6.QtWidgets import QApplication; app = QApplication([]); import locale; "
            "locale.setlocale(locale.LC_NUMERIC, 'C'); from visorpericial.mainwindow import MainWindow; w = MainWindow(None); "
            "print([m for m in ('PIL.Image', 'numpy') if m in sys.modules], flush=True); os._exit(0)")
    env = dict(os.environ, VISOR_CONFIG=str(tmp_path), QT_QPA_PLATFORM="offscreen", HOME=str(tmp_path),
               USERPROFILE=str(tmp_path))
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=90,
                       cwd=str(Path(__file__).resolve().parent.parent))
    if "libmpv" in r.stderr and not r.stdout.strip():
        pytest.skip("sin libmpv")
    assert r.stdout.strip().endswith("[]"), r.stdout + r.stderr[-800:]


def test_memory_is_measured_on_this_system():
    """En Windows salía siempre 0 (identificador del proceso cortado a 32 bits) y el diagnóstico no servía."""
    from visorpericial.services.diag import memory_mib
    assert (memory_mib()[0] or 0) > 5


def test_each_icon_is_read_once(monkeypatch):
    from PySide6.QtWidgets import QApplication
    from visorpericial.ui import theme
    _app = QApplication.instance() or QApplication([])
    theme._svg.cache_clear()
    for color in ("#123456", "#654321"):
        for px in (15, 31):
            assert not theme._pixmap("check", color, px).isNull()
    assert theme._svg.cache_info().misses == 1


def test_aac_never_uses_the_method_that_can_hang():
    """FFmpeg 9.1 estrenó un método («nmr») que con algunos sonidos no termina nunca."""
    from visorpericial import operations as ops
    assert ops.steady_aac(["-i", "a", "-c:a", "aac", "-b:a", "192k", "b.mp4"]) == [
        "-i", "a", "-c:a", "aac", "-aac_coder:a", "twoloop", "-b:a", "192k", "b.mp4"]
    one = ["-i", "a", "-c:a", "copy", "-c:a:1", "aac", "-b:a:1", "192k", "aac"]
    assert ops.steady_aac(one) == one[:6] + ["-aac_coder:a:1", "twoloop"] + one[6:]
    done = ops.steady_aac(one)
    assert ops.steady_aac(done) == done
    assert ops.steady_aac(["-i", "aac", "-c:a", "flac", "b.mkv"]) == ["-i", "aac", "-c:a", "flac", "b.mkv"]


def test_a_beep_after_silence_is_encoded_to_aac(tmp_path):
    from visorpericial import operations as ops
    src, out = tmp_path / "a.mp2", tmp_path / "b.mp4"
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i",
                    "aevalsrc='if(between(t,3,3.2),sin(2*PI*1000*t),0)':d=4:s=48000", "-c:a", "mp2", str(src)], check=True)
    t = time.monotonic()
    ops.run_ffmpeg(["-i", str(src), "-c:a", "aac", "-b:a", "192k", str(out)],
                   cancelled=lambda: time.monotonic() - t > 30)
    assert out.stat().st_size > 1000


def test_fonts_of_other_systems_are_not_searched(monkeypatch):
    from visorpericial.ui import theme
    names = ("Menlo", "Consolas", "DejaVu Sans Mono", "monospace")
    for system, want in (("win32", ["Consolas"]), ("darwin", ["Menlo"]), ("linux", ["DejaVu Sans Mono", "monospace"])):
        monkeypatch.setattr(sys, "platform", system)
        assert theme.families(*names) == want
    assert theme.families("Arial") == ["Arial"]


def test_a_new_case_is_noted_with_its_opening_time_even_if_later(tmp_path):
    from visorpericial.custody import CaseFolder
    case = CaseFolder(tmp_path / "caso", later=True)
    assert not case.log_path.exists()
    opened = case._opened
    case.log("Otra cosa")
    assert [e["accion"] for e in case.entries()] == ["Caso abierto", "Otra cosa"]
    assert case.entries()[0]["fecha"] == opened
    case.note_opened()
    assert len(case.entries()) == 2
    assert len(CaseFolder(tmp_path / "otro").entries()) == 1
    assert len(CaseFolder(tmp_path / "tercero", later=True).entries()) == 1


# Lo que tiene Segoe UI, la letra de Windows, además del latín, griego y cirílico. Un símbolo que no esté obliga a cargar
# todas las letras instaladas: medio segundo de arranque por «▾» y «⋯».
IN_SEGOE = set("–—‘’“”„†‡•…‰′″‹›⁄€ℓ№™Ω←↑→↓↔↕∂∆∏∑−√∞∫≈≠≤≥■□▪▫▲►▼◄◊○●◘◙◦")


def _strange(text: str) -> set[str]:
    return {c for c in text if ord(c) > 0x17F and c not in IN_SEGOE and not 0x370 <= ord(c) < 0x530}


def test_the_first_window_only_uses_symbols_of_the_windows_font(win):  # noqa: F811
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import QComboBox, QLabel, QLineEdit, QTabWidget, QToolButton, QAbstractButton
    bad: dict[str, set] = {}
    for mode in ("ver", "editar", "pericial"):
        win.set_ui_mode(mode)
        texts = [w.text() for w in win.findChildren(QLabel) + win.findChildren(QAbstractButton) + win.findChildren(QAction)]
        texts += [w.placeholderText() for w in win.findChildren(QLineEdit)]
        texts += [w.itemText(i) for w in win.findChildren(QComboBox) for i in range(w.count())]
        texts += [w.tabText(i) for w in win.findChildren(QTabWidget) for i in range(w.count())]
        for t in texts:
            if _strange(t):
                bad.setdefault(t, set()).update(_strange(t))
    assert not bad
    assert win.findChildren(QToolButton)


def test_menu_buttons_show_an_arrow_only_next_to_their_text(win):  # noqa: F811
    from PySide6.QtCore import Qt
    from visorpericial.ui.menu_button import MenuButton
    b = win.exp_btn
    assert isinstance(b, MenuButton) and b.text().strip() == "Exportar"
    b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
    wide = b.sizeHint().width()
    b.setToolButtonStyle(Qt.ToolButtonIconOnly)
    assert not b._arrow() and b.sizeHint().width() < wide - MenuButton.ROOM
