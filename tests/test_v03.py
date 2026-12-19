
from visorpericial import media, operations as ops
from conftest import ff


def _frames(path):
    return len(media.packet_index(str(path), media.probe(str(path))))


def test_segments_and_join(media_dir, tmp_path):
    p = str(media_dir / "cfr.mp4")
    idx = media.packet_index(p, media.probe(p))
    segs = [(idx.times[0], idx.times[9] + 0.04, 0, 9), (idx.times[30], idx.times[39] + 0.04, 30, 39)]
    r = ops.cut_segments(p, segs, tmp_path, "v", ".mp4", join=False)
    assert len(r.outputs) == 2
    r2 = ops.cut_segments(p, segs, tmp_path, "v", ".mp4", join=True)
    assert len(r2.outputs) == 1
    assert _frames(r2.outputs[0]) >= 20
    assert ops.check_concat_compatible(r.outputs) is None


def test_concat_incompatible_and_reencode(media_dir, tmp_path):
    a = str(media_dir / "cfr.mp4")
    b = tmp_path / "small.mp4"
    ff("-f", "lavfi", "-i", "testsrc=size=160x120:rate=25:duration=1", "-c:v", "libx264", str(b))
    assert ops.check_concat_compatible([a, str(b)]) is not None
    out = tmp_path / "joined.mp4"
    ops.concat_reencode([a, str(b)], out)
    info = media.probe(str(out))
    v = media.main_video_stream(info)
    assert v["width"] == 320 and v["height"] == 240
    assert _frames(out) == 75 + 25


def test_audio_rotation_scenes(tmp_path):
    src = tmp_path / "av.mp4"
    ff("-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=2", "-f", "lavfi", "-i",
       "smptebars=size=320x240:rate=25:duration=2", "-f", "lavfi", "-i", "sine=f=440:d=4",
       "-filter_complex", "[0:v][1:v]concat=n=2:v=1[v]", "-map", "[v]", "-map", "2:a", "-c:v", "libx264",
       "-c:a", "aac", "-shortest", str(src))
    r = ops.extract_audio(str(src), tmp_path, "av", "copy")
    assert r.outputs[0].endswith(".m4a")
    r = ops.extract_audio(str(src), tmp_path, "av", "wav")
    assert media.probe(r.outputs[0])["streams"][0]["codec_name"].startswith("pcm")
    out = tmp_path / "rot.mp4"
    ops.rotate_lossless(str(src), out, -90)
    sd = media.main_video_stream(media.probe(str(out))).get("side_data_list", [])
    assert any(abs(d.get("rotation", 0)) == 90 for d in sd)
    scenes = ops.detect_scenes(str(src), 0.3)
    assert any(abs(t - 2.0) < 0.1 for t in scenes)


def test_subtitles(tmp_path):
    srt = tmp_path / "s.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nHola\n", encoding="utf-8")
    mkv = tmp_path / "subs.mkv"
    ff("-f", "lavfi", "-i", "testsrc2=size=160x120:rate=25:duration=1", "-i", str(srt), "-c:v", "libx264",
       "-c:s", "srt", str(mkv))
    r = ops.extract_subtitles(str(mkv), tmp_path, "subs")
    assert "Hola" in open(r.outputs[0], encoding="utf-8").read()


def test_annotate(media_dir, tmp_path):
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _app = QApplication.instance() or QApplication([])
    assert _app is not None
    p = str(media_dir / "cfr.mp4")
    png = tmp_path / "f.png"
    ops.export_frame(p, png, 0.0, 0.04)
    out = ops.annotate_image(str(png), tmp_path / "f_anotado.png", ["Fotograma 0", "00:00:00.000"])
    a, b = QImage(str(png)), QImage(str(out))
    assert b.width() == a.width() and b.height() > a.height()
