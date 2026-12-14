"""Estado del archivo abierto, compartido entre la ventana principal y los diálogos."""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from .media import FrameAnalysis, FrameIndex


class MediaState(QObject):
    changed = Signal()
    hashProgress = Signal(float)
    analysisProgress = Signal(float)

    def __init__(self):
        super().__init__()
        self.reset()

    def reset(self):
        self.path: str | None = None
        self.view_path: str | None = None
        self.is_image = False
        self.info: dict | None = None
        self.index: FrameIndex = FrameIndex()
        self.analysis: FrameAnalysis | None = None
        self.analysis_error: str | None = None
        self.analysis_running = False
        self.hashes: dict | None = None
        self.exif: dict | None = None  # exiftool (grupo:etiqueta -> valor)
        self.exif_basic: dict | None = None  # Pillow
        self.opened_at: str | None = None
        self.gps: dict | None = None  # ubicación (geo.locate)
        self.view_full: tuple[int, int] | None = None  # tamaño real si la vista es una copia reducida

    @property
    def sha256(self) -> str | None:
        return self.hashes.get("sha256") if self.hashes else None
