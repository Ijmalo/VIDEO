"""F2: lista común de archivos (orden natural, filtros, navegación, listas guardadas, exploración)."""
import json
import os
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from visorpericial.library.media_list import MediaFilterProxy, MediaListModel, natural_key, scan


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _touch(p: Path, data=b"x"):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def _model(paths, manual=False):
    m = MediaListModel()
    m.add_paths([str(p) for p in paths], manual=manual)
    px = MediaFilterProxy()
    px.setSourceModel(m)
    px.sort(0)
    return m, px


def test_natural_order_cam2_before_cam10(app, tmp_path):
    files = [_touch(tmp_path / n) for n in ("CAM10.mp4", "CAM2.mp4", "cam1.MP4", "IMG_0002.jpg")]
    m, px = _model(files)
    names = [e.name for e in px.visible_entries()]
    assert names == ["cam1.MP4", "CAM2.mp4", "CAM10.mp4", "IMG_0002.jpg"]
    assert natural_key("CAM2") < natural_key("CAM10")


def test_manual_order_kept_and_no_duplicates(app, tmp_path):
    a, b, c = (_touch(tmp_path / n) for n in ("z.mp4", "a.jpg", "m.mov"))
    m, px = _model([a, b, c, a], manual=True)
    assert [e.name for e in px.visible_entries()] == ["z.mp4", "a.jpg", "m.mov"]
    e = m.by_path(str(c))
    assert m.move(e.id, -2)
    px.invalidate()
    assert [x.name for x in px.visible_entries()] == ["m.mov", "z.mp4", "a.jpg"]


def test_filters_and_unknown_data_not_excluded(app, tmp_path):
    files = [_touch(tmp_path / n) for n in ("v1.mp4", "f1.jpg", "v2.mkv", "f2.heic")]
    m, px = _model(files)
    px.set_kind("fotos")
    assert {e.name for e in px.visible_entries()} == {"f1.jpg", "f2.heic"}
    px.set_kind("videos")
    assert {e.name for e in px.visible_entries()} == {"v1.mp4", "v2.mkv"}
    # sin duración conocida el archivo sigue en la lista (dato desconocido ≠ excluido)
    assert all("duration" not in e.meta for e in px.visible_entries())
    px.set_kind("favoritos")
    assert px.visible_entries() == []
    m.set_favorite(m.by_path(str(files[0])), True)
    px.invalidate()
    assert [e.name for e in px.visible_entries()] == ["v1.mp4"]
    px.set_kind("todos")
    px.set_text("V2")
    assert [e.name for e in px.visible_entries()] == ["v2.mkv"]


def test_neighbor_skips_missing_without_loops(app, tmp_path):
    from visorpericial.library.panel import FilesPanel
    from visorpericial.services.scheduler import Scheduler
    from PySide6.QtCore import QSettings
    files = [_touch(tmp_path / f"CAM{k}.mp4") for k in range(1, 6)]
    st = QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat)
    panel = FilesPanel(Scheduler(), st)
    panel.add_paths([str(f) for f in files], manual=False)
    files[1].unlink()
    files[2].unlink()
    nxt = panel.neighbor(str(files[0]), 1)
    assert nxt is not None and nxt.name == "CAM4.mp4"  # salta los que ya no están
    for f in files:
        if f.exists():
            f.unlink()
    assert panel.neighbor(str(files[0]), 1) is None  # todos ausentes: no hay bucle
    assert panel.edge(True) is None


def test_save_and_load_list_relative(app, tmp_path):
    d = tmp_path / "caso"
    files = [_touch(d / "videos" / "CAM2.mp4"), _touch(d / "fotos" / "IMG 1.jpg")]
    m, _px = _model(files, manual=True)
    m.set_status(m.by_path(str(files[1])), "revisado")
    m.by_path(str(files[0])).last_pos = 12.5
    lst = d / "lista.json"
    m.save(str(lst), selected=m.by_path(str(files[1])).id, filters={"tipo": "todos"})
    data = json.loads(lst.read_text(encoding="utf-8"))
    assert data["schema"] == 1 and data["entradas"][0]["relativa"] == "videos/CAM2.mp4"
    # se mueve toda la carpeta: la lista sigue funcionando por las rutas relativas
    moved = tmp_path / "movido"
    os.rename(d, moved)
    m2 = MediaListModel()
    sel, filt, warn = m2.load(str(moved / "lista.json"))
    assert warn == [] and len(m2.entries) == 2 and m2.manual_order
    assert sel and Path(sel).name == "IMG 1.jpg"
    e = m2.entries[0]
    assert e.path == str(moved / "videos" / "CAM2.mp4") and e.last_pos == 12.5
    assert m2.entries[1].status == "revisado"


def test_load_rejects_non_lists(app, tmp_path):
    p = tmp_path / "x.json"
    p.write_text("[1,2]", encoding="utf-8")
    with pytest.raises(ValueError):
        MediaListModel().load(str(p))
    p.write_text(json.dumps({"schema": 99, "entradas": []}), encoding="utf-8")
    with pytest.raises(ValueError):
        MediaListModel().load(str(p))


def test_scan_skips_hidden_temp_and_loops(tmp_path):
    root = tmp_path / "r"
    _touch(root / "a.mp4")
    _touch(root / ".oculta" / "b.mp4")
    _touch(root / "visorpericial_tmp" / "c.png")
    _touch(root / "x.en_curso_1" / "d.png")
    _touch(root / "sub" / "e.jpg")
    _touch(root / "sub" / "notas.txt")
    try:
        os.symlink(root, root / "sub" / "bucle")
    except (OSError, NotImplementedError):
        pass
    got = []
    res = scan(str(root), recursive=True, on_batch=got.extend)
    names = sorted(Path(p).name for p in got)
    assert names == ["a.mp4", "e.jpg"]
    assert res["found"] == 2
    got2 = []
    scan(str(root), recursive=False, on_batch=got2.extend)
    assert [Path(p).name for p in got2] == ["a.mp4"]


def test_relocate_and_remove_never_deletes(app, tmp_path):
    a = _touch(tmp_path / "a.mp4")
    m, _ = _model([a])
    e = m.entries[0]
    b = _touch(tmp_path / "otro" / "a.mp4")
    assert m.relocate(e, str(b)) and e.path == str(b)
    m.remove_ids({e.id})
    assert m.entries == [] and a.exists() and b.exists()
