"""Visor Pericial: reproductor, analizador y conversor de vídeo para peritos."""

APP_NAME = "Visor Pericial"
APP_ID = "VisorPericial"
APP_VERSION = "0.17.1"
APP_AUTHOR = "10815.7 + IA"
# Rótulo que se ve siempre abajo a la izquierda de la ventana (petición de Lucas, 23-12-2026)
APP_SIGNATURE = f"Versión {APP_VERSION} · {APP_AUTHOR}"


def build_commit() -> str:
    """Commit exacto de esta versión: el que anota la compilación (visorpericial/_build.py) o, ejecutando desde
    el código fuente, el de git. Se muestra en Ayuda > Acerca de para identificar sin dudas lo que se usa."""
    try:
        from ._build import COMMIT  # type: ignore[import-not-found]
        return str(COMMIT)
    except Exception:
        pass
    try:
        import subprocess
        from pathlib import Path
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(Path(__file__).resolve().parent),
                             capture_output=True, text=True, timeout=3)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip() + " (código fuente)"
    except Exception:
        pass
    return "desconocido"
