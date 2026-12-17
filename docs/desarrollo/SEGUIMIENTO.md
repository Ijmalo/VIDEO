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
| Cambio de archivo, 3×100 archivos | 235 · 641 (ver nota en F1: medida con sesgo; 426 con la sonda directa) |
| Memoria tras 3 vueltas | 503 → 507 → 514 MiB |
| CPU en reposo (vídeo en pausa) | 13 % de la capacidad total (GL por software) |

**Trabajos lanzados al recorrer 300 archivos (cada uno visto < 1 s):** 300 sondeos, 300 huellas
completas, 297 análisis completos de cadencia, 297 tiras de miniaturas, 600 exiftool, 700 ffprobe,
297 ffmpeg. Es lo que F1 debe eliminar del camino de navegación.

## F1 · Abrir primero, analizar cuando corresponda ✓

- ✓ Dos decisiones independientes: **modalidad** (👁 Visualización por defecto / 🔬 Análisis; Ver ▸
  Modalidad, y qué usar al abrir el programa) y **procesamiento** (⚡ Rápido / ⚖ Pericial, ya existente).
- ✓ Planificador (`services/scheduler.py`): prioridades vista > explícita > fondo > oportunista, límite
  de trabajos secundarios según el perfil, tareas con espera cancelables y resultados de archivos ya
  abandonados descartados (generación por documento). Cancelar mata también los procesos hijos
  (`tools.run` cancelable, FFmpeg y ExifTool incluidos).
- ✓ En Visualización: al abrir solo sondeo y primera imagen; índice de paquetes a los 350 ms de
  permanencia, metadatos a 600 ms, tira a 1 s, huella SHA-256 a 2 s en baja prioridad; análisis de
  cadencia solo con «Analizar archivo» (Ctrl+Mayús+A) o al usar una función que lo necesita.
- ✓ Perfiles de rendimiento Económico / Equilibrado / Alto / Automático (según RAM): memoria de la tira,
  trabajos simultáneos y precarga. Detección de unidades lentas.
- ✓ Caché persistente de índices y análisis (`services/cache.py`) con huella de muestra (tamaño, fecha y
  3 × 256 KB) y versión de algoritmo; se invalida si cambia el archivo. Se puede desactivar y vaciar.
- ✓ Indicadores de estado: índice (Vista previa / provisional / Verificando / ✓ Verificado / ⏱ /
  ⚠), ajustes (Sin ajustes / Ajustada) y modalidad.
- ✓ La tira de miniaturas tiene presupuesto de memoria y nunca expulsa la visible.
- ✓ Bucle de refresco en reposo: no repinta ni recalcula si nada ha cambiado.

**Medición F1 (mismo banco y método, recorrido 3×100 en Visualización):** 0 huellas y 0 análisis para
archivos vistos menos de 1 s (antes 300 y 297), 6 exiftool (antes 600), CPU en reposo 0,2 % con 0
repintados en 5 s (antes 13 %), memoria 476–483 MiB (antes 503–514). Cambio de archivo: sonda directa
de 0.9.2 = 426 ms y F1 = 427 ms en la misma máquina (sin regresión; la cifra de 235 ms de la referencia
estaba sesgada por el método de espera). [simulada]

- ⚠ El cambio de archivo en Linux sin GPU está dominado por la creación de la salida de vídeo de mpv;
  se medirá en los equipos nativos con la compilación final.

## F2 · Explorador mixto y lista ✓

- ✓ Panel izquierdo «Archivos» (Ctrl+B) independiente del derecho; en Visualización se abre solo si la
  pantalla tiene ≥ 1280 px; en pantallas estrechas no se abren los dos a la vez. Preferencia guardada.
- ✓ Modelo común `library/media_list.py` (tabla con ID estable, proxy de filtros, orden natural CAM2 <
  CAM10) y vistas compacta, detalles y miniaturas (miniaturas solo para filas visibles, con caché).
- ✓ Abrir un archivo muestra los de su carpeta (desactivable); varios archivos forman una lista
  explícita en el orden elegido; «Abrir carpeta» (Ctrl+Mayús+O) con «Incluir subcarpetas» opcional,
  escáner por lotes cancelable que evita ocultos, temporales propios y bucles de enlaces.
- ✓ Añadir, arrastrar y soltar, refrescar, reordenar lista manual, guardar/recuperar lista (JSON
  versionado con rutas relativas), quitar (nunca borra del disco), vaciar.
- ✓ Buscar (Ctrl+F) y filtros Todos/Vídeos/Fotos/Favoritos/Pendientes/Revisados/Con marcadores y por
  extensión; «X de Y»; si el filtro oculta el actual, «Fuera del filtro» con botón «Mostrar».
- ✓ Pestaña de exploración reutilizable (◌); doble clic o «Fijar pestaña» (Ctrl+Mayús+P) la conserva.
  El botón + y Ctrl+T siguen abriendo cada archivo elegido en su propia pestaña.
- ✓ Anterior/siguiente archivo: Re Pág/Av Pág, Ctrl+Mayús+←/→ y botones propios; primero/último:
  Ctrl+Inicio/Fin. Las flechas sobre una foto recorren la misma lista (sin saltarse vídeos con «Todos»).
- ✓ Al cambiar de archivo, empezar en: inicio, última posición, mismo tiempo relativo o mismo
  porcentaje (si el destino es más corto se limita y se avisa).
- ✓ Al terminar un vídeo: parar en el último fotograma (por defecto), siguiente, repetir uno o repetir
  la lista, con segundos configurables para las fotos; aviso de que cada archivo tiene su propio reloj.
- ✓ Medios ausentes: se marcan y se ofrece buscar, reintentar o saltar, sin bucles.
- ⚠ Reubicar se hace por ruta; la reubicación por identidad comprobada (huella) queda para el gestor de
  casos de F6. Siempre hay un caso diario por defecto, así que no aplica «fuera de expediente».
- ⚠ «Hora de grabación verificada» como punto de inicio al cambiar de archivo depende de la
  sincronización de F7 (multicámara).

Pruebas: `tests/test_f1.py` (7) y `tests/test_f2.py` (8) [código]; auditoría de interfaz con
secciones F1 y F2 nuevas, 0 problemas [simulada]; 144 pytest correctas.

## F3 · Añadir marcas ○
## F4 · Editor completo y exportación verificable ○
## F5 · Búsqueda visual y navegación temporal ○
## F6 · Análisis, medición y expedientes ○
## F7 · Multicámara, ergonomía y validación ○
