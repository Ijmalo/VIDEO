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


def test_version_same_everywhere():
    # La versión actual (no una fija: la prueba sigue valiendo al subirla) en los cuatro sitios de CLAUDE.md
    from visorpericial import APP_VERSION as V
    from visorpericial import help as H
    assert H.NOVEDADES_VERSION == V
    assert f'"CFBundleShortVersionString": "{V}"' in (ROOT / "packaging" / "visorpericial.spec").read_text(
        encoding="utf-8")
    assert f"prototipo {V}**" in (ROOT / "README.md").read_text(encoding="utf-8")
    leeme = (ROOT / "docs" / "LEEME.txt").read_text(encoding="utf-8")
    assert leeme.splitlines()[0].startswith(f"VISOR PERICIAL {V} ")
    assert f"Novedades de la {V}" in leeme
    leeme_o_ayuda = leeme + next(b for t, _k, b in H.SECTIONS if t.startswith("Novedades"))
    assert "ExifTool" in leeme_o_ayuda
