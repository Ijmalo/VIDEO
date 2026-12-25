"""Novedades de las versiones anteriores, para la ayuda (`help.py`). Al subir la versión, las novedades que había en
`help.py` pasan aquí, arriba del todo, con su número en un <h3>."""
from __future__ import annotations

HISTORY = """<h3>0.17.0</h3>
<ul><li><b>Aclarar una matrícula</b> u otro detalle (Analizar): une varios fotogramas en una imagen más limpia y la pone
recta. Vea [[Aclarar una matrícula u otro detalle]].</li>
<li><b>Huella más rápida</b>: SHA-256 y MD5 se calculan a la vez. El resultado es el mismo.</li>
<li><b>Análisis de fotogramas más rápido</b>, con exactamente el mismo resultado. Frena menos el vídeo que se está viendo.</li>
<li><b>Corregido</b>: «Repetir los últimos segundos» (R) a veces terminaba nada más empezar y el vídeo seguía sin
pararse.</li>
<li>En las listas con casillas se distinguen mejor las marcadas de las que no lo están.</li></ul>
<h3>0.16.4</h3>
<p>Versión de <b>mantenimiento</b>: el código de la ventana principal, que estaba en un solo archivo muy grande, se
ha repartido por temas para que sea más fácil corregirlo y mejorarlo. La aplicación hace lo mismo que la 0.16.3.</p>
<h3>0.16.3</h3>
<p>Versión de <b>fiabilidad</b>:</p>
<ul><li><b>Corregido, importante</b>: las copias y los recortes sin recodificar de algunos AVI (los que usan fotogramas B)
podían llevar otro fotograma en lugar del último pedido, sin avisar, y en MP4 o MKV otros programas podían mostrar los
fotogramas en otro orden. Ahora están todos y cada uno en su momento. <b>Si hizo copias o recortes sin recodificar de un
AVI con una versión anterior, repítalos.</b></li>
<li><b>Corregido en el Mac</b>: ExifTool iba incluido, pero la aplicación no lo encontraba. Sin él faltaban los metadatos
completos (EXIF, GPS), los datos de la cámara y la limpieza completa de metadatos. En Windows no pasaba.</li>
<li><b>Registro de errores</b> (menú Ayuda): si algo falla o el programa se cierra de golpe, queda anotado con el detalle,
sin rutas ni nombres de archivos, para poder enviarlo.</li>
<li><b>Aviso si una exportación no avanza</b>: abajo se lee desde cuándo está parada, y usted decide si espera o la
cancela.</li>
<li><b>Componentes fijos</b>: todas las compilaciones llevan el mismo FFmpeg y el mismo visor de vídeo.</li></ul>
<h3>0.16.2</h3>
<ul><li><b>Arranque</b>: la ventana aparece antes, sobre todo en Windows.</li>
<li><b>Corregido</b>: al recortar o convertir algunos vídeos con sonido AAC (por ejemplo, MPG y VOB en Windows), la
exportación podía quedarse parada sin terminar nunca.</li>
<li><b>Corregido</b>: en Windows, el diagnóstico de rendimiento anotaba siempre 0 de memoria.</li></ul>
<h3>0.16.1</h3>
<p>Versión de <b>velocidad</b>. Hace lo mismo que antes, con menos esperas:</p>
<ul><li><b>Abrir archivos</b>: la imagen aparece antes y la ventana sigue respondiendo mientras se abre.</li>
<li><b>Arrastrar la línea de tiempo</b>: sin parones y con más imágenes por segundo.</li>
<li><b>Editar y Pericial</b>: se pasa de un modo a otro al momento, y el histograma ya no frena la reproducción.</li>
<li><b>Abrir con doble clic</b> desde el explorador: sin la espera fija del arranque.</li>
<li><b>Ficha técnica</b>: se abre antes en vídeos largos.</li>
<li><b>Corregido</b>: la barra de abajo decía siempre «Decodificación por software», aunque trabajara la tarjeta
gráfica.</li></ul>
<h3>0.16.0</h3>
<p>Seis funciones nuevas. Cada una tiene su apartado en esta ayuda:</p>
<ul><li><b>Reparar vídeos incompletos</b>: MP4 y MOV que no se abren porque la cámara se apagó de golpe o la copia se
cortó.</li>
<li><b>Datos de la cámara</b>: velocidad, posición, hora del GPS y aceleración de cámaras de coche y GoPro, junto al vídeo
y sobre él.</li>
<li><b>Informe del caso</b>: un solo PDF con archivos, huellas, imágenes con su pie, mediciones, cronología y
operaciones.</li>
<li><b>Buscar momentos con movimiento</b> en grabaciones largas de cámara fija.</li>
<li><b>Mejorar la escucha</b>: menos ruido, zumbido fuera, voz más clara y volumen igualado, sin tocar el original.</li>
<li><b>Más formatos</b>: fotos RAW de GoPro (.GPR) y grabaciones de Genetec (.g64).</li></ul>
<h3>0.15.2</h3>
<p>Revisión completa del programa:</p>
<ul><li><b>El fotograma exportado es siempre el que se ve</b>: en vídeos TS, MTS, M2TS, MPG y VOB podía salir otro,
hasta unos segundos después, y en muchos MKV la imagen iba un fotograma por delante del número indicado. <b>Si
exportó fotogramas o tramos de esos formatos, o midió sobre un MKV, con una versión anterior, repítalo.</b></li>
<li><b>Cortes</b>: el corte sin recodificar de MKV y WMV empezaba antes de lo indicado y el corte inteligente podía
llevar fotogramas de otro sitio. Ahora se comprueba antes de guardarlo; si no sale exacto, no se guarda.</li>
<li><b>Cambio de formato</b>: ya funciona con vídeos de GoPro, con código de tiempo o con subtítulos, y de MPG, VOB y
AVI a MKV. Las pistas que el formato elegido no admite se dejan fuera y se dice cuáles.</li>
<li><b>Fotos</b>: las verticales ya no salen tumbadas al limpiar los metadatos, al pasar a BMP o desde RAW; las de 16
bits, transparentes y CMYK conservan sus tonos; en lote se convierten varias a la vez.</li>
<li><b>Audio</b>: al sustituirlo por otro más corto, el vídeo se conserva entero.</li>
<li><b>Errores más claros</b>: los más comunes se explican, también cuando un MP4 está incompleto.</li></ul>
<h3>0.15.1</h3>
<ul><li><b>Versión y autor a la vista</b>: abajo a la izquierda de la ventana se lee siempre la versión del
programa y su autor. Los mensajes de la barra de estado salen a su lado, sin taparlos.</li></ul>
<h3>0.15.0</h3>
<ul><li><b>Proporción de la imagen</b>: los vídeos de cámara con píxeles no cuadrados salían estrechados al exportar
un fotograma. Ahora se crea además una copia corregida, y se puede elegir la proporción si el archivo no la indica
bien. Vea [[Proporción de la imagen]].</li>
<li><b>Ir a un tiempo</b>: Ctrl+Mayús+G, o un clic en el tiempo.</li>
<li><b>Más sitio para la imagen</b>: paneles más estrechos, y la tecla <b>H</b> oculta los dos.</li>
<li><b>Menús ordenados</b>: Ver se reparte en Ver, Reproducir, Analizar y Comparar; Editar vídeo y Exportar están
también en la barra de menús. Vea [[Dónde está cada cosa: los menús]].</li>
<li><b>Registro de custodia</b>: se lee como un resumen de una línea por operación, con el detalle técnico
aparte.</li>
<li><b>«Marcar» se llama «Anotar»</b>, para no confundirlo con marcar un tramo o un marcador.</li>
<li><b>Detalles</b>: los nombres de la lista se leen mejor, los botones del tramo solo se activan cuando hay tramo,
y los avisos con problemas se leen enteros.</li></ul>
<h3>0.14.1</h3>
<ul><li><b>Distancia mal leída</b>: en un equipo en español, escribir 25.5 metros se leía como 255 y la velocidad
salía diez veces mayor. Ahora el punto y la coma valen lo mismo. Si midió velocidades con una versión anterior
escribiendo la distancia con punto, compruébelas.</li>
<li><b>Lo marcado ya no se pierde</b>: el tramo, los segmentos y la medición de cada vídeo se guardan en el caso y
vuelven al abrirlo otra vez.</li>
<li><b>Teclado</b>: tras elegir un vídeo en la lista, las teclas actúan sobre el vídeo. En la casilla «Fotograma»,
Intro y Escape devuelven el teclado al vídeo.</li>
<li><b>Panel Medir</b>: la velocidad se ve entera.</li>
<li><b>Archivo dañado</b>: ya no quedan la imagen ni los datos del vídeo anterior.</li></ul>
<h3>0.14.0</h3>
<ul><li><b>Grabadores de videovigilancia</b>: si una grabación no se puede ver directamente, el programa
dice de qué grabador es y, cuando se puede, crea una copia que sí se ve, sin recodificar. Vea
[[Grabaciones de videovigilancia]].</li>
<li><b>Vídeos HDR</b> (iPhone, HDR10, Dolby Vision): los fotogramas, los GIF, las hojas de contactos y las copias
en H.264 ya salen con sus colores. Antes salían apagados.</li>
<li><b>Live Photos y fotos en movimiento</b>: en Exportar &gt; «Vídeo e imágenes que lleva dentro la foto…» se
saca el vídeo, y también las ráfagas, los pares 3D y los mapas de profundidad.</li>
<li><b>Más fotos</b>: JXR (capturas HDR de Windows), DICOM (imagen médica), INSP (360°) y más RAW.</li>
<li><b>Más vídeos</b> en las listas de «Abrir»: MOD, TOD, INSV, LRV, 3G2, M2V, WTV…</li></ul>
<h3>0.13.5</h3>
<ul><li>Fue una versión de <b>velocidad</b>: hace lo mismo que antes, en menos tiempo.</li>
<li><b>Arranque</b>: la ventana tarda menos en aparecer.</li>
<li><b>Fotos giradas y HEIC</b>: se abren bastante antes, con los mismos píxeles y colores.</li>
<li><b>Auto: todo el vídeo</b> tarda alrededor de la mitad, con el mismo resultado.</li>
<li>Las copias temporales de fotos ya no crecen sin límite al pasar muchas en una sesión.</li>
<li><b>Deshacer un marcador</b>: a veces había que pulsar Ctrl+Z dos veces; ahora basta una.</li></ul>
<h3>0.13.4</h3>
<ul><li><b>Copia sin metadatos</b>: si algo falla al crearla, la copia que hubiera antes con ese nombre se
conserva (antes se borraba).</li>
<li><b>Comparar con otro vídeo</b>: al ir a otra pestaña y volver, el vídeo ya no se queda en negro.</li>
<li><b>Tiempos</b>: ya no puede salir «00:00:60.000»; se escribe «00:01:00.000».</li>
<li><b>Mac</b>: «Abrir con» y el doble clic en el Finder abren el archivo. En Windows, si se abren varios a la
vez, se cargan todos.</li>
<li><b>Re Pág / Av Pág</b> pasan siempre de archivo. Los cambios de escena van con <b>Alt+Re Pág /
Alt+Av Pág</b>.</li>
<li>Con una foto abierta también funcionan «Archivo siguiente» y «Archivo anterior» de la lista.</li>
<li><b>Verificar integridad</b>: si aún no había huella, la calcula, la anota y lo explica.</li>
<li>En modo <b>Ver</b>, las teclas I, O, A y B ya no marcan nada ni lanzan análisis.</li>
<li>Las fotos que se añaden a una carpeta mientras se está viendo aparecen al pasar a la siguiente.</li>
<li><b>Ventanas estrechas</b>: los botones de la barra superior pasan a solo icono en vez de desaparecer.</li>
<li>Los iconos cambian de color con el tema, y los textos ya no se cortan en la línea de tiempo ni en el
panel derecho.</li>
<li>La ventana no se para al imprimir datos en un fotograma 4K, ni al arrancar si un archivo reciente está en
una unidad de red desconectada.</li></ul>
<h3>0.13.3</h3>
<ul><li>El <b>análisis exacto</b> ya no pierde fotogramas de vez en cuando: con las versiones recientes
de FFmpeg (las que van en Windows y Mac) a veces faltaba alguno en el índice, sobre todo en vídeos con
tiempos repetidos o fotogramas B.</li>
<li>En <b>Windows</b> se detecta también una copia exportada que alguien reescribe sin cambiar su tamaño ni
su fecha mientras se trabaja en un lote: no se da por buena ni se registra con una huella equivocada.</li>
<li><b>Convertir fotos</b>: AVIF solo aparece en la lista si el equipo puede guardarlo; si no, se explica y
se puede elegir otro formato (WebP o HEIC).</li>
<li>Las pruebas automáticas ya funcionan en Windows (0.13.2 y 0.13.3).</li></ul>
<h3>0.13.1</h3>
<ul><li>La versión de <b>Windows vuelve a incluir ExifTool</b>: desde que su web cambió el enlace de
descarga salía sin él, y la ficha técnica mostraba menos metadatos (EXIF, XMP, QuickTime, GPS). En
Ayuda &gt; Acerca de se ve la versión incluida.</li></ul>
<h3>0.13.0</h3>
<ul><li><b>Asas en los extremos</b> de la línea de tiempo (Editar y Pericial) para recortar
arrastrando.</li>
<li><b>Botón derecho en la línea de tiempo</b>: marcar inicio o final ahí, quitar el tramo, recortar sin
pérdida (corte inteligente o sin recodificar, explicados al pasar el ratón), exportar el fotograma y añadir
un marcador.</li>
<li><b>Exportar fotograma como el anterior</b> (Ctrl+Alt+E), independiente para cada vídeo.</li>
<li>La <b>barra espaciadora</b> reproduce o pausa siempre que la ventana esté delante.</li>
<li><b>Ctrl+Z</b> funciona en el editor de marcas (en el Mac no hacía nada) y, con el foco en un campo
sin nada que deshacer, deshace el último cambio de la ventana.</li>
<li>La barra superior con los modos ya no se puede ocultar sin querer.</li>
<li>Esta <b>ayuda</b>, con buscador (F1 o el botón «?»).</li></ul>"""
