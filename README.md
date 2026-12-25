# Visor Pericial

Reproductor, analizador y conversor de vídeo e imagen para peritos de reconstrucción de accidentes.
Une en una sola aplicación lo que hoy se hace con mpv, LosslessCut y Shutter Encoder, con las
funciones forenses integradas: originales en solo lectura, huellas SHA-256/MD5 y registro de cadena
de custodia.

> Estado: **prototipo 0.17.0**. Interfaz en español. Windows (portable, sin instalar ni administrador)
> y macOS (.app), compilados automáticamente con GitHub Actions.

## Funciones

| Función | Cómo |
| --- | --- |
| **Tres modos** en la barra superior: **Ver** (solo mirar: imagen grande, sin análisis ni herramientas del caso), **Editar** (recortar, ajustar y exportar con la tarjeta gráfica, sin análisis al abrir) y **Pericial** (análisis, huella, panel de herramientas y todas las funciones). Ctrl/Cmd+1, Ctrl/Cmd+2 y Ctrl/Cmd+3. Cada modo recuerda si el panel izquierdo (Archivos y Marcadores) está abierto | |
| **Sanitizar** (casilla en todas las exportaciones, recortes, conversiones y lotes): quita del resultado todos los metadatos EXIF/XMP/IPTC/GPS y los del contenedor; la huella registrada es la del archivo ya limpio | exiftool + `ffmpeg -map_metadata -1` |
| Ver cualquier formato que abra FFmpeg (MP4, MOV, MKV, AVI, TS/MTS, WMV, FLV, 3GP, MXF, flujos `.264/.265` de DVR, `.dav` de Dahua cuando FFmpeg lo reconoce…) e imágenes, incluidas HEIC/HEIF/AVIF, RAW, JPEG XL, JPEG XR y DICOM | libmpv (FFmpeg dentro) + Pillow/libheif, LibRaw, imagecodecs y pydicom |
| **Grabadores de videovigilancia**: al abrir una grabación que no se ve en programas normales, dice de qué marca es y, si se puede (XMeye/Xiongmai y vídeo H.264/H.265 en envoltorios desconocidos), crea una copia MKV sin recodificar | `services/dvr.py` |
| **Genetec** (`.g64`): copia MKV sin recodificar con el tiempo de cada imagen; los `.g64x` solo si no van comprimidos ni cifrados | `services/genetec.py` |
| **Reparar** MP4 y MOV sin índice (cámara apagada de golpe, copia cortada) a partir de otro vídeo de la misma cámara | `services/repair.py` |
| **Datos de la cámara**: velocidad, posición, hora GPS y acelerómetro de cámaras de coche y GoPro, sobre el vídeo, en gráficas, CSV y GPX | exiftool + `services/telemetry.py` |
| **Buscar momentos con movimiento** en grabaciones de cámara fija, en toda la imagen o en una zona | `services/motion.py` |
| **Aclarar matrículas** y otros detalles: une varios fotogramas alineados en una imagen con menos ruido y la endereza; copia derivada con ficha | `services/clarify.py` (NumPy + Pillow) |
| **Mejorar la escucha**: ruido, zumbido, banda de la voz, ecualizador y nivel; lo que se oye es lo que se guarda | filtros de audio de FFmpeg (`services/listen.py`) |
| **Informe del caso** en un solo PDF, con portada, imágenes con pie, mediciones, cronología y huellas comprobadas | `services/case_report.py` |
| RAW de GoPro (`.GPR`): descompresión VC-5 propia, idéntica a la de las herramientas de GoPro | `services/vc5.py` + LibRaw |
| Vídeos **HDR** (iPhone, HDR10, Dolby Vision): los fotogramas y las copias de 8 bits salen con sus colores correctos en BT.709 | filtros `zscale` y `tonemap` |
| Contenido de las fotos: vídeo de Live Photos y fotos en movimiento, ráfagas, pares 3D y mapas de profundidad | `services/embedded.py` |
| **Ficha técnica** (botón de la barra superior: se abre y se cierra con él, Ctrl/Cmd+I): contenedor, códecs, perfiles, resolución, aspecto, color, bitrate, pistas, etiquetas, EXIF/XMP/QuickTime/GPS (exiftool), huellas | ffprobe + exiftool |
| Análisis de cadencia: frecuencia declarada frente a real, CFR/VFR, intervalos, fotogramas idénticos (suma de control) y sin cambios (mpdecimate), saltos/perdidos, tipos I/P/B y GOP, con semáforo y tabla por fotograma exportable | una pasada de FFmpeg (`showinfo` + `mpdecimate`, y `framecrc` aparte para las sumas) |
| Avance/retroceso fotograma a fotograma con nº de fotograma exacto, tiempo, PTS, duración y tipo; también en vídeos VFR | índice de tiempos reales de cada fotograma |
| Zoom con la rueda hacia el puntero, arrastrar, Mayús+arrastrar para ampliar una zona; coordenadas del píxel | `video-zoom` / `video-pan` de mpv |
| Brillo, contraste, gamma, saturación, nitidez, niveles, curvas, ecualización, desentrelazado, grises y giro, solo en pantalla y por archivo | sombreador GLSL en la tarjeta gráfica (filtros de mpv si no hay GPU) |
| Recorte de tramos sin pérdida (con aviso del fotograma clave) | `ffmpeg -c copy` |
| **Registro de errores** (Ayuda): lo que falla por dentro y los cierres de golpe, con versión y sistema, sin rutas ni nombres | `services/errlog.py` |
| Cambio de contenedor sin recodificar (MP4, MKV, MOV, TS, AVI, M4V, WebM); frecuencia manual para flujos sin contenedor | `ffmpeg -map 0 -c copy` |
| Recodificación con perfiles (H.264, H.264 sin pérdida, H.265, FFV1, ProRes, todo-intra, MPEG-4 AVI), tramo, escala, desentrelazado y opción de aplicar los ajustes de imagen | FFmpeg, `-fps_mode passthrough` para no alterar la cadencia |
| Exportar el fotograma actual (PNG/TIFF/JPG) o todos los del tramo, con su número en el nombre, ficha `.txt` y huella | FFmpeg (fotograma original, sin ajustes) |
| Convertir fotos HEIC → JPG/PNG/TIFF por lotes, conservando o quitando (sanitizar) los EXIF | Pillow + pillow-heif |
| Proporción de la imagen: la que indica el archivo o la elegida a mano; al exportar, copia corregida junto al fotograma original | mpv y FFmpeg (`scale`) |
| **Anotar** (fotograma o foto): flechas rectas y curvas, formas, textos, llamadas, sellos numerados, regla, dibujo libre, pixelado, desenfoque y cubierta opaca; color de línea y de relleno en todas las herramientas, ambos con opción transparente; capas, deshacer y borradores; perfiles de exportación y «Compartir protegido» que comprueba que lo tapado queda tapado | editor propio sobre la base exacta del fotograma |
| Marcadores temporales (N) con categoría y comentario, cronología con instante cero, hoja de contactos, miniatura sobre la línea de tiempo, repetición instantánea (R), cámara lenta (S) | `marcadores.json` del caso |
| Mediciones A/B guardadas con sensibilidad ±k fotogramas, comparador original/ajustada, histograma, preajustes y deshacer de ajustes | PTS reales del archivo |
| Comparar dos cámaras sincronizadas (desfase y deriva con residuos, «Sin imagen» fuera de cobertura), reproducción hacia atrás, jog/shuttle, buscar comando (Ctrl/Cmd+Mayús+P) | |
| Gestor de casos con sesión, plantilla de datos impresos, manifiesto de derivados y su verificador | |
| Caso y cadena de custodia: cada operación anota fecha, usuario, equipo, archivos, SHA-256 de entrada y salida, comando exacto y versiones; exportable a CSV/PDF; verificación de integridad del original | `registro_custodia.jsonl` |

## Descargar

En la pestaña **Actions** del repositorio, abra la última ejecución de «Compilar» y descargue:

- `VisorPericial-Windows-portable` (ZIP: descomprimir y abrir `VisorPericial.exe`)
- `VisorPericial-macOS-AppleSilicon` (solo Apple Silicon; no hay versión para Mac con Intel)

Al publicar una etiqueta `v0.1.0` se crea además una *Release* con los dos archivos.

## Desarrollo

FFmpeg, libmpv, ExifTool y las bibliotecas de Python llevan versión fija: [docs/desarrollo/COMPONENTES.md](docs/desarrollo/COMPONENTES.md).

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt -c packaging/versiones.txt
# Necesita ffmpeg/ffprobe y libmpv en el sistema (o en vendor/tools/)
python run.py [archivo]
python -m pytest -q tests
python run.py --selftest       # comprueba FFmpeg, libmpv y pillow-heif
python run.py --medir r.json   # mide arranque y fluidez en este equipo (configuración y caso temporales)
```

Estructura:

```
visorpericial/
  app.py          arranque, tema y --selftest
  mainwindow.py   ventana principal: la crea, reúne sus partes y atiende el teclado, el tamaño y el cierre
  window/         las partes de la ventana principal, una por tema (panel derecho, reproducción, casos, exportar…)
  player.py       libmpv dentro de Qt (API de render OpenGL), zoom y desplazamiento
  timeline.py     línea de tiempo con entrada/salida, claves y repetidos
  media.py        ffprobe, índice de fotogramas, análisis de cadencia
  operations.py   recorte, remux, recodificación, fotogramas, fotos
  custody.py      carpeta del caso y registro de custodia
  hashing.py      SHA-256 / MD5 en solo lectura
  report.py       PDF y CSV
  dialogs/        ficha técnica y diálogos de operaciones
packaging/        PyInstaller
scripts/          descarga de libmpv/FFmpeg/exiftool para cada sistema
```

## Licencias

El código incluye y llama a libmpv (GPLv2+), FFmpeg (compilación GPL), exiftool, Qt/PySide6 (LGPL),
Pillow y libheif (LGPL). La tabla de códigos VC-5 de `services/vc5.py` procede de
[gpr](https://github.com/gopro/gpr), de GoPro (licencias MIT y Apache 2.0), igual que la muestra `tests/datos/hero7_recorte.GPR`. Para uso interno no hay obligaciones; si se distribuye fuera, el paquete
debe ir acompañado del código fuente bajo GPL. Falta decidir la licencia del propio proyecto.
