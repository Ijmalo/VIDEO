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
- ✓ Pestaña de exploración reutilizable (◌); doble clic o «Fijar pestaña» (Ctrl+Alt+P desde F7) la conserva.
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

## F3 · Añadir marcas ✓

- ✓ «Añadir marcas» desde el botón de lápiz junto a la cámara, el menú contextual de la imagen (nuevo),
  el menú Exportar / Exportar foto y Ctrl+Mayús+E; mismo comando para foto y vídeo. No pregunta dónde
  guardar al entrar.
- ✓ Vídeo: se pausa y se espera a que mpv confirme el salto (sin salto ni paso pendiente) antes de
  congelar la selección; sin posición conocida, aviso (nunca índice negativo).
- ✓ Selección inmutable (`services/capture.py`): origen, firma, huella, pista, ordinal, tiempo, PTS,
  repetidos, estado del índice, giro, correcciones y zona visible. Base sin pérdida con
  `export_frame` (pista, gap, skip, ordinal, lineal) y versión corregida con la misma cadena de filtros
  del visor; foto a resolución completa si la vista estaba reducida, orientación EXIF aplicada una vez.
- ✓ Modelo puro (`annotations/model.py`), geometría única (`annotations/geometry.py`: giro 90° horario
  (u,v)→(1−v,u), recorte en píxeles efectivos), historial (`annotations/commands.py`, QUndoStack con
  instantáneas vectoriales) y composición común para vista previa y salida (`annotations/render.py`).
- ✓ Editor: flecha recta y curva (Bézier cuadrática con tirador central), texto, pixelado, cubierta
  opaca, rectángulo, elipse y regla; conserva el encuadre del visor al entrar; «Imagen completa» o «Solo
  zona elegida»; comparar con la base sin perder las ocultaciones; correcciones después de dibujar.
- ✓ «Exportar copia»: Correcciones actuales + marcas visibles, imagen completa, PNG por defecto; pide el
  destino ahí; publicación atómica verificada (reabrir, dimensiones, huella) en `services/export_bundle.py`;
  cancelar o fallar conserva el editor; tras exportar, «Volver al visor» o seguir editando.
- ✓ Borrador privado (configuración/borradores_marcas) por archivo y fotograma; al cerrar con cambios:
  Guardar borrador / Descartar / Volver. Temporales propios retirados al cerrar.

Pruebas: `tests/test_f3.py` (prueba de salida obligatoria: foto EXIF 6 y vídeo VFR con brillo, giro,
recorte, flecha curva a ±1 px de la referencia, cubierta comprobada en la copia reabierta, original
intacto) y el editor en `tests/test_v04.py` [código]; auditoría de interfaz con el flujo completo en
fotograma y foto (dibujar con el ratón, deshacer/rehacer, cancelar el guardado, exportar, registro,
volver al visor): 0 problemas [simulada]. 149 pytest correctas.
## F4 · Editor completo y exportación verificable ✓

- ✓ Herramientas: seleccionar, flecha y línea (punta inicial/final/doble/ninguna, continuo/discontinuo/
  puntos/raya-punto, Mayús a 45°, halo claro u oscuro, sombra), flecha curva y curva sin punta (invertir
  sentido sin cambiar el trazado), rectángulo normal y redondeado, elipse/círculo, triángulo, rombo,
  estrella, impacto, polígono (clic por vértice, doble clic o Intro cierra, Esc cancela), dibujo libre y
  resaltador (suavizado y simplificado al soltar, sin oscurecer cruces), texto multilínea y llamada con
  puntero, sellos numerados (1, 2… / A, B… / E1…; cambiar uno no renumera), pixelado, desenfoque y
  cubierta opaca (rectángulo o elipse), regla en píxeles del ráster de referencia y zona de exportación.
- ✓ Panel plegable Propiedades / Capas / Imagen: colores frecuentes, selector libre y HEX; estilos
  recordados por herramienta (nunca textos); capas con grupos «Ocultación» y «Marcas», visibilidad,
  bloqueo, duplicar (Ctrl+D), borrar, subir/bajar, al frente/al fondo; correcciones del editor (brillo,
  contraste, gamma, saturación, nitidez, giro) que nunca afectan a las marcas.
- ✓ Historial: cada arrastre o cambio de control es un paso; «Restablecer ajustes», «Quitar marcas» y
  «Restaurar todo» diferenciados, confirmados y reversibles.
- ✓ Perfiles: Copia rápida, Evidencia limpia (avisa que omite marcas y que lo tapado quedará visible),
  Informe técnico (datos impresos en banda o recuadro), Presentación (JPG), Compartir protegido y
  Personalizado; PNG, TIFF o JPG con calidad; vista previa con el mismo motor y tamaño final.
- ✓ Compartir protegido (propuesto por defecto si hay cubiertas): exige una cubierta opaca visible,
  entrega solo la imagen aplanada (sin ficha .txt, sin EXIF, en «compartir»), y reabre la copia para
  comprobar que cada cubierta tapa el 100 % de su zona aunque haya marcas encima; si falla, no entrega.
- ✓ Registro con fotograma, PTS, pista, índice, ajustes del visor y del editor, giro, zona, tipos y
  número de marcas (nunca su texto), versión de composición, comprobaciones y estado
  («Entrega completada» o «Registro pendiente» si el caso no admite escritura; la cola existente lo
  guarda en cuanto se pueda).
- ⚠ Pendiente para más adelante: ocultación con forma de polígono, perfiles «Comparativa» y «Secuencia»
  (son de lotes, no del editor de una imagen) y asistente de lotes con marcas.

Pruebas: `tests/test_f4.py` (A09 capas/deshacer/borrador, A11/A12 protegido y avisos, A13 banda de datos,
zona y JPG, todas las formas) [código]; auditoría con el perfil protegido por defecto: 0 problemas
[simulada]. 153 pytest correctas.
## F5 · Búsqueda visual y navegación temporal ✓

- ✓ Marcadores temporales por archivo (tecla N) con nombre, categoría (impacto, frenada, semáforo,
  peatón, vehículo, referencia, otro), comentario y color; guardados en `marcadores.json` del caso con
  rutas relativas, sin sobrescribir nunca un archivo ilegible. Se dibujan como banderas en la línea de
  tiempo, se recorren con «.» y «,» y Retroceso vuelve al punto anterior a un salto.
- ✓ Comprobación pericial: al terminar huella, análisis o índice, cada marcador se verifica contra el
  SHA-256, la firma rápida y el PTS exacto; si el archivo cambió o el instante no coincide queda
  «provisional» y se avisa.
- ✓ Panel «Marcadores» junto a «Archivos» con edición directa y doble clic para ir.
- ✓ Cronología del caso con cero elegible (por ejemplo, el impacto), tiempos con signo y exportación
  CSV y HTML registrada en la cadena de custodia.
- ✓ Hoja de contactos (cada 1, 2, 5, 10, 30 s o N fotogramas) en PNG, JPG o PDF, con celdas «Sin imagen»
  si un fotograma no se decodifica, notas de origen, cancelable y registrada.
- ✓ Miniatura al pasar sobre la línea de tiempo; escala por fotograma opcional (vídeos con huecos).
- ✓ Navegación: saltos grandes configurables (Mayús+flechas), repetición instantánea (R, vuelve en pausa
  al mismo fotograma), cámara lenta mientras se mantiene S, ir a la siguiente congelación o hueco.
- ✓ Clasificación (favorito/estado) en `clasificacion.json` e historial de visitas; modo privado del caso
  que no deja recientes ni historial.
- ⚠ Limitaciones: la hoja de contactos no es interactiva; las cronologías de varias cámaras se
  muestran por separado hasta F7; el inicio en «hora verificada» depende de F7.

Pruebas: `tests/test_f5.py` (almacén y verificación de marcadores, cronología, intervalos y hoja con
celdas vacías, privacidad) [código]; auditoría con marcadores, cronología CSV/HTML, hoja de contactos y
repetición instantánea: 0 problemas [simulada]. 159 pytest correctas.
## F6 · Análisis, medición y expedientes ✓

- ✓ Mediciones guardadas (panel Medir): nombre, color, procedencia de la distancia, notas, huella e índice con
  que se tomaron; A±1 y B±1 independientes; A puede ser posterior a B (se conserva el sentido). Δt = |PTS_B −
  PTS_A| con los tiempos del archivo y km/h = 3,6 × m / Δt; con PTS iguales no se calcula. Avisos de PTS
  repetidos, huecos, imágenes repetidas e índice provisional. `mediciones.json` en el caso, sin pisar un
  archivo ilegible; al cargar una medición de un contenido distinto (SHA-256) se avisa.
- ✓ Sensibilidad ±k fotogramas con los PTS verdaderos: combinaciones, límites y exclusiones, con la nota de que
  no es una incertidumbre formal.
- ✓ Comparador original/ajustada del mismo fotograma (extraído con FFmpeg): cortinilla vertical y
  horizontal, lado a lado y pulsar para ver el original, con zoom y desplazamiento vinculados.
- ✓ Histograma (Ver ▸ Histograma): luminancia y RGB, recortes en negros y blancos; solo se calcula con el panel
  visible y como mucho unas tres veces por segundo; indica si muestrea la imagen antes o después de los ajustes.
- ✓ Preajustes Matrícula, Semáforo y Zona oscura; historial de ajustes por archivo con deshacer/rehacer
  (Ctrl+Alt+Z); copiar solo los ajustes marcados y pegarlos en otro archivo.
- ✓ Gestor de casos (Ctrl+Alt+K): casos conocidos con asientos, pendientes, sesión, marcadores y mediciones;
  quitar de la lista sin tocar la carpeta; caso activo en la barra de estado con texto y color propio.
- ✓ Sesión del caso (`sesion.json`, cada minuto, al cambiar de caso y al cerrar; nunca en modo privacidad):
  pestañas, posición y ajustes. «Continuar la sesión» reabre las pestañas y aplica posición y ajustes al volver
  a cada una solo si el archivo sigue siendo el mismo (firma rápida); si cambió, se abre limpio y se avisa.
- ✓ Plantilla de datos impresos (Caso ▸ Plantilla…): tamaño de letra, márgenes, opacidad del recuadro y orden de
  los campos, con vista previa; se aplica a fotogramas, secuencias e imágenes con marcas.
- ✓ Manifiesto de derivados desde el registro de custodia, con rutas relativas al caso, y verificador que
  recalcula las huellas (coinciden / cambiados / faltan); ambos quedan en el registro.
- ⚠ Pendiente para más adelante: lupa ampliada (forma, retícula, varias zonas), histograma «después» cuando
  los ajustes los aplica la tarjeta gráfica, calibración por referencia o plano, logotipo en la plantilla,
  miniaturas en la lista de mediciones y ocultar rutas/GPS en presentaciones.

Pruebas: `tests/test_f6.py` (A18 75,00 / 81,82 / 69,23 km/h, PTS iguales y VFR; sensibilidad; almacén;
A17 manifiesto y verificación; plantilla; copia selectiva) [código]; auditoría con medición, B+1,
sensibilidad, preajuste, deshacer/rehacer, copiar/pegar, comparador, histograma, plantilla, manifiesto,
sesión y gestor: 0 problemas [simulada].

## F7 · Multicámara, ergonomía y validación ✓

- ✓ Comparar cámaras sincronizadas (Ctrl+Alt+2): dos cámaras; parejas de instantes del mismo suceso; desfase
  con una pareja y deriva (ppm) por mínimos cuadrados con dos o más, con residuos; navegación enlazada o
  independiente; tiempos nativos de cada archivo; «Sin imagen» fuera de cobertura (nunca se repite el último
  fotograma); parejas guardadas en `sincronizacion.json`; exportación de una composición rotulada como
  derivada con cámaras, fotogramas, PTS y sincronización, registrada en la custodia.
- ✓ Reproducción hacia atrás (Ctrl+R) con la reproducción inversa de mpv (bloques desde las claves, memoria
  acotada, sin recodificar); al pausar vuelve al sentido normal.
- ✓ Jog/Shuttle (Ver ▸ Jog/Shuttle): rueda de un fotograma por muesca y lanzadera ±0,1× a ±8× que se detiene
  al soltarla.
- ✓ Espacios de trabajo: Reproducción, Análisis, Imagen, Medición, Exportación y Personalizado (guardable).
  La ventana vuelve al escritorio si quedó fuera de los monitores.
- ✓ Accesibilidad: densidad compacta, normal o ampliada; nombre accesible en todos los botones de solo icono.
- ✓ Buscar comando (Ctrl+Mayús+P; «Fijar pestaña» pasa a Ctrl+Alt+P), sin distinguir tildes.
- ✓ Menú contextual de la imagen: copiar fotograma/tiempo/PTS, marcador, A/B, lupa, comparar y restablecer.
- ✓ Centro de tareas (Ctrl+Alt+T): en marcha con cancelar una o todas, y terminadas con su detalle.
- ⚠ Pendiente para más adelante: tres o cuatro cámaras, aviso cuando la inversa no mantiene el ritmo, modo
  concentración con controles flotantes, atajos configurables y prueba con lectores de pantalla reales.

Pruebas: `tests/test_f7.py` (A21 desfase 2,5 s y deriva 200 ppm, cobertura «Sin imagen», composición,
lanzadera, densidad, paleta, ventana fuera de pantalla, nombres accesibles, espacios) [código]; auditoría con
multicámara (parejas, «Sin imagen», exportación y registro), inversa, jog/shuttle, espacios, paleta, centro de
tareas y copiar tiempo [simulada]. Auditoría completa tras F7: 149 acciones, 0 problemas. 172 pytest
correctas.

## Auditoría externa de la 0.10.0 (commit f197487) → 0.10.1 ✓

Se comprobaron los 23 hallazgos del informe «Auditoría Visor Pericial 0.10.0». Los 23 eran ciertos, aunque
algunos solo en parte (se indica en «Riesgos pendientes»). Cada arreglo tiene una prueba en
`tests/test_audit_0100.py`. Las 27 pruebas de ese archivo se ejecutaron sobre f197487 y **fallaron las 27**:
14 por fallo de comprobación (`AssertionError`, `Failed`, `KeyError`) y 13 porque la función del arreglo aún no
existía (`ImportError`, `AttributeError`, `TypeError`). La prueba de la segunda pista se añadió después.
Después del arreglo pasan todas. No se reescribió ningún asiento histórico del registro ni se recalculó en
silencio ninguna medición guardada. El trabajo sigue en la rama `claude/plan-marcas` (el informe proponía una
rama nueva).

| ID | Archivo · función | Prueba | Resultado | Riesgos pendientes |
|---|---|---|---|---|
| 01 | `services/guard.py` (nuevo) · `check_dest`; `contact_sheet.build`; `dialogs/save.save_dialog` (todas las salidas) | `test_01_*` (destino = original, enlace duro, simbólico, otro abierto) | ✓ | Un original de otro programa que no esté abierto ni en la lista no se conoce. |
| 02 | `services/capture.capture` · `verify_source`; `hashing.sha256_stable` | `test_02_*` (foto y vídeo sustituidos con la misma fecha y tamaño) | ✓ | Leer el vídeo entero antes de marcar tarda en archivos muy grandes (barra de progreso). |
| 03 | `annotate_dialog` · `protected_problem`, `protected_regions`; `export_bundle.verify_cover` (elipses) | `test_03_*` | ✓ | La pixelación no cuenta como cubierta (decisión prudente). |
| 04 | `export_bundle.publish` (verificar antes de publicar, copia del destino previo, reversión) | `test_04_*` con fallo provocado | ✓ | Sin prueba de disco lleno real. |
| 05 | `annotate_dialog` · `effective`, `_details` | `test_05_*` | ✓ | — |
| 06 | `library/markers.py` · `verify`, campo `mismatch`; `mainwindow._markers_changed` (rojo) | `test_06_*`, `test_f5` | ✓ | — |
| 07 | `dialogs/f7_dialogs.MultiCamDialog` · generación de carga, caché (cámara, generación, fotograma), descarte de resultados atrasados, exportar desactivado al cargar, identidad antes de componer | `test_07_*` | ✓ | — |
| 08 | `annotate_dialog.ExportDialog` (perfil protegido sin sello y con nombre neutro) | `test_08_*` | ✓ | — |
| 09 | `services/manifest.py` (esquema 2: `caso_raiz`, sin incluirse, versiones sustituidas, avisos) · `f6_mixin.verify_manifest` (localizar la carpeta) | `test_09_*`, `test_f6` | ✓ | Los manifiestos antiguos (esquema 1) se siguen leyendo como antes. |
| 10 | `MultiCamDialog._sync_key` (huella y pista de A y B), formato antiguo solo si coinciden las huellas, aviso de fallos al guardar | `test_10_*` | ✓ | — |
| 11 | `services/multicam.fit` (`SyncError`), `coverage_end`, `frame_at` con fin exclusivo; rótulos «t relativo · PTS» | `test_11_*` | ✓ | Sin la duración del flujo, el fin de cobertura se estima y se dice. |
| 12 | `contact_sheet.Sample.stream_index`, `_thumb` (`vsel`), fuentes reales y omisiones en el registro (`f5_dialogs`) | `test_12_*` (vídeo de dos pistas rojo/azul) | ✓ | La cronología usa la pista principal (la misma del visor). |
| 13 | `mainwindow.annotate` · `_release_marks_editor`, `_annot_token` (caso, documento, generación) | `test_13_*` | ✓ | Sin prueba nativa de doble pulsación ni con mpv real. |
| 14 | `annotate_dialog.has_changes` (`_merged_dirty`) | `test_14_*` | ✓ | — |
| 15 | `capture.Selection.key` (con el caso), `MarksEditor.draft_problem` (PTS, desempate, giro), borradores incompatibles apartados | `test_15_*` | ✓ | Los borradores antiguos (sin caso) se siguen ofreciendo una vez. |
| 16 | `services/measurements.check_saved` · `f6_mixin._load_measure` (revisión, nunca recálculo silencioso) | `test_16_*` | ✓ | — |
| 17 | `measurements.local_cadence`, aviso de intervalos atípicos | `test_17_*`, `test_f6` | ✓ | — |
| 18 | `library/case_state.py` (nada se hereda; dañado o de otra versión se conserva) · `mainwindow` avisos | `test_18_*` | ✓ | — |
| 19 | `library/panel.start_scan` (generación de lista, testigos), `media_list.scan` (cancelación dentro de la carpeta) | `test_19_*` | ✓ | — |
| 20 | `MediaListModel.load` (valida antes de sustituir, selección reubicada) | `test_20_*`, `test_f2` | ✓ | — |
| 21 | `MediaListModel.row_of` (caché), `FilesPanel.neighbor`/`_update_pos` sin construir la lista, lotes intercalados | `test_21_*` | ✓ | Sin la comparativa en un equipo modesto pedida en el informe. |
| 22 | `contact_sheet.build` por páginas (PDF añadido página a página); `f5_dialogs` sin leer archivos en la interfaz | `test_22_*` | ✓ | Ídem. |
| 23 | `MarksEditor.reset_image` (también el giro de entrada, en una orden) | `test_23_*` | ✓ | — |

Pruebas automatizadas: 200 pytest correctas (Linux, PySide6 6.12.1, FFmpeg 6.1.1); auditoría de interfaz
simulada (`scripts/audit_gui.py`, xvfb) con la multicámara corregida (parejas coherentes y una imposible que se
rechaza).

**No ejecutado (pruebas nativas):** ninguna prueba manual en macOS ni en Windows con mpv real, lectores de
pantalla, escalados 125/150 % ni monitores 1280×720/1366×768; ni la comparativa de rendimiento en un equipo
modesto con caché fría y caliente; ni la revisión de derivados ya entregados con versiones anteriores.

## 0.11.0: rediseño en dos modos (Ver | Pericial) ✓

Pedido por Lucas tras probar la 0.10.1. Rama `claude/project-thread-3bjlfx`, sobre 3f8e21d.

| Problema | Causa en el código | Arreglo | Prueba |
|---|---|---|---|
| Se ven todas las funciones | «Modalidad», «Procesamiento» y «Espacios de trabajo» eran tres ajustes sueltos; ninguno ocultaba nada | `set_ui_mode` / `_apply_ui_mode`: un interruptor Ver/Pericial que decide barra, menús, paneles, cálculo y procesamiento | `test_v0110::test_mode_*` |
| El panel izquierdo no se oculta entero | Archivos y Marcadores eran dos paneles; el botón solo ocultaba Archivos | un único `left_dock` con pestañas | `test_left_panel_hides_whole` |
| La barra inferior tiembla | lecturas de píxel y zoom de ancho variable | `_readout` de ancho fijo; las opcionales se ocultan si no caben | `test_readouts_fixed_width` |
| El panel derecho corta texto | ancho máximo de 400 px y nombres sin cortes | `WrapLabel`, sin ancho máximo, desplazamiento horizontal si hace falta | `test_wraplabel` |
| Cambiar de pestaña es lento | cada cambio recargaba el archivo en mpv y repetía ffprobe | un reproductor por pestaña (máx. 8, LRU) | `test_one_player_per_tab`, medición 350–800 ms → 3–12 ms |
| «Cerrar» del editor no cierra | `closeEvent` llamaba a `super()` mientras `reject()` llamaba a `close()`: Qt descarta el cierre reentrante | `e.accept()` | `test_editor_close_*` |
| Ficha técnica no se cierra | el botón solo abría | conmutador con `shownChanged` | `test_info_button_toggles` |
| Carpeta vigilada no se cierra con Esc | el atributo `self.done` tapaba `QDialog.done` | renombrado a `processed` | `test_v0110_botones` |
| Opción de caché del menú fallaba | `addAction(texto, función)` llama sin el argumento `on` | conectado a `toggled` | `test_v0110_botones` |

`tests/test_v0110_botones.py` pulsa los 320 botones y opciones de menú (también los desplegables de la barra
superior) en los dos modos, con una foto y un vídeo abiertos; cada ventana que se abre se cierra con su propio
botón «Cerrar»/«Cancelar» y falla si no se cierra.

Pruebas automatizadas: 223 pytest correctas. **No ejecutado:** `scripts/audit_gui.py` completo (actualizado a los
modos), pruebas nativas en Windows y macOS.

## 0.11.0: auditoría de la interfaz 0.10.1 (24 hallazgos) ✓

Auditoría hecha sobre 0.10.1 (`3f8e21d`). Cada hallazgo se comprobó en el código de la 0.11.0 y se corrigió con
una prueba que fallaba antes del arreglo y pasa después (`tests/test_v0110_auditoria.py`, 74 casos), salvo donde se
indica. Solo medios sintéticos; ningún original ni entrada histórica del registro se modifica.

| ID | Antes (comprobado en 0.11.0) | Cambio | Después | Limitaciones |
|---|---|---|---|---|
| A01 · P0 | **Cierto.** Una cubierta elíptica que tocaba el borde se dibujaba sobre la caja ya recortada: la elipse se deformaba y dejaba píxeles sin tapar | `render.ellipse_mask` traza la elipse sobre su caja completa y la recorta como la foto; la comprobación usa una referencia geométrica independiente (`ellipse_reference`); `verify_cover` admite cubiertas superpuestas de distinto color | 4 bordes, esquina, interior y recorte de 1 px × giros 0/90/180/270, superposiciones y prueba de que el verificador no depende del pintor: correctos | Comprobado sobre PNG; JPG se verifica con la misma tolerancia que antes |
| A02 · P1 | **Cierto.** El editor de marcas de un caso se reactivaba desde otro caso o tras cambiar el archivo | `_release_marks_editor` compara caso y firma del archivo; el título del editor nombra el caso | Otro caso o archivo cambiado: se pide cerrar el anterior | — |
| A03 · P1 | **Cierto.** La banda de datos decía «imagen con marcas» en una copia limpia | `stamp_data` toma título y «Contenido» de `effective()` | Título y contenido según lo que lleva de verdad la salida | — |
| A04 · P1 | **Cierto.** El servicio de manifiestos, llamado directamente, podía escribir sobre un original protegido | `manifest.build` comprueba el destino al entrar, escribe en temporal y vuelve a comprobar antes de publicar | Rechaza el original; no deja temporales | — |
| A05 · P1 | **Cierto.** Al cancelar la hoja de contactos quedaban páginas sueltas; una publicación interrumpida podía perder el archivo anterior | Todas las páginas a temporales y se publican juntas; copia de seguridad con nombre propio y `recover()` al abrir el caso (solo restaura si falta el destino; nunca borra) | Cancelar no publica nada; tras un corte se recupera el anterior | La recuperación solo actúa al abrir el caso |
| A06 · P1 | **Cierto.** La hoja desde la lista no registraba la huella de cada fuente | Firma antes de construir y huella estable en segundo plano; «SIN VERIFICAR» si cambió durante el trabajo | Cada fuente con `sha256` e `identidad_verificada` | — |
| U01 · P1 | **Cierto.** A 1366×768 al 125–150 % la ventana mínima medía hasta 1684 px | Barra de vídeo en 1–3 filas, lecturas opcionales plegables, ajuste a la pantalla que oculta el panel menos reciente, bienvenida con desplazamiento | 0 fallos a 1366×768 y 1280×720 al 100/125/150 % (xvfb) | Medido con plataforma simulada, no en monitores reales |
| U02 · P1 | **Cierto.** Panel de propiedades con desplazamiento horizontal; muestras de color no cuadradas y sin marca de selección | Rejilla de 5 muestras de 22 px con ✓; filas largas en dos líneas; combos compactos | Cabe sin desplazamiento a 250, 300 y 360 px | — |
| U03 · P1 | **Cierto.** Algunos diálogos medían más que una pantalla de 911×512 y escondían sus botones | `ui/fit.py`: todo diálogo se ajusta a la pantalla y, si no cabe, su cuerpo se desplaza con los botones siempre visibles | Los ≥20 diálogos de la prueba de botones caben con botones alcanzables | — |
| U04 · P1 | **Cierto.** Con foto, las pestañas laterales cambiaban mal | Tramo y Medir ocultas con foto; Imagen/Archivo funcionan | Prueba de pestañas con foto | — |
| U05 · P1 | **Cierto.** Mostrar u ocultar paneles cambiaba la modalidad del siguiente arranque | Una sola clave `ui/mode` | Arranque en el modo elegido | — |
| U06 · P1 | **Cierto.** Contador y flechas de foto usaban colecciones distintas (lista frente a carpeta) | `_nav_source()` común; contador «Archivo i de n», «Fuera del filtro» o «Foto i de n» | Contador y flechas coinciden | — |
| U07 · P1 | **Cierto.** 1:1 no bajaba del ajuste (fotos pequeñas) y la escala de una vista reducida no era la del original | Zoom por debajo del ajuste; escala respecto al original con «·R» y aviso; «Ver la foto a resolución completa» | 1:1 real; escala correcta | La carga completa de 48 MP tarda lo que tarde el disco |
| U08 · P2 | **Cierto.** Al salir de pantalla completa los paneles no volvían como estaban | Se guarda y restaura estado, paneles y pestañas | 4 combinaciones de paneles restauradas | — |
| U09 · P1 | **Cierto.** En modo privacidad se veían rutas y recientes | Bienvenida, menús de recientes, rótulo del caso y carpeta ocultan rutas | Ninguna ruta visible | — |
| U10 · P2 | **Cierto.** Botones de Qt en inglés; campos de Medir sin etiqueta; opciones de sello desactivadas pero visibles | Traducción `qtbase_es`; etiquetas fijas con compañero; opciones de sello plegadas cuando no se usan | «Cancelar», etiquetas presentes, opciones ocultas con «Limpias» | La traducción depende del archivo de PySide6 incluido en el paquete |
| V01 · P1 | **Cierto.** Ctrl+E no hacía nada con foto (atajo en un menú no visible) | Una acción de ventana decide por tipo (foto: tal como se ve; vídeo: fotograma); los menús solo rotulan el atajo | Ctrl+E y Ctrl+Mayús+E, una sola vez, en foto y vídeo | Cmd en macOS no probado en nativo |
| V02 · P2 | **Parcial.** El botón ya decía «Añadir (N)» desde la 0.11.0, pero el marcador seguía activo con foto | Botón y menú de marcador solo con vídeo | Desactivados con foto; M silencia sin crear marca | — |
| V03 · P1 | **Cierto.** Los botones ⏪ ⏩ saltaban siempre 10 fotogramas aunque Mayús+flecha usara otra preferencia | Los dos llaman a `big_jump(±1)`; la ayuda muestra el salto elegido | 5, 25 fotogramas y 500 ms iguales en botón y teclado | — |
| V04 · P2 | **Cierto.** Sin tramo, el bucle quedaba marcado sin repetir nada | Bucle desactivado hasta que hay tramo; L sin tramo solo avisa; al quitar el tramo se desmarca | Prueba con y sin tramo | Fallos del motor mpv no se señalan aparte |
| V05 · P1 | **Cierto.** Un clic en el carril, Fin o la rueda dejaban la lanzadera desplazada; el dial emitía ±1 aunque se girara más | Deslizador con muelle (soltar ratón o tecla, perder foco, ocultar), rueda ignorada, `reset()` al cambiar de documento; el dial emite el giro completo | Siempre vuelve a 0 y emite velocidad 0; 0→5 = 5, cruce 23→0 = +1 | Gestos físicos no probados |
| V06 · P2 | **Cierto.** «Editar vídeo» activo en la bienvenida | Estado derivado de «hay vídeo abierto» en `_menu_state` | Desactivado sin archivo, con foto y al cerrar la última pestaña | — |
| V07 · P2 | **Cierto.** Los botones de transporte tenían `NoFocus` | `TabFocus` (con Tab sí; el clic no roba las flechas) y borde de foco visible | Todos alcanzables con Tab | Lectores de pantalla reales no probados |
| V08 · P2 | **Cierto.** La vista previa sellada guardaba y releía un PNG del tamaño de salida y fallaba en silencio | Tamaño final por métricas (`stamp_size`), sello en memoria sobre la miniatura; si falla, «Vista previa incompleta» | Ningún archivo de salida para la vista previa; aviso visible | Se calcula en el hilo de la interfaz (ahora solo sobre la miniatura); no se midió con 24/48 MP |

Pruebas automatizadas: 298 pytest correctas (Linux, PySide6 6.12.1, offscreen). **No ejecutado:** comprobaciones
nativas del apartado 7 de la auditoría (Windows/macOS con mpv real, lectores de pantalla, monitores reales).

## 0.11.0: revisión de las correcciones (R01–R08) ✓

Revisión hecha sobre `ddd20b4`. Las 8 incidencias eran ciertas. Cada una tiene su prueba en
`tests/test_v0110_revision.py` (24 casos), que falla en `ddd20b4` y pasa después. Hay algunos controles que pasan en
las dos versiones (limpieza desactivada, fallo de FFmpeg, PNG y TIFF en R03, fallo en una hoja de una sola página).
Solo se usa material sintético.

| ID | Antes (comprobado) | Cambio | Después | Limitaciones |
|---|---|---|---|---|
| R01 · P0 | **Cierto.** Con «Limpiar metadatos», los lotes de cambio de contenedor y de recodificación dejaban `title` y `location` | `_hashing` reconoce los lotes y limpia cada copia por separado. Después comprueba con ffprobe que no queda ninguna etiqueta identificativa (`av_identifying_tags`) y calcula la huella de la copia limpia. Si no se puede limpiar, la copia se retira y el error se da por archivo. La carpeta vigilada también limpia | Sin `title` ni `location`, original intacto y huella de la copia limpia. El control sin limpieza conserva las etiquetas | Las etiquetas técnicas del contenedor (marca, idioma, manejador) se mantienen |
| R02 · P0 | **Cierto.** El temporal `.{nombre}.limpio.ext` tenía un nombre fijo y se borraba aunque no fuera propio | Temporal exclusivo (`mkstemp`) en la misma carpeta y comprobación del destino antes de sustituir. Solo se borra lo que crea la operación | Un archivo ajeno con ese nombre queda intacto, byte a byte. Si FFmpeg falla, no queda nada | Concurrencia probada por diseño (nombres únicos), no con dos procesos reales |
| R03 · P1 | **Cierto.** En JPG, la limpieza se aplicaba después de publicar la imagen y su ficha, y la huella dejaba de coincidir | `export_bundle.publish(sanitize=…)` limpia el temporal antes de reabrirlo, comprobarlo y calcular la huella. No hay una segunda limpieza | Archivo final, ficha y resultado publicado tienen la misma huella en JPG, PNG y TIFF, con y sin limpieza. Si la limpieza falla, el archivo anterior se conserva y no se crea ficha | — |
| R04 · P1 | **Cierto.** La hoja aceptaba la huella guardada si coincidían tamaño y fecha | La huella se calcula siempre del contenido, antes y después de muestrear. Solo se da por verificada si las dos coinciden. Si la guardada no corresponde, queda anotado | Una sustitución con tamaño y fecha iguales, antes del muestreo, da la huella real y deja nota. Durante el muestreo, sale SIN VERIFICAR | Cada fuente se lee dos veces completas, lo que es más lento con vídeos grandes |
| R05 · P1 | **Cierto.** Si fallaba la página 2, la página 1 quedaba publicada | Las páginas se publican todas o ninguna: si una falla, se retiran las ya publicadas y vuelven los archivos anteriores. Si se cancela la comprobación final, la hoja se registra con las fuentes sin verificar | En PNG y JPEG no queda ninguna página suelta y los archivos ajenos quedan intactos | — |
| R06 · P1 | **Cierto.** En un solape, el color de una elipse posterior se aceptaba en las esquinas de su caja | Una cubierta posterior solo justifica los píxeles de su forma, con 1 px de margen por el suavizado | El ensayo del informe detecta la alteración. Sin la alteración, pasa | — |
| R07 · P1 | **Cierto.** Con los dos paneles al 150 %, la barra de vídeo quedaba en 240 px de los 390 que necesita y se cortaban los botones | La barra cuenta para el mínimo de la ventana (política Preferred, ya no Ignored), así que el ajuste oculta un panel antes que cortarla. «Abrir carpeta» y «Añadir» pasan a icono, con su nombre en la ayuda, cuando no cabe el texto | A 911×512, 1093×614 y 1366×768: ningún botón cortado ni solapado. Los paneles avisados como ocultos coinciden con los ocultos de verdad | Probado con la pantalla simulada. Faltan clics reales en los bordes y monitores físicos |
| R08 · P1 | **Cierto.** Con el modo privacidad, las ayudas de pestañas y de la lista seguían mostrando la ruta | Nuevo módulo `privacy`, un único punto para mostrar rutas: pestañas, lista, marcadores y avisos de la lista. Las ayudas se rehacen al activarlo o desactivarlo | No aparece la carpeta antes ni después de abrir otro archivo. Al desactivarlo vuelve la ruta | Las rutas completas siguen en el registro de custodia, como se pide |

Pruebas automatizadas: 322 pytest correctas. **Recomendación del informe:** si ya se compartieron vídeos de lote
con la limpieza activada, conviene comprobar sus etiquetas. Si se entregó un JPG de marcas con ficha y limpieza,
conviene recalcular su SHA-256 y compararlo con la ficha.

## 0.11.0: auditoría de rendimiento (18-12-2026) ✓

Revisión hecha sobre `37d66a7`. El P0 se ha confirmado y corregido. Las propuestas de rendimiento se han medido con
`scripts/bench/list_bench.py` y `scripts/bench/guard_bench.py` (Linux, 4 CPU, plataforma Qt fuera de pantalla). Las
pruebas están en `tests/test_v0110_rendimiento.py`: 18 casos; las de integridad y comportamiento fallan en `37d66a7`.

| Apartado | Antes (comprobado) | Cambio | Después | Limitaciones |
|---|---|---|---|---|
| 1 · P0 publicación | **Cierto.** FFmpeg escribía directamente en el destino y se limpiaba después. Si la limpieza fallaba, quedaba la copia con GPS y el destino anterior se había perdido | `_run_ffmpeg` escribe en un temporal exclusivo junto al destino. Con «Limpiar metadatos», lo limpia y comprueba antes de que ocupe el destino. Si falla o se cancela, el destino anterior sigue intacto. Los lotes separan los errores de limpieza, de huella y de retirada, y cada original guarda la huella de la versión procesada | Lo que llega al destino ya está limpio, comprobado en el instante de publicarlo. Si falla el segundo de tres, el primero y el tercero se publican limpios y del segundo no queda nada | Las imágenes que no escribe FFmpeg (fotogramas con datos impresos, hojas) se siguen limpiando justo después de escribirlas. No llevan metadatos del original |
| 2 · Lista | **Cierto.** 5.000 archivos: 8,7 s con la ventana parada; quitar una fila, 656 ms | Claves de orden calculadas una vez por archivo, comparación sin QVariant, altas por tramos con `beginInsertRows` (sin reiniciar el modelo), bajas por rangos de abajo arriba, lotes en turnos de 6 ms y lotes atrasados descartados | 5.000: apertura en 0,38 s, primera fila en 44 ms, pausa máxima de 40 ms; quitar 1 o 100 filas, 8 ms. 1.000: apertura en 0,07 s | Archivos sintéticos (enlaces a dos archivos) en un disco local con caché. Falta probarlo con disco frío y con 20.000 |
| 3a · Forma de onda | **Cierto.** Seis cambios rápidos daban seis peticiones | Un temporizador que se reinicia, sin peticiones duplicadas mientras hay una en curso, caché de 8 por versión del archivo, y un resultado antiguo nunca sustituye al actual | Una petición, la del último. Ninguna si se desmarca antes | — |
| 3b · Avance rápido | **Cierto.** Un ffprobe por cada archivo por el que se pasaba | Si llega otra carga en menos de 150 ms, la ficha espera 120 ms y se cancela si se sigue avanzando. Un clic aislado la pide al momento | 5 pasos rápidos: 2 lecturas (la del primer paso y la del final), antes 6 | No se ha medido el tiempo hasta la primera imagen en un equipo modesto |
| 4 · Comprobación de destino | **Cierto.** Con 5.000 originales, 104 ms por comprobación aquí (316 ms en el informe) | Destino existente: se compara su identidad en disco con la de cada original. Destino nuevo: se compara la ruta, y solo se resuelven los candidatos con el mismo nombre o los enlaces. Mismo criterio: enlaces simbólicos, físicos y carpetas alias | 7 ms con un destino nuevo y 4 ms con uno existente | Una unidad que no da identidad de archivo usa la comparación completa de antes |
| 5 · Reproducción | Medido por el auditor: sin descartes en 1080p60 ni 4K30 | Diagnóstico opcional y anónimo en Ayuda: tiempo hasta la primera imagen, descartes, desfase A/V, decodificador y memoria, sin rutas. Reproductores por pestaña según el perfil (3, 6 u 8) y menos caché hacia atrás en las pestañas que no se ven | Datos para medir en el equipo real antes de tocar mpv | No se cambia `hwdec` ni la sincronía. Falta medir en Windows con 8 GB y en el Mac |
| 6 · Exportación | 26 de 26 salidas válidas según el auditor | Gracias al P0, ya no hay una segunda escritura del destino después de publicar | — | **No se ha hecho** la limpieza en la misma pasada de FFmpeg: ahorraría unos 0,2 s por archivo, pero con riesgo para la orientación y las pistas. Se deja para cuando haya mediciones |
| Acerca de | La versión no decía qué commit era | La compilación de GitHub anota el commit y «Acerca de» lo muestra | — | — |

Pruebas automatizadas: 340 pytest correctas (Linux, offscreen).

## 0.11.0: revisión de `8425432` (18-12-2026) ✓

Los apartados 1 a 3 se han confirmado: primero se escribieron las pruebas (`tests/test_v0110_rendimiento2.py`, 36
casos) y 32 fallan en `8425432`. Las otras 4 comprueban casos que ya funcionaban y deben seguir haciéndolo.

| Apartado | Antes (comprobado) | Cambio | Después | Limitaciones |
|---|---|---|---|---|
| 1 · P0 temporal | **Cierto.** Una ruta con «%» (`100%.mp4`, `Caso 50%/salida.mp4`) se trataba como secuencia y FFmpeg escribía en el destino final. Si no se podía reservar el temporal, también. La copia sin limpiar estaba en la carpeta de entrega mientras se limpiaba | Cada llamada a FFmpeg declara qué escribe: archivo, secuencia numerada (solo un patrón real `%d`/`%06d` en el nombre de una imagen), tubería o nada. Un archivo siempre usa temporal propio: si no se puede reservar, no se ejecuta FFmpeg. Con «Limpiar metadatos», FFmpeg escribe y se limpia en una carpeta privada del sistema, y a la entrega solo se copian los bytes ya limpios. Los fotogramas de un tramo, igual. En una secuencia, el «%» de la carpeta se escapa | `100%.mp4` y `Caso 50%/` con destino nuevo o existente: limpieza fallida, cancelación o falta de temporal dejan el destino como estaba y sin restos. Nunca hay bytes con GPS en la carpeta de entrega | Necesita espacio libre en el disco del sistema para la copia sin limpiar (solo con «Limpiar metadatos»). Las imágenes propias (fotogramas con datos impresos, hojas) siguen su camino de antes |
| 2 · P0 atribución en lotes | **Cierto.** La huella del original se tomaba antes de FFmpeg y no se volvía a comprobar. La salida se identificaba por su nombre al final del lote: si se sustituía mientras se procesaba el siguiente, quedaba como «limpia» y con la huella del archivo nuevo | Cada elemento se cierra antes del siguiente: se limpia y comprueba, se calcula la huella del temporal, se comprueba que el original sigue teniendo la huella identificada y se publica. Se guarda un registro (huella e identidad en disco: dispositivo, inodo, tamaño, fecha y ctime). Al final, una salida que ya no es la publicada queda «modificada, sin verificar»: sin huella, no cuenta como limpia y no se borra. El registro de custodia usa las huellas guardadas, sin volver a leer | Original sustituido antes de que FFmpeg lo lea: error y nada publicado. Salida sustituida (o reescrita en el sitio con el mismo tamaño y fecha) mientras se procesa la siguiente: aviso, sin huella ni «limpia», archivo intacto. Remux y recodificación | El original se lee una vez más por elemento (antes de publicar). En Windows una reescritura en el sitio que restaure la fecha no se detecta (allí no hay «ctime» de cambios); una sustitución sí |
| 3 · P1 publicación | **Cierto.** La huella se calculaba después de publicar: si fallaba, el destino anterior ya se había perdido. Un archivo que apareciera en un destino nuevo justo antes de publicar se sobrescribía | Huella antes de publicar. Destino nuevo: se publica sin sobrescribir (enlace; en volúmenes sin enlaces, reserva exclusiva del nombre). Destino existente: solo se sustituye si sigue siendo el mismo archivo que había al empezar | Fallo de huella: destino anterior intacto (con y sin limpieza). Archivo ajeno que aparece: no se pisa y se avisa. Dos trabajos al mismo destino: gana el primero que publica, el otro falla y la huella registrada es la del archivo que queda | Entre la última comprobación de identidad y la sustitución quedan microsegundos: el sistema de archivos no ofrece «sustituir solo si no ha cambiado» |
| 5 · Diagnóstico | **Cierto.** En macOS la memoria era el máximo alcanzado. La primera imagen podía ser la del archivo anterior y los 2 primeros segundos no se medían. Además, los contadores de mpv se leían como opciones y salían siempre vacíos | Memoria residente actual también en macOS (si no se puede leer, se anota como `memoria_pico_mib`). La primera imagen cuenta solo si el reproductor ya tiene cargado ese archivo. La referencia de descartes se toma en esa primera imagen y el intervalo real va en `intervalo_s` | Medidas que corresponden a lo que dicen | La lectura de memoria de macOS no se ha podido probar aquí (Linux) |
| 5 · Pendiente | — | — | — | No se han hecho los turnos para el alta manual masiva ni para «Actualizar». Tampoco las pruebas en Windows y Mac reales. La limpieza en la misma pasada de FFmpeg sigue descartada, como pide la revisión |

Pruebas automatizadas: 376 pytest correctas (Linux, offscreen).

## 0.11.0: correcciones de uso pedidas por Lucas (18-12-2026) ✓

| Petición | Causa / estado anterior | Cambio |
|---|---|---|
| «Exportar copia» del editor de marcas no hacía nada | El botón conectaba `clicked` directamente a `export_copy(options=None, …)`: Qt le pasaba `False` como opciones y fallaba en silencio. Lo mismo en la opción de menú del editor y en «Exportar» de la comparación de cámaras | Conectados con lambda. Prueba nueva que pulsa todos los botones y menús del editor, y revisión estática de todo el código: ningún `clicked`/`triggered` puede pasar «checked» a un método con parámetros |
| Avisos que tapaban medio visor | Tarjetas de hasta 460 px de ancho con texto completo y botón; se apilaban sin límite | Una línea (texto completo en la descripción emergente), como mucho 3 a la vista, se retiran solas. Todos los avisos y mensajes de la barra quedan en «Avisos» (campana de la barra de estado) |
| Arrastrar una foto añadía toda su carpeta | Al abrir un solo archivo se listaban sus vecinos (opción activada por defecto) | Arrastrando se abre solo lo que se suelta. La opción de listar la carpeta solo afecta a «Abrir…» y viene desactivada |
| Cuadro con la posición del cursor | — | Quitado (vídeo y foto) |
| Histograma: solo se podía ajustar | El histograma estaba en un panel aparte, oculto y solo en Pericial | Histograma en el propio panel de ajustes, editable: tiradores de negro, medios tonos (gamma) y blanco; doble clic restablece |
| No se veían las ondas de sonido | Desactivadas por defecto, opción solo en el menú de Pericial y banda de 26 px | Activadas por defecto y recordadas, botón en la barra inferior (Ctrl+Alt+W), en los dos modos y banda de 42 px |
| Ctrl+Z en todas partes | Solo existía en el editor de marcas y para los ajustes (Ctrl+Alt+Z) | Menú Edición con Deshacer/Rehacer (Ctrl/Cmd+Z, Ctrl/Cmd+Mayús+Z) para tramo A–B, segmentos, marcadores, ajustes de imagen y lista de archivos. En campos de texto deshace el texto |
| Lista: varios a la vez, quitar con botón derecho, reordenar arrastrando | Selección múltiple y «Quitar» existían; arrastrar no | Arrastrar filas cambia el orden de reproducción (también en miniaturas), Supr quita los seleccionados, y todo se puede deshacer. Quitar avisa y nunca borra del disco |

Pruebas: `tests/test_v0110_uso.py` (7) y dos nuevas en `tests/test_v0110_botones.py`. 385 pytest correctas.

## 0.11.1: compresión y tamaño de la interfaz en Windows (19-12-2026) ✓

Petición de Lucas: al pasar una foto HEIC a JPG solo se podía bajar al 80 %; más opciones de compresión y
reducción en todos los formatos; en Windows la interfaz se veía demasiado grande.

- ✓ Fotos (`PhotoDialog`, `ops.PhotoOptions`): formatos nuevos AVIF, HEIC y BMP; preajustes (de «Máxima
  calidad» a «Mínimo peso»); calidad 1–100; reducir por porcentaje, lado largo, caja ancho×alto o
  megapíxeles (nunca amplía); peso máximo en KB (busca la calidad y, si no basta, reduce el tamaño); JPG
  progresivo y submuestreo de color; PNG nivel de compresión y paleta de colores; TIFF con compresión; cálculo
  previo del resultado (tamaño y peso) en segundo plano.
- ✓ Vídeo (convertir, convertir en lote, procesar): escalas de 4K a 320 px y 10–75 %; calidad en seis niveles
  (CRF por códec); peso objetivo en MB (tasa media con tope); tasa de audio de 32 a 320 kb/s. Los códecs sin
  pérdida no cambian.
- ✓ Windows: las letras iban en puntos y Windows usa 96 ppp (1 pt = 1,33 px) frente a los 72 del Mac, así que
  todo salía un tercio más grande. Ahora la interfaz usa píxeles (el informe PDF sigue en puntos).
- ✓ Con la letra en píxeles, la fila de la lanzadera abarcaba 5 columnas también en 2 y 3 filas y Qt
  sumaba el espaciado de las vacías: los botones se montaban (R07). Ahora ocupa solo las columnas en uso.
- ✓ `CLAUDE.md`: subir la versión en cada cambio y subirlo siempre a GitHub.
- **[código]** `tests/test_v0111_compresion.py` (17 pruebas); `test_f7` (densidad en píxeles); R07.

## 0.12.0: auditoría de código, rendimiento y diseño de la 0.11.1 (19-12-2026) ✓

Informe «Auditoría Integral de Código, Rendimiento y UI/UX · Visor Pericial 0.11.1» (33 hallazgos).

- ✓ F-01 cierto: la calidad y el peso no actuaban con los perfiles por hardware. Tablas de calidad para
  VideoToolbox, NVENC, QSV y AMF; con peso objetivo se quitan `-cq`, `-global_quality`, `-rc`, `-qp_*`; filas
  desactivadas con perfiles sin pérdida; `+faststart` en MP4/MOV/M4V.
- ✓ F-02 cierto: `smart_cut` mapeaba la pista del original sobre el vídeo intermedio. Ahora `0:v:0`; los trozos
  van a una carpeta privada sin limpieza ni huella (`run_ffmpeg(internal=True)`, R-04).
- ✓ F-03 cierto: reordenar con filtro movía los ocultos al final; deshacer dejaba el orden manual.
- ✓ F-04 cierto: tres `pointSize()` (−1 con letra en píxeles). Prueba estática que lo impide.
- ✓ F-05 cierto: unir recodificando quitaba el audio si un clip era mudo; tamaños impares.
- ✓ F-06 cierto: la paleta solo recorría la barra de menús; ahora también los menús de la barra superior.
- ✓ F-07 cierto en parte: `config_dir()` portable se comprueba una vez; los procesos terminados se purgan. Que
  `Job` entregue el resultado de un trabajo cancelado es intencionado (los lotes registran lo ya publicado y la
  tira se continúa), salvo la detección de escenas, que ahora no da por completa una lista a medias.
- ✓ F-08 cierto: aviso con la memoria estimada al invertir; temporales de `encode`, listas de unir, imágenes a
  vídeo y capítulos en carpeta privada y dentro del `try`.
- ✓ F-09, F-10, F-11, F-12 ciertos y corregidos. F-13: `pow(0, y>0)` está definido en GLSL; se protege
  igualmente. F-14: diferido el refresco; el caso de `trim` no se daba (la recién guardada es la última),
  protegido igualmente.
- ✓ R-01 histograma: clave antes de copiar; reproduciendo, como mucho una copia por segundo. R-02: geometría del
  vídeo por aviso de mpv (no 3 consultas por movimiento del ratón); refresco a 50 Hz reproduciendo y 8 Hz en
  pausa, con refresco inmediato al pausar o saltar. R-03: capa fija de la línea de tiempo en caché y miniatura
  del puntero reutilizada. R-04: ExifTool una vez por secuencia, miniaturas de la hoja en paralelo (4), sellado
  en memoria en el editor de marcas. R-05: tamaño y fecha leídos al explorar, `edge()` sin lista completa,
  miniaturas como QPixmap. R-06: un solo cálculo de estimación a la vez. R-08: base corregida en caché.
- ⚠ No hecho, a propósito: caché de miniaturas en disco (guardaría imágenes de las pruebas fuera del caso);
  R-07 (multicámara con dos reproductores) y R-09 (sombreador en dos pasadas, caché binaria) quedan para otra
  versión por su alcance.
- ✓ U-01 (Lucas eligió «Sí, tres modos»): modo Editar entre Ver y Pericial (Ctrl+3): herramientas de edición,
  exportación, lote, marcas y panel derecho; trabajo por tarjeta gráfica y modalidad «vista» (sin huella ni
  análisis al abrir; `_need_video` los pide al exportar); sin caso ni marcadores (`_EDIT_MENUS`,
  `_EDIT_ACTIONS`, `tools_mode()`).
- ✓ U-02: casillas con ✓, radio con punto, barras finas, flechas en desplegables y números, foco sin salto,
  rueda Jog vectorial (`JogWheel`), avisos que siguen al visor y aparecen con transición. U-03: límite del
  desplazamiento + minimapa a más de 3×, inercia del trackpad ignorada, Alt+rueda por muescas, J/K/L (bucle a
  Ctrl+L), densidad al momento. U-04: segmentos en la línea de tiempo (clic, doble clic, Supr, deshacer),
  estimación con peso objetivo, diálogo único (`dialogs/quick_form.py`) para GIF, imágenes a vídeo y audio.
- **[código]** `tests/test_v0120_auditoria.py` (24 pruebas).

## 0.12.1: revisión de la auditoría de la 0.12.0 (N-01…N-06)

- ✓ N-01 cierto: Ver y Editar programaban la huella (lectura completa) a los 2 s de abrir y ExifTool a los
  0,6 s. Ahora `_auto_hash()` solo la programa en la modalidad «analisis»; en Ver/Editar la etiqueta dice «se
  calcula al exportar o en modo Pericial» y `_need_video`, la ficha técnica o pasar a Pericial la piden.
  `_request_meta()`: ExifTool no se lanza en Ver; se pide al pasar a Editar/Pericial o al abrir la ficha.
- ✓ N-02 cierto en parte: editar (doble clic) y quitar (Supr) un segmento desde la línea de tiempo tenían un
  rehacer vacío o por índice y no restauraban las asas. Ahora van por `_UNDOABLE` (foto completa de segmentos
  + A–B), como el resto. Los botones «Añadir tramo» y «Quitar» del panel ya eran deshacibles (no era cierto).
- ✓ N-03 cierto: la estimación del peso no seguía al tamaño, recorte, velocidad ni audio. `ProcessDialog
  .out_geometry()` calcula duración/ancho/alto/audio de salida y se recalcula con cada cambio;
  `VideoQualityRows.set_source(..., audio)` descuenta el audio solo si lo hay.
- ✓ N-04: atajos en orden visual (Ver Ctrl+1, Editar Ctrl+2, Pericial Ctrl+3); `test_v0110_botones.py` recorre
  también «editar». No cierto: `quick_form` ya encaja en pantallas pequeñas por el filtro global de `ui/fit.py`
  (llamar a `fit_window` antes de `exec` no haría nada, la ventana aún no es visible).
- ✓ N-05 cierto: `float("N/A")` en `concat_reencode`; ahora `media.fnum` con la duración del flujo de reserva.
  Lo mismo en la hoja de contactos (`f5_dialogs.list_samples`).
- ✓ N-06 cierto en parte: la pestaña de datos incrustados de `ProcessDialog` ya se desactivaba sin drawtext;
  el FFmpeg incluido en la app lo trae. Se añade un error claro en `_overlay_filter` (para lotes y otras
  rutas), `test_processing_chain` se salta si el FFmpeg del sistema no tiene drawtext y
  `test_h08_pending_entries_survive_restart` aísla también `HOME` y `APPDATA`.
- **[código]** `tests/test_v0121_revision.py` (9 pruebas).

## 0.13.0: recorte más fácil, botón derecho en la línea de tiempo, exportar como el anterior y ayuda

Petición de Lucas (19-12-2026). Dudas resueltas antes de empezar: en el menú, las dos formas de recortar sin
pérdida con su explicación al pasar el ratón; Ctrl+Z en marcadores y en el editor de marcas.
- ✓ Asas de extremo (`Timeline.edge_handles`, activas en Editar y Pericial): sin tramo, las asas se dibujan en
  el principio y el final; arrastrar una crea el tramo (el clic sin arrastrar no marca nada).
- ✓ Botón derecho en la línea de tiempo (`Timeline.menuRequested` → `MainWindow._timeline_menu`): ir, marcar
  inicio/final ahí, quitar tramo, «Recortar sin pérdida: corte inteligente (exacto)» y «sin recodificar nada»
  (con `toolTip`, `QMenu.setToolTipsVisible`), «Recortar con más opciones…», exportar este fotograma (y como el
  anterior), añadir marcador. `quick_cut()` usa `CutDialog.run_preset()` sin mostrar la ventana;
  `CutDialog.smart_possible()`; las opciones de la ventana de recorte también se explican al pasar el ratón.
- ✓ Corte inteligente exacto al final: la parte copiada se corta por número de fotogramas (`n_copy`,
  `-frames:v`) en vez de por tiempo; con fotogramas B se colaban el clave siguiente y un P (2 de más).
- ✓ Espacio: `SpaceKeyFilter` en la aplicación (ShortcutOverride + KeyPress) cuando la ventana principal está
  delante y el foco no está en un campo de texto; `space_pressed()`.
- ✓ Ctrl+Z: `ui/undo_keys.py` (`UndoKeyFilter`) en el editor de marcas y en la ventana principal: en el Mac
  el «Deshacer» del menú de la ventana principal y el del editor eran un atajo ambiguo y no se ejecutaba
  ninguno. Con el foco en un campo de texto sin nada que deshacer, deshace el cambio de la ventana
  (`text_can`); `undo_any` reenvía a la ventana delante si tiene su propia pila (`_forward_undo`).
- ✓ Exportar fotograma como el anterior (`export_frame_again`, Ctrl+Alt+E, botón `camera-repeat`):
  `_frame_export_prefs[ruta]` guarda opciones y carpeta por vídeo durante la sesión; sin preguntar,
  `unique_path`; si la carpeta ya no existe o es el primero del vídeo, pregunta.
- ✓ Barra superior: sin casilla en el menú contextual de la ventana (`toggleViewAction` oculta) y siempre
  visible tras `restoreState` y en `_apply_ui_mode` (Lucas la había ocultado sin querer).
- ✓ Ayuda con buscador (`help.py`, `dialogs/help_dialog.py`, F1 y botón «?» `circle-help`); el glosario pasa a
  Mayús+F1 y entra en la búsqueda. Regla en CLAUDE.md y prueba `test_help_is_up_to_date`.
- **[código]** `tests/test_v0130_edicion.py` (15 pruebas).


## 0.13.1: la versión de Windows vuelve a incluir ExifTool

Detectado al preparar el PC Windows ARM de Lucas (20-12-2026); Lucas pidió arreglarlo.
- ✓ `scripts/fetch_tools_windows.ps1`: `https://exiftool.org/exiftool-X_64.zip` da 404 (el ZIP de Windows se
  publica ahora en SourceForge), así que el paso fallaba con un simple `Write-Warning` y el ZIP portable salía
  sin ExifTool (Acerca de: «exiftool: no incluido»; ficha técnica sin EXIF/XMP/QuickTime/GPS ampliados;
  «Sanitizar» solo con FFmpeg). Ahora prueba SourceForge y después exiftool.org, comprueba la firma «PK» del ZIP
  (SourceForge puede devolver HTML) y, si aun así falla, deja una anotación `::warning` visible en GitHub
  Actions. Probado de principio a fin en Windows 11 ARM64 (ExifTool 13.69).
- ✓ Ayuda: novedades de la 0.13.1 y mención de ExifTool en «Ficha técnica».
- **[código]** `tests/test_v0131_exiftool.py` (4 pruebas).
## 0.13.2: las pruebas ya no se cierran de golpe en Windows

Lucas pidió investigarlo (20-12-2026). En Windows (x64 y ARM64; comprobado en GitHub Actions con
`windows-latest` y `windows-11-arm`: 3 de 5 ejecuciones de `tests/test_v0110.py` en cada uno) Python se cerraba
con «access violation» durante las pruebas con ventanas.
- ✓ Causa: libmpv para Windows lleva LuaJIT, que lanza excepciones SEH propias (0xE24C4A0x) como parte de su
  funcionamiento normal, en ráfagas al crear y cerrar reproductores. pytest activa siempre `faulthandler`
  (todos los hilos); en Windows su manejador de excepciones no ignora esos códigos y vuelca la pila de todos los
  hilos mientras siguen corriendo, y esa lectura insegura acaba en un «access violation». Reproducido sin la
  aplicación: crear y cerrar 60 `MpvWidget` con `faulthandler` activo se cierra casi siempre; sin él, 5 de 5 bien.
  El filtro de teclas de la 0.13.0 solo cambiaba el momento (con él se veía más), no era la causa.
- ✓ `tests/conftest.py`: en Windows se desactiva `faulthandler` al configurar pytest. La aplicación no lo usa,
  así que a los usuarios no les afectaba.
- ✓ `tests/test_v0131_exiftool.py`: la comprobación de versión pasa a usar la versión actual.
- Pendiente (Windows, no es un cierre): `test_modes_show_and_hide` (test_v0110), el enlace simbólico de
  `test_audit_0100` (Windows exige Modo de desarrollador) y la opacidad del sello de `test_f6` fallan en Windows;
  en GitHub las pruebas solo se pasan en Linux.
- **[código]** `tests/test_v0132_faulthandler.py` (2 pruebas).
## 0.13.3: lo que destapó pasar las pruebas en Windows

Lucas pidió investigar los 40 fallos que daba la batería completa en Windows 11 ARM64 (20-12-2026).
- ✓ Pruebas que se pisaban (21 de los 40): en Windows `config_dir()` va a %APPDATA% y la carpeta de casos a
  %USERPROFILE%\Documents, que las pruebas no aislaban (solo HOME): compartían settings.ini, caché de índices,
  casos y marcadores entre sí y con el usuario real del equipo. `conftest._config_aislada` les da a cada una su
  APPDATA, LOCALAPPDATA y USERPROFILE (al lado de tmp_path, no dentro).
- ✓ **[fallo real]** Análisis exacto: con FFmpeg 7+ (multihilo) la salida nula avisa «non monotonically
  increasing dts» desde otro hilo con tiempos repetidos o fotogramas B, y el aviso se colaba en medio de una
  línea de showinfo, que ya no se reconocía: faltaba ese fotograma en el índice (hasta 3 de cada 20 análisis
  con FFmpeg 8.1). `setpts=N/TB` tras cada showinfo: la salida nula recibe tiempos crecientes y no avisa. 30 de
  30 análisis correctos tras el cambio.
- ✓ **[fallo real, Windows]** `file_ident` usaba ctime 0 en Windows: una salida reescrita con el mismo tamaño
  y la misma fecha no se detectaba. Ahora lee la ChangeTime de NTFS (`_win_change_time`,
  GetFileInformationByHandleEx), que cambia con cualquier escritura como el ctime de macOS y Linux.
- ✓ **[fallo real]** Sin AVIF en Pillow (Windows ARM64) «Convertir fotos» daba KeyError: `photo_formats()` solo
  ofrece AVIF si `avif_available()`, y `_photo_bytes` avisa con un mensaje claro.
- ✓ Solo de las pruebas: enlaces simbólicos (Windows exige Modo de desarrollador: fixture
  `requiere_enlaces_simbolicos`, se saltan), límite de 1023 enlaces duros por archivo en NTFS, rutas con «\»,
  píxel fijo del sello que caía sobre el texto con otra letra, y letras de Windows con QT_QPA_PLATFORM=offscreen
  (`QT_QPA_FONTDIR`; sin ella Qt usa una letra de reserva mucho más ancha y fallaban las pruebas de «cabe»).
- **[código]** `tests/test_v0133_windows.py` (6 pruebas).## 0.13.4: fallos e interfaz de la revisión de la 0.13.3

Lucas pidió revisar todo el proyecto y aprobó el plan en dos versiones (22-12-2026): esta, con fallos e interfaz, y
la 0.13.5, con velocidad. Los nueve fallos se reprodujeron en la 0.13.3 antes de tocarlos.
- ✓ `ops.strip_metadata` crea la copia en un temporal propio y la publica al final (`_publish`): si ExifTool falla,
  la copia anterior sigue ahí. Antes `strip_photo_meta` la borraba antes de empezar.
- ✓ `_use_view`: al dejar una comparación se olvida lo cargado en ese reproductor y al volver se carga de nuevo; con
  `lavfi-complex` vacío se quedaba sin imagen.
- ✓ `media.human_time` redondea a milésimas antes de separar minutos y segundos.
- ✓ `ui/application.py` (`VisorApplication`): atiende QFileOpenEvent (Finder del Mac) en `event`, sin filtro global.
  `app.main` pasa todos los archivos de la línea de órdenes. Falta probarlo en un Mac real.
- ✓ Re Pág / Av Pág siempre pasan de archivo; escenas con Alt. «Archivo siguiente/anterior», también con fotos.
- ✓ `verify_hash` sin huella previa la calcula y avisa. En Ver, I/O/A/B solo muestran un mensaje.
- ✓ `_photo_folder` se relee si cambia la fecha de la carpeta.
- ✓ Barra superior: `_fit_toolbar` pasa los botones a solo icono hasta que cabe todo; el botón «más» lleva icono propio.
- ✓ `theme.refresh_icons`: vuelve a dibujar todos los iconos creados con `theme.icon` (botones, menús y pestañas).
- ✓ Línea de tiempo: la última hora va a la izquierda de su marca. Panel derecho: cabe en su ancho mínimo.
- ✓ Sospechas confirmadas y corregidas: recientes en unidades de red (se comprueban en otro hilo), sombreador
  recordado por reproductor y no por ventana, datos impresos en 4K fuera del hilo de la interfaz (0,4-1 s) y varios
  archivos al abrir.
- Para la 0.13.5: huellas de una en una al exportar muchos fotogramas.
- **[código]** `tests/test_v0134_fallos.py`.

## 0.13.5: velocidad

Segunda parte del plan aprobado por Lucas (22-12-2026). Medido en Linux, 4 CPU y sin gráfica; en su equipo los tiempos
serán otros. Las huellas, el registro de custodia y la numeración de fotogramas no se tocan.
- ✓ Arranque: de 0,87-1,27 s a 0,65-0,71 s hasta ver la ventana (sin contar cargar los módulos). Los filtros de
  eventos de toda la aplicación (`ui/fit.py` y `ui/undo_keys.py`) se instalan al final (`_install_filters`):
  construir la ventana genera unos 18.000 eventos y todos pasaban por Python. Los codificadores por hardware se buscan
  1,5 s después.
- ✓ Fotos giradas y HEIC: la copia para el visor es un TIFF sin comprimir con su perfil de color. Prepararla baja de
  1,4-1,8 s a 0,15 s (12 MP girada) y de 1,8 s a 0,6 s (HEIC). Mismos píxeles en Pillow, FFmpeg y mpv, y misma
  exportación. Con transparencia, o a partir de 200 MB, sigue siendo PNG. Como ocupa más disco, `_trim_view_copies`
  borra las más antiguas a partir de 1,5 GB.
- ✓ «Auto: todo el vídeo»: 40 fotogramas de tres en tres (`ops.sample_luma`), de 7,5 s a 4,3 s; mismos datos.
- ✓ Fallo encontrado al pasar las pruebas: al completarse solos la huella o el fotograma exacto de un marcador se
  anotaba un paso de deshacer «Editar marcador». `_markers_undo_note` ya solo mira lo que cambia la persona.
- Descartado: huellas en paralelo al exportar muchos fotogramas. Con 100 fotogramas son 0,3 s frente a 6,2 s de
  extracción; no compensa tocar la custodia.
- **[código]** `tests/test_v0135_velocidad.py`.

## 0.14.0: grabadores, HDR y más formatos

Pedido por Lucas (22-12-2026): los tres puntos propuestos y toda la compatibilidad posible sin riesgo, también en
fotografías. Probado con unas 60 grabaciones y 100 fotos reales de colecciones públicas (no se incluyen en el repositorio).
- ✓ `services/dvr.py`: formato de bloques de Xiongmai (XMeye), variantes FC/FD/FA y FD/FC/F0: vídeo, audio G.711, fecha
  y frecuencia. 13 grabaciones reales copiadas sin errores. Vídeo estándar en envoltorios desconocidos, saltando la
  cabecera (`-skip_initial_bytes`). MP4 que dicen H.264 y llevan H.265.
- ✓ La copia se decodifica antes de entregarse (`_check_picture`): si el vídeo está cifrado o dañado no se guarda.
- ✓ La copia lleva la etiqueta `VP_TIEMPOS=reconstruidos`; `media.times_rebuilt` la trata como un flujo sin contenedor
  (semáforo en aviso). Una grabación así no conserva ficha en la pestaña: FFmpeg lee basura en ella.
- ✓ Cerrados, solo se explican: Hikvision «4HKH», el códec 11 de Dahua, .vgz, .VVF, .AJP, .xba, .sec, .tfs.
- ✓ HDR: `ops.hdr_filters` (BT.2408, blanco a 203 cd/m², `tonemap=mobius`) en fotogramas, secuencias, GIF, hojas de
  contactos y perfiles de 8 bits. Un gris de referencia de 190 salía 161 con otros colores; ahora 184.
- ✓ `services/embedded.py`: fotos en movimiento, Live Photos, imágenes múltiples y profundidad.
- ✓ JPEG XR (`imagecodecs`) y DICOM (`pydicom`); vista previa incrustada si LibRaw no puede con un RAW.
- ✓ Listas de extensiones únicas en `media.VIDEO_EXTS` e `IMAGE_EXTS`.
- No es posible: GPR de GoPro (LibRaw no lo descomprime y no trae vista previa útil), .ari, .cam y .lri. EPS necesitaría
  Ghostscript. AV2: FFmpeg aún no lo lee. Pendiente: miniaturas de la biblioteca de vídeos HDR sin convertir.
- **[código]** `tests/test_v0140_formatos.py`.

## 0.14.1: seis fallos de manejo

Encontrados al usar la 0.14.0 como lo haría un perito; Lucas eligió corregirlos antes que las mejoras de comodidad
(23-12-2026), que quedan para la 0.15.0.
- ✓ Distancia: Qt sigue el idioma del sistema y tomaba el punto por separador de miles (25.5 daba 255 en español, y
  25,5 daba 255 en inglés). `ui/decimal_spin.py` (`DecimalSpinBox`) sustituye a `QDoubleSpinBox` en todo el programa: un
  solo separador es siempre el decimal; «1.250,75» y «1,250.75» valen 1250.75; lo ambiguo no se acepta.
- ✓ Tramo, segmentos, A, B, distancia y su origen: `library/work_store.py` los guarda por archivo en `trabajo.json` del
  caso, con número de fotograma y tiempo (manda el tiempo si cambia el índice). No se escribe hasta haber leído lo
  guardado (`_work_path`), para no pisarlo. Si cambia la firma del archivo no se recuperan. En privacidad, solo memoria.
- ✓ Teclas con el foco en una lista: `ui/video_keys.py` deja a la lista arriba, abajo, Intro, F2, Supr y Ctrl+A; el
  resto llega a la ventana.
- ✓ Casilla «Fotograma»: Intro y Escape devuelven el foco al visor; salir de ella sin escribir no mueve el vídeo.
- ✓ Panel Medir: el texto de la velocidad se parte en líneas.
- ✓ Archivo que FFmpeg no abre (`MediaState.unreadable`): visor en negro, contadores a cero y exportación desactivada
  antes de mostrar el aviso. «Crear copia legible» sigue disponible.
- **[código]** `tests/test_v0141_uso.py`.

## 0.15.0: proporción, ir a un tiempo y comodidad

Dos ideas de VLC elegidas por Lucas (23-12-2026) y las mejoras de comodidad del informe de uso de la 0.14.0.
- ✓ Proporción: `services/aspect.py`. Un fotograma de un vídeo de 704×576 con píxeles 16:11 salía un 31 % estrechado.
  En pantalla corrige mpv (`video-aspect-override`); al exportar se añade `_proporcion` junto al original, que no cambia.
  Secuencia: subcarpeta `proporcion_corregida`. GIF, hoja de contactos, anotaciones, comparación y multicámara salen
  corregidos. La copia amplía un solo lado: no pierde píxeles. La elegida se guarda por vídeo (`work_store`, `aspect`) y
  se declara al recodificar (`setsar`). Recorte sin pérdida y cambio de formato conservan la del archivo.
- ✓ Ir a un tiempo: `dialogs/goto_dialog.py`, Ctrl+Mayús+G o clic en el tiempo.
- ✓ Paneles: de 330 y 341 px a 264 y unos 300; a 1440 px de ancho la imagen pasa de 757 a 862 px. Se aplica una sola vez
  a quien ya tenía distribución guardada (`ui/panels_narrow`). Tecla H (`toggle_panels`), sin tocar las preferencias.
- ✓ Menús: Ver, Reproducir, Analizar y Comparar. Editar vídeo y Exportar en la barra son menús aparte con las mismas
  acciones (en macOS un menú no puede estar en dos sitios); su visibilidad la lleva `_menu_state`.
- ✓ Registro: `services/log_view.py` prepara el resumen y el anexo. Una clave sin nombre conocido sale con el suyo y las
  líneas dañadas siguen en rojo. `registro_custodia.jsonl` y el CSV no cambian.
- ✓ Detalles: lista sin columna Tipo y con el nombre a lo ancho, botones del tramo según haya tramo, avisos completos
  (`dialogs/notices_dialog.py`), histograma sin textos pisados, «Anotar», «Medir velocidad…» en el buscador.
- Para después (informe de uso): unir las dos formas de comparar cámaras e informe único del caso.
- **[código]** `tests/test_v0150_comodidad.py`.
- **[nativo]** `scripts/check_open_macos.sh`, en cada compilación para Mac: el sistema manda abrir un archivo (`open -a`,
  el mismo aviso que «Abrir con» y el doble clic) con la aplicación cerrada y ya abierta, y se mira que se vea.

## 0.15.1: versión y autor siempre a la vista

Petición de Lucas (23-12-2026): la versión y el texto del autor, «10815.7 + IA», siempre visibles abajo a la izquierda.
- ✓ `ui/status_bar.py` (`StatusBar`): el rótulo tiene su hueco reservado con el margen izquierdo de la barra. Con
  `addWidget`, Qt lo escondía cada vez que salía un mensaje pasajero; ahora los mensajes se pintan a su derecha.
- ✓ El texto sale de `APP_SIGNATURE` (`visorpericial/__init__.py`), así que sigue solo a `APP_VERSION`. El autor también
  está en Ayuda > Acerca de.
- En pantalla completa se oculta con el resto de las barras, a propósito: ahí solo se ve la imagen.
- **[código]** `tests/test_v0151_version.py`.

## 0.15.2: auditoría de toda la aplicación

Petición de Lucas (24-12-2026): revisar botones, herramientas, exportaciones, rendimiento y conversión de fotos y vídeos, y
arreglar lo que esté mal. Se probó con vídeos que llevan su número de fotograma dibujado (24 formatos y códecs), con matrices
de conversión (23 fotos × 8 formatos con y sin limpiar, 200 cambios de contenedor, 230 recodificaciones, 120 procesados, 525
operaciones de audio, giro y exportación) y con FFmpeg 6.1 y 8.1 (el que lleva la aplicación).

- ✓ **Fotograma exacto en todos los formatos** (`operations.decode_seek`). «-ss» en TS, MTS, MPG y VOB cae en mitad de un
  grupo y salía el siguiente fotograma clave; en MP4 con grupos abiertos (H.265) fallaba justo antes de un clave; en AVI con
  fotogramas B, dos antes. Ahora se salta antes de un clave conocido (`media.key_before`) y se descarta por el tiempo
  grabado («-copyts» y «trim»). Afecta a fotogramas, series, tramos recodificados, GIF y hoja de contactos.
- ✓ **Origen de tiempos del visor** (`MainWindow._time_base`): mpv y FFmpeg no cuentan desde el mismo punto en los MKV cuyo
  sonido empieza antes que la imagen; se veía el fotograma siguiente al indicado. `hr_seek_demuxer_offset` evita pasarse de
  largo en grupos abiertos (los saltos exactos pasan de 122 a 142 ms de mediana en 1080p).
- ✓ Índice rápido de MPG y VOB completo (faltaban fotogramas sin tiempo propio) e igual al del análisis; caché renovada.
- ✓ Corte sin recodificar y corte inteligente exactos en MKV, TS, WMV y FLV; grupos abiertos; comprobación antes de publicar
  (`_check_smart`). El H.264 con grupos abiertos no se puede unir bien y se rechaza con una explicación.
- ✓ Copias sin recodificar (`copy_plan`): pistas que no caben, subtítulos convertidos, «+genpts» en AVI y MPG, H.264 a AVI y
  comprobación de que la copia se puede leer. Las pistas no copiadas quedan en el registro (`pistas_no_copiadas`).
- ✓ Fotos: orientación al limpiar, BMP y RAW; 16 bits, CMYK, Lab y transparencia; la limpieza se hace antes de publicar.
- ✓ Audio: sustituir no corta el vídeo; normalizar un audio en silencio se explica. Unir vídeos girados o con píxel no
  cuadrado; vídeo a partir de fotos de distinto tamaño u orientación.
- ✓ Errores de FFmpeg explicados (`explain_error`, `short_error`); MP4 sin índice; regla de la línea de tiempo sin textos pisados.
- ✓ Rendimiento: arranque (1,1 s), primera imagen, cambio de archivo y memoria, sin cambios. Convertir 12 fotos de 12 MP a PNG
  pasa de 33 a 9 s (varias a la vez).
- ⚠ En AVI con fotogramas B el corte sin recodificar puede perder el penúltimo fotograma (AVI no guarda sus tiempos).
- ⚠ Flujos sin contenedor con fotogramas B: solo se pueden pasar a MP4 o MOV, y se avisa.
- **[código]** `tests/test_v0152_auditoria.py`. **[simulada]** `scripts/audit_gui.py`, puesto al día con los modos actuales.

## 0.16.0: seis funciones nuevas

Petición de Lucas (24-12-2026), tras la lista de propuestas de la auditoría: «hazlo todo», sin romper nada de lo anterior.

- ✓ **Reparar MP4 y MOV sin índice** (`services/repair.py`, `aac.py`, `aac_tables.py`). Recorre los datos fotograma a fotograma y
  rehace el índice con los parámetros de otro vídeo de la misma cámara; si el índice está fuera de sitio, usa el original. El
  tamaño de cada trozo de sonido AAC se conoce leyendo sus códigos. Tiempos marcados como reconstruidos.
- ✓ **Datos de la cámara** (`services/telemetry.py`, `dialogs/telemetry_dialog.py`, `ui/time_plot.py`): ExifTool «-ee3». La unidad de la
  velocidad se comprueba con la que sale de las posiciones. Nada se interpola. CSV, GPX, sobre el vídeo y en los datos impresos.
- ✓ **Momentos con movimiento** (`services/motion.py`): 5 imágenes por segundo, o solo fotogramas clave; descuenta luz y ruido.
- ✓ **Informe del caso** (`services/case_report.py`): PDF con páginas numeradas; lo escrito se guarda en `informe.json`.
- ✓ **Mejorar la escucha** (`services/listen.py`): la misma cadena para mpv y para la copia. `afftdn` retrasa 25 ms a 48 kHz: se
  compensa. Sin medir el ruido de la grabación casi no hace nada, por eso se mide siempre.
- ✓ **RAW de GoPro** (`services/vc5.py`): seis muestras de GoPro (Hero5, 6, 7 y 9, Fusion) iguales píxel a píxel a `gpr_tools`.
- ✓ **Genetec .g64** (`services/genetec.py`): estructura según el lector de VLC; tiempos de los paquetes RTP de la cámara.
- ✓ Corregido un cierre de golpe al cerrar la ventana con un salto pendiente: la orden llegaba a mpv ya cerrado. Venía de antes.
- ⚠ Genetec: sin muestras reales públicas; probado solo con archivos creados con esa estructura. `.g64x` comprimido o cifrado, no.
- ⚠ Reparar sin referencia: sin sonido y solo si la cámara repite sus parámetros dentro del vídeo.
- **[código]** `tests/test_v0160_*.py`. **[simulada]** `scripts/audit_gui.py`, con las funciones nuevas.

## 0.16.1: rendimiento

Petición de Lucas (24-12-2026): que la aplicación se abra muy rápido y sea muy fluida, sin perder funciones ni capacidad.
Primero se midió, con un medidor dentro del programa (`services/bench.py`, `--medir resultado.json`) que se puede pasar en
cualquier equipo con el programa ya empaquetado, sin tocar la configuración ni los casos del usuario.

| Medida (nube, Linux, 4 CPU, sin tarjeta gráfica; mediana) | 0.16.0 | 0.16.1 |
|---|---|---|
| Abrir un vídeo 1080p hasta ver la imagen | 460–590 ms | 130–220 ms |
| Abrir un vídeo 4K | 670–780 ms | 230 ms |
| Abrir una foto de 12 MP | 450–670 ms | 105–165 ms |
| Mayor parón de la ventana al abrir | 210–370 ms | 25–65 ms |
| Mayor parón al arrastrar la línea de tiempo | 230 ms | 20–30 ms |
| Imágenes al arrastrar 2 s (1080p) | 48 | 73 |
| Pasar a Editar | 325 ms | 50 ms |
| Abrir la ficha técnica | 220 ms | 115 ms |

- ✓ **La ventana esperaba a mpv** (`player.Player`): el refresco le preguntaba el tiempo y la pausa, y le mandaba ajustes, justo
  cuando mpv abría un archivo o saltaba y no contestaba. Ahora mpv avisa y se usa lo último avisado; en pausa se sigue preguntando,
  para que el fotograma que se exporta o se mide sea exactamente el que tiene mpv.
- ✓ **Histograma** (`MpvWidget.grab_small`): copiaba el fotograma entero parando la ventana, una vez por segundo al reproducir.
- ✓ Archivos con los que se arranca (doble clic): se abren en cuanto se puede dibujar, sin 200 ms fijos.
- ✓ La versión de FFmpeg, que pide el registro de custodia, se lee en segundo plano tras arrancar.
- ✓ Ficha técnica: solo mide las primeras filas de la tabla de fotogramas.
- ✓ Corregido: «Decodificación por software» salía siempre; se leía una opción de mpv que no existe.
- **[código]** `tests/test_v0161_fluidez.py`.

## 0.16.2: arranque y exportaciones que no terminaban

Medido en el Windows de Lucas (ARM en máquina virtual, el programa x64 va traducido): de la 0.16.0 a la 0.16.1 casi todo mejoró
menos el arranque (2,5 → 2,4 s desde fuera), y casi todo ese tiempo era crear la ventana. Con un perfil en ese equipo:

- ✓ **Letras** (`theme.families`): se pedía «SF Mono» y «Menlo» también en Windows; al no existir, Qt repasa todas las letras
  instaladas. Ahora solo se piden las que trae cada sistema.
- ✓ **Símbolos «▾» y «⋯»**: Segoe UI no los tiene y Qt cargaba las 140 letras instaladas para encontrarlos (0,4–0,6 s). La flecha
  de los botones con menú se dibuja (`ui/menu_button.py`), «⋯» pasa a «…» y las rutas de menú usan «›». Los símbolos de aviso
  (⚠, ✓) se preparan en segundo plano con la ventana ya a la vista. Una prueba impide que vuelva a colarse otro.
- ✓ **Registro de un caso nuevo** (`CaseFolder(later=True)`): «Caso abierto» se anota, con su hora, al acabar el primer trabajo de
  fondo o antes de la primera anotación, lectura o cierre. Preguntar la versión de FFmpeg y del sistema retrasaba la ventana.
- ✓ **Pillow** se carga con la ventana ya a la vista; los **iconos** se leen del disco una sola vez.
- ✓ **Corregido, importante: el codificador AAC de FFmpeg 9.1 puede no terminar nunca.** Su método nuevo por defecto («nmr») entra
  en un bucle sin fin con algunos sonidos (un pitido tras un silencio, mono, 192 kb/s). Se veía al recodificar un tramo de MPG o
  VOB en Windows; en la nube no, porque allí FFmpeg era anterior. `operations.steady_aac` fija «twoloop», el de siempre, en todas
  las exportaciones. Afectaba también a la 0.15.2.
- ✓ **Corregido**: en Windows la memoria del diagnóstico salía siempre 0 (identificador del proceso cortado a 32 bits).
- ✓ GitHub pasa ahora las pruebas también en Windows x64, con el FFmpeg y la libmpv que lleva el paquete.
- **[código]** `tests/test_v0162_arranque.py`.

Medido en el Windows de Lucas con el programa empaquetado (medianas de 3 a 5 pasadas alternadas):

| Medida | 0.16.0 | 0.16.2 |
|---|---|---|
| Ventana a la vista | 2255 ms | 1820 ms |
| Abrir un vídeo 1080p / 4K | 678 / 1453 ms | 570 / 1107 ms |
| Ver una foto de 12 MP (mirando los píxeles) | 510 ms | 293 ms |
| Mayor parón al arrastrar, 1080p / 4K | 251 / 203 ms | 42 / 38 ms |
| Pasar a Editar | 817 ms | 196 ms |
| Abrir la ficha técnica | 1167 ms | 735 ms |

Sin mejora clara: saltos exactos y fotogramas descartados al reproducir 4K. Recorrido por todos los botones: 163 pasos, 1225
archivos, 0 problemas.

Pendiente: `--medir` deja su carpeta temporal con `settings.ini` (hecho en la 0.16.3).

## 0.16.3: fiabilidad

- ✓ **Corregido, importante: copias sin recodificar de AVI con fotogramas B** (`operations._show_order`, `_avi_cut`,
  `_keep_order`). AVI guarda los fotogramas en el orden en que se decodifican y sin decir cuándo se ve cada uno. Dos fallos:
  - *Último fotograma*: al cortar, un fotograma B se guarda detrás del siguiente de referencia; se paraba por tiempo y quedaba
    fuera el último pedido y dentro uno posterior. Como el número cuadraba, no se avisaba (13 de 24 cortes de prueba).
  - *Orden*: «+genpts» ponía a cada fotograma el tiempo de otro. Un programa que haga caso a los tiempos del MP4 o MKV
    va adelante y atrás. Afectaba también a cambiar de formato, girar, el sonido, los
    capítulos y el corte inteligente.
  - Ahora se lee antes el orden con el filtro «dts2pts» de FFmpeg. Ese filtro falla en unos pocos fotogramas al acabarse la
    lectura y, con grupos abiertos, al empezar a mitad; se compara con otra lectura más larga (o desde el principio) y se
    corrigen con «setts». Si no se puede saber el orden, la copia se hace y se dice.
  - Solo se lee de más en AVI con fotogramas B. En MPEG-4 (Xvid) y MPEG-2 basta con contar bien cuánto copiar.
- ✓ **Registro de errores** (`services/errlog.py`, Ayuda > Registro de errores): errores no previstos de la ventana y de los
  hilos, tareas que fallan (no las canceladas) y cierres de golpe, que se descubren al volver a abrir por una señal que solo se
  borra al cerrar bien. Sin rutas: se cambian por «…» y la extensión. 512 KB y se conserva el anterior. No usa «faulthandler»: en
  Windows choca con LuaJIT, que va dentro de libmpv (ver `tests/conftest.py`).
- ✓ **Aviso de exportación parada** (`Job.stalled`, `TaskBar._check`): FFmpeg informa cada medio segundo aunque esté atascado; se
  mira si cambian los fotogramas, el tiempo o el tamaño. A los 2 minutos se avisa una vez y se ve abajo y en el Centro de
  tareas. No se cancela sola: hay pasos lentos que no dan señales.
- ✓ **Componentes con versión fija** y huella comprobada, con copia propia: [COMPONENTES.md](COMPONENTES.md).
- ✓ **Corregido, importante en el Mac: ExifTool iba dentro, pero no se encontraba** (estaba en `exiftool/bin`, y sin sus módulos).
  La comprobación del paquete lo daba por bueno porque usaba el que hay instalado en el equipo que compila. Ahora va el oficial,
  y la comprobación exige que FFmpeg, ffprobe y ExifTool sean los de dentro. En Windows no pasaba.
- ✓ `--medir` ya no deja su carpeta temporal.
- **[código]** `tests/test_v0163_avi.py`, `test_v0163_registro.py`, `test_v0163_componentes.py`.

## 0.16.4: la ventana principal, repartida por temas

`mainwindow.py` tenía 7.868 líneas. Ahora tiene unas 400 y el resto está en `visorpericial/window/`, un archivo por tema
(27, ninguno de más de 600 líneas). No cambia nada de lo que hace la aplicación.

- Cada archivo es una clase `…Mixin` que `MainWindow` reúne, como ya se hacía con `f6_mixin`, `f7_mixin` y `f16_mixin`. Lo común va en
  `window/common.py` (filtros, velocidades, atajos) y `window/widgets.py` (botones, barras y etiquetas).
- **Los avisos de Qt (`keyPressEvent`, `closeEvent`, `resizeEvent`…) se quedan en `mainwindow.py`**: las partes van detrás de
  `QMainWindow` y Qt llamaría a la suya, sin error. Por lo mismo, ninguna parte puede usar un nombre que ya tenga Qt ni
  otra parte. Lo comprueba `tests/test_v0164_ventana.py`.
- El reparto se hizo con un programa, sin reescribir a mano, y se comparó con la 0.16.3: las 389 piezas de la clase y las 16
  sueltas son iguales (solo cambia desde dónde se importa), cada nombre que usan apunta a lo mismo y no falta ningún
  comentario, salvo los títulos de sección.
- La prueba que busca botones conectados a métodos con opciones miraba clase por clase; ahora mira la ventana entera.
- Para una función nueva: en el archivo de su tema; si no encaja en ninguno, uno nuevo.
- **[código]** `tests/test_v0164_ventana.py`.

## 0.17.0: aclarar matrículas; huella y análisis más rápidos

Petición de Lucas (25-12-2026): las propuestas A y D, sin sacrificar el rendimiento ni el arranque.

- ✓ **Aclarar matrícula o detalle** (Analizar y botón derecho en la imagen; `services/clarify.py`, `dialogs/clarify_dialog.py`,
  `window/clarify.py`). Se marcan las cuatro esquinas en un fotograma; se busca la zona en los de alrededor y se unen.
  - *Buscar*: correlación normalizada (FFT) cerca de donde se espera y, si no aparece, más lejos. *Afinar*: Lucas-Kanade
    inverso, primero el sitio y luego tamaño e inclinación. Segunda vuelta contra la mediana de todos, que es mejor modelo que un
    fotograma con ruido. La referencia no se mueve: las esquinas son las marcadas.
  - *Apartar*: una matrícula distinta coincide 0,91–0,96, por el marco; la buena, 0,99. Por eso el límite no es fijo: se
    compara con lo que coinciden las demás. Se apartan también las tapadas, las repetidas y las que se salen.
  - *Unir*: media o mediana, luz igualada, enderezado con la medida real de la placa (Reglamento General de Vehículos, anexo XVIII).
  - *Guardar*: copia derivada, fotograma suelto con el mismo encuadre y ficha; en el registro, qué fotogramas, dónde se ha colocado
    cada uno y todos los ajustes. Con el mismo vídeo y las mismas opciones sale la misma imagen, bit a bit.
  - Solo NumPy y Pillow, que ya iban en el programa. Se cargan al usarla: nada en el arranque (hay una prueba).
  - Se parte del original: del visor solo se aplican el giro y el desentrelazado.
- ✓ **Huella** (`hashing._digest`): una lectura y un hilo por huella. SHA-256 y MD5 salen iguales.
- ✓ **Análisis de fotogramas** (`media._read_frames`): «showinfo» calculaba media y desviación de cada fotograma, que no se usan. Ahora
  solo da tiempos y tipos, y las sumas las hace «framecrc». Es el mismo Adler-32 en 20 formatos de píxel, comprobados uno a uno; con
  otro formato, o si algo no cuadra, se repite como antes. Al aprovechar más procesador, frenaba la reproducción de un 4K
  mientras se analizaba (60 imágenes perdidas en 5 s, frente a unas 20): ahora va con prioridad baja (`tools.popen(low=True)`), como
  la tira de miniaturas, y se pierden menos que en la 0.16.4.
- ✓ Las listas con casillas llevan la misma casilla que el resto: en el tema oscuro no se distinguían las vacías.
- ✓ **Corregido** (venía de antes): si la ventana se cerraba en su primer segundo y medio, un trabajo de fondo podía empezar ya
  cerrada y el proceso acababa de golpe. Salía en 4 de cada 60 repeticiones de una prueba, también con la 0.16.4.
- ✓ **Corregido** (venía de antes): «Repetir los últimos segundos» (R). Mientras mpv salta atrás, la posición y la pausa que se leen
  son las de antes (`Player._get_property`), y la repetición se daba por terminada: fallaba 6–7 de cada 25 veces en la nube y 3–4 en
  el PC de Lucas. `_check_replay` espera ahora a que el salto llegue: 0 fallos en 60.
- **[código]** `tests/test_v0170_matriculas.py`, `test_v0170_velocidad.py`. **[simulada]** recorrido por todos los botones: 0 problemas.

Medido en la nube (Linux, 4 procesadores, sin tarjeta gráfica; medianas de pasadas alternadas):

| Medida | 0.16.4 | 0.17.0 |
|---|---|---|
| Huella de 2 GB (SHA-256 y MD5) | 4,3 s | 2,8 s |
| Analizar 1080p / 4K con FFmpeg 9.1 | 4,4 / 4,5 s | 3,5 / 2,9 s |
| Arranque hasta la ventana (21 pasadas) | 781 ms | 706 ms (la diferencia es ruido) |
| Imágenes perdidas al reproducir 4K mientras se analiza (5 s; 12 y 6 pasadas) | 17 | 3 |
| Aclarar una matrícula con 25 fotogramas de 960×540 | — | 0,6–1 s |


- Para probar con ventana en la nube: `QT_QPA_PLATFORM=xcb` con Xvfb, o «offscreen» sin `DISPLAY`. Con «offscreen» y `DISPLAY` a la
  vez, libmpv no puede dibujar y las pruebas se cierran de golpe (también en la 0.16.4). A la aplicación no le afecta.

## 0.17.1: la ayuda, revisada entera

Petición de Lucas (25-12-2026): comprobar que la ayuda está al día y mejorarla.

- ✓ **Comprobada con la ventana real**: las opciones de todos los menús en los tres modos frente a lo que decía la ayuda. Estaba
  mal o faltaba: la rueda Jog no se ve de entrada; los marcadores con N son solo de Pericial; los segmentos exportados empiezan en
  el fotograma clave anterior; el botón de los segmentos se llama «Exportar…»; y no se explicaban las cámaras sincronizadas, la
  comparación con otro vídeo, el trabajo en lote, la carpeta vigilada, el sonido y los subtítulos, la cronología, la sensibilidad
  de una medición, el gestor de casos, la sesión, el manifiesto ni los colores de la línea de tiempo.
- ✓ **`help.py`**: apartados en grupos; `[[Título]]` enlaza con otro apartado y `{{Menú > Opción}}` escribe una ruta de menú. Las
  novedades antiguas pasan a `help_history.py`. En el Mac los atajos se leen con Cmd.
- ✓ **Buscador**: puntúa título, claves y texto; quita terminaciones («recorto», «recortes»); si ningún apartado tiene todas las
  palabras, da los que tienen más; marca lo encontrado. Busca también en los atajos y en el glosario.
- ✓ **Para que no se quede antigua**: una prueba falla si se añade una opción de menú sin explicarla en la ayuda, si la ayuda nombra
  un menú que no existe o si un enlace no lleva a ningún sitio.
- ✓ **Corregido** (venía de antes): «Reparar vídeo o crear copia legible» se quedaba desactivado con un vídeo que no se puede ver. La
  opción cambió de nombre en la 0.16.0 y `_menu_state` la buscaba por el antiguo.
- **[código]** `tests/test_v0171_ayuda.py`.
