"""Auditoría de la interfaz: crea vídeos y fotos de muestra, ejecuta cada función de la aplicación
respondiendo automáticamente a los diálogos y comprueba los resultados.

    python scripts/audit_gui.py            (abre una ventana unos minutos; no toque nada mientras tanto)

Al final imprime los archivos creados y la lista de problemas encontrados (0 = todo correcto)."""
import os
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
WORK = Path(tempfile.mkdtemp(prefix="visor_auditoria_"))
OUT = WORK / "salidas"; OUT.mkdir()
A = WORK / "videos"; A.mkdir()
FOT = WORK / "fotos"; FOT.mkdir()
os.environ["HOME"] = str(WORK)  # el caso de prueba se crea aquí, nunca en la carpeta real del usuario
os.environ["USERPROFILE"] = str(WORK)


def make_samples():
    from visorpericial import tools
    ff = tools.ffmpeg()
    run = lambda *a: subprocess.run([ff, "-v", "error", "-y", *a], check=True)  # noqa: E731
    run("-f", "lavfi", "-i", "testsrc2=d=12:s=640x360:r=30", "-f", "lavfi", "-i", "sine=f=440:d=12",
        "-c:v", "libx264", "-g", "60", "-pix_fmt", "yuv420p", "-c:a", "aac",
        "-metadata", "location=+40.4168-003.7038+657.000/", "-movflags", "+use_metadata_tags", str(A / "v1.mp4"))
    (A / "s.srt").write_text("1\n00:00:01,000 --> 00:00:03,000\nHola\n\n2\n00:00:05,000 --> 00:00:07,000\nAdios\n")
    run("-i", str(A / "v1.mp4"), "-i", str(A / "s.srt"), "-map", "0", "-map", "1", "-c", "copy", str(A / "v2.mkv"))
    run("-f", "lavfi", "-i", "testsrc=d=6:s=320x240:r=25", "-f", "lavfi", "-i", "sine=f=880:d=6",
        "-c:v", "libx264", "-c:a", "aac", str(A / "v3.mp4"))
    run("-f", "lavfi", "-i", "sine=f=300:d=5", str(A / "a.wav"))
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (3000, 2000))
    d = ImageDraw.Draw(im)
    for i in range(0, 3000, 100):
        d.rectangle([i, 0, i + 50, 2000], fill=(i % 255, 120, 200 - i % 200))
    im.save(FOT / "IMG_0001.jpg", quality=90)
    im.rotate(90, expand=True).save(FOT / "IMG_0002.png")
    im.resize((800, 533)).save(FOT / "IMG_0003.tga")
    im.resize((600, 400)).save(FOT / "IMG_0005.qoi")
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
        im.resize((400, 300)).save(FOT / "IMG_0006.heic")
    except Exception:
        pass
    et = tools.find_exiftool()
    if et:
        subprocess.run(et + ["-q", "-overwrite_original", "-Make=Apple", "-Model=iPhone 15 Pro",
                             "-LensModel=iPhone 15 Pro back triple camera 6.765mm f/1.78", "-ExposureTime=0.008",
                             "-FNumber=1.78", "-ISO=64", "-FocalLength=6.765", "-DateTimeOriginal=2024:05:03 17:21:09",
                             "-OffsetTimeOriginal=+02:00", "-GPSLatitude=40.416775", "-GPSLatitudeRef=N",
                             "-GPSLongitude=3.703790", "-GPSLongitudeRef=W", "-GPSAltitude=657", "-GPSAltitudeRef=0",
                             "-GPSImgDirection=123.4", "-GPSImgDirectionRef=T", str(FOT / "IMG_0001.jpg")], check=True)


make_samples()
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox, QDialog
from PySide6.QtGui import QDesktopServices
import visorpericial.app as appmod
from visorpericial import mainwindow
from visorpericial.ui import feedback

PROBLEMS, LOG = [], []
CUR = ["inicio"]
def problem(msg):
    PROBLEMS.append(f"[{CUR[0]}] {msg}"); print("  !!", msg, flush=True)
OPEN_ANS = {}
SAVE_CANCEL = [0]  # nº de próximos «Guardar como» que la auditoría cancela
def save_name(parent, title, start="", filt=""):
    if SAVE_CANCEL[0]:
        SAVE_CANCEL[0] -= 1; LOG.append(("guardar-cancelado", title, start)); return ("", filt)
    p = OUT / Path(start).name if start else OUT / "salida"
    LOG.append(("guardar", title, str(p))); return (str(p), filt)
QFileDialog.getSaveFileName = staticmethod(save_name)
def get_dir(parent, title="", start=""):
    d = OUT / f"dir_{len(LOG)}"; d.mkdir(); LOG.append(("carpeta", title, str(d))); return str(d)
QFileDialog.getExistingDirectory = staticmethod(get_dir)
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (OPEN_ANS.get("one", ""), ""))
QFileDialog.getOpenFileNames = staticmethod(lambda *a, **k: (OPEN_ANS.get("many", []), ""))
ITEM = {}
def get_item(parent, title, label, items, current=0, editable=False, *a, **k):
    v = ITEM.pop(title, None); v = v if v is not None else items[current]; return (v, True)
QInputDialog.getItem = staticmethod(get_item)
QInputDialog.getInt = staticmethod(lambda p, t, l, value=0, *a, **k: (value, True))
QInputDialog.getDouble = staticmethod(lambda p, t, l, value=0.0, *a, **k: (ITEM.pop(t, value), True))
QInputDialog.getText = staticmethod(lambda *a, **k: ("texto de prueba", True))
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
QMessageBox.information = staticmethod(lambda p, t, m, *a, **k: LOG.append(("info", t, m)) or QMessageBox.Ok)
QMessageBox.warning = staticmethod(lambda p, t, m, *a, **k: problem(f"AVISO {t}: {m}") or QMessageBox.Ok)
QMessageBox.critical = staticmethod(lambda p, t, m, *a, **k: problem(f"ERROR {t}: {m[-400:]}") or QMessageBox.Ok)
URLS = []
QDesktopServices.openUrl = staticmethod(lambda u: URLS.append(u.toString()) or True)
orig_toast = feedback.toast
def toast(parent, title, msg="", level="ok", **k):
    LOG.append(("toast", title, msg)); print(f"  · {title} — {str(msg)[:120]}", flush=True)
    expected = ("cadencia", "fotograma(s) adicional", "Solo para escuchar", "copia exacta del original",
                "no había ningún trozo que copiar", "El audio nuevo termina antes",
                "el sonido está tratado", "Frecuencia tomada del vídeo de referencia", "según el sistema Genetec")
    if level in ("warn", "alert") and not any(e in f"{title} {msg}" for e in expected):
        problem(f"toast {level}: {title} {msg}")
feedback.toast = toast
for _name, _mod in list(sys.modules.items()):  # cada parte de la ventana tiene su propio nombre «toast» (0.16.4)
    if _name.startswith("visorpericial.window.") and getattr(_mod, "toast", None) is orig_toast:
        _mod.toast = toast
import visorpericial.f6_mixin as _f6m, visorpericial.f7_mixin as _f7m
import visorpericial.f16_mixin as _f16m
_f6m.toast = toast; _f7m.toast = toast; _f16m.toast = toast
MSG_CHOICE = []  # texto del botón que «pulsa» la auditoría en el próximo aviso con botones propios


def dexec(self):
    name = type(self).__name__
    if name == "QMessageBox":
        want = MSG_CHOICE.pop(0) if MSG_CHOICE else None
        btns = [b for b in self.buttons() if self.buttonRole(b) != QMessageBox.RejectRole]
        b = next((b for b in btns if want and want in b.text()), btns[0] if btns else None)
        LOG.append(("aviso", self.windowTitle(), self.text()))
        if b is not None:
            b.click()
        return 1
    if name == "AnnotateDialog":
        try:
            self.tool = "arrow" if hasattr(self, "tool") else None
        except Exception: pass
        return 1
    if hasattr(self, "go") and name not in ("InfoDialog",):
        hook = PRE.pop(name, None)
        if hook: hook(self)
        self.go(); return 1
    return 1
PRE = {}
QDialog.exec = dexec
sys.excepthook = lambda t, v, tb: problem("EXCEPCIÓN " + "".join(traceback.format_exception(t, v, tb))[-800:])

CUST = {}

MK = {}
def marks_steps(S, W, label, prepare, expect_size):
    """F3: «Añadir marcas» con ajustes, giro y zoom; flecha curva, cubierta y texto; exportar PNG."""
    from PySide6.QtTest import QTest
    from PySide6.QtCore import Qt
    from visorpericial.hashing import sha256
    def go():
        prepare()
        MK.clear()
        MK["n"] = len(W.case.entries()); MK["path"] = W.state.path; MK["sha"] = sha256(W.state.path)
        MK["asks"] = sum(1 for k, *_ in LOG if k in ("guardar", "carpeta"))
        W.annotate()
    S(f"marcas ({label}): abrir el editor sin preguntar destino", go, timeout=60)
    def draw():
        ed = W.marks_editor
        if ed is None: problem("no se abrió el editor de marcas"); return
        if sum(1 for k, *_ in LOG if k in ("guardar", "carpeta")) != MK["asks"]:
            problem("al entrar en el editor se preguntó dónde guardar")
        if ed.cap.corrected == ed.cap.raw: problem("el editor no recibió la imagen corregida")
        if ed.rot != 90: problem(f"el editor no conserva el giro del visor ({ed.rot})")
        c, mp = ed.canvas, ed.view_map
        c.fit()
        wpt = lambda u, v: c.to_widget(*mp.to_out(u, v)).toPoint()
        def drag(tool, a, b, mid=None):
            ed.set_tool(tool)
            QTest.mousePress(c, Qt.LeftButton, Qt.NoModifier, wpt(*a))
            for q in ([mid] if mid else []) + [b]:
                QTest.mouseMove(c, wpt(*q))
            QTest.mouseRelease(c, Qt.LeftButton, Qt.NoModifier, wpt(*b))
        drag("curve_arrow", (0.2, 0.8), (0.7, 0.3), (0.5, 0.5))
        drag("mask", (0.1, 0.1), (0.3, 0.2))
        ed.set_tool("text")
        QTest.mouseClick(c, Qt.LeftButton, Qt.NoModifier, wpt(0.5, 0.85))
        ed.props.text.setPlainText("Vehículo A · ñ")
        kinds = [m.kind for m in ed.doc.marks]
        if kinds != ["curve_arrow", "mask", "text"]: problem(f"marcas creadas: {kinds}"); return
        if ed.doc.marks[0].ctrl is None: problem("la flecha curva no tiene punto de control")
        if ed.doc.marks[2].text != "Vehículo A · ñ": problem("el texto no se editó")
        n = ed.undo.count()
        ed.undo.undo()
        if ed.doc.marks[-1].text == "Vehículo A · ñ": problem("deshacer no deshizo el texto")
        ed.undo.redo()
        if ed.undo.count() != n or ed.doc.marks[-1].text != "Vehículo A · ñ": problem("rehacer falló")
        SAVE_CANCEL[0] = 1
        ed.export_copy()  # cancelar el «Guardar como»: el editor sigue abierto con todo
    S(f"marcas ({label}): dibujar y cancelar el guardado", draw, timeout=30)
    def again():
        ed = W.marks_editor
        if ed is None or not ed.isVisible(): problem("al cancelar el guardado se cerró el editor"); return
        if len(ed.doc.marks) != 3: problem("al cancelar el guardado se perdieron marcas")
        if len(W.case.entries()) != MK["n"]: problem("se registró una exportación cancelada")
        ed.export_copy()
    S(f"marcas ({label}): exportar copia PNG", again, timeout=60)
    def check():
        from PIL import Image
        ed = W.marks_editor
        out = ed._last_export if ed else None
        if not out or not Path(out).is_file(): problem("no se exportó la copia con marcas"); return
        # con una cubierta, el perfil propuesto es «Compartir protegido»: solo la imagen, comprobada
        if not Path(out).name.endswith("_protegida.png"): problem(f"nombre inesperado: {Path(out).name}")
        if Path(out + ".txt").exists(): problem("la copia protegida lleva ficha .txt con rutas")
        im = Image.open(out)
        if im.size != expect_size: problem(f"tamaño de la copia {im.size}, se esperaba {expect_size}")
        mp = ed.export_map("completa")
        box = __import__("visorpericial.annotations.render", fromlist=["x"]).privacy_box(ed.doc.marks[1], mp, *im.size)
        ext = im.convert("RGB").crop(box).getextrema()
        if any(hi > 2 for _lo, hi in ext): problem("la cubierta no tapa toda su zona")
        new = W.case.entries()[MK["n"]:]
        e = next((x for x in new if x.get("accion") == "Imagen con marcas"), None)
        if e is None: problem("la copia con marcas no quedó en el registro"); return
        d = e.get("detalles") or {}
        if not d.get("filtros_visor"): problem("el registro no recoge las correcciones del visor")
        if d.get("marcas") != {"curve_arrow": 1, "mask": 1, "text": 1}: problem(f"marcas registradas: {d.get('marcas')}")
        if "Vehículo" in str(e): problem("el registro copia el texto de las marcas")
        if not any("cubierta" in c for c in d.get("comprobaciones", [])): problem("no se comprobó la cubierta")
        if sha256(MK["path"]) != MK["sha"]: problem("el original cambió")
        sib = [p for p in Path(out).parent.iterdir() if p.name.endswith("_original.png")]
        if sib: problem(f"quedaron fotogramas limpios no pedidos: {sib}")
        ed.close()
        if W.marks_editor is not None: problem("el editor no se cerró tras exportar")
        if W.state.path != MK["path"]: problem("al volver del editor cambió el archivo")
        W.reset_adjust(); W.rot.setCurrentIndex(W.rot.findData(0)); W.view.reset_view()
    S(f"marcas ({label}): comprobar copia, registro y vuelta al visor", check, timeout=30)



def run(W):
    steps = []
    def S(name, fn, wait=True, timeout=120):
        steps.append((name, fn, wait, timeout))
    # ---------------- F1: modalidad Visualización (por defecto): recorrer sin analizar
    F1 = {}
    def vista_walk():
        if W.modality != "vista": problem(f"la modalidad inicial no es Visualización ({W.modality})")
        F1["log0"] = len(W.case.entries())
        names = [str(A / "v1.mp4"), str(A / "v3.mp4"), str(FOT / "IMG_0001.jpg"), str(A / "v2.mkv")]
        for k, f in enumerate(names * 3):
            W.open_file(f, new_tab=False)
            QApplication.instance().processEvents()
        F1["last"] = names[-1]
    S("visualización: pasar 12 archivos seguidos", vista_walk, wait=False)
    def vista_check():
        last = str(Path(F1["last"]).resolve())
        heavy = [(n, Path(tag[1]).name) for n, how, tag in W.sched.history
                 if n in ("huella", "análisis", "índice", "miniaturas", "metadatos")
                 and isinstance(tag, tuple) and tag[1] != last]
        if heavy: problem(f"al pasar deprisa se lanzaron trabajos de archivos ya descartados: {heavy}")
        if any(n == "análisis" for n, how, tag in W.sched.history): problem("se analizó sin pedirlo")
        if Path(W.state.path).name != "v2.mkv": problem("no quedó abierto el último archivo")
        if W.doc_tabs.count() != 1: problem(f"pestañas: {W.doc_tabs.count()} (se esperaba 1)")
        if W.state.analysis is not None: problem("se analizó sin pedirlo")
        if "Vista previa" not in W.idx_chip.text() and "provisional" not in W.idx_chip.text():
            problem(f"indicador de estado inesperado: {W.idx_chip.text()}")
    S("visualización: nada pesado al navegar", vista_check, wait=False)
    S("visualización: quedarse en el archivo", lambda: None, timeout=30)
    def vista_dwell():
        st = W.state
        if st.hashes: problem("en Ver se leyó el archivo entero sin pedirlo (la huella se calcula al exportar)")
        if not len(st.index): problem("tras quedarse en el archivo no hay índice de fotogramas")
        if st.analysis is not None: problem("se analizó sin pedirlo (Visualización)")
        if "provisional" not in W.idx_chip.text(): problem(f"indicador: {W.idx_chip.text()} (se esperaba provisional)")
        F1["t"] = W._target_time()
        W.view.set_zoom(2.0) if hasattr(W.view, "set_zoom") else None
        W.analyze_act.trigger()  # «Analizar archivo» (Ctrl+Mayús+A)
    S("analizar archivo bajo demanda", vista_dwell, timeout=60)
    def vista_analyzed():
        st = W.state
        if W.modality != "analisis": problem("«Analizar archivo» no pasó a Análisis")
        if st.analysis is None: problem("«Analizar archivo» no analizó")
        if "Verificado" not in W.idx_chip.text() and "PTS" not in W.idx_chip.text():
            problem(f"indicador tras analizar: {W.idx_chip.text()}")
        if Path(st.path).name != "v2.mkv": problem("al analizar cambió el archivo")
        W.set_modality("vista")
        if Path(W.state.path).name != "v2.mkv" or W.state.analysis is None:
            problem("«Volver al visor» perdió el archivo o el análisis")
        W.set_modality("analisis")  # el resto de la auditoría trabaja en Análisis
        W.close_doc()
    S("volver al visor conserva todo", vista_analyzed, wait=False)
    # ---------------- F2: explorador mixto, pestaña de exploración y lista
    import shutil as _sh
    MIX = WORK / "mezcla"; MIX.mkdir(exist_ok=True)
    def f2_open():
        for src, dst in ((A / "v1.mp4", "CAM10.mp4"), (A / "v3.mp4", "CAM2.mp4"), (FOT / "IMG_0001.jpg", "CAM3 foto.jpg"),
                         (FOT / "IMG_0002.png", "CAM4.png"), (A / "v3.mp4", "CAM5 borrar.mp4")):
            _sh.copy(src, MIX / dst)
        (MIX / ".oculto.mp4").write_bytes(b"x")
        W.set_modality("vista")
        W.files.open_folder(str(MIX))
    S("explorador: abrir carpeta mezclada", f2_open)
    def f2_list():
        names = [e.name for e in W.files.visible()]
        if names != ["CAM2.mp4", "CAM3 foto.jpg", "CAM4.png", "CAM5 borrar.mp4", "CAM10.mp4"]:
            problem(f"orden o contenido de la lista inesperado: {names}")
        W.open_entry(W.files.visible()[0])
    S("explorador: abrir el primero (clic)", f2_list)
    def f2_walk():
        if W.doc_tabs.count() != 1 or not W.docs[0].get("explore"): problem("no se abrió en la pestaña de exploración")
        seen = [Path(W.state.path).name]
        from PySide6.QtGui import QKeyEvent
        from PySide6.QtCore import QEvent, Qt
        for _ in range(2):
            W.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_PageDown, Qt.NoModifier))
            QApplication.instance().processEvents()
            seen.append(Path(W.state.path).name)
        if seen != ["CAM2.mp4", "CAM3 foto.jpg", "CAM4.png"]: problem(f"Av Pág no recorrió la lista: {seen}")
        if W.doc_tabs.count() != 1: problem(f"al pasar de archivo se crearon pestañas: {W.doc_tabs.count()}")
        if "3 de 5" not in W.files.pos_lbl.text(): problem(f"posición en la lista: {W.files.pos_lbl.text()}")
        W.photo_step(1)  # → sobre foto: entrada siguiente de la lista (un vídeo)
        if Path(W.state.path).name != "CAM5 borrar.mp4": problem("→ en una foto no pasó al vídeo siguiente de la lista")
    S("explorador: Av Pág y → recorren fotos y vídeos", f2_walk)
    def f2_pin():
        W.open_entry(W.files.model.by_path(W.state.path), pin=True)
        if W.docs[W._cur_doc].get("explore"): problem("«Fijar» no fijó la pestaña")
        W.file_step(1)
        if W.doc_tabs.count() != 2: problem(f"tras fijar, el siguiente no abrió otra pestaña ({W.doc_tabs.count()})")
        if Path(W.docs[0]["path"]).name != "CAM5 borrar.mp4": problem("la pestaña fijada se sustituyó")
        W.file_step(-1)  # vuelve al fijado: se selecciona su pestaña, sin duplicarla
        if W.doc_tabs.count() != 2 or W._cur_doc != 0: problem("volver al archivo fijado duplicó la pestaña")
    S("explorador: fijar pestaña", f2_pin)
    def f2_filter():
        W.files.filter.setCurrentIndex(W.files.filter.findData("fotos"))
        if "Fuera del filtro" not in W.files.pos_lbl.text(): problem(f"sin aviso «Fuera del filtro»: {W.files.pos_lbl.text()}")
        W.file_step(1)
        if not W.state.is_image: problem("con el filtro Fotos, «siguiente» abrió un vídeo")
        W.files.filter.setCurrentIndex(0)
        lst = OUT / "lista_prueba.json"
        W.files.model.save(str(lst), W.files.current_id, W.files.filters())
        (MIX / "CAM5 borrar.mp4").unlink()
        W.files.model.clear()
        if not W.files.load_list(str(lst)): problem("no se pudo abrir la lista guardada")
        if len(W.files.model.entries) != 5: problem(f"la lista guardada tiene {len(W.files.model.entries)} entradas")
        miss = [e for e in W.files.model.entries if e.missing]
        if len(miss) != 1: problem("el archivo retirado no se marcó como no disponible")
        W.open_entry(W.files.model.by_path(str(MIX / "CAM4.png")))
        W.file_step(1)  # salta el que falta sin bucles
        if Path(W.state.path).name != "CAM10.mp4": problem(f"no saltó el archivo ausente ({Path(W.state.path).name})")
    S("explorador: filtro, lista guardada y archivo ausente", f2_filter)
    def f2_end():
        while W.doc_tabs.count():
            W.close_doc(0)
        W.files.model.clear()
        W.set_modality("analisis")
    S("explorador: cerrar", f2_end, wait=False)
    # ---------------- vídeo
    S("abrir vídeo MP4 con GPS", lambda: W.open_file(str(A / "v1.mp4")))
    S("esperar análisis", lambda: None, timeout=60)
    def check_open():
        st = W.state
        if not st.hashes: problem("sin huella")
        if not st.analysis: problem("sin análisis de fotogramas")
        if st.is_image: problem("vídeo tomado como foto")
        if not st.gps: problem("no detecta GPS del vídeo")
        if not W.timeline.isVisible() or W.photo_bar.isVisible(): problem("modo vídeo mal")
    S("comprobar apertura", check_open, wait=False)
    def scrub():
        s = W.strips.get(W.state.path)
        if not s or not s.done or not s.times: problem("sin miniaturas para arrastrar"); return
        W._scrub(1.0)
        if W.view.scrub_image() is None: problem("arrastre sin miniatura instantánea")
        W.seek_now(1.0)
    S("arrastrar con miniaturas y soltar", scrub, timeout=20)
    def scrub2():
        if W.view.scrub_image() is not None: problem("la miniatura no se quita al llegar el fotograma exacto")
        if abs((W._time() or 0) - 1.0) > 0.05: problem(f"no quedó en el fotograma exacto ({W._time()})")
    S("comprobar fotograma exacto tras soltar", scrub2, wait=False)
    def adj():
        W.lv_black.setValue(10); W.gray.setChecked(True); W.curve.setCurrentIndex(1)
        W.sliders["saturation"].setValue(-50); W.histeq.setChecked(True)
    S("ajustes de imagen", adj, timeout=10)
    def adj2():
        if not W.view.software_gl and not getattr(W.view, "shader_src", None): problem("ajustes sin sombreador en la gráfica")
        if W.view.software_gl and not W.p.vf: problem("ajustes sin filtro (modo sin gráfica)")
        h = W.hw_status()
        for k in ("hwdec_on", "gl", "shaders"):
            if k not in h: problem(f"estado de aceleración sin {k}")
        W.show_hw()
        W.reset_adjust()
    S("comprobar ajustes y aceleración", adj2, timeout=30)
    def adj3():
        if getattr(W.view, "shader_src", None) or (W.view.software_gl and W.p.vf): problem("los ajustes no se quitan al restablecer")
    S("restablecer ajustes", adj3, wait=False)
    def tabbar():
        if not W.tab_row.isVisible() or not W.new_tab_btn.isVisible(): problem("barra de pestañas o + no visibles")
    S("barra de pestañas visible con +", tabbar, wait=False)
    def info():
        from visorpericial.dialogs.info_dialog import InfoDialog
        d = InfoDialog(W.state, W.case, W)
        rows = d.summary_rows()
        names = [r[1] for r in rows[:9]]
        exp = ["Nombre del archivo", "Ruta", "Tamaño", "Codificación", "Contenedor", "Fotogramas totales",
               "Fotogramas duplicados", "Frecuencia de fotogramas", "Fecha de creación (metadatos)"]
        if names != exp: problem(f"orden ficha vídeo: {names}")
        if not any(r[0] == "Ubicación (GPS)" and "40.4167" in str(r[2]) for r in rows): problem("GPS no en ficha vídeo")
        cont = [r[2] for r in rows if r[1] == "Contenedor"][0]
        if "MP4" not in cont: problem(f"contenedor mal: {cont}")
        d.export_pdf(); d.export_csv(); d.export_frames_csv()
        if len(d.plot.deltas) != len(W.state.analysis.times): problem("gráfico de intervalos sin datos")
        d._goto_frame(42)
        CUST["goto"] = d
    S("ficha técnica vídeo + PDF/CSV", info)
    def info2():
        d = CUST.pop("goto", None)
        if W.current_frame() != 42: problem(f"doble clic en la tabla no lleva al fotograma 42 ({W.current_frame()})")
        if d: d.close()
    S("ficha: saltar al fotograma desde la tabla", info2, timeout=10)
    def seek_checks():
        W.goto_frame(100)
    S("ir a fotograma 100", seek_checks, timeout=10)
    def chk100():
        if W.current_frame() != 100: problem(f"fotograma {W.current_frame()} != 100")
        W.step(1)
    S("paso +1", chk100, timeout=10)
    def chk101():
        if W.current_frame() != 101: problem(f"tras +1: {W.current_frame()}")
        W.step(-1)
    S("paso -1", chk101, timeout=10)
    def chk100b():
        if W.current_frame() != 100: problem(f"tras -1: {W.current_frame()}")
        W.goto_frame(75); W.mark_in(); W.goto_frame(149); W.mark_out()
    S("marcar tramo 75-149", chk100b, timeout=10)
    S("exportar fotograma", W.export_frame)
    def enh():
        W.sliders["brightness"].setValue(40); W.lv_black.setValue(10)
        W.export_frame()
    S("exportar fotograma con copia mejorada", enh)
    def enh2():
        m = list(OUT.rglob("*_mejorado.*"))
        imgs = [f for f in m if not f.name.endswith(".txt")]
        if not imgs: problem("no se creó la copia mejorada del fotograma"); W.reset_adjust(); return
        side = [f for f in m if f.name.endswith(".txt")]
        if not side or "COPIA DERIVADA" not in side[0].read_text(encoding="utf-8") or "brillo +40" not in side[0].read_text(encoding="utf-8"):
            problem("la ficha de la copia mejorada no indica los ajustes")
        e = W.case.entries()[-1]
        if not (e.get("detalles") or {}).get("copia_mejorada"): problem("el registro no anota la copia mejorada")
        from PIL import Image, ImageStat
        orig = imgs[0].with_name(imgs[0].name.replace("_mejorado", ""))
        if orig.exists():
            a = ImageStat.Stat(Image.open(orig).convert("L")).mean[0]; b = ImageStat.Stat(Image.open(imgs[0]).convert("L")).mean[0]
            if b <= a: problem(f"la copia mejorada no es más clara ({a:.1f} → {b:.1f})")
        W.reset_adjust()
    S("comprobar copia mejorada", enh2, wait=False)
    S("exportar tramo como imágenes", W.export_sequence)
    def seq_chk():
        ds = [d for d in OUT.rglob("v1_f000075-f000149") if d.is_dir()]
        if not ds: problem("no se creó la carpeta del tramo"); return
        imgs = sorted(p for p in ds[-1].iterdir() if p.suffix == ".png")
        if len(imgs) != 75: problem(f"tramo 75-149 con {len(imgs)} imágenes (esperadas 75)")
        if imgs and not imgs[0].name.startswith("v1_f000075_t00-00-"): problem(f"sin marca de tiempo en el nombre: {imgs[0].name}")
        if not list(ds[-1].glob("*_indice_fotogramas.csv")): problem("falta el índice CSV de fotogramas")
        PRE["FramesExportDialog"] = lambda d: (d.r_all.setChecked(True), d.output.setCurrentIndex(2))
        W.export_sequence()
    S("exportar TODOS los fotogramas con marca impresa", seq_chk, timeout=120)
    def all_chk():
        from PIL import Image
        ds = [d for d in OUT.rglob("v1_todos_*") if d.is_dir()]
        if not ds: problem("no se creó la carpeta de todos los fotogramas"); return
        n = len(W.state.index)
        imgs = [p for p in ds[-1].iterdir() if p.suffix == ".png"]
        marks = list((ds[-1] / "con_datos").glob("*.png"))
        if len(imgs) != n: problem(f"vídeo entero: {len(imgs)} imágenes de {n}")
        if len(marks) != n: problem(f"copias con datos: {len(marks)} de {n}")
        if marks and Image.open(marks[0]).size[1] <= Image.open(imgs[0]).size[1]:
            problem("la copia con datos no lleva la banda debajo")
    S("comprobar todos los fotogramas", all_chk, wait=False)
    S("GIF del tramo", W.export_gif)
    def _prep_v():
        W.sliders["brightness"].setValue(15)
        W.rot.setCurrentIndex(W.rot.findData(90))
        W.view.set_zoom(1.0)
    marks_steps(S, W, "fotograma", _prep_v, (360, 640))
    # ---------------- F5: marcadores temporales, cronología, hoja de contactos, repetición
    S("F5: ir al fotograma 30", lambda: W.goto_frame(30), timeout=20)
    S("F5: añadir marcador (N)", lambda: W.add_marker(), wait=False)
    S("F5: ir al fotograma 90", lambda: W.goto_frame(90), timeout=20)
    def f5_add2():
        W.add_marker()
        ms = W.marker_store.for_path(W.state.path)
        if [m.ordinal for m in ms] != [30, 90]: problem(f"marcadores: {[m.ordinal for m in ms]}")
        if len(W.timeline.user_markers) != 2: problem("los marcadores no se ven en la línea de tiempo")
        if W.markers_panel.table.rowCount() < 2: problem("el panel no muestra los marcadores")
        if any(m.provisional for m in ms) and W.state.analysis is not None and W.state.sha256:
            problem("marcadores provisionales con índice exacto y huella")
        W.goto_frame(0)
    S("F5: segundo marcador y volver al principio", f5_add2, timeout=20)
    S("F5: marcador siguiente (.)", lambda: W.marker_step(1), timeout=20)
    def f5_nav():
        if W.current_frame() != 30: problem(f"«marcador siguiente» llevó al fotograma {W.current_frame()}")
        from visorpericial.dialogs.f5_dialogs import ChronologyDialog
        d = ChronologyDialog(W, W.marker_store, W.state.path)
        d.table.selectRow(1); d._set_zero()
        rows = d.rows()
        if abs(rows[0]["rel"] + 2.0) > 0.01: problem(f"cronología: relativo {rows[0]['rel']}")
        if rows[1]["fotogramas_desde_anterior"] not in (60, None): problem("cronología: fotogramas entre eventos")
        d.export("csv"); d.export("html"); d.close()
        if not list(OUT.glob("*_cronologia.csv")) or not list(OUT.glob("*_cronologia.html")):
            problem("no se exportó la cronología")
        if W.case.entries()[-1].get("accion") != "Cronología": problem("la cronología no quedó en el registro")
    S("F5: cronología con instante cero", f5_nav, wait=False)
    def f5_sheet():
        PRE["ContactSheetDialog"] = lambda d: d.interval.setCurrentIndex(d.interval.findData(5))
        W.contact_sheet()
    S("F5: hoja de contactos del vídeo", f5_sheet, timeout=60)
    def f5_sheet_chk():
        hs = list(OUT.glob("*_hoja_contactos.png"))
        if not hs: problem("no se creó la hoja de contactos"); return
        from PIL import Image
        if Image.open(hs[0]).width < 600: problem("hoja de contactos demasiado pequeña")
        W.settings.setValue("nav/replay", 1)
        W.goto_frame(60)
    S("F5: comprobar hoja e ir a 2 s", f5_sheet_chk, timeout=20)
    def f5_replay():
        W.instant_replay()
        t0 = time.time()
        while getattr(W, "_replay_until", None) is not None and time.time() - t0 < 8:
            QApplication.instance().processEvents(); time.sleep(0.02)
        if getattr(W, "_replay_until", None) is not None: problem("la repetición no terminó")
    S("F5: repetir el último segundo (R)", f5_replay, timeout=20)
    def f5_replay_chk():
        if not W.p.pause: problem("tras la repetición no quedó en pausa")
        if abs(W.current_frame() - 60) > 1: problem(f"tras la repetición quedó en {W.current_frame()} (no en 60)")
    S("F5: comprobar vuelta al punto", f5_replay_chk, wait=False)
    # ---------------- F6: mediciones guardadas, sensibilidad, ajustes, comparar, histograma, expedientes
    S("F6: ir al fotograma 10", lambda: W.goto_frame(10), timeout=20)
    S("F6: marcar A", lambda: W.mark_measure("a"), wait=False)
    S("F6: ir al fotograma 22", lambda: W.goto_frame(22), timeout=20)
    def f6_meas():
        W.mark_measure("b"); W.dist.setValue(10.0)
        v = W._measure_values()
        if not v or v["frames"] != 12: problem(f"medición: {v}"); return
        W.meas_name.setText("Prueba F6"); W.meas_src.setText("cinta métrica")
        W.save_measure()
        if W.meas_list.count() != 1: problem(f"mediciones guardadas en la lista: {W.meas_list.count()}")
        if not (Path(W.case.root) / "mediciones.json").is_file(): problem("no se guardó mediciones.json")
        W.nudge_measure("b", 1)
        if W._measure_values()["frames"] != 13: problem("B+1 no movió B un fotograma")
        W.measure_sensitivity()
        s = getattr(W, "_last_sensitivity", None)
        if not s or not s["filas"]: problem("sensibilidad vacía")
        W._load_measure(W.meas_list.item(0))
        if (W.meas["a"], W.meas["b"]) != (10, 22): problem(f"cargar medición: {W.meas}")
    S("F6: medir, guardar, B+1, sensibilidad y cargar", f6_meas, timeout=20)
    def f6_adj():
        W.apply_adjust_preset("matricula")
        if W.sliders["contrast"].value() != 30 or not W.gray.isChecked(): problem("preajuste matrícula no aplicado")
        W.adjust_undo()
        if W.sliders["contrast"].value() != 0: problem("deshacer ajuste no volvió atrás")
        W.adjust_redo()
        if W.sliders["contrast"].value() != 30: problem("rehacer ajuste no funcionó")
        W.copy_adjust()
        if not W._adj_clip or "contrast" not in W._adj_clip or "curve" in W._adj_clip:
            problem(f"copia selectiva: {W._adj_clip}")
        W.reset_adjust()
        QApplication.instance().processEvents()
        W.paste_adjust()
        if W.sliders["contrast"].value() != 30: problem("pegar ajustes no aplicó el contraste")
    S("F6: preajuste, deshacer/rehacer, copiar y pegar ajustes", f6_adj, wait=False)
    S("F6: comparar original y ajustada", lambda: W.compare_original(), timeout=60)
    def f6_cmp():
        d = getattr(W, "_compare_dlg", None)
        if d is None: problem("no se abrió el comparador"); return
        for m, _t in type(d.view).MODES:
            d.view.set_mode(m); d.view.repaint()
        d.grab().save(str(OUT / "f6_comparador.png"))
        d.close()
        W.hist_act.trigger(); QApplication.instance().processEvents()
        W.histogram.hist.refresh(True)
        W.hist_act.trigger()
        W.reset_adjust()
    S("F6: comprobar comparador e histograma", f6_cmp, wait=False)
    def f6_case():
        W.stamp_template()
        W.build_manifest()
        mf = OUT / "manifiesto_derivados.json"
        if not mf.is_file(): problem("no se creó el manifiesto"); return
        W.verify_manifest(str(mf))
    S("F6: plantilla, manifiesto y verificación", f6_case, timeout=60)
    def f6_case_chk():
        r = getattr(W, "_last_manifest_check", None)
        if not r or not r["total"]: problem(f"verificación del manifiesto: {r}")
        W.save_session()
        if not (Path(W.case.root) / "sesion.json").is_file(): problem("no se guardó la sesión del caso")
        W.case_manager()
        if "●" not in W.case_lbl.text(): problem("el caso activo no se muestra con su color")
    S("F6: comprobar manifiesto, sesión y gestor de casos", f6_case_chk, wait=False)
    # ---------------- F7: multicámara, inversa, jog, espacios, paleta y centro de tareas
    F7 = {}
    def f7_multi():
        d = W.multicam()
        if d is None: problem("no se abrió la multicámara"); return
        F7["d"] = d
        d.load_b(str(A / "v3.mp4"))
    S("F7: multicámara: abrir y cargar la cámara B", f7_multi, timeout=60)
    def f7_multi2():
        d = F7.get("d")
        if d is None or d.cams[1] is None: problem("no se cargó la cámara B"); return
        ta, tb = d.times(0), d.times(1)
        d.linked.setChecked(False)
        d.a_slider.setValue(20); d.b_slider.setValue(0); d.add_pair()
        # segunda pareja coherente (mismo ritmo de reloj): el fotograma de B más cercano a tb0 + (ta50 − ta20)
        j = min(range(len(tb)), key=lambda q: abs(tb[q] - (tb[0] + ta[50] - ta[20])))
        d.a_slider.setValue(50); d.b_slider.setValue(j); d.add_pair()
        # una pareja imposible (reloj hacia atrás) se descarta y se avisa
        d.a_slider.setValue(60); d.b_slider.setValue(0)
        if d.add_pair() or d.sync["n"] != 2: problem("se aceptó una pareja de sincronización imposible")
        exp = tb[0] - ta[20]
        if abs(d.sync["offset"] - (tb[0] - d.sync["slope"] * ta[20])) > 1e-6 or d.sync["n"] != 2:
            problem(f"sincronización: {d.sync}")
        d.linked.setChecked(True)
        d.a_slider.setValue(0)
        if d.current()[1][0] is not None: problem(f"antes de la cobertura de B no dice «Sin imagen» ({exp:+.3f})")
        d.a_slider.setValue(30)
        t0 = time.time()
        while not d.ready() and time.time() - t0 < 20:
            QApplication.instance().processEvents(); time.sleep(0.05)
        if not d.ready(): problem("las imágenes de la multicámara no llegaron"); return
        d._render()
        out = d.export(OUT / "f7_multicamara.png")
        if not out or not Path(out).is_file(): problem("no se exportó la composición multicámara"); return
        e = W.case.entries()[-1]
        if e.get("accion") != "Comparación multicámara" or len(e["detalles"]["camaras"]) != 2:
            problem("la composición multicámara no quedó bien registrada")
        if not (Path(W.case.root) / "sincronizacion.json").is_file(): problem("no se guardó la sincronización")
        d.grab().save(str(OUT / "f7_multicamara_dialogo.png"))
        d.close()
    S("F7: multicámara: parejas, «Sin imagen» y exportación", f7_multi2, wait=False, timeout=60)
    S("F7: ir al fotograma 60", lambda: W.goto_frame(60), timeout=20)
    def f7_rev():
        t0 = W._time()
        W.toggle_reverse()
        t1 = time.time()
        while time.time() - t1 < 1.5:
            QApplication.instance().processEvents(); time.sleep(0.02)
        tr = W._time()
        W.toggle_reverse()
        QApplication.instance().processEvents()
        if not (tr < t0 - 0.2): problem(f"la reproducción inversa no retrocedió ({t0:.3f} → {tr:.3f})")
        if W._reverse or str(W.p["play-direction"]) != "forward": problem("no volvió al sentido normal")
    S("F7: reproducir hacia atrás (Ctrl+R) y parar", f7_rev, timeout=20)
    def f7_jog():
        F7["f"] = W.current_frame()
        W.jog_act.setChecked(True)
        W.jog.step.emit(1)
    S("F7: jog: un fotograma adelante", f7_jog, timeout=20)
    def f7_jog2():
        if W.current_frame() != F7["f"] + 1: problem(f"jog: {F7['f']} → {W.current_frame()}")
        W.jog.slider.setValue(60)
        QApplication.instance().processEvents()
        if W.p.pause: problem("la lanzadera no reprodujo")
        W.jog.release()
        QApplication.instance().processEvents()
        if not W.p.pause: problem("al soltar la lanzadera no se detuvo")
        W.jog_act.setChecked(False)
    S("F7: lanzadera y pausa al soltar", f7_jog2, wait=False)
    def f7_ws():
        st = W.saveState()
        mode0 = W.ui_mode
        W.set_ui_mode("ver", quiet=True)
        if W.dock.isVisible(): problem("modo Ver con el panel lateral de herramientas")
        W.set_ui_mode("pericial", quiet=True)
        if not W.dock.isVisible(): problem("modo Pericial sin panel lateral")
        W.set_ui_mode(mode0, quiet=True)
        W.restoreState(st)
        PRE["CommandPalette"] = lambda d: d.edit.setText("centro de tareas")
        W.command_palette()
    S("F7: modos Ver/Pericial y paleta de comandos", f7_ws, wait=False)
    def f7_tasks():
        h = W.tasks.history
        if not h: problem("el centro de tareas no guarda el historial")
        W.copy_time()
        if "PTS" not in QApplication.clipboard().text(): problem("copiar tiempo no copió el PTS")
    S("F7: centro de tareas y copiar tiempo", f7_tasks, timeout=20)
    for mode in ("snap", "smart", "exact"):
        def cut(mode=mode):
            def pre(d):
                i = d.mode.findData(mode)
                if i < 0: problem(f"modo de corte {mode} no disponible"); return
                d.mode.setCurrentIndex(i)
            PRE["CutDialog"] = pre; W.cut()
        S(f"recortar ({mode})", cut)
    S("cambiar contenedor (remux)", W.remux)
    def enc():
        def pre(d):
            try:
                d.stabilize.setCurrentIndex(1) if hasattr(d, "stabilize") else None
            except Exception: pass
        PRE["ProcessDialog"] = pre; W.encode()
    S("recodificar y procesar (tramo)", enc, timeout=300)
    S("girar sin recodificar", W.rotate)
    S("extraer audio", W.extract_audio)
    S("extraer todas las pistas", W.extract_all)
    def ra():
        OPEN_ANS["one"] = str(A / "a.wav"); W.replace_audio()
    S("sustituir audio", ra)
    S("normalizar audio", W.normalize_audio)
    def av():
        ITEM["Desfase de audio"] = 120.0; W.set_audio_delay(); W.save_av_offset()
    S("desfase de audio + copia", av)
    for k in ("silence", "black", "freeze"):
        S(f"detectar {k}", lambda k=k: W.detect_events(k))
    S("lista de eventos", W.show_events, wait=False)
    S("cambios de escena", W.detect_scenes)
    S("forma de onda", lambda: W.toggle_wave(True))
    def segs():
        W.add_segment(); W.goto_frame(200); W.mark_in(); W.goto_frame(260); W.mark_out(); W.add_segment()
        if len(W.segments) != 2: problem(f"segmentos {W.segments}")
    S("añadir 2 segmentos", segs, timeout=10)
    S("exportar segmentos", W.export_segments)
    S("guardar segmentos CSV", W.save_segments)
    def imp():
        csvs = sorted(OUT.glob("*tramos*.csv"))
        if not csvs: problem("no se guardó CSV de tramos"); return
        OPEN_ANS["one"] = str(csvs[0]); W.import_segments()
    S("importar segmentos CSV", imp)
    S("invertir segmentos", W.invert_segments, wait=False)
    def split():
        ITEM["Dividir en tramos"] = 3.0; W.split_segments()
    S("dividir en tramos de 3 s", split, wait=False)
    S("copia con capítulos", W.chapters_from_segments)
    def meas():
        W.goto_frame(30); W.mark_measure("a"); W.goto_frame(90); W.mark_measure("b")
    S("medir A-B", meas, timeout=10)
    def meas2():
        v = W._measure_values()
        if not v or abs(v.get("dt", 0) - 2.0) > 0.001: problem(f"medida {v}")
        W.log_measure()
    S("registrar medida", meas2, wait=False)
    def cmp_():
        OPEN_ANS["one"] = str(A / "v1.mp4"); W.compare_with()
    S("comparar con otro vídeo", cmp_, timeout=15)
    S("terminar comparación", W.end_compare, timeout=10)
    S("lupa on/off", lambda: (W.view.set_magnifier(True), W.view.set_magnifier(False)), wait=False)
    S("verificar integridad", W.verify_hash)
    S("registro de custodia", W.show_log, wait=False)
    # ---------------- lotes
    def join():
        OPEN_ANS["many"] = [str(A / "v1.mp4"), str(A / "v1.mp4")]
        PRE["JoinDialog"] = lambda d: [d.files.list.addItem(f) for f in OPEN_ANS["many"]] if d.files.list.count() < 2 else None
        W.join_videos()
    S("unir vídeos", join)
    def bre():
        PRE["BatchRemuxDialog"] = lambda d: (d.files.list.clear(), [d.files.list.addItem(str(A / f)) for f in ("v1.mp4", "v2.mkv", "v3.mp4")],
                                             d.container.setCurrentIndex(d.container.findData(".mkv")))
        W.batch_remux()
    S("cambiar contenedor en lote", bre)
    def ben():
        PRE["BatchEncodeDialog"] = lambda d: (d.files.list.clear(), [d.files.list.addItem(str(A / f)) for f in ("v3.mp4", "v3.mp4")])
        W.batch_encode()
    S("recodificar en lote", ben, timeout=300)
    def i2v():
        OPEN_ANS["many"] = [str(p) for p in sorted((OUT).glob("dir_*/*/*.png"))][:20]
        if not OPEN_ANS["many"]: problem("no hay imágenes de secuencia"); return
        W.images_to_video()
    S("vídeo desde imágenes", i2v)
    # ---------------- pestañas y fotos
    S("abrir MKV con subtítulos (pestaña 2)", lambda: W.open_file(str(A / "v2.mkv")), timeout=60)
    S("extraer subtítulos", W.extract_subs)
    def tabadj():
        if W.doc_tabs.count() != 2: problem(f"pestañas {W.doc_tabs.count()}")
        W.sliders["brightness"].setValue(40)
        W.doc_tabs.setCurrentIndex(0)
    S("ajuste en pestaña 2 y volver a la 1", tabadj, timeout=10)
    def tabadj2():
        if W.sliders["brightness"].value() != 0: problem("el ajuste de la pestaña 2 se aplicó también a la 1")
        W.doc_tabs.setCurrentIndex(1)
    S("comprobar que la pestaña 1 no cambió", tabadj2, timeout=10)
    def tabadj3():
        if W.sliders["brightness"].value() != 40: problem("la pestaña 2 no recuperó su ajuste")
        W.sliders["brightness"].setValue(0)
    S("comprobar que la pestaña 2 conserva el suyo", tabadj3, timeout=10)
    S("volver a la pestaña 1", lambda: W.doc_tabs.setCurrentIndex(0), timeout=10)
    def tabs2():
        if Path(W.state.path).name != "v1.mp4" or not W.state.analysis: problem("pestaña 1 no restaurada")
        if not W.segments: problem("segmentos no restaurados")
    S("comprobar restauración", tabs2, wait=False)
    fotos = sorted(FOT.iterdir())
    S("abrir foto con GPS", lambda: W.open_file(str(FOT / "IMG_0001.jpg")), timeout=30)
    def photo_checks():
        if not W.state.is_image or W.timeline.isVisible() or not W.photo_bar.isVisible(): problem("modo foto mal")
        if not W.state.gps: problem("foto sin GPS")
        from visorpericial.dialogs.info_dialog import InfoDialog
        d = InfoDialog(W.state, W.case, W); rows = d.summary_rows()
        txt = " ".join(str(r) for r in rows)
        for need in ("iPhone 15 Pro", "f/1.8", "ISO", "03/05/2024 17:21:09", "40.416775", "Dirección de la cámara"):
            if need not in txt: problem(f"ficha foto sin «{need}»")
        if "piped" in txt or "Vídeo PNG" in txt: problem("ficha foto con datos de vídeo")
        if d.tabs.isTabVisible(1): problem("pestaña fotogramas visible en foto")
        d.export_pdf(); d.close()
        W.open_map()
        if not URLS or "openstreetmap" not in URLS[-1]: problem("mapa no abre")
        W.photo_actual_size(); W.photo_rotate(90); W.photo_rotate(-90)
    S("ficha de foto, mapa, zoom 1:1, girar", photo_checks, timeout=10)
    def conv():
        def pre(d):
            d.fmt.setCurrentText("WebP") if d.fmt.findText("WebP") >= 0 else None
        PRE["PhotoDialog"] = pre; W.photos()
    S("convertir foto a WebP", conv)
    def _prep_f():
        W.sliders["brightness"].setValue(15)
        W.rot.setCurrentIndex(W.rot.findData(90))
        W.view.set_zoom(1.0)
    marks_steps(S, W, "foto", _prep_f, (2000, 3000))
    def pexp():
        W.gray.setChecked(True); W.export_photo_view()
    S("exportar foto tal como se ve (grises)", pexp)
    def pzone():
        W.gray.setChecked(False); W.view.set_zoom(1.0)
        if not W.view.visible_fraction(): problem("sin zona ampliada tras zoom")
        W.export_photo_view(zone=True)
    S("exportar zona ampliada de la foto", pzone)
    S("copia sin ubicación GPS", lambda: W.strip_photo_meta(True))
    S("copia sin metadatos", lambda: W.strip_photo_meta(False))
    def pmeta():
        from visorpericial import tools as _t
        for f in OUT.rglob("*_sin_*.jpg"):
            tags = _t.exiftool_json(str(f)) or {}
            if any("GPS" in k for k in tags): problem(f"{f.name} conserva el GPS")
        if not list(OUT.rglob("*_sin_gps*")) or not list(OUT.rglob("*_sin_metadatos*")): problem("faltan copias sin metadatos")
        if not list(OUT.rglob("*_vista_zona*")): problem("falta la exportación de la zona")
        W.view.reset_view()
    S("comprobar copias de la foto", pmeta, wait=False)
    def browse():
        W.photo_step(1)
    S("foto siguiente (→)", browse, timeout=30)
    for f in fotos[1:]:
        S(f"ver {f.name}", lambda f=f: W.open_file(str(f), new_tab=False), timeout=30)
        def chkf(f=f):
            vs = W.view._video_size()
            if not vs: problem(f"{f.name}: no se muestra")
            if not W.state.is_image: problem(f"{f.name}: no es foto")
        S(f"comprobar {f.name}", chkf, wait=False)
    def plus():
        n = W.doc_tabs.count(); OPEN_ANS["many"] = [str(A / "v2.mkv"), str(fotos[0])]
        W.new_tab_btn.click()
        if W.doc_tabs.count() < n: problem("el botón + no abre")
    S("botón + de pestañas", plus, timeout=30)
    S("cerrar pestaña", lambda: W.close_doc(), timeout=10)
    # ---------------- cadena de custodia al cambiar de pestaña con una tarea en marcha
    def cust_open():
        W.open_file(str(A / "v1.mp4"), new_tab=True)
    S("custodia: abrir vídeo en pestaña nueva", cust_open, timeout=60)
    def cust_go():
        CUST["src"], CUST["sha"] = W.state.path, W.state.sha256
        CUST["n"] = len(W.case.entries())
        W.goto_frame(10)
        W.export_frame()
        # el usuario cambia de pestaña mientras se exporta
        W.doc_tabs.setCurrentIndex(0 if W.doc_tabs.currentIndex() != 0 else 1)
    S("custodia: exportar y cambiar de pestaña", cust_go, timeout=60)
    def cust_chk():
        new = W.case.entries()[CUST["n"]:]
        if not new: problem("custodia: la exportación no quedó registrada"); return
        e = new[-1]
        if e.get("entrada") != CUST["src"]: problem(f"custodia: origen equivocado {e.get('entrada')}")
        if CUST["sha"] and e.get("entrada_sha256") != CUST["sha"]: problem("custodia: huella del origen equivocada")
    S("custodia: comprobar origen registrado", cust_chk, wait=False)
    def case_go():
        CUST["root"] = str(W.case.root); CUST["n2"] = len(W.case.entries())
        W.goto_frame(20)
        W.export_frame()
        W._set_case(str(WORK / "otro_caso"))  # intento de cambiar de caso con la exportación en marcha
        if str(W.case.root) != CUST["root"]: problem("se cambió de caso con una tarea en marcha")
        if not any("tareas en marcha" in str(m) for _k, _t, m in LOG[-4:]): problem("no se avisó de las tareas en marcha")
    S("custodia: cambiar de caso con una tarea en marcha", case_go, timeout=60)
    def case_chk():
        new = W.case.entries()[CUST["n2"]:]
        if not any(e.get("accion") == "Exportación de fotograma" for e in new):
            problem("la exportación no quedó en el caso donde empezó")
        if not any(e.get("accion") == "Exportación de fotograma" and (e.get("detalles") or {}).get("fotograma") == 20
                   for e in new): problem("la exportación no registró el fotograma 20 pedido")
        if any("None" in str(e.get("entrada_sha256")) for e in new): problem("registro con huella None")
    S("custodia: comprobar caso y fotograma registrados", case_chk, wait=False)
    # ---------------- modo rápido / modo pericial
    def mode1():
        want = "pericial" if W.ui_mode == "pericial" else "rapido"  # el modo de proceso va con el de la ventana
        if ops.MODE != want: problem(f"modo de procesamiento: {ops.MODE} (se esperaba {want})")
        e = [x for x in W.case.entries() if x.get("accion") == "Análisis de fotogramas"][-1]
        if not str(e.get("modo", "")).startswith("pericial"): problem(f"análisis registrado con modo {e.get('modo')}")
    S("modo: el análisis va siempre por procesador", mode1, wait=False)
    def mode2():
        W.set_work_mode("pericial")
        def pre(d):
            if d.modebar.mode != "pericial": problem("Procesar vídeo no empieza en modo pericial")
            if ops.ENCODE_PRESETS[d.preset.currentText()].get("hw"): problem("modo pericial con perfil por gráfica")
            d.range.setCurrentIndex(d.range.count() - 1)
        PRE["ProcessDialog"] = pre
        W.encode()
    S("modo pericial: procesar vídeo", mode2, timeout=180)
    def mode3():
        e = W.case.entries()[-1]
        if not str(e.get("modo", "")).startswith("pericial"): problem(f"recodificación registrada con modo {e.get('modo')}")
        if ops.MODE != "pericial": problem("modo de procesamiento pericial")
        W.set_work_mode("rapido")
        def pre(d):
            if d.modebar.mode != "rapido": problem("Procesar vídeo no vuelve al modo rápido")
            d.modebar.toggle()  # «Usar modo pericial aquí» solo para esta función
            d.range.setCurrentIndex(d.range.count() - 1)
        PRE["ProcessDialog"] = pre
        W.encode()
    S("modo rápido: procesar vídeo con «Usar modo pericial aquí»", mode3, timeout=180)
    def mode4():
        e = W.case.entries()[-1]
        if not str(e.get("modo", "")).startswith("pericial"):
            problem(f"la recodificación con modo pericial solo aquí se registró como {e.get('modo')}")
        if ops.MODE != "rapido": problem("el modo global cambió al usar el pericial solo aquí")
    S("comprobar modo de la recodificación", mode4, wait=False)
    # ---------------- gestos del trackpad
    def pad1():
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QNativeGestureEvent, QPointingDevice, QWheelEvent
        W.view.reset_view()
        W.goto_frame(30)
        c = QPointF(W.view.width() / 2, W.view.height() / 2)
        def wheel(px, ph):
            QApplication.sendEvent(W.view, QWheelEvent(c, W.view.mapToGlobal(c), QPoint(px, 0), QPoint(px * 3, 0),
                                                       Qt.NoButton, Qt.NoModifier, ph, False))
        PAD["wheel"] = lambda: (wheel(0, Qt.ScrollBegin), wheel(-70, Qt.ScrollUpdate), wheel(0, Qt.ScrollEnd))
        dev = QPointingDevice.primaryPointingDevice()
        QApplication.sendEvent(W.view, QNativeGestureEvent(Qt.ZoomNativeGesture, dev, 2, c, c, c, 1.0, QPointF(0, 0)))
        if abs(W.view.zoom_factor() - 2.0) > 0.01: problem(f"pellizcar no amplía (zoom {W.view.zoom_factor()})")
        W.view.reset_view()
    PAD = {}
    S("trackpad: pellizcar e ir al fotograma 30", pad1, timeout=30)
    S("trackpad: deslizar dos dedos a la izquierda", lambda: PAD["wheel"](), timeout=30)
    def pad2():
        if W.current_frame() != 31: problem(f"deslizar dos dedos no pasó al fotograma siguiente ({W.current_frame()})")
    S("trackpad: comprobar fotograma siguiente", pad2, wait=False)
    # ---------------- 0.9.0
    def wheel_zoom():
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QWheelEvent
        W.view.reset_view()
        c = QPointF(W.view.width() / 2, W.view.height() / 2)
        for px, ph in ((QPoint(0, 0), Qt.NoScrollPhase), (QPoint(0, 40), Qt.ScrollUpdate)):  # ratón y Magic Mouse
            z = W.view.zoom_factor()
            QApplication.sendEvent(W.view, QWheelEvent(c, W.view.mapToGlobal(c), px, QPoint(0, 120), Qt.NoButton,
                                                       Qt.NoModifier, ph, False))
            if W.view.zoom_factor() <= z: problem(f"la rueda no amplía ({ph})")
        W.view.reset_view()
    S("zoom con la rueda del ratón", wheel_zoom, wait=False)
    def ftypes():
        W.show_frame_types()
        tip = W.type_chip.toolTip()
        if "✓" not in tip: problem("la ayuda del tipo de fotograma no dice qué se puede hacer")
    S("ayuda de tipos de fotograma", ftypes, wait=False)
    def auto1():
        W.reset_adjust()
        W.goto_frame(40)
        QTimer.singleShot(800, lambda: W.auto_adjust(False))
    S("ajuste automático: este fotograma", auto1, timeout=20)
    def auto2():
        if not any("Ajuste automático" in str(t) for _k, t, _m in LOG[-5:]): problem("el ajuste automático no avisó")
        W.auto_adjust(True)
    S("ajuste automático: todo el vídeo", auto2, timeout=120)
    def auto3():
        if not any("todo el vídeo" in str(m) for _k, _t, m in LOG[-5:]): problem("el ajuste de todo el vídeo no terminó")
        W.reset_adjust()
        W.snap_btn.click()  # botón de acceso rápido: exportar el fotograma actual
    S("botón exportar fotograma actual", auto3, timeout=60)
    def snap_chk():
        e = W.case.entries()[-1]
        if e.get("accion") != "Exportación de fotograma": problem(f"el botón de la cámara no exportó ({e.get('accion')})")
        outs = [o["archivo"] for o in e.get("salidas", [])]
        if not any(o.endswith("_con_datos.png") for o in outs): problem("falta la copia con los datos impresos")
        PRE["FramesExportDialog"] = lambda d: (d.r_rng.setChecked(True), d.output.setCurrentIndex(1),
                                               d.stamp_opts.pos.setCurrentIndex(4))
        W.export_sequence()
    S("exportar tramo solo con datos (recuadro arriba a la derecha)", snap_chk, timeout=120)
    def only_chk():
        e = W.case.entries()[-1]
        outs = [o["archivo"] for o in e.get("salidas", [])]
        imgs = [o for o in outs if o.endswith(".png")]
        if not imgs: problem("no se exportaron imágenes con datos"); return
        if any("en_curso" in o or "limpias_trabajo" in o for o in outs): problem("quedan rutas de trabajo en el registro")
        if any(p.name.startswith(".") for p in Path(imgs[0]).parent.parent.iterdir()): problem("no se borró la carpeta de trabajo")
        if not all(Path(o).exists() for o in outs): problem("el registro apunta a archivos que no existen")
        csvs = [o for o in outs if o.endswith(".csv")]
        if not csvs or "pts_s" not in Path(csvs[0]).read_text(encoding="utf-8-sig").splitlines()[0]:
            problem("el índice CSV no tiene la columna PTS")
        for name in mainwindow.theme.THEMES:
            W.set_theme(name)
        W.set_theme("oscuro")
    S("comprobar exportación con datos y temas", only_chk, wait=False)
    # ---------------- 0.16.0: datos de la cámara, movimiento, escucha, informe, reparar, .g64 y .GPR
    sys.path.insert(0, str(ROOT / "tests"))
    N16 = {}
    def last_entry(action):
        e = next((x for x in reversed(W.case.entries()) if x.get("accion") == action), None)
        if e is None: problem(f"no quedó en el registro: {action}")
        return e or {}
    def tel_open():
        import dashcam
        N16["car"] = dashcam.add_gps(A / "v3.mp4", A / "coche.mp4",
                                     [(36000 + i, 40.0 + i * 0.0001, -3.7, 40.0) for i in range(6)])
        W.set_ui_mode("pericial") if hasattr(W, "set_ui_mode") else None
        W.open_file(str(N16["car"]), new_tab=False)
    S("cámara de coche: abrir", tel_open)
    S("cámara de coche: leer velocidad y GPS", lambda: W.show_telemetry())
    def tel_chk():
        d = getattr(W, "_tel_dlg", None)
        if d is None: problem("no se abrió la ventana de datos de la cámara"); return
        d.refresh()
        if "km/h" not in d.speed_lbl.text(): problem(f"sin velocidad: {d.speed_lbl.text()}")
        d.over.setChecked(True); d.over.setChecked(False)
        for k in ("csv", "gpx", "map"): d.buttons[k].click()
        for p in ("*.csv", "*.gpx"):
            if not any("coche" in f.name for f in OUT.glob(p)): problem(f"no se guardaron los datos {p}")
        d.close()
    S("cámara de coche: CSV, GPX y mapa", tel_chk)
    S("movimiento: buscar", lambda: W.find_motion())
    def mot_chk():
        d = getattr(W, "_motion_dlg", None)
        if d is None: problem("no se abrió la ventana de movimiento"); return
        last_entry("Búsqueda de movimiento")
        for i in range(d.level.count()): d.level.setCurrentIndex(i)
        d._markers(); d._segments(); d.close()
        W.segments.clear(); W._update_segments() if hasattr(W, "_update_segments") else None
    S("movimiento: sensibilidad, marcadores y segmentos", mot_chk)
    def cla_open():
        W.goto_frame(20)
        W.clarify_plate()
    S("aclarar matrícula: abrir", cla_open)
    def cla_run():
        d = getattr(W, "_clarify_dlg", None)
        if d is None: problem("no se abrió «Aclarar matrícula»"); return
        w, h = d.view.size_px
        d.view.set_points([(w * .3, h * .3), (w * .6, h * .3), (w * .6, h * .6), (w * .3, h * .6)])
        d.go.click()
    S("aclarar matrícula: unir fotogramas", cla_run)
    def cla_opts():
        d = W._clarify_dlg
        if d.result is None: problem(f"no se unieron los fotogramas: {d.status.text()}"); return
        for c in (d.method, d.shape, d.scale):
            for i in range(c.count()): c.setCurrentIndex(i)
        d.sharpen.setValue(30); d.stretch.setChecked(True)
        d.list.setCurrentRow(0)
    S("aclarar matrícula: opciones", cla_opts)
    S("aclarar matrícula: guardar", lambda: W._clarify_dlg.save_btn.click())
    def cla_chk():
        e = last_entry("Imagen aclarada")
        if len(e.get("salidas") or []) != 3: problem("faltan archivos de la imagen aclarada")
        W._clarify_dlg.close()
    S("aclarar matrícula: comprobar", cla_chk, wait=False)
    def lis_open():
        W.show_listen()
        d = getattr(W, "_listen_dlg", None)
        if d is None: problem("no se abrió «Mejorar la escucha»"); return
        d.denoise.setValue(20); d.hum.setCurrentIndex(1); d.voice.setCurrentIndex(1); d.level.setCurrentIndex(1)
        d.gain.setValue(6); d._apply()
    S("escucha: ruido, zumbido, voz y nivel", lis_open)
    def lis_chk():
        s = W.listen_settings()
        if not s.get("profile"): problem("no se midió el ruido")
        if not W.view.listen_af: problem("el reproductor no recibió los filtros de audio")
        W.export_listen()
    S("escucha: guardar copia", lis_chk)
    def lis_end():
        last_entry("Copia con el audio mejorado")
        W._listen_dlg.reset.click()
        if W.view.listen_af: problem("«Quitar todo» no quitó los filtros de audio")
        W._listen_dlg.close()
    S("escucha: quitar todo", lis_end)
    S("informe del caso", lambda: W.case_report())
    def rep_chk():
        e = last_entry("Informe del caso")
        for o in e.get("salidas") or []:
            if Path(o["archivo"]).stat().st_size < 20000: problem("el informe del caso está casi vacío")
    S("informe del caso: comprobar", rep_chk, wait=False)
    def fix_open():
        d = (A / "v1.mp4").read_bytes()
        cut = d.rindex(b"moov") - 4
        rota = WORK / "reparar"; rota.mkdir(exist_ok=True)
        _sh.copy(A / "v1.mp4", rota / "entero.mp4"); (rota / "roto.mp4").write_bytes(d[:cut])
        W.open_file(str(rota / "roto.mp4"), new_tab=False)
    S("reparar un MP4 sin índice", fix_open)
    def fix_chk():
        last_entry("Reparación de vídeo incompleto")
        if "_reparado" not in Path(W.state.path).name: problem("no se abrió la copia reparada")
        if len(W.state.index) != 360: problem(f"copia reparada con {len(W.state.index)} fotogramas (esperados 360)")
        import genetec_falso as gf
        import test_v0160_genetec as tg
        g = WORK / "genetec"; g.mkdir(exist_ok=True)
        W.open_file(str(gf.write(g / "camara.g64", tg._pictures(g)[1])), new_tab=False)
    S("grabación de Genetec", fix_chk)
    def gpr_open():
        if "_legible" not in Path(W.state.path).name or not len(W.state.index): problem("no se abrió la copia del .g64")
        W.open_file(str(ROOT / "tests" / "datos" / "hero7_recorte.GPR"), new_tab=False)
    S("RAW de GoPro", gpr_open)
    def gpr_chk():
        if not W.state.is_image or not W.p.width: problem("no se ve el .GPR")
    S("RAW de GoPro: comprobar", gpr_chk, wait=False)
    def end():
        print("pestañas abiertas", W.doc_tabs.count(), flush=True)
    S("fin", end, wait=False)

    i = [0]
    def nxt():
        if i[0] >= len(steps):
            report(); QApplication.instance().quit(); return
        name, fn, wait, timeout = steps[i[0]]; i[0] += 1
        CUR[0] = name; print(f"▶ {name}", flush=True)
        t0 = time.time()
        try:
            fn()
        except Exception:
            problem("EXCEPCIÓN " + traceback.format_exc()[-800:])
        def waitdone():
            from visorpericial import jobs as _j
            busy = (bool(W.tasks.tasks) or any(j.isRunning() for j in list(_j._RUNNING)) or W._seek_busy
                    or bool(W.sched.pending()))
            if busy and time.time() - t0 < timeout:
                QTimer.singleShot(200, waitdone); return
            if busy: problem(f"no terminó en {timeout}s")
            QTimer.singleShot(400, nxt)
        QTimer.singleShot(600 if wait else 100, waitdone)
    nxt()

def validate(outs):
    """Cada archivo creado debe poder abrirse: vídeos y audios con ffprobe, imágenes con Pillow."""
    from visorpericial import media
    for p in outs:
        ext = p.suffix.lower()
        try:
            if ext in (".mp4", ".mkv", ".mov", ".m4a", ".wav", ".flac", ".mp3", ".ts", ".gif", ".h264"):
                info = media.probe(str(p))
                if "error" in info or not info.get("streams"):
                    problem(f"no se puede leer {p.name}")
            elif ext in (".png", ".jpg", ".webp", ".tif", ".tiff", ".jxl"):
                from visorpericial.operations import open_image
                open_image(str(p)).load()
            elif ext == ".pdf" and not p.read_bytes().startswith(b"%PDF"):
                problem(f"PDF inválido {p.name}")
        except Exception as e:  # noqa: BLE001
            problem(f"no se puede leer {p.name}: {e}")
    smart = [p for p in outs if "inteligente" in p.name]
    if not smart:
        problem("no se creó el corte inteligente")
    for p in smart:
        n = media.count_frames(str(p)) if hasattr(media, "count_frames") else None
        if n is None:
            import json
            from visorpericial import tools
            r = subprocess.run([tools.ffprobe(), "-v", "error", "-count_frames", "-select_streams", "v:0",
                                "-show_entries", "stream=nb_read_frames", "-of", "json", str(p)], capture_output=True)
            n = int(json.loads(r.stdout)["streams"][0]["nb_read_frames"])
        if n != 75:
            problem(f"corte inteligente con {n} fotogramas (esperados 75)")


def report():
    outs = sorted(p for p in OUT.rglob("*") if p.is_file())
    CUR[0] = "validación de archivos"
    validate(outs)
    print(f"\n=== {len(outs)} archivos creados ===")
    for p in outs:
        print(f"  {p.relative_to(OUT)}  {p.stat().st_size}")
    print(f"\n=== {len(PROBLEMS)} PROBLEMAS ===")
    for p in PROBLEMS: print(" -", p)

# No tocar el caso real ni la lista de recientes del usuario.
from visorpericial.custody import CaseFolder  # noqa: E402
from visorpericial import operations as ops  # noqa: E402
mainwindow.MainWindow._load_case = lambda self: CaseFolder(WORK / "caso_auditoria")
mainwindow.MainWindow._add_recent = lambda self, path: None
orig_init = mainwindow.MainWindow.__init__
def init(self, initial=None):
    orig_init(self, initial); self.resize(1500, 950)
    QTimer.singleShot(1500, lambda: run(self))
mainwindow.MainWindow.__init__ = init
sys.argv = ["x"]
try:
    appmod.main()
except SystemExit:
    pass
print(f"Carpeta de la auditoría: {WORK}")
sys.stdout.flush()
os._exit(1 if PROBLEMS else 0)  # sin desmontar Qt con la sesión de Python a medio cerrar (en Windows fallaba al salir)
