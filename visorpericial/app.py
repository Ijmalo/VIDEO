"""Punto de entrada."""
from __future__ import annotations

import locale
import os
import sys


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
    res["exiftool"] = find_exiftool() and tools.exiftool_version()
    res["ok"] = bool(ok)
    text = json.dumps(res, indent=2, ensure_ascii=False)
    if dest:
        with open(dest, "w", encoding="utf-8") as f:
            f.write(text)
    else:
        print(text)
    return 0 if ok else 1


def main():
    if "--selftest" in sys.argv:
        i = sys.argv.index("--selftest")
        sys.exit(selftest(sys.argv[i + 1] if len(sys.argv) > i + 1 else None))
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QPalette, QSurfaceFormat
    from PySide6.QtWidgets import QApplication

    from . import APP_ID, APP_NAME
    from .paths import IS_MAC

    fmt = QSurfaceFormat()
    if IS_MAC:
        fmt.setVersion(3, 2)
        fmt.setProfile(QSurfaceFormat.CoreProfile)
    fmt.setSwapInterval(1)
    QSurfaceFormat.setDefaultFormat(fmt)
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_ID)
    app.setStyle("Fusion")
    pal = QPalette()
    for role, col in ((QPalette.Window, "#23262e"), (QPalette.WindowText, "#e6e6e6"), (QPalette.Base, "#1b1d23"),
                      (QPalette.AlternateBase, "#262a33"), (QPalette.Text, "#e6e6e6"), (QPalette.Button, "#2f333d"),
                      (QPalette.ButtonText, "#e6e6e6"), (QPalette.Highlight, "#1f6feb"),
                      (QPalette.HighlightedText, "#ffffff"), (QPalette.ToolTipBase, "#2f333d"),
                      (QPalette.ToolTipText, "#e6e6e6"), (QPalette.PlaceholderText, "#7a8290")):
        pal.setColor(role, QColor(col))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#6b7280"))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor("#6b7280"))
    app.setPalette(pal)
    # libmpv exige LC_NUMERIC=C
    locale.setlocale(locale.LC_NUMERIC, "C")
    if os.name != "nt":
        os.environ["LC_NUMERIC"] = "C"

    from .mainwindow import MainWindow
    initial = sys.argv[1] if len(sys.argv) > 1 else None
    w = MainWindow(initial)
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
