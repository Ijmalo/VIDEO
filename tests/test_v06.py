import subprocess

import pytest

from visorpericial import media, operations as ops, tools


@pytest.fixture(scope="module")
def av(tmp_path_factory):
    d = tmp_path_factory.mktemp("av")
    p = d / "av.mkv"
    ff = tools.find_tool("ffmpeg")
    # 1 s negro + 1 s imagen fija + 1 s de prueba; audio: 1 s tono, 1 s silencio, 1 s tono. Con subtítulos.
    srt = d / "s.srt"
    srt.write_text("1\n00:00:00,500 --> 00:00:01,500\nHola\n", encoding="utf-8")
    subprocess.run([ff, "-v", "error", "-y",
                    "-f", "lavfi", "-i", "color=c=black:s=320x240:r=25:d=1",
                    "-f", "lavfi", "-i", "color=c=gray:s=320x240:r=25:d=1",
                    "-f", "lavfi", "-i", "testsrc2=s=320x240:r=25:d=1",
                    "-f", "lavfi", "-i", "sine=f=440:d=1", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
                    "-f", "lavfi", "-i", "sine=f=660:d=1", "-i", str(srt),
                    "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v];"
                    "[4:a]atrim=0:1[s];[3:a][s][5:a]concat=n=3:v=0:a=1[a]",
                    "-map", "[v]", "-map", "[a]", "-map", "6:s", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-c:s", "srt", str(p)], check=True)
    return p


def test_detect_events(av):
    dur = 3.0
    sil = ops.detect_events(str(av), "silence", duration=dur)
    blk = ops.detect_events(str(av), "black", duration=dur)
    frz = ops.detect_events(str(av), "freeze", duration=dur)
    assert any(0.9 < a < 1.2 and 1.8 < b < 2.2 for a, b in sil), sil
    assert blk and blk[0][0] < 0.1 and 0.9 < blk[0][1] < 1.1, blk
    assert any(a < 1.2 and b >= 1.9 for a, b in frz), frz


def test_tracks_and_audio(av, tmp_path):
    r = ops.extract_all_streams(str(av), tmp_path, "av")
    kinds = sorted(p.split("_")[-2] for p in r.outputs)
    assert kinds == ["audio", "subtitle", "video"], r.outputs
    info = media.probe(str(av))
    v_idx = [s["index"] for s in info["streams"] if s["codec_type"] == "video"]
    out = tmp_path / "solo_video.mkv"
    ops.remux(str(av), out, streams=v_idx, fix_timestamps=True)
    assert [s["codec_type"] for s in media.probe(str(out))["streams"]] == ["video"]
    wav = tmp_path / "x.wav"
    subprocess.run([tools.find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=1000:d=3", str(wav)],
                   check=True)
    rep = tmp_path / "rep.mkv"
    ops.replace_audio(str(av), str(wav), rep, "replace", offset=0.5)
    st = media.probe(str(rep))["streams"]
    # 0.15.2: los subtítulos del original se conservan (antes se perdían sin avisar); el audio es solo el nuevo
    assert sorted(s["codec_type"] for s in st) == ["audio", "subtitle", "video"]
    add = tmp_path / "add.mkv"
    ops.replace_audio(str(av), str(wav), add, "add")
    assert sum(s["codec_type"] == "audio" for s in media.probe(str(add))["streams"]) == 2
    norm = tmp_path / "norm.mkv"
    r = ops.normalize_audio(str(av), norm)
    assert norm.exists() and "LUFS" in r.notes
    off = tmp_path / "off.mkv"
    ops.apply_av_offset(str(av), off, 0.3)
    a = [s for s in media.probe(str(off))["streams"] if s["codec_type"] == "audio"][0]
    assert float(a.get("start_time", 0)) > 0.2
    peaks, step = ops.audio_envelope(str(av), bins=300)
    assert len(peaks) == 300 and max(peaks) == 1.0
    # el tramo de silencio (segundo 1 a 2) queda casi a cero
    mid = peaks[int(1.3 / step):int(1.7 / step)]
    assert max(mid) < 0.05


def test_photo_webp_jxl(tmp_path):
    from PIL import Image
    src = tmp_path / "f.jpg"
    ex = Image.Exif()
    ex[0x010F] = "MarcaPrueba"
    Image.new("RGB", (64, 48), (10, 120, 200)).save(src, exif=ex.tobytes())
    for ext, q in ((".webp", 90), (".webp", 100), (".jxl", 90), (".jxl", 100)):
        out = tmp_path / f"o{q}{ext}"
        ops.convert_photo(str(src), out, quality=q)
        im = ops.open_image(str(out))
        assert im.size == (64, 48) and im.getexif().get(0x010F) == "MarcaPrueba"
    assert media.is_image(str(tmp_path / "o90.jxl"))
