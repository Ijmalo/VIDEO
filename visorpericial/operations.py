"""Operaciones de procesado con FFmpeg y Pillow. Nunca escriben sobre el original:
todas las salidas van a archivos nuevos en la carpeta del caso."""
from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import tools
from .hashing import sha256

Progress = Callable[[float], None] | None
Cancelled = Callable[[], bool] | None


@dataclass
class Result:
    outputs: list[str]
    command: list[str] | str
    notes: str = ""


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suf = path.stem, path.suffix
    i = 2
    while True:
        p = path.with_name(f"{stem}_{i}{suf}")
        if not p.exists():
            return p
        i += 1


def fmt_t(t: float) -> str:
    return f"{max(0.0, t):.6f}"


def run_ffmpeg(args: list[str], total: float | None = None, progress: Progress = None,
               cancelled: Cancelled = None) -> list[str]:
    """Ejecuta ffmpeg informando del progreso. Devuelve el comando completo."""
    cmd = [tools.ffmpeg(), "-hide_banner", "-nostdin", "-y", "-progress", "pipe:1", "-nostats"] + args
    proc = tools.popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    import threading
    err_lines: list[str] = []

    def _read_err():
        assert proc.stderr is not None
        for raw in proc.stderr:
            err_lines.append(raw.decode("utf-8", "replace").rstrip())
            del err_lines[:-40]

    th = threading.Thread(target=_read_err, daemon=True)
    th.start()
    assert proc.stdout is not None
    for raw in proc.stdout:
        line = raw.decode("utf-8", "replace").strip()
        if line.startswith("out_time_us=") and total and progress:
            try:
                progress(min(1.0, int(line.split("=")[1]) / 1e6 / total))
            except ValueError:
                pass
        if cancelled and cancelled():
            proc.kill()
            proc.wait()
            raise RuntimeError("Operación cancelada")
    proc.wait()
    th.join(timeout=2)
    if proc.returncode != 0:
        raise RuntimeError("FFmpeg devolvió un error:\n" + "\n".join(err_lines[-12:]))
    if progress:
        progress(1.0)
    return cmd


CONTAINERS = {
    "MP4": ".mp4", "MKV (Matroska)": ".mkv", "MOV (QuickTime)": ".mov", "TS (MPEG-TS)": ".ts",
    "AVI": ".avi", "M4V": ".m4v", "WebM": ".webm",
}


def cut_lossless(src: str, out: Path, start: float, end: float, all_streams: bool = True,
                 progress: Progress = None, cancelled: Cancelled = None, expected_frames: int | None = None) -> Result:
    """Copia un tramo sin recodificar. `start` debe ser un fotograma clave para un corte exacto."""
    dur = max(0.001, end - start)
    maps = ["-map", "0"] if all_streams else ["-map", "0:v?", "-map", "0:a?"]
    args = ["-ss", fmt_t(start), "-i", src, "-t", fmt_t(dur)] + maps + [
        "-c", "copy", "-map_metadata", "0", "-avoid_negative_ts", "make_zero", "-ignore_unknown",
        str(out)]
    cmd = run_ffmpeg(args, dur, progress, cancelled)
    notes = ""
    try:
        from . import media
        got = len(media.packet_index(str(out), media.probe(str(out))))
        want = expected_frames
        if want and got > want:
            notes = (f"El archivo contiene {got - want} fotograma(s) adicional(es) al final: sin recodificar, "
                     f"los fotogramas B necesitan sus fotogramas de referencia para poder verse.")
        elif want and got < want:
            notes = f"Atención: el archivo contiene {got} fotogramas y se esperaban {want}."
    except Exception:
        pass
    return Result([str(out)], cmd, notes)


def remux(src: str, out: Path, all_streams: bool = True, input_fps: float | None = None,
          progress: Progress = None, cancelled: Cancelled = None, duration: float | None = None) -> Result:
    """Cambia el contenedor copiando los flujos tal cual (sin recodificar)."""
    pre = ["-r", str(input_fps)] if input_fps else []
    maps = ["-map", "0"] if all_streams else ["-map", "0:v?", "-map", "0:a?"]
    extra = []
    if out.suffix.lower() in (".mp4", ".mov", ".m4v"):
        extra = ["-movflags", "+faststart"]
    args = pre + ["-i", src] + maps + ["-c", "copy", "-map_metadata", "0", "-ignore_unknown"] + extra + [str(out)]
    cmd = run_ffmpeg(args, duration, progress, cancelled)
    return Result([str(out)], cmd)


ENCODE_PRESETS: dict[str, dict] = {
    "H.264 alta calidad (MP4, compatible con todo)": {
        "ext": ".mp4", "v": ["-c:v", "libx264", "-preset", "slow", "-crf", "16", "-pix_fmt", "yuv420p"],
        "a": ["-c:a", "aac", "-b:a", "192k"]},
    "H.264 sin pérdida (MKV)": {
        "ext": ".mkv", "v": ["-c:v", "libx264", "-preset", "medium", "-qp", "0"], "a": ["-c:a", "flac"]},
    "H.265 / HEVC (MP4, archivos más pequeños)": {
        "ext": ".mp4", "v": ["-c:v", "libx265", "-preset", "medium", "-crf", "20", "-tag:v", "hvc1"],
        "a": ["-c:a", "aac", "-b:a", "192k"]},
    "FFV1 sin pérdida, archivo (MKV)": {
        "ext": ".mkv", "v": ["-c:v", "ffv1", "-level", "3", "-g", "1", "-slicecrc", "1"], "a": ["-c:a", "flac"]},
    "ProRes 422 HQ para edición (MOV)": {
        "ext": ".mov", "v": ["-c:v", "prores_ks", "-profile:v", "3"], "a": ["-c:a", "pcm_s16le"]},
    "Todos los fotogramas clave, H.264 (MP4, ideal para análisis fotograma a fotograma)": {
        "ext": ".mp4", "v": ["-c:v", "libx264", "-preset", "medium", "-crf", "12", "-g", "1", "-pix_fmt", "yuv420p"],
        "a": ["-c:a", "aac", "-b:a", "192k"]},
    "MPEG-4 compatible con programas antiguos (AVI)": {
        "ext": ".avi", "v": ["-c:v", "mpeg4", "-q:v", "2", "-vtag", "xvid"], "a": ["-c:a", "libmp3lame", "-q:a", "2"]},
    "DNxHR HQ para edición (MOV)": {
        "ext": ".mov", "v": ["-c:v", "dnxhd", "-profile:v", "dnxhr_hq", "-pix_fmt", "yuv422p"],
        "a": ["-c:a", "pcm_s16le"], "needs": "dnxhd"},
    "AV1 (MKV, el más compacto; lento)": {
        "ext": ".mkv", "v": ["-c:v", "libsvtav1", "-preset", "6", "-crf", "28", "-pix_fmt", "yuv420p"],
        "a": ["-c:a", "libopus", "-b:a", "160k"], "needs": "libsvtav1"},
    "VP9 (WebM, para navegadores)": {
        "ext": ".webm", "v": ["-c:v", "libvpx-vp9", "-crf", "30", "-b:v", "0", "-row-mt", "1"],
        "a": ["-c:a", "libopus", "-b:a", "160k"], "needs": "libvpx-vp9"},
}

_CAPS: dict[str, str] = {}


def ffmpeg_caps(kind: str) -> str:
    """Salida (en caché) de `ffmpeg -encoders` o `ffmpeg -filters`."""
    if kind not in _CAPS:
        try:
            _CAPS[kind] = tools.run([tools.ffmpeg(), "-hide_banner", f"-{kind}"], timeout=30).stdout.decode(
                "utf-8", "replace")
        except Exception:
            _CAPS[kind] = ""
    return _CAPS[kind]


def has_encoder(name: str) -> bool:
    return f" {name} " in ffmpeg_caps("encoders")


def has_filter(name: str) -> bool:
    return f" {name} " in ffmpeg_caps("filters")


def available_presets() -> list[str]:
    return [k for k, v in ENCODE_PRESETS.items() if not v.get("needs") or has_encoder(v["needs"])]

SCALES = {"Original": None, "1920 px de ancho": 1920, "1280 px de ancho": 1280, "960 px de ancho": 960,
          "50 %": 0.5}


# Ajustes de vista (solo en pantalla)
CURVES = [("Ninguna", ""),
          ("Aclarar sombras", "curves=all='0/0 0.12/0.28 0.35/0.55 1/1'"),
          ("Oscurecer luces", "curves=all='0/0 0.65/0.45 0.88/0.72 1/1'"),
          ("Más contraste (S)", "curves=all='0/0 0.25/0.15 0.75/0.85 1/1'"),
          ("Menos contraste", "curves=all='0/0.08 0.5/0.5 1/0.92'"),
          ("Negativo", "negate")]


def levels_filter(black: int, white: int) -> str | None:
    """Niveles de entrada (0-100): todo lo que quede por debajo del negro pasa a negro y lo que
    quede por encima del blanco pasa a blanco; el resto se estira."""
    if black <= 0 and white >= 100:
        return None
    b, w = black / 100.0, white / 100.0
    if w - b < 0.05:
        w = min(1.0, b + 0.05)
    return (f"colorlevels=rimin={b:.3f}:gimin={b:.3f}:bimin={b:.3f}"
            f":rimax={w:.3f}:gimax={w:.3f}:bimax={w:.3f}")


def eq_filter(brightness: int, contrast: int, gamma: int, saturation: int) -> str | None:
    """Traduce los ajustes de la vista (escala de mpv, -100..100) al filtro eq de FFmpeg (aproximado)."""
    if not any((brightness, contrast, gamma, saturation)):
        return None
    import math
    b = brightness / 100.0
    c = max(0.0, 1.0 + contrast / 100.0)
    g = math.exp(math.log(8.0) * gamma / 100.0)
    s = max(0.0, 1.0 + saturation / 100.0)
    return f"eq=brightness={b:.3f}:contrast={c:.3f}:gamma={g:.3f}:saturation={s:.3f}"


DENOISE = {"No": None, "Suave (rápido)": "hqdn3d=2:1.5:3:2.25", "Medio": "hqdn3d=4:3:6:4.5",
           "Fuerte (lento, mejor calidad)": "nlmeans=s=4:p=7:r=15"}
STABILIZE = {"No": None, "Normal": 10, "Fuerte": 20}
SPEEDS = {"Normal": 1.0, "×0,1 (cámara superlenta)": 0.1, "×0,25": 0.25, "×0,5": 0.5, "×2": 2.0, "×4": 4.0}
FPS_MODES = {"Mantener la original": None, "Duplicar o quitar fotogramas": "fps",
             "Interpolar movimiento (lento, crea fotogramas nuevos)": "minterpolate"}
OVERLAY_POS = {"Arriba a la izquierda": "x=10:y=10", "Arriba a la derecha": "x=w-tw-10:y=10",
               "Abajo a la izquierda": "x=10:y=h-th-10", "Abajo a la derecha": "x=w-tw-10:y=h-th-10"}


@dataclass
class Processing:
    """Opciones de procesado de vídeo (todas opcionales)."""
    deinterlace: bool = False
    crop: tuple[int, int, int, int] | None = None   # ancho, alto, x, y en píxeles del original
    scale: str = "Original"
    stabilize: str = "No"
    denoise: str = "No"
    view_filters: list[str] | None = None            # ajustes de imagen de la vista
    speed: float = 1.0
    fps: float | None = None
    fps_mode: str | None = None                      # "fps" | "minterpolate"
    reverse: bool = False
    overlay: list[str] | None = None                 # campos: "tiempo", "fotograma", "archivo", "texto"
    overlay_text: str = ""
    overlay_pos: str = "Arriba a la izquierda"
    overlay_size: int = 0                            # 0 = automático (según la altura)
    start_offset: float = 0.0                        # tiempo del primer fotograma procesado
    start_frame: int = 0
    file_name: str = ""

    def describe(self) -> dict:
        from dataclasses import asdict, fields
        defaults = {f.name: f.default for f in fields(self)}
        return {k: v for k, v in asdict(self).items() if v != defaults.get(k) and v not in (None, [])}


def find_font() -> str | None:
    cands = [r"C:/Windows/Fonts/arialbd.ttf", r"C:/Windows/Fonts/arial.ttf", r"C:/Windows/Fonts/segoeui.ttf",
             "/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf",
             "/Library/Fonts/Arial.ttf", "/System/Library/Fonts/Helvetica.ttc",
             "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
    windir = os.environ.get("WINDIR")
    if windir:
        cands.insert(0, str(Path(windir) / "Fonts" / "arialbd.ttf"))
    for c in cands:
        if Path(c).exists():
            return c
    return None


def _ff_path(p: str) -> str:
    """Ruta escapada para usarla como valor de opción dentro de un filtro."""
    return "'" + str(p).replace("\\", "/").replace("'", r"'\''").replace(":", r"\:") + "'"


def _overlay_filter(pr: Processing, tmp_dir: Path) -> str | None:
    if not pr.overlay:
        return None
    lines = []
    if "archivo" in pr.overlay and pr.file_name:
        lines.append(pr.file_name.replace("%", "%%"))
    if "tiempo" in pr.overlay:
        lines.append(f"%{{pts:hms:{pr.start_offset:.6f}}}")
    if "fotograma" in pr.overlay:
        lines.append(f"Fotograma %{{eif:n+{pr.start_frame}:d}}")
    if "texto" in pr.overlay and pr.overlay_text.strip():
        lines.append(pr.overlay_text.strip().replace("%", "%%"))
    if not lines:
        return None
    tmp_dir.mkdir(parents=True, exist_ok=True)
    txt = tmp_dir / f"rotulo_{os.getpid()}_{id(pr)}.txt"
    txt.write_text("\n".join(lines), encoding="utf-8")
    size = pr.overlay_size or "max(14\\,h/28)"
    opts = [f"textfile={_ff_path(str(txt))}", "expansion=normal", f"fontsize={size}", "fontcolor=white",
            "box=1", "boxcolor=black@0.6", "boxborderw=6", "line_spacing=4", OVERLAY_POS.get(pr.overlay_pos, "x=10:y=10")]
    font = find_font()
    if font:
        opts.insert(0, f"fontfile={_ff_path(font)}")
    return "drawtext=" + ":".join(opts)


def _atempo_chain(speed: float) -> str:
    parts, f = [], speed
    while f < 0.5:
        parts.append("atempo=0.5")
        f /= 0.5
    while f > 2.0:
        parts.append("atempo=2.0")
        f /= 2.0
    parts.append(f"atempo={f:.6f}")
    return ",".join(parts)


def stabilize_detect(src: str, trf: Path, shakiness: int, pre: list[str], post: list[str], crop: str | None,
                     total: float | None, progress: Progress, cancelled: Cancelled) -> list[str]:
    vf = ([crop] if crop else []) + [f"vidstabdetect=shakiness={min(10, shakiness // 2)}:accuracy=15:"
                                     f"result={_ff_path(str(trf))}"]
    return run_ffmpeg(pre + ["-i", src] + post + ["-map", "0:v:0", "-vf", ",".join(vf), "-f", "null", "-"],
                      total, progress, cancelled)


def build_filters(pr: Processing, tmp_dir: Path, trf: Path | None = None) -> tuple[list[str], list[str]]:
    """Cadena de filtros de vídeo y de audio. El rótulo se dibuja antes de cambiar la velocidad
    para que muestre el tiempo y el fotograma del original."""
    v: list[str] = []
    a: list[str] = []
    if pr.deinterlace:
        v.append("bwdif=mode=send_frame")
    if pr.crop:
        w, h, x, y = pr.crop
        v.append(f"crop={w}:{h}:{x}:{y}")
    st = STABILIZE.get(pr.stabilize)
    if st:
        if trf is not None:
            v.append(f"vidstabtransform=input={_ff_path(str(trf))}:smoothing={st}:zoom=0:optzoom=1,unsharp=5:5:0.6")
        else:
            v.append("deshake=rx=32:ry=32")
    dn = DENOISE.get(pr.denoise)
    if dn:
        v.append(dn)
    v.extend(pr.view_filters or [])
    sc = SCALES.get(pr.scale)
    if isinstance(sc, int):
        v.append(f"scale='min({sc},iw)':-2:flags=lanczos")
    elif isinstance(sc, float):
        v.append(f"scale=trunc(iw*{sc}/2)*2:-2:flags=lanczos")
    ov = _overlay_filter(pr, tmp_dir)
    if ov:
        v.append(ov)
    if pr.reverse:
        v.append("reverse")
        a.append("areverse")
    if pr.speed and abs(pr.speed - 1.0) > 1e-6:
        v.append(f"setpts=PTS/{pr.speed:.6f}")
        a.append(_atempo_chain(pr.speed))
    if pr.fps and pr.fps_mode == "minterpolate":
        v.append(f"minterpolate=fps={pr.fps:g}:mi_mode=mci:mc_mode=aobmc:vsbmc=1")
    elif pr.fps and pr.fps_mode == "fps":
        v.append(f"fps={pr.fps:g}")
    return v, a


def encode(src: str, out: Path, preset: str, start: float | None = None, end: float | None = None,
           scale: str = "Original", deinterlace: bool = False, eq: str | None = None,
           audio: str = "preset", progress: Progress = None, cancelled: Cancelled = None,
           duration: float | None = None, processing: Processing | None = None,
           tmp_dir: Path | None = None) -> Result:
    p = ENCODE_PRESETS[preset]
    pr = processing or Processing()
    if processing is None:
        pr.deinterlace, pr.scale = deinterlace, scale
        pr.view_filters = [eq] if eq else None
    pre, post = [], []
    total = duration
    if start is not None and end is not None:
        # -t como opción de entrada: limita lo que se lee del original, no la duración de la salida
        # (que cambia con la velocidad).
        pre = ["-ss", fmt_t(start), "-t", fmt_t(end - start)]
        total = end - start
    tmp = tmp_dir or out.parent
    trf = None
    cmds: list[str] = []
    stab = STABILIZE.get(pr.stabilize)
    if stab and has_filter("vidstabdetect"):
        trf = tmp / f".estabilizar_{os.getpid()}_{id(pr)}.trf"
        half = (lambda v: progress(v * 0.4)) if progress else None
        crop = f"crop={pr.crop[0]}:{pr.crop[1]}:{pr.crop[2]}:{pr.crop[3]}" if pr.crop else None
        if pr.deinterlace:
            crop = "bwdif=mode=send_frame" + ("," + crop if crop else "")
        cmds.append(" ".join(stabilize_detect(src, trf, stab, pre, post, crop, total, half, cancelled)))
        progress = (lambda v, _p=progress: _p(0.4 + v * 0.6)) if progress else None
    vf, af = build_filters(pr, tmp, trf)
    speed = pr.speed or 1.0
    if total:
        total = total / speed
    if audio == "none" or pr.speed < 0.25:
        a = ["-an"]
    elif audio == "copy" and not af:
        a = ["-c:a", "copy"]
    else:
        a = p["a"] + (["-af", ",".join(af)] if af else [])
    rate = ["-fps_mode", "cfr", "-r", f"{pr.fps:g}"] if pr.fps and pr.fps_mode else ["-fps_mode", "passthrough"]
    args = (pre + ["-i", src] + post + ["-map", "0:v:0", "-map", "0:a?", "-map_metadata", "0"]
            + (["-vf", ",".join(vf)] if vf else []) + p["v"] + a + rate + [str(out)])
    try:
        cmd = run_ffmpeg(args, total, progress, cancelled)
    finally:
        if trf is not None:
            trf.unlink(missing_ok=True)
        for f in tmp.glob(f"rotulo_{os.getpid()}_{id(pr)}.txt"):
            f.unlink(missing_ok=True)
    notes = []
    if pr.speed < 0.25 and audio != "none":
        notes.append("A esa velocidad se quita el audio (no sería inteligible).")
    if stab and trf is None:
        notes.append("Este FFmpeg no incluye vid.stab: se ha usado el estabilizador sencillo (deshake).")
    if cmds:
        return Result([str(out)], " ; ".join(cmds + [" ".join(cmd)]), "\n".join(notes))
    return Result([str(out)], cmd, "\n".join(notes))


def make_gif(src: str, out: Path, start: float, end: float, fps: float = 10, width: int = 640,
             view_filters: list[str] | None = None, progress: Progress = None, cancelled: Cancelled = None) -> Result:
    """GIF animado de un tramo con paleta optimizada (dos fases en un solo comando)."""
    chain = ",".join((view_filters or []) + [f"fps={fps:g}", f"scale='min({width},iw)':-2:flags=lanczos"])
    graph = f"[0:v]{chain},split[a][b];[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4"
    cmd = run_ffmpeg(["-ss", fmt_t(start), "-i", src, "-t", fmt_t(end - start), "-filter_complex", graph,
                      "-loop", "0", str(out)], end - start, progress, cancelled)
    return Result([str(out)], cmd)


def images_to_video(files: list[str], out: Path, fps: float, preset: str, progress: Progress = None,
                    cancelled: Cancelled = None) -> Result:
    """Une una serie de imágenes (en el orden dado) en un vídeo de frecuencia constante."""
    if not files:
        raise RuntimeError("No hay imágenes")
    p = ENCODE_PRESETS[preset]
    lst = out.with_suffix(".imagenes.txt")
    d = 1.0 / fps
    with open(lst, "w", encoding="utf-8") as f:
        f.write("ffconcat version 1.0\n")
        for x in files:
            f.write(f"file '{_concat_escape(x)}'\nduration {d:.6f}\n")
        f.write(f"file '{_concat_escape(files[-1])}'\n")
    vf = "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p" if "-pix_fmt" in p["v"] or "libx264" in p["v"] else \
        "scale=trunc(iw/2)*2:trunc(ih/2)*2"
    try:
        cmd = run_ffmpeg(["-f", "concat", "-safe", "0", "-i", str(lst), "-vf", vf] + p["v"]
                         + ["-fps_mode", "cfr", "-r", f"{fps:g}", "-frames:v", str(len(files)), "-an", str(out)],
                         len(files) * d, progress, cancelled)
    finally:
        lst.unlink(missing_ok=True)
    return Result([str(out)], cmd)


IMAGE_FORMATS = {"PNG (sin pérdida)": ".png", "TIFF (sin pérdida)": ".tiff", "JPG (calidad máxima)": ".jpg"}


def export_frame(src: str, out: Path, t: float, frame_dur: float, stream_index: int | None = None) -> Result:
    """Extrae el fotograma con tiempo de presentación t (relativo al inicio), sin filtros de vista."""
    ss = max(0.0, t - frame_dur * 0.25)
    vmap = ["-map", f"0:{stream_index}"] if stream_index is not None else ["-map", "0:v:0"]
    q = ["-q:v", "1"] if out.suffix.lower() in (".jpg", ".jpeg") else []
    args = ["-ss", fmt_t(ss), "-i", src] + vmap + ["-frames:v", "1", "-fps_mode", "passthrough"] + q + [
        "-update", "1", str(out)]
    cmd = run_ffmpeg(args)
    return Result([str(out)], cmd)


def export_sequence(src: str, out_dir: Path, prefix: str, ext: str, start_t: float, end_t: float,
                    first_frame: int, frame_dur: float, progress: Progress = None,
                    cancelled: Cancelled = None) -> Result:
    """Exporta todos los fotogramas entre dos tiempos (incluidos). Los archivos se nombran
    con el número de fotograma del vídeo original."""
    ss = max(0.0, start_t - frame_dur * 0.25)
    dur = end_t - ss + frame_dur * 0.5
    tmp_pattern = out_dir / f".tmp_{prefix}_%08d{ext}"
    q = ["-q:v", "1"] if ext in (".jpg", ".jpeg") else []
    args = ["-ss", fmt_t(ss), "-i", src, "-t", fmt_t(dur), "-map", "0:v:0", "-fps_mode", "passthrough"] + q + [
        str(tmp_pattern)]
    cmd = run_ffmpeg(args, dur, progress, cancelled)
    files = sorted(out_dir.glob(f".tmp_{prefix}_*{ext}"))
    outs = []
    for i, f in enumerate(files):
        dest = unique_path(out_dir / f"{prefix}_f{first_frame + i:06d}{ext}")
        os.replace(f, dest)
        outs.append(str(dest))
    return Result(outs, cmd)


# --------------------------------------------------------------------------- fotografías

PHOTO_FORMATS = {"JPG": ".jpg", "PNG": ".png", "TIFF": ".tiff"}


def _register_heif():
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
        return True
    except Exception:
        return False


def raw_available() -> bool:
    import importlib.util
    return importlib.util.find_spec("rawpy") is not None


def open_image(path: str):
    """Abre una foto con Pillow. Los RAW de cámara (CR2, NEF, ARW, DNG…) se revelan con LibRaw
    usando el balance de blancos de la cámara, sin ajustes automáticos de brillo."""
    from PIL import Image
    from .media import RAW_EXTS
    if Path(path).suffix.lower() in RAW_EXTS:
        try:
            import rawpy
        except Exception as e:
            raise RuntimeError("Falta el módulo rawpy para abrir fotos RAW") from e
        with rawpy.imread(path) as raw:
            rgb = raw.postprocess(use_camera_wb=True, no_auto_bright=True, output_bps=8)
        img = Image.fromarray(rgb)
        img.format = "RAW"
        return img
    _register_heif()
    return Image.open(path)


def copy_metadata(src: str, dst: str) -> bool:
    """Copia todos los metadatos (EXIF, GPS, XMP, fabricante) de src a dst con exiftool."""
    from .tools import find_exiftool, run
    cmd = find_exiftool()
    if not cmd:
        return False
    try:
        run(cmd + ["-charset", "filename=utf8", "-TagsFromFile", src, "-all:all", "-unsafe",
                   "-overwrite_original", dst], timeout=120)
        return True
    except Exception:
        return False


def convert_photo(src: str, out: Path, quality: int = 95, keep_exif: bool = True) -> Result:
    """Convierte una foto (HEIC, PNG, TIFF, JPG…) conservando EXIF y perfil de color."""
    img = open_image(src)
    exif = img.info.get("exif") if keep_exif else None
    icc = img.info.get("icc_profile")
    xmp = img.info.get("xmp") if keep_exif else None
    ext = out.suffix.lower()
    kw: dict = {}
    if icc:
        kw["icc_profile"] = icc
    if exif:
        kw["exif"] = exif
    if ext in (".jpg", ".jpeg"):
        if img.mode not in ("RGB", "L", "CMYK"):
            img = img.convert("RGB")
        kw.update(quality=quality, subsampling=0 if quality >= 90 else 2, optimize=True)
        if xmp:
            kw["xmp"] = xmp
        img.save(out, "JPEG", **kw)
    elif ext == ".png":
        img.save(out, "PNG", **kw)
    elif ext in (".tif", ".tiff"):
        kw["compression"] = "tiff_lzw"
        img.save(out, "TIFF", **kw)
    else:
        img.save(out, **kw)
    cmd = ["Pillow", "convert", src, str(out), f"quality={quality}", f"exif={keep_exif}"]
    notes = []
    from .media import RAW_EXTS
    if Path(src).suffix.lower() in RAW_EXTS:
        cmd[0] = "LibRaw(rawpy) + Pillow"
        if keep_exif:
            if copy_metadata(src, str(out)):
                cmd.append("exiftool -TagsFromFile")
            else:
                notes.append("Sin exiftool no se pudieron copiar los metadatos del RAW.")
    return Result([str(out)], cmd, "\n".join(notes))


def image_to_temp_png(src: str, tmp_dir: Path) -> Path:
    """Para ver formatos que mpv no abre (HEIC/AVIF) se crea una copia temporal PNG
    fuera de la carpeta del original."""
    img = open_image(src)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    out = tmp_dir / (Path(src).stem + "_vista.png")
    if img.mode not in ("RGB", "RGBA", "L"):
        img = img.convert("RGB")
    img.save(out, "PNG")
    return out


def pillow_exif(path: str) -> dict[str, str]:
    """EXIF básico con Pillow (si no está exiftool)."""
    try:
        from PIL import ExifTags
        img = open_image(path)
        out: dict[str, str] = {"Formato": str(img.format), "Tamaño": f"{img.width} × {img.height}",
                               "Modo de color": img.mode}
        ex = img.getexif()
        for k, v in ex.items():
            out[ExifTags.TAGS.get(k, str(k))] = _short(v)
        for ifd_id in (ExifTags.IFD.Exif, ExifTags.IFD.GPSInfo):
            try:
                sub = ex.get_ifd(ifd_id)
            except Exception:
                continue
            names = ExifTags.GPSTAGS if ifd_id == ExifTags.IFD.GPSInfo else ExifTags.TAGS
            for k, v in sub.items():
                out[("GPS " if ifd_id == ExifTags.IFD.GPSInfo else "") + names.get(k, str(k))] = _short(v)
        return out
    except Exception as e:
        return {"Error": str(e)}


def _short(v) -> str:
    if isinstance(v, bytes):
        return f"<{len(v)} bytes>" if len(v) > 64 else v.hex()
    s = str(v)
    return s if len(s) < 300 else s[:300] + "…"


def outputs_with_hash(paths: list[str]) -> list[dict]:
    return [{"archivo": p, "sha256": sha256(p)} for p in paths]


# --------------------------------------------------------------------------- versión 0.3

def _concat_escape(p: str) -> str:
    return str(Path(p).resolve()).replace("\\", "/").replace("'", "'\\''")


def _concat_list(files: list[str], dest: Path) -> Path:
    lst = dest.with_suffix(".concat.txt")
    with open(lst, "w", encoding="utf-8") as f:
        for p in files:
            q = str(Path(p).resolve()).replace("'", "'\\''")
            f.write(f"file '{q}'\n")
    return lst


def stream_signature(path: str) -> tuple:
    """Parámetros que deben coincidir para unir vídeos sin recodificar."""
    from . import media
    info = media.probe(path)
    sig = []
    for s in info.get("streams", []):
        if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic"):
            sig.append(("v", s.get("codec_name"), s.get("width"), s.get("height"), s.get("pix_fmt"),
                        s.get("profile")))
        elif s.get("codec_type") == "audio":
            sig.append(("a", s.get("codec_name"), s.get("sample_rate"), s.get("channels")))
    return tuple(sig)


def check_concat_compatible(files: list[str]) -> str | None:
    """None si se pueden unir sin pérdida; si no, el motivo."""
    sigs = [stream_signature(f) for f in files]
    first = sigs[0]
    for f, s in zip(files[1:], sigs[1:]):
        if s != first:
            return (f"«{Path(f).name}» no tiene el mismo códec, tamaño o pistas que «{Path(files[0]).name}». "
                    f"Para unirlos hay que recodificar.")
    return None


def concat_lossless(files: list[str], out: Path, progress: Progress = None, cancelled: Cancelled = None,
                    duration: float | None = None) -> Result:
    lst = _concat_list(files, out)
    try:
        args = ["-f", "concat", "-safe", "0", "-i", str(lst), "-map", "0", "-c", "copy", "-ignore_unknown", str(out)]
        cmd = run_ffmpeg(args, duration, progress, cancelled)
    finally:
        lst.unlink(missing_ok=True)
    return Result([str(out)], cmd)


def concat_reencode(files: list[str], out: Path, progress: Progress = None, cancelled: Cancelled = None,
                    duration: float | None = None) -> Result:
    """Une vídeos distintos recodificando a H.264/AAC al tamaño del primero."""
    from . import media
    info0 = media.probe(files[0])
    v0 = media.main_video_stream(info0) or {}
    w, h = int(v0.get("width") or 1280), int(v0.get("height") or 720)
    has_audio = all(any(s.get("codec_type") == "audio" for s in media.probe(f).get("streams", [])) for f in files)
    args: list[str] = []
    for f in files:
        args += ["-i", f]
    parts = []
    for i in range(len(files)):
        parts.append(f"[{i}:v:0]scale={w}:{h}:force_original_aspect_ratio=decrease,"
                     f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p[v{i}]")
    chain = "".join(f"[v{i}]" + (f"[{i}:a:0]" if has_audio else "") for i in range(len(files)))
    graph = ";".join(parts) + f";{chain}concat=n={len(files)}:v=1:a={1 if has_audio else 0}[v]" + ("[a]" if has_audio else "")
    args += ["-filter_complex", graph, "-map", "[v]"] + (["-map", "[a]", "-c:a", "aac", "-b:a", "192k"] if has_audio else []) + [
        "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-fps_mode", "vfr", str(out)]
    cmd = run_ffmpeg(args, duration, progress, cancelled)
    return Result([str(out)], cmd)


def cut_segments(src: str, segments: list[tuple[float, float, int, int]], out_dir: Path, stem: str, ext: str,
                 join: bool, progress: Progress = None, cancelled: Cancelled = None) -> Result:
    """Recorta varios tramos sin pérdida. Cada segmento: (inicio, fin, fotograma_ini, fotograma_fin)."""
    outs, cmds = [], []
    total = len(segments) + (1 if join else 0)
    tmp_dir = out_dir / ".segmentos_tmp" if join else out_dir
    tmp_dir.mkdir(parents=True, exist_ok=True)
    for n, (a, b, fa, fb) in enumerate(segments):
        if cancelled and cancelled():
            raise RuntimeError("Operación cancelada")
        out = unique_path(tmp_dir / f"{stem}_seg{n + 1:02d}_f{fa:06d}-f{fb:06d}{ext}")
        r = cut_lossless(src, out, a, b, expected_frames=fb - fa + 1)
        outs.append(str(out))
        cmds.append(" ".join(r.command))
        if progress:
            progress((n + 1) / total)
    if join:
        final = unique_path(out_dir / f"{stem}_segmentos_unidos{ext}")
        r = concat_lossless(outs, final)
        cmds.append(" ".join(r.command))
        for o in outs:
            Path(o).unlink(missing_ok=True)
        try:
            tmp_dir.rmdir()
        except OSError:
            pass
        outs = [str(final)]
    if progress:
        progress(1.0)
    return Result(outs, " ; ".join(cmds))


AUDIO_EXT = {"aac": ".m4a", "alac": ".m4a", "mp3": ".mp3", "opus": ".opus", "vorbis": ".ogg", "flac": ".flac",
             "ac3": ".ac3", "eac3": ".eac3", "pcm_s16le": ".wav", "pcm_s24le": ".wav", "pcm_mulaw": ".wav",
             "pcm_alaw": ".wav", "adpcm_ima_wav": ".wav"}


def extract_audio(src: str, out_dir: Path, stem: str, mode: str = "copy", stream: int | None = None,
                  progress: Progress = None, cancelled: Cancelled = None, duration: float | None = None) -> Result:
    """Extrae la pista de audio: «copy» la copia tal cual; «wav» la convierte a PCM sin pérdida."""
    from . import media
    info = media.probe(src)
    auds = [s for s in info.get("streams", []) if s.get("codec_type") == "audio"]
    if not auds:
        raise RuntimeError("El archivo no tiene audio")
    s = next((a for a in auds if a.get("index") == stream), auds[0])
    if mode == "copy":
        ext = AUDIO_EXT.get(s.get("codec_name", ""), ".mka")
        codec = ["-c:a", "copy"]
    else:
        ext = ".wav"
        codec = ["-c:a", "pcm_s16le" if int(s.get("bits_per_raw_sample") or 16) <= 16 else "pcm_s24le"]
    out = unique_path(out_dir / f"{stem}_audio{s.get('index')}{ext}")
    args = ["-i", src, "-map", f"0:{s['index']}", "-vn", "-sn", "-dn", "-map_metadata", "0"] + codec + [str(out)]
    cmd = run_ffmpeg(args, duration, progress, cancelled)
    return Result([str(out)], cmd)


TEXT_SUBS = {"subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text", "microdvd", "subviewer"}


def extract_subtitles(src: str, out_dir: Path, stem: str, progress: Progress = None,
                      cancelled: Cancelled = None) -> Result:
    from . import media
    info = media.probe(src)
    subs = [s for s in info.get("streams", []) if s.get("codec_type") == "subtitle"]
    if not subs:
        raise RuntimeError("El archivo no tiene subtítulos")
    outs, cmds = [], []
    for s in subs:
        lang = (s.get("tags") or {}).get("language", "")
        if s.get("codec_name") in TEXT_SUBS:
            out = unique_path(out_dir / f"{stem}_sub{s['index']}{('_' + lang) if lang else ''}.srt")
            codec = ["-c:s", "srt"]
        else:  # subtítulos de imagen (DVD, PGS): se copian a Matroska
            out = unique_path(out_dir / f"{stem}_sub{s['index']}{('_' + lang) if lang else ''}.mks")
            codec = ["-c:s", "copy"]
        r = run_ffmpeg(["-i", src, "-map", f"0:{s['index']}"] + codec + [str(out)])
        outs.append(str(out))
        cmds.append(" ".join(r))
    if progress:
        progress(1.0)
    return Result(outs, " ; ".join(cmds))


ROTATIONS = {"90° a la derecha": -90, "180°": 180, "90° a la izquierda": 90, "Quitar giro (0°)": 0}


def rotate_lossless(src: str, out: Path, ccw_degrees: int, progress: Progress = None,
                    cancelled: Cancelled = None, duration: float | None = None) -> Result:
    """Gira sin recodificar escribiendo la matriz de visualización (MP4/MOV)."""
    args = ["-display_rotation:v:0", str(ccw_degrees), "-i", src, "-map", "0", "-c", "copy", "-map_metadata", "0",
            "-ignore_unknown", str(out)]
    cmd = run_ffmpeg(args, duration, progress, cancelled)
    return Result([str(out)], cmd)


SCENE_RE = __import__("re").compile(r"pts_time:\s*([0-9.]+)")


def detect_scenes(src: str, threshold: float = 0.3, progress: Progress = None,
                  cancelled: Cancelled = None, duration: float | None = None) -> list[float]:
    """Tiempos (relativos al inicio) donde la imagen cambia bruscamente."""
    cmd = [tools.ffmpeg(), "-hide_banner", "-nostats", "-nostdin", "-i", src, "-map", "0:v:0", "-an",
           "-vf", f"scale=w='min(480,iw)':h=-2,select='gt(scene,{threshold})',showinfo", "-fps_mode", "passthrough",
           "-f", "null", "-"]
    proc = tools.popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    times: list[float] = []
    assert proc.stderr is not None
    for raw in proc.stderr:
        line = raw.decode("utf-8", "replace")
        if "showinfo" in line and "pts_time" in line:
            m = SCENE_RE.search(line)
            if m:
                times.append(float(m.group(1)))
                if progress and duration:
                    progress(min(1.0, times[-1] / duration))
        elif line.startswith("frame=") or "time=" in line:
            pass
        if cancelled and cancelled():
            proc.kill()
            break
    proc.wait()
    return times


def available_hw_encoders() -> dict[str, list[str]]:
    """Codificadores por hardware que ofrece el FFmpeg incluido (no requieren permisos)."""
    try:
        out = tools.run([tools.ffmpeg(), "-hide_banner", "-encoders"]).stdout.decode("utf-8", "replace")
    except Exception:
        return {}
    cands = {
        "h264_videotoolbox": ["-c:v", "h264_videotoolbox", "-q:v", "65", "-allow_sw", "1"],
        "hevc_videotoolbox": ["-c:v", "hevc_videotoolbox", "-q:v", "65", "-tag:v", "hvc1", "-allow_sw", "1"],
        "h264_nvenc": ["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "19"],
        "hevc_nvenc": ["-c:v", "hevc_nvenc", "-preset", "p5", "-cq", "21", "-tag:v", "hvc1"],
        "h264_qsv": ["-c:v", "h264_qsv", "-global_quality", "20"],
        "hevc_qsv": ["-c:v", "hevc_qsv", "-global_quality", "22", "-tag:v", "hvc1"],
        "h264_amf": ["-c:v", "h264_amf", "-rc", "cqp", "-qp_i", "18", "-qp_p", "20"],
        "hevc_amf": ["-c:v", "hevc_amf", "-rc", "cqp", "-qp_i", "20", "-qp_p", "22", "-tag:v", "hvc1"],
    }
    found = {}
    for k, v in cands.items():
        if f" {k} " not in out:
            continue
        # el codificador aparece aunque no haya tarjeta compatible: se prueba con un fotograma
        test = [tools.ffmpeg(), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                "color=c=gray:s=256x256:d=0.2", "-frames:v", "2"] + v + ["-f", "null", "-"]
        try:
            if tools.run(test, timeout=20, check=False).returncode == 0:
                found[k] = v
        except Exception:
            pass
    return found


_HW_DONE: list[str] | None = None


def register_hw_presets() -> list[str]:
    """Añade a ENCODE_PRESETS los perfiles por hardware disponibles en este equipo (una sola vez)."""
    global _HW_DONE
    if _HW_DONE is not None:
        return _HW_DONE
    names = {"videotoolbox": "Apple", "nvenc": "NVIDIA", "qsv": "Intel Quick Sync", "amf": "AMD"}
    added = []
    for enc, vargs in available_hw_encoders().items():
        codec = "H.264" if enc.startswith("h264") else "H.265"
        vendor = next(v for k, v in names.items() if k in enc)
        label = f"{codec} por hardware {vendor} (rápido, MP4)"
        ENCODE_PRESETS[label] = {"ext": ".mp4", "v": vargs + ["-pix_fmt", "yuv420p"] if "videotoolbox" not in enc
                                 else vargs, "a": ["-c:a", "aac", "-b:a", "192k"], "hw": True}
        added.append(label)
    _HW_DONE = added
    return added


def annotate_image(src_png: str, out: Path, lines: list[str]) -> Path:
    """Copia de la imagen con una banda inferior con los datos del fotograma (el original no se toca)."""
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QColor, QFont, QImage, QPainter
    img = QImage(src_png)
    if img.isNull():
        raise RuntimeError("No se pudo leer la imagen exportada")
    fs = max(12, img.height() // 40)
    band = int(fs * 1.6 * len(lines) + fs)
    res = QImage(img.width(), img.height() + band, QImage.Format_RGB32)
    res.fill(QColor(0, 0, 0))
    p = QPainter(res)
    p.drawImage(0, 0, img)
    f = QFont()
    f.setFamilies(["Menlo", "Consolas", "DejaVu Sans Mono", "monospace"])
    f.setPixelSize(fs)
    p.setFont(f)
    p.setPen(QColor(255, 255, 255))
    p.drawText(QRect(fs // 2, img.height() + fs // 2, img.width() - fs, band - fs), Qt.AlignLeft | Qt.AlignTop,
               "\n".join(lines))
    p.end()
    res.save(str(out))
    return out
