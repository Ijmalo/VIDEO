"""Perfil de rendimiento: cuánta memoria y cuántos trabajos secundarios se permiten a la vez.

Los topes no incluyen la imagen activa ni el reproductor. «Automático» elige el perfil más conservador
compatible con el equipo y desactiva la precarga en unidades de red o extraíbles."""
from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

MiB = 1024 * 1024


@dataclass(frozen=True)
class Profile:
    key: str
    label: str
    cache_bytes: int  # miniaturas y tiras decodificadas, en conjunto
    secondary_jobs: int  # trabajos secundarios simultáneos
    prefetch: str  # "none" | "next" | "both"
    description: str
    players: int = 8  # reproductores (pestañas con su vídeo cargado) que se mantienen a la vez
    back_cache_inactive: int = 32 * MiB  # caché hacia atrás de mpv en pestañas que no se ven


PROFILES = {
    "economico": Profile("economico", "Económico", 32 * MiB, 1, "none",
                         "Para equipos con poca memoria: una tarea secundaria a la vez, sin precarga y 3 pestañas con "
                         "reproductor (las demás se recargan al volver).", players=3, back_cache_inactive=16 * MiB),
    "equilibrado": Profile("equilibrado", "Equilibrado", 96 * MiB, 2, "next",
                           "Dos tareas secundarias, precarga de los datos del archivo siguiente y 6 pestañas con "
                           "reproductor.", players=6),
    "alto": Profile("alto", "Alto rendimiento", 256 * MiB, 4, "both",
                    "Cuatro tareas secundarias, precarga del anterior y del siguiente y 8 pestañas con "
                    "reproductor.", players=8, back_cache_inactive=64 * MiB),
}
ORDER = ["auto", "economico", "equilibrado", "alto"]
LABELS = {"auto": "Automático", **{k: p.label for k, p in PROFILES.items()}}


@lru_cache(maxsize=1)
def total_ram() -> int | None:
    """Memoria física total en bytes (sin dependencias externas)."""
    try:
        if sys.platform == "darwin":
            out = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=5).stdout
            return int(out.strip())
        if os.name == "nt":
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = MS()
            m.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return int(m.ullTotalPhys)
        with open("/proc/meminfo") as f:
            for ln in f:
                if ln.startswith("MemTotal:"):
                    return int(ln.split()[1]) * 1024
    except Exception:
        pass
    return None


def auto_profile() -> Profile:
    ram = total_ram() or 8 * 1024 * MiB
    cpus = os.cpu_count() or 2
    if ram < 6 * 1024 * MiB or cpus <= 2:
        return PROFILES["economico"]
    if ram < 12 * 1024 * MiB or cpus <= 4:
        return PROFILES["equilibrado"]
    return PROFILES["alto"]


def resolve(key: str | None) -> Profile:
    return PROFILES.get(key or "auto") or auto_profile()


def is_slow_volume(path: str | None) -> bool:
    """¿Unidad de red o extraíble? (ahí no se precarga nada en modo automático)."""
    if not path:
        return False
    try:
        p = Path(path).resolve()
        if os.name == "nt":
            import ctypes
            root = p.anchor or str(p)[:3]
            if root.startswith("\\\\"):
                return True  # ruta de red \\servidor\recurso
            kind = ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(root))
            return kind in (2, 4)  # DRIVE_REMOVABLE, DRIVE_REMOTE
        parts = p.parts
        if sys.platform == "darwin":
            return len(parts) > 2 and parts[1] == "Volumes"
        return len(parts) > 1 and parts[1] in ("media", "mnt", "run") and not str(p).startswith("/run/user")
    except Exception:
        return False


def prefetch_for(profile_key: str | None, path: str | None) -> str:
    prof = resolve(profile_key)
    if (profile_key or "auto") == "auto" and is_slow_volume(path):
        return "none"
    return prof.prefetch
