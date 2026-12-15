"""Explicaciones breves, en lenguaje llano, de cada concepto que aparece en la aplicación.
Se usan como ayuda emergente (al dejar el ratón encima) y en Ayuda > Glosario."""
from __future__ import annotations

GLOSSARY: dict[str, str] = {
    # ---------------------------------------------------------------- tipos de fotograma
    "Fotograma I": "Fotograma completo (clave o intra). Contiene la imagen entera sin depender de otros: es el "
                   "más fiable. Los cortes sin recodificar solo pueden empezar en uno de estos.",
    "Fotograma P": "Fotograma predicho. Solo guarda lo que ha cambiado respecto a un fotograma anterior; para "
                   "verlo hay que reconstruirlo a partir de él.",
    "Fotograma B": "Fotograma bidireccional. Se reconstruye usando fotogramas anteriores y posteriores. Es el que "
                   "más comprime y el que más depende de otros.",
    "Fotograma clave": "Sinónimo de fotograma I: una imagen completa desde la que el vídeo se puede empezar a "
                       "decodificar. Se marcan con rayitas grises en la línea de tiempo.",
    "GOP": "Grupo de imágenes: la serie de fotogramas que va de un fotograma clave al siguiente. Un GOP largo "
           "comprime más, pero obliga a cortar más lejos del punto deseado si no se recodifica.",
    # ---------------------------------------------------------------- tiempo y cadencia
    "CFR": "Frecuencia constante: todos los fotogramas duran lo mismo (por ejemplo, 1/25 s). Es lo esperable en "
           "cámaras y DVR que funcionan bien.",
    "VFR": "Frecuencia variable: los fotogramas no duran todos lo mismo. Es normal en móviles y grabaciones de "
           "pantalla, pero obliga a medir los tiempos con los datos reales de cada fotograma, no con «1/fps».",
    "fps": "Fotogramas por segundo. La «declarada» es la que dice la cabecera del archivo; la «real» es la que "
           "resulta de medir el tiempo entre fotogramas.",
    "PTS": "Marca de tiempo de presentación: el instante exacto en que el archivo dice que debe mostrarse cada "
           "fotograma. Es la base de todas las mediciones de tiempo.",
    "Δ": "Duración de este fotograma: tiempo hasta que aparece el siguiente. En vídeo constante a 25 fps son 40 ms.",
    "Base de tiempo": "Unidad en la que el archivo cuenta el tiempo (por ejemplo 1/90000 s). Marca la precisión "
                      "máxima de las marcas de tiempo.",
    "Saltos": "Huecos de tiempo mayores de lo normal entre dos fotogramas: puede faltar imagen (cortes de "
              "grabación, pérdidas o fotogramas descartados).",
    "Repetido": "El fotograma no tiene cambios apreciables respecto al anterior. Suele indicar que la cámara o el "
                "DVR repitió una imagen para rellenar, no que la escena estuviera quieta.",
    "Idéntico": "Los píxeles decodificados del fotograma tienen la misma suma de control (Adler-32) que el anterior: casi con certeza es una copia exacta y no una imagen nueva. Una suma de control no es una prueba matemática de identidad, pero una coincidencia casual es extremadamente improbable.",
    "Fotogramas distintos por segundo": "Cuántas imágenes realmente nuevas hay por segundo, descontando las "
                                        "repetidas. Es la frecuencia útil para medir movimientos.",
    "Desfase": "Diferencia de tiempo entre el audio (o los subtítulos) y la imagen. Se puede corregir solo al "
               "reproducir o guardar una copia con el desfase aplicado.",
    # ---------------------------------------------------------------- archivo
    "Contenedor": "La «caja» del archivo (MP4, MOV, MKV, AVI…). Guarda dentro una o varias pistas codificadas. "
                  "Cambiar de contenedor no altera la imagen.",
    "Códec": "El sistema con el que se ha comprimido la imagen o el sonido (H.264, H.265, AAC…). Cambiar de "
             "códec obliga a recodificar.",
    "Codificación": "Los códecs de las pistas de vídeo y audio. Véase «Códec».",
    "Marca (major_brand)": "Código interno que indica el formato exacto dentro de la familia MP4/MOV (isom, mp42, "
                           "qt…). Ayuda a saber qué aparato o programa creó el archivo.",
    "Pista": "Cada flujo independiente dentro del archivo: vídeo, audio, subtítulos o datos.",
    "Tasa de bits": "Cantidad de datos por segundo (kb/s). A igualdad de códec, más tasa suele significar más "
                    "calidad.",
    "Resolución": "Tamaño de la imagen en píxeles (ancho × alto).",
    "Relación de aspecto": "Forma de la imagen y de sus píxeles. Si el píxel no es cuadrado (1:1), la imagen se "
                           "estira al mostrarla.",
    "Formato de píxel": "Cómo se guarda el color de cada píxel (yuv420p es el habitual: el color tiene menos "
                        "resolución que el brillo).",
    "Barrido": "Progresivo: cada fotograma es una imagen completa. Entrelazado: cada imagen se forma con dos "
               "campos de líneas pares e impares, típico de cámaras analógicas y DVR antiguos.",
    "Rotación": "Indicación de que la imagen debe girarse al mostrarla (habitual en móviles).",
    "SHA-256": "Huella digital del archivo. Si cambia un solo bit del archivo, la huella cambia por completo; "
               "sirve para demostrar que el original no se ha alterado.",
    "MD5": "Huella digital más antigua y corta que SHA-256. Se incluye por compatibilidad; para pruebas, use SHA-256.",
    "EXIF": "Metadatos que guardan la cámara o el móvil: fecha, modelo, ajustes, a veces GPS.",
    "Fecha de creación (metadatos)": "La fecha que el aparato escribió dentro del archivo. Puede no existir o "
                                     "estar en hora UTC.",
    "Fecha de creación (sistema de archivos)": "Cuándo se creó el archivo en este disco. Cambia al copiarlo, así "
                                               "que no indica cuándo se grabó.",
    "Fecha de modificación": "Última vez que se modificó el archivo en el disco. Copiar el archivo puede "
                             "conservarla o no según el sistema.",
    "Lector de FFmpeg": "El componente de FFmpeg que ha abierto el archivo. El mismo lector sirve para MOV, MP4, "
                        "M4A y 3GP, por eso puede decir «QuickTime / MOV» en un MP4.",
    # ---------------------------------------------------------------- operaciones
    "Sin pérdida": "La imagen y el sonido se copian tal cual, bit a bit, sin recomprimir.",
    "Recodificar": "Descomprimir y volver a comprimir. Permite cambiar códec, tamaño o aplicar filtros, pero el "
                   "resultado ya no es idéntico al original.",
    "Corte inteligente": "Corta en el fotograma exacto recodificando solo los pocos fotogramas que hay hasta el "
                         "siguiente fotograma clave; el resto se copia sin pérdida.",
    "Cambiar formato": "Cambia el contenedor copiando las pistas sin recodificar: la imagen no cambia.",
    "Derivado": "Archivo nuevo creado a partir del original. El original nunca se modifica.",
    "Registro de custodia": "Anota cada operación con fecha, usuario, equipo, huellas de entrada y salida y el "
                            "comando exacto, para poder reproducirla y justificarla.",
    "Estabilizar": "Compensa los movimientos de la cámara. Cambia la imagen: úselo para ver mejor, no como prueba.",
    "Reducir ruido": "Suaviza el grano de la imagen. Puede borrar detalles finos.",
    "Interpolar": "Inventa fotogramas intermedios a partir de los existentes. Nunca debe usarse como prueba.",
    "Datos incrustados": "Texto dibujado sobre la imagen (tiempo del original, número de fotograma…), útil para "
                         "presentar el vídeo y que se vea de dónde sale cada imagen.",
    "Normalizar": "Ajusta el volumen para oírlo mejor (norma EBU R128). No use la copia para medir niveles.",
    # ---------------------------------------------------------------- imagen
    "Brillo": "Aclara u oscurece toda la imagen por igual. Solo afecta a lo que se ve en pantalla.",
    "Contraste": "Separa más (o menos) las zonas claras de las oscuras.",
    "Gamma": "Aclara u oscurece los tonos medios sin quemar los blancos ni empastar los negros. Útil en "
             "grabaciones nocturnas.",
    "Saturación": "Intensidad de los colores. A cero, la imagen queda en blanco y negro.",
    "Nitidez": "Refuerza los bordes. En exceso crea halos y ruido.",
    "Niveles": "Negro: todo lo que esté por debajo pasa a negro puro. Blanco: todo lo que esté por encima pasa a "
               "blanco puro. El resto se estira para ganar contraste.",
    "Curva": "Cambia los tonos de forma selectiva, por ejemplo aclarar solo las sombras.",
    "Ecualizar histograma": "Reparte los tonos para sacar detalle de zonas muy oscuras.",
    "Desentrelazar": "Reconstruye imágenes completas a partir de vídeo entrelazado (líneas en forma de peine en "
                     "los objetos que se mueven).",
    "Lupa": "Muestra los píxeles reales del fotograma bajo el puntero, sin suavizar, con su posición y su color.",
}


def explain(key: str) -> str:
    return GLOSSARY.get(key, "")


def frame_type_tip(ftype: str, is_key: bool) -> str:
    base = {"I": GLOSSARY["Fotograma I"], "P": GLOSSARY["Fotograma P"], "B": GLOSSARY["Fotograma B"]}.get(ftype, "")
    tip = "Tipo de fotograma (I, P o B).\n\n" + (f"{ftype}: {base}" if base else "")
    if is_key:
        tip += "\n\nEs un fotograma clave: aquí puede empezar un corte sin recodificar."
    return tip.strip()


# Ayuda de los campos de la ficha técnica: nombre del campo -> clave del glosario
FIELD_HELP = {
    "Nombre del archivo": None, "Ruta": None, "Tamaño": None,
    "Codificación": "Codificación", "Contenedor": "Contenedor", "Formato": "Contenedor",
    "Fotogramas totales": None, "Fotogramas duplicados": "Repetido", "Frecuencia de fotogramas": "VFR",
    "Fecha de creación (metadatos)": "Fecha de creación (metadatos)",
    "Fecha de creación (sistema de archivos)": "Fecha de creación (sistema de archivos)",
    "Fecha de modificación": "Fecha de modificación", "Resolución": "Resolución", "SHA-256": "SHA-256",
    "MD5": "MD5", "Lector de FFmpeg": "Lector de FFmpeg", "Tasa de bits total": "Tasa de bits",
    "Tasa de bits": "Tasa de bits", "Códec": "Códec", "Perfil / nivel": "Códec", "Relación de aspecto":
    "Relación de aspecto", "Formato de píxel": "Formato de píxel", "Barrido": "Barrido", "Rotación": "Rotación",
    "Base de tiempo": "Base de tiempo", "Fotogramas B": "Fotograma B", "Inicio (start_time)": "PTS",
    "Frecuencia nominal (r_frame_rate)": "fps", "Frecuencia media (avg_frame_rate)": "fps",
    "Tipo de frecuencia": "VFR", "Frecuencia declarada (cabecera)": "fps", "Frecuencia real (por intervalos)": "fps",
    "Saltos de tiempo (> 1,5 × intervalo)": "Saltos", "Fotogramas idénticos al anterior (misma suma de control)": "Idéntico",
    "Fotogramas sin cambios apreciables (incluye idénticos)": "Repetido",
    "Fotogramas distintos por segundo": "Fotogramas distintos por segundo", "Fotogramas clave": "Fotograma clave",
    "Distancia media / máxima entre claves (GOP)": "GOP", "Tipos de fotograma": "Fotograma I",
    "Marca (major_brand)": "Marca (major_brand)",
}


def field_tip(field: str) -> str:
    key = FIELD_HELP.get(field)
    if key is None and field in GLOSSARY:
        key = field
    if field == "Frecuencia de fotogramas" or field == "Tipo de frecuencia":
        return GLOSSARY["CFR"] + "\n\n" + GLOSSARY["VFR"]
    if field == "Tipos de fotograma":
        return "\n\n".join(GLOSSARY[k] for k in ("Fotograma I", "Fotograma P", "Fotograma B"))
    return GLOSSARY.get(key, "") if key else ""
