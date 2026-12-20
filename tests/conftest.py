import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

FF = shutil.which("ffmpeg")

if sys.platform.startswith("win"):
    # Con QT_QPA_PLATFORM=offscreen, Qt en Windows no encuentra las letras del sistema y usa una de reserva
    # mucho más ancha («Relleno (punta):» medía 192 px en vez de 83): las pruebas de «cabe en el panel»
    # fallaban aunque en la aplicación real cabe. Con la carpeta de letras de Windows mide como de verdad
    # (0.13.3).
    import os as _os
    _os.environ.setdefault("QT_QPA_FONTDIR", _os.path.join(_os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))


@pytest.hookimpl(trylast=True)
def pytest_configure(config):
    """Windows (0.13.2): sin «faulthandler» durante las pruebas.

    libmpv para Windows lleva LuaJIT, que usa excepciones de Windows (código 0xE24C4A0x) para su
    funcionamiento normal, sobre todo al crear y cerrar reproductores. faulthandler (que pytest activa
    siempre) las toma por fallos y vuelca la pila de TODOS los hilos desde dentro de la excepción mientras
    esos hilos siguen corriendo: esa lectura insegura acababa en un «access violation» que cerraba Python de
    golpe (3 de cada 5 veces en Windows x64 y ARM64). La aplicación no usa faulthandler, así que no le
    afecta; solo a las pruebas."""
    if sys.platform.startswith("win"):
        import faulthandler
        faulthandler.disable()


@pytest.fixture(autouse=True)
def _config_aislada(tmp_path, monkeypatch):
    """Cada prueba con su propia configuración y su propia carpeta personal (0.13.3).

    En Windows `config_dir()` está en %APPDATA%\\VisorPericial y la carpeta de casos por defecto en
    %USERPROFILE%\\Documents (en Linux y macOS ambas cuelgan de HOME, que las pruebas ya cambian). Sin esto, en
    Windows todas las pruebas compartían settings.ini, la caché de índices, los casos y los marcadores, y
    además los del usuario real del equipo: lo que guardaba una prueba cambiaba el resultado de las siguientes.
    La carpeta va AL LADO de tmp_path, no dentro, porque muchas pruebas comprueban qué hay en tmp_path."""
    if sys.platform.startswith("win"):
        d = tmp_path.parent / f"{tmp_path.name}_entorno"
        (d / "AppData" / "Roaming").mkdir(parents=True, exist_ok=True)
        (d / "AppData" / "Local").mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv("APPDATA", str(d / "AppData" / "Roaming"))
        monkeypatch.setenv("LOCALAPPDATA", str(d / "AppData" / "Local"))
        monkeypatch.setenv("USERPROFILE", str(d))


@pytest.fixture()
def requiere_enlaces_simbolicos(tmp_path):
    """Windows solo deja crear enlaces simbólicos con el Modo de desarrollador activado (o como administrador):
    si este equipo no puede, la prueba se salta en lugar de fallar (0.13.3)."""
    probe = tmp_path.parent / f"{tmp_path.name}_enlace"
    try:
        probe.symlink_to(tmp_path, target_is_directory=True)
    except OSError as e:
        pytest.skip(f"este equipo no permite enlaces simbólicos ({e})")
    probe.unlink()


def ff(*args):
    subprocess.run([FF, "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@pytest.fixture(scope="session")
def media_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp("media")
    # CFR 25 fps, GOP 10, 3 s
    ff("-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=3", "-c:v", "libx264", "-g", "10",
       "-bf", "2", "-pix_fmt", "yuv420p", str(d / "cfr.mp4"))
    # con 1 s congelado al final (duplicados)
    ff("-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=2", "-vf",
       "tpad=stop_mode=clone:stop_duration=1", "-c:v", "libx264", "-g", "25", "-qp", "0", str(d / "frozen.mp4"))
    # VFR: tiempos irregulares
    ff("-f", "lavfi", "-i", "testsrc2=size=320x240:rate=30:duration=3", "-vf",
       "setpts='if(lt(N,45),N/30/TB,(45/30+(N-45)/15)/TB)'", "-fps_mode", "vfr", "-c:v", "libx264",
       str(d / "vfr.mkv"))
    return d
