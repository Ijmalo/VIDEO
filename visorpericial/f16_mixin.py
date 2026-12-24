"""Funciones de la versión 0.16.0 en la ventana principal: datos de la cámara, momentos con movimiento, informe del caso
y mejora de la escucha."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QMessageBox

from . import media
from .ui.feedback import toast


class F16Mixin:
    # ================================================================== lo que piden las ventanas auxiliares
    def current_time(self) -> float:
        """Segundo que se está viendo."""
        return self._target_time() or 0.0

    def duration_seconds(self) -> float:
        info = self.state.info or {}
        idx = self.state.index
        return (idx.times[-1] + idx.duration_of(len(idx) - 1)) if len(idx) else \
            media.fnum(info.get("format", {}).get("duration"), 0.0) or 0.0

    # ================================================================== datos de la cámara
    def show_telemetry(self):
        """Analizar ▸ Datos de la cámara: velocidad, posición, hora GPS y acelerómetro (services/telemetry.py)."""
        from .services import telemetry
        if not self._need_video():
            return
        path = self.state.path
        old = getattr(self, "_tel_dlg", None)
        if old is not None and old.path == path:
            old.raise_()
            old.activateWindow()
            return

        def done(tel):
            if self.state.path != path:
                return
            if not tel:
                QMessageBox.information(self, "Datos de la cámara", "\n\n".join([
                    "Este vídeo no lleva datos de la cámara (velocidad, posición o acelerómetro) que el programa pueda leer.",
                    *tel.notes,
                    "Muchas cámaras de coche los guardan solo si tienen antena GPS, y algunas en un archivo aparte. Al "
                    "convertir o reenviar el vídeo por mensajería se pierden: use el archivo original de la tarjeta."]))
                return
            from .dialogs.telemetry_dialog import TelemetryDialog
            dlg = self._tel_dlg = TelemetryDialog(self, tel, path)
            dlg.destroyed.connect(lambda *_: setattr(self, "_tel_dlg", None))
            dlg.show()
            self._refresh_hud()

        self.tasks.start("Leyendo los datos de la cámara", telemetry.load, path, self.duration_seconds(), on_done=done,
                         on_fail=lambda m: QMessageBox.warning(self, "Datos de la cámara", m))

    def tel_on_video(self) -> bool:
        return str(self.settings.value("tel/on_video", "false")).lower() == "true"

    def set_tel_on_video(self, on: bool):
        self.settings.setValue("tel/on_video", "true" if on else "false")
        self._refresh_hud()

    def _tel_shown(self) -> bool:
        """¿Hay que poner los datos de la cámara sobre el vídeo que se está viendo?"""
        from .services import telemetry
        if not self.tel_on_video() or self.state.is_image:
            return False
        return bool(telemetry.loaded(self.state.path))

    def _hud_text(self, base: str, t: float) -> str:
        if not self._tel_shown():
            return base
        from .services import telemetry
        line = telemetry.loaded(self.state.path).text_at(t) or "Sin datos de la cámara"
        return f"{base}\n{line}" if self.hud_act.isChecked() else line

    def _refresh_hud(self):
        self._toggle_hud(self.hud_act.isChecked())
        if self.state.path and not self.state.is_image:
            self.hud.setText(self._hud_text(media.human_time(self.current_time()), self.current_time()))
            self.hud.adjustSize()

    def export_telemetry(self, tel, kind: str):
        from .dialogs.save import save_dialog
        from .operations import unique_path
        from .services import guard, telemetry
        src = self.state.source()
        stem = Path(src.path).stem
        name = f"{stem}_datos_camara.csv" if kind == "csv" else f"{stem}_recorrido.gpx"
        dest = save_dialog(self, "Guardar los datos de la cámara", str(unique_path(self.case.sub("informes") / name)),
                           "CSV (*.csv)" if kind == "csv" else "GPX (*.gpx)")
        if not dest:
            return
        try:
            guard.check_dest(dest, [src.path])
            if kind == "csv":
                idx = self.state.index
                telemetry.write_csv(tel, dest, idx.frame_at if len(idx) else None)
            else:
                telemetry.write_gpx(tel, dest, stem)
        except OSError as e:
            QMessageBox.warning(self, "Datos de la cámara", f"No se pudo guardar: {e}")
            return
        from . import operations as ops
        self.case.log("Datos de la cámara exportados", entrada=src.path, entrada_sha256=src.sha256 or self.sha_of(src.path),
                      salidas=ops.outputs_with_hash([dest]),
                      detalles={**dict(telemetry.summary(tel)), "tiempos_del_archivo": tel.exact, "notas": tel.notes})
        toast(self, "Datos de la cámara guardados", Path(dest).name, folder=str(Path(dest).parent))
