"""Punto de entrada."""
from __future__ import annotations

import locale
import os
import sys
from pathlib import Path


def selftest(dest: str | None) -> int:
    """Comprobación sin interfaz de que las herramientas incluidas funcionan (usada en la compilación)."""
    import json
    import traceback

    from . import APP_VERSION, tools
    from .paths import find_exiftool, setup_libmpv, tools_dirs
    res: dict = {"version": APP_VERSION, "tools_dirs": [str(d) for d in tools_dirs()]}
    ok = True
    try:
        res["ffmpeg"] = tools.ffmpeg_version()
        res["ffprobe"] = tools.ffprobe()
        ok &= res["ffmpeg"] != "desconocida"
        # filtros de los que dependen funciones de la aplicación (drawtext: datos impresos en el vídeo)
        from . import operations as ops
        res["ffmpeg_filters"] = {f: ops.has_filter(f) for f in ("drawtext", "bwdif", "vidstabdetect", "loudnorm",
                                                                 "colorlevels", "curves", "histeq", "mpdecimate")}
        missing = [f for f, v in res["ffmpeg_filters"].items() if not v]
        if missing:
            res["ffmpeg_filters_missing"] = missing
            ok = False
    except Exception as e:  # noqa: BLE001
        res["ffmpeg_error"] = str(e)
        ok = False
    try:
        res["libmpv_path"] = setup_libmpv()
        locale.setlocale(locale.LC_NUMERIC, "C")
        import mpv
        p = mpv.MPV(vo="null", ao="null")
        res["mpv"] = p.mpv_version
        p.terminate()
    except Exception:  # noqa: BLE001
        res["mpv_error"] = traceback.format_exc()
        ok = False
    try:
        import pillow_heif  # noqa: F401
        res["pillow_heif"] = pillow_heif.__version__
    except Exception as e:  # noqa: BLE001
        res["pillow_heif_error"] = str(e)
        ok = False
    try:
        import rawpy
        res["rawpy"] = f"{rawpy.__version__} (LibRaw {'.'.join(map(str, rawpy.libraw_version))})"
    except Exception as e:  # noqa: BLE001
        res["rawpy_error"] = str(e)
        ok = False
    try:
        import pillow_jxl
        res["jpeg_xl"] = getattr(pillow_jxl, "__name__", "ok")
    except Exception as e:  # noqa: BLE001
        res["jpeg_xl_error"] = str(e)
        ok = False
    try:
        from PIL import features
        res["pillow_formats"] = {k: bool(features.check(k)) for k in ("avif", "jpg_2000", "webp", "libtiff")}
        from PySide6.QtGui import QImageReader
        res["qt_image_formats"] = sorted(bytes(f).decode() for f in QImageReader.supportedImageFormats())
        ok &= "svg" in res["qt_image_formats"]
    except Exception as e:  # noqa: BLE001
        res["image_formats_error"] = str(e)
        ok = False
    try:  # capturas HDR de Windows (JPEG XR) e imagen médica (DICOM): un JPEG XR de 8×8 de ida y vuelta
        import imagecodecs
        import numpy as np
        import pydicom
        tiny = np.full((8, 8, 3), 90, "uint8")
        back = imagecodecs.jpegxr_decode(imagecodecs.jpegxr_encode(tiny, level=1.0))
        res["jpeg_xr"], res["dicom"] = back.shape == tiny.shape, pydicom.__version__
        ok &= res["jpeg_xr"]
    except Exception as e:  # noqa: BLE001
        res["jpeg_xr_error"] = str(e)
        ok = False
    try:  # aclarar matrículas y análisis rápido: con el FFmpeg que va dentro (0.17.0)
        res["aclarar"], res["analisis_rapido"] = _check_clarify()
        ok &= res["aclarar"] and res["analisis_rapido"]
    except Exception as e:  # noqa: BLE001
        res["aclarar_error"] = str(e)
        ok = False
    from .operations import has_filter
    res["hdr"] = has_filter("zscale") and has_filter("tonemap")  # color de los fotogramas de vídeos HDR
    ok &= res["hdr"]
    res["exiftool"] = find_exiftool() and tools.exiftool_version()
    if getattr(sys, "frozen", False):
        # todo ha de ser lo que va dentro: en el equipo que compila están también instalados, y en el Mac se daba por
        # bueno un exiftool que en el paquete no se encontraba (0.16.3)
        own = [d.resolve() for d in tools_dirs()]
        used = {"ffmpeg": tools.ffmpeg(), "ffprobe": tools.ffprobe(), "exiftool": (find_exiftool() or [""])[-1]}
        res["no_incluidos"] = [k for k, p in used.items() if not p or not any(
            Path(p).resolve().is_relative_to(d) for d in own)]
        ok &= bool(res["exiftool"]) and not res["no_incluidos"]
    icons = Path(__file__).resolve().parent / "icons"
    res["icons"] = len(list(icons.glob("*.svg")))
    res["app_icon"] = (icons / "app.png").is_file()
    ok &= res["app_icon"]
    ok &= res["icons"] > 20
    res["ok"] = bool(ok)
    text = json.dumps(res, indent=2, ensure_ascii=False)
    if dest:
        with open(dest, "w", encoding="utf-8") as f:
            f.write(text)
    else:
        print(text)
    return 0 if ok else 1


def _check_clarify() -> tuple[bool, bool]:
    """Une cinco fotogramas de un vídeo de prueba y lo analiza con las sumas aparte."""
    import tempfile

    from . import media, tools
    from .services import clarify
    with tempfile.TemporaryDirectory() as d:
        f = str(Path(d) / "prueba.mkv")
        tools.run([tools.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=10:d=1", "-vf",
                   "noise=alls=12:allf=t", "-c:v", "mpeg4", "-q:v", "3", "-pix_fmt", "yuv420p", f], timeout=60)
        info = media.probe(f)
        frames = media._read_frames(f, info, None, None, [], True)
        idx = media.packet_index(f, info)
        st = clarify.gather(clarify.Source(f, idx.times, index=idx), 5, [(20, 20), (120, 20), (120, 80), (20, 80)], 2, 2)
        res = clarify.combine(st)
    return (len(st.shots) == 5 and len(st.good) >= 2 and bool(res["image"].std() > 5),
            frames.count == 10 and all(frames.checksums))


def install_translations(app) -> bool:
    """Botones y diálogos propios de Qt en español («Cancelar», «Cerrar», «Sí»…) en lugar de en inglés
    (auditoría 0.10.1, U10). Las traducciones vienen con PySide6 y PyInstaller las incluye en el paquete."""
    from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator
    ok = False
    for name in ("qtbase", "qt"):
        tr = QTranslator(app)
        if tr.load(QLocale(QLocale.Spanish, QLocale.Spain), name, "_",
                   QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
            app.installTranslator(tr)
            ok = True
            break
    return ok


def main():
    if "--selftest" in sys.argv:
        i = sys.argv.index("--selftest")
        sys.exit(selftest(sys.argv[i + 1] if len(sys.argv) > i + 1 else None))
    from .services import bench, errlog
    measure = bench.prepare(sys.argv)  # «--medir resultado.json»: ver services/bench.py
    bench.mark("arranca Python")
    errlog.install()
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QSurfaceFormat
    from PySide6.QtWidgets import QApplication

    from . import APP_ID, APP_NAME
    from .paths import IS_MAC
    from .ui.application import VisorApplication

    fmt = QSurfaceFormat()
    if IS_MAC:
        fmt.setVersion(3, 2)
        fmt.setProfile(QSurfaceFormat.CoreProfile)
    fmt.setSwapInterval(1)
    QSurfaceFormat.setDefaultFormat(fmt)
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    app = VisorApplication(sys.argv)
    bench.mark("Qt")
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_ID)
    app.setStyle("Fusion")
    # letra en píxeles, no en puntos: en Windows un punto mide 1,33 px y toda la interfaz salía un tercio más
    # grande que en el Mac (como si la pantalla tuviera poca resolución). Así se ve igual en los dos.
    from .ui import theme as _theme
    f = app.font()
    f.setPixelSize(_theme.FONT_M)
    app.setFont(f)
    install_translations(app)
    from PySide6.QtGui import QIcon
    app_icon = Path(__file__).resolve().parent / "icons" / "app.png"
    if app_icon.is_file():
        app.setWindowIcon(QIcon(str(app_icon)))
    # libmpv exige LC_NUMERIC=C
    locale.setlocale(locale.LC_NUMERIC, "C")
    if os.name != "nt":
        os.environ["LC_NUMERIC"] = "C"

    from .mainwindow import MainWindow
    bench.mark("cargar el programa")
    # todos los archivos indicados, no solo el primero (0.13.4)
    w = MainWindow([a for a in sys.argv[1:] if not a.startswith("-")] or None)
    bench.mark("crear la ventana")
    w.show()
    bench.mark("mostrarla")
    if measure:
        w._bench = bench.Bench(app, w, measure[0], measure[1:])
    app.set_open_handler(w.open_from_system)
    code = app.exec()
    errlog.closed()
    sys.exit(code)


if __name__ == "__main__":
    main()
