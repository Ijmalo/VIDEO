"""0.11: rediseño de la interfaz en dos modos y correcciones pedidas por el usuario."""
from __future__ import annotations

import pytest
from PIL import Image

from visorpericial.annotations import geometry as G
from visorpericial.annotations import render as R
from visorpericial.annotations.model import Mark

from test_f4 import editor  # noqa: F401  (fixture del editor de marcas)


def _render(marks, w=200, h=150, base=(120, 140, 160)):
    from visorpericial.annotations.render import compose, qimage_to_pil
    img = Image.new("RGB", (w, h), base)
    mp = G.Mapping(w, h, 0, (0, 0, w, h), 1.0)
    return qimage_to_pil(compose(img, None, marks, mp, corrections=False))


def test_editor_close_button_closes(editor):
    """El botón «Cerrar» del editor no cerraba: QDialog.closeEvent llamaba a reject(), que volvía a close()."""
    from PySide6.QtCore import Qt
    ed, app, _tmp, host = editor
    ed.setAttribute(Qt.WA_DeleteOnClose, False)  # para poder comprobarlo después de cerrarse
    ed.show()
    app.processEvents()
    assert ed.isVisible()
    assert ed.close()
    app.processEvents()
    assert not ed.isVisible()
    assert host.marks_editor is None


def test_editor_escape_closes(editor):
    from PySide6.QtCore import Qt
    ed, app, _tmp, _host = editor
    ed.setAttribute(Qt.WA_DeleteOnClose, False)
    ed.show()
    app.processEvents()
    ed.reject()
    app.processEvents()
    assert not ed.isVisible()


def test_no_red_outline_on_privacy_marks(editor):
    """El editor dibujaba un recuadro rojo de trazos alrededor de toda ocultación."""
    from PySide6.QtGui import QImage, QPainter
    ed, app, _tmp, _host = editor
    ed.show()
    app.processEvents()
    ed.doc.marks.append(Mark("blur", [[0.2, 0.2], [0.6, 0.6]]))
    ed.sel_id = None
    ed._relayer(force=True)
    cv = ed.canvas
    img = QImage(cv.size(), QImage.Format_ARGB32)
    img.fill(0)
    p = QPainter(img)
    cv._paint_overlay(p)
    p.end()
    reds = sum(1 for x in range(0, img.width(), 2) for y in range(0, img.height(), 2)
               if (c := img.pixelColor(x, y)).alpha() and c.red() > 200 and c.green() < 100 and c.blue() < 100)
    assert reds == 0


def test_line_and_fill_transparent():
    base = (120, 140, 160)
    # rectángulo con línea y relleno transparentes: no cambia nada
    m = Mark("rect", [[0.2, 0.2], [0.8, 0.8]], style={"color": R.TRANSPARENT, "fill": R.TRANSPARENT})
    out = _render([m], base=base)
    assert out.getpixel((100, 75)) == base and out.getpixel((40, 30)) == base
    # solo relleno, sin línea
    m = Mark("rect", [[0.2, 0.2], [0.8, 0.8]], style={"color": R.TRANSPARENT, "fill": "#FF0000", "halo": True})
    out = _render([m], base=base)
    assert out.getpixel((100, 75))[0] > 200
    assert out.getpixel((40, 30))[0] > 200  # el borde también es relleno, sin halo negro
    # flecha con la punta rellena de otro color
    m = Mark("arrow", [[0.1, 0.5], [0.9, 0.5]], style={"color": "#00FF00", "fill": "#0000FF", "halo": False})
    out = _render([m], base=base)
    tip = out.getpixel((177, 75))
    assert tip[2] > 200 and tip[1] < 100


def test_text_fill_and_line_and_privacy_outline():
    base = (120, 140, 160)
    t = Mark("text", [[0.1, 0.1]], text="Hola", style={"color": "#FFFFFF", "bg": None, "line": "#FF0000",
                                                         "halo": False})
    out = _render([t], base=base)
    assert any(out.getpixel((x, 15))[0] > 200 and out.getpixel((x, 15))[1] < 100 for x in range(15, 60))
    # ocultación: por defecto sin línea; con «outline» se dibuja
    b = Mark("pixelate", [[0.2, 0.2], [0.8, 0.8]])
    out = _render([b], base=base)
    assert out.getpixel((40, 30)) == base
    b.style["outline"] = "#FF0000"
    out = _render([b], base=base)
    assert out.getpixel((40, 30))[0] > 200


def test_color_row_offers_transparent(editor):
    ed, app, _tmp, _host = editor
    ed.set_tool("rect")
    ed.props.refresh()
    assert ed.props.color.clear_btn.isVisibleTo(ed.props)
    ed.props.color.clear_btn.click()
    assert R.is_clear(ed.tool_style("rect")["color"])
    ed.props.fill.clear_btn.click()
    assert ed.tool_style("rect").get("fill") is None
    # una cubierta opaca nunca puede ser transparente
    ed.set_tool("mask")
    ed.props.refresh()
    assert not ed.props.fill.clear_btn.isVisibleTo(ed.props)
