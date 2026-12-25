"""Datos que comparten varias partes de la ventana principal: filtros de archivos, velocidades y atajos."""
from __future__ import annotations

from .. import media
from ..paths import IS_MAC


def _patterns(exts) -> str:
    return " ".join("*" + e for e in sorted(exts))


VIDEO_FILTER = (f"Vídeos e imágenes ({_patterns(media.VIDEO_EXTS | media.IMAGE_EXTS)});;"
                f"Vídeos ({_patterns(media.VIDEO_EXTS)});;"
                f"Fotos e imágenes ({_patterns(media.IMAGE_EXTS)});;"
                "Todos los archivos (*)")
SPEEDS = [0.05, 0.1, 0.25, 0.5, 1.0, 1.5, 2.0, 4.0]
MAX_RECENT = 10
MOD = "Cmd" if IS_MAC else "Ctrl"
SHORTCUTS = [
    ("Reproducción", [("Espacio", "Reproducir / pausa"), ("← / →", "Fotograma anterior / siguiente"),
                      ("Mayús + ← / →", "Salto grande atrás / adelante (10 fotogramas; se cambia en Reproducir)"),
                      (f"{MOD} + ← / →", "Fotograma clave anterior / siguiente"),
                      ("↑ / ↓", "1 segundo adelante / atrás"), ("Inicio / Fin", "Primer / último fotograma"),
                      ("Alt + Re Pág / Av Pág", "Cambio de escena anterior / siguiente"),
                      (f"{MOD}+G", "Ir a un fotograma"), (f"{MOD}+Mayús+G", "Ir a un tiempo (o clic en el tiempo)"),
                      ("M", "Silenciar"),
                      ("J / K / L", "Atrás / pausa / adelante (cada pulsación dobla la velocidad; con K pulsada, "
                                    "fotograma a fotograma)"),
                      (f"{MOD}+L", "Repetir el tramo en bucle"),
                      ("R", "Repetir los últimos segundos y volver al punto"),
                      ("Mantener S", "Cámara lenta mientras se mantiene pulsada"),
                      (f"{MOD}+R", "Reproducir hacia atrás / parar")]),
    ("Marcadores y medición", [("N", "Añadir marcador temporal"), (". / ,", "Marcador siguiente / anterior"),
                               ("Retroceso", "Volver al punto anterior a un salto"),
                               ("A / B", "Marcar puntos de medición"),
                               (f"{MOD}+Alt+C", "Comparar original y ajustada"),
                               (f"{MOD}+Alt+I", "Histograma"),
                               (f"{MOD}+Alt+Z / {MOD}+Alt+Mayús+Z", "Deshacer / rehacer ajustes de imagen"),
                               (f"{MOD}+Alt+2", "Comparar cámaras sincronizadas")]),
    ("Vista", [("F", "Pantalla completa"), ("Esc", "Salir de pantalla completa"),
               ("Rueda", "Ampliar hacia el puntero"), ("Arrastrar", "Mover la imagen ampliada"),
               ("Mayús + arrastrar", "Ampliar una zona"), ("Doble clic", "Ver la imagen completa"),
               ("+ / − / 0", "Ampliar / reducir / ver todo"),
               ("P", "Mostrar / ocultar el panel lateral"),
               ("H", "Ocultar / mostrar los dos paneles, para ver la imagen más grande"),
               ("Z", "Lupa de píxeles reales"), ("Alt + rueda", "Aumento de la lupa"),
               (f"{MOD} + rueda en la línea de tiempo", "Ampliar la línea de tiempo")]),
    ("Trackpad del portátil", [("Pellizcar", "Ampliar / reducir hacia los dedos (imagen y línea de tiempo)"),
                               ("Dos dedos arriba / abajo", "Ampliar / reducir (como la rueda)"),
                               ("Dos dedos a izquierda / derecha", "Fotograma siguiente / anterior (o foto)"),
                               ("Dos dedos en la línea de tiempo", "Desplazar la línea de tiempo ampliada"),
                               ("Doble toque con dos dedos (Mac)", "Ampliar ahí / ver todo"),
                               ("Alt + dos dedos con la lupa", "Aumento de la lupa")]),
    ("Tramo y archivo", [("I / O", "Marcar entrada / salida"), (f"{MOD}+O", "Abrir"),
                         (f"{MOD}+I", "Ficha técnica"), (f"{MOD}+E", "Exportar fotograma"),
                         (f"{MOD}+Alt+E", "Exportar fotograma como el anterior (mismas opciones y carpeta)"),
                         ("Botón derecho en la línea de tiempo", "Marcar inicio o final, recortar, exportar"),
                         (f"{MOD}+K", "Recortar sin pérdida"), (f"{MOD}+Mayús+E", "Anotar la imagen (flechas, textos, ocultaciones)"),
                         (f"Re Pág / Av Pág o {MOD}+Mayús+← / →", "Archivo anterior / siguiente de la lista"),
                         (f"{MOD}+Mayús+P", "Buscar cualquier comando"), (f"{MOD}+Alt+T", "Centro de tareas"),
                         (f"{MOD}+Alt+K", "Gestor de casos"), ("?", "Esta lista de atajos"),
                         ("F1", "Ayuda de la aplicación (con buscador)")]),
    ("Pestañas", [(f"{MOD}+T", "Abrir en una pestaña nueva"), (f"{MOD}+W", "Cerrar la pestaña"),
                  (f"{MOD}+Alt+P", "Fijar la pestaña"),
                  ("Ctrl+Tab / Ctrl+Mayús+Tab", "Pestaña siguiente / anterior")]),
    ("Audio y capítulos", [(f"{MOD} + ↑ / ↓", "Subir / bajar volumen"),
                           ("Mayús + Re Pág / Av Pág", "Capítulo anterior / siguiente")]),
]
