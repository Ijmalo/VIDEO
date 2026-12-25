"""Mejora de la escucha (0.16.0): reducción de ruido, zumbido, banda de la voz, ecualizador y nivel.

La misma cadena de filtros de FFmpeg sirve para oír (mpv) y para la copia que se guarda: lo que se exporta es lo que se
oye. El reductor (afftdn) funciona bien solo si conoce el ruido de esa grabación: `noise_profile` lo mide en un tramo sin
voz o, si no se indica, en los momentos más callados. Con los valores de fábrica casi no hace nada en una grabación real."""
from __future__ import annotations

import subprocess
from pathlib import Path

from .. import media, tools

RATE = 48000
OFF = {"on": False, "denoise": 0, "profile": None, "profile_from": "", "hum": 0, "low": 0, "high": 0, "eq": [0, 0, 0, 0, 0],
       "level": 0, "gain": 0, "channel": ""}
EQ_BANDS = ((125, "Graves"), (400, "Medios bajos"), (1200, "Medios"), (3000, "Claridad"), (7000, "Agudos"))
CHANNELS = (("", "Todos"), ("L", "Solo el izquierdo"), ("R", "Solo el derecho"),
            ("dif", "Diferencia (quita lo que suena igual en los dos)"))
VOICE_BANDS = (((0, 0), "Todas las frecuencias"), ((200, 4000), "Solo la voz (200 a 4000 Hz)"),
               ((300, 3400), "Más estrecha, como un teléfono (300 a 3400 Hz)"))
LEVELS = ((0, "No"), (1, "Un poco"), (2, "Mucho: acerca lo lejano, sube también el ruido"))
HUMS = ((0, "No"), (50, "50 Hz (Europa)"), (60, "60 Hz (América)"))
_PAN = {"L": "pan=mono|c0=c0", "R": "pan=mono|c0=c1", "dif": "pan=mono|c0=0.5*c0-0.5*c1"}
_DELAY = 0.025              # lo que retrasa afftdn a 48 kHz: se compensa para no perder la sincronía
SPAN = 120.0                # segundos que se escuchan para medir el ruido si no se marca un tramo


def _band_centres() -> list[int]:
    """Centros de las 15 bandas de afftdn (libavfilter/af_afftdn.c)."""
    out = [80]
    while len(out) < 15:
        c = round(1.5 * out[-1] + 5)
        out.append(10 * (c // 10) if c < 1000 else 50 * ((c + 20) // 50) if c < 5000 else
                   100 * ((c + 45) // 100) if c < 15000 else 1000 * ((c + 495) // 1000))
    return out


BANDS = _band_centres()


def normal(s: dict | None) -> dict:
    """Los ajustes completos, vengan de donde vengan (una sesión guardada puede traer menos)."""
    out = dict(OFF, eq=list(OFF["eq"]))
    out.update({k: v for k, v in (s or {}).items() if k in OFF and v is not None})
    out["eq"] = [int(x) for x in list(out["eq"])[:5]] + [0] * (5 - len(out["eq"]))
    return out


def changes(s: dict | None) -> bool:
    """¿Hay algún ajuste puesto? (aunque ahora se esté oyendo sin ellos)"""
    s = normal(s)
    return bool(s["denoise"] or s["hum"] or s["low"] or s["high"] or any(s["eq"]) or s["level"] or s["gain"] or s["channel"])


def chain(s: dict, live: bool = False) -> str:
    """Los filtros de FFmpeg, en su orden. Vacío si no hay nada que hacer. `live`: para mpv."""
    s = normal(s)
    if not changes(s):
        return ""
    f = [f"aresample={RATE}"]
    if s["channel"] in _PAN:
        f.append(_PAN[s["channel"]])
    if s["denoise"] and s["profile"]:
        levels = s["profile"]
        mid = sorted(levels[3:11])
        base = (mid[3] + mid[4]) / 2
        nf = min(-20.0, max(-80.0, base))
        noise = "|".join(f"{min(24.0, max(-24.0, v - nf)):.1f}" for v in levels)
        filt = f"afftdn=nr={int(s['denoise'])}:nf={nf:.1f}:nt=custom:bn={noise}"
        if live:
            f += [filt, f"asetpts=PTS-{_DELAY}/TB"]
        else:
            f += [f"apad=pad_dur={_DELAY}", filt, f"atrim=start_sample={round(_DELAY * RATE)}", f"asetpts=PTS-{_DELAY}/TB"]
    if s["hum"]:
        f += [f"bandreject=f={s['hum'] * k}:t=q:w={8 * k}" for k in range(1, 9)]
    if s["low"]:
        f += [f"highpass=f={int(s['low'])}"] * 2
    if s["high"]:
        f += [f"lowpass=f={int(s['high'])}"] * 2
    f += [f"equalizer=f={hz}:t=o:w=1.5:g={g}" for (hz, _n), g in zip(EQ_BANDS, s["eq"]) if g]
    if s["level"]:
        f.append(f"dynaudnorm=f=250:g=7:p=0.9:m={8 if s['level'] == 1 else 30}")
    if s["gain"]:
        f.append(f"volume={int(s['gain'])}dB")
    if s["gain"] or any(g > 0 for g in s["eq"]):
        f.append("alimiter=limit=0.95:level=disabled:latency=1")
    return ",".join(f)


def describe(s: dict) -> str:
    """En una línea, para el registro y para el aviso."""
    s = normal(s)
    bits = []
    if s["denoise"]:
        bits.append(f"ruido −{s['denoise']} dB" + (f" (medido {s['profile_from']})" if s["profile_from"] else ""))
    if s["hum"]:
        bits.append(f"sin zumbido de {s['hum']} Hz")
    if s["low"] or s["high"]:
        bits.append(f"banda de {s['low']} a {s['high']} Hz")
    bits += [f"{name.lower()} {g:+d} dB" for (_hz, name), g in zip(EQ_BANDS, s["eq"]) if g]
    if s["level"]:
        bits.append("volumen igualado" + (" (mucho)" if s["level"] == 2 else ""))
    if s["gain"]:
        bits.append(f"volumen +{s['gain']} dB")
    if s["channel"]:
        bits.append("canal: " + dict(CHANNELS)[s["channel"]].split(" (")[0].lower())
    return ", ".join(bits) or "sin cambios"


def noise_profile(path: str, stream: int | None = None, channel: str = "", span: tuple[float, float] | None = None,
                  at: float = 0.0, duration: float | None = None, progress=None, cancelled=None) -> list[float]:
    """Nivel del ruido en cada banda de afftdn, en dB. `span`: tramo sin voz marcado por la persona, que vale entero. Sin él
    se oyen dos minutos alrededor de `at` y se toma la octava parte más callada."""
    import numpy as np
    if span:
        start, length = span[0], span[1] - span[0]
        if length < 0.25:
            raise RuntimeError("El tramo es muy corto para medir el ruido: marque al menos un cuarto de segundo sin voces.")
    else:
        start = max(0.0, min(at - SPAN / 4, (duration or 0) - SPAN))
        length = SPAN
    af = f"aresample={RATE}" + (f",{_PAN[channel]}" if channel in _PAN else "")
    info = media.probe_cached(path)
    tracks = [x for x in info.get("streams", []) if x.get("codec_type") == "audio"]
    if not tracks:
        raise RuntimeError("Este archivo no tiene audio.")
    track = next((x for x in tracks if x.get("index") == stream), tracks[0])
    ch = 1 if channel else max(1, min(2, int(track.get("channels") or 1)))
    cmd = [tools.find_tool("ffmpeg"), "-v", "error", "-nostdin", "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", path,
           "-map", f"0:{track['index']}", "-af", af, "-ac", str(ch), "-f", "f32le", "-"]
    raw = tools.popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).communicate()[0]
    if cancelled and cancelled():
        raise RuntimeError("Operación cancelada")
    x = np.frombuffer(raw[:len(raw) // (4 * ch) * 4 * ch], np.float32).reshape(-1, ch)
    n = 4096
    if len(x) < 2 * n:
        raise RuntimeError("No hay audio suficiente en ese punto para medir el ruido.")
    w = np.hanning(n).astype(np.float32)
    freq = np.fft.rfftfreq(n, 1 / RATE)
    rows = []
    for i in range(0, len(x) - n + 1, n // 2):
        spec = np.fft.rfft(x[i:i + n] * w[:, None], axis=0)
        rows.append((np.abs(spec) ** 2).mean(axis=1) / (w ** 2).sum())
    power = np.stack(rows)
    if not span:
        voice = (freq > 200) & (freq < 4000)
        loud = np.log(power[:, voice].sum(axis=1) + 1e-14)
        loud = np.convolve(np.pad(loud, 3, mode="edge"), np.ones(7) / 7, "valid")  # un cuarto de segundo: no el hueco entre sílabas
        power = power[np.argsort(loud)[:max(4, len(loud) // 8)]]
    mean = power.mean(axis=0)
    top = media.fnum(track.get("sample_rate"), RATE) / 2 * 0.9
    out: list[float] = []
    for c in BANDS:
        sel = (freq >= c / 1.2247) & (freq < c * 1.2247)
        if out and c > top:
            out.append(out[-1])  # por encima de lo que grabó el equipo no hay nada que medir
        else:
            out.append(round(float(10 * np.log10(mean[sel].mean() + 1e-12)), 1))
    return out


AUDIO_CODECS = {".wav": ["-c:a", "pcm_s16le"], ".flac": ["-c:a", "flac"], ".m4a": ["-c:a", "aac", "-b:a", "192k"],
                ".mp3": ["-c:a", "libmp3lame", "-q:a", "2"]}


def export(src: str, out: Path, settings: dict, stream: int | None = None, progress=None, cancelled=None,
           duration: float | None = None):
    """Copia con el audio mejorado. Con extensión de audio, solo el sonido; con extensión de vídeo, el vídeo sin
    recodificar y una sola pista de audio."""
    from .. import operations as ops
    af = chain(settings)
    if not af:
        raise RuntimeError("No hay ningún ajuste de audio puesto: la copia sonaría igual.")
    tracks = [x for x in media.probe(src).get("streams", []) if x.get("codec_type") == "audio"]
    if not tracks:
        raise RuntimeError("Este archivo no tiene audio.")
    track = next((x for x in tracks if x.get("index") == stream), tracks[0])
    ext = Path(out).suffix.lower()
    note, dropped = "Para escuchar mejor: el sonido está tratado. Aporte siempre también el original.", []
    if ext in AUDIO_CODECS:
        args = ["-i", src, "-map", f"0:{track['index']}", "-vn", "-sn", "-dn", "-af", af] + AUDIO_CODECS[ext]
    else:
        plan = ops.copy_plan(src, out, kinds=("video", "subtitle"))
        ops._keep_order(src, out, plan, cancelled)
        acodec = ["-c:a", "aac", "-b:a", "192k"] if ext in (".mp4", ".m4v", ".mov") else ["-c:a", "flac"]
        args = ops._copy_in(src) + ["-i", src] + plan.maps + ["-map", f"0:{track['index']}", "-c:v", "copy", "-c:s", "copy"] + \
            plan.codecs + ["-af", af] + acodec
        dropped = plan.dropped
        if plan.notes:
            note += "\n" + plan.notes
        if len(tracks) > 1:
            note += f"\nEl original tiene {len(tracks) - 1} pista(s) de audio más, que no están en esta copia."
    cmd = ops.run_ffmpeg(args + ["-ar", str(RATE), "-map_metadata", "0", str(out)], duration, progress, cancelled)
    return ops.Result([str(out)], cmd, note, dropped=dropped)
