"""Versión 0.16.0: mejorar la escucha (services/listen.py)."""
import subprocess

import numpy as np
import pytest
from test_v0134_fallos import qtbot_app, wait, win  # noqa: F401

from visorpericial import media, tools
from visorpericial.hashing import sha256
from visorpericial.services import listen

FF = tools.find_tool("ffmpeg")
SR = 48000


def _write(path, x, rate=SR, video=False, extra=()):
    x = np.atleast_2d(np.asarray(x, np.float32).T).T
    v = ["-f", "lavfi", "-i", f"testsrc=s=160x120:r=25:d={len(x) / rate}"] if video else []
    subprocess.run([FF, "-v", "error", "-y", *v, "-f", "f32le", "-ar", str(rate), "-ac", str(x.shape[1]), "-i", "-", *extra,
                    str(path)], input=x.tobytes(), check=True)
    return str(path)


def _read(path):
    r = subprocess.run([FF, "-v", "error", "-i", str(path), "-map", "0:a:0", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-"],
                       capture_output=True, check=True)
    return np.frombuffer(r.stdout, np.float32)


def _db(x):
    return 20 * np.log10(np.sqrt(np.mean(np.square(x))) + 1e-9)


@pytest.fixture(scope="module")
def signal():
    """«Voz»: tonos con pausas. Ruido de viento constante, más fuerte en los graves."""
    rng = np.random.default_rng(3)
    n = SR * 12
    t = np.arange(n) / SR
    talk = ((t % 2) < 1).astype(float) * (t > 1)
    voice = .08 * talk * (np.sin(2 * np.pi * 500 * t) + .6 * np.sin(2 * np.pi * 1500 * t))
    f = np.fft.rfft(rng.standard_normal(n))
    f /= np.sqrt(1 + (np.fft.rfftfreq(n, 1 / SR) / 400) ** 2)
    wind = np.fft.irfft(f, n)
    return voice, wind / wind.std() * .02, talk > 0


def test_nothing_set_means_no_filters():
    assert listen.chain({}) == "" and not listen.changes({"on": True})
    assert listen.chain({"denoise": 20}) == "aresample=48000"  # sin medir el ruido no se adivina
    with pytest.raises(RuntimeError):
        listen.export("x.mp4", "y.wav", {})


def test_noise_is_reduced_and_voice_kept(tmp_path, signal):
    voice, noise, talk = signal
    src = _write(tmp_path / "a.wav", voice + noise)
    prof = listen.noise_profile(src, duration=12)
    assert len(prof) == 15 and prof[1] > prof[8] + 8  # más ruido en graves
    r = listen.export(src, tmp_path / "b.wav", {"denoise": 20, "profile": prof})
    y, x = _read(r.outputs[0]), voice + noise
    assert abs(len(y) - len(x)) <= 2
    quiet = ~talk
    quiet[:SR // 2] = False
    assert _db(y[quiet]) < _db(x[quiet]) - 10
    assert abs(_db(y[talk]) - _db(voice[talk])) < 1.5
    # sin perder la sincronía: el retraso del filtro está compensado
    m = 1 << 20
    c = np.fft.irfft(np.fft.rfft(y, m) * np.conj(np.fft.rfft(voice, m)), m)
    lag = int(np.argmax(c))
    assert min(lag, m - lag) <= 48
    # el tramo marcado a mano da lo mismo que la búsqueda automática
    by_hand = listen.noise_profile(src, span=(0.0, 0.9), duration=12)
    assert np.abs(np.array(prof) - by_hand)[1:].max() < 3
    with pytest.raises(RuntimeError, match="muy corto"):
        listen.noise_profile(src, span=(0, .1))


def test_hum_band_channel_and_gain(tmp_path):
    t = np.arange(SR * 3) / SR
    hum, tone = .1 * np.sin(2 * np.pi * 50 * t) + .05 * np.sin(2 * np.pi * 150 * t), .05 * np.sin(2 * np.pi * 1000 * t)

    def out(x, **s):
        return _read(listen.export(_write(tmp_path / "s.wav", x), tmp_path / "d.wav", s).outputs[0])[SR:SR * 2]
    assert _db(out(hum, hum=50)) < _db(hum) - 25 and abs(_db(out(tone, hum=50)) - _db(tone)) < .5
    assert _db(out(hum, low=300, high=3400)) < _db(hum) - 15 and abs(_db(out(tone, low=300, high=3400)) - _db(tone)) < 1.5
    assert abs(_db(out(tone, gain=12)) - _db(tone) - 12) < .5
    assert np.abs(out(tone * 10, gain=30)).max() <= .96  # nunca satura
    assert abs(_db(out(tone, eq=[0, 0, 6, 0, 0])) - _db(tone) - 6) < 1.5
    two = np.stack([hum, tone], axis=1)
    assert abs(_db(out(two, channel="R")) - _db(tone)) < .3 and abs(_db(out(two, channel="L")) - _db(hum[SR:2 * SR])) < .3
    same = np.stack([hum + tone, hum], axis=1)
    assert abs(_db(out(same, channel="dif")) - (_db(tone) - 6)) < .3


def test_low_rate_recorder_audio(tmp_path):
    """Los grabadores guardan a 8 kHz: ningún filtro puede pasarse de lo que hay."""
    x = np.random.default_rng(1).standard_normal(8000 * 4) * .02
    src = _write(tmp_path / "g.wav", x, 8000)
    prof = listen.noise_profile(src, duration=4)
    r = listen.export(src, tmp_path / "h.m4a", {"denoise": 20, "profile": prof, "high": 4000, "eq": [0, 0, 0, 3, 6], "level": 2})
    assert _db(_read(r.outputs[0])) > -90


def test_video_copy_keeps_the_picture(tmp_path, signal):
    src = _write(tmp_path / "v.mp4", signal[0][:SR * 4], video=True, extra=("-c:v", "libx264", "-c:a", "aac"))
    r = listen.export(src, tmp_path / "w.mp4", {"gain": 6})

    def md5(f):
        return subprocess.run([FF, "-v", "error", "-i", f, "-map", "0:v", "-c", "copy", "-f", "md5", "-"], capture_output=True).stdout
    assert md5(src) == md5(r.outputs[0]) and "original" in r.notes
    a, b = (media.fnum(next(s for s in media.probe(f)["streams"] if s["codec_type"] == "audio")["duration"]) for f in (src, r.outputs[0]))
    assert abs(a - b) < .05


def _mpv():
    try:
        import mpv
    except OSError:
        pytest.skip("sin libmpv")
    return mpv


def test_what_is_heard_is_what_is_saved(tmp_path, signal):
    """mpv, que es quien suena, da lo mismo que la copia que se guarda, y con la misma sincronía."""
    mpv = _mpv()
    src = _write(tmp_path / "a.wav", signal[0] + signal[1])
    s = {"denoise": 20, "profile": listen.noise_profile(src, duration=12), "low": 200, "high": 4000, "gain": 6}
    saved = _read(listen.export(src, tmp_path / "b.wav", s).outputs[0])
    heard = tmp_path / "oido.wav"
    p = mpv.MPV(vo="null", ao="pcm", ao_pcm_file=str(heard), af=f"lavfi=[{listen.chain(s, live=True)}]", untimed="yes")
    try:
        p.play(src)
        p.wait_for_playback(timeout=30)
    finally:
        p.terminate()
    y = _read(heard)
    m = 1 << 20
    c = np.fft.irfft(np.fft.rfft(y, m) * np.conj(np.fft.rfft(saved, m)), m)
    lag = int(np.argmax(c))
    lag = lag - m if lag > m // 2 else lag
    assert abs(lag) <= SR // 20
    n = SR * 9
    a, b = y[SR + max(0, lag):][:n], saved[SR - min(0, lag):][:n]
    assert np.corrcoef(a, b)[0, 1] > .99


def test_window(win, tmp_path, signal, monkeypatch):  # noqa: F811
    from PySide6.QtWidgets import QFileDialog
    f = _write(tmp_path / "v.mp4", signal[0] + signal[1], video=True, extra=("-c:v", "libx264", "-c:a", "aac"))
    other = _write(tmp_path / "otro.mp4", signal[0][:SR * 3], video=True, extra=("-c:v", "libx264", "-c:a", "aac"))
    win.open_file(f, new_tab=False)
    assert wait(lambda: len(win.state.index) == 300 and win.can_listen())
    win.show_listen()
    d = win._listen_dlg
    assert not win.p.af and not d.save.isEnabled() and not d.channel.isEnabled()
    d.preset_buttons[0].click()
    assert wait(lambda: win.listen_settings().get("profile"), 20)
    assert "afftdn" in str(win.p.af) and d.denoise.value() == 20 and "callados" in d.noise_info.text()
    assert win.adj_chip.text() == "Audio mejorado"
    d.on.setChecked(False)
    assert wait(lambda: not win.p.af) and win.adj_chip.text() == "Sin ajustes" and d.denoise.value() == 20
    d.gain.setValue(9)  # mover un mando vuelve a oírlo
    assert wait(lambda: "volume=9dB" in str(win.p.af)) and d.on.isChecked()
    win.in_f, win.out_f = 0, 20
    d.from_range.click()
    assert wait(lambda: "00:00:00" in d.noise_info.text())
    # la copia
    out = tmp_path / "mejor.wav"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), "Sonido sin pérdida, WAV (*.wav)"))
    before = sha256(f)
    d.save.click()
    assert wait(lambda: win.case.entries()[-1]["accion"] == "Copia con el audio mejorado", 20)
    e = win.case.entries()[-1]
    assert e["salidas"][0]["sha256"] == sha256(str(out)) and "afftdn" in e["detalles"]["filtros_de_audio"] and sha256(f) == before
    # cada vídeo tiene los suyos
    win.open_file(other, new_tab=True)
    assert wait(lambda: win.state.path == other and win.can_listen())
    assert not win.listening() and not win.p.af and wait(lambda: d.denoise.value() == 0)
    win.doc_tabs.setCurrentIndex(0)
    assert wait(lambda: win.state.path == f and "volume=9dB" in str(win.p.af)) and wait(lambda: d.gain.value() == 9)
    d.reset.click()
    assert not win.p.af and not win.listen_settings()
    d.close()


def test_closing_the_window_leaves_nothing_pending(win, tmp_path, signal):  # noqa: F811
    """Un salto que esperaba respuesta llegaba a mpv ya cerrado, y el programa se cerraba de golpe."""
    from PySide6.QtCore import QTimer
    f = _write(tmp_path / "v.mp4", signal[0][:SR * 3], video=True, extra=("-c:v", "libx264", "-c:a", "aac"))
    win.open_file(f, new_tab=False)
    assert wait(lambda: len(win.state.index) == 75)
    win.seek_abs(1.0, urgent=True)
    win.seek_abs(2.0)
    assert win._seek_pending and win._seek_guard.isActive()
    win.close()
    assert not [t for t in win.findChildren(QTimer) if t.isActive()]
    win._seek_timeout()  # aunque quedara algo en cola, ya no le llega a mpv
    assert win.p.command_async("seek", 0, "absolute") is None
