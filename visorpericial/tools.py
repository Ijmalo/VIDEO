"""Ejecución de FFmpeg/ffprobe/exiftool como programas externos."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from functools import lru_cache

from .paths import IS_WIN, find_exiftool, find_tool

NO_WINDOW = 0x08000000 if IS_WIN else 0  # CREATE_NO_WINDOW: sin ventanas de consola en Windows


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


def run(cmd: list[str], timeout: float | None = None, check: bool = True) -> subprocess.CompletedProcess:
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                         timeout=timeout, creationflags=NO_WINDOW)
    if check and res.returncode != 0:
        err = res.stderr.decode("utf-8", "replace").strip().splitlines()
        raise RuntimeError("\n".join(err[-15:]) or f"Error ejecutando {cmd[0]}")
    return res


def popen(cmd: list[str], **kw) -> subprocess.Popen:
    kw.setdefault("stdin", subprocess.DEVNULL)
    return subprocess.Popen(cmd, creationflags=NO_WINDOW, **kw)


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
