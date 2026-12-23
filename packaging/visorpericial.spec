# -*- mode: python ; coding: utf-8 -*-
# Empaquetado con PyInstaller: carpeta portable en Windows y .app en macOS.
# Uso: pyinstaller --noconfirm packaging/visorpericial.spec
import sys
from pathlib import Path

ROOT = Path(SPECPATH).parent
NAME = "VisorPericial"

EXCLUDES = [
    "tkinter", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtQml", "PySide6.QtQuick",
    "PySide6.Qt3DCore", "PySide6.QtMultimedia", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    "PySide6.QtBluetooth", "PySide6.QtNfc", "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtSql",
    "PySide6.QtTest", "PySide6.QtDesigner", "PySide6.QtHelp", "PySide6.QtLocation", "PySide6.QtPositioning",
    "PySide6.QtRemoteObjects", "PySide6.QtScxml", "PySide6.QtSpatialAudio", "PySide6.QtTextToSpeech",
    "PySide6.QtWebChannel", "PySide6.QtWebSockets", "PySide6.QtHttpServer",
]

# Traducción al español de los botones y diálogos propios de Qt (U10). PyInstaller suele incluirla ya; se
# añade explícitamente en la misma ruta relativa al paquete PySide6 para no depender de ello.
import os
import PySide6
from PySide6.QtCore import QLibraryInfo
_pyside = Path(PySide6.__file__).resolve().parent
_tr = Path(QLibraryInfo.path(QLibraryInfo.TranslationsPath)).resolve()
QT_ES = [(str(f), str(Path("PySide6") / _tr.relative_to(_pyside))) for f in _tr.glob("qtbase_es.qm")] \
    if _tr.is_dir() and _pyside in _tr.parents else []

a = Analysis(
    [str(ROOT / "run.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[(str(ROOT / "visorpericial" / "icons"), "visorpericial/icons")] + QT_ES,
    hiddenimports=["mpv", "pillow_heif", "rawpy", "pillow_jxl", "imagecodecs", "imagecodecs._jpegxr",
                   "imagecodecs._shared", "imagecodecs._shared_cython",  # las piden los módulos compilados: no se ven
                   "pydicom", "PySide6.QtOpenGLWidgets", "PySide6.QtOpenGL", "PySide6.QtSvg"],
    excludes=EXCLUDES,
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name=NAME,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    upx=False,
    icon=str(ROOT / "packaging" / "icon" / ("icono.icns" if sys.platform == "darwin" else "icono.ico")),
)
coll = COLLECT(exe, a.binaries, a.datas, upx=False, name=NAME)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="Visor Pericial.app",
        bundle_identifier="es.peritos.visorpericial",
        icon=str(ROOT / "packaging" / "icon" / "icono.icns"),
        info_plist={
            "CFBundleName": "Visor Pericial",
            "CFBundleDisplayName": "Visor Pericial",
            "CFBundleShortVersionString": "0.15.1",
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "11.0",
            "CFBundleDocumentTypes": [{
                "CFBundleTypeName": "Vídeo o imagen",
                "CFBundleTypeRole": "Viewer",
                "LSItemContentTypes": ["public.movie", "public.image", "public.data"],
            }],
        },
    )
