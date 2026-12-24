"""Versión 0.16.0: fotos RAW de GoPro (.GPR), services/vc5.py.

`datos/hero7_recorte.GPR` es un recorte de 500 × 388 de una foto de muestra de GoPro (github.com/gopro/gpr, licencia
MIT/Apache 2.0) comprimido con su programa, gpr_tools. La huella es la de los valores del sensor que saca ese programa."""
import hashlib
import io
from pathlib import Path

import numpy as np
import pytest

from visorpericial import operations as ops
from visorpericial.services import vc5

GPR = Path(__file__).parent / "datos" / "hero7_recorte.GPR"
SENSOR = "8e2ad090d0967a1f336ec2d0339a509251e92908f2142c222141faad8e579811"


def test_same_values_as_the_gopro_program():
    rawpy = pytest.importorskip("rawpy")
    assert vc5.is_vc5(str(GPR))
    with rawpy.imread(io.BytesIO(vc5.to_dng(str(GPR)))) as raw:
        assert raw.raw_image.shape == (388, 500)
        assert hashlib.sha256(raw.raw_image.astype("<u2").tobytes()).hexdigest() == SENSOR


def test_opens_and_converts_like_any_photo(tmp_path):
    pytest.importorskip("rawpy")
    before = GPR.read_bytes()
    img = ops.open_image(str(GPR))
    assert img.size == (500, 388) and "vp_aviso" not in img.info  # la foto revelada, no una vista previa
    assert np.asarray(img).std() > 5
    out = tmp_path / "foto.jpg"
    ops.convert_photo(str(GPR), out, 90)
    assert ops.open_image(str(out)).size == (500, 388)
    assert GPR.read_bytes() == before


def test_damaged_files_are_refused_not_shown_wrong(tmp_path):
    d = bytearray(GPR.read_bytes())
    cut = tmp_path / "cortado.GPR"
    cut.write_bytes(d[:len(d) // 2])
    with pytest.raises(vc5.NotVC5):
        vc5.to_dng(str(cut))
    with pytest.raises(RuntimeError):
        ops.open_image(str(cut))
    at = d.index(b"VC-5")
    d[at:at + 4] = b"XXXX"
    bad = tmp_path / "otro.GPR"
    bad.write_bytes(d)
    with pytest.raises(vc5.NotVC5):
        vc5.to_dng(str(bad))
    assert not vc5.is_vc5(__file__)
    (tmp_path / "vacio.GPR").write_bytes(b"")
    assert not vc5.is_vc5(str(tmp_path / "vacio.GPR"))
