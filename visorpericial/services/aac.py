"""Medir fotogramas AAC sin decodificarlos (0.16.0).

En un MP4 los fotogramas de audio van uno detrás de otro sin ninguna marca: dónde acaba cada uno solo lo dice el índice.
Cuando el índice falta (vídeo cortado, ver services/repair.py) hay que recorrer los datos de cada fotograma, código a
código, para saber su longitud. Aquí se hace eso para el AAC-LC, que es el que graban cámaras y móviles (el HE-AAC lleva
su parte adicional en bloques que se saltan por su tamaño)."""
from __future__ import annotations

from . import aac_tables as T

RATES = (96000, 88200, 64000, 48000, 44100, 32000, 24000, 22050, 16000, 12000, 11025, 8000, 7350)
_LONG = ("96", "96", "64", "48", "48", "32", "24", "24", "16", "16", "16", "8", "8")
_SHORT = ("96", "96", "96", "48", "48", "48", "24", "24", "16", "16", "16", "8", "8")
MAX_FRAME = 1536 * 6   # 6144 bits por canal; con margen


def _nums(text: str, base: int = 10) -> list[int]:
    return [int(x, base) for x in text.split()]


class _Bad(ValueError):
    pass


_SPEC: dict[int, list] = {}
_SF: dict[int, int] = {}


def _spectral(cb: int) -> list:
    """Tabla de 16 bits del libro `cb`: para cada valor, bits que ocupa el código con sus signos (y, en el libro 11,
    cuántos escapes lleva, en los bits altos). 0 = código imposible."""
    if cb in _SPEC:
        return _SPEC[cb]
    bits, codes = _nums(getattr(T, f"BITS{cb}")), _nums(getattr(T, f"CODES{cb}"), 16)
    table = [0] * 65536
    for i, (n, c) in enumerate(zip(bits, codes)):
        if cb in (3, 4):
            sign = sum(1 for d in (i // 27, i // 9 % 3, i // 3 % 3, i % 3) if d)
        elif cb >= 7:
            mod = {7: 8, 8: 8, 9: 13, 10: 13, 11: 17}[cb]
            sign = (i // mod > 0) + (i % mod > 0)
        else:
            sign = 0
        esc = (i // 17 == 16) + (i % 17 == 16) if cb == 11 else 0
        lo = c << (16 - n)
        table[lo:lo + (1 << (16 - n))] = [(n + sign) | esc << 8] * (1 << (16 - n))
    _SPEC[cb] = table
    return table


def _scalefactors() -> dict[int, int]:
    if not _SF:
        for i, (n, c) in enumerate(zip(_nums(T.SF_BITS), _nums(T.SF_CODES, 16))):
            _SF[1 << n | c] = i - 60  # el 1 delante distingue «01» de «001»
    return _SF


class Sizer:
    """Longitud en bytes de cada fotograma AAC-LC de una pista con esta frecuencia."""

    def __init__(self, rate_index: int):
        if not 0 <= rate_index < len(RATES):
            raise ValueError("frecuencia de audio desconocida")
        self.long = [0] + _nums(getattr(T, f"SWB_1024_{_LONG[rate_index]}"))
        self.short = [0] + _nums(getattr(T, f"SWB_128_{_SHORT[rate_index]}"))
        self.long = self.long[1:] if self.long[1] == 0 else self.long
        self.short = self.short[1:] if self.short[1] == 0 else self.short
        self.sf = _scalefactors()

    def size(self, data, pos: int, limit: int) -> int:
        """Bytes del fotograma que empieza en `pos` (0 si ahí no hay ninguno entero antes de `limit`)."""
        buf = bytes(data[pos:min(limit, pos + MAX_FRAME)])
        self.n = len(buf) * 8
        self.d = buf + b"\0\0\0\0\0\0\0\0"
        self.p = 0
        channels = 0
        try:
            while True:
                kind = self._u(3)
                if kind == 7:
                    if not channels:
                        return 0
                    end = (self.p + 7) // 8
                    if self.p & 7 and buf[end - 1] & ((1 << (8 - (self.p & 7))) - 1):
                        return 0  # el relleno hasta el byte siguiente es siempre cero
                    return end
                if kind in (0, 3):      # un canal
                    self._u(4)
                    self._channel(None)
                    channels += 1
                elif kind == 1:         # dos canales
                    self._u(4)
                    ics = None
                    if self._u(1):
                        ics = self._ics_info()
                        ms = self._u(2)
                        if ms == 3:
                            return 0
                        if ms == 1:
                            self._skip(len(ics[1]) * ics[2])
                    self._channel(ics)
                    self._channel(ics)
                    channels += 2
                elif kind == 4:         # datos
                    self._u(4)
                    align, n = self._u(1), self._u(8)
                    if n == 255:
                        n += self._u(8)
                    if align:
                        self.p = (self.p + 7) & ~7
                    self._skip(8 * n)
                elif kind == 6:         # relleno (y la parte adicional del HE-AAC)
                    n = self._u(4)
                    if n == 15:
                        n += self._u(8) - 1
                    self._skip(8 * n)
                else:
                    return 0
                if channels > 8:
                    return 0
        except (_Bad, IndexError):
            return 0

    def _u(self, n: int) -> int:
        p = self.p
        self.p = p + n
        if self.p > self.n:
            raise _Bad
        return (int.from_bytes(self.d[p >> 3:(p >> 3) + 4], "big") >> (32 - n - (p & 7))) & ((1 << n) - 1)

    def _skip(self, n: int):
        self.p += n
        if self.p > self.n:
            raise _Bad

    def _ics_info(self) -> tuple[bool, list[int], int]:
        """(ventanas cortas, ventanas de cada grupo, bandas usadas)"""
        if self._u(1):
            raise _Bad
        seq = self._u(2)
        self._u(1)
        if seq == 2:
            bands, grouping = self._u(4), self._u(7)
            groups = [1]
            for b in range(6, -1, -1):
                if grouping >> b & 1:
                    groups[-1] += 1
                else:
                    groups.append(1)
            if bands >= len(self.short):
                raise _Bad
            return True, groups, bands
        bands = self._u(6)
        if self._u(1) or bands >= len(self.long):  # la predicción no existe en AAC-LC
            raise _Bad
        return False, [1], bands

    def _channel(self, ics):
        gain = self._u(8)
        short, groups, bands = ics or self._ics_info()
        # secciones: qué libro de códigos usa cada banda
        bits = 3 if short else 5
        esc = (1 << bits) - 1
        sections = []
        for g in range(len(groups)):
            k = 0
            while k < bands:
                cb, n = self._u(4), 0
                if cb == 12:
                    raise _Bad
                while (inc := self._u(bits)) == esc:
                    n += esc
                n += inc
                if not n or k + n > bands:
                    raise _Bad
                sections.append((g, cb, k, k + n))
                k += n
        # factores de escala
        noise_first = True
        for _g, cb, a, b in sections:
            if not cb:
                continue
            for _ in range(a, b):
                if cb == 13 and noise_first:
                    noise_first = False
                    self._u(9)
                    continue
                d = self._scale()
                if cb < 13:
                    gain += d
                    if not 0 <= gain <= 255:
                        raise _Bad
        if self._u(1):                  # pulsos
            if short:
                raise _Bad
            n = self._u(2) + 1
            self._u(6)
            self._skip(9 * n)
        if self._u(1):                  # TNS
            for _ in range(8 if short else 1):
                filters = self._u(1 if short else 2)
                if not filters:
                    continue
                res = self._u(1) + 3
                for _ in range(filters):
                    self._u(4 if short else 6)
                    order = self._u(3 if short else 5)
                    if order > (7 if short else 20):
                        raise _Bad
                    if order:
                        self._u(1)
                        self._skip(order * (res - self._u(1)))
        if self._u(1):                  # control de ganancia: no existe en AAC-LC
            raise _Bad
        # coeficientes
        swb = self.short if short else self.long
        d, n, p = self.d, self.n, self.p
        for g, cb, a, b in sections:
            if not cb or cb > 11:
                continue
            table = _spectral(cb)
            for _ in range(groups[g] * (swb[b] - swb[a]) // (4 if cb < 5 else 2)):
                v = table[(int.from_bytes(d[p >> 3:(p >> 3) + 3], "big") >> (8 - (p & 7))) & 0xFFFF]
                if not v or p > n:
                    raise _Bad
                p += v & 255
                for _ in range(v >> 8):
                    ones = 4
                    while d[p >> 3] >> (7 - (p & 7)) & 1:
                        ones += 1
                        p += 1
                        if ones > 12:
                            raise _Bad
                    p += 1 + ones
        if p > n:
            raise _Bad
        self.p = p

    def _scale(self) -> int:
        v = 1
        for _ in range(19):
            v = v << 1 | self._u(1)
            if v in self.sf:
                return self.sf[v]
        raise _Bad


def rate_index_of(config: bytes) -> tuple[int, int, int] | None:
    """(tipo de objeto, índice de frecuencia, canales) de una AudioSpecificConfig."""
    if len(config) < 2:
        return None
    v = int.from_bytes(config[:8].ljust(8, b"\0"), "big")
    return v >> 59, v >> 55 & 15, v >> 51 & 15
