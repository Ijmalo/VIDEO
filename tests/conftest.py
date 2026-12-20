import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

FF = shutil.which("ffmpeg")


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
