"""0.13.1: la versión de Windows vuelve a incluir ExifTool, y la versión es la misma en todas partes."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = (ROOT / "scripts" / "fetch_tools_windows.ps1").read_text(encoding="utf-8")


def test_exiftool_is_always_included():
    """Desde la 0.16.3 la descarga es fija y con huella (ver test_v0163_componentes): si falla, no se compila."""
    assert 'Get-Component "exiftool"' in SCRIPT and "try {" not in SCRIPT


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
