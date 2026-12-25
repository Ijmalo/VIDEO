"""Ayuda de la aplicación (F1 o el botón «?» de la barra superior).

REGLA DEL PROYECTO: esta ayuda se actualiza con los cambios y novedades de CADA versión. Lo comprueban
`tests/test_v0130_edicion.py::test_help_is_up_to_date` (`NOVEDADES_VERSION` igual que `APP_VERSION`) y
`tests/test_v0171_ayuda.py`: toda opción de los menús tiene que estar explicada aquí y todo menú que aquí se nombra tiene
que existir. Al subir la versión, las novedades anteriores pasan a `help_history.py`.

Los apartados van en grupos (`_GROUPS`). Cada uno es (título, palabras clave para el buscador, texto en HTML sencillo).
En el texto, además:
  [[Título]] o [[Título|texto]]   enlace a otro apartado
  {{Menú > Opción}}               ruta de menú, en negrita (basta con el principio del nombre de cada opción)
Las teclas se escriben con «Ctrl+»: en el Mac se muestran con «Cmd+»."""
from __future__ import annotations

import html
import re
import unicodedata
from functools import lru_cache
from urllib.parse import quote

from .help_history import HISTORY
from .paths import IS_MAC

NOVEDADES_VERSION = "0.17.1"
SCHEME = "ayuda"          # enlaces entre apartados
KEYS_TITLE = "Todos los atajos de teclado"
GLOSSARY_TITLE = "Glosario: qué significa cada palabra"
NEWS_GROUP = "Novedades"

_GROUPS: list[tuple[str, list[tuple[str, str, str]]]] = [
    ("Para empezar", [
        ("¿Qué quiere hacer?", "guía rápida índice cómo empezar tareas",
         """<p>Elija una tarea para ir a su explicación, o escriba arriba lo que busca.</p>
         <table cellpadding="4">
         <tr><td><b>Ver</b></td><td>[[Abrir archivos y la lista de la izquierda|Abrir vídeos, fotos o una carpeta entera]]<br>
         [[Reproducir y moverse por el vídeo|Ir fotograma a fotograma, a un tiempo o hacia atrás]]<br>
         [[Ampliar y mover la imagen|Ampliar una zona o usar la lupa]]<br>
         [[Mejorar la imagen|Aclarar una imagen oscura o borrosa]]<br>
         [[Comparar imágenes y cámaras|Comparar dos vídeos o dos cámaras]]</td></tr>
         <tr><td><b>Sacar copias</b></td><td>[[Recortar un tramo sin pérdida|Recortar un trozo de vídeo]]<br>
         [[Exportar fotogramas|Guardar un fotograma como imagen]]<br>
         [[Anotar la imagen (flechas, textos, ocultaciones)|Poner flechas o textos, o tapar una cara]]<br>
         [[Convertir, recodificar y comprimir|Cambiar el formato o reducir el peso]]<br>
         [[Trabajar en lote y carpeta vigilada|Hacer lo mismo con muchos archivos]]</td></tr>
         <tr><td><b>Analizar</b></td><td>[[Medir tiempos y distancias|Medir un tiempo o una velocidad]]<br>
         [[Aclarar una matrícula u otro detalle|Leer una matrícula]]<br>
         [[Buscar momentos con movimiento|Encontrar cuándo pasa algo en una grabación larga]]<br>
         [[Mejorar la escucha|Entender lo que se dice]]<br>
         [[Datos de la cámara: velocidad, GPS y hora|Ver la velocidad y el GPS que anotó la cámara]]</td></tr>
         <tr><td><b>Documentar</b></td><td>[[El caso y el registro de custodia|Llevar un caso con su registro de custodia]]<br>
         [[Ficha técnica, huella e integridad|Saber cómo es un archivo y comprobar su huella]]<br>
         [[Informe del caso en un PDF|Hacer el informe en PDF]]</td></tr>
         <tr><td><b>Problemas</b></td><td>[[Grabaciones de videovigilancia|Una grabación de seguridad no se ve]]<br>
         [[Reparar un vídeo incompleto|Un MP4 o MOV no se abre]]<br>
         [[Si algo va lento o falla|El programa va lento o falla]]</td></tr></table>"""),

        ("Qué es Visor Pericial", "inicio introducción para qué sirve original no se modifica",
         """<p><b>Visor Pericial</b> es un visor y editor de vídeo y fotografía para el trabajo pericial. Permite ver cualquier
         vídeo o foto fotograma a fotograma, saber exactamente qué fotograma se está viendo, sacar copias sin tocar el original y
         dejar constancia de todo en un <b>registro de custodia</b>.</p>
         <ul><li>Ver vídeos de cámaras, móviles y grabadores (DVR), también los que dan problemas en otros reproductores.</li>
         <li>Medir tiempos y velocidades y marcar momentos importantes.</li>
         <li>Recortar tramos sin perder calidad, guardar fotogramas como imágenes y convertir formatos.</li>
         <li>Mejorar la imagen y el sonido para ver y oír mejor.</li>
         <li>Añadir flechas, textos y ocultaciones.</li>
         <li>Llevar cada trabajo en un <b>caso</b>: una carpeta con todas las copias y su registro.</li></ul>
         <p>El archivo original <b>nunca se modifica</b>: todo lo que se exporta es una copia nueva, con su huella (SHA-256)
         anotada.</p>
         <p>Siguiente paso: [[Los tres modos: Ver, Editar y Pericial]].</p>"""),

        ("Los tres modos: Ver, Editar y Pericial", "modo ver editar pericial modos barra superior ctrl+1 ctrl+2 ctrl+3 "
         "no aparece falta botón menú",
         """<p>El modo se elige en el extremo izquierdo de la barra superior. Cada uno muestra solo lo necesario. Cambiar de modo no
         cierra ni recarga nada.</p>
         <ul><li><b>Ver</b> (Ctrl+1): solo mirar. Imagen grande y lista de archivos. No analiza nada en segundo plano, así que abre
         al momento.</li>
         <li><b>Editar</b> (Ctrl+2): recortar, ajustar la imagen, exportar y convertir, con la tarjeta gráfica para ir más rápido.
         La huella se calcula al exportar, y todo queda en el registro de custodia.</li>
         <li><b>Pericial</b> (Ctrl+3): todo. Al abrir calcula la huella y el índice exacto de fotogramas, y las copias se hacen con el
         procesador para que el resultado se pueda repetir en cualquier equipo.</li></ul>
         <p>Si no sabe cuál usar: <b>Ver</b> para revisar material, <b>Editar</b> para sacar recortes y fotogramas con rapidez y
         <b>Pericial</b> para un informe.</p>
         <p><b>¿Echa en falta un botón o un menú?</b> Probablemente está en otro modo:</p>
         <table border="1" cellspacing="0" cellpadding="4">
         <tr><th align="left"></th><th>Ver</th><th>Editar</th><th>Pericial</th></tr>
         <tr><td>Reproducir, ampliar, lupa, mejorar la escucha</td><td align="center">✓</td><td align="center">✓</td>
         <td align="center">✓</td></tr>
         <tr><td>Panel derecho: ajustes de imagen, tramo y medir</td><td align="center">—</td><td align="center">✓</td>
         <td align="center">✓</td></tr>
         <tr><td>Menús Analizar, Comparar, Editar vídeo y Exportar</td><td align="center">—</td><td align="center">✓</td>
         <td align="center">✓</td></tr>
         <tr><td>Ficha técnica, Anotar y En lote</td><td align="center">—</td><td align="center">✓</td>
         <td align="center">✓</td></tr>
         <tr><td>Marcadores, caso, informe y cámaras sincronizadas</td><td align="center">—</td><td align="center">—</td>
         <td align="center">✓</td></tr></table>
         <p>En Ver, el botón derecho sobre la imagen permite aun así exportar el fotograma, anotarlo o abrir la ficha técnica.
         {{Ver > Modo > ¿Qué cambia entre los modos?}} lo explica con más detalle.</p>"""),

        ("Abrir archivos y la lista de la izquierda", "abrir archivo carpeta lista arrastrar recientes pestañas favorito estado "
         "miniaturas filtrar ordenar siguiente anterior av pág re pág al terminar",
         """<p><b>Para abrir</b>: el botón «Abrir» (Ctrl+O), arrastrar fotos o vídeos a la ventana, o
         {{Archivo > Abrir carpeta}} (Ctrl+Mayús+O) para cargar una carpeta entera en la lista. También
         {{Archivo > Abrir reciente}} y {{Archivo > Abrir varios como lista de reproducción}}.</p>
         <p><b>La lista de archivos</b> (panel izquierdo, Ctrl+B):</p>
         <ul><li>Un clic abre el archivo; un doble clic lo deja fijo en su propia pestaña.</li>
         <li>Se puede buscar por nombre (Ctrl+F), filtrar, ordenar, ver con miniaturas y cambiar el orden arrastrando.</li>
         <li>Con el botón derecho se marca como <b>favorito</b> o se le pone un <b>estado</b> (pendiente, revisado, relevante…). Se
         guarda en el caso y sirve para filtrar.</li>
         <li>Supr (en el Mac, Cmd+Borrar) lo quita de la lista. No borra nada del disco.</li>
         <li>El botón «…» guarda la lista en un archivo o abre una guardada.</li></ul>
         <p><b>Pasar de archivo</b>: Av Pág y Re Pág, o Ctrl+Mayús+→ y ←, en los tres modos y tanto con fotos como con vídeos.
         Ctrl+Inicio y Ctrl+Fin van al primero y al último ({{Archivo > Archivo siguiente de la lista}},
         {{Archivo > Archivo anterior de la lista}}, {{Archivo > Primer archivo}} y {{Archivo > Último archivo}}).</p>
         <p><b>Pestañas</b>: Ctrl+T abre un archivo en una pestaña nueva y Ctrl+W la cierra. Cada una recuerda su posición, su tramo
         y sus ajustes. {{Archivo > Fijar pestaña}} (Ctrl+Alt+P) evita que se sustituya al pasar de archivo.</p>
         <p><b>Preferencias</b>, en el menú Archivo:</p>
         <ul><li>{{Archivo > Al cambiar de archivo, empezar en}}: el principio, la última posición vista, el mismo tiempo o el
         mismo porcentaje que el anterior.</li>
         <li>{{Archivo > Al terminar un vídeo}}: quedarse en el último fotograma, pasar al siguiente o repetir.</li>
         <li>{{Archivo > Al abrir un archivo con}} «Abrir…», mostrar también los de su carpeta.</li></ul>"""),

        ("Dónde está cada cosa: los menús", "menús menú barra dónde está ver reproducir analizar comparar editar exportar buscar "
         "comando",
         """<p>Lo más rápido es <b>Ctrl+Mayús+P</b>: escriba parte del nombre, por ejemplo «velocidad» o «negra», y ejecute la orden
         desde ahí. Solo ofrece las del modo en que está.</p>
         <ul><li><b>Archivo</b>: abrir, pasar de archivo, pestañas, ficha técnica y reparar un vídeo. <b>Edición</b>: deshacer y
         rehacer.</li>
         <li><b>Ver</b>: modo, paneles, zoom, lupa, proporción de la imagen, línea de tiempo, tema y rendimiento.</li>
         <li><b>Reproducir</b>: velocidad, ir a un fotograma o a un tiempo, saltos, capítulos, repetir y, en Pericial,
         marcadores.</li>
         <li><b>Analizar</b>: medir, datos de la cámara, aclarar una matrícula, movimiento, cambios de escena, imagen negra o
         congelada y silencios.</li>
         <li><b>Comparar</b>: original y ajustada, con otro vídeo o, en Pericial, cámaras sincronizadas.</li>
         <li><b>Editar vídeo</b> y <b>Exportar</b>: lo mismo que los botones de la barra superior. <b>En lote</b> está solo en la
         barra.</li>
         <li><b>Audio</b>: volumen, pistas, mejorar la escucha y copias con otro sonido.</li>
         <li><b>Caso</b> (Pericial): casos, registro de custodia, informe y manifiesto.</li>
         <li><b>Ayuda</b>: esta ayuda, los atajos, el glosario y el registro de errores.</li></ul>
         <p>En modo Ver no aparecen Analizar, Comparar, Editar vídeo ni Exportar: vea
         [[Los tres modos: Ver, Editar y Pericial]].</p>"""),
    ]),

    ("Ver y reproducir", [
        ("Reproducir y moverse por el vídeo", "reproducir pausa espacio fotograma flechas jkl velocidad saltar atrás inversa cámara "
         "lenta bucle capítulos jog shuttle rueda lanzadera ir a tiempo",
         """<ul><li><b>Espacio</b>: reproducir o pausar. Funciona siempre que la ventana esté delante, salvo mientras escribe en
         un campo de texto.</li>
         <li><b>← / →</b>: fotograma anterior o siguiente. <b>Mayús + ← / →</b>: salto grande, que se elige en
         {{Reproducir > Salto con Mayús + flecha}}. <b>Ctrl + ← / →</b>: fotograma clave anterior o siguiente. <b>↑ / ↓</b>: un
         segundo adelante o atrás.</li>
         <li><b>J / K / L</b>: como en los editores de vídeo. L adelante (cada pulsación dobla la velocidad), J hacia atrás, K pausa.
         Con K pulsada, J y L van fotograma a fotograma.</li>
         <li><b>Inicio / Fin</b>: primer y último fotograma.</li>
         <li><b>Ir a un fotograma</b> (Ctrl+G): escriba su número y pulse Intro. Escape lo deja como estaba.</li>
         <li><b>Ir a un tiempo</b> (Ctrl+Mayús+G, o un clic en el tiempo de la barra inferior): admite 12:35, 1:02:03,5, 75
         (segundos) o 12m35s. Antes de ir se ve a qué fotograma corresponde.</li></ul>
         <p><b>Velocidad y repetición</b></p>
         <ul><li>{{Reproducir > Velocidad de reproducción}}, o la lista de la barra inferior: de 0,05× a 4×. Manteniendo
         <b>S</b>, cámara lenta.</li>
         <li>{{Reproducir > Reproducir hacia atrás}} (Ctrl+R).</li>
         <li><b>R</b> repite los últimos segundos y vuelve al punto. Cuántos se elige en
         {{Reproducir > Segundos de la repetición}}.</li>
         <li><b>Ctrl+L</b> repite en bucle el tramo marcado.</li>
         <li>{{Reproducir > Capítulo siguiente}} y {{Reproducir > Capítulo anterior}}, si el vídeo tiene capítulos.</li></ul>
         <p><b>Rueda y lanzadera</b>: no se ven de entrada. {{Ver > Jog/Shuttle}} las pone en la barra de reproducción. La rueda se
         arrastra a izquierda o derecha y avanza un fotograma cada 8 píxeles. La lanzadera reproduce más deprisa cuanto más se
         separa del centro, y para al soltarla.</p>
         <p>Con la lista de archivos activa, ↑ y ↓ pasan de un archivo a otro; las demás teclas son del vídeo.</p>"""),

        ("La línea de tiempo", "línea de tiempo timeline asas onda zoom miniatura botón derecho colores rayas marcas qué significa",
         """<p>Está debajo de la imagen. Un clic lleva a ese punto; arrastrando se recorre el vídeo. Al pasar el ratón se ve una
         miniatura aproximada.</p>
         <ul><li><b>Asas naranjas</b>: el inicio y el final del tramo. En Editar y Pericial están siempre en los extremos: arrástrelas
         hacia dentro para elegir el tramo.</li>
         <li><b>Botón derecho</b>: ir a ese punto, marcar ahí el inicio o el final, quitar el tramo, recortar, exportar ese fotograma
         y añadir un marcador.</li>
         <li><b>Ctrl + rueda</b> o pellizcar en el trackpad: ampliarla. {{Ver > Línea de tiempo completa}} vuelve a mostrarla
         entera.</li></ul>
         <p><b>Qué significa cada marca</b></p>
         <table border="1" cellspacing="0" cellpadding="4">
         <tr><td>Rayitas grises, abajo</td><td>Fotogramas clave</td></tr>
         <tr><td>Rayitas rojas, arriba</td><td>Fotogramas repetidos</td></tr>
         <tr><td>Líneas violetas</td><td>Cambios de escena</td></tr>
         <tr><td>Franja inferior verde</td><td>Movimiento</td></tr>
         <tr><td>Franja inferior roja, gris o ámbar</td><td>Imagen congelada, imagen negra o silencio</td></tr>
         <tr><td>Líneas celestes con A y B</td><td>Puntos de medición</td></tr>
         <tr><td>Banderines de colores</td><td>Marcadores, según su categoría</td></tr>
         <tr><td>Bloques turquesa numerados</td><td>Segmentos</td></tr>
         <tr><td>Onda</td><td>Sonido ({{Audio > Mostrar forma de onda}}, Ctrl+Alt+W)</td></tr></table>
         <p>En Pericial, {{Ver > Línea de tiempo por fotograma}} da el mismo ancho a todos los fotogramas. Es útil cuando hay saltos
         de tiempo o tiempos repetidos.</p>"""),

        ("Los datos del fotograma y la barra de abajo", "número fotograma total tiempo pts delta duración tipo i p b clave repetido "
         "idéntico verificado índice provisional tiempo reconstruido pts ambiguo incompleto ajustada barra estado",
         """<p>Junto a los botones de reproducción se lee el <b>número de fotograma</b> (el primero es el 0), su <b>tiempo</b> y,
         en Editar y Pericial, lo que dura (<b>Δ</b>) y su <b>tipo</b> (I, P o B). Al pulsar en el tipo se explica qué se puede hacer
         con cada uno; también en {{Ayuda > Tipos de fotograma}}.</p>
         <p>Para copiar el número, el tiempo y el PTS: botón derecho en la imagen &gt; «Copiar fotograma, tiempo y PTS».</p>
         <p><b>Abajo del todo</b>, en Editar y Pericial, se indica si esos números son fiables:</p>
         <table border="1" cellspacing="0" cellpadding="4">
         <tr><td><b>✓ Verificado</b></td><td>Se han leído todos los fotogramas: el índice es exacto.</td></tr>
         <tr><td><b>Índice provisional</b></td><td>Números sacados del archivo sin comprobar. {{Analizar > Analizar archivo}}
         (Ctrl+Mayús+A) los verifica.</td></tr>
         <tr><td><b>⏱ Tiempo reconstruido</b></td><td>Los tiempos no los grabó la cámara: los calcula el programa. No sirven por sí
         solos para medir velocidades.</td></tr>
         <tr><td><b>⚠ PTS ambiguo</b></td><td>Hay fotogramas con el mismo tiempo.</td></tr>
         <tr><td><b>⚠ Incompleto</b></td><td>Hubo errores al leer el archivo: puede faltar una parte.</td></tr>
         <tr><td><b>Ajustada</b></td><td>La imagen que se ve tiene ajustes. El archivo no cambia.</td></tr></table>
         <p><b>Fotogramas repetidos</b>: algunas cámaras repiten una imagen para rellenar. En Pericial,
         {{Analizar > Avisar de fotogramas repetidos}} lo indica junto al tipo. No sirven para medir una posición nueva.</p>
         <p>En Pericial, {{Ver > Mostrar datos sobre el vídeo}} pone estos datos encima de la imagen.</p>"""),

        ("Ampliar y mover la imagen", "zoom ampliar lupa mover minimapa rueda pantalla completa paneles ocultar tamaño real",
         """<ul><li><b>Rueda del ratón</b>: ampliar hacia el puntero ({{Ver > Ampliar}} y {{Ver > Reducir}} con + y −).
         <b>Arrastrar</b>: mover la imagen ampliada.</li>
         <li><b>Mayús + arrastrar</b>: ampliar una zona. <b>Doble clic</b> o <b>0</b>: {{Ver > Ver la imagen completa}}.</li>
         <li><b>Z</b>: {{Ver > Lupa de píxeles reales}}, con la posición y el color del punto. Alt + rueda cambia su aumento.</li>
         <li>Con mucho aumento aparece un minimapa que indica qué parte se ve.</li>
         <li>Con fotos: {{Ver > Tamaño real de la foto}} (un punto de la foto en cada punto de la pantalla) y
         {{Ver > Ver la foto a resolución completa}}.</li></ul>
         <p><b>Más sitio para la imagen</b></p>
         <ul><li><b>H</b>: {{Ver > Ocultar o mostrar los dos paneles}}. Por separado: {{Ver > Panel de archivos}} (Ctrl+B) y
         {{Ver > Mostrar panel lateral}} (P). El borde de cada panel se arrastra para cambiar su ancho.</li>
         <li><b>F</b>: {{Ver > Pantalla completa}}. Escape sale.</li></ul>"""),

        ("Mejorar la imagen", "ajustes brillo contraste gamma saturación niveles curva nitidez gris girar panel derecho imagen "
         "oscura noche automático preajuste histograma copiar pegar desentrelazar",
         """<p>Panel derecho, pestaña <b>Imagen</b> (Editar y Pericial). Los ajustes solo cambian lo que se ve: el archivo no se
         toca.</p>
         <ul><li><b>Para empezar</b>: «Auto: fotograma» busca un buen ajuste para la imagen que se ve, y «Auto: vídeo», uno que valga
         para todo el vídeo. En «Preajuste…» hay tres ya preparados: matrícula, semáforo y zona oscura.</li>
         <li><b>A mano</b>: brillo, contraste, gamma, saturación, nitidez, niveles, curva, ecualizar, escala de grises, desentrelazar,
         girar y proporción. En una imagen oscura, pruebe primero con <b>gamma</b>.</li>
         <li><b>Histograma</b>: los triángulos del panel se arrastran para ajustar el negro, los tonos medios y el blanco.
         {{Ver > Histograma}} (Ctrl+Alt+I) lo muestra más grande.</li>
         <li><b>Copiar… y Pegar</b> pasan los ajustes que elija a otro archivo.</li></ul>
         <p>«Restablecer todo» los quita. {{Edición > Deshacer cambio de ajustes}} (Ctrl+Alt+Z) y
         {{Edición > Rehacer cambio de ajustes}} van paso a paso. Para ver el antes y el después:
         [[Comparar imágenes y cámaras]].</p>
         <p>Al exportar puede elegir una copia «mejorada» con los ajustes, que queda anotada como derivada.</p>"""),

        ("Proporción de la imagen", "proporción aspecto estirada achatada estrecha deformada 4:3 16:9 píxeles cuadrados círculo rueda",
         """<p>Muchas cámaras de vigilancia guardan la imagen estrechada: por ejemplo, 704×576 píxeles que hay que ver a 1024×576. El
         programa la corrige en pantalla cuando el archivo lo indica. Si no lo indica, o lo indica mal, elija la proporción en el
         panel derecho, pestaña <b>Imagen</b>, o en {{Ver > Proporción de la imagen}}: 4:3, 16:9, 5:4, 3:2, píxeles cuadrados u otra
         que escriba.</p>
         <p>Para comprobarla, busque algo redondo visto de frente, como una rueda o una señal: debe verse redondo.</p>
         <p><b>Al exportar</b>, el fotograma original se guarda siempre tal como está en el archivo y, al lado, una copia con la
         proporción corregida; los datos se imprimen en esa copia. También salen corregidos el GIF, la hoja de contactos, las
         anotaciones y la comparación de cámaras. Queda anotado en el registro.</p>
         <p>La proporción elegida se guarda en el caso para cada vídeo. Al recodificar, la copia la lleva indicada. Un recorte sin
         pérdida o un cambio de formato conservan la que diga el archivo original.</p>"""),

        ("Comparar imágenes y cámaras", "comparar original ajustada dos vídeos lado a lado diferencia superpuestos cámaras "
         "sincronizadas multicámara desfase deriva sincronizar relojes",
         """<ul><li>{{Comparar > Comparar original y ajustada}} (Ctrl+Alt+C): el fotograma tal como está en el archivo y con sus
         ajustes de imagen.</li>
         <li>{{Comparar > Comparar con otro vídeo}}: lado a lado, superpuestos, o solo la diferencia, que resalta lo que cambia
         entre los dos. {{Comparar > Terminar comparación}} vuelve al vídeo normal.</li></ul>
         <p><b>Dos cámaras del mismo suceso</b>: {{Comparar > Comparar cámaras sincronizadas}} (Ctrl+Alt+2, en Pericial). Los relojes
         de dos cámaras casi nunca coinciden; aquí se igualan con sucesos que se ven en las dos:</p>
         <ol><li>Abra el vídeo de la cámara A y añada el de la B a la lista de archivos. En la ventana, elija la B.</li>
         <li>Quite la marca de «Enlazar B con A» y lleve cada una al mismo instante: un destello, un impacto o el cambio de un
         semáforo.</li>
         <li>Pulse «Añadir pareja». Con una pareja se calcula el desfase; con dos o más, separadas en el tiempo, también si un reloj
         corre más que el otro (la deriva).</li>
         <li>Vuelva a enlazarlas: al mover A, B va al mismo instante. Donde una no grabó se lee «Sin imagen».</li></ol>
         <p>La columna <b>Residuo</b> dice cuánto se aparta cada pareja: si una sale mucho mayor que las demás, revísela.
         «Exportar composición rotulada…» guarda las dos imágenes juntas.</p>"""),

        ("Fotografías", "foto fotografía heic raw exif gps mapa live photo movimiento iphone samsung dicom jxr ráfaga profundidad "
         "ubicación girar convertir",
         """<p>Las fotos se abren igual que los vídeos (JPG, PNG, HEIC, RAW, TIFF, WebP, JPEG XL, JXR, DICOM…). Espacio o → pasan a la
         siguiente. La barra inferior permite ampliar, girar la vista y usar la lupa.</p>
         <p><b>Sacar copias</b>, en Editar y Pericial:</p>
         <ul><li>{{Exportar > Tal como se ve}}, con los ajustes y el giro (Ctrl+E), o {{Exportar > Solo la zona ampliada}}.</li>
         <li>{{Exportar > Copia en otro formato}}. La lista solo muestra los que este equipo puede guardar (AVIF, por ejemplo, no está
         en todas las versiones de Windows).</li>
         <li>{{Exportar > Copia sin la ubicación GPS}} y {{Exportar > Copia sin ningún metadato}}: la imagen queda idéntica.</li></ul>
         <p><b>Datos y lugar</b>: la ficha técnica (Ctrl+I) muestra los datos EXIF, y {{Exportar > Ver dónde se tomó}} abre el lugar en
         el mapa si la foto lo guarda.</p>
         <p><b>Vídeo dentro de la foto</b>: junto al tamaño aparece «con vídeo» si es una Live Photo de iPhone (el vídeo es un .MOV con
         el mismo nombre, que debe estar en la misma carpeta) o una foto en movimiento de Samsung, Google u otros.
         {{Exportar > Vídeo e imágenes que lleva dentro la foto}} lo abre o lo extrae idéntico, y saca en PNG las demás imágenes:
         ráfagas, pares 3D, páginas y mapas de profundidad.</p>
         <p><b>RAW muy nuevos</b>: si el programa aún no sabe revelar los de una cámara, muestra la vista previa que lleva dentro y lo
         avisa. Los .GPR de GoPro se revelan como los demás; tardan alrededor de un segundo.</p>"""),

        ("Vídeos HDR", "hdr hlg hdr10 dolby vision iphone color apagado",
         """<p>Los iPhone y otros móviles recientes graban en <b>HDR</b>, con más luz y más colores de los que caben en una imagen
         normal. Al exportar un fotograma, un GIF, una hoja de contactos o una copia en H.264, el programa convierte los colores para
         que se vean como deben, y lo anota: los valores de los píxeles ya no son los del original.</p>
         <p>Las copias en H.265, FFV1 y ProRes, y los recortes sin recodificar, conservan el HDR tal cual.</p>"""),
    ]),

    ("Recortar, exportar y convertir", [
        ("Recortar un tramo sin pérdida", "recortar recorte cortar tramo sin pérdida corte inteligente fotograma clave ctrl+k entrada "
         "salida",
         """<ol><li><b>Elija el tramo</b> (en Editar o Pericial): arrastre las asas de los extremos de la línea de tiempo, o pulse
         <b>I</b> en el inicio y <b>O</b> en el final.</li>
         <li><b>Botón derecho sobre la línea de tiempo</b> y elija una de las dos formas:
           <ul><li><b>Corte inteligente (exacto)</b>: el vídeo empieza y termina justo en los fotogramas marcados. Se recodifican solo
           los pocos que hay hasta el siguiente fotograma clave (y los del final, si hace falta); el resto se copia tal cual. Antes de
           guardarlo se comprueba que están todos. En los pocos vídeos en que no puede salir exacto no se guarda nada y se aconseja
           recodificar.</li>
           <li><b>Sin recodificar nada</b>: calidad idéntica y muy rápido. A cambio, empieza en el fotograma clave anterior, que puede
           estar hasta unos segundos antes, y puede llevar uno o dos fotogramas de más al final (se avisa).</li></ul></li>
         <li><b>Elija dónde guardarlo.</b> La copia y sus datos quedan en el registro de custodia.</li></ol>
         <p>Para elegir también el formato de salida o las pistas: {{Editar vídeo > Recortar tramo sin pérdida}} (Ctrl+K).</p>
         <p><b>¿Por qué no es siempre exacto sin recodificar?</b> Un vídeo comprimido guarda imágenes completas solo de vez en cuando
         (los fotogramas clave); las demás son diferencias respecto a ellas. Un vídeo copiado tal cual solo puede empezar en una
         imagen completa.</p>
         <p>Para sacar varias partes a la vez: [[Varios segmentos]].</p>"""),

        ("Varios segmentos", "segmentos varios tramos trozos unir exportar segmentos csv losslesscut dividir invertir capítulos",
         """<ol><li>Marque un tramo y pulse «Añadir tramo» en el panel derecho, pestaña <b>Tramo</b>. Repítalo con cada parte.</li>
         <li>Pulse «Exportar…» y elija un archivo por segmento o todos unidos en uno.</li></ol>
         <p><b>Cuidado</b>: se copian sin recodificar, así que cada uno empieza en el fotograma clave anterior al que marcó y puede
         llevar imágenes de antes. Si necesita que empiecen en el fotograma exacto, recórtelos uno a uno con el corte inteligente:
         [[Recortar un tramo sin pérdida]].</p>
         <p>En la línea de tiempo se ven como bloques numerados: clic para elegir uno, doble clic para volver a ajustar sus asas y
         Supr para quitarlo. Ctrl+Z deshace cualquiera de estos cambios.</p>
         <ul><li><b>Dividir…</b>: crea segmentos de la misma duración a lo largo del vídeo o del tramo marcado.</li>
         <li><b>Invertir</b>: los cambia por las partes que quedan fuera. Sirve para quitar trozos.</li>
         <li><b>Guardar CSV…</b> e <b>Importar CSV…</b>: compatibles con LosslessCut.</li>
         <li><b>Copia con un capítulo por tramo</b>: el vídeo entero, sin recodificar, con capítulos para saltar a cada uno.</li></ul>
         <p>El tramo y los segmentos de cada vídeo se guardan en el caso y siguen ahí al volver. Si el archivo ha cambiado desde
         entonces no se recuperan, y el programa lo avisa.</p>"""),

        ("Exportar fotogramas", "exportar fotograma imagen png jpg tiff captura como el anterior ctrl+e ctrl+alt+e gif hoja contactos "
         "datos impresos plantilla fecha limpiar metadatos",
         """<ul><li>{{Exportar > Fotograma actual}} (botón de la cámara, Ctrl+E): guarda el fotograma como imagen. La principal es siempre
         el original sin ajustes. Si quiere, se crea además una copia con los datos impresos (tiempo, número, archivo…) y otra
         «mejorada» con los ajustes de imagen.</li>
         <li>{{Exportar > Fotograma actual como el anterior}} (botón de la cámara con flecha, Ctrl+Alt+E): con las mismas opciones y
         en la misma carpeta que el último de <b>ese mismo vídeo</b>, sin preguntar. El primero de cada vídeo pregunta. Nunca escribe
         encima de una imagen anterior.</li>
         <li>{{Exportar > Todos los fotogramas como imágenes}}: el vídeo entero o el tramo, con un índice CSV que lleva el número, el
         tiempo y la huella de cada imagen.</li>
         <li>{{Exportar > Tramo como GIF animado}}.</li>
         <li>{{Exportar > Hoja de contactos}}: muchas miniaturas en una imagen o un PDF, una cada cierto tiempo. Es una vista de
         conjunto: puede saltarse algo breve.</li></ul>
         <p><b>Fecha impresa</b>: sale de los datos del archivo. Muchos grabadores ponen ahí la hora en que se exportó, no la de
         grabación. Compárela con el reloj de la imagen.</p>
         <p>El tamaño, el fondo y el orden de los datos impresos se cambian en {{Caso > Plantilla de datos impresos}} (Pericial).</p>
         <p>Si el vídeo no tiene los píxeles cuadrados se crea además una copia corregida: [[Proporción de la imagen]].</p>
         <p>{{Exportar > Limpiar metadatos en todas las copias}} es una casilla: mientras esté marcada, <b>todo</b> lo que se exporte
         sale sin EXIF, GPS ni fechas.</p>"""),

        ("Anotar la imagen (flechas, textos, ocultaciones)", "marcar marcas anotar flechas texto ocultar tapar cara pixelar desenfocar "
         "editor ctrl+mayús+e sello regla capas compartir protegido anonimizar",
         """<p>El botón «Anotar» (Ctrl+Mayús+E) abre el editor sobre la foto o el fotograma actual. La imagen original no cambia.</p>
         <ul><li><b>Herramientas</b>: flecha (A), flecha curva (C), texto (T), cubierta opaca (M), pixelado (P), rectángulo (R), elipse
         (E) y regla en píxeles (L). V selecciona y mueve. En «Más» están las líneas, otras formas, el dibujo libre, las llamadas, los
         sellos numerados, el desenfoque y la zona que se exporta.</li>
         <li><b>Panel derecho</b>: el color, el grosor y las demás propiedades, las <b>capas</b> (para ocultar, bloquear u ordenar) y
         los ajustes de la imagen.</li>
         <li>Ctrl+Z y Ctrl+Mayús+Z deshacen y rehacen, y Ctrl+D duplica. El trabajo se guarda como borrador por si se cierra sin
         querer.</li></ul>
         <p><b>Para tapar una cara o una matrícula use la cubierta opaca.</b> El pixelado y el desenfoque pueden dejar algo
         reconocible.</p>
         <p><b>Exportar copia…</b> (Ctrl+E dentro del editor) ofrece varios perfiles. «Informe técnico» imprime los datos del fotograma.
         «Compartir protegido» entrega solo la imagen, sin ficha ni metadatos, y comprueba que lo tapado queda tapado.
         «Evidencia limpia» <b>quita todas las marcas, también las ocultaciones</b>.</p>"""),

        ("Convertir, recodificar y comprimir", "convertir formato recodificar comprimir reducir peso calidad tamaño girar mp4 mkv "
         "estabilizar ruido velocidad datos incrustados",
         """<ul><li>{{Editar vídeo > Cambiar formato sin recodificar}}: cambia la «caja» del archivo (MP4, MKV, MOV…) sin tocar la
         imagen. También repara marcas de tiempo de DVR. No todos los formatos admiten todo: las pistas que no caben (telemetría de
         GoPro, código de tiempo, subtítulos) se dejan fuera, se avisa y queda en el registro. MKV es el que más admite.</li>
         <li>{{Editar vídeo > Recodificar y procesar}}: crea un vídeo nuevo con otro perfil (H.264, H.265, sin pérdida…), tamaño o
         calidad. Con un <b>peso objetivo</b> se avisa si es demasiado poco para el tamaño elegido. También recorta el encuadre,
         estabiliza, reduce el ruido, cambia la velocidad e imprime el tiempo, el número de fotograma o un texto.</li>
         <li>{{Editar vídeo > Girar sin recodificar}}: indica a los reproductores que lo muestren girado (MP4 y MOV).</li></ul>
         <p><b>¿Cuál elijo?</b> Si solo necesita que se abra en otro programa, cambie el formato: la imagen es idéntica. Recodifique
         cuando haya que reducir el peso o cambiar la imagen; el resultado ya no es idéntico al original.</p>
         <p>«Interpolar» inventa fotogramas que no existían, y estabilizar o reducir el ruido alteran la imagen. Úselos para ver mejor,
         no como prueba.</p>
         <p>Los AVI no guardan en qué momento se ve cada fotograma: se deduce del propio vídeo y, si no se puede, se avisa.</p>"""),

        ("Trabajar en lote y carpeta vigilada", "lote varios muchos archivos convertir fotos unir vídeos imágenes a vídeo carpeta "
         "vigilada automático",
         """<p>El botón <b>En lote</b> de la barra superior (Editar y Pericial) hace lo mismo con muchos archivos a la vez:</p>
         <ul><li>{{En lote > Convertir fotos en lote}}: con preajustes de calidad, tamaño o peso máximo.</li>
         <li>{{En lote > Cambiar el contenedor de varios vídeos}} y {{En lote > Recodificar varios vídeos}}.</li>
         <li>{{En lote > Unir vídeos}}: sin pérdida si son trozos de la misma cámara. Si son distintos hay que recodificar, y se
         ajustan al tamaño del primero.</li>
         <li>{{En lote > Crear vídeo a partir de imágenes}}: en el orden de sus nombres.</li></ul>
         <p><b>Carpeta vigilada</b>: {{Caso > Carpeta vigilada}} (Pericial) procesa cada vídeo nuevo que se copie en una carpeta. Los que
         ya estaban no se tocan. Las copias van a otra carpeta y quedan en el registro. Sigue en marcha aunque cierre su ventana,
         mientras el programa esté abierto; abajo se indica.</p>
         <p>{{Ver > Centro de tareas}} (Ctrl+Alt+T) muestra lo que está en marcha, permite cancelarlo y guarda el detalle de lo que ha
         terminado.</p>"""),

        ("Sonido y subtítulos", "audio volumen silenciar pista desfase sincronizar extraer sustituir normalizar subtítulos srt mp3 wav",
         """<ul><li><b>Volumen</b>: Ctrl + ↑ / ↓. {{Audio > Silenciar}}: M. Si el vídeo tiene varias pistas, se eligen en
         {{Audio > Pista de audio}}.</li>
         <li><b>El sonido va adelantado o retrasado</b>: {{Audio > Desfase de audio}} lo corrige al reproducir y
         {{Audio > Guardar copia con el desfase}} crea una copia corregida.</li>
         <li><b>Se oye muy bajo</b>: {{Audio > Normalizar sonoridad}} crea una copia con el volumen igualado. No la use para medir
         niveles. Para quitar ruido o destacar la voz: [[Mejorar la escucha]].</li>
         <li><b>Poner otro sonido</b>: {{Audio > Sustituir o añadir audio}}.</li>
         <li><b>Sacar el sonido</b>: {{Exportar > Extraer audio}}, tal cual o en WAV, FLAC, MP3 o AAC.</li>
         <li><b>Subtítulos</b>: {{Ver > Subtítulos}} los elige o carga un archivo. {{Audio > Desfase de subtítulos}} los ajusta y
         {{Exportar > Extraer subtítulos}} los guarda aparte.</li>
         <li>{{Exportar > Extraer todas las pistas}} separa el vídeo, el audio y lo demás.</li></ul>
         <p>Todas son copias: el original no cambia. Salvo el volumen, las pistas y la mejora de la escucha, están en Editar y
         Pericial.</p>"""),
    ]),

    ("Analizar y medir", [
        ("Medir tiempos y distancias", "medir medida tiempo distancia velocidad km/h a b medición sensibilidad guardar error",
         """<ol><li>Vaya al primer fotograma y pulse <b>A</b>; vaya al segundo y pulse <b>B</b> (en Editar o Pericial). El panel
         derecho, pestaña <b>Medir</b>, muestra cuánto pasa entre ellos, en fotogramas y en segundos. También se abre con
         {{Analizar > Medir velocidad o tiempo}}.</li>
         <li><b>Para la velocidad media</b>, escriba la distancia real entre los dos puntos. Los decimales valen con punto o con coma:
         25.5 y 25,5 son lo mismo. Compruebe siempre la cifra que queda en la casilla.</li>
         <li>«Guardar medición» la conserva en el caso, con un nombre y la procedencia de la distancia (plano, cinta…). «Al registro»
         la anota en el registro de custodia.</li></ol>
         <ul><li>A−1, A+1, B−1 y B+1 mueven cada punto un fotograma.</li>
         <li><b>Sensibilidad…</b> muestra cómo cambia el resultado si A o B se movieran uno o más fotogramas. Conviene mirarla antes de
         dar una velocidad: en un tramo corto, un solo fotograma puede cambiar mucho la cifra.</li></ul>
         <p>El tiempo sale de la marca real de cada fotograma, no de los fotogramas por segundo que declara el archivo, así que vale
         también si la frecuencia es variable. No mida con <b>Tiempo reconstruido</b> sin comprobarlo antes:
         [[Los datos del fotograma y la barra de abajo]].</p>"""),

        ("Marcadores temporales", "marcadores marcador n momentos importantes panel marcadores cronología instante cero categoría",
         """<p>Un marcador señala un momento del vídeo. En <b>Pericial</b>, la tecla <b>N</b>
         ({{Reproducir > Marcadores temporales}}) lo pone donde está. En cualquier modo, botón derecho en la línea de tiempo &gt;
         «Añadir un marcador aquí».</p>
         <ul><li>En el panel izquierdo, pestaña <b>Marcadores</b>, un clic lleva a ese momento, y un doble clic en el nombre, la categoría
         o el comentario permite cambiarlos.</li>
         <li><b>.</b> y <b>,</b> van al siguiente y al anterior. Retroceso vuelve al punto de antes del salto.</li>
         <li>Ctrl+Z deshace añadir, borrar o editar.</li>
         <li>Un marcador <b>provisional</b> se puso antes de tener la huella o el índice exacto del vídeo.</li></ul>
         <p><b>Cronología</b> ({{Caso > Cronología del archivo actual}}): los marcadores del vídeo en orden, con el tiempo de cada uno
         respecto a un <b>instante cero</b> que usted elige, por ejemplo el impacto. Se exporta en CSV o en HTML con miniaturas.</p>"""),

        ("Análisis y detección", "analizar análisis escenas negro congelado congelación silencios eventos vfr cadencia salto "
         "discontinuidad",
         """<p><b>Análisis completo</b>: en Pericial se hace solo al abrir el vídeo. Da el índice exacto de fotogramas, la cadencia real,
         los saltos de tiempo y los fotogramas repetidos. Desde otro modo, {{Analizar > Analizar archivo}} (Ctrl+Mayús+A) pasa a
         Pericial y lo lanza.</p>
         <p><b>Detectar</b>, en Editar y Pericial:</p>
         <ul><li>{{Analizar > Detectar cambios de escena}}. Alt+Av Pág y Alt+Re Pág van al siguiente y al anterior
         ({{Analizar > Cambio de escena siguiente}} y {{Analizar > Cambio de escena anterior}}).</li>
         <li>{{Analizar > Detectar imagen negra}}, {{Analizar > Detectar imagen congelada}} y {{Analizar > Detectar silencios}}.</li>
         <li>{{Analizar > Lista de eventos detectados}}: todo lo encontrado, en una lista para ir a cada momento.</li></ul>
         <p>En Pericial, además, se salta de una a otra: {{Analizar > Congelación siguiente}}, {{Analizar > Congelación anterior}},
         {{Analizar > Discontinuidad (salto de tiempo) siguiente}} y {{Analizar > Discontinuidad anterior}}. Una discontinuidad es un
         hueco de tiempo: puede faltar imagen.</p>
         <p>Lo detectado se ve en la línea de tiempo. Para saber cuándo se mueve algo: [[Buscar momentos con movimiento]].</p>"""),

        ("Buscar momentos con movimiento", "movimiento buscar cámara fija vigilancia grabación larga detectar actividad zona",
         """<p>Para grabaciones largas de una cámara fija: {{Analizar > Buscar momentos con movimiento}} señala dónde se mueve algo,
         para no tener que verla entera. Los momentos salen en la línea de tiempo y en una lista; un clic lleva a cada uno.</p>
         <ul><li><b>Solo en una zona</b>: amplíe antes con la rueda la parte que interesa y marque la casilla.</li>
         <li><b>Sensibilidad</b>: se cambia después de buscar, sin repetir la búsqueda.</li>
         <li><b>Completa o rápida</b>: la rápida mira solo los fotogramas clave y puede saltarse lo que dure menos de dos o tres
         segundos.</li>
         <li>Los momentos se pueden convertir en marcadores o en segmentos para exportarlos.</li></ul>
         <p>Es una ayuda para saber <b>dónde mirar</b>, no una prueba de que en el resto no ocurra nada: un movimiento muy pequeño,
         lento o tapado puede no detectarse.</p>"""),

        ("Aclarar una matrícula u otro detalle", "matrícula placa aclarar borrosa ilegible ruido noche unir fotogramas media mediana "
         "enderezar perspectiva superresolución leer cartel",
         """<p>Cuando la matrícula se ve en varios fotogramas pero en ninguno se lee bien: {{Analizar > Aclarar matrícula o detalle}} los
         junta en una sola imagen. El ruido y la compresión cambian de un fotograma a otro y se compensan; lo que se repite queda.
         También vale para un cartel, un logotipo o una pegatina.</p>
         <ol><li>Póngase en el fotograma en que mejor se vea y abra la función (también está al hacer clic con el botón derecho en la
         imagen).</li>
         <li>Arrastre un recuadro sobre la matrícula y lleve cada <b>esquina</b> a la esquina de la placa. La rueda amplía, el botón
         derecho mueve la imagen y las flechas ajustan la última esquina tocada.</li>
         <li>Pulse <b>Unir fotogramas</b>. Arriba se ve un fotograma suelto y, debajo, el resultado con el mismo encuadre.</li></ol>
         <ul><li><b>Fotogramas</b>: cuántos se buscan antes y después, hasta 40 a cada lado. Los que no coinciden (la placa tapada,
         otro vehículo, imagen repetida) se apartan solos y se dice por qué. En la lista puede quitar o poner cualquiera y verlo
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

        ("Datos de la cámara: velocidad, GPS y hora", "velocidad gps hora cámara de coche dashcam gopro acelerómetro telemetría "
         "recorrido mapa gpx csv posición aceleración",
         """<p>Muchas cámaras de coche y las GoPro guardan, junto al vídeo, la posición, la velocidad, la hora del GPS y la aceleración.
         {{Analizar > Datos de la cámara}} los muestra mientras se ve el vídeo: la medida de ese instante, las gráficas y el recorrido
         dibujado, sin necesidad de Internet. Un clic en la gráfica lleva a ese momento.</p>
         <ul><li><b>Mostrar sobre el vídeo</b> los pone en pantalla. Al exportar fotogramas con datos impresos se puede añadir la línea
         de la cámara.</li>
         <li><b>Guardar datos (CSV)</b> da una fila por medida con su fotograma, y <b>Guardar recorrido (GPX)</b> sirve para Google Earth
         o QGIS.</li>
         <li><b>Dos velocidades</b>: la que anotó la cámara y la calculada con sus posiciones. Si no concuerdan, se avisa.</li></ul>
         <p><b>Cuidado</b>: el GPS suele ir retrasado hasta un segundo o más respecto a la imagen y falla en túneles y entre edificios.
         Contraste los datos antes de usarlos en un informe. No todas las cámaras los guardan, y se pierden al convertir o reenviar el
         vídeo: use el archivo original de la tarjeta.</p>"""),

        ("Mejorar la escucha", "audio escuchar ruido voz zumbido ecualizador volumen oír claridad conversación viento canal",
         """<p>{{Audio > Mejorar la escucha}} ayuda a entender lo que se dice en una grabación. Se oye al momento, con el vídeo en marcha,
         y al quitar la marca de arriba se compara con el original.</p>
         <ul><li><b>Reducir el ruido</b>: el programa mide el ruido en los momentos más callados. Es más preciso si marca con I y O (en
         Editar o Pericial) un trozo donde solo se oiga el ruido y pulsa «Tomarlo del tramo marcado».</li>
         <li><b>Quitar zumbido</b> de la red eléctrica (50 Hz en Europa), <b>solo la voz</b>, <b>ecualizador</b>, <b>igualar</b> y
         <b>subir el volumen</b>, y elegir <b>canal</b>.</li>
         <li><b>Guardar copia…</b> guarda el sonido, o el vídeo con ese sonido, tal como se oye. Queda anotado en el registro con todos
         los ajustes.</li></ul>
         <p>El original y las demás exportaciones no cambian. Un ajuste fuerte puede deformar o borrar sílabas, y no recupera lo que no
         se grabó: compare siempre con el original antes de transcribir.</p>"""),
    ]),

    ("Vídeos que no se abren", [
        ("Grabaciones de videovigilancia", "dvr nvr grabador cámara seguridad xmeye xiongmai hikvision dahua h264 copia legible "
         "envoltorio propio genetec g64 g64x no se ve no abre",
         """<p>Muchos grabadores guardan el vídeo en un formato propio que otros programas no abren. Al abrir uno, el programa lo examina
         y pasa una de estas cosas:</p>
         <ul><li><b>Se ve directamente</b>: la mayoría de los .dav de Dahua, los MP4 de Hikvision y los AVI.</li>
         <li><b>Se puede crear una copia legible</b>: los grabadores XMeye (placa Xiongmai, que llevan muchas marcas blancas) y otros
         con vídeo H.264 o H.265 normal dentro. La copia es un MKV en la carpeta «conversiones» del caso, sin recodificar. El original
         no se modifica y todo queda en el registro de custodia. Si contestó «Ahora no», use
         {{Archivo > Reparar vídeo o crear copia legible}}.</li>
         <li><b>Genetec Security Center (.g64)</b>: se crea una copia MKV con el vídeo y el sonido sin recodificar y el tiempo de cada
         imagen, y se indica la hora de inicio en hora universal (UTC). Los .g64x solo se leen si no están comprimidos ni cifrados.
         Genetec no publica cómo es el formato: compruebe la copia con Genetec Video Player, su programa gratuito para Windows, que
         también guarda en MP4.</li>
         <li><b>No se puede leer</b>: formatos cerrados (el antiguo de Hikvision, el último de Dahua…) o vídeo cifrado. El programa dice
         qué hay que pedir. Pida siempre la grabación original y, además, una copia en MP4 o AVI.</li></ul>
         <p><b>Cuidado con los tiempos.</b> En una copia legible los tiempos no los puso la cámara: se reconstruyen con la frecuencia que
         declara el grabador o, si no la da, con la que usted indique. El programa lo avisa con «Tiempo reconstruido». No sirven por sí
         solos para medir velocidades: compruébelos con el reloj impreso en la imagen.</p>
         <p>Si la imagen sale estrecha o achatada: [[Proporción de la imagen]].</p>"""),

        ("Reparar un vídeo incompleto", "reparar vídeo mp4 mov dañado incompleto corrupto índice moov no se abre batería accidente gopro",
         """<p>Si la cámara se apaga de golpe o la copia se corta a medias, el MP4 o MOV se queda sin índice y ningún programa lo abre,
         aunque el vídeo esté dentro. Al abrirlo, el programa lo explica y ofrece crear una <b>copia reparada</b>. También en
         {{Archivo > Reparar vídeo o crear copia legible}}.</p>
         <ul><li><b>Primero</b>, compruebe que el archivo pesa lo mismo que en la tarjeta de origen. Si no, vuelva a copiarlo.</li>
         <li><b>Vídeo de referencia</b>: otro vídeo que sí se abra, de la <b>misma cámara y con los mismos ajustes</b>. El programa
         propone uno si lo encuentra en la carpeta. Con él se recupera también el sonido.</li>
         <li><b>Sin referencia</b> solo se puede con algunas cámaras, sin sonido e indicando los fotogramas por segundo.</li></ul>
         <p>La imagen y el sonido se copian sin recodificar y el original no se modifica. <b>Los tiempos se reconstruyen</b> con la
         frecuencia de la referencia, y se avisa con «Tiempo reconstruido»: no sirven por sí solos para medir velocidades. Si el índice
         estaba en el archivo, pero fuera de su sitio, se conservan los tiempos originales.</p>"""),
    ]),

    ("Caso y custodia", [
        ("El caso y el registro de custodia", "caso carpeta registro custodia manifiesto privacidad gestor nuevo abrir sesión continuar "
         "dónde se guarda",
         """<p>Un <b>caso</b> es una carpeta donde van las copias, los marcadores, las mediciones y el <b>registro de custodia</b>. Siempre
         hay uno activo: si no elige ninguno, el programa crea uno con la fecha en Documentos &gt; Visor Pericial &gt; Casos. Abajo a la
         izquierda se lee cuál es. Todo esto está en Pericial.</p>
         <ul><li>{{Caso > Nuevo caso}} y {{Caso > Abrir carpeta de caso}}. {{Caso > Gestor de casos}} (Ctrl+Alt+K) enseña los que ha
         usado, para volver a uno.</li>
         <li>{{Caso > Mostrar carpeta del caso}} la abre en el explorador.</li>
         <li>{{Caso > Continuar la sesión guardada}} vuelve a abrir los archivos que tenía abiertos la última vez.</li></ul>
         <p><b>Registro de custodia</b> ({{Caso > Registro de custodia}}): una línea por operación con la fecha, qué se hizo, con qué
         archivo y qué resultó. Al elegir una se ve debajo todo su detalle, también la versión del programa. El <b>PDF</b> lleva primero
         ese resumen y después un anexo con rutas, huellas y órdenes, con la misma numeración. El <b>CSV</b> lleva todos los datos.</p>
         <p><b>Manifiesto de derivados</b>: la lista de las copias creadas en el caso, con su huella.
         {{Caso > Crear manifiesto de derivados}} al entregar el trabajo permite que otra persona, con
         {{Caso > Verificar manifiesto de derivados}}, compruebe qué coincide, qué ha cambiado y qué falta.</p>
         <p>{{Caso > Modo privacidad}} no guarda historial ni recientes y oculta las rutas. Lo marcado en cada vídeo (tramo, segmentos y
         medición) se conserva solo mientras el programa está abierto. El registro de custodia sigue anotándolo todo.</p>"""),

        ("Ficha técnica, huella e integridad", "ficha técnica huella hash sha256 sha-256 md5 integridad verificar metadatos exif códec "
         "autenticidad",
         """<p>{{Archivo > Ficha técnica}} (Ctrl+I, en Editar y Pericial): formato, códec, frecuencia real, si es constante (CFR) o
         variable (VFR), fotogramas repetidos, metadatos y huella. Se exporta en PDF o CSV ({{Exportar > Ficha técnica}}). Al dejar el
         ratón sobre un dato se explica qué es.</p>
         <p>Los metadatos ampliados (EXIF, XMP, QuickTime, GPS) los lee ExifTool, que va incluido; {{Ayuda > Acerca de}} muestra su
         versión.</p>
         <p>La <b>huella</b> (SHA-256 y MD5) identifica el archivo: si cambia un solo bit, cambia la huella. En Pericial se calcula al
         abrir; en Ver y Editar, al exportar o al pasar a Pericial. {{Archivo > Verificar integridad del original}} (o el botón del panel
         derecho, pestaña Archivo) la vuelve a calcular y la compara.</p>
         <p>La fecha de creación del disco cambia al copiar el archivo, y la de los metadatos puede estar en hora UTC o ser la de la
         exportación: ninguna prueba por sí sola cuándo se grabó.</p>"""),

        ("Informe del caso en un PDF", "informe pdf caso portada imágenes pie de foto huellas mediciones cronología juzgado",
         """<p>{{Caso > Informe del caso}} (modo Pericial) reúne en un solo PDF lo que ya está guardado en el caso: archivos examinados con
         sus huellas, imágenes, mediciones, marcadores y cronología, datos de la cámara, operaciones realizadas y copias creadas.</p>
         <ul><li><b>Contenido</b>: título, expediente, autor, a petición de quién, texto propio y qué apartados se incluyen.</li>
         <li><b>Imágenes</b>: marque las que van, arrástrelas para ordenarlas y escriba el pie de cada una.</li>
         <li><b>Comprobar huellas</b>: vuelve a calcularlas para confirmar que ningún archivo ha cambiado. Si alguno no coincide o no se
         encuentra, el informe lo dice.</li></ul>
         <p>Para que una medición aparezca, guárdela antes: [[Medir tiempos y distancias]].</p>
         <p>Lo escrito se recuerda para la próxima vez. Se guarda en la carpeta «informes» del caso y no cambia ningún archivo.</p>"""),
    ]),

    ("Teclado, apariencia y problemas", [
        ("Deshacer y rehacer", "deshacer rehacer ctrl+z ctrl+mayús+z error equivocación",
         """<p>{{Edición > Deshacer}} (<b>Ctrl+Z</b>) y {{Edición > Rehacer}} (<b>Ctrl+Mayús+Z</b>) actúan en la ventana que está delante:
         tramo, segmentos, marcadores, lista de archivos y ajustes de imagen o, en el editor, las anotaciones. Si está escribiendo en un
         campo de texto, primero deshacen lo escrito en él.</p>
         <p>Los ajustes de imagen tienen además su propio deshacer (Ctrl+Alt+Z), que no toca lo demás.</p>
         <p>Las copias ya guardadas no se deshacen: si una no vale, bórrela de su carpeta. El original nunca cambia.</p>"""),

        ("Atajos, comandos y apariencia", "atajos teclado buscar comando paleta tema oscuro claro densidad letra grande pantalla "
         "completa mac cmd",
         """<ul><li>{{Ayuda > Atajos de teclado}} (tecla <b>?</b>) o, aquí mismo, [[Todos los atajos de teclado]].</li>
         <li>{{Ver > Buscar comando}} (<b>Ctrl+Mayús+P</b>) encuentra cualquier orden por su nombre.</li>
         <li>{{Ver > Tema}}: ocho temas, claros y oscuros; uno es de alto contraste.</li>
         <li>{{Ver > Densidad de la interfaz}}: el tamaño de botones y textos. «Ampliada» si la letra le resulta pequeña.</li>
         <li>{{Ver > Modo > Restablecer la distribución de los paneles}} los devuelve a su sitio.</li></ul>
         <p>En el Mac se usa Cmd donde Windows usa Ctrl, y Alt es la tecla Opción (⌥).</p>"""),

        ("Si algo va lento o falla", "lento rendimiento problema error registro errores parada atascada no avanza cierre aceleración "
         "hardware diagnóstico versión autor caché memoria",
         """<p><b>Va lento.</b> {{Ver > Rendimiento}} ajusta cuánto trabaja en segundo plano: «Económico» si el equipo tiene poca memoria.
         {{Ayuda > Aceleración por hardware}} muestra qué hace la tarjeta gráfica. Si el vídeo se ve mal o a saltos, pruebe a quitar
         {{Ver > Rendimiento > Decodificación por hardware}} y reinicie. {{Ver > Rendimiento > Tamaño de la caché}} permite vaciar lo
         guardado para abrir más rápido.</p>
         <p><b>Una exportación no avanza.</b> Si pasa dos minutos parada, se avisa y abajo se lee «sin avanzar desde hace…». Algunos pasos
         son lentos y no dan señales (el final de un archivo muy grande, por ejemplo): puede esperar o cancelarla con la ×. El original no
         se toca y no queda nada a medias.</p>
         <p><b>Se perdió un aviso.</b> La campana de la esquina inferior derecha guarda los de la sesión con su texto completo.</p>
         <p><b>Hay que comunicar un problema.</b></p>
         <ol><li>Indique la <b>versión</b>: se lee siempre en la esquina inferior izquierda, junto al autor del programa.
         {{Ayuda > Acerca de}} da además el identificador exacto.</li>
         <li>{{Ayuda > Registro de errores}} guarda el detalle de lo que ha fallado y de los cierres de golpe. No lleva rutas ni nombres de
         archivos y no sale de su equipo: use «Copiar todo» o «Guardar como…» y envíelo.</li>
         <li>Si es un problema de velocidad, marque {{Ayuda > Diagnóstico de rendimiento}}, repita lo que va lento y envíe lo que haya en
         {{Ayuda > Abrir la carpeta del diagnóstico}}. Tampoco lleva rutas ni imágenes.</li></ol>"""),

        ("¿Hay que repetir algo hecho con otra versión?", "versión anterior corregido fallo importante repetir avi mkv ts mpg hdr "
         "velocidad distancia",
         """<p>Algunas versiones corrigieron fallos que podían afectar a un trabajo ya hecho. La versión con que se hizo cada copia está en
         el registro de custodia ({{Caso > Registro de custodia}}).</p>
         <table border="1" cellspacing="0" cellpadding="4">
         <tr><th align="left">Hecho con una versión anterior a la</th><th align="left">Repita</th></tr>
         <tr><td><b>0.16.3</b></td><td>Copias y recortes sin recodificar de vídeos <b>AVI</b>: podían llevar un fotograma equivocado al
         final o en otro orden.</td></tr>
         <tr><td><b>0.15.2</b></td><td>Fotogramas y tramos exportados de <b>TS, MTS, M2TS, MPG y VOB</b>, que podían ser de otro momento.
         Mediciones y fotogramas de <b>MKV</b>, que podían ir desplazados uno. Recortes de <b>MKV y WMV</b>, que empezaban antes de lo
         indicado.</td></tr>
         <tr><td><b>0.14.1</b></td><td><b>Velocidades</b> en las que se escribió la distancia con punto (25.5): podía leerse como 255, y
         salían diez veces mayores.</td></tr>
         <tr><td><b>0.14.0</b></td><td>Fotogramas y copias en H.264 de vídeos <b>HDR</b>: salían con los colores apagados.</td></tr></table>
         <p>El detalle está en [[Novedades de versiones anteriores]].</p>"""),
    ]),

    (NEWS_GROUP, [
        (f"Novedades de la {NOVEDADES_VERSION}", "novedades cambios versión nuevo ayuda",
         """<ul><li><b>Ayuda revisada entera</b>: comprobada con el programa, menú por menú, y corregida donde se había quedado antigua.
         Los apartados van agrupados por temas y empieza por una [[¿Qué quiere hacer?|guía rápida]].</li>
         <li><b>Apartados nuevos</b>: [[Los datos del fotograma y la barra de abajo]], [[Comparar imágenes y cámaras]],
         [[Trabajar en lote y carpeta vigilada]], [[Sonido y subtítulos]] y
         [[¿Hay que repetir algo hecho con otra versión?]].</li>
         <li><b>Mejor buscador</b>: lo más parecido sale primero, no importa si escribe en singular o en plural, y las palabras encontradas
         aparecen marcadas. También busca en los atajos de teclado.</li>
         <li><b>Enlaces</b> de un apartado a otro, con un botón para volver.</li>
         <li><b>Corregido</b>: «Reparar vídeo o crear copia legible de una grabación…» (menú Archivo) no se podía pulsar justo cuando el
         vídeo abierto no se podía ver, que es cuando hace falta.</li></ul>"""),
        ("Novedades de versiones anteriores", "novedades historial cambios versiones anteriores", HISTORY),
    ]),
]


# ------------------------------------------------------------------ marcas propias → HTML
def _url(title: str) -> str:
    return f"{SCHEME}:{quote(title, safe='')}"


def _render(text: str) -> str:
    def link(m):
        title, _, label = m[1].partition("|")
        title = " ".join(title.split())
        return f'<a href="{_url(title)}">{label or title}</a>'
    text = re.sub(r"\[\[([^\]]+)\]\]", link, text)
    text = re.sub(r"\{\{([^}]+)\}\}", lambda m: "<b>" + " &gt; ".join(p.strip() for p in m[1].split(">")) + "</b>", text)
    return _keys(text)


def _keys(text: str) -> str:
    """En el Mac los atajos van con Cmd (salvo el cambio de pestaña)."""
    return re.sub(r"\bCtrl(?=\s?\+)(?!\+(?:Mayús\+)?Tab)", "Cmd", text) if IS_MAC else text


GROUPS = [(g, [(t, _keys(k.replace("ctrl", "Ctrl")), _render(b)) for t, k, b in items]) for g, items in _GROUPS]
SECTIONS: list[tuple[str, str, str]] = [s for _g, items in GROUPS for s in items]


def menu_paths() -> list[list[str]]:
    """Las rutas de menú que nombra la ayuda, para comprobar que existen."""
    return [[p.strip() for p in " ".join(m.split()).split(">")]
            for _g, items in _GROUPS for _t, _k, b in items for m in re.findall(r"\{\{([^}]+)\}\}", b)]


@lru_cache(maxsize=1)
def keys_section() -> tuple[str, str, str]:
    """La misma lista de Ayuda > Atajos de teclado, para poder buscar en ella."""
    from .window.common import SHORTCUTS
    out = []
    for name, items in SHORTCUTS:
        rows = "".join(f"<tr><td><b>{html.escape(k)}</b></td><td>{html.escape(d)}</td></tr>" for k, d in items)
        out.append(f'<h3>{html.escape(name)}</h3><table border="1" cellspacing="0" cellpadding="4">{rows}</table>')
    return KEYS_TITLE, "atajos teclas teclado", "".join(out)


def _term(name: str, text: str) -> str:
    return f"<p><b>{html.escape(name)}</b><br>{html.escape(text)}</p>"


def contents(glossary: dict[str, str] | None = None) -> list[tuple[str, list[tuple[str, str]]]]:
    """Todos los apartados por grupos: [(grupo, [(título, html)])]. Atajos y glosario, antes de las novedades."""
    ref = [keys_section()[::2]]
    if glossary:
        ref.append((GLOSSARY_TITLE, "".join(_term(k, v) for k, v in sorted(glossary.items(), key=lambda x: _fold(x[0])))))
    out = [(g, [(t, b) for t, _k, b in items]) for g, items in GROUPS]
    at = next(i for i, (g, _items) in enumerate(out) if g == NEWS_GROUP)
    return out[:at] + [("Consulta", ref)] + out[at:]


# ------------------------------------------------------------------ buscador
_STOP = set("a al algo como con cual cuando de del donde e el en es esta este la las lo los me mi o para por puedo que quiero "
            "se si sin su sus un una unos y".split())


def plain(text: str) -> str:
    """Texto sin etiquetas, para buscar."""
    return html.unescape(re.sub(r"<[^>]+>", " ", text))


def _fold(s: str) -> str:
    """Minúsculas y sin acentos, letra a letra: el resultado mide lo mismo que el texto."""
    return "".join(unicodedata.normalize("NFD", c)[0].lower()[:1] or c for c in s)


def _raw_words(query: str) -> list[str]:
    return [w.strip("¿?¡!.,;:«»\"'()") or w for w in _fold(query).split()]


def query_words(query: str) -> list[str]:
    """Las palabras que cuentan de lo que se ha escrito, sin «cómo», «de», «un»… y sin la terminación: «recorto»,
    «recortar» y «recortes» buscan lo mismo."""
    raw = _raw_words(query)
    out = []
    for w in [w for w in raw if w not in _STOP] or raw:
        stem = re.sub(r"(?:[aei]r|[aeo])$", "", re.sub(r"s$", "", w)) if w.isalpha() else w
        out.append(stem if len(stem) >= 4 else w)
    return out


def _word_re(word: str) -> str:
    """Desde el principio de una palabra; las muy cortas («ve», «avi»), enteras."""
    return r"(?<!\w)" + re.escape(word) + (r"(?!\w)" if len(word) < 4 else "")


def search(query: str, glossary: dict[str, str] | None = None) -> list[tuple[str, str]]:
    """Apartados (título, html) con TODAS las palabras buscadas en el título, las claves o el texto, el más parecido
    primero. Si ninguno las tiene todas, los que tienen más. Sin distinguir mayúsculas, acentos ni terminaciones. Sin
    búsqueda, todos en su orden."""
    words = query_words(query)
    if not words:
        return [s for _g, items in contents(glossary) for s in items]
    old = {t for g, items in GROUPS if g == NEWS_GROUP for t, _k, _b in items}
    items = [*SECTIONS, keys_section()]
    items += [(f"Glosario: {k}", "", _term(k, v)) for k, v in (glossary or {}).items()]
    pats = [re.compile(_word_re(w)) for w in words]
    raw = _raw_words(query)
    phrase = re.compile(r"(?<!\w)" + r"\s+".join(map(re.escape, raw))) if len(raw) > 1 else None
    found = []
    for n, (t, k, body) in enumerate(items):
        ft, fk, fb = _fold(t), _fold(k), _fold(plain(body))
        hits, score = 0, 0
        term = n > len(SECTIONS)  # del glosario: detrás de las explicaciones, salvo que se pida justo esa palabra
        for p in pats:
            s = (4 if term else 12) * bool(p.search(ft)) + 6 * bool(p.search(fk)) + min(3, len(p.findall(fb)))
            hits += s > 0
            score += s
        if hits:
            if term and ft == _fold("Glosario: ") + " ".join(raw):
                score += 40
            if phrase and (phrase.search(ft) or phrase.search(fk) or phrase.search(fb)):
                score += 10  # escrito tal cual
            if t in old and not any(w.startswith(("noved", "version")) for w in words):  # nombran casi todo: al final
                score = 0
            found.append((-hits, -score, n, t, body))
    best = max((-f[0] for f in found), default=0)
    if best < len(words) and best * 2 < len(words):
        return []
    return [(t, body) for hits, _s, _n, t, body in sorted(found) if -hits == best]


def highlight(body: str, query: str, style: str) -> str:
    """El HTML con las palabras buscadas marcadas. No toca las etiquetas."""
    words = query_words(query)
    if not words:
        return body
    pat = re.compile("(?:" + "|".join(_word_re(w) for w in sorted(words, key=len, reverse=True)) + r")\w*")
    out = []
    for part in re.split(r"(<[^>]+>|&#?\w+;)", body):
        if part[:1] in "<&" or not part:
            out.append(part)
            continue
        i = 0
        for m in pat.finditer(_fold(part)):
            out.append(f'{part[i:m.start()]}<span style="{style}">{part[m.start():m.end()]}</span>')
            i = m.end()
        out.append(part[i:])
    return "".join(out)
