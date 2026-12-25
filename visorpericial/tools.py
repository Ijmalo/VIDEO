"""Ejecución de FFmpeg/ffprobe/exiftool como programas externos."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import threading
import time
from functools import lru_cache

from .paths import IS_WIN, find_exiftool, find_tool

NO_WINDOW = 0x08000000 if IS_WIN else 0  # CREATE_NO_WINDOW: sin ventanas de consola en Windows
BELOW_NORMAL = 0x00004000  # BELOW_NORMAL_PRIORITY_CLASS (Windows)


class ToolMissing(RuntimeError):
    pass


def ffmpeg() -> str:
    p = find_tool("ffmpeg")
    if not p:
        raise ToolMissing("No se encuentra ffmpeg")
    return p


def ffprobe() -> str:
    p = find_tool("ffprobe")
    if not p:
        raise ToolMissing("No se encuentra ffprobe")
    return p


# ---------------------------------------------------------------- procesos ligados a un trabajo
# Cada trabajo en segundo plano (jobs.Job) registra aquí, para su hilo, la función que dice si se ha
# cancelado y la lista de procesos que ha lanzado. Así, al cambiar de archivo, cancelar un trabajo
# detiene de verdad sus FFmpeg/ffprobe/exiftool en vez de dejarlos terminar inútilmente.
_LOCAL = threading.local()


class Cancelled(RuntimeError):
    pass


def bind_job(cancelled, procs: list, beat=None) -> None:
    _LOCAL.cancelled = cancelled
    _LOCAL.procs = procs
    _LOCAL.beat = beat


def unbind_job() -> None:
    _LOCAL.cancelled = None
    _LOCAL.procs = None
    _LOCAL.beat = None


def beat(watched: bool = True) -> None:
    """El trabajo de este hilo ha avanzado. Con `watched=False` deja de vigilarse (ver `Job.stalled`)."""
    fn = getattr(_LOCAL, "beat", None)
    if fn is not None:
        fn(watched)


def _track(proc: subprocess.Popen) -> None:
    procs = getattr(_LOCAL, "procs", None)
    if procs is not None:
        procs[:] = [p for p in procs if p.poll() is None]  # los ya terminados no se guardan (F-07)
        procs.append(proc)
        # si el trabajo ya estaba cancelado cuando se lanzó el proceso, se detiene enseguida
        c = getattr(_LOCAL, "cancelled", None)
        if c is not None and c():
            kill(proc)


def kill(proc: subprocess.Popen) -> None:
    try:
        if proc.poll() is None:
            proc.kill()
    except Exception:
        pass


def run(cmd: list[str], timeout: float | None = None, check: bool = True) -> subprocess.CompletedProcess:
    """Ejecuta y espera. Si el trabajo que lo llama se cancela, el proceso se detiene enseguida."""
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                            creationflags=NO_WINDOW)
    _track(proc)
    cancelled = getattr(_LOCAL, "cancelled", None)
    t_end = time.monotonic() + timeout if timeout else None
    try:
        if cancelled is None:
            out, err = proc.communicate(timeout=timeout)
        else:
            # se lee en un hilo para poder mirar la cancelación sin bloquear las tuberías
            box: dict = {}
            th = threading.Thread(target=lambda: box.update(r=proc.communicate()), daemon=True)
            th.start()
            while th.is_alive():
                th.join(0.05)
                if cancelled():
                    kill(proc)
                    th.join(5)
                    raise Cancelled("Operación cancelada")
                if t_end and time.monotonic() > t_end:
                    kill(proc)
                    th.join(5)
                    raise subprocess.TimeoutExpired(cmd, timeout)
            out, err = box.get("r", (b"", b""))
    except subprocess.TimeoutExpired:
        kill(proc)
        proc.communicate()
        raise
    res = subprocess.CompletedProcess(cmd, proc.returncode, out, err)
    if check and res.returncode != 0:
        err = res.stderr.decode("utf-8", "replace").strip().splitlines()
        raise RuntimeError("\n".join(err[-15:]) or f"Error ejecutando {cmd[0]}")
    return res


def popen(cmd: list[str], low: bool = False, **kw) -> subprocess.Popen:
    """`low`: prioridad baja, para trabajos de fondo. Si el procesador está libre van igual de rápido; si no, ceden el
    paso al vídeo que se está viendo."""
    kw.setdefault("stdin", subprocess.DEVNULL)
    kw.setdefault("creationflags", NO_WINDOW)
    if low and IS_WIN:
        kw["creationflags"] |= BELOW_NORMAL
    elif low and (nice := shutil.which("nice")):  # delante (no preexec_fn, que no es seguro con varios hilos)
        cmd = [nice, "-n", "10", *cmd]
    proc = subprocess.Popen(cmd, **kw)
    _track(proc)
    return proc


@lru_cache(maxsize=None)
def ffmpeg_version() -> str:
    try:
        out = run([ffmpeg(), "-hide_banner", "-version"]).stdout.decode("utf-8", "replace")
        m = re.search(r"ffmpeg version (\S+)", out)
        return m.group(1) if m else out.splitlines()[0]
    except Exception:
        return "desconocida"


@lru_cache(maxsize=None)
def exiftool_version() -> str | None:
    cmd = find_exiftool()
    if not cmd:
        return None
    try:
        return run(cmd + ["-ver"], timeout=30).stdout.decode().strip()
    except Exception:
        return None


def exiftool_json(path: str) -> dict | None:
    cmd = find_exiftool()
    if not cmd:
        return None
    try:
        res = run(cmd + ["-j", "-G1", "-a", "-s", "-charset", "filename=utf8", "-api", "largefilesupport=1", path],
                  timeout=120)
        data = json.loads(res.stdout.decode("utf-8", "replace"))
        return data[0] if data else None
    except Exception:
        return None


def python_info() -> str:
    return sys.version.split()[0]
