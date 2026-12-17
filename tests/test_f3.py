"""F3: «Añadir marcas». Prueba de salida obligatoria del plan: foto con orientación EXIF 6 y vídeo VFR;
correcciones, giro, ampliación, flecha curva sobre una referencia, texto y cubierta sobre una «matrícula».
La flecha apunta al mismo detalle (±1 px), los filtros siguen activos, la cubierta tapa toda la región y
la huella del original no cambia. También con recorte, sin correcciones y cancelando."""
from __future__ import annotations

import math
from pathlib import Path

import pytest
from PIL import Image

from visorpericial import operations as ops
from visorpericial.annotations import geometry as G
from visorpericial.annotations import render as R
from visorpericial.annotations.model import Mark, MarkDoc
from visorpericial.hashing import sha256
from visorpericial.services import export_bundle as EB
from visorpericial.services.capture import Selection, capture


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _red_center(img: Image.Image, exact=None) -> tuple[float, float]:
    """Centro de los píxeles rojos puros (o de un color exacto): la referencia geométrica."""
    img = img.convert("RGB")
    w, h = img.size
    px = img.load()
    xs, ys = [], []
    for y in range(h):
        for x in range(w):
            r, g, b = px[x, y]
            if (px[x, y] == exact) if exact else (r > 200 and g < 60 and b < 60):
                xs.append(x)
                ys.append(y)
    assert xs, "no se encontró la referencia roja"
    return (sum(xs) / len(xs) + 0.5, sum(ys) / len(ys) + 0.5)


def _photo_exif6(path: Path):
    """Foto que SE VE de 240×160 con un punto rojo en (180, 40); guardada girada con orientación 6."""
    shown = Image.new("RGB", (240, 160), (90, 90, 90))
    for x in range(176, 184):
        for y in range(36, 44):
            shown.putpixel((x, y), (255, 0, 0))
    for x in range(20, 80):  # «matrícula» clara
        for y in range(120, 140):
            shown.putpixel((x, y), (240, 240, 240))
    stored = shown.transpose(Image.Transpose.ROTATE_90)  # orientación 6 = girar 90° horario al mostrar
    ex = Image.Exif()
    ex[0x0112] = 6
    stored.save(path, "PNG", exif=ex.tobytes()) if path.suffix == ".png" else stored.save(path, "JPEG", quality=100, exif=ex.tobytes())


def _check_output(cap, rot, crop_frac, marks, tmp_path, name, exact=None):
    base = Image.open(cap.corrected)
    rw, rh = G.rot_dims(cap.width, cap.height, rot)
    crop = G.crop_box(crop_frac, rw, rh) if crop_frac else None
    mp = G.Mapping(cap.width, cap.height, rot, crop, 1.0)
    # 1) la referencia está donde la geometría dice (sin marcas)
    clean = R.qimage_to_pil(R.compose(base, None, [], mp, with_marks=False))
    ref = _red_center(clean, exact)
    # 2) con marcas: exportar, comprobar
    q = R.compose(base, None, marks, mp)
    pub = EB.publish(R.qimage_to_pil(q), tmp_path / name, "PNG")
    out = Image.open(pub.path).convert("RGB")
    assert out.size == (int(mp.out_w), int(mp.out_h))
    arrow = next(m for m in marks if m.kind == "curve_arrow")
    tip = mp.to_out(*arrow.pts[1])
    assert math.hypot(tip[0] - ref[0], tip[1] - ref[1]) <= 1.0, (tip, ref)
    # la punta pinta el color de la flecha justo antes del extremo
    tan = G.quad_tangent(mp.to_out(*arrow.pts[0]), mp.to_out(*arrow.ctrl), tip, 1.0)
    L = math.hypot(*tan)
    probe = (int(tip[0] - tan[0] / L * 3), int(tip[1] - tan[1] / L * 3))
    assert out.getpixel(probe)[0] > 200 and out.getpixel(probe)[1] > 150  # amarillo
    # 3) la cubierta tapa TODA su región (bordes incluidos)
    mask = next(m for m in marks if m.kind == "mask")
    box = R.privacy_box(mask, mp, out.width, out.height)
    if box is None:  # la «matrícula» queda fuera de la zona exportada
        assert mp.visibility(mask.bbox()) == "fuera"
        return out, mp
    others = [m for m in marks if m.kind != "mask"]

    def repaint(img):
        from PySide6.QtGui import QPainter
        q = R.pil_to_qimage(img)
        p = QPainter(q)
        R.paint_marks(p, others, mp)
        p.end()
        return R.qimage_to_pil(q)
    assert EB.verify_cover(pub.path, [box], [(0, 0, 0)], repaint) == []
    # sin cubierta, la comprobación falla (la zona deja ver la imagen)
    q2 = R.compose(base, None, others, mp)
    pub2 = EB.publish(R.qimage_to_pil(q2), tmp_path / ("sin_" + name), "PNG")
    assert EB.verify_cover(pub2.path, [box], [(0, 0, 0)], repaint) == [0]
    return out, mp


def test_f3_photo_exif6(qapp, tmp_path):
    src = tmp_path / "foto_exif6.jpg"
    _photo_exif6(src)
    sha0 = sha256(str(src))
    sel = Selection("photo", str(src), None, None, str(tmp_path), filters=("eq=brightness=0.10",),
                    view_path=str(src), rotation=90)
    cap = capture(sel, tmp_path / "work")
    assert (cap.width, cap.height) == (240, 160)  # la orientación EXIF se aplica una sola vez
    # los filtros siguen activos en la base corregida
    a, b = Image.open(cap.raw).getpixel((5, 5)), Image.open(cap.corrected).getpixel((5, 5))
    assert b[0] > a[0] + 10
    ref_uv = (180 / 240, 40 / 160)
    arrow = Mark("curve_arrow", [[0.2, 0.8], list(ref_uv)], ctrl=[0.3, 0.2])
    text = Mark("text", [[0.05, 0.05]], text="Punto de impacto ñ")
    mask = Mark("mask", [[20 / 240, 120 / 160], [80 / 240, 140 / 160]])
    marks = [mask, arrow, text]
    out, mp = _check_output(cap, 90, None, marks, tmp_path, "foto.png")
    assert out.size == (160, 240)  # girada
    # con recorte (zona ampliada), sin correcciones
    _check_output(cap, 90, (0.0, 0.5, 1.0, 1.0), marks, tmp_path, "foto_zona.png")
    assert sha256(str(src)) == sha0


def test_f3_video_vfr(qapp, media_dir, tmp_path):
    from visorpericial import media
    src = str(media_dir / "vfr.mkv")
    sha0 = sha256(src)
    info = media.probe(src)
    idx = media.packet_index(src, info)
    i = len(idx) // 2
    sel = Selection("video", src, None, None, str(tmp_path), stream_index=(media.main_video_stream(info) or {}).get("index"),
                    ordinal=i, t=idx.times[i], gap=idx.seek_gap(i), tie_skip=idx.tie_skip(i),
                    filters=("eq=brightness=0.08",), rotation=270)
    cap = capture(sel, tmp_path / "work")
    # base corregida = fotograma exacto + filtro (misma geometría)
    plain = tmp_path / "plain.png"
    ops.export_frame(src, plain, idx.times[i], idx.seek_gap(i), sel.stream_index, skip=sel.tie_skip)
    assert Image.open(plain).tobytes() == Image.open(cap.raw).tobytes()
    # se pinta una referencia roja en la base para comprobar la geometría (sustituye a un detalle real)
    for pth in (cap.raw, cap.corrected):
        im = Image.open(pth).convert("RGB")
        for x in range(30, 36):
            for y in range(10, 16):
                im.putpixel((x, y), (17, 251, 5))
        im.save(pth)
    ref_uv = (33 / cap.width, 13 / cap.height)
    arrow = Mark("curve_arrow", [[0.8, 0.8], list(ref_uv)], ctrl=[0.9, 0.1])
    mask = Mark("mask", [[0.1, 0.6], [0.4, 0.75]])
    marks = [mask, arrow, Mark("text", [[0.5, 0.1]], text="Vehículo A")]
    _check_output(cap, 270, None, marks, tmp_path, "vfr.png", (17, 251, 5))
    _check_output(cap, 270, (0.0, 0.3, 0.9, 1.0), marks, tmp_path, "vfr_zona.png", (17, 251, 5))
    assert sha256(src) == sha0


def test_f3_geometry_roundtrip():
    for rot in (0, 90, 180, 270):
        mp = G.Mapping(400, 300, rot, (10, 20, 210, 180), 1.5)
        for u, v in ((0.1, 0.2), (0.9, 0.4), (0.5, 0.5)):
            x, y = mp.to_out(u, v)
            u2, v2 = mp.from_out(x, y)
            assert abs(u - u2) < 1e-9 and abs(v - v2) < 1e-9
    # 90° horario: (u, v) → (1 − v, u)
    assert G.rotate_uv(0.2, 0.3, 90) == (0.7, 0.2)


def test_f3_doc_roundtrip_and_invalid():
    d = MarkDoc(source={"kind": "photo", "width": 10, "height": 10},
                marks=[Mark("arrow", [[0, 0], [1, 1]]), Mark("mask", [[0.1, 0.1], [0.2, 0.2]], locked=True)])
    d2 = MarkDoc.from_dict(d.to_dict())
    assert [m.kind for m in d2.marks] == ["arrow", "mask"] and d2.marks[1].locked
    with pytest.raises(ValueError):
        MarkDoc.from_dict({"schema": 99})
    with pytest.raises(ValueError):
        MarkDoc.from_dict({"schema": 1, "objects": [{"kind": "script"}]})


def test_f3_publish_never_overwrites_original(tmp_path):
    src = tmp_path / "o.png"
    Image.new("RGB", (4, 4)).save(src)
    with pytest.raises(RuntimeError):
        EB.publish(Image.new("RGB", (4, 4), (255, 0, 0)), src, "PNG", protect=[str(src)])
    assert Image.open(src).getpixel((0, 0)) == (0, 0, 0)
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".vp_")]
