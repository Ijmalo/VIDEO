"""Banco de pruebas sintético y reproducible (fase F0 del plan de desarrollo).

Genera, en la carpeta indicada, vídeos y fotos con casos difíciles para el visor: contador visual por
fotograma, CFR con fotogramas B, VFR con salto, PTS repetidos, dos pistas (roja/azul, la segunda
predeterminada), inicio distinto de cero, H.264 elemental, archivo truncado, vídeo vertical, fotos con
orientación EXIF 1–8, HEIC y una foto grande, nombres con espacios, tildes, corchetes y %, nombres
duplicados en carpetas distintas y un «medio extraíble» simulado (una carpeta que se puede retirar).

Nunca toca nada fuera de la carpeta de destino. Uso:

    python scripts/bench/make_corpus.py /tmp/banco [--grande] [--muchos N]
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

FF = shutil.which("ffmpeg") or "ffmpeg"


def ff(*args: str) -> None:
    subprocess.run([FF, "-v", "error", "-y", *args], check=True)


def gray_counter(seconds: float, fps: int = 25, size: str = "640x360") -> str:
    """Cada fotograma tiene un cuadrado cuyo gris codifica su número (N*7 mod 256) sobre testsrc."""
    return (f"testsrc=size={size}:rate={fps}:duration={seconds},format=yuv420p,"
            f"geq=lum='if(lt(X\\,96)*lt(Y\\,96)\\,mod(N*7\\,256)\\,lum(X\\,Y))':cb='cb(X,Y)':cr='cr(X,Y)'")


def make_videos(out: Path, many: int) -> list[dict]:
    made = []

    def add(name, kind, **kw):
        made.append({"archivo": name, "caso": kind, **kw})

    v = out / "videos"
    v.mkdir(parents=True, exist_ok=True)
    ff("-f", "lavfi", "-i", gray_counter(6), "-c:v", "libx264", "-bf", "2", "-g", "25", "-pix_fmt", "yuv420p",
       str(v / "CAM01_cfr_B.mp4"))
    add("videos/CAM01_cfr_B.mp4", "CFR 25 fps con fotogramas B, contador en el cuadro superior izquierdo")
    # VFR con salto: 0–2 s a 25 fps, hueco de 1 s, 3–5 s
    ff("-f", "lavfi", "-i", gray_counter(5), "-vf", "select='not(between(t\\,2\\,3))',setpts=PTS",
       "-fps_mode", "passthrough", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(v / "CAM02_vfr_salto.mkv"))
    add("videos/CAM02_vfr_salto.mkv", "VFR con hueco de 1 s entre 2 y 3 s")
    ff("-f", "lavfi", "-i", "color=black:s=64x48:r=10:d=1,format=gray,geq=lum='N*20'",
       "-vf", "setpts='(N-eq(N\\,2))/10/TB'", "-fps_mode", "passthrough", "-c:v", "ffv1", str(v / "pts_iguales.mkv"))
    add("videos/pts_iguales.mkv", "PTS iguales para imágenes distintas (fotogramas 1 y 2)")
    ff("-f", "lavfi", "-i", "color=red:s=320x240:r=25:d=2", "-f", "lavfi", "-i", "color=blue:s=320x240:r=25:d=2",
       "-map", "0", "-map", "1", "-c:v", "libx264", "-pix_fmt", "yuv420p",
       "-disposition:v:0", "0", "-disposition:v:1", "default", str(v / "dos_pistas_roja_azul.mkv"))
    add("videos/dos_pistas_roja_azul.mkv", "dos pistas: roja (0) y azul (1, predeterminada)")
    ff("-f", "lavfi", "-i", gray_counter(3), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-output_ts_offset", "10",
       str(v / "inicio_10s.ts"))
    add("videos/inicio_10s.ts", "inicio en PTS 10 s (MPEG-TS)")
    ff("-f", "lavfi", "-i", gray_counter(3), "-c:v", "libx264", "-bf", "2", "-g", "12", "-f", "h264",
       str(v / "DVR_elemental.264"))
    add("videos/DVR_elemental.264", "H.264 elemental sin contenedor")
    full = v / "_completo.mp4"
    ff("-f", "lavfi", "-i", gray_counter(4), "-c:v", "libx264", "-pix_fmt", "yuv420p", str(full))
    data = full.read_bytes()
    (v / "truncado.mp4").write_bytes(data[: int(len(data) * 0.55)])
    full.unlink()
    add("videos/truncado.mp4", "MP4 cortado al 55 %")
    ff("-f", "lavfi", "-i", gray_counter(3, size="360x640"), "-c:v", "libx264", "-pix_fmt", "yuv420p",
       str(v / "vertical_movil.mp4"))
    add("videos/vertical_movil.mp4", "vídeo vertical 360×640")
    ff("-f", "lavfi", "-i", gray_counter(3, size="1920x1080"), "-c:v", "libx264", "-pix_fmt", "yuv420p",
       str(v / "CAM10 1080p.mp4"))
    add("videos/CAM10 1080p.mp4", "1080p H.264 (orden natural: CAM2 antes que CAM10)")
    # nombres difíciles
    raros = v / "nombres raros"
    raros.mkdir(exist_ok=True)
    src = v / "CAM01_cfr_B.mp4"
    for name in ("cámara [norte] 100%.mp4", "Ñandú 50% (copia).mp4"):
        shutil.copy(src, raros / name)
        add(f"videos/nombres raros/{name}", "nombre con tildes, corchetes, % o paréntesis")
    for d in ("dia1", "dia2"):
        (v / d).mkdir(exist_ok=True)
        shutil.copy(src, v / d / "CAM2.mp4")
        add(f"videos/{d}/CAM2.mp4", "mismo nombre en carpetas distintas")
    if many:
        lot = out / "muchos"
        lot.mkdir(exist_ok=True)
        small = lot / "_base.mp4"
        ff("-f", "lavfi", "-i", gray_counter(1, size="320x180"), "-c:v", "libx264", "-pix_fmt", "yuv420p", str(small))
        for k in range(many):
            dst = lot / (f"CAM{k % 12 + 1}_{k:04d}.mp4" if k % 3 else f"IMG_{k:04d}.jpg")
            if dst.suffix == ".mp4":
                shutil.copy(small, dst)
            else:
                _jpeg(dst, 320, 240, k)
        small.unlink()
        add(f"muchos/ ({many} entradas)", "lista grande mixta para medir el explorador")
    return made


def _jpeg(path: Path, w: int, h: int, seed: int = 0, orientation: int | None = None) -> None:
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), ((seed * 37) % 256, (seed * 91) % 256, (seed * 53) % 256))
    d = ImageDraw.Draw(im)
    # flecha «ARRIBA» dibujada en el sentido real de la escena para comprobar la orientación
    d.polygon([(w // 2, h // 8), (w // 2 - w // 8, h // 3), (w // 2 + w // 8, h // 3)], fill=(255, 255, 255))
    d.rectangle([w // 2 - w // 24, h // 3, w // 2 + w // 24, h * 3 // 4], fill=(255, 255, 255))
    d.rectangle([0, 0, w // 10, h // 10], fill=(255, 0, 0))  # esquina superior izquierda roja
    kw = {"quality": 92}
    if orientation:
        ex = Image.Exif()
        ex[0x0112] = orientation
        kw["exif"] = ex.tobytes()
    im.save(path, **kw)


def make_photos(out: Path, big: bool) -> list[dict]:
    from PIL import Image
    made = []
    f = out / "fotos"
    f.mkdir(parents=True, exist_ok=True)
    # la imagen guardada está «tumbada» de forma que, aplicando la orientación EXIF, la flecha apunta arriba
    inverse = {1: None, 2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180,
               4: Image.Transpose.FLIP_TOP_BOTTOM, 5: Image.Transpose.TRANSPOSE, 6: Image.Transpose.ROTATE_90,
               7: Image.Transpose.TRANSVERSE, 8: Image.Transpose.ROTATE_270}
    for o in range(1, 9):
        p = f / f"exif_orientacion_{o}.jpg"
        tmp = f / "_tmp.jpg"
        _jpeg(tmp, 600, 400, o)
        im = Image.open(tmp)
        t = inverse[o]
        if t is not None:
            im = im.transpose(t)
        ex = Image.Exif()
        ex[0x0112] = o
        im.save(p, quality=92, exif=ex.tobytes())
        tmp.unlink()
        made.append({"archivo": f"fotos/{p.name}", "caso": f"orientación EXIF {o}: vista correcta = flecha arriba"})
    _jpeg(f / "IMG_0123 vertical.jpg", 900, 1600, 5)
    made.append({"archivo": "fotos/IMG_0123 vertical.jpg", "caso": "foto vertical"})
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
        Image.open(f / "exif_orientacion_1.jpg").save(f / "movil.heic", quality=90)
        made.append({"archivo": "fotos/movil.heic", "caso": "HEIC"})
    except Exception as e:  # noqa: BLE001
        made.append({"archivo": "fotos/movil.heic", "caso": f"NO GENERADO ({e})"})
    if big:
        _jpeg(f / "grande_48MP.jpg", 8000, 6000, 9)
        made.append({"archivo": "fotos/grande_48MP.jpg", "caso": "foto de 48 MP (vista reducida)"})
    usb = out / "extraible_simulado"
    usb.mkdir(exist_ok=True)
    _jpeg(usb / "foto_usb.jpg", 640, 480, 3)
    made.append({"archivo": "extraible_simulado/foto_usb.jpg", "caso": "medio extraíble: retirar la carpeta"})
    return made


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("destino")
    ap.add_argument("--grande", action="store_true", help="incluir una foto de 48 MP")
    ap.add_argument("--muchos", type=int, default=0, help="crear una lista grande mixta de N entradas")
    a = ap.parse_args(argv)
    out = Path(a.destino)
    if out.exists() and any(out.iterdir()) and not (out / "banco.json").exists():
        print(f"La carpeta {out} no está vacía y no es un banco anterior: no se toca.", file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True)
    made = make_videos(out, a.muchos) + make_photos(out, a.grande)
    (out / "banco.json").write_text(json.dumps({"version": 1, "archivos": made}, ensure_ascii=False, indent=1),
                                    encoding="utf-8")
    print(f"{len(made)} casos en {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
