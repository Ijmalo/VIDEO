# Seguimiento del plan de desarrollo (rama `claude/plan-marcas`)

Base: 0.9.2, commit `4b3684a`. Plan: «Plan de desarrollo de Visor Pericial para Claude» (17-12-2026).
Decisiones de Lucas (17-12-2026): rama nueva; una sola compilación al final de todo; no parar entre
fases; Reportaje Fotográfico se consulta en GitHub (`Ijmalo/reportaje-fotografico-pmm`, versión 2.33.0,
solo lectura); rendimiento medido en los equipos de GitHub; modalidad Visualización por defecto, con
huella en segundo plano y baja prioridad y análisis completo solo bajo demanda; F5–F7 también, salvo
que comprometan el resto de la aplicación.

Leyenda: ✓ hecho · ✱ en curso · ○ pendiente · ⚠ limitación conocida.
Niveles de prueba: **[código]** pytest · **[simulada]** ventana real en Xvfb/offscreen ·
**[nativo]** ejecutable empaquetado en Mac/Windows.

## F0 · Base técnica y pruebas de partida ✓

- ✓ Inventario (abajo) y pruebas de partida: 129 pytest correctas, `--selftest` y auditoría de interfaz
  0.9.2 sin problemas (105 acciones).
- ✓ Banco sintético reproducible: `scripts/bench/make_corpus.py` (contador por fotograma, CFR con B,
  VFR con salto, PTS iguales, pistas roja/azul, inicio en 10 s, H.264 elemental, truncado, vertical,
  1080p, EXIF 1–8, HEIC, 48 MP, nombres raros, duplicados en carpetas, «extraíble» y lista de N).
- ✓ Medidor: `scripts/bench/measure.py` (arranque, primera imagen pintada fría/caliente, cambio de
  archivo, trabajos y procesos lanzados por archivo visitado, memoria del árbol de procesos, CPU en
  reposo). Sin rutas ni datos de expedientes en el informe.
- ✓ Medición de referencia 0.9.2 (`medicion_0.9.2_linux_xvfb.json`, Linux 4 CPU, GL por software).

### Inventario del entorno de desarrollo (nube)
Linux x86_64, 4 CPU, 16 GB, sin GPU (Mesa llvmpipe en Xvfb). Python 3.13, PySide6 6.12.1 (Qt 6.12),
libmpv 0.37, FFmpeg 6.1.1 (libx264, ffv1), Pillow 12, pillow-heif 1.9. Compilaciones nativas: GitHub
Actions (Windows) y el Mac de Lucas (Apple Silicon) por control remoto.

### Medición de referencia 0.9.2 (mediana · p95, ms)
| Operación | Resultado |
|---|---|
| Arranque hasta ventana | 913 |
| Primera imagen vídeo (frío) | 392 · 646 |
| Primera imagen foto (frío) | 280 · 2233 (48 MP) |
| Cambio de archivo, 3×100 archivos | 235 · 641 |
| Memoria tras 3 vueltas | 503 → 507 → 514 MiB |
| CPU en reposo (vídeo en pausa) | 13 % de la capacidad total (GL por software) |

**Trabajos lanzados al recorrer 300 archivos (cada uno visto < 1 s):** 300 sondeos, 300 huellas
completas, 297 análisis completos de cadencia, 297 tiras de miniaturas, 600 exiftool, 700 ffprobe,
297 ffmpeg. Es lo que F1 debe eliminar del camino de navegación.

## F1 · Abrir primero, analizar cuando corresponda ○
## F2 · Explorador mixto y lista ○
## F3 · Añadir marcas ○
## F4 · Editor completo y exportación verificable ○
## F5 · Búsqueda visual y navegación temporal ○
## F6 · Análisis, medición y expedientes ○
## F7 · Multicámara, ergonomía y validación ○
