"""Localización de herramientas incluidas (FFmpeg, ffprobe, exiftool, libmpv)
y de la configuración portable."""
from __future__ import annotations

import ctypes.util
import os
import shutil
import sys
from pathlib import Path

IS_WIN = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"
FROZEN = getattr(sys, "frozen", False)


def app_dir() -> Path:
    """Carpeta del ejecutable (empaquetado) o raíz del repositorio (desarrollo)."""
    if FROZEN:
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def tools_dirs() -> list[Path]:
    base = app_dir()
    dirs = [
        base / "tools",                       # Windows portable / desarrollo
        base.parent / "Frameworks" / "tools", # macOS .app (Contents/Frameworks/tools)
        base.parent / "Resources" / "tools",
        base / "_internal" / "tools",
        Path(__file__).resolve().parent.parent / "vendor" / "tools",
    ]
    if FROZEN and hasattr(sys, "_MEIPASS"):
        dirs.append(Path(sys._MEIPASS) / "tools")
    return [d for d in dirs if d.is_dir()]


def find_tool(name: str) -> str | None:
    """Busca primero la copia incluida en la app; si no, en el PATH del sistema."""
    exe = name + (".exe" if IS_WIN else "")
    for d in tools_dirs():
        for cand in (d / exe, d / name / exe, d / name / name):
            if cand.is_file():
                return str(cand)
    return shutil.which(name)


def find_exiftool() -> list[str] | None:
    """Devuelve el comando para ejecutar exiftool (puede ser un script Perl en macOS)."""
    for d in tools_dirs():
        if IS_WIN:
            for cand in (d / "exiftool" / "exiftool.exe", d / "exiftool.exe"):
                if cand.is_file():
                    return [str(cand)]
        else:
            for cand in (d / "exiftool" / "exiftool", d / "exiftool"):
                if cand.is_file():
                    perl = shutil.which("perl") or "/usr/bin/perl"
                    return [perl, str(cand)]
    found = shutil.which("exiftool")
    return [found] if found else None


def setup_libmpv() -> str | None:
    """Hace que python-mpv cargue la libmpv incluida con la app. Llamar antes de `import mpv`."""
    names = ["libmpv-2.dll", "mpv-2.dll"] if IS_WIN else (
        ["libmpv.2.dylib", "libmpv.dylib"] if IS_MAC else ["libmpv.so.2", "libmpv.so"])
    for d in tools_dirs():
        for n in names:
            p = d / n
            if p.is_file():
                if IS_WIN:
                    os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")
                    if hasattr(os, "add_dll_directory"):
                        os.add_dll_directory(str(d))
                original = ctypes.util.find_library

                def _find(name, _orig=original, _p=str(p)):
                    if "mpv" in name:
                        return _p
                    return _orig(name)

                ctypes.util.find_library = _find
                return str(p)
    return None


_PORTABLE: bool | None = None
_PORTABLE_LOCK = __import__("threading").Lock()


def config_dir() -> Path:
    """Configuración portable: en Windows empaquetado se guarda junto al ejecutable
    (no hace falta instalar ni tener permisos de administrador)."""
    global _PORTABLE
    if os.environ.get("VISOR_CONFIG"):  # medición del rendimiento: nunca la configuración del usuario
        return Path(os.environ["VISOR_CONFIG"])
    if FROZEN and IS_WIN:
        d = app_dir() / "config"
        # se comprueba UNA vez si se puede escribir junto al ejecutable (antes, en cada llamada, y dos hilos a la
        # vez chocaban en el mismo «.w» y la configuración saltaba a %APPDATA% a mitad de sesión; auditoría
        # 0.11.1, F-07)
        with _PORTABLE_LOCK:
            if _PORTABLE is None:
                try:
                    import tempfile
                    d.mkdir(exist_ok=True)
                    with tempfile.NamedTemporaryFile(dir=d, prefix=".w_", delete=True):
                        pass
                    _PORTABLE = True
                except OSError:
                    _PORTABLE = False
        if _PORTABLE:
            return d
    if IS_WIN:
        base = Path(os.environ.get("APPDATA", Path.home()))
    elif IS_MAC:
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    d = base / "VisorPericial"
    d.mkdir(parents=True, exist_ok=True)
    return d


def default_cases_dir() -> Path:
    docs = Path.home() / "Documents"
    if not docs.is_dir():
        docs = Path.home()
    return docs / "Visor Pericial" / "Casos"
