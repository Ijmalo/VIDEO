"""0.13.1: la versión de Windows vuelve a incluir ExifTool (exiftool.org dejó de servir el ZIP; ahora en
SourceForge) y el fallo, si vuelve a ocurrir, se ve en el resumen de GitHub Actions."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = (ROOT / "scripts" / "fetch_tools_windows.ps1").read_text(encoding="utf-8")


def _exiftool_block() -> str:
    i = SCRIPT.index("# --- exiftool")
    return SCRIPT[i:]


def test_exiftool_downloaded_from_sourceforge_first():
    block = _exiftool_block()
    sf = block.find("https://sourceforge.net/projects/exiftool/files/exiftool-${ver}_64.zip/download")
    old = block.find("https://exiftool.org/exiftool-${ver}_64.zip")
    assert sf != -1, "falta la descarga de SourceForge"
    assert old == -1 or sf < old, "SourceForge debe probarse antes que exiftool.org (que da 404)"


def test_exiftool_download_checked_as_zip():
    # SourceForge puede devolver una página web: se comprueba la firma «PK» del ZIP antes de descomprimir
    block = _exiftool_block()
    assert re.search(r"0x50.*0x4B", block)
    assert block.index("0x4B") < block.index("Expand-Archive")


def test_exiftool_failure_is_visible_in_ci():
    assert "::warning" in _exiftool_block()


def test_version_0131_everywhere():
    from visorpericial import APP_VERSION
    from visorpericial import help as H
    assert APP_VERSION == "0.13.1" == H.NOVEDADES_VERSION
    assert '"CFBundleShortVersionString": "0.13.1"' in (ROOT / "packaging" / "visorpericial.spec").read_text(
        encoding="utf-8")
    assert "0.13.1" in (ROOT / "README.md").read_text(encoding="utf-8")
    leeme = (ROOT / "docs" / "LEEME.txt").read_text(encoding="utf-8")
    assert leeme.splitlines()[0].startswith("VISOR PERICIAL 0.13.1")
    assert "Novedades de la 0.13.1" in leeme
    novedades = next(b for t, _k, b in H.SECTIONS if t.startswith("Novedades"))
    assert "ExifTool" in novedades
