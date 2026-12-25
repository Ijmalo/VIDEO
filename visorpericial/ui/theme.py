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
DENSITY = "normal"


def set_density(name: str) -> None:
    """Densidad de la interfaz (compacta, normal o ampliada): tamaños de controles, iconos y letra.
    Se aplica antes de construir la ventana."""
    global CTRL, PLAY, SMALL, ICON, FONT_S, FONT_M, FONT_L, DENSITY
    f = {"compacta": 0.85, "ampliada": 1.2}.get(name, 1.0)
    DENSITY = name if f != 1.0 else "normal"
    CTRL, PLAY, SMALL, ICON = round(32 * f), round(40 * f), round(24 * f), round(18 * f)
    FONT_S, FONT_M, FONT_L = round(12 * f), round(13 * f), round(15 * f)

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
    # En todos los temas la zona del vídeo es negra o gris neutro: un marco de color alrededor cambia
    # cómo se perciben los colores de la imagen.
    "grafito": {
        "bg": "#161617", "panel": "#1e1e20", "panel2": "#29292c", "border": "#36363a", "hover": "#303034",
        "text": "#e6e6e8", "muted": "#8e8e93", "accent": "#d9772b", "accent_hover": "#e58a42",
        "video_bg": "#000000", "ok": "#2fa866", "warn": "#e0a100", "alert": "#e05252", "range": "#f2b544",
    },
    "medianoche": {
        "bg": "#0e1522", "panel": "#131c2c", "panel2": "#1a2537", "border": "#26344d", "hover": "#202d44",
        "text": "#dfe6f3", "muted": "#8796b0", "accent": "#3d7eff", "accent_hover": "#5c93ff",
        "video_bg": "#000000", "ok": "#26b06a", "warn": "#e3a72a", "alert": "#ef5a5a", "range": "#f5a524",
    },
    "pastel": {
        "bg": "#f5f0f7", "panel": "#fdfafe", "panel2": "#efe6f2", "border": "#ddd0e2", "hover": "#e9ddee",
        "text": "#372f44", "muted": "#776b85", "accent": "#7a66d4", "accent_hover": "#8b79dc",
        "video_bg": "#141414", "ok": "#3f9873", "warn": "#b98a1f", "alert": "#c8566a", "range": "#e3964f",
    },
    "nordico": {
        "bg": "#eceff4", "panel": "#f8f9fb", "panel2": "#e3e8ef", "border": "#cfd6e1", "hover": "#dbe2eb",
        "text": "#2e3440", "muted": "#5b6779", "accent": "#4c6f9c", "accent_hover": "#5d80ad",
        "video_bg": "#121212", "ok": "#4b8b5f", "warn": "#b0861c", "alert": "#b54a55", "range": "#d08770",
    },
    "arena": {
        "bg": "#f2ede5", "panel": "#fbf8f3", "panel2": "#ebe4d8", "border": "#dad0c0", "hover": "#e4dacb",
        "text": "#3a3128", "muted": "#776a5b", "accent": "#a95c27", "accent_hover": "#bb6e38",
        "video_bg": "#121212", "ok": "#4f8a3f", "warn": "#b07d12", "alert": "#b8473d", "range": "#d9892f",
    },
    "alto_contraste": {
        "bg": "#000000", "panel": "#000000", "panel2": "#1c1c1c", "border": "#ffffff", "hover": "#333333",
        "text": "#ffffff", "muted": "#e6e6e6", "accent": "#0a5cff", "accent_hover": "#3d7dff",
        "video_bg": "#000000", "ok": "#00d26a", "warn": "#ffd400", "alert": "#ff4040", "range": "#ffd400",
    },
}

THEME_LABELS = {"oscuro": "Oscuro", "claro": "Claro", "grafito": "Grafito (gris neutro)",
                "medianoche": "Medianoche (azul marino)", "pastel": "Pastel", "nordico": "Nórdico (frío claro)",
                "arena": "Arena (cálido claro)", "alto_contraste": "Alto contraste"}

_current = {"name": "oscuro"}


def colors() -> dict:
    return THEMES[_current["name"]]


def current_theme() -> str:
    return _current["name"]


@lru_cache(maxsize=256)
def _svg(name: str) -> str:
    """Cada dibujo se lee del disco una sola vez, aunque se pinte en varios colores y tamaños (0.16.2)."""
    return (ICON_DIR / f"{name}.svg").read_text(encoding="utf-8")


@lru_cache(maxsize=512)
def _pixmap(name: str, color: str, px: int) -> QPixmap:
    svg = _svg(name).replace("currentColor", color)
    r = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pm = QPixmap(px, px)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    r.render(p, QRectF(0, 0, px, px))
    p.end()
    return pm


# cacheKey de cada icono creado → (nombre, color pedido, tamaño pedido): permite volver a dibujarlo con otro tema
_made: dict[int, tuple] = {}


def icon(name: str, color: str | None = None, size: int | None = None) -> QIcon:
    return _icon(name, color, size, ICON, current_theme())


@lru_cache(maxsize=512)
def _icon(name: str, color: str | None, size: int | None, default: int, _theme: str) -> QIcon:
    ic = _draw_icon(name, color, size)
    _made[ic.cacheKey()] = (name, color, size)
    return ic


def alive(objects):
    """Los objetos que siguen existiendo. Qt crea y destruye por su cuenta botones internos (títulos de paneles,
    flechas de pestañas…), y tocar uno ya destruido corta con un error lo que se estuviera haciendo (0.13.5)."""
    import shiboken6
    for o in objects:
        if shiboken6.isValid(o):
            yield o


def refresh_icons(root) -> None:
    """Vuelve a dibujar con el tema y la densidad actuales todos los iconos de `icon()` que haya en `root`:
    botones, menús y pestañas (0.13.4: al pasar a un tema claro varios seguían con el color del oscuro)."""
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import QAbstractButton, QTabBar

    def new(ic: QIcon) -> QIcon | None:
        made = _made.get(ic.cacheKey()) if not ic.isNull() else None
        return icon(*made) if made else None
    for w in alive(root.findChildren(QAbstractButton) + root.findChildren(QAction)):
        ic = new(w.icon())
        if ic is not None:
            w.setIcon(ic)
    for bar in root.findChildren(QTabBar):
        for i in range(bar.count()):
            ic = new(bar.tabIcon(i))
            if ic is not None:
                bar.setTabIcon(i, ic)


def _draw_icon(name: str, color: str | None = None, size: int | None = None) -> QIcon:
    # el tamaño por defecto se lee al llamar: con «size=ICON» se quedaba el de la densidad al importar (F-12)
    size = ICON if size is None else size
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


# Letras que solo trae cada sistema. Pedir una que no está obliga a Qt a repasar todas las instaladas (0,4 s del
# arranque en Windows por buscar «SF Mono» y «Menlo»; 0.16.2).
_FONTS_OF = {"darwin": {"Menlo", "Helvetica Neue"}, "win32": {"Consolas", "Segoe UI"},
             "linux": {"DejaVu Sans Mono", "DejaVu Sans", "Liberation Mono", "monospace", "sans-serif"}}


def families(*names: str) -> list[str]:
    """De esas letras, en su orden, las que puede haber en este sistema (las comunes, como Arial, siempre)."""
    import sys
    others = set().union(*(v for k, v in _FONTS_OF.items() if k != sys.platform))
    return [n for n in names if n not in others] or list(names)


def mono_font(size: int | None = None) -> QFont:
    size = FONT_M if size is None else size
    f = QFont()
    f.setFamilies(families("Menlo", "Consolas", "DejaVu Sans Mono", "monospace"))
    f.setStyleHint(QFont.Monospace)
    f.setPixelSize(size)  # en píxeles: igual en Windows y en Mac (los puntos son un 33 % mayores en Windows)
    return f


def _qss_image(name: str, color: str, px: int) -> str:
    """Ruta (con barras «/») de un PNG del icono para usarlo en la hoja de estilo (casillas, desplegables).
    Se guarda en una carpeta temporal propia de esta ejecución; PNG y no SVG para no depender del complemento
    de imágenes SVG en las versiones empaquetadas."""
    import os
    import tempfile
    d = Path(tempfile.gettempdir()) / f"visorpericial_qss_{os.getpid()}"
    if not d.exists():
        import atexit
        import shutil
        d.mkdir()
        atexit.register(shutil.rmtree, d, True)
    f = d / f"{name}_{color.lstrip('#')}_{px}.png"
    if not f.exists():
        _pixmap(name, color, px).save(str(f), "PNG")
    return f.as_posix()


def stylesheet() -> str:
    c = colors()
    try:
        check = _qss_image("check", "#ffffff", 28)
        down = _qss_image("chevron-down", c["muted"], 24)
        up = _qss_image("chevron-up", c["muted"], 24)
    except OSError:
        check = down = up = ""
    img = (lambda path: f"image: url(\"{path}\");" if path else "")
    return f"""
    QMainWindow, QDialog {{ background: {c['bg']}; }}
    QWidget {{ color: {c['text']}; font-size: {FONT_M}px; }}
    QToolTip {{ background: {c['panel2']}; color: {c['text']}; border: 1px solid {c['border']}; padding: 4px; }}
    QToolBar {{ background: {c['panel']}; border: none; border-bottom: 1px solid {c['border']}; padding: 4px 8px;
               spacing: 4px; }}
    QToolBar::separator {{ background: {c['border']}; width: 1px; margin: 6px 6px; }}
    QToolButton {{ min-height: {CTRL}px; max-height: {CTRL}px; padding: 0 6px; border: 2px solid transparent;
                  border-radius: 6px; background: transparent; }}
    QToolButton:hover {{ background: {c['hover']}; }}
    QToolButton:pressed, QToolButton:checked {{ background: {c['panel2']}; }}
    QToolButton:disabled {{ color: {c['muted']}; }}
    QToolButton:focus {{ border-color: {c['accent']}; }}
    QToolButton::menu-indicator {{ image: none; width: 0; }}
    QToolButton[popupMode="1"] {{ padding-right: 20px; }}
    QToolButton::menu-button {{ border: none; width: 16px; border-left: 1px solid {c['border']}; }}
    QToolButton::menu-arrow {{ width: 8px; height: 8px; }}
    QToolButton#primary {{ background: {c['accent']}; color: white; font-weight: 600; }}
    QToolButton#primary:hover {{ background: {c['accent_hover']}; }}
    QToolButton#primary:disabled {{ background: {c['panel2']}; color: {c['muted']}; }}
    QToolButton#qt_toolbar_ext_button {{ min-width: 16px; padding: 0; border: none; background: {c['panel2']}; }}
    QToolButton#icon {{ min-width: {CTRL}px; max-width: {CTRL}px; padding: 0; }}
    QToolButton#play {{ min-width: {PLAY}px; max-width: {PLAY}px; min-height: {PLAY}px; max-height: {PLAY}px;
                       border-radius: {PLAY // 2}px; background: {c['accent']}; padding: 0; }}
    QToolButton#play:hover {{ background: {c['accent_hover']}; }}
    QToolButton#play:disabled {{ background: {c['panel2']}; }}
    QToolButton#play:focus, QToolButton#primary:focus {{ border-color: {c['text']}; }}
    QToolButton#small {{ min-height: {SMALL}px; max-height: {SMALL}px; min-width: {SMALL}px; padding: 0 2px;
                        border-radius: 4px; }}
    QToolBar QToolButton:checked {{ background: {c['panel2']}; border-color: {c['accent']}; }}
    QWidget#modeSeg {{ border: 1px solid {c['border']}; border-radius: 8px; }}
    QToolButton#modeBtn {{ border: 2px solid transparent; border-radius: 7px; padding: 0 10px; }}
    QToolButton#modeBtn:checked {{ background: {c['accent']}; color: white; font-weight: 600;
                                  border-color: {c['accent']}; }}
    QToolButton#modeBtn:focus {{ border-color: {c['text']}; }}
    QLabel#readout {{ background: {c['panel2']}; border-radius: 5px; padding: 2px 8px; }}
    QPushButton {{ min-height: {CTRL}px; padding: 0 12px; border: 1px solid {c['border']}; border-radius: 6px;
                  background: {c['panel2']}; }}
    QPushButton:hover {{ background: {c['hover']}; }}
    QPushButton:disabled {{ color: {c['muted']}; background: transparent; }}
    QWidget#panel QPushButton {{ padding: 0 6px; }}
    QPushButton:default {{ border-color: {c['accent']}; }}
    QPushButton#primary {{ background: {c['accent']}; color: white; border: none; font-weight: 600; }}
    QPushButton#primary:hover {{ background: {c['accent_hover']}; }}
    QPushButton#primary:disabled {{ background: {c['panel2']}; color: {c['muted']}; }}
    QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit {{ min-height: {SMALL + 4}px; padding: 0 6px;
        border: 1px solid {c['border']}; border-radius: 6px; background: {c['panel2']}; }}
    QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover, QLineEdit:hover {{ border-color: {c['muted']}; }}
    QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QLineEdit:focus {{ border-color: {c['accent']}; }}
    QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right; width: 20px;
        border: none; }}
    QComboBox::down-arrow {{ {img(down)} width: 12px; height: 12px; }}
    QComboBox::down-arrow:on {{ {img(up)} }}
    QComboBox QAbstractItemView {{ background: {c['panel']}; border: 1px solid {c['border']}; border-radius: 6px;
        padding: 4px; selection-background-color: {c['hover']}; selection-color: {c['text']}; outline: none; }}
    QSpinBox::up-button, QDoubleSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::down-button {{
        subcontrol-origin: border; width: 18px; border: none; background: transparent; }}
    QSpinBox::up-button, QDoubleSpinBox::up-button {{ subcontrol-position: top right; }}
    QSpinBox::down-button, QDoubleSpinBox::down-button {{ subcontrol-position: bottom right; }}
    QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover, QSpinBox::down-button:hover,
    QDoubleSpinBox::down-button:hover {{ background: {c['hover']}; border-radius: 4px; }}
    QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ {img(up)} width: 10px; height: 10px; }}
    QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ {img(down)} width: 10px; height: 10px; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
    QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: {c['border']}; border-radius: 3px; min-height: 28px; margin: 0 1px; }}
    QScrollBar::handle:horizontal {{ background: {c['border']}; border-radius: 3px; min-width: 28px; margin: 1px 0; }}
    QScrollBar::handle:hover {{ background: {c['muted']}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: none; background: none; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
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
    QStatusBar QLabel {{ color: {c['muted']}; font-size: {FONT_S}px; }}
    QStatusBar QLabel#appVersion {{ color: {c['text']}; font-weight: 600; }}
    QLabel#muted {{ color: {c['muted']}; font-size: {FONT_S}px; }}
    QLabel#section {{ color: {c['muted']}; font-size: {FONT_S}px; font-weight: 600; text-transform: uppercase; }}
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
    QCheckBox, QRadioButton {{ spacing: 8px; }}
    QCheckBox::indicator, QRadioButton::indicator, QListWidget::indicator {{ width: 14px; height: 14px; border: 1px solid {c['muted']};
        background: {c['panel2']}; }}
    QCheckBox::indicator, QListWidget::indicator {{ border-radius: 3px; }}
    QListWidget::indicator {{ width: 12px; height: 12px; }}
    QRadioButton::indicator {{ border-radius: 8px; }}
    QCheckBox::indicator:hover, QRadioButton::indicator:hover {{ border-color: {c['text']}; }}
    QCheckBox::indicator:checked, QListWidget::indicator:checked {{ background: {c['accent']}; border: 1px solid {c['accent']}; {img(check)} }}
    QRadioButton::indicator:checked {{ border: 1px solid {c['accent']};
        background: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5, stop:0 #ffffff, stop:0.38 #ffffff,
                                    stop:0.46 {c['accent']}, stop:1 {c['accent']}); }}
    QCheckBox::indicator:disabled, QRadioButton::indicator:disabled {{ border-color: {c['border']}; }}
    QFrame#toast {{ background: {c['panel2']}; border: 1px solid {c['border']}; border-radius: 13px; }}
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
