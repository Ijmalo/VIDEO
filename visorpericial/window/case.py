"""El caso abierto: elegirlo, cambiarlo, su registro de custodia y el modo de privacidad. Parte de la ventana
principal (ver mainwindow.py)."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

from .. import privacy
from ..custody import CaseFolder
from ..dialogs.ops_dialogs import LogDialog
from ..paths import default_cases_dir
from ..ui.feedback import toast


class CaseMixin:
    # ================================================================== caso
    def _case_state_problems(self):
        for p in self.case_state.problems:
            QTimer.singleShot(0, lambda m=p: toast(self, "Datos del caso", m, level="warn", timeout_ms=0))

    def _load_case(self) -> CaseFolder:
        d = self.settings.value("case_dir", "")
        if not d:
            d = str(default_cases_dir() / datetime.now().strftime("Caso_%Y-%m-%d"))
            self.settings.setValue("case_dir", d)
        return CaseFolder(d, later=True)  # se anota al terminar el primer trabajo de fondo (o antes, si hace falta)

    def _update_case_lbl(self):
        self.case_lbl.setText(self._case_lbl_text())
        where = Path(str(self.case.root)).name if self.privacy_mode() else str(self.case.root)
        self.case_lbl.setToolTip(f"Caso activo: {where}\nCaso › Gestor de casos… para cambiar o continuar otro.")

    def new_case(self):
        name, ok = QInputDialog.getText(self, "Nuevo caso", "Nombre o número del caso:")
        if not ok or not name.strip():
            return
        base = QFileDialog.getExistingDirectory(self, "¿Dónde crear la carpeta del caso?", str(default_cases_dir()))
        if not base:
            return
        safe = "".join(ch for ch in name.strip() if ch not in '<>:"/\\|?*')
        self._set_case(str(Path(base) / safe))

    def choose_case(self):
        d = QFileDialog.getExistingDirectory(self, "Carpeta del caso", str(self.case.root))
        if d:
            self._set_case(d)

    def _case_error(self, msg: str):
        """La carpeta del caso no admite escritura: avisar una vez y ofrecer otra."""
        if getattr(self, "_case_error_shown", None) == str(self.case.root):
            return
        self._case_error_shown = str(self.case.root)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Carpeta del caso")
        box.setText(f"No se puede escribir en la carpeta del caso:\n{self.case.root}\n\nMotivo: {msg}")
        box.setInformativeText("El registro de custodia se guarda en memoria hasta que elija una carpeta en la que "
                               "se pueda escribir; entonces se copia allí sin perder nada. En macOS, también puede "
                               "permitir el acceso en Ajustes del Sistema > Privacidad y seguridad > Archivos y carpetas.")
        choose = box.addButton("Elegir otra carpeta…", QMessageBox.AcceptRole)
        box.addButton("Más tarde", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is choose:
            self.choose_case()

    def _busy_for_case(self) -> bool:
        """True (y avisa) si hay tareas en marcha: su registro debe quedar en el caso en que empezaron."""
        busy = bool(getattr(self, "tasks", None) and self.tasks.tasks)
        w = getattr(self, "_watch", None)
        busy = busy or bool(w is not None and getattr(w, "busy", False))
        if busy:
            QMessageBox.information(self, "Caso", "Hay tareas en marcha. Espere a que terminen (o cancélelas) antes "
                                                  "de cambiar de caso: cada operación debe quedar registrada en el "
                                                  "caso en que empezó.")
        return busy

    def _set_case(self, d: str):
        if getattr(self, "case", None) is not None and self._busy_for_case():
            return
        old = getattr(self, "case", None)
        if old is not None:
            self.keep_work()
            self.save_session()  # la sesión del caso que se deja queda en SU carpeta
        pending = list(old.pending) if old is not None else []
        self.case = CaseFolder(d)
        self.case.on_error = self._case_error
        try:  # publicaciones interrumpidas en una sesión anterior: el archivo previo vuelve a su sitio (A05)
            from ..services.export_bundle import recover
            back = recover(self.case.root)
            if back:
                QTimer.singleShot(0, lambda n=len(back): toast(
                    self, "Caso", f"Se han restaurado {n} archivo(s) que una exportación interrumpida dejó "
                                  "apartados.", level="warn"))
        except Exception:
            pass
        self._reload_markers()
        if pending:
            # Solo con permiso: anotaciones de OTRO caso no deben mezclarse sin que el perito lo decida.
            # Si no, siguen guardadas fuera del caso y se recuperan al abrir de nuevo el caso anterior.
            if QMessageBox.question(
                    self, "Caso", f"Hay {len(pending)} anotación(es) del caso anterior ({old.root}) que no se pudieron "
                                  "guardar en su carpeta.\n\n¿Guardarlas en este caso, marcadas como recuperadas?\n\n"
                                  "Si responde No, se conservan y se guardarán en el caso anterior la próxima vez que "
                                  "lo abra.") == QMessageBox.Yes:
                self.case.adopt(pending)
                try:
                    old.queue_path.unlink(missing_ok=True)
                except Exception:
                    pass
        if self.case.recovered:
            QTimer.singleShot(0, lambda n=self.case.recovered, bad=self.case.recovered_damaged: toast(
                self, "Registro recuperado", f"Se han guardado {n} anotación(es) que quedaron pendientes en una "
                                             "sesión anterior." + (f" {bad} de ellas estaban dañadas: se han guardado "
                                                                    "tal cual, marcadas como «LÍNEA DAÑADA "
                                                                    "RECUPERADA», para revisarlas." if bad else ""),
                level="warn" if bad else "ok"))
        if self.case.error:
            QTimer.singleShot(0, lambda: self._case_error(self.case.error))
        self.settings.setValue("case_dir", d)
        self._remember_case(d)
        if getattr(self, "_watch", None) is not None:
            self._watch.case = self.case  # la carpeta vigilada registra en el caso activo
        if getattr(self, "_info_dlg", None) is not None:
            self._info_dlg.case = self.case
        self._update_case_lbl()
        self._refresh_welcome()
        toast(self, "Caso activo", d)

    def show_log(self):
        LogDialog(self.case, self).exec()

    # ================================================================== carpeta vigilada
    def watch_folder(self):
        from ..dialogs.watch_dialog import WatchDialog
        if getattr(self, "_watch", None) is None:
            self._watch = WatchDialog(self.case, self)
        self._watch.show()
        self._watch.raise_()

    # ================================================================== privacidad
    def privacy_mode(self) -> bool:
        on = str(self.settings.value("privacy/on", "false")).lower() == "true"
        privacy.ON = on  # el resto de la interfaz (lista, marcadores, ayudas) pregunta a `privacy`
        return on

    def set_privacy_mode(self, on: bool):
        """Modo privacidad: no guarda historial ni recientes y oculta rutas en la barra de título."""
        self.settings.setValue("privacy/on", "true" if on else "false")
        privacy.ON = bool(on)
        if on and getattr(self, "case_state", None) is not None and not self.case_state.clear_history():
            toast(self, "Modo privacidad", "El historial del caso no se borró: "
                  + (self.case_state.hist_problem or self.case_state.last_error or "error desconocido"), level="warn")
        self.statusBar().showMessage("Modo privacidad " + ("activado: no se guarda historial ni recientes"
                                                           if on else "desactivado"), 4000)
        # lo que ya estaba a la vista se rehace al momento (U09): bienvenida, caso, carpeta del archivo
        self._refresh_welcome()
        self._update_case_lbl()
        if self.state.path:
            self.file_dir.setText("(carpeta oculta: modo privacidad)" if on else str(Path(self.state.path).parent))
        # ayudas de pestañas, lista y marcadores (R08): se rehacen las que ya existían
        for i in range(min(len(self.docs), self.doc_tabs.count())):
            self._set_tab_look(i)
        self.files.privacy_changed()
        self.markers_panel.refresh()
