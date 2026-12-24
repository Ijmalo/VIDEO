"""Fotos RAW de GoPro (.GPR), 0.16.0.

Un .GPR es un DNG con los datos del sensor comprimidos en VC-5 (SMPTE ST 2073), que LibRaw no sabe leer. Aquí se
descomprimen (`decode`) y se escribe un DNG corriente en memoria con las mismas etiquetas de color (`to_dng`), que LibRaw
revela como cualquier otro RAW. El resultado es idéntico, píxel a píxel, al del programa oficial de GoPro (gpr_tools); los
filtros y tablas siguen su código, publicado por GoPro con licencia MIT/Apache 2.0 (github.com/gopro/gpr)."""
from __future__ import annotations

import struct

import numpy as np

# tabla 17 de VC-5: (bits, código, repeticiones, valor)
_CODES = (
    (1, 0x0, 1, 0), (2, 0x2, 1, 1), (3, 0x7, 1, 2), (5, 0x19, 1, 3), (6, 0x30, 1, 4), (6, 0x36, 1, 5),
    (7, 0x6F, 1, 8), (7, 0x63, 1, 6), (7, 0x69, 12, 0), (7, 0x6B, 1, 7), (8, 0xD1, 20, 0), (8, 0xD4, 1, 9),
    (8, 0xDC, 1, 10), (9, 0x189, 1, 11), (9, 0x18A, 32, 0), (9, 0x1A0, 1, 12), (9, 0x1AB, 1, 13), (10, 0x377, 1, 18),
    (10, 0x310, 1, 14), (10, 0x316, 1, 15), (10, 0x343, 60, 0), (10, 0x354, 1, 16), (10, 0x375, 1, 17),
    (11, 0x623, 1, 19), (11, 0x684, 1, 20), (11, 0x685, 100, 0), (11, 0x6AB, 1, 21), (11, 0x6EC, 1, 22),
    (12, 0xDDB, 1, 29), (12, 0xC5C, 1, 24), (12, 0xC5E, 1, 25), (12, 0xC44, 1, 23), (12, 0xD55, 1, 26),
    (12, 0xDD1, 1, 27), (12, 0xDD3, 1, 28), (13, 0x1BB5, 1, 35), (13, 0x188B, 1, 30), (13, 0x18BB, 1, 31),
    (13, 0x18BF, 180, 0), (13, 0x1AA8, 1, 32), (13, 0x1BA0, 1, 33), (13, 0x1BA5, 320, 0), (13, 0x1BA4, 1, 34),
    (14, 0x3115, 1, 36), (14, 0x3175, 1, 37), (14, 0x317D, 1, 38), (14, 0x3553, 1, 39), (14, 0x3768, 1, 40),
    (15, 0x6E87, 1, 46), (15, 0x6ED3, 1, 47), (15, 0x62E8, 1, 42), (15, 0x62F8, 1, 43), (15, 0x6228, 1, 41),
    (15, 0x6AA4, 1, 44), (15, 0x6E85, 1, 45), (16, 0xC453, 1, 48), (16, 0xC5D3, 1, 49), (16, 0xC5F3, 1, 50),
    (16, 0xDDA4, 1, 53), (16, 0xDD08, 1, 51), (16, 0xDD0C, 1, 52), (17, 0x1BB4B, 1, 61), (17, 0x1BB4A, 1, 60),
    (17, 0x18BA5, 1, 55), (17, 0x18BE5, 1, 56), (17, 0x1AA95, 1, 57), (17, 0x1AA97, 1, 58), (17, 0x188A4, 1, 54),
    (17, 0x1BA13, 1, 59), (18, 0x31748, 1, 62), (18, 0x317C8, 1, 63), (18, 0x35528, 1, 64), (18, 0x3552C, 1, 65),
    (18, 0x37424, 1, 66), (18, 0x37434, 1, 67), (18, 0x37436, 1, 68), (19, 0x62294, 1, 69), (19, 0x62E92, 1, 70),
    (19, 0x62F92, 1, 71), (19, 0x6AA52, 1, 72), (19, 0x6AA5A, 1, 73), (19, 0x6E86A, 1, 75), (19, 0x6E86E, 1, 76),
    (19, 0x6E84A, 1, 74), (20, 0xC452A, 1, 77), (20, 0xC5D27, 1, 78), (20, 0xC5F26, 1, 79), (20, 0xD54A6, 1, 80),
    (20, 0xD54B6, 1, 81), (20, 0xDD096, 1, 82), (20, 0xDD0D6, 1, 83), (20, 0xDD0DE, 1, 84), (21, 0x188A56, 1, 85),
    (21, 0x18BA4D, 1, 86), (21, 0x18BE4E, 1, 87), (21, 0x18BE4F, 1, 88), (21, 0x1AA96E, 1, 89),
    (21, 0x1BA12E, 1, 90), (21, 0x1BA12F, 1, 91), (21, 0x1BA1AF, 1, 92), (21, 0x1BA1BF, 1, 93),
    (22, 0x37435D, 1, 99), (22, 0x37437D, 1, 100), (22, 0x317498, 1, 94), (22, 0x35529C, 1, 95),
    (22, 0x35529D, 1, 96), (22, 0x3552DE, 1, 97), (22, 0x3552DF, 1, 98), (23, 0x62E933, 1, 102),
    (23, 0x62295D, 1, 101), (23, 0x6AA53D, 1, 103), (23, 0x6AA53F, 1, 105), (23, 0x6AA53E, 1, 104),
    (23, 0x6E86B9, 1, 106), (23, 0x6E86F8, 1, 107), (24, 0xD54A79, 1, 111), (24, 0xC5D265, 1, 109),
    (24, 0xC452B8, 1, 108), (24, 0xDD0D71, 1, 113), (24, 0xD54A78, 1, 110), (24, 0xDD0D70, 1, 112),
    (24, 0xDD0DF2, 1, 114), (24, 0xDD0DF3, 1, 115), (25, 0x188A5F6, 1, 225), (25, 0x188A5F5, 1, 189),
    (25, 0x188A5F4, 1, 188), (25, 0x188A5F3, 1, 203), (25, 0x188A5F2, 1, 202), (25, 0x188A5F1, 1, 197),
    (25, 0x188A5F0, 1, 207), (25, 0x188A5EF, 1, 169), (25, 0x188A5EE, 1, 223), (25, 0x188A5ED, 1, 159),
    (25, 0x188A5AA, 1, 235), (25, 0x188A5E3, 1, 152), (25, 0x188A5DF, 1, 192), (25, 0x188A589, 1, 179),
    (25, 0x188A5DD, 1, 201), (25, 0x188A578, 1, 172), (25, 0x188A5E0, 1, 149), (25, 0x188A588, 1, 178),
    (25, 0x188A5D6, 1, 120), (25, 0x188A5DB, 1, 219), (25, 0x188A5E1, 1, 150), (25, 0x188A587, 1, 127),
    (25, 0x188A59A, 1, 211), (25, 0x188A5C4, 1, 125), (25, 0x188A5EC, 1, 158), (25, 0x188A586, 1, 247),
    (25, 0x188A573, 1, 238), (25, 0x188A59C, 1, 163), (25, 0x188A5C8, 1, 228), (25, 0x188A5FB, 1, 183),
    (25, 0x188A5A1, 1, 217), (25, 0x188A5EB, 1, 168), (25, 0x188A5A8, 1, 122), (25, 0x188A584, 1, 128),
    (25, 0x188A5D2, 1, 249), (25, 0x188A599, 1, 187), (25, 0x188A598, 1, 186), (25, 0x188A583, 1, 136),
    (25, 0x18BA4C9, 1, 181), (25, 0x188A5D0, 1, 255), (25, 0x188A594, 1, 230), (25, 0x188A582, 1, 135),
    (25, 0x188A5CB, 1, 233), (25, 0x188A5D8, 1, 222), (25, 0x188A5E7, 1, 145), (25, 0x188A581, 1, 134),
    (25, 0x188A5EA, 1, 167), (25, 0x188A5A9, 1, 248), (25, 0x188A5A6, 1, 209), (25, 0x188A580, 1, 243),
    (25, 0x188A5A0, 1, 216), (25, 0x188A59D, 1, 164), (25, 0x188A5C3, 1, 140), (25, 0x188A57F, 1, 157),
    (25, 0x188A5C0, 1, 239), (25, 0x188A5DE, 1, 191), (25, 0x188A5D4, 1, 251), (25, 0x188A57E, 1, 156),
    (25, 0x188A5C2, 1, 139), (25, 0x188A592, 1, 242), (25, 0x188A5CD, 1, 133), (25, 0x188A57D, 1, 162),
    (25, 0x188A5A3, 1, 213), (25, 0x188A5E8, 1, 165), (25, 0x188A5A2, 1, 212), (25, 0x188A57C, 1, 227),
    (25, 0x188A58E, 1, 198), (25, 0x188A5B3, 1, 236), (25, 0x188A5B2, 1, 234), (25, 0x188A5B1, 1, 117),
    (25, 0x188A5B0, 1, 215), (25, 0x188A5AF, 1, 124), (25, 0x188A5AE, 1, 123), (25, 0x188A5AD, 1, 254),
    (25, 0x188A5AC, 1, 253), (25, 0x188A5AB, 1, 148), (25, 0x188A5DA, 1, 218), (25, 0x188A5E4, 1, 146),
    (25, 0x188A5E5, 1, 147), (25, 0x188A5D9, 1, 224), (25, 0x188A5B5, 1, 143), (25, 0x188A5BC, 1, 184),
    (25, 0x188A5BD, 1, 185), (25, 0x188A5E9, 1, 166), (25, 0x188A5CC, 1, 132), (25, 0x188A585, 1, 129),
    (25, 0x188A5D3, 1, 250), (25, 0x188A5E2, 1, 151), (25, 0x188A595, 1, 119), (25, 0x188A596, 1, 193),
    (25, 0x188A5B8, 1, 176), (25, 0x188A590, 1, 245), (25, 0x188A5C9, 1, 229), (25, 0x188A5A4, 1, 206),
    (25, 0x188A5E6, 1, 144), (25, 0x188A5A5, 1, 208), (25, 0x188A5CE, 1, 137), (25, 0x188A5BF, 1, 241),
    (25, 0x188A572, 1, 237), (25, 0x188A59B, 1, 190), (25, 0x188A5BE, 1, 240), (25, 0x188A5C7, 1, 131),
    (25, 0x188A5CA, 1, 232), (25, 0x188A5D5, 1, 252), (25, 0x188A57B, 1, 171), (25, 0x188A58D, 1, 205),
    (25, 0x188A58C, 1, 204), (25, 0x188A58B, 1, 118), (25, 0x188A58A, 1, 214), (25, 0x18BA4C8, 1, 180),
    (25, 0x188A5C5, 1, 126), (25, 0x188A5FA, 1, 182), (25, 0x188A5BB, 1, 175), (25, 0x188A5C1, 1, 141),
    (25, 0x188A5CF, 1, 138), (25, 0x188A5B9, 1, 177), (25, 0x188A5B6, 1, 153), (25, 0x188A597, 1, 194),
    (25, 0x188A5FE, 1, 160), (25, 0x188A5D7, 1, 121), (25, 0x188A5BA, 1, 174), (25, 0x188A591, 1, 246),
    (25, 0x188A5C6, 1, 130), (25, 0x188A5DC, 1, 200), (25, 0x188A57A, 1, 170), (25, 0x188A59F, 1, 221),
    (25, 0x188A5F9, 1, 196), (25, 0x188A5B4, 1, 142), (25, 0x188A5A7, 1, 210), (25, 0x188A58F, 1, 199),
    (25, 0x188A5FD, 1, 155), (25, 0x188A5B7, 1, 154), (25, 0x188A593, 1, 244), (25, 0x188A59E, 1, 220),
    (25, 0x188A5F8, 1, 195), (25, 0x188A5FF, 1, 161), (25, 0x188A5FC, 1, 231), (25, 0x188A579, 1, 173),
    (25, 0x188A5F7, 1, 226), (26, 0x3114BA2, 1, 116), (26, 0x3114BA3, 0, 1))
_MARK = 0x56432D35          # «VC-5»


class NotVC5(RuntimeError):
    pass


def _tables():
    """Los códigos, puestos por orden de su valor alineado a 26 bits: el que toca es el mayor que no pasa de lo leído."""
    codes = sorted((code << (26 - size), size, count, value) for size, code, count, value in _CODES)
    start = np.array([c[0] for c in codes], np.uint32)
    signed = np.array([c[3] != 0 and c[2] != 0 for c in codes])
    size = np.array([c[1] for c in codes], np.int64) + signed   # un valor distinto de cero lleva detrás su signo
    return start, size, np.array([c[2] for c in codes], np.int64), np.array([c[3] for c in codes], np.int32), signed


_START, _SIZE, _COUNT, _VALUE, _SIGNED = _tables()
_SHORT = 14
_FIRST = np.searchsorted(_START, np.arange(1 << _SHORT, dtype=np.uint32) << (26 - _SHORT), "right") - 1
_SURE = _SIZE[_FIRST] <= _SHORT


def _runs(data: bytes, total: int) -> np.ndarray:
    """Los `total` coeficientes de una banda. Los códigos son de longitud variable: para no ir uno a uno se calcula en
    todas las posiciones a la vez dónde empezaría el siguiente, y de ahí se salta de 16 en 16."""
    raw = np.frombuffer(data + b"\0" * 16, np.uint8)
    n = len(data) * 8
    at = np.arange(len(data))
    word = (raw[at].astype(np.uint64) << 32) | (raw[at + 1].astype(np.uint64) << 24) | (raw[at + 2].astype(np.uint64) << 16) | \
        (raw[at + 3].astype(np.uint64) << 8) | raw[at + 4]
    window = ((word[:, None] >> np.arange(14, 6, -1, dtype=np.uint64)) & 0x3FFFFFF).astype(np.uint32).ravel()
    short = window >> (26 - _SHORT)
    code = _FIRST[short].astype(np.int32)
    long_ones = np.flatnonzero(~_SURE[short])
    if len(long_ones):
        code[long_ones] = np.searchsorted(_START, window[long_ones], "right") - 1
    step = np.append(np.minimum(np.arange(n) + _SIZE[code], n), n).astype(np.int32)
    jump = step
    for _ in range(4):
        jump = jump[jump]
    anchors, p = [], 0
    while p < n:
        anchors.append(p)
        p = int(jump[p])
    pos = np.empty((16, len(anchors)), np.int32)
    pos[0] = anchors
    for k in range(1, 16):
        pos[k] = step[pos[k - 1]]
    pos = pos.T.ravel()
    pos = pos[pos < n]
    used = code[pos]
    counts = _COUNT[used]
    upto = np.cumsum(counts)
    last = int(np.searchsorted(upto, total))
    if last >= len(upto) or upto[last] != total:
        raise NotVC5("los datos de la foto están incompletos o dañados")
    pos, used, counts = pos[:last + 1], used[:last + 1], counts[:last + 1]
    values = _VALUE[used]
    end = pos + _SIZE[used] - 1
    negative = _SIGNED[used] & (((raw[end >> 3] >> (7 - (end & 7))) & 1) == 1)
    return np.repeat(np.where(negative, -values, values), counts)


def _dequantize(band: np.ndarray, quant: int) -> np.ndarray:
    m = np.arange(256, dtype=np.int64)
    table = m + (m ** 3 * 768 / (255 ** 3)).astype(np.int64)
    out = table[np.abs(band)] * quant
    return np.clip(np.where(band < 0, -out, out), -32768, 32767).astype(np.int32)


def _merge(low: np.ndarray, high: np.ndarray, size: int, lo: int, hi: int, half: bool = True) -> np.ndarray:
    """Un paso de la transformada inversa (filtro 2/6) por filas: de dos mitades sale el doble de filas."""
    n = len(low)
    even = np.empty_like(low)
    odd = np.empty_like(low)
    d = (low[:-2] - low[2:] + 4) >> 3
    even[1:-1] = d + low[1:-1]
    odd[1:-1] = ((low[2:] - low[:-2] + 4) >> 3) + low[1:-1]
    even[0] = (11 * low[0] - 4 * low[1] + low[2] + 4) >> 3
    odd[0] = (5 * low[0] + 4 * low[1] - low[2] + 4) >> 3
    even[-1] = (5 * low[-1] + 4 * low[-2] - low[-3] + 4) >> 3
    odd[-1] = (11 * low[-1] - 4 * low[-2] + low[-3] + 4) >> 3
    even += high
    odd -= high
    out = np.empty((2 * n,) + low.shape[1:], np.int32)
    out[0::2] = np.clip(even >> 1 if half else even, lo, hi)
    out[1::2] = np.clip(odd >> 1 if half else odd, lo, hi)
    return out[:size]


def _inverse(ll, lh, hl, hh, width: int, height: int, prescale: int) -> np.ndarray:
    left = _merge(ll, hl, height, -32768, 32767)
    right = _merge(lh, hh, height, -32768, 32767)
    if prescale > 1:  # al codificar se dividió por cuatro: no se hace la última división y se dobla
        return _merge(left.T, right.T, width, -16384, 16383, half=False).T * 2
    return _merge(left.T, right.T, width, 0, 16383).T


def decode(data: bytes, workers: int = 4) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Los valores del sensor, lineales y de 14 bits, por colores: rojo, verde de su fila, verde de la fila azul y azul."""
    if len(data) < 16 or struct.unpack(">I", data[:4])[0] != _MARK:
        raise NotVC5("los datos de la foto no están en el formato VC-5 de GoPro")
    width = height = 0
    channels, subbands, precision, quant, channel, band_no, prescale = 4, 10, 16, 1, 0, 0, 0
    bands: dict[tuple[int, int], tuple] = {}
    i = 4
    while i + 4 <= len(data) and len(bands) < channels * subbands:
        tag, value = struct.unpack(">hH", data[i:i + 4])
        i += 4
        tag = abs(tag)
        if tag == 20:
            width = value
        elif tag == 21:
            height = value
        elif tag == 12:
            channels = value
        elif tag == 14:
            subbands = value
        elif tag == 35:
            precision = value
        elif tag == 53:
            quant = value
        elif tag == 62:
            channel = value
        elif tag == 48:
            band_no = value
        elif tag == 109:
            prescale = value
        elif tag & 0x6000:
            large = bool(tag & 0x2000)
            size = (value + ((tag & 0xFF) << 16 if large else 0)) * 4
            if tag & 0x6000 == 0x6000:
                bands[channel, band_no] = (data[i:i + size], precision, quant)
                band_no += 1
                if band_no == subbands:
                    channel, band_no = channel + 1, 0
                i += size
            elif not large:
                i += size
    if channels != 4 or subbands != 10 or len(bands) != 40 or not 16 <= width <= 20000 or not 16 <= height <= 20000:
        raise NotVC5("los datos de la foto están incompletos o tienen una variante que no se conoce")
    sizes = [(width // 2, height // 2)]
    for _ in range(3):
        sizes.append(((sizes[-1][0] + 1) // 2, (sizes[-1][1] + 1) // 2))

    def plane(ch: int) -> np.ndarray:
        w, h = sizes[3]
        raw, bits, _q = bands[ch, 0]
        if bits != 16 or len(raw) < w * h * 2:
            raise NotVC5("la foto usa una precisión que no se conoce")
        low = np.frombuffer(raw, ">u2", w * h).astype(np.int32).reshape(h, w)
        for level in (3, 2, 1):
            w, h = sizes[level]
            first = 1 + 3 * (3 - level)
            high = [_dequantize(_runs(bands[ch, first + k][0], w * h).reshape(h, w), bands[ch, first + k][2]) for k in range(3)]
            low = _inverse(low, *high, *sizes[level - 1], (prescale >> (14 - 2 * (level - 1))) & 3)
        return low

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=workers) as pool:
        gs, rg, bg, gd = pool.map(plane, range(4))
    rg, bg, gd = rg - 2048, bg - 2048, gd - 2048
    curve = np.minimum((65535 * (113.0 ** (np.arange(4096, dtype=np.float32) / np.float32(4095)).astype(np.float64) - 1) / 112
                        ).astype(np.float32), 65535).astype(np.uint16) >> 2
    return tuple(curve[np.clip(x, 0, 4095)] for x in (gs + 2 * rg, gs + gd, gs - gd, gs + 2 * bg))


# ---------------------------------------------------------------------- el DNG
_TYPES = {1: 1, 2: 1, 3: 2, 4: 4, 6: 1, 7: 1, 8: 2, 9: 4, 11: 4, 13: 4}  # las demás ocupan 8 bytes


def _directory(d, order: str, ifd: int) -> dict[int, tuple[int, int, int, int]]:
    """Etiquetas de un directorio: (tipo, cuántas, dónde está el valor, dónde está la entrada)."""
    out = {}
    for k in range(struct.unpack_from(order + "H", d, ifd)[0]):
        at = ifd + 2 + 12 * k
        tag, kind, count = struct.unpack_from(order + "HHI", d, at)
        size = _TYPES.get(kind, 8) * count
        out[tag] = (kind, count, at + 8 if size <= 4 else struct.unpack_from(order + "I", d, at + 8)[0], at)
    return out


def _value(d, order: str, tags: dict, tag: int, default=None):
    if tag not in tags:
        return default
    kind, count, at, _entry = tags[tag]
    return list(struct.unpack_from(f"{order}{count}{ {1: 'B', 3: 'H', 4: 'I', 13: 'I'}[kind] }", d, at))


def _raw_directory(d) -> tuple[str, dict]:
    """El directorio que lleva la imagen del sensor: el primero, o uno de los que cuelgan de él."""
    order = {b"II": "<", b"MM": ">"}.get(bytes(d[:2]))
    if not order or struct.unpack_from(order + "H", d, 2)[0] != 42:
        raise NotVC5("no es un archivo DNG")
    first = _directory(d, order, struct.unpack_from(order + "I", d, 4)[0])
    for tags in [first] + [_directory(d, order, x) for x in _value(d, order, first, 330, [])]:
        if _value(d, order, tags, 259) == [9]:
            return order, tags
    raise NotVC5("no lleva una imagen comprimida en VC-5")


def is_vc5(path: str) -> bool:
    """¿Es un DNG con la imagen comprimida en VC-5? (sin fiarse de la extensión)"""
    import mmap
    try:
        with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as d:
            return bool(_raw_directory(d))
    except (OSError, KeyError, ValueError, struct.error, NotVC5):
        return False


def to_dng(path: str) -> bytes:
    """El mismo DNG, con la imagen sin comprimir. El archivo original solo se lee."""
    with open(path, "rb") as f:
        d = bytearray(f.read())
    try:
        order, tags = _raw_directory(d)

        def value(tag: int, default=None) -> list[int]:
            return _value(d, order, tags, tag, default)
        where, size = (324, 325) if 324 in tags else (273, 279)
        offsets, sizes, pattern = value(where), value(size), value(33422, [0, 1, 1, 2])
        width, height = value(256)[0], value(257)[0]
        if len(offsets) != 1:
            raise NotVC5("la foto tiene una variante del formato que no se conoce")
        r, g1, g2, b = decode(bytes(d[offsets[0]:offsets[0] + sizes[0]]))
        cells = {(0, 1, 1, 2): (r, g1, g2, b), (1, 2, 0, 1): (g1, b, r, g2)}.get(tuple(pattern))
        if cells is None or (2 * r.shape[1], 2 * r.shape[0]) != (width, height):
            raise NotVC5("la foto tiene una disposición de colores que no se conoce")
        full = np.empty((height, width), order + "u2")
        full[0::2, 0::2], full[0::2, 1::2], full[1::2, 0::2], full[1::2, 1::2] = cells
        if len(d) % 2:
            d += b"\0"
        for tag, new in ((259, 1), (where, len(d)), (size, full.nbytes)):
            kind, _count, at, entry = tags[tag]
            if kind == 3 and new > 65535:  # una dirección no cabe en 16 bits: se cambia el tipo de la etiqueta
                struct.pack_into(order + "HII", d, entry + 2, 4, 1, new)
            else:
                struct.pack_into(order + {3: "H", 4: "I"}[kind], d, at, new)
    except (KeyError, TypeError, IndexError, struct.error) as e:
        raise NotVC5(f"el archivo está incompleto o dañado ({e})") from e
    return bytes(d) + full.tobytes()
