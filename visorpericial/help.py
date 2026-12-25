"""Ayuda de la aplicación (F1 o el botón «?» de la barra superior).

REGLA DEL PROYECTO: esta ayuda se actualiza con los cambios y novedades de CADA versión. La prueba
`tests/test_v0130_edicion.py::test_help_is_up_to_date` falla si `NOVEDADES_VERSION` no coincide con
`APP_VERSION`: al subir la versión hay que revisar las secciones afectadas y la de novedades.

Cada sección es (título, palabras clave para el buscador, texto en HTML sencillo)."""
from __future__ import annotations

import html
import re

NOVEDADES_VERSION = "0.17.0"

SECTIONS: list[tuple[str, str, str]] = [
    ("Qué es Visor Pericial", "inicio introducción para qué sirve",
     """<p><b>Visor Pericial</b> es un visor y editor de vídeo y fotografía pensado para el trabajo pericial:
     permite ver cualquier vídeo o foto fotograma a fotograma, saber exactamente qué fotograma se está viendo,
     sacar copias (recortes, fotogramas, conversiones) sin tocar nunca el original y dejar constancia de todo lo
     que se hace en un <b>registro de custodia</b>.</p>
     <p>Sirve para:</p>
     <ul><li>Ver vídeos de cámaras, móviles y grabadores (DVR), también los que dan problemas en otros
     reproductores.</li>
     <li>Ir fotograma a fotograma, medir tiempos y marcar momentos importantes.</li>
     <li>Recortar tramos sin perder calidad, exportar fotogramas como imágenes y convertir formatos.</li>
     <li>Mejorar la imagen (brillo, niveles, nitidez…) para verla mejor, sabiendo que el original no cambia.</li>
     <li>Añadir flechas, textos y ocultaciones sobre una foto o un fotograma.</li>
     <li>Llevar cada trabajo en un <b>caso</b>: una carpeta con todas las copias y el registro.</li></ul>
     <p>El archivo original <b>nunca se modifica</b>: todo lo que se exporta es una copia nueva, con su huella
     (SHA-256) anotada.</p>"""),

    ("Los tres modos: Ver, Editar y Pericial", "modo ver editar pericial modos barra superior ctrl+1 ctrl+2 ctrl+3",
     """<p>En el extremo izquierdo de la barra superior se elige el modo. Cada uno muestra solo lo necesario
     para lo que se va a hacer. Cambiar de modo no cierra ni recarga nada.</p>
     <ul><li><b>Ver</b> (Ctrl+1; Cmd+1 en Mac): solo mirar. Imagen grande, lista de archivos a la izquierda y
     ningún panel más. El tramo (I, O) y la medición (A, B) se marcan en los otros dos modos. Al abrir un archivo no se lee entero ni se analiza nada en segundo plano: abre al
     momento.</li>
     <li><b>Editar</b> (Ctrl+2): recortar, ajustar la imagen, exportar y convertir, usando la tarjeta gráfica
     para que sea rápido. Las asas de inicio y final están siempre en los extremos de la línea de tiempo para
     recortar arrastrándolas. No hay análisis automáticos: la huella se calcula al exportar, y todo queda en el
     registro de custodia.</li>
     <li><b>Pericial</b> (Ctrl+3): todo. Huella e índice exacto de fotogramas al abrir, procesamiento exacto por
     el procesador, marcadores, caso y todas las herramientas de análisis.</li></ul>
     <p>Si no sabe cuál usar: <b>Ver</b> para revisar material, <b>Editar</b> para sacar recortes y fotogramas
     rápido, <b>Pericial</b> para un informe.</p>"""),

    ("Abrir archivos y la lista de la izquierda", "abrir archivo carpeta lista arrastrar recientes pestañas",
     """<p><b>Abrir</b>: botón de la carpeta en la barra superior (Ctrl+O), arrastrar fotos o vídeos a la
     ventana, o Archivo &gt; Abrir carpeta (Ctrl+Mayús+O) para cargar una carpeta entera en la lista.</p>
     <p>La <b>lista de archivos</b> (panel izquierdo, Ctrl+B) permite buscar por nombre, filtrar por tipo,
     ordenar y reordenar arrastrando. Con las teclas Av Pág / Re Pág o Ctrl+Mayús+→ / ← se pasa al archivo
     siguiente o anterior, en los tres modos y tanto con fotos como con vídeos.</p>
     <p><b>Pestañas</b>: Ctrl+T abre un archivo en una pestaña nueva; cada pestaña recuerda su posición, su
     tramo y sus ajustes. Ctrl+Alt+P fija una pestaña para que no se sustituya al pasar de archivo.</p>
     <p>En Archivo &gt; «Al cambiar de archivo, empezar en» se elige si el siguiente archivo empieza al principio,
     donde se dejó o en el mismo tiempo que el anterior.</p>"""),

    ("Dónde está cada cosa: los menús", "menús menú barra dónde está ver reproducir analizar comparar editar exportar",
     """<ul><li><b>Archivo</b>: abrir, carpetas, pestañas y ficha técnica. <b>Edición</b>: deshacer y rehacer.</li>
     <li><b>Ver</b>: modo, paneles, zoom, lupa, proporción de la imagen, línea de tiempo, tema y rendimiento.</li>
     <li><b>Reproducir</b>: velocidad, ir a un fotograma o a un tiempo, saltos, capítulos, repetir y marcadores.</li>
     <li><b>Analizar</b>: medir velocidad o tiempo, datos de la cámara (velocidad y GPS), momentos con movimiento, aclarar
     una matrícula, cambios de escena, imagen negra o congelada, silencios y saltos de tiempo.</li>
     <li><b>Comparar</b>: original y ajustada, con otro vídeo o cámaras sincronizadas.</li>
     <li><b>Editar vídeo</b> y <b>Exportar</b>: lo mismo que los botones de la barra superior.</li>
     <li><b>Audio</b>, con la mejora de la escucha, y, en Pericial, <b>Caso</b>, con el informe del caso.</li></ul>
     <p>En modo Ver no aparecen Analizar, Comparar, Editar vídeo ni Exportar. Si no encuentra algo, Ctrl+Mayús+P lo
     busca por su nombre: por ejemplo, «velocidad» o «negra».</p>"""),

    ("Reproducir y moverse por el vídeo", "reproducir pausa espacio fotograma flechas jkl velocidad saltar",
     """<ul><li><b>Espacio</b>: reproducir o pausar. Funciona siempre que la ventana esté delante, aunque haya
     pulsado antes en la lista de archivos o en un botón (salvo mientras escribe en un campo de texto).</li>
     <li><b>← / →</b>: fotograma anterior o siguiente. <b>Mayús + ← / →</b>: salto grande (se ajusta en
     Reproducir &gt; Salto con Mayús + flecha). <b>Ctrl + ← / →</b>: fotograma clave anterior o siguiente. <b>↑ / ↓</b>: un segundo.</li>
     <li><b>J / K / L</b>: como en los editores de vídeo. L adelante (cada pulsación dobla la velocidad), J
     hacia atrás, K pausa; con K pulsada, J y L van fotograma a fotograma.</li>
     <li><b>Inicio / Fin</b>: primer y último fotograma. <b>Ctrl+G</b>: ir a un fotograma por su número
     (Intro va a él y Escape lo deja como estaba; con las dos, las teclas vuelven a ser del vídeo).</li>
     <li><b>Ir a un tiempo</b>: Ctrl+Mayús+G, o un clic en el tiempo de la barra inferior. Se puede escribir
     12:35, 1:02:03,5, 75 (segundos) o 12m35s. Antes de ir se ve a qué fotograma corresponde.</li>
     <li>Con la lista de archivos activa, <b>↑ / ↓</b> pasan de un archivo a otro; las demás teclas son del vídeo.</li>
     <li>La <b>rueda Jog</b> de la barra inferior se arrastra a izquierda o derecha (cada 8 píxeles, un
     fotograma).</li>
     <li><b>R</b> repite los últimos segundos y vuelve al punto. Mantener <b>S</b>: cámara lenta.</li></ul>"""),

    ("La línea de tiempo", "línea de tiempo timeline asas onda zoom miniatura botón derecho",
     """<p>Debajo de la imagen. Un clic lleva a ese punto; arrastrando se recorre el vídeo y se ve una miniatura
     aproximada bajo el puntero.</p>
     <ul><li><b>Asas naranjas</b>: marcan el inicio y el final del tramo. En los modos Editar y Pericial están
     siempre en los extremos: arrástrelas hacia dentro para elegir el tramo.</li>
     <li><b>Ctrl + rueda</b> o pellizcar en el trackpad: ampliar la línea de tiempo; con dos dedos se
     desplaza.</li>
     <li>Muestra también la forma de onda del audio (Ctrl+Alt+W), los fotogramas clave, los cambios de escena,
     los marcadores y los segmentos.</li>
     <li><b>Botón derecho</b>: menú con ir a ese punto, marcar ahí el inicio o el final del tramo, quitar el
     tramo, recortar sin pérdida, exportar ese fotograma (o como el anterior) y añadir un marcador.</li></ul>"""),

    ("Recortar un tramo sin pérdida", "recortar cortar tramo sin pérdida corte inteligente fotograma clave ctrl+k",
     """<p><b>Cómo:</b></p>
     <ol><li>Elija el tramo: arrastre las asas de los extremos de la línea de tiempo, o pulse <b>I</b> en el
     inicio y <b>O</b> en el final, o use el botón derecho &gt; «Marcar el inicio / final del tramo aquí».</li>
     <li>Botón derecho sobre la línea de tiempo y elija una de las dos formas (al dejar el ratón encima se
     explica cada una):
       <ul><li><b>Corte inteligente (exacto)</b>: el vídeo empieza y termina justo en los fotogramas marcados.
       Se recodifican solo los pocos fotogramas desde el inicio hasta el siguiente fotograma clave (y los del final, si
       hace falta); el resto se copia tal cual. Antes de guardarlo se comprueba que están todos; en los pocos vídeos en
       que no puede salir exacto no se guarda nada y se aconseja recodificar.</li>
       <li><b>Sin recodificar nada</b>: todo se copia tal cual, calidad idéntica y muy rápido; a cambio el
       corte empieza en el fotograma clave anterior, que puede estar hasta unos segundos antes, y puede llevar uno o dos
       fotogramas de más al final (se avisa).</li></ul></li>
     <li>Elija dónde guardarlo. La copia y sus datos quedan en el registro de custodia.</li></ol>
     <p>Para elegir también el formato de salida o las pistas: «Recortar con más opciones…» (Ctrl+K) o el
     botón «Editar vídeo» de la barra.</p>
     <p><b>¿Por qué no siempre es exacto sin recodificar?</b> Un vídeo comprimido guarda imágenes completas
     solo de vez en cuando (fotogramas clave); las demás son diferencias respecto a ellas. Un vídeo copiado tal
     cual solo puede empezar en una imagen completa.</p>"""),

    ("Varios segmentos", "segmentos varios tramos unir exportar segmentos",
     """<p>En el panel derecho, pestaña del tramo: marque un tramo y pulse «Añadir tramo» para cada parte que
     quiera conservar. Se ven en la línea de tiempo como bloques numerados: clic para elegirlo, doble clic para
     volver a ajustar sus asas y Supr para quitarlo. Ctrl+Z deshace cualquiera de estos cambios.</p>
     <p>El tramo y los segmentos de cada vídeo se guardan en el caso: puede pasar a otro archivo o cerrar el programa
     y seguirán ahí al volver. Si el archivo ha cambiado desde entonces no se recuperan, y el programa lo avisa.</p>
     <p>Después, «Exportar segmentos» los saca como archivos separados o unidos en uno.</p>"""),

    ("Exportar fotogramas", "exportar fotograma imagen png jpg captura como el anterior ctrl+e ctrl+alt+e",
     """<ul><li><b>Exportar fotograma</b> (botón de la cámara, Ctrl+E): guarda el fotograma actual como imagen.
     La imagen principal es siempre el fotograma original sin ajustes; opcionalmente se crea una copia con los
     datos impresos (tiempo, número de fotograma, archivo…) y otra «mejorada» con los ajustes de imagen.</li>
     <li><b>Exportar fotograma como el anterior</b> (botón de la cámara con flecha, Ctrl+Alt+E): exporta el
     fotograma actual con las mismas opciones y en la misma carpeta que el último fotograma exportado de
     <b>ese mismo vídeo</b>, sin preguntar nada. El primero de cada vídeo pregunta las opciones; al abrir otro
     vídeo, su primer fotograma vuelve a preguntar. Nunca escribe encima de una imagen anterior.</li>
     <li><b>Todos los fotogramas como imágenes</b> (Exportar &gt;): el vídeo entero o el tramo, con un índice
     CSV con la huella de cada imagen.</li>
     <li>También: tramo como GIF animado y hoja de contactos.</li></ul>
     <p>Si el vídeo no tiene los píxeles cuadrados, se crea además una copia con la proporción corregida: vea
     «Proporción de la imagen».</p>
     <p><b>Limpiar metadatos en todas las copias</b>, al final de cada menú, es una casilla: mientras esté marcada, todo
     lo que se exporte sale sin EXIF, GPS ni fechas.</p>"""),

    ("Proporción de la imagen", "proporción aspecto estirada achatada estrecha deformada 4:3 16:9 píxeles cuadrados círculo rueda",
     """<p>Muchas cámaras de vigilancia guardan la imagen estrechada: por ejemplo, 704×576 píxeles que hay que ver a
     1024×576. El programa la corrige en pantalla cuando el archivo lo indica. Si no lo indica, o lo indica mal, elija la
     proporción en el panel derecho, pestaña <b>Imagen</b> &gt; Proporción, o en Ver &gt; Proporción de la imagen: 4:3,
     16:9, 5:4, 3:2, píxeles cuadrados u otra que escriba.</p>
     <p>Para comprobarla, busque algo redondo visto de frente, como una rueda o una señal: debe verse redondo.</p>
     <p><b>Al exportar</b>, el fotograma original se guarda siempre tal como está en el archivo, y al lado una copia con
     la proporción corregida; los datos se imprimen en esa copia. También salen corregidos el GIF, la hoja de contactos,
     las anotaciones y la comparación de cámaras. Queda anotado en el registro.</p>
     <p>La proporción elegida se guarda en el caso para cada vídeo. Al recodificar, la copia la lleva indicada. Un recorte
     sin pérdida o un cambio de formato conservan la que diga el archivo original.</p>"""),

    ("Mejorar la imagen", "ajustes brillo contraste niveles curva nitidez gris girar panel derecho imagen",
     """<p>Panel derecho, pestaña <b>Imagen</b> (P muestra u oculta el panel): brillo, contraste, gamma,
     saturación, niveles, curvas, nitidez, ecualizar, escala de grises, desentrelazar, girar y proporción.</p>
     <p>Los ajustes solo cambian lo que se ve en pantalla. Al exportar se puede elegir aplicarlos en una copia
     «mejorada», que queda anotada como derivada. Ctrl+Alt+Z deshace el último cambio de ajustes. Ctrl+Alt+C
     compara original y ajustada; Ctrl+Alt+I muestra el histograma.</p>"""),

    ("Ampliar y mover la imagen", "zoom ampliar lupa mover minimapa rueda",
     """<p>Rueda del ratón: ampliar hacia el puntero. Arrastrar: mover la imagen ampliada. Mayús + arrastrar:
     ampliar una zona. Doble clic o 0: ver la imagen completa. <b>Z</b>: lupa de píxeles reales (Alt + rueda
     cambia su aumento). Con mucho aumento aparece un minimapa que indica qué parte se ve.</p>
     <p><b>H</b> oculta los dos paneles para ver la imagen más grande; otra vez H los devuelve. Con Ctrl+B y P se
     ocultan por separado el izquierdo y el derecho, y su borde se arrastra para cambiar el ancho.</p>"""),

    ("Anotar la imagen (flechas, textos, ocultaciones)", "marcar marcas anotar flechas texto ocultar pixelar editor ctrl+mayús+e",
     """<p>Botón «Anotar» de la barra o Ctrl+Mayús+E: abre el editor de anotaciones sobre la foto o el fotograma
     actual. Herramientas: flechas, textos, formas, numeración, medidas, ocultaciones (pixelar, desenfocar,
     tapar) y más. Ctrl+Z / Ctrl+Mayús+Z deshacen y rehacen dentro del editor.</p>
     <p>Exportar (Ctrl+E dentro del editor) crea una copia nueva con las anotaciones; la imagen original no cambia.
     El trabajo se guarda como borrador por si se cierra sin querer.</p>"""),

    ("Marcadores temporales", "marcadores marcador n momentos importantes panel marcadores",
     """<p>Tecla <b>N</b> o botón derecho en la línea de tiempo &gt; «Añadir un marcador aquí»: anota un momento
     del vídeo. En el panel izquierdo, pestaña <b>Marcadores</b> (modo Pericial), se pueden renombrar,
     clasificar y comentar. <b>.</b> y <b>,</b> van al siguiente y al anterior; Retroceso vuelve al punto
     anterior a un salto. Ctrl+Z deshace añadir, borrar o editar un marcador.</p>"""),

    ("Medir tiempos y distancias", "medir tiempo distancia velocidad a b medición",
     """<p>Teclas <b>A</b> y <b>B</b>: marcan dos puntos en el tiempo y se muestra cuánto pasa entre ellos (en
     fotogramas y segundos). La pestaña <b>Medir</b> del panel derecho tiene las herramientas de medida; también se
     abre con Analizar &gt; «Medir velocidad o tiempo entre dos fotogramas». A−1, A+1, B−1 y B+1 mueven cada punto un
     fotograma.</p>
     <p><b>Velocidad media</b>: en Medir, escriba la distancia real entre los dos puntos. Los decimales se pueden
     escribir con punto o con coma: 25.5 y 25,5 son lo mismo. Compruebe siempre la cifra que queda en la casilla.</p>
     <p>Los puntos A y B, la distancia y su origen se guardan en el caso para cada vídeo y se recuperan al volver a
     abrirlo.</p>"""),

    ("Convertir, recodificar y comprimir", "convertir formato recodificar comprimir peso calidad lote tamaño",
     """<ul><li><b>Cambiar formato sin recodificar</b>: cambia la «caja» del archivo (MP4, MKV, MOV…) sin tocar
     la imagen. También repara marcas de tiempo de DVR. No todos los formatos admiten todo: las pistas que no caben
     (telemetría de GoPro, código de tiempo, subtítulos) se dejan fuera, se avisa y queda en el registro. MKV es el que
     más admite. Los AVI no guardan en qué momento se ve cada fotograma: se deduce del propio vídeo y, si no se puede, se
     avisa.</li>
     <li><b>Recodificar y procesar</b>: perfil (H.264, H.265, sin pérdida…), tamaño, calidad, peso objetivo,
     recorte de encuadre, estabilizar, reducir ruido, velocidad y datos incrustados. Con un peso objetivo se
     muestra la tasa resultante y se avisa si es demasiado poco para el tamaño elegido.</li>
     <li><b>En lote</b> (barra superior): convertir muchas fotos, cambiar el contenedor o recodificar varios
     vídeos, unir vídeos y crear un vídeo a partir de imágenes.</li></ul>"""),

    ("Vídeos HDR", "hdr hlg hdr10 dolby vision iphone color apagado",
     """<p>Los iPhone y otros móviles recientes graban en <b>HDR</b>, con más luz y más colores de los que caben en una
     imagen normal. Al exportar un fotograma, un GIF, una hoja de contactos o una copia en H.264, el programa
     convierte los colores para que se vean como deben, y lo anota: los valores de los píxeles ya no son los del
     original. Las copias en H.265, FFV1 y ProRes, y los recortes sin recodificar, conservan el HDR tal cual.</p>"""),

    ("Grabaciones de videovigilancia", "dvr nvr grabador cámara seguridad xmeye xiongmai hikvision dahua h264 copia legible "
     "envoltorio propio genetec g64 g64x",
     """<p>Muchos grabadores guardan el vídeo en un formato propio que otros programas no abren. Al abrir uno, el
     programa lo examina y pasa una de estas cosas:</p>
     <ul><li><b>Se ve directamente</b>: la mayoría de los .dav de Dahua, los MP4 de Hikvision y los AVI.</li>
     <li><b>Se puede crear una copia legible</b>: los grabadores XMeye (placa Xiongmai, que llevan muchas marcas
     blancas) y otros con vídeo H.264 o H.265 normal dentro. La copia es un MKV en la carpeta «conversiones» del caso,
     sin recodificar. El original no se modifica y todo queda en el registro de custodia. Si contestó «Ahora no»,
     use Archivo &gt; «Reparar vídeo o crear copia legible de una grabación…».</li>
     <li><b>Genetec Security Center (.g64)</b>: se crea una copia MKV con el vídeo y el sonido sin recodificar y el tiempo de
     cada imagen, y se indica la hora de inicio en hora universal (UTC). Los .g64x solo se leen si no están comprimidos ni
     cifrados. Genetec no publica cómo es el formato: compruebe la copia con Genetec Video Player, su programa gratuito para
     Windows, que también guarda en MP4.</li>
     <li><b>No se puede leer</b>: formatos cerrados (el antiguo de Hikvision, el último de Dahua…) o vídeo cifrado. El
     programa dice qué hay que pedir. Pida siempre la grabación original y, además, una copia en MP4 o AVI.</li></ul>
     <p><b>Cuidado con los tiempos.</b> En una copia legible los tiempos no los puso la cámara: se reconstruyen con la
     frecuencia que declara el grabador o, si no la da, con la que usted indique. El programa lo avisa con
     «Tiempo reconstruido». No sirven por sí solos para medir velocidades: compruébelos con el reloj impreso en la
     imagen.</p>"""),

    ("Fotografías", "foto fotografía heic raw exif gps mapa live photo movimiento iphone samsung dicom jxr ráfaga profundidad",
     """<p>Las fotos se abren igual que los vídeos (JPG, PNG, HEIC, RAW, TIFF, WebP, JPEG XL, JXR, DICOM…). Espacio o →
     pasan a la siguiente. Exportar &gt; tal como se ve, solo la zona ampliada, en otro formato, sin GPS o sin
     ningún metadato. La ficha técnica (Ctrl+I) muestra los datos EXIF y, si los hay, el lugar en el mapa.</p>
     <p>Al convertir fotos, la lista de formatos solo muestra los que este equipo puede guardar (AVIF, por
     ejemplo, no está en todas las versiones de Windows).</p>
     <p><b>Vídeo dentro de la foto</b>: junto al tamaño aparece «con vídeo» si es una Live Photo de iPhone (el vídeo es
     un .MOV con el mismo nombre, que debe estar en la misma carpeta) o una foto en movimiento de Samsung, Google u
     otros. Exportar &gt; «Vídeo e imágenes que lleva dentro la foto…» lo abre o lo extrae idéntico, y saca en PNG las
     demás imágenes: ráfagas, pares 3D, páginas y mapas de profundidad.</p>
     <p><b>RAW muy nuevos</b>: si el programa aún no sabe revelar los de una cámara, muestra la vista previa que lleva
     dentro y lo avisa. Los <b>.GPR de GoPro</b> se revelan como los demás RAW; tardan alrededor de un segundo.</p>"""),

    ("Reparar un vídeo incompleto", "reparar vídeo mp4 mov dañado incompleto corrupto índice moov no se abre batería accidente gopro",
     """<p>Si la cámara se apaga de golpe o la copia se corta a medias, el MP4 o MOV se queda sin índice y ningún programa lo
     abre, aunque el vídeo esté dentro. Al abrirlo, el programa lo explica y ofrece crear una <b>copia reparada</b>. También en
     Archivo &gt; «Reparar vídeo o crear copia legible de una grabación…».</p>
     <ul><li><b>Primero</b>, compruebe que el archivo pesa lo mismo que en la tarjeta de origen. Si no, vuelva a copiarlo.</li>
     <li><b>Vídeo de referencia</b>: otro vídeo que sí se abra, de la <b>misma cámara y con los mismos ajustes</b>. El programa
     propone uno si lo encuentra en la carpeta. Con él se recupera también el sonido.</li>
     <li><b>Sin referencia</b> solo se puede con algunas cámaras, sin sonido e indicando los fotogramas por segundo.</li></ul>
     <p>La imagen y el sonido se copian sin recodificar y el original no se modifica. <b>Los tiempos se reconstruyen</b> con la
     frecuencia de la referencia, y se avisa con «Tiempo reconstruido»: no sirven por sí solos para medir velocidades. Si el
     índice estaba en el archivo, pero fuera de su sitio, se conservan los tiempos originales.</p>"""),

    ("Datos de la cámara: velocidad, GPS y hora", "velocidad gps hora cámara de coche dashcam gopro acelerómetro telemetría "
     "recorrido mapa gpx csv posición aceleración",
     """<p>Muchas cámaras de coche y las GoPro guardan, junto al vídeo, la posición, la velocidad, la hora del GPS y la
     aceleración. <b>Analizar &gt; Datos de la cámara: velocidad, GPS y hora…</b> los muestra mientras se ve el vídeo: la
     medida de ese instante, las gráficas y el recorrido dibujado, sin necesidad de Internet. Un clic en la gráfica lleva a
     ese momento.</p>
     <ul><li><b>Mostrar sobre el vídeo</b> los pone en pantalla. Al exportar fotogramas con datos impresos se puede añadir
     la línea de la cámara.</li>
     <li><b>Guardar datos (CSV)</b> da una fila por medida con su fotograma, y <b>Guardar recorrido (GPX)</b> sirve para
     Google Earth o QGIS.</li>
     <li><b>Dos velocidades</b>: la que anotó la cámara y la calculada con sus posiciones. Si no concuerdan, se avisa.</li></ul>
     <p><b>Cuidado</b>: el GPS suele ir retrasado hasta un segundo o más respecto a la imagen y falla en túneles y entre
     edificios. Contraste los datos antes de usarlos en un informe. No todas las cámaras los guardan, y se pierden al convertir
     o reenviar el vídeo: use el archivo original de la tarjeta.</p>"""),

    ("Buscar momentos con movimiento", "movimiento buscar cámara fija vigilancia grabación larga detectar actividad zona",
     """<p>Para grabaciones largas de una cámara fija: <b>Analizar &gt; Buscar momentos con movimiento…</b> señala dónde se mueve
     algo, para no tener que verla entera. Los momentos salen en la línea de tiempo y en una lista; un clic lleva a cada uno.</p>
     <ul><li><b>Solo en una zona</b>: amplíe antes con la rueda la parte que interesa y marque la casilla.</li>
     <li><b>Sensibilidad</b>: se cambia después de buscar, sin repetir la búsqueda.</li>
     <li><b>Completa o rápida</b>: la rápida mira solo los fotogramas clave y puede saltarse lo que dure menos de dos o tres
     segundos.</li>
     <li>Los momentos se pueden convertir en marcadores o en segmentos para exportarlos.</li></ul>
     <p>Es una ayuda para saber <b>dónde mirar</b>, no una prueba de que en el resto no ocurra nada: un movimiento muy pequeño,
     lento o tapado puede no detectarse.</p>"""),

    ("Aclarar una matrícula u otro detalle", "matrícula placa aclarar borrosa ilegible ruido noche unir fotogramas media mediana "
     "enderezar perspectiva superresolución leer cartel",
     """<p>Cuando la matrícula se ve en varios fotogramas pero en ninguno se lee bien: <b>Analizar &gt; Aclarar matrícula o
     detalle…</b> los junta en una sola imagen. El ruido y la compresión cambian de un fotograma a otro y se compensan; lo que
     se repite queda. También vale para un cartel, un logotipo o una pegatina.</p>
     <ol><li>Póngase en el fotograma en que mejor se vea y abra la función (también está al hacer clic con el botón derecho en la
     imagen).</li>
     <li>Arrastre un recuadro sobre la matrícula y lleve cada <b>esquina</b> a la esquina de la placa. La rueda amplía, el botón
     derecho mueve la imagen y las flechas ajustan la última esquina tocada.</li>
     <li>Pulse <b>Unir fotogramas</b>. Arriba se ve un fotograma suelto y, debajo, el resultado con el mismo encuadre.</li></ol>
     <ul><li><b>Fotogramas</b>: cuántos se buscan antes y después, hasta 40 a cada lado. Los que no coinciden (la placa tapada, otro
     vehículo, imagen repetida) se apartan solos y se dice por qué. En la lista puede quitar o poner cualquiera y verlo
     suelto.</li>
     <li><b>Media</b> es lo que más ruido quita. <b>Mediana</b>, mejor si pasan reflejos u objetos por delante.</li>
     <li><b>Forma</b>: endereza la placa con la medida real que elija, o tal como se ve.</li>
     <li><b>Nitidez</b> y <b>contraste</b> ayudan a leer, pero también resaltan el ruido que quede.</li>
     <li><b>Guardar…</b> crea la imagen, el fotograma suelto para comparar y una ficha con los fotogramas unidos y los ajustes.
     Queda anotado en el registro.</li></ul>
     <p>El resultado es una <b>copia derivada</b>. No inventa nada, pero no recupera lo que la cámara no grabó: si las letras
     ocupan muy pocos puntos o están movidas, seguirán sin leerse. Un fotograma mal colocado puede dejar trazos dobles o falsos.
     Dé por bueno solo lo que también se intuya en los fotogramas sueltos. Los ajustes de imagen del visor no se aplican, salvo el
     giro y el desentrelazado.</p>"""),

    ("Mejorar la escucha", "audio escuchar ruido voz zumbido ecualizador volumen oír claridad conversación viento canal",
     """<p><b>Audio &gt; Mejorar la escucha: ruido, voz y ecualizador…</b> ayuda a entender lo que se dice en una grabación. Se
     oye al momento, con el vídeo en marcha, y al quitar la marca de arriba se compara con el original.</p>
     <ul><li><b>Reducir el ruido</b>: el programa mide el ruido en los momentos más callados. Es más preciso si marca con I y O
     un trozo donde solo se oiga el ruido y pulsa «Tomarlo del tramo marcado».</li>
     <li><b>Quitar zumbido</b> de la red eléctrica (50 Hz en Europa), <b>solo la voz</b>, <b>ecualizador</b>, <b>igualar</b> y
     <b>subir el volumen</b>, y elegir <b>canal</b>.</li>
     <li><b>Guardar copia…</b> guarda el sonido, o el vídeo con ese sonido, tal como se oye. Queda anotado en el registro con
     todos los ajustes.</li></ul>
     <p>El original y las demás exportaciones no cambian. Un ajuste fuerte puede deformar o borrar sílabas: compare siempre con
     el original antes de transcribir, y no recupera lo que no se grabó.</p>"""),

    ("Ficha técnica, huella e integridad", "ficha técnica huella sha256 md5 integridad verificar metadatos",
     """<p><b>Ficha técnica</b> (Ctrl+I): formato, códec, frecuencia real, si es CFR o VFR, fotogramas
     repetidos, metadatos y huella. Se exporta en PDF o CSV. Los metadatos ampliados (EXIF, XMP, QuickTime,
     GPS) los lee ExifTool, que va incluido en la aplicación; Ayuda &gt; Acerca de muestra su versión.</p>
     <p>La <b>huella</b> (SHA-256 y MD5) identifica el archivo: si cambia un solo bit, cambia la huella. Las dos
     se calculan a la vez, con una sola lectura. En Pericial se hace al abrir; en Ver y Editar, al exportar o al pasar a Pericial. «Verificar integridad del
     original» la vuelve a calcular y la compara.</p>"""),

    ("El caso y el registro de custodia", "caso carpeta registro custodia manifiesto privacidad",
     """<p>Un <b>caso</b> es una carpeta donde van todas las copias (recortes, fotogramas, conversiones) y el
     <b>registro de custodia</b>: quién hizo qué, cuándo, con qué archivo y con qué huella. Menú Caso o botón
     «Caso» de la barra (modo Pericial): nuevo caso, abrir otro, ver el registro, crear y verificar el
     manifiesto de derivados.</p>
     <p><b>Registro de custodia</b> (Caso &gt; Registro de custodia…): una línea por operación con la fecha, qué se hizo,
     con qué archivo y qué resultó. Al elegir una se ve debajo todo su detalle. El <b>PDF</b> lleva primero ese resumen
     y después un anexo con rutas, huellas y órdenes, con la misma numeración. El <b>CSV</b> lleva todos los datos.</p>
     <p>El <b>modo privacidad</b> no guarda historial ni recientes. Lo marcado en cada vídeo (tramo, segmentos y
     medición) se conserva solo mientras el programa está abierto.</p>"""),

    ("Informe del caso en un PDF", "informe pdf caso portada imágenes pie de foto huellas mediciones cronología juzgado",
     """<p><b>Caso &gt; Informe del caso…</b> (modo Pericial) reúne en un solo PDF lo que ya está guardado en el caso: archivos
     examinados con sus huellas, imágenes, mediciones, marcadores y cronología, datos de la cámara, operaciones realizadas y
     copias creadas.</p>
     <ul><li><b>Contenido</b>: título, expediente, autor, a petición de quién, texto propio y qué apartados se incluyen.</li>
     <li><b>Imágenes</b>: marque las que van, arrástrelas para ordenarlas y escriba el pie de cada una.</li>
     <li><b>Comprobar huellas</b>: vuelve a calcularlas para confirmar que ningún archivo ha cambiado. Si alguno no coincide o
     no se encuentra, el informe lo dice.</li></ul>
     <p>Lo escrito se recuerda para la próxima vez. Se guarda en la carpeta «informes» del caso y no cambia ningún archivo.</p>"""),

    ("Análisis y detección", "analizar escenas negro congelado silencios eventos vfr cadencia",
     """<p>En modo Pericial se analiza el archivo entero: índice exacto de fotogramas, cadencia real, saltos de
     tiempo y fotogramas repetidos. En el menú Analizar se pueden detectar cambios de escena, imagen
     negra, imagen congelada y silencios; todo aparece en la línea de tiempo y en la lista de eventos. Alt+Av Pág y Alt+Re Pág
     saltan al cambio de escena siguiente o anterior.</p>"""),

    ("Deshacer y rehacer", "deshacer rehacer ctrl+z ctrl+mayús+z",
     """<p><b>Ctrl+Z</b> deshace y <b>Ctrl+Mayús+Z</b> rehace el último cambio de la ventana que está delante:
     tramo, segmentos, marcadores, lista de archivos o, en el editor de anotaciones, las anotaciones. Si está escribiendo
     en un campo de texto, primero deshace lo escrito en él. Los ajustes de imagen tienen su propio deshacer
     (Ctrl+Alt+Z).</p>"""),

    ("Atajos, comandos y apariencia", "atajos teclado buscar comando paleta tema densidad pantalla completa",
     """<p><b>?</b> muestra todos los atajos de teclado. <b>Ctrl+Mayús+P</b> busca cualquier comando por su
     nombre. <b>F</b> pantalla completa. En Ver &gt; Tema se elige el color de la aplicación y en Ver &gt;
     Densidad de la interfaz, el tamaño de botones y textos. Ver &gt; Modo &gt; Restablecer la distribución
     de los paneles los devuelve a su sitio.</p>"""),

    ("Si algo va lento o falla", "lento rendimiento problema error registro errores parada atascada no avanza cierre aceleración hardware diagnóstico versión autor",
     """<p>Ver &gt; Rendimiento ajusta cuánto trabaja la aplicación en segundo plano. Ayuda &gt; Aceleración por
     hardware muestra qué hace la tarjeta gráfica. Ayuda &gt; Diagnóstico de rendimiento anota tiempos (sin
     rutas ni imágenes) para poder estudiar un problema. La campana de la esquina inferior derecha muestra los
     avisos de la sesión con su texto completo.</p>
     <p><b>Una exportación no avanza.</b> Si pasa dos minutos parada, se avisa y abajo se lee «sin avanzar desde hace…». Algunos
     pasos son lentos y no dan señales (el final de un archivo muy grande, por ejemplo): puede esperar o cancelarla con la ×. El
     original no se toca y no queda nada a medias.</p>
     <p><b>Ayuda &gt; Registro de errores</b> guarda el detalle de lo que ha fallado y de los cierres de golpe, con la versión y el
     sistema. No lleva rutas ni nombres de archivos y no sale de su equipo: si pide ayuda, use «Copiar todo» o «Guardar
     como…» y envíelo.</p>
     <p>Si tiene que comunicar un problema, indique la <b>versión</b>: se lee siempre en la esquina inferior izquierda
     de la ventana, junto al autor del programa (en pantalla completa se oculta con el resto de las barras). Ayuda &gt;
     Acerca de da además el identificador exacto de la compilación.</p>"""),

    (f"Novedades de la {NOVEDADES_VERSION}", "novedades cambios versión nuevo exiftool metadatos windows avif "
     "análisis fotogramas comparar negro finder mac escena barra iconos tema velocidad arranque heic hdr grabador "
     "registro errores fiabilidad avi live photo dicom proporción menús paneles registro autor reparar gps informe movimiento escucha audio gpr genetec "
     "matrícula aclarar huella",
     """<ul><li><b>Aclarar una matrícula</b> u otro detalle (Analizar): une varios fotogramas en una imagen más limpia y la pone
     recta. Tiene su propio apartado en esta ayuda.</li>
     <li><b>Huella más rápida</b>: SHA-256 y MD5 se calculan a la vez. El resultado es el mismo.</li>
     <li><b>Análisis de fotogramas más rápido</b>, con exactamente el mismo resultado. Frena menos el vídeo que se está viendo.</li>
     <li><b>Corregido</b>: «Repetir los últimos segundos» (R) a veces terminaba nada más empezar y el vídeo seguía sin
     pararse.</li>
     <li>En las listas con casillas se distinguen mejor las marcadas de las que no lo están.</li></ul>
     <p><b>De la 0.16.4</b></p>
     <p>Versión de <b>mantenimiento</b>: el código de la ventana principal, que estaba en un solo archivo muy grande, se
     ha repartido por temas para que sea más fácil corregirlo y mejorarlo. La aplicación hace lo mismo que la 0.16.3.</p>
     <p><b>De la 0.16.3</b></p>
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
     <p><b>De la 0.16.2</b></p>
     <ul><li><b>Arranque</b>: la ventana aparece antes, sobre todo en Windows.</li>
     <li><b>Corregido</b>: al recortar o convertir algunos vídeos con sonido AAC (por ejemplo, MPG y VOB en Windows), la
     exportación podía quedarse parada sin terminar nunca.</li>
     <li><b>Corregido</b>: en Windows, el diagnóstico de rendimiento anotaba siempre 0 de memoria.</li></ul>
     <p><b>De la 0.16.1</b></p>
     <p>Versión de <b>velocidad</b>. Hace lo mismo que antes, con menos esperas:</p>
     <ul><li><b>Abrir archivos</b>: la imagen aparece antes y la ventana sigue respondiendo mientras se abre.</li>
     <li><b>Arrastrar la línea de tiempo</b>: sin parones y con más imágenes por segundo.</li>
     <li><b>Editar y Pericial</b>: se pasa de un modo a otro al momento, y el histograma ya no frena la reproducción.</li>
     <li><b>Abrir con doble clic</b> desde el explorador: sin la espera fija del arranque.</li>
     <li><b>Ficha técnica</b>: se abre antes en vídeos largos.</li>
     <li><b>Corregido</b>: la barra de abajo decía siempre «Decodificación por software», aunque trabajara la tarjeta
     gráfica.</li></ul>
     <p><b>De la 0.16.0</b></p>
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
     <p><b>De la 0.15.2</b></p>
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
     <p><b>De la 0.15.1</b></p>
     <ul><li><b>Versión y autor a la vista</b>: abajo a la izquierda de la ventana se lee siempre la versión del
     programa y su autor. Los mensajes de la barra de estado salen a su lado, sin taparlos.</li></ul>
     <p><b>De la 0.15.0</b></p>
     <ul><li><b>Proporción de la imagen</b>: los vídeos de cámara con píxeles no cuadrados salían estrechados al exportar
     un fotograma. Ahora se crea además una copia corregida, y se puede elegir la proporción si el archivo no la indica
     bien. Vea «Proporción de la imagen».</li>
     <li><b>Ir a un tiempo</b>: Ctrl+Mayús+G, o un clic en el tiempo.</li>
     <li><b>Más sitio para la imagen</b>: paneles más estrechos, y la tecla <b>H</b> oculta los dos.</li>
     <li><b>Menús ordenados</b>: Ver se reparte en Ver, Reproducir, Analizar y Comparar; Editar vídeo y Exportar están
     también en la barra de menús. Vea «Dónde está cada cosa».</li>
     <li><b>Registro de custodia</b>: se lee como un resumen de una línea por operación, con el detalle técnico
     aparte.</li>
     <li><b>«Marcar» se llama «Anotar»</b>, para no confundirlo con marcar un tramo o un marcador.</li>
     <li><b>Detalles</b>: los nombres de la lista se leen mejor, los botones del tramo solo se activan cuando hay tramo,
     y los avisos con problemas se leen enteros.</li></ul>
     <p><b>De la 0.14.1</b></p>
     <ul><li><b>Distancia mal leída</b>: en un equipo en español, escribir 25.5 metros se leía como 255 y la velocidad
     salía diez veces mayor. Ahora el punto y la coma valen lo mismo. Si midió velocidades con una versión anterior
     escribiendo la distancia con punto, compruébelas.</li>
     <li><b>Lo marcado ya no se pierde</b>: el tramo, los segmentos y la medición de cada vídeo se guardan en el caso y
     vuelven al abrirlo otra vez.</li>
     <li><b>Teclado</b>: tras elegir un vídeo en la lista, las teclas actúan sobre el vídeo. En la casilla «Fotograma»,
     Intro y Escape devuelven el teclado al vídeo.</li>
     <li><b>Panel Medir</b>: la velocidad se ve entera.</li>
     <li><b>Archivo dañado</b>: ya no quedan la imagen ni los datos del vídeo anterior.</li></ul>
     <p><b>De la 0.14.0</b></p>
     <ul><li><b>Grabadores de videovigilancia</b>: si una grabación no se puede ver directamente, el programa
     dice de qué grabador es y, cuando se puede, crea una copia que sí se ve, sin recodificar. Vea la sección
     «Grabaciones de videovigilancia».</li>
     <li><b>Vídeos HDR</b> (iPhone, HDR10, Dolby Vision): los fotogramas, los GIF, las hojas de contactos y las copias
     en H.264 ya salen con sus colores. Antes salían apagados.</li>
     <li><b>Live Photos y fotos en movimiento</b>: en Exportar &gt; «Vídeo e imágenes que lleva dentro la foto…» se
     saca el vídeo, y también las ráfagas, los pares 3D y los mapas de profundidad.</li>
     <li><b>Más fotos</b>: JXR (capturas HDR de Windows), DICOM (imagen médica), INSP (360°) y más RAW.</li>
     <li><b>Más vídeos</b> en las listas de «Abrir»: MOD, TOD, INSV, LRV, 3G2, M2V, WTV…</li></ul>
     <p>De la 0.13.5:</p>
     <ul><li>Fue una versión de <b>velocidad</b>: hace lo mismo que antes, en menos tiempo.</li>
     <li><b>Arranque</b>: la ventana tarda menos en aparecer.</li>
     <li><b>Fotos giradas y HEIC</b>: se abren bastante antes, con los mismos píxeles y colores.</li>
     <li><b>Auto: todo el vídeo</b> tarda alrededor de la mitad, con el mismo resultado.</li>
     <li>Las copias temporales de fotos ya no crecen sin límite al pasar muchas en una sesión.</li>
     <li><b>Deshacer un marcador</b>: a veces había que pulsar Ctrl+Z dos veces; ahora basta una.</li></ul>
     <p>De la 0.13.4:</p>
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
     <p>De la 0.13.3:</p>
     <ul><li>El <b>análisis exacto</b> ya no pierde fotogramas de vez en cuando: con las versiones recientes
     de FFmpeg (las que van en Windows y Mac) a veces faltaba alguno en el índice, sobre todo en vídeos con
     tiempos repetidos o fotogramas B.</li>
     <li>En <b>Windows</b> se detecta también una copia exportada que alguien reescribe sin cambiar su tamaño ni
     su fecha mientras se trabaja en un lote: no se da por buena ni se registra con una huella equivocada.</li>
     <li><b>Convertir fotos</b>: AVIF solo aparece en la lista si el equipo puede guardarlo; si no, se explica y
     se puede elegir otro formato (WebP o HEIC).</li>
     <li>Las pruebas automáticas ya funcionan en Windows (0.13.2 y 0.13.3).</li></ul>
     <p>De la 0.13.1:</p>
     <ul><li>La versión de <b>Windows vuelve a incluir ExifTool</b>: desde que su web cambió el enlace de
     descarga salía sin él, y la ficha técnica mostraba menos metadatos (EXIF, XMP, QuickTime, GPS). En
     Ayuda &gt; Acerca de se ve la versión incluida.</li></ul>
     <p>De la 0.13.0:</p>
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
     <li>Esta <b>ayuda</b>, con buscador (F1 o el botón «?»).</li></ul>"""),
]


def plain(text: str) -> str:
    """Texto sin etiquetas, para buscar."""
    return html.unescape(re.sub(r"<[^>]+>", " ", text))


def search(query: str, glossary: dict[str, str] | None = None) -> list[tuple[str, str]]:
    """Secciones (título, html) que contienen TODAS las palabras buscadas, en título, claves o texto (sin
    distinguir mayúsculas ni acentos). Sin búsqueda, todas. El glosario se añade al final."""
    words = [_fold(w) for w in query.split() if w.strip()]
    items = [(t, body, k) for t, k, body in SECTIONS]
    items += [(f"Glosario: {k}", f"<p>{html.escape(v)}</p>", "glosario") for k, v in (glossary or {}).items()]
    out = []
    for t, body, k in items:
        hay = _fold(f"{t} {k} {plain(body)}")
        if all(w in hay for w in words):
            out.append((t, body))
    return out


def _fold(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFD", s.lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")
