"""Ubicación GPS de fotos y vídeos: coordenadas en grados decimales y en grados, minutos y
segundos, altitud, orientación, velocidad y enlaces al mapa."""
from __future__ import annotations

import json
import re

from . import tools


def _num(v) -> float | None:
    try:
        if v is None or v == "":
            return None
        return float(str(v).split()[0])
    except (TypeError, ValueError):
        return None


def parse_iso6709(s: str) -> tuple[float, float, float | None] | None:
    """«+40.4168-003.7038+657.000/» (etiqueta location de móviles y cámaras)."""
    m = re.match(r"\s*([+-]\d+(?:\.\d+)?)([+-]\d+(?:\.\d+)?)([+-]\d+(?:\.\d+)?)?", s or "")
    if not m:
        return None
    lat, lon = float(m.group(1)), float(m.group(2))
    alt = float(m.group(3)) if m.group(3) else None
    return lat, lon, alt


def _valid(lat, lon) -> bool:
    return (lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180
            and not (lat == 0 and lon == 0))


def exiftool_gps(path: str) -> dict | None:
    """Etiquetas GPS en forma numérica (-n) leídas con exiftool."""
    cmd = tools.find_exiftool()
    if not cmd:
        return None
    try:
        res = tools.run(cmd + ["-j", "-n", "-G1", "-a", "-charset", "filename=utf8", "-api", "largefilesupport=1",
                               "-api", "QuickTimeUTC=1",
                               "-GPS*", "-Composite:GPS*", "-*:GPSCoordinates", "-*:GPSPosition",
                               "-*:LocationAccuracyHorizontal", "-*:GPSHPositioningError", path], timeout=60)
        data = json.loads(res.stdout.decode("utf-8", "replace"))
        return data[0] if data else None
    except Exception:
        return None


def _pick(d: dict, *names):
    """Primer valor de una etiqueta (sin importar el grupo), en el orden de preferencia dado."""
    for n in names:
        for k, v in d.items():
            if k.split(":")[-1] == n.split(":")[-1] and (":" not in n or k.startswith(n.split(":")[0] + ":")):
                if v not in (None, ""):
                    return v
    return None


def from_tags(num: dict | None, info: dict | None = None) -> dict | None:
    """Reúne la ubicación a partir de exiftool (numérico) o, si no, de las etiquetas de ffprobe."""
    g: dict = {}
    if num:
        lat = _num(_pick(num, "Composite:GPSLatitude"))
        lon = _num(_pick(num, "Composite:GPSLongitude"))
        alt = _num(_pick(num, "Composite:GPSAltitude"))
        if alt is None:
            alt = _num(_pick(num, "GPS:GPSAltitude", "GPSAltitude"))
        if not _valid(lat, lon):
            coords = _pick(num, "GPSCoordinates", "GPSPosition")
            if coords:
                parts = [p for p in re.split(r"[\s,]+", str(coords).strip()) if p]
                try:
                    lat, lon = float(parts[0]), float(parts[1])
                    alt = float(parts[2]) if len(parts) > 2 else alt
                except (ValueError, IndexError):
                    lat = lon = None
        if not _valid(lat, lon):
            lat, lon = _num(_pick(num, "GPS:GPSLatitude")), _num(_pick(num, "GPS:GPSLongitude"))
            if _valid(lat, lon):
                if str(_pick(num, "GPSLatitudeRef") or "N").upper().startswith("S"):
                    lat = -abs(lat)
                if str(_pick(num, "GPSLongitudeRef") or "E").upper().startswith("W"):
                    lon = -abs(lon)
        if _valid(lat, lon):
            g = {"lat": lat, "lon": lon, "alt": alt, "source": "metadatos EXIF/XMP/QuickTime (exiftool)"}
            ref = _num(_pick(num, "GPSAltitudeRef"))
            if alt is not None and ref == 1 and not _num(_pick(num, "Composite:GPSAltitude")):
                g["alt"] = -abs(alt)
            d = _num(_pick(num, "GPSImgDirection"))
            if d is not None:
                g["direction"] = d
                g["direction_ref"] = "norte magnético" if str(_pick(num, "GPSImgDirectionRef") or "").upper() \
                    .startswith("M") else "norte geográfico"
            sp = _num(_pick(num, "GPSSpeed"))
            if sp is not None:
                unit = str(_pick(num, "GPSSpeedRef") or "K").upper()
                kmh = sp * 1.609344 if unit.startswith("M") else sp * 1.852 if unit.startswith("N") else sp
                g["speed_kmh"] = kmh
            track = _num(_pick(num, "GPSTrack"))
            if track is not None:
                g["track"] = track
            dt = _pick(num, "Composite:GPSDateTime", "GPSDateTime")
            if dt:
                g["datetime"] = str(dt)
            acc = _num(_pick(num, "GPSHPositioningError", "LocationAccuracyHorizontal"))
            if acc is not None:
                g["accuracy_m"] = acc
            dop = _num(_pick(num, "GPSDOP"))
            if dop is not None:
                g["dop"] = dop
            sat = _pick(num, "GPSSatellites")
            if sat:
                g["satellites"] = str(sat)
            return g
    if info:
        tags = {}
        for k, v in (info.get("format", {}).get("tags") or {}).items():
            tags[k.lower()] = v
        for st in info.get("streams", []):
            for k, v in (st.get("tags") or {}).items():
                tags.setdefault(k.lower(), v)
        for key in ("location", "com.apple.quicktime.location.iso6709", "location-eng", "location-spa"):
            p = parse_iso6709(tags.get(key, ""))
            if p and _valid(p[0], p[1]):
                return {"lat": p[0], "lon": p[1], "alt": p[2], "source": f"etiqueta «{key}» del contenedor"}
    return None


def pillow_gps(path: str) -> dict | None:
    """Sin exiftool: GPS del EXIF leído con Pillow."""
    try:
        from PIL import ExifTags

        from .operations import open_image
        ex = open_image(path).getexif().get_ifd(ExifTags.IFD.GPSInfo)
        if not ex:
            return None

        def dec(v, ref):
            d, m, s = (float(x) for x in v)
            r = d + m / 60 + s / 3600
            return -r if str(ref).upper() in ("S", "W") else r
        lat, lon = dec(ex[2], ex.get(1, "N")), dec(ex[4], ex.get(3, "E"))
        if not _valid(lat, lon):
            return None
        g = {"lat": lat, "lon": lon, "alt": None, "source": "EXIF (Pillow)"}
        if 6 in ex:
            g["alt"] = -float(ex[6]) if ex.get(5) in (1, b"\x01") else float(ex[6])
        if 17 in ex:
            g["direction"] = float(ex[17])
        return g
    except Exception:
        return None


def locate(path: str, info: dict | None, is_image: bool) -> dict | None:
    g = from_tags(exiftool_gps(path), info)
    if not g and is_image:
        g = pillow_gps(path)
    return g


# ---------------------------------------------------------------------------- presentación
def dms(value: float, is_lat: bool) -> str:
    hemi = ("N" if value >= 0 else "S") if is_lat else ("E" if value >= 0 else "O")
    v = abs(value)
    d = int(v)
    m = int((v - d) * 60)
    s = (v - d - m / 60) * 3600
    if s >= 59.995:
        s, m = 0.0, m + 1
    if m == 60:
        m, d = 0, d + 1
    return f"{d}° {m:02d}′ {s:05.2f}″ {hemi}"


def decimal(g: dict) -> str:
    return f"{g['lat']:.6f}, {g['lon']:.6f}"


def dms_text(g: dict) -> str:
    return f"{dms(g['lat'], True)}  ·  {dms(g['lon'], False)}"


def compass(deg: float) -> str:
    names = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSO", "SO", "OSO", "O", "ONO", "NO", "NNO"]
    return names[int((deg % 360) / 22.5 + 0.5) % 16]


def osm_url(g: dict) -> str:
    return f"https://www.openstreetmap.org/?mlat={g['lat']:.6f}&mlon={g['lon']:.6f}#map=18/{g['lat']:.6f}/{g['lon']:.6f}"


def google_url(g: dict) -> str:
    return f"https://www.google.com/maps/search/?api=1&query={g['lat']:.6f},{g['lon']:.6f}"


def rows(g: dict | None, sec: str = "Ubicación (GPS)") -> list[tuple]:
    if not g:
        return [(sec, "Ubicación", "No consta en el archivo")]
    out = [(sec, "Coordenadas (grados decimales)", decimal(g)),
           (sec, "Coordenadas (grados, minutos, segundos)", dms_text(g)),
           (sec, "Latitud", f"{g['lat']:.7f}"), (sec, "Longitud", f"{g['lon']:.7f}")]
    if g.get("alt") is not None:
        out.append((sec, "Altitud", f"{g['alt']:.1f} m sobre el nivel del mar"))
    if g.get("direction") is not None:
        out.append((sec, "Dirección de la cámara",
                    f"{g['direction']:.1f}° ({compass(g['direction'])}, {g.get('direction_ref', 'norte')})"))
    if g.get("track") is not None:
        out.append((sec, "Rumbo de desplazamiento", f"{g['track']:.1f}° ({compass(g['track'])})"))
    if g.get("speed_kmh") is not None:
        out.append((sec, "Velocidad (GPS)", f"{g['speed_kmh']:.1f} km/h"))
    if g.get("accuracy_m") is not None:
        out.append((sec, "Precisión horizontal", f"± {g['accuracy_m']:.0f} m"))
    if g.get("dop") is not None:
        out.append((sec, "Dilución de precisión (DOP)", f"{g['dop']:g}"))
    if g.get("satellites"):
        out.append((sec, "Satélites", g["satellites"]))
    if g.get("datetime"):
        out.append((sec, "Fecha y hora GPS (UTC)", g["datetime"]))
    out.append((sec, "Origen del dato", g.get("source", "")))
    out.append((sec, "Mapa (OpenStreetMap)", osm_url(g)))
    out.append((sec, "Mapa (Google Maps)", google_url(g)))
    return out
