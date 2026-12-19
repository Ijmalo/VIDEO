import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

FF = shutil.which("ffmpeg")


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
