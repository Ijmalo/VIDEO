"""Genera los iconos de la aplicación a partir de packaging/icon/icono.svg.

Uso: python scripts/make_icons.py   (necesita cairosvg y Pillow; los archivos generados se guardan
en el repositorio, así que para compilar no hace falta ejecutarlo)."""
from io import BytesIO
from pathlib import Path

import cairosvg
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SVG = ROOT / "packaging" / "icon" / "icono.svg"
OUT = ROOT / "packaging" / "icon"


def render(size: int) -> Image.Image:
    png = cairosvg.svg2png(url=str(SVG), output_width=size, output_height=size)
    return Image.open(BytesIO(png)).convert("RGBA")


def main():
    big = render(1024)
    big.save(OUT / "icono_1024.png")
    # Windows: el fondo del icono ocupa todo el cuadro (como los iconos de Windows 11).
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    imgs = [render(s * 1024 // 824).crop(((s * 1024 // 824 - s) // 2, (s * 1024 // 824 - s) // 2,
                                         (s * 1024 // 824 - s) // 2 + s, (s * 1024 // 824 - s) // 2 + s))
            for s in sizes]
    imgs[-1].save(OUT / "icono.ico", format="ICO", sizes=[(s, s) for s in sizes], append_images=imgs[:-1])
    # macOS: con el margen de la rejilla de Apple.
    big.save(OUT / "icono.icns", format="ICNS",
             append_images=[render(s) for s in (16, 32, 64, 128, 256, 512)])
    # icono de la ventana
    render(256).save(ROOT / "visorpericial" / "icons" / "app.png")
    print("ok")


if __name__ == "__main__":
    main()
