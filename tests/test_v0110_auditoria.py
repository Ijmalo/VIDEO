"""Auditoría de la 0.10.1 (interfaz y correcciones), comprobada sobre la 0.11.0. Cada prueba lleva el
identificador del hallazgo (A01…, U01…, V01…)."""
from __future__ import annotations

import pytest
from PIL import Image, ImageChops

from test_f4 import editor  # noqa: F401  (fixture del editor de marcas)


def _export_pair(ed, tmp, tag):
    from visorpericial.dialogs.annotate_dialog import ExportDialog
    o = ExportDialog(ed).options()
    o = dict(o, protected=True, stamp=False)
    outs = {}
    for area in ("completa", "zona"):
        p = tmp / f"{tag}_{area}.png"
        ed._export_job(dict(o, area=area), p)()
        outs[area] = p
    return outs


# A01 · P0: recortar una elipse protegida no puede destapar nada
@pytest.mark.parametrize("rot", [0, 90, 180, 270])
@pytest.mark.parametrize("crop", [
    [.5, 0, 1, 1],            # mitad derecha (el caso del informe)
    [0, 0, .5, 1],            # mitad izquierda
    [0, 0, 1, .5],            # mitad superior
    [0, .5, 1, 1],            # mitad inferior
    [.5, .5, 1, 1],           # esquina
    [.3, .3, .6, .62],        # recorte dentro de la elipse con bordes cortándola
    [.5, .2, .5025, .8],      # un píxel de ancho
])
def test_a01_protected_ellipse_crop_preserves_geometry(editor, rot, crop):  # noqa: F811
    from visorpericial.annotations.model import Mark
    ed, app, tmp, host = editor
    ed.rot = rot
    ed.doc.marks = [Mark("mask", [[.25, .25], [.75, .75]], style={"mask_shape": "ellipse", "fill": "#000000"})]
    ed.crop_frac = list(crop)
    outs = _export_pair(ed, tmp, f"r{rot}")
    zone = ed.export_map("zona").crop
    with Image.open(outs["completa"]) as full, Image.open(outs["zona"]) as part:
        ref = full.convert("RGB").crop(tuple(int(v) for v in zone))
        assert part.size == ref.size
        assert ImageChops.difference(ref, part.convert("RGB")).getbbox() is None


def test_a01_two_overlapping_ellipses_crop(editor):  # noqa: F811
    from visorpericial.annotations.model import Mark
    ed, app, tmp, host = editor
    ed.doc.marks = [Mark("mask", [[.2, .3], [.6, .9]], style={"mask_shape": "ellipse", "fill": "#000000"}),
                    Mark("mask", [[.45, .1], [.95, .7]], style={"mask_shape": "ellipse", "fill": "#202020"})]
    ed.crop_frac = [.4, .25, .8, .75]
    outs = _export_pair(ed, tmp, "solape")
    zone = ed.export_map("zona").crop
    with Image.open(outs["completa"]) as full, Image.open(outs["zona"]) as part:
        ref = full.convert("RGB").crop(tuple(int(v) for v in zone))
        assert ImageChops.difference(ref, part.convert("RGB")).getbbox() is None


def test_a01_verifier_is_independent_of_the_painter(editor, monkeypatch):  # noqa: F811
    """Si la pintura vuelve a equivocarse de forma (la elipse inscrita en la caja recortada, como en 0.10.1),
    la comprobación con la referencia geométrica lo detecta y no se entrega nada."""
    from PIL import ImageDraw
    from visorpericial.annotations import render as R
    from visorpericial.annotations.model import Mark

    def old_mask(m, mp, box):
        rw, rh = box[2] - box[0], box[3] - box[1]
        mk = Image.new("L", (rw, rh), 0)
        ImageDraw.Draw(mk).ellipse((0, 0, rw - 1, rh - 1), fill=255)
        return mk
    monkeypatch.setattr(R, "ellipse_mask", old_mask)
    ed, app, tmp, host = editor
    ed.doc.marks = [Mark("mask", [[.25, .25], [.75, .75]], style={"mask_shape": "ellipse", "fill": "#000000"})]
    ed.crop_frac = [.5, 0, 1, 1]
    from visorpericial.dialogs.annotate_dialog import ExportDialog
    o = dict(ExportDialog(ed).options(), protected=True, stamp=False, area="zona")
    out = tmp / "fallo.png"
    with pytest.raises(RuntimeError, match="comprobación"):
        ed._export_job(o, out)()
    assert not out.exists()
