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
    command: list[str]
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


def open_image(path: str):
    from PIL import Image
    _register_heif()
    return Image.open(path)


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
    return Result([str(out)], ["Pillow", "convert", src, str(out), f"quality={quality}", f"exif={keep_exif}"])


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
