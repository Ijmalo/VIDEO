"""Sistema de diseño: colores, tamaños, iconos SVG (Lucide) y hoja de estilos.

Solo tres tamaños de control: 32 px (normal), 40 px (reproducir) y 24 px (secundario).
Espaciado en múltiplos de 4 px. Un único color de acento."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer

ICON_DIR = Path(__file__).resolve().parent.parent / "icons"

CTRL = 32
PLAY = 40
SMALL = 24
ICON = 18

FONT_S, FONT_M, FONT_L = 12, 13, 15

THEMES = {
    "oscuro": {
        "bg": "#1e2027", "panel": "#25282f", "panel2": "#2e323b", "border": "#3a3f4a", "hover": "#373c47",
        "text": "#e6e8ec", "muted": "#9099a8", "accent": "#2f7cf6", "accent_hover": "#4a8ff8",
        "video_bg": "#000000", "ok": "#22a559", "warn": "#e0a100", "alert": "#e04848", "range": "#f5a524",
    },
    "claro": {
        "bg": "#f4f5f7", "panel": "#ffffff", "panel2": "#eceef2", "border": "#d5d9e0", "hover": "#e3e6ec",
        "text": "#1d2129", "muted": "#5f6878", "accent": "#1f6feb", "accent_hover": "#3b82f6",
        "video_bg": "#111111", "ok": "#1a8a49", "warn": "#b98300", "alert": "#c93636", "range": "#e08e0b",
    },
}

_current = {"name": "oscuro"}


def colors() -> dict:
    return THEMES[_current["name"]]


def current_theme() -> str:
    return _current["name"]


@lru_cache(maxsize=512)
def _pixmap(name: str, color: str, px: int) -> QPixmap:
    svg = (ICON_DIR / f"{name}.svg").read_text(encoding="utf-8").replace("currentColor", color)
    r = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pm = QPixmap(px, px)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    r.render(p, QRectF(0, 0, px, px))
    p.end()
    return pm


def icon(name: str, color: str | None = None, size: int = ICON) -> QIcon:
    c = colors()
    col = color or c["text"]
    ic = QIcon()
    for scale in (1, 2):
        pm = _pixmap(name, col, size * scale)
        pm.setDevicePixelRatio(scale)
        ic.addPixmap(pm, QIcon.Normal)
        dpm = _pixmap(name, "#ffffff" if col.lower() == "#ffffff" else c["border"], size * scale)
        dpm.setDevicePixelRatio(scale)
        ic.addPixmap(dpm, QIcon.Disabled)
    return ic


def mono_font(size: int = FONT_M) -> QFont:
    f = QFont()
    f.setFamilies(["SF Mono", "Menlo", "Consolas", "DejaVu Sans Mono", "monospace"])
    f.setStyleHint(QFont.Monospace)
    f.setPointSize(size)
    return f


def stylesheet() -> str:
    c = colors()
    return f"""
    QMainWindow, QDialog {{ background: {c['bg']}; }}
    QWidget {{ color: {c['text']}; font-size: {FONT_M}pt; }}
    QToolTip {{ background: {c['panel2']}; color: {c['text']}; border: 1px solid {c['border']}; padding: 4px; }}
    QToolBar {{ background: {c['panel']}; border: none; border-bottom: 1px solid {c['border']}; padding: 4px 8px;
               spacing: 4px; }}
    QToolBar::separator {{ background: {c['border']}; width: 1px; margin: 6px 6px; }}
    QToolButton {{ min-height: {CTRL}px; max-height: {CTRL}px; padding: 0 8px; border: none; border-radius: 6px;
                  background: transparent; }}
    QToolButton:hover {{ background: {c['hover']}; }}
    QToolButton:pressed, QToolButton:checked {{ background: {c['panel2']}; }}
    QToolButton:disabled {{ color: {c['muted']}; }}
    QToolButton::menu-indicator {{ image: none; width: 0; }}
    QToolButton[popupMode="1"] {{ padding-right: 20px; }}
    QToolButton::menu-button {{ border: none; width: 16px; border-left: 1px solid {c['border']}; }}
    QToolButton::menu-arrow {{ width: 8px; height: 8px; }}
    QToolButton#primary {{ background: {c['accent']}; color: white; font-weight: 600; }}
    QToolButton#primary:hover {{ background: {c['accent_hover']}; }}
    QToolButton#primary:disabled {{ background: {c['panel2']}; color: {c['muted']}; }}
    QToolButton#icon {{ min-width: {CTRL}px; max-width: {CTRL}px; padding: 0; }}
    QToolButton#play {{ min-width: {PLAY}px; max-width: {PLAY}px; min-height: {PLAY}px; max-height: {PLAY}px;
                       border-radius: {PLAY // 2}px; background: {c['accent']}; padding: 0; }}
    QToolButton#play:hover {{ background: {c['accent_hover']}; }}
    QToolButton#play:disabled {{ background: {c['panel2']}; }}
    QToolButton#small {{ min-height: {SMALL}px; max-height: {SMALL}px; min-width: {SMALL}px; padding: 0 4px;
                        border-radius: 4px; }}
    QPushButton {{ min-height: {CTRL}px; padding: 0 12px; border: 1px solid {c['border']}; border-radius: 6px;
                  background: {c['panel2']}; }}
    QPushButton:hover {{ background: {c['hover']}; }}
    QPushButton:default {{ border-color: {c['accent']}; }}
    QPushButton#primary {{ background: {c['accent']}; color: white; border: none; font-weight: 600; }}
    QPushButton#primary:hover {{ background: {c['accent_hover']}; }}
    QPushButton#primary:disabled {{ background: {c['panel2']}; color: {c['muted']}; }}
    QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit {{ min-height: {SMALL + 4}px; padding: 0 6px;
        border: 1px solid {c['border']}; border-radius: 6px; background: {c['panel2']}; }}
    QComboBox:hover, QSpinBox:hover, QLineEdit:hover {{ border-color: {c['muted']}; }}
    QSpinBox#frame {{ min-width: 72px; }}
    QMenu {{ background: {c['panel']}; border: 1px solid {c['border']}; padding: 4px; }}
    QMenu::item {{ padding: 6px 24px 6px 12px; border-radius: 4px; }}
    QMenu::item:selected {{ background: {c['hover']}; }}
    QMenu::separator {{ height: 1px; background: {c['border']}; margin: 4px 8px; }}
    QMenu::icon {{ padding-left: 8px; }}
    QTabWidget::pane {{ border: none; }}
    QWidget#docTabsRow {{ background: {c['panel']}; border-bottom: 1px solid {c['border']}; min-height: 32px; }}
    QTabBar::tab {{ padding: 6px 12px; border: none; border-bottom: 2px solid transparent; color: {c['muted']}; }}
    QTabBar::tab:selected {{ color: {c['text']}; border-bottom-color: {c['accent']}; }}
    QTabBar::tab:hover {{ color: {c['text']}; }}
    QSlider::groove:horizontal {{ height: 4px; background: {c['border']}; border-radius: 2px; }}
    QSlider::sub-page:horizontal {{ background: {c['accent']}; border-radius: 2px; }}
    QSlider::handle:horizontal {{ width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; background: {c['text']}; }}
    QProgressBar {{ border: none; background: {c['panel2']}; border-radius: 3px; text-align: center;
                   max-height: 6px; font-size: 1px; }}
    QProgressBar::chunk {{ background: {c['accent']}; border-radius: 3px; }}
    QStatusBar {{ background: {c['panel']}; border-top: 1px solid {c['border']}; color: {c['muted']}; }}
    QStatusBar QLabel {{ color: {c['muted']}; font-size: {FONT_S}pt; }}
    QLabel#muted {{ color: {c['muted']}; font-size: {FONT_S}pt; }}
    QLabel#section {{ color: {c['muted']}; font-size: {FONT_S}pt; font-weight: 600; text-transform: uppercase; }}
    QLabel#chip {{ background: {c['panel2']}; border-radius: 6px; padding: 0 8px; min-height: {SMALL + 4}px; }}
    QLabel#chipWarn {{ background: {c['warn']}; color: black; border-radius: 6px; padding: 0 8px;
                      min-height: {SMALL + 4}px; font-weight: 600; }}
    QWidget#panel {{ background: {c['panel']}; }}
    QWidget#transport {{ background: {c['panel']}; border-top: 1px solid {c['border']}; }}
    QDockWidget {{ titlebar-close-icon: none; }}
    QDockWidget::title {{ padding: 0; }}
    QTableWidget, QListWidget, QPlainTextEdit {{ background: {c['panel']}; alternate-background-color: {c['panel2']};
        border: 1px solid {c['border']}; border-radius: 6px; gridline-color: {c['border']}; }}
    QHeaderView::section {{ background: {c['panel2']}; border: none; padding: 4px 6px; color: {c['muted']}; }}
    QCheckBox {{ spacing: 8px; }}
    QFrame#toast {{ background: {c['panel2']}; border: 1px solid {c['border']}; border-radius: 8px; }}
    QWidget#welcome, QWidget#videoArea {{ background: {c['video_bg']}; }}
    QFrame#card {{ background: {c['panel']}; border: 1px solid {c['border']}; border-radius: 12px; }}
    QLabel#hud {{ background: rgba(0,0,0,150); color: white; border-radius: 6px; padding: 4px 8px; }}
    """


def apply_theme(app, name: str = "oscuro") -> None:
    _current["name"] = name if name in THEMES else "oscuro"
    _pixmap.cache_clear()
    c = colors()
    pal = QPalette()
    for role, col in ((QPalette.Window, c["bg"]), (QPalette.WindowText, c["text"]), (QPalette.Base, c["panel"]),
                      (QPalette.AlternateBase, c["panel2"]), (QPalette.Text, c["text"]), (QPalette.Button, c["panel2"]),
                      (QPalette.ButtonText, c["text"]), (QPalette.Highlight, c["accent"]),
                      (QPalette.HighlightedText, "#ffffff"), (QPalette.ToolTipBase, c["panel2"]),
                      (QPalette.ToolTipText, c["text"]), (QPalette.PlaceholderText, c["muted"])):
        pal.setColor(role, QColor(col))
    for role in (QPalette.ButtonText, QPalette.Text, QPalette.WindowText):
        pal.setColor(QPalette.Disabled, role, QColor(c["muted"]))
    app.setPalette(pal)
    app.setStyleSheet(stylesheet())


def icon_size() -> QSize:
    return QSize(ICON, ICON)
