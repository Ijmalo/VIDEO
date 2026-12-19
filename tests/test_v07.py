import subprocess

from visorpericial import media, operations as ops, tools


def _md5s(path, extra=()):
    out = subprocess.run([tools.find_tool("ffmpeg"), "-v", "error", *extra, "-i", str(path), "-map", "0:v:0",
                          "-pix_fmt", "rgb24", "-f", "framemd5", "-"], capture_output=True, text=True, check=True)
    assert not out.stderr.strip(), out.stderr
    return [line.split(",")[-1].strip() for line in out.stdout.splitlines() if line and not line.startswith("#")]


def test_smart_cut(media_dir, tmp_path):
    src = str(media_dir / "cfr.mp4")
    info = media.probe(src)
    idx = media.packet_index(src, info)
    a, b = 13, 57                      # GOP 10: la entrada no es clave, la siguiente clave es 20
    k = next(i for i in range(a, len(idx)) if idx.is_key(i))
    assert not idx.is_key(a) and k == 20
    out = tmp_path / "smart.mkv"
    r = ops.smart_cut(src, out, idx.times[a], k - a, idx.times[k], idx.times[b] + idx.duration_of(b), "h264",
                      "yuv420p", tmp_path)
    got = _md5s(out)
    orig = _md5s(src)
    assert len(got) >= b - a + 1
    # la parte copiada (desde la clave) es idéntica bit a bit al original
    assert got[k - a:b - a + 1] == orig[k:b + 1]
    assert "recodificado" in r.notes
    assert not list(tmp_path.glob(".sc_*"))


def test_chapters_and_csv(media_dir, tmp_path):
    src = str(media_dir / "cfr.mp4")
    out = tmp_path / "cap.mkv"
    ops.add_chapters(src, out, [(0.0, 1.0, "Llegada"), (1.0, 3.0, "Impacto; = #")])
    ch = subprocess.run(
        [tools.find_tool("ffprobe"), "-v", "error", "-show_chapters", "-of", "json", str(out)],
        capture_output=True, text=True).stdout
    assert "Llegada" in ch and "Impacto; = #" in ch
    csvp = tmp_path / "t.csv"
    ops.segments_to_csv([(1.5, 2.25, "a"), (3.0, 4.0, "b,c")], str(csvp))
    assert ops.segments_from_csv(str(csvp)) == [(1.5, 2.25, "a"), (3.0, 4.0, "b,c")]
    semi = tmp_path / "s.csv"
    semi.write_text("inicio;fin;nombre\n1,5;2,5;x\n", encoding="utf-8")
    assert ops.segments_from_csv(str(semi)) == [(1.5, 2.5, "x")]
