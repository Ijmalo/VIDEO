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
}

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


def encode(src: str, out: Path, preset: str, start: float | None = None, end: float | None = None,
           scale: str = "Original", deinterlace: bool = False, eq: str | None = None,
           audio: str = "preset", progress: Progress = None, cancelled: Cancelled = None,
           duration: float | None = None) -> Result:
    p = ENCODE_PRESETS[preset]
    pre, post = [], []
    total = duration
    if start is not None and end is not None:
        pre = ["-ss", fmt_t(start)]
        post = ["-t", fmt_t(end - start)]
        total = end - start
    filters = []
    if deinterlace:
        filters.append("bwdif=mode=send_frame")
    sc = SCALES.get(scale)
    if isinstance(sc, int):
        filters.append(f"scale={sc}:-2:flags=lanczos")
    elif isinstance(sc, float):
        filters.append(f"scale=trunc(iw*{sc}/2)*2:-2:flags=lanczos")
    if eq:
        filters.append(eq)
    vf = ["-vf", ",".join(filters)] if filters else []
    if audio == "none":
        a = ["-an"]
    elif audio == "copy":
        a = ["-c:a", "copy"]
    else:
        a = p["a"]
    args = pre + ["-i", src] + post + ["-map", "0:v:0", "-map", "0:a?", "-map_metadata", "0"] + vf + p["v"] + a + [
        "-fps_mode", "passthrough", str(out)]
    cmd = run_ffmpeg(args, total, progress, cancelled)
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
