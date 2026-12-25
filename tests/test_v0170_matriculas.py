"""Versión 0.17.0: aclarar una matrícula uniendo varios fotogramas (services/clarify.py)."""
import math
import subprocess

import numpy as np
import pytest
from PIL import Image, ImageDraw
from test_v0134_fallos import qtbot_app, wait, win  # noqa: F401

from visorpericial import media, tools
from visorpericial.services import clarify as C

FF = tools.find_tool("ffmpeg")
PW, PH = 1040, 220          # la placa de prueba, muy ampliada


def plate(seed=5):
    """Placa con trazos rectos: no depende de las letras instaladas en el equipo."""
    im = Image.new("RGB", (PW, PH), (232, 232, 228))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, PW - 1, PH - 1), outline=(20, 20, 20), width=10)
    d.rectangle((10, 10, 90, 209), fill=(20, 50, 160))
    rng = np.random.default_rng(seed)
    for k in range(7):
        x = 130 + k * 125
        for y0, y1, x0, x1 in ((40, 60, 0, 80), (100, 120, 0, 80), (160, 180, 0, 80), (40, 110, 0, 20), (40, 110, 60, 80),
                               (110, 180, 0, 20), (110, 180, 60, 80)):
            if rng.random() < .62:
                d.rectangle((x + x0, y0, x + x1, y1), fill=(18, 18, 22))
    return im


def make(path, n=21, size=(480, 270), width=70, speed=(5, 1.0), grow=1.01, noise=24, cover=(), swap=(), args=("-crf", "24"),
         codec="libx264", still=()):
    """Un coche que cruza con su matrícula, vista un poco de lado. Devuelve dónde están las esquinas en cada fotograma."""
    rng = np.random.default_rng(7)
    W, H = size
    car = Image.new("RGB", (2080, 700), (120, 30, 30))
    d = ImageDraw.Draw(car)
    d.rectangle((0, 380, 2080, 700), fill=(45, 45, 48))
    d.ellipse((60, 100, 380, 320), fill=(250, 240, 200))
    cars = {}
    for key in (False, True):
        c = car.copy()
        c.paste(plate(99 if key else 5), (520, 420))
        cars[key] = c
    bg = np.asarray(Image.fromarray(rng.integers(70, 150, (9, 16, 3), dtype=np.uint8)).resize(size, Image.BICUBIC), np.float32)
    raw, truth = [], []
    for k in range(n):
        if k in still:
            raw.append(raw[-1])
            truth.append(truth[-1])
            continue
        s, cx, cy = width * grow ** k / PW, 90 + speed[0] * k, 60 + speed[1] * k
        a = 2080 * s * math.cos(.3)
        h = C.homography([(0, 0), (2080, 0), (2080, 700), (0, 700)],
                         [(cx, cy), (cx + a, cy + 208 * s), (cx + a, cy + 950 * s), (cx, cy + 700 * s)])
        m = np.linalg.inv(h) @ np.diag([1 / 3, 1 / 3, 1])
        m = tuple((m / m[2, 2]).ravel()[:8])
        big = (W * 3, H * 3)
        img = np.asarray(cars[k in swap].transform(big, Image.PERSPECTIVE, m, Image.BILINEAR).resize(size, Image.BOX), np.float32)
        al = np.asarray(Image.new("L", car.size, 255).transform(big, Image.PERSPECTIVE, m).resize(size, Image.BOX), np.float32)
        img = img + bg * (1 - al[..., None] / 255)
        q = C.apply(h, [(520, 420), (520 + PW, 420), (520 + PW, 420 + PH), (520, 420 + PH)])
        if k in cover:
            x0, y0 = q.min(0).astype(int)
            x1, y1 = q.max(0).astype(int)
            img[max(0, y0 - 8):y1 + 8, x0 - 4:x0 + (x1 - x0) * 3 // 4] = (30, 160, 60)
        raw.append(np.clip(img + rng.normal(0, noise, img.shape), 0, 255).astype(np.uint8).tobytes())
        truth.append(q)
    subprocess.run([FF, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", "25", "-i", "-",
                    "-c:v", codec, *args, "-pix_fmt", "yuv420p", str(path)], input=b"".join(raw), check=True)
    return truth


def source(path):
    info = media.probe(str(path))
    idx = media.packet_index(str(path), info)
    if not idx.times:   # sin contenedor: los tiempos salen del análisis, como en el programa
        idx = media.FrameIndex(media.analyze_frames(str(path), info).times)
    return C.Source(str(path), idx.times, index=idx, linear=media.is_raw_stream(info))


def errors(stack, truth, ref):
    return [float(np.abs(C.apply(s.warp, truth[ref]) - truth[s.ordinal]).max()) for i, s in enumerate(stack.shots) if not s.why]


def likeness(img, straight=True):
    """Parecido (−1 a 1) con la placa sin ruido, con el mismo encuadre que el resultado enderezado."""
    H, W = img.shape[:2]
    w, h = W / (1 + C.MARGIN), H / (1 + 2 * C.MARGIN)
    ref = np.asarray(plate().resize((round(w), round(h)), Image.BOX).convert("L"), float)
    y, x = round((H - h) / 2), round((W - w) / 2)
    got = np.asarray(Image.fromarray(img).convert("L"), float)[y:y + ref.shape[0], x:x + ref.shape[1]]
    return float(np.corrcoef(got.ravel(), ref[:got.shape[0], :got.shape[1]].ravel())[0, 1])


@pytest.fixture(scope="module")
def car(tmp_path_factory):
    f = tmp_path_factory.mktemp("coche") / "coche.mp4"
    return f, make(f)


# ------------------------------------------------------------------ el cálculo
def test_frames_are_aligned_and_the_plate_is_clearer(tmp_path):
    f = tmp_path / "noche.mp4"
    truth = make(f, noise=60)   # mucho ruido, como de noche
    st = C.gather(source(f), 10, truth[10], 10, 10)
    assert [s.ordinal for s in st.shots] == list(range(21)) and st.shots[st.ref].ordinal == 10
    assert len(st.good) >= 19 and max(errors(st, truth, 10)) < 0.8, errors(st, truth, 10)
    r = C.combine(st, ratio=PW / PH)
    one, many = likeness(r["single"]), likeness(r["image"])
    assert many > one + 0.05 and many > 0.9, (one, many)
    med = C.combine(st, ratio=PW / PH, method="mediana")
    assert likeness(med["image"]) > one + 0.05
    assert r["image"].shape == r["single"].shape == med["image"].shape
    d = r["details"]
    assert d["fotogramas_unidos"] == [st.shots[i].ordinal for i in st.good] and d["fotograma_de_referencia"] == 10
    assert len(d["colocacion_de_cada_fotograma"]) == len(d["coincidencia"]) == len(st.good)
    again = C.combine(C.gather(source(f), 10, truth[10], 10, 10), ratio=PW / PH)
    assert np.array_equal(again["image"], r["image"])  # repetible: mismo vídeo y mismas opciones, misma imagen


def test_one_frame_is_that_frame(car):
    """Sin nada que unir ni ampliar, cada píxel es el del vídeo."""
    f, truth = car
    st = C.gather(source(f), 10, [(100, 60), (200, 60), (200, 120), (100, 120)], 0, 0)
    assert len(st.shots) == 1
    r = C.combine(st, scale=1, straighten=False)
    frame = next(C.read_frames(source(f), 10, 1))
    H, W = r["image"].shape[:2]
    x, y = 100 - math.ceil(100 * C.MARGIN / 2), 60 - math.ceil(60 * C.MARGIN)
    assert W > 100 and H > 60 and np.array_equal(r["image"], frame[y:y + H, x:x + W])
    assert np.array_equal(r["image"], r["single"])


def test_read_frames_are_the_exported_ones(car, tmp_path):
    from visorpericial import operations as ops
    src = source(car[0])
    got = list(C.read_frames(src, 4, 3))
    assert len(got) == 3
    for k, img in enumerate(got):
        out = tmp_path / f"{k}.png"
        ops.export_frame(src.path, out, src.times[4 + k], src.index.seek_gap(4 + k))
        assert np.array_equal(np.asarray(Image.open(out).convert("RGB")), img)


def test_covered_and_different_plates_are_left_out(tmp_path):
    f = tmp_path / "tapada.mp4"
    truth = make(f, cover=(13, 14), swap=(5, 6), noise=12)
    st = C.gather(source(f), 10, truth[10], 8, 8)
    out = {s.ordinal for s in st.shots if s.why}
    assert {5, 6, 13, 14} <= out, [(s.ordinal, round(s.score, 2), s.why) for s in st.shots]
    assert len(st.good) >= 10 and max(errors(st, truth, 10)) < 0.8


def test_stops_when_the_car_leaves(tmp_path):
    f = tmp_path / "sale.mp4"
    truth = make(f, speed=(22, 0), grow=1.0, noise=8)
    st = C.gather(source(f), 8, truth[8], 4, 12)
    last = max(s.ordinal for s in st.shots if not s.why)
    assert max(p[0] for p in truth[last]) <= 484 and last < 20
    assert st.shots[-1].why and max(errors(st, truth, 8)) < 0.8


def test_repeated_images_do_not_count(tmp_path):
    f = tmp_path / "repetidas.mkv"
    make(f, n=13, speed=(0, 0), grow=1.0, still=(7, 8, 9), args=("-qp", "0", "-preset", "ultrafast"))
    st = C.gather(source(f), 6, [(125, 82), (196, 88), (196, 106), (125, 98)], 6, 6)
    assert {s.ordinal for s in st.shots if s.why == "imagen repetida"} == {7, 8, 9}


def test_stream_without_container_and_mpeg_ts(tmp_path):
    for name, args in (("a.h264", ("-crf", "24", "-bf", "2")), ("a.ts", ("-crf", "24", "-bf", "2", "-g", "7"))):
        f = tmp_path / name
        truth = make(f, args=args)
        st = C.gather(source(f), 10, truth[10], 5, 5)
        assert [s.ordinal for s in st.shots] == list(range(5, 16))
        assert len(st.good) >= 9 and max(errors(st, truth, 10)) < 0.8


def test_straighten_layout():
    quad = [(10, 20), (110, 30), (110, 58), (10, 40)]
    st = C.Stack(0, quad, [C.Shot(0, 0.0)])
    (w, h), m, k = C.layout(st, 4, True, 520 / 110)
    inner = np.linalg.inv(m)
    p = C.apply(inner, quad)
    assert (p[1] - p[0])[0] / (p[3] - p[0])[1] == pytest.approx(520 / 110, rel=.02)
    assert abs(p[1][1] - p[0][1]) < 1e-6 and abs(p[3][0] - p[0][0]) < 1e-6   # queda recta
    assert k == 4 and w > 400
    # píxeles que no son cuadrados: 704×576 que se ve a 1024×576
    st.par = 1024 / 704
    (w2, _h), _m, _k = C.layout(st, 4, False)
    assert w2 / (110 - 10) == pytest.approx(4 * st.par * (1 + C.MARGIN), rel=.03)


def test_bad_zones(car):
    ok = [(100, 60), (200, 60), (200, 120), (100, 120)]
    assert not C.check_quad(ok)
    assert C.check_quad([]) and C.check_quad([ok[1], ok[0], ok[2], ok[3]]) and C.check_quad([(5, 5), (9, 5), (9, 7), (5, 7)])
    assert C.check_quad(ok[::-1])   # al revés saldría en espejo
    src = source(car[0])
    with pytest.raises(ValueError, match="se sale"):
        C.gather(src, 10, [(400, 60), (600, 60), (600, 120), (400, 120)], 2, 2)
    n = [0]

    def stop():
        n[0] += 1
        return n[0] > 3
    with pytest.raises(RuntimeError, match="cancelada"):
        C.gather(src, 10, car[1][10], 8, 8, cancelled=stop)


def test_flat_zone_is_said(tmp_path):
    f = tmp_path / "liso.mp4"
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "color=gray:s=320x180:r=10:d=1", str(f)], check=True)
    with pytest.raises(RuntimeError, match="ningún detalle"):
        C.gather(source(f), 5, [(100, 60), (200, 60), (200, 120), (100, 120)], 3, 3)


# ------------------------------------------------------------------ la ventana
def test_window(win, car, monkeypatch, tmp_path):  # noqa: F811
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QFileDialog
    f, truth = car
    win.set_ui_mode("editar")
    win.open_file(str(f), new_tab=False)
    assert wait(lambda: len(win.state.index) == 21)
    if QApplication.platformName() == "offscreen":   # sin pantalla no hay OpenGL y mpv no llega a pintar
        monkeypatch.setattr(win, "_settled", lambda: True)
        monkeypatch.setattr(win, "current_frame", lambda: 10)
    else:
        win.goto_frame(10)
        assert wait(lambda: win._settled() and win.current_frame() == 10)
    win.clarify_plate()
    assert wait(lambda: getattr(win, "_clarify_dlg", None) is not None, 20)
    d = win._clarify_dlg
    assert d.ref == 10 and not d.go.isEnabled() and not d.save_btn.isEnabled()
    d.show()
    # se marca con el ratón y se corrigen las esquinas
    vp = d.view.viewport()
    q = truth[10]
    a, b = d.view.mapFromScene(*q.min(0)), d.view.mapFromScene(*q.max(0))
    QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, a)
    QTest.mouseMove(vp, (a + b) / 2)
    QTest.mouseMove(vp, b)
    QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, b)
    assert len(d.view.quad) == 4 and d.go.isEnabled()
    c0 = d.view.mapFromScene(d.view.quad[1])
    c1 = d.view.mapFromScene(*q[1])
    QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, c0)
    QTest.mouseMove(vp, c1)
    QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, c1)
    assert abs(d.view.quad[1].x() - q[1][0]) < 1 and abs(d.view.quad[1].y() - q[1][1]) < 1
    x = d.view.quad[1].x()
    QTest.keyClick(d.view, Qt.Key_Left)
    assert d.view.quad[1].x() == pytest.approx(x - .25)
    QTest.mouseClick(vp, Qt.LeftButton, Qt.NoModifier, QPoint(3, 3))   # un clic suelto no borra la zona
    assert len(d.view.quad) == 4
    d.view.set_points([tuple(p) for p in q])
    d.run()
    assert not d.go.isEnabled()
    assert wait(lambda: d.result is not None and d._combine is None, 60)
    assert d.list.count() == 21 and len(d.used()) >= 19 and d.save_btn.isEnabled()
    assert d.out._pix is not None and d.single._pix is not None
    # quitar un fotograma y cambiar opciones deprisa: se queda lo último
    d.list.item(0).setCheckState(Qt.Unchecked)
    d.sharpen.setValue(20)
    d.sharpen.setValue(40)
    d.stretch.setChecked(True)
    assert wait(lambda: d._combine is None and not d._again and d.result["details"]["nitidez_pct"] == 40, 60)
    det = d.result["details"]
    assert 0 not in det["fotogramas_unidos"] and det["fotogramas_no_usados"]["0"] == "quitado a mano" and det["contraste_estirado_entre"]
    d.list.setCurrentRow(3)
    assert d.single_lbl.text().endswith(": 3")
    # guardar
    out = tmp_path / "placa.png"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
    d.save_btn.click()
    assert wait(lambda: win.case.entries() and win.case.entries()[-1]["accion"] == "Imagen aclarada", 30)
    e = win.case.entries()[-1]
    names = sorted(p.name for p in tmp_path.glob("placa*"))
    assert names == ["placa.png", "placa.png.txt", "placa_un_fotograma.png"]
    assert np.array_equal(np.asarray(Image.open(out)), d.result["image"])
    from visorpericial.hashing import sha256
    hashes = {o["archivo"]: o["sha256"] for o in e["salidas"]}
    assert hashes[str(out)] == sha256(str(out)) and e["entrada_sha256"] == sha256(str(f))
    card = (tmp_path / "placa.png.txt").read_text(encoding="utf-8")
    assert "COPIA DERIVADA" in card and sha256(str(out)) in card and "0 (quitado a mano)" in card
    assert e["detalles"]["fotogramas_unidos"] == det["fotogramas_unidos"] and not list(tmp_path.glob(".vp_*"))
    # otra zona: lo anterior ya no se puede guardar
    d.view.set_points([(p[0] + 3, p[1]) for p in q])
    assert d.result is None and not d.save_btn.isEnabled()
    d.run()
    d.close()   # cerrar mientras busca no deja nada colgado
    assert wait(lambda: getattr(win, "_clarify_dlg", None) is None)
    assert wait(lambda: not win.tasks.tasks, 20)


def test_never_over_the_original_or_a_changed_file(car, tmp_path):
    f, truth = car
    src = source(f)
    r = C.combine(C.gather(src, 10, truth[10], 1, 1))
    with pytest.raises(Exception):
        C.export(r, src, "0:0", None, tmp_path / "a.png")
    assert not list(tmp_path.iterdir())
    (tmp_path / "a.png").write_bytes(b"antes")
    (tmp_path / "b").mkdir()
    with pytest.raises(Exception):
        C.export(r, src, None, None, tmp_path / "a.png", tmp_path / "no_existe" / "s.png")
    assert (tmp_path / "a.png").read_bytes() == b"antes" and not list(tmp_path.glob(".vp_*"))
    C.export(r, src, None, None, tmp_path / "c.tif", tmp_path / "c1.tif")
    assert np.array_equal(np.asarray(Image.open(tmp_path / "c.tif")), r["image"])


def test_nothing_is_loaded_at_start():
    code = ("import sys\n"
            "try:\n    import mpv\n"
            "except OSError:\n"   # GitHub en Linux no tiene libmpv; aquí solo se mira qué se importa
            "    from unittest.mock import MagicMock; sys.modules['mpv'] = MagicMock()\n"
            "import visorpericial.mainwindow\n"
            "print([m for m in ('visorpericial.services.clarify', 'visorpericial.dialogs.clarify_dialog') if m in sys.modules])")
    import os
    from pathlib import Path
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    import sys
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=Path(__file__).parent.parent)
    assert r.stdout.strip() == "[]", r.stderr


def test_rotated_interlaced_and_not_square_pixels(tmp_path):
    """El giro que declara el archivo, el desentrelazado y la forma del píxel: la zona es la que se ve en el visor."""
    base = tmp_path / "b.mp4"
    truth = make(base, noise=8)
    giro = tmp_path / "giro.mp4"
    subprocess.run([FF, "-v", "error", "-y", "-display_rotation", "90", "-i", str(base), "-c", "copy", str(giro)], check=True)
    img = next(C.read_frames(source(giro), 10, 1))
    assert img.shape[:2] == (480, 270)
    quad = [(y, 480 - x) for x, y in truth[10]]   # 90° a la izquierda
    order = [quad[1], quad[2], quad[3], quad[0]]   # la de arriba a la izquierda, primero
    st = C.gather(source(giro), 10, order, 4, 4)
    assert len(st.good) == 9
    want = [[(y, 480 - x) for x, y in t] for t in truth]
    for i in st.good:
        s = st.shots[i]
        assert np.abs(C.apply(s.warp, want[10]) - want[s.ordinal]).max() < 0.8
    src = source(base)
    src.filters = ("bwdif=mode=send_frame",)
    st = C.gather(src, 10, truth[10], 4, 4)
    assert [s.ordinal for s in st.shots] == list(range(6, 15)) and len(st.good) == 9 and max(errors(st, truth, 10)) < 0.8


def test_first_and_last_frames_of_the_video(car):
    f, truth = car
    for ref, want in ((0, range(0, 6)), (20, range(15, 21))):
        st = C.gather(source(f), ref, truth[ref], 5, 5)
        assert [s.ordinal for s in st.shots] == list(want) and st.shots[st.ref].ordinal == ref
        assert len(st.good) == 6 and max(errors(st, truth, ref)) < 0.8


def test_selftest_covers_it():
    """`--selftest` lo comprueba en el programa compilado, con el FFmpeg que lleva dentro."""
    import json

    from visorpericial.app import _check_clarify
    assert json.loads(json.dumps(_check_clarify())) == [True, True]
