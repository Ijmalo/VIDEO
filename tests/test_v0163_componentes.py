"""Versión 0.16.3: FFmpeg, libmpv, ExifTool y las bibliotecas de Python llevan versión fija y huella comprobada."""
import hashlib
import importlib.util
import io
import json
import re
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("componentes", ROOT / "scripts" / "componentes.py")
comp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(comp)
GOOD = b"el de siempre"


@pytest.fixture()
def listed(tmp_path, monkeypatch):
    f = tmp_path / "componentes.json"
    f.write_text(json.dumps({"windows": {"x": {"archivo": "x.zip", "version": "1", "url": "https://ejemplo.org/x.zip",
                                               "sha256": hashlib.sha256(GOOD).hexdigest()}},
                             "macos": {"todo": {"archivo": "m.tar.gz", "version": "", "url": "", "sha256": ""}}}))
    monkeypatch.setattr(comp, "LIST", f)
    monkeypatch.setattr(comp.time, "sleep", lambda s: None)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    return tmp_path


def serve(monkeypatch, page, own=None):
    """Red simulada: qué da la página del componente y qué hay en la copia propia. Devuelve las peticiones."""
    asked = []

    def answer(req, timeout=None):
        asked.append((req.get_method(), req.full_url))
        if "ejemplo.org" in req.full_url:
            if page is None:
                raise urllib.error.URLError("404")
            return io.BytesIO(page)
        if req.full_url.endswith("/tags/componentes"):
            assets = [{"name": n, "url": f"https://api.github.com/asset/{n}", "state": "uploaded"} for n in own or {}]
            return io.BytesIO(json.dumps({"assets": assets, "upload_url": "https://uploads.ejemplo/a{?name}"}).encode())
        if "/asset/" in req.full_url:
            return io.BytesIO(own[req.full_url.rsplit("/", 1)[1]])
        return io.BytesIO(b"{}")
    monkeypatch.setattr(comp, "_open", answer)
    return asked


def test_the_same_file_or_nothing(listed, monkeypatch):
    serve(monkeypatch, GOOD)
    assert comp.fetch("windows", "x", listed / "d").read_bytes() == GOOD
    serve(monkeypatch, b"otro distinto")
    with pytest.raises(SystemExit, match="huella no coincide"):
        comp.fetch("windows", "x", listed / "e")
    assert not (listed / "e" / "x.zip").exists()
    serve(monkeypatch, None)
    with pytest.raises(SystemExit, match="COMPONENTES.md"):
        comp.fetch("windows", "x", listed / "f")


def test_own_copy_first_and_saved_if_missing(listed, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    monkeypatch.setenv("GITHUB_REPOSITORY", "a/b")
    asked = serve(monkeypatch, None, {"x.zip": GOOD})
    assert comp.fetch("windows", "x", listed / "d").read_bytes() == GOOD
    assert not any("ejemplo.org" in u for _m, u in asked)
    asked = serve(monkeypatch, GOOD, {})
    assert comp.fetch("windows", "x", listed / "e")
    assert ("POST", "https://uploads.ejemplo/a?name=x.zip") in asked
    asked = serve(monkeypatch, GOOD, {"x.zip": b"estropeado"})
    assert comp.fetch("windows", "x", listed / "f").read_bytes() == GOOD


def test_mac_set_is_prepared_only_the_first_time(listed, monkeypatch):
    serve(monkeypatch, None)
    assert comp.fetch("macos", "todo", listed / "d") is None
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    monkeypatch.setenv("GITHUB_REPOSITORY", "a/b")
    serve(monkeypatch, None, {"m.tar.gz": GOOD})
    assert comp.fetch("macos", "todo", listed / "d").read_bytes() == GOOD


def test_key_is_not_sent_to_the_download_server():
    h = comp._NoAuthOnRedirect()
    req = urllib.request.Request("https://api.github.com/x", headers={"Authorization": "Bearer t"})
    assert h.redirect_request(req, None, 302, "", {}, "https://otro.ejemplo/x").get_header("Authorization") is None
    assert h.redirect_request(req, None, 302, "", {}, "https://api.github.com/y").get_header("Authorization")


def test_everything_has_a_fixed_version():
    real = json.loads((ROOT / "packaging" / "componentes.json").read_text(encoding="utf-8"))
    assert set(real["windows"]) == {"libmpv", "ffmpeg", "exiftool"}
    for c in real["windows"].values():
        assert re.fullmatch(r"[0-9a-f]{64}", c["sha256"]) and c["version"] and "latest" not in c["url"]
    assert set(real["macos"]) == {"todo", "exiftool"} and all(c["sha256"] for c in real["macos"].values())
    assert real["macos"]["exiftool"]["version"] == real["windows"]["exiftool"]["version"]
    pins = (ROOT / "packaging" / "versiones.txt").read_text(encoding="utf-8").lower()
    for line in (ROOT / "requirements.txt").read_text().split():
        assert re.search(rf"^{re.escape(re.split('[<>=,]', line)[0].lower())}==\d", pins, re.M), line
    ci = (ROOT / ".github" / "workflows" / "build.yml").read_text(encoding="utf-8")
    assert ci.count("pip install") == ci.count("-c packaging/versiones.txt") == 4
    assert "releases?per_page" not in (ROOT / "scripts" / "fetch_tools_windows.ps1").read_text(encoding="utf-8")


def test_mac_package_has_exiftool_where_it_is_looked_for(tmp_path, monkeypatch):
    """En el Mac iba dentro, pero en una subcarpeta en la que la aplicación no miraba."""
    from visorpericial import paths
    script = (ROOT / "scripts" / "fetch_tools_macos.sh").read_text(encoding="utf-8")
    assert 'cp -R "$WORK/exif/exiftool" "$WORK/exif/lib" "$DEST/exiftool/"' in script
    assert script.count("add_exiftool") == 3 and "brew --prefix exiftool" not in script
    (tmp_path / "exiftool").mkdir()
    (tmp_path / "exiftool" / "exiftool").write_text("")
    monkeypatch.setattr(paths, "tools_dirs", lambda: [tmp_path])
    monkeypatch.setattr(paths, "IS_WIN", False)
    assert paths.find_exiftool()[-1] == str(tmp_path / "exiftool" / "exiftool")
