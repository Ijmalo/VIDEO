import subprocess

from visorpericial import media, operations as ops, tools

PRESET = next(iter(ops.ENCODE_PRESETS))


def _frames(path):
    out = subprocess.run([tools.find_tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-count_frames",
                          "-show_entries", "stream=width,height,nb_read_frames,r_frame_rate", "-of", "csv=p=0",
                          str(path)], capture_output=True, text=True).stdout.strip().split(",")
    return int(out[0]), int(out[1]), out[2], int(out[3])


def test_processing_chain(media_dir, tmp_path):
    import pytest
    if not ops.has_filter("drawtext"):  # FFmpeg del sistema sin texto (p. ej. «brew install ffmpeg» 8)
        pytest.skip("este FFmpeg no tiene el filtro drawtext")
    src = str(media_dir / "cfr.mp4")
    pr = ops.Processing(deinterlace=True, crop=(160, 120, 10, 10), denoise="Suave (rápido)", stabilize="Normal",
                        view_filters=[ops.levels_filter(5, 95)], overlay=["tiempo", "fotograma", "archivo", "texto"],
                        overlay_text="Caso 1/2026 · 100%", file_name="cfr.mp4", start_offset=1.0, start_frame=25)
    out = tmp_path / "p.mp4"
    r = ops.encode(src, out, PRESET, 1.0, 2.0, processing=pr, tmp_dir=tmp_path)
    w, h, rate, n = _frames(out)
    assert (w, h) == (160, 120) and 24 <= n <= 26
    assert not list(tmp_path.glob("rotulo_*")) and not list(tmp_path.glob(".estabilizar_*"))
    assert "drawtext" in (r.command if isinstance(r.command, str) else " ".join(r.command))


def test_speed_and_fps(media_dir, tmp_path):
    src = str(media_dir / "cfr.mp4")
    out = tmp_path / "slow.mp4"
    ops.encode(src, out, PRESET, 0.0, 1.0, processing=ops.Processing(speed=0.5), tmp_dir=tmp_path)
    info = media.probe(str(out))
    assert abs(float(info["format"]["duration"]) - 2.0) < 0.2
    out2 = tmp_path / "fps.mp4"
    ops.encode(src, out2, PRESET, 0.0, 1.0, processing=ops.Processing(fps=50, fps_mode="fps"), tmp_dir=tmp_path)
    assert _frames(out2)[2] == "50/1"
    out3 = tmp_path / "rev.mp4"
    ops.encode(src, out3, PRESET, 0.0, 0.5, processing=ops.Processing(reverse=True), tmp_dir=tmp_path)
    assert out3.stat().st_size > 0


def test_gif_and_sequence(media_dir, tmp_path):
    src = str(media_dir / "cfr.mp4")
    gif = tmp_path / "a.gif"
    ops.make_gif(src, gif, 0.0, 1.0, fps=10, width=160)
    assert _frames(gif)[0] == 160
    (tmp_path / "seq").mkdir()
    r = ops.export_sequence(src, tmp_path / "seq", "f", ".png", 0.0, 0.4, 0, 0.04)
    files = sorted(r.outputs)
    out = tmp_path / "seq.mp4"
    ops.images_to_video(files, out, 5, PRESET)
    assert _frames(out)[3] == len(files)
