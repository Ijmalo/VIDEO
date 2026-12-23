"""Modelo común de la lista de archivos (fotos y vídeos).

Una sola lista con identificadores estables (nunca la ruta recortada) para el panel «Archivos», la
pestaña de exploración, los botones y el teclado. Orden natural (CAM2 antes que CAM10), filtros
combinables, estado de revisión y favoritos, y lectura/escritura de listas en JSON versionado con
rutas relativas cuando es posible. No toca nunca los archivos: «Quitar de la lista» no borra nada."""
from __future__ import annotations

import itertools
import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, Signal

from .. import media

SCHEMA = 1
STATUSES = {"sin_revisar": "Sin revisar", "pendiente": "Pendiente", "revisado": "Revisado",
            "relevante": "Relevante", "accidente": "Accidente", "complementario": "Complementario"}
FILTERS = {"todos": "Todos", "videos": "Vídeos", "fotos": "Fotos", "favoritos": "Favoritos",
           "pendientes": "Pendientes", "revisados": "Revisados", "marcadores": "Con marcadores",
           "sin_revisar": "Sin revisar", "relevantes": "Relevantes"}
_IDS = itertools.count(1)
# carpetas que nunca se recorren: ocultas, temporales del propio visor y papeleras
SKIP_DIRS = {"$recycle.bin", "system volume information", ".trashes", ".spotlight-v100", ".fseventsd",
             "__pycache__", "node_modules"}


def natural_key(name: str):
    return [int(t) if t.isdigit() else t.casefold() for t in re.split(r"(\d+)", name)]


@dataclass(eq=False)
class MediaEntry:
    path: str
    id: int = field(default_factory=lambda: next(_IDS))
    favorite: bool = False
    status: str = "sin_revisar"
    markers: int = 0  # marcadores temporales (F5)
    note: str = ""
    last_pos: float | None = None  # última posición vista (s), para volver a ella
    meta: dict = field(default_factory=dict)  # duración, dimensiones, cámara… (solo si se conocen)
    missing: bool = False

    # nombre, tipo y claves de orden se calculan UNA vez por ruta (auditoría de rendimiento 0.11.0: ordenar
    # 5.000 filas recalculaba la clave natural con expresiones regulares en cada comparación)
    def _c(self):
        c = self.__dict__.get("_cache")
        if c is None or c[0] != self.path:
            pp = Path(self.path)
            nk = natural_key(pp.name)
            c = (self.path, pp.name, "foto" if media.is_image(self.path) else "video", nk,
                 (natural_key(str(pp.parent)), nk))
            self.__dict__["_cache"] = c
        return c

    @property
    def name(self) -> str:
        return self._c()[1]

    @property
    def kind(self) -> str:
        return self._c()[2]

    @property
    def name_key(self):
        return self._c()[3]

    @property
    def sort_key(self):
        """Carpeta y nombre en orden natural (el orden de la lista)."""
        return self._c()[4]

    def refresh_stat(self) -> None:
        try:
            st = os.stat(self.path)
            self.meta["size"] = st.st_size
            self.meta["mtime"] = st.st_mtime
            self.missing = False
        except OSError:
            self.missing = True


COLUMNS = ["Nombre", "Tipo", "Duración", "Tamaño", "Fecha del sistema", "Estado"]


class MediaListModel(QAbstractTableModel):
    IdRole = Qt.UserRole + 1
    EntryRole = Qt.UserRole + 2
    SortRole = Qt.UserRole + 3
    changedEntries = Signal()
    classified = Signal(object)  # MediaEntry: cambió favorito, estado o nota (se guarda en el caso)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.entries: list[MediaEntry] = []
        self._by_id: dict[int, MediaEntry] = {}
        self._by_path: dict[str, MediaEntry] = {}
        self.manual_order = False  # True: el orden lo eligió el usuario (selección múltiple o reordenar)
        self.root: str | None = None
        self.thumb_provider: Callable[[MediaEntry], object] | None = None
        self.icon_provider: Callable[[MediaEntry], object] | None = None
        self.classify_hook: Callable[[MediaEntry], None] | None = None

    # ------------------------------------------------------------------ Qt
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.entries)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return COLUMNS[section]
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        e = self.entries[index.row()]
        c = index.column()
        if role == self.IdRole:
            return e.id
        if role == self.EntryRole:
            return e
        if role == self.SortRole:
            return _sort_value(e, c) if not self.manual_order else index.row()
        if role == Qt.DisplayRole:
            if c == 0:
                return ("★ " if e.favorite else "") + e.name + ("  ⚠ no disponible" if e.missing else "")
            if c == 1:
                return "Foto" if e.kind == "foto" else "Vídeo"
            if c == 2:
                d = e.meta.get("duration")
                return media.human_time(d)[:-4] if d else ""
            if c == 3:
                return media.human_size(e.meta["size"]) if e.meta.get("size") else ""
            if c == 4:
                from datetime import datetime
                m = e.meta.get("mtime")
                return datetime.fromtimestamp(m).strftime("%Y-%m-%d %H:%M") if m else ""
            if c == 5:
                return STATUSES.get(e.status, "") + (f" · {e.markers} marc." if e.markers else "")
        if role == Qt.ToolTipRole:
            from .. import privacy
            bits = [privacy.shown(e.path), "Foto" if e.kind == "foto" else "Vídeo"]
            if e.missing:
                bits.append("⚠ El archivo no está disponible (¿unidad retirada?)")
            if c == 4:
                bits.append("Fecha de modificación según el sistema de archivos (no es la hora de grabación)")
            return "\n".join(bits)
        if role == Qt.DecorationRole and c == 0:
            if self.thumb_provider is not None:
                img = self.thumb_provider(e)
                if img is not None:
                    return img
            return self.icon_provider(e) if self.icon_provider else None
        if role == Qt.ForegroundRole and e.missing:
            from PySide6.QtGui import QColor
            return QColor(170, 120, 120)
        return None

    MIME = "application/x-visorpericial-ids"

    def flags(self, index):
        # siempre se puede arrastrar para cambiar el orden de reproducción (pasa la lista a orden manual)
        f = super().flags(index) | Qt.ItemIsDragEnabled
        return f if index.isValid() else f | Qt.ItemIsDropEnabled

    def supportedDragActions(self):
        return Qt.MoveAction

    def supportedDropActions(self):
        return Qt.MoveAction | Qt.CopyAction

    def mimeTypes(self):
        return [self.MIME, "text/uri-list"]

    def mimeData(self, indexes):
        from PySide6.QtCore import QMimeData
        ids, seen = [], set()
        for ix in indexes:
            if ix.isValid() and 0 <= ix.row() < len(self.entries):
                eid = self.entries[ix.row()].id
                if eid not in seen:
                    seen.add(eid)
                    ids.append(eid)
        md = QMimeData()
        md.setData(self.MIME, ",".join(map(str, ids)).encode())
        return md

    def set_order(self, ids: list[int]) -> bool:
        """Nuevo orden manual completo (ids de todas las entradas; las que falten van al final en su orden)."""
        known = [self._by_id[i] for i in ids if i in self._by_id]
        seen = {e.id for e in known}
        new = known + [e for e in self.entries if e.id not in seen]
        if [e.id for e in new] == [e.id for e in self.entries] and self.manual_order:
            return False
        self.manual_order = True
        self.beginResetModel()
        self.entries = new
        self._rows = None
        self.endResetModel()
        self.changedEntries.emit()
        return True

    def restore_entries(self, entries: list) -> None:
        """Vuelve a poner en la lista entradas quitadas (deshacer), con sus mismos datos."""
        back = [e for e in entries if e.id not in self._by_id and e.path not in self._by_path]
        if not back:
            return
        self.beginInsertRows(QModelIndex(), len(self.entries), len(self.entries) + len(back) - 1)
        for e in back:
            self.entries.append(e)
            self._by_id[e.id] = e
            self._by_path[e.path] = e
        self._rows = None
        self.endInsertRows()
        self.changedEntries.emit()

    # ------------------------------------------------------------------ altas y bajas
    def add_paths(self, paths: list[str], manual: bool | None = None) -> list[MediaEntry]:
        """Añade por lotes (sin repetir rutas). Devuelve las entradas nuevas o ya existentes, en orden."""
        out, new = [], []
        for p in paths:
            ap = os.path.abspath(p)
            e = self._by_path.get(ap)
            if e is None:
                e = MediaEntry(ap)
                hint = _STAT_HINT.pop(p, None) or _STAT_HINT.pop(ap, None)
                if hint is not None:  # tamaño y fecha ya leídos al explorar, fuera de la interfaz (R-05)
                    e.meta["size"], e.meta["mtime"] = hint
                    e.missing = False
                else:
                    e.refresh_stat()
                if self.classify_hook is not None:
                    self.classify_hook(e)  # clasificación guardada en el caso (favorito, estado, nota)
                new.append(e)
                self._by_path[ap] = e
                self._by_id[e.id] = e
            out.append(e)
        if manual is not None:
            was = self.manual_order
            self.manual_order = manual
            if was and not manual:
                self.resort()
        if new:
            if not self.manual_order:
                # inserción en su sitio por orden natural (la vista también ordena, pero así «siguiente»
                # funciona igual aunque no haya vista)
                # las existentes ya están en orden natural: solo se ordenan las nuevas y se intercalan (lineal),
                # en vez de reordenar toda la lista en cada lote de una carpeta grande
                self._insert_sorted(new)
            else:
                n = len(self.entries)
                self.beginInsertRows(QModelIndex(), n, n + len(new) - 1)
                self.entries += new
                self.endInsertRows()
            self.changedEntries.emit()
        return out

    def resort(self):
        """La lista vuelve al orden natural (la lista interna, no solo la vista)."""
        self.layoutAboutToBeChanged.emit()
        self.entries.sort(key=lambda e: e.sort_key)
        self._rows = None
        self.layoutChanged.emit()

    def _insert_sorted(self, new: list[MediaEntry]):
        """Intercala las nuevas (ya ordenadas aquí) en su sitio con inserciones por tramos, sin reiniciar el
        modelo: las vistas y el filtro solo procesan lo nuevo. Si las nuevas van todas al final (lo normal al leer
        una carpeta por lotes ordenados), es una sola inserción."""
        import bisect
        new.sort(key=lambda e: e.sort_key)
        keys = [e.sort_key for e in self.entries]
        runs: list[tuple[int, list[MediaEntry]]] = []  # (posición en la lista ACTUAL, tramo)
        for e in new:
            pos = bisect.bisect_right(keys, e.sort_key)
            if runs and runs[-1][0] == pos:
                runs[-1][1].append(e)
            else:
                runs.append((pos, [e]))
        if len(runs) > 64:  # muy intercaladas: un reinicio sale más barato que cientos de avisos
            import heapq
            allv = list(heapq.merge(self.entries, new, key=lambda e: e.sort_key))
            self.beginResetModel()
            self.entries = allv
            self.endResetModel()
            return
        shift = 0
        for pos, run in runs:
            at = pos + shift
            self.beginInsertRows(QModelIndex(), at, at + len(run) - 1)
            self.entries[at:at] = run
            self.endInsertRows()
            shift += len(run)

    def remove_ids(self, ids: set[int]) -> int:
        """Quita de la LISTA (nunca del disco). Por tramos contiguos, de abajo arriba, sin reiniciar el modelo:
        la selección y las miniaturas del resto se conservan y quitar una fila no rehace la vista entera."""
        rows = sorted((self.row_of(i) for i in ids if i in self._by_id), reverse=True)
        rows = [r for r in rows if r >= 0]
        if not rows:
            return 0
        if len(rows) > 2000:
            keep = [e for e in self.entries if e.id not in ids]
            self.beginResetModel()
            for e in self.entries:
                if e.id in ids:
                    self._by_id.pop(e.id, None)
                    self._by_path.pop(e.path, None)
            self.entries = keep
            self.endResetModel()
        else:
            i = 0
            while i < len(rows):
                hi = lo = rows[i]
                while i + 1 < len(rows) and rows[i + 1] == lo - 1:
                    i += 1
                    lo = rows[i]
                self.beginRemoveRows(QModelIndex(), lo, hi)
                for e in self.entries[lo:hi + 1]:
                    self._by_id.pop(e.id, None)
                    self._by_path.pop(e.path, None)
                del self.entries[lo:hi + 1]
                self.endRemoveRows()
                i += 1
        self._rows = None
        self.changedEntries.emit()
        return len(rows)

    def clear(self):
        self.beginResetModel()
        self.entries, self._by_id, self._by_path = [], {}, {}
        self.root = None
        self.manual_order = False
        self.endResetModel()
        self.changedEntries.emit()

    def move(self, eid: int, delta: int) -> bool:
        """Reordenar a mano (pasa la lista a orden manual)."""
        e = self._by_id.get(eid)
        if e is None:
            return False
        i = self.entries.index(e)
        j = max(0, min(len(self.entries) - 1, i + delta))
        if i == j:
            return False
        self.manual_order = True
        self.beginResetModel()
        self.entries.insert(j, self.entries.pop(i))
        self.endResetModel()
        self.changedEntries.emit()
        return True

    # ------------------------------------------------------------------ consulta y cambios
    def by_id(self, eid: int) -> MediaEntry | None:
        return self._by_id.get(eid)

    def by_path(self, path: str | None) -> MediaEntry | None:
        return self._by_path.get(os.path.abspath(path)) if path else None

    def row_of(self, eid: int) -> int:
        """Fila de una entrada en O(1) (caché que se comprueba a sí misma y se rehace si la lista cambió)."""
        e = self._by_id.get(eid)
        if e is None:
            return -1
        rows = getattr(self, "_rows", None)
        r = rows.get(eid) if rows is not None else None
        if r is None or r >= len(self.entries) or self.entries[r] is not e:
            self._rows = {x.id: i for i, x in enumerate(self.entries)}
            r = self._rows.get(eid, -1)
        return r

    def touch(self, e: MediaEntry):
        r = self.row_of(e.id)
        if r >= 0:
            self.dataChanged.emit(self.index(r, 0), self.index(r, len(COLUMNS) - 1))
            self.changedEntries.emit()

    def relocate(self, e: MediaEntry, new_path: str) -> bool:
        """El archivo se encontró en otro sitio (unidad con otra letra, carpeta movida)."""
        ap = os.path.abspath(new_path)
        if not os.path.isfile(ap) or (ap in self._by_path and self._by_path[ap] is not e):
            return False
        self._by_path.pop(e.path, None)
        e.path = ap
        self._by_path[ap] = e
        e.refresh_stat()
        self.touch(e)
        return True

    def set_favorite(self, e: MediaEntry, on: bool):
        e.favorite = on
        self.touch(e)
        self.classified.emit(e)

    def set_status(self, e: MediaEntry, status: str):
        if status in STATUSES:
            e.status = status
            self.touch(e)
            self.classified.emit(e)

    # ------------------------------------------------------------------ guardar y abrir listas
    def to_json(self, dest: str | None = None, selected: int | None = None, filters: dict | None = None) -> dict:
        base = Path(dest).parent if dest else None

        def rel(p: str) -> str | None:
            if base is None:
                return None
            try:
                return Path(os.path.relpath(p, base)).as_posix()
            except ValueError:
                return None
        sel = self.by_id(selected) if selected else None
        return {"schema": SCHEMA, "programa": "Visor Pericial", "raiz": self.root, "orden_manual": self.manual_order,
                "filtros": filters or {}, "seleccion": sel.path if sel else None,
                "entradas": [{"ruta": e.path, "relativa": rel(e.path), "favorito": e.favorite, "estado": e.status,
                              "marcadores": e.markers, "nota": e.note, "ultima_posicion": e.last_pos}
                             for e in self.entries]}

    def save(self, dest: str, selected: int | None = None, filters: dict | None = None) -> None:
        data = self.to_json(dest, selected, filters)
        d = Path(dest)
        fd, tmp = tempfile.mkstemp(dir=d.parent, prefix=".lista_", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, d)

    def load(self, src: str) -> tuple[str | None, dict, list[str]]:
        """Lee una lista guardada (solo datos: no ejecuta nada). Devuelve la selección, los filtros y
        los avisos (entradas que no se encuentran, se conservan marcadas como no disponibles)."""
        data = json.loads(Path(src).read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("entradas"), list):
            raise ValueError("No es una lista de Visor Pericial")
        schema = int(data.get("schema", 0) or 0)
        if schema > SCHEMA:
            raise ValueError(f"La lista es de una versión más nueva del programa (esquema {schema})")
        base = Path(src).parent
        # 1) Se valida y se resuelve TODO en una estructura aparte; la lista actual no se toca hasta el final,
        #    así una lista dañada nunca deja la lista vacía o a medias.
        try:
            parsed, mapping = [], {}
            for it in data["entradas"]:
                if not isinstance(it, dict):
                    continue
                orig = str(it.get("ruta") or "")
                p = orig
                rel = it.get("relativa")
                if (not p or not os.path.exists(p)) and isinstance(rel, str) and rel:
                    cand = os.path.normpath(base / rel)
                    if os.path.exists(cand):
                        p = cand
                if not p:
                    continue
                if orig:
                    mapping[orig] = p
                st = it.get("estado")
                lp = it.get("ultima_posicion")
                parsed.append((p, {"favorite": bool(it.get("favorito")),
                                   "status": st if st in STATUSES else "sin_revisar",
                                   "markers": int(it.get("marcadores") or 0),
                                   "note": str(it.get("nota") or ""),
                                   "last_pos": float(lp) if isinstance(lp, (int, float)) and not
                                   isinstance(lp, bool) else None}))
            filt = data.get("filtros") or {}
            if not isinstance(filt, dict):
                filt = {}
            sel = data.get("seleccion")
            sel = mapping.get(sel, sel) if isinstance(sel, str) else None  # la selección, con la misma reubicación
            root = data.get("raiz") if isinstance(data.get("raiz"), str) else None
        except (TypeError, ValueError, OverflowError) as e:
            raise ValueError(f"La lista tiene entradas no válidas ({e}); no se ha cambiado la lista actual") from e
        # 2) Solo ahora se sustituye la lista.
        warn = []
        self.clear()
        self.root = root
        entries = self.add_paths([p for p, _ in parsed], manual=bool(data.get("orden_manual")))
        for e, (_p, v) in zip(entries, parsed):
            e.favorite, e.status, e.markers, e.note, e.last_pos = (v["favorite"], v["status"], v["markers"],
                                                                   v["note"], v["last_pos"])
            if e.missing:
                warn.append(e.path)
        if entries:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.entries) - 1, len(COLUMNS) - 1))
        return sel, filt, warn


def _sort_value(e: MediaEntry, c: int):
    if c == 0:
        return e.name_key
    if c == 1:
        return e.kind
    if c == 2:
        return e.meta.get("duration") or 0
    if c == 3:
        return e.meta.get("size") or 0
    if c == 4:
        return e.meta.get("mtime") or 0
    return e.status


class MediaFilterProxy(QSortFilterProxyModel):
    """Búsqueda por nombre + filtro por tipo/estado. Un dato desconocido no excluye el archivo."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.text = ""
        self.kind = "todos"
        self.ext = ""
        self.pinned_id: int | None = None  # el archivo visible se muestra aunque el filtro lo oculte (si se pide)
        self.setSortRole(MediaListModel.SortRole)
        self.setDynamicSortFilter(True)

    def set_text(self, t: str):
        self.text = t.strip().casefold()
        self.invalidate()

    def set_kind(self, k: str):
        self.kind = k if k in FILTERS else "todos"
        self.invalidate()

    def set_ext(self, ext: str):
        self.ext = ext.strip().lower().lstrip(".")
        self.invalidate()

    def accepts(self, e: MediaEntry) -> bool:
        if self.text and self.text not in e.name.casefold():
            return False
        if self.ext and Path(e.path).suffix.lower().lstrip(".") != self.ext:
            return False
        k = self.kind
        if k == "videos" and e.kind != "video":
            return False
        if k == "fotos" and e.kind != "foto":
            return False
        if k == "favoritos" and not e.favorite:
            return False
        if k == "pendientes" and e.status != "pendiente":
            return False
        if k == "revisados" and e.status != "revisado":
            return False
        if k == "sin_revisar" and e.status != "sin_revisar":
            return False
        if k == "relevantes" and e.status not in ("relevante", "accidente"):
            return False
        if k == "marcadores" and not e.markers:
            return False
        return True

    def filterAcceptsRow(self, row, parent):
        m = self.sourceModel()
        e = m.entries[row]
        if self.pinned_id is not None and e.id == self.pinned_id:
            return True
        return self.accepts(e)

    def lessThan(self, a, b):
        m = self.sourceModel()
        if m.manual_order:
            return a.row() < b.row()
        # directamente sobre las entradas (sin pasar por QVariant en cada comparación) y con claves ya calculadas
        ea, eb = m.entries[a.row()], m.entries[b.row()]
        c = a.column()
        ka, kb = _sort_value(ea, c), _sort_value(eb, c)
        if ka == kb:
            return ea.sort_key < eb.sort_key  # desempate estable: carpeta y nombre naturales
        try:
            return ka < kb
        except TypeError:
            return str(ka) < str(kb)

    # ---- orden visible (para «siguiente», «anterior», «primero», «último» y «X de Y»)
    def visible_entries(self) -> list[MediaEntry]:
        m = self.sourceModel()
        return [m.entries[self.mapToSource(self.index(r, 0)).row()] for r in range(self.rowCount())]


# ---------------------------------------------------------------- exploración de carpetas
# Tamaño y fecha leídos al explorar (hilo aparte): al añadir a la lista no se vuelve a leer el disco en el
# hilo de la interfaz, que con carpetas de red o USB lentas la congelaba (auditoría 0.11.1, R-05)
_STAT_HINT: dict[str, tuple[int, float]] = {}

def scan(folder: str, recursive: bool = False, on_batch: Callable[[list[str]], None] | None = None,
         cancelled: Callable[[], bool] | None = None, batch: int = 200, skip_prefixes=("visorpericial_",)) -> dict:
    """Recorre una carpeta buscando fotos y vídeos. Evita ciclos de enlaces, carpetas ocultas, las
    temporales propias del visor y las de sistema. Los errores de acceso se cuentan y se siguen."""
    found, errors, skipped = 0, [], 0
    seen_dirs: set[str] = set()
    buf: list[str] = []
    stack = [folder]
    while stack:
        if cancelled and cancelled():
            break
        d = stack.pop(0)
        try:
            real = os.path.realpath(d)
        except OSError:
            real = d
        if real in seen_dirs:
            skipped += 1
            continue
        seen_dirs.add(real)
        try:
            with os.scandir(d) as it:
                items = sorted(it, key=lambda x: natural_key(x.name))
        except OSError as e:
            errors.append(f"{d}: {e.strerror or e}")
            continue
        subdirs = []
        for x in items:
            if cancelled and cancelled():  # también dentro de una carpeta enorme
                return {"found": found, "errors": errors, "skipped_loops": skipped, "paths": [], "cancelled": True}
            n = x.name
            if n.startswith(".") or n.startswith("~$"):
                continue
            try:
                if x.is_dir(follow_symlinks=True):
                    if recursive and n.casefold() not in SKIP_DIRS and not n.startswith(skip_prefixes) \
                            and ".en_curso" not in n:
                        subdirs.append(x.path)
                    continue
                if x.is_file(follow_symlinks=True) and media.is_media(x.path):
                    try:
                        st = x.stat()  # aquí, en el hilo de exploración (en Windows no cuesta nada)
                        if len(_STAT_HINT) < 200000:
                            _STAT_HINT[x.path] = (st.st_size, st.st_mtime)
                    except OSError:
                        pass
                    buf.append(x.path)
                    found += 1
                    if on_batch and len(buf) >= batch:
                        on_batch(buf)
                        buf = []
            except OSError as e:
                errors.append(f"{x.path}: {e.strerror or e}")
        stack[0:0] = subdirs  # en profundidad, respetando el orden natural
    if on_batch and buf and not (cancelled and cancelled()):
        on_batch(buf)
        buf = []
    return {"found": found, "errors": errors, "skipped_loops": skipped, "paths": buf}
