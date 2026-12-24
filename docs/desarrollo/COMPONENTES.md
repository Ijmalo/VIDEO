# Componentes con versión fija

Desde la 0.16.3 todas las compilaciones llevan exactamente los mismos componentes, y solo cambian cuando se decide.

| Qué | Dónde se fija |
|---|---|
| FFmpeg, libmpv (el visor de vídeo) y ExifTool de Windows | `packaging/componentes.json`, con su huella SHA-256 |
| FFmpeg y libmpv del Mac (Apple Silicon) | `packaging/componentes.json`: un solo archivo con el conjunto ya preparado |
| ExifTool del Mac | `packaging/componentes.json`: el oficial, en Perl, de la misma versión que el de Windows |
| Bibliotecas de Python (Qt, Pillow, NumPy…) y PyInstaller | `packaging/versiones.txt` |

Antes se bajaba lo último de cada día. Dos compilaciones del mismo código podían llevar un FFmpeg distinto, y la 9.1
trajo un codificador de sonido que dejaba exportaciones sin terminar.

## La copia propia

Quien publica FFmpeg y libmpv para Windows borra las versiones a las pocas semanas, y Homebrew solo ofrece la última. Por
eso `scripts/componentes.py` guarda una copia en la publicación (*release*) **componentes** de este repositorio y mira
primero ahí. **No hay que borrarla**: sin ella no se podría repetir una compilación antigua. No es una versión de Visor
Pericial y no aparece como «última».

Si la huella no coincide, la compilación se detiene.

## Cambiar de versión

1. **Windows**: poner en `packaging/componentes.json` el nombre del archivo, la versión, la dirección y la huella nuevos.
   La huella de FFmpeg está en `checksums.sha256`, junto a la descarga; la de ExifTool, en exiftool.org/checksums.txt; la
   de libmpv se calcula con `sha256sum`.
2. **Mac**: subir el número del nombre (`componentes-mac-arm64-2.tar.gz`) y dejar la huella vacía. La compilación siguiente
   lo prepara con lo último de Homebrew, lo guarda y escribe la huella en su registro. Se copia en el JSON y ya queda fijo.
3. **Python**: cambiar los números de `packaging/versiones.txt`.
4. Pasar **todas** las pruebas (en Windows se hacen con esos mismos componentes) y probar la compilación en un equipo real
   antes de entregarla.

Conviene hacerlo cada pocos meses, y siempre que se publique un fallo de seguridad de FFmpeg o libmpv que afecte a la
apertura de archivos.
