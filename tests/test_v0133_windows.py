"""0.13.3: lo que destapó pasar las pruebas en Windows.

- El análisis exacto ya no pierde fotogramas con FFmpeg moderno (avisos de otro hilo dentro de showinfo).
- En Windows se detecta una salida reescrita aunque conserve tamaño y fecha (ChangeTime de NTFS).
- Sin AVIF en Pillow, la conversión de fotos no lo ofrece y avisa con claridad."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time

import pytest

FF = shutil.which("ffmpeg")
GRAY = "color=black:s=64x48:r=10:d=1,format=gray,geq=lum='N*20'"


@pytest.mark.skipif(not FF, reason="sin ffmpeg")
def test_analysis_keeps_every_frame_with_equal_times(tmp_path):
    from visorpericial import media
    src = tmp_path / "dup.mkv"
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", GRAY, "-vf", r"setpts='(N-eq(N\,2))/10/TB'",
                    "-fps_mode", "passthrough", "-c:v", "ffv1", str(src)], check=True)
    info = media.probe(str(src))
    # antes, con FFmpeg 8/9, faltaba un fotograma en ~3 de cada 20 análisis
    assert [len(media.analyze_frames(str(src), info).to_index()) for _ in range(12)] == [10] * 12


@pytest.mark.skipif(not FF, reason="sin ffmpeg")
def test_analysis_output_never_warns_about_timestamps(tmp_path, monkeypatch):
    from visorpericial import media, tools
    src = tmp_path / "dup.mkv"
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", GRAY, "-vf", r"setpts='(N-eq(N\,2))/10/TB'",
                    "-fps_mode", "passthrough", "-c:v", "ffv1", str(src)], check=True)
    seen = []
    real = tools.popen

    def spy(cmd, **k):
        seen.append(cmd)
        return real(cmd, **k)
    monkeypatch.setattr(tools, "popen", spy)
    media.analyze_frames(str(src), media.probe(str(src)))
    cmd = next(c for c in seen if "-filter_complex" in c)
    r = subprocess.run(cmd, capture_output=True)
    assert b"non monotonically increasing" not in r.stderr


def test_rewritten_output_detected_even_with_same_size_and_date(tmp_path):
    from visorpericial.operations import file_ident
    p = tmp_path / "salida.bin"
    p.write_bytes(b"abcd")
    st = os.stat(p)
    before = file_ident(p)
    time.sleep(0.05)
    with open(p, "r+b") as f:
        f.write(b"x")  # mismo tamaño
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))  # misma fecha
    assert file_ident(p) != before


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="solo Windows")
def test_windows_change_time_is_read():
    from visorpericial.operations import _win_change_time
    assert _win_change_time(__file__) > 0
    assert _win_change_time(r"C:\no\existe\nada.bin") == 0


def test_avif_offered_only_when_it_can_be_saved(tmp_path, monkeypatch):
    from PIL import Image
    from visorpericial import operations as ops
    monkeypatch.setattr(ops, "avif_available", lambda: False)
    assert "AVIF" not in ops.photo_formats() and "WebP" in ops.photo_formats()
    src = tmp_path / "f.png"
    Image.new("RGB", (40, 30), "red").save(src)
    with pytest.raises(RuntimeError, match="AVIF"):
        ops.convert_photo(str(src), tmp_path / "o.avif", options=ops.PhotoOptions())
    monkeypatch.setattr(ops, "avif_available", lambda: True)
    assert "AVIF" in ops.photo_formats()


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="solo Windows")
def test_tests_do_not_touch_the_real_user_folders():
    # cada prueba tiene su propio APPDATA y USERPROFILE (conftest): nada va a la configuración real
    from visorpericial.paths import config_dir
    assert "pytest" in str(config_dir()).lower() or "tmp" in str(config_dir()).lower()
