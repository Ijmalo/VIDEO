"""Informes en PDF y CSV (ficha técnica y registro de custodia)."""
from __future__ import annotations

import csv
import html
from datetime import datetime

from PySide6.QtCore import QMarginsF, QSizeF
from PySide6.QtGui import QPageLayout, QPageSize, QPdfWriter, QTextDocument

from . import APP_NAME, APP_VERSION, tools


def _esc(v) -> str:
    return html.escape(str(v if v is not None else "—"))


def html_table(rows: list[tuple], headers: list[str]) -> str:
    out = ["<table cellspacing='0' cellpadding='4' width='100%'>",
           "<tr>" + "".join(f"<th>{_esc(h)}</th>" for h in headers) + "</tr>"]
    for n, r in enumerate(rows):
        bg = " bgcolor='#f4f6f9'" if n % 2 else ""
        out.append(f"<tr{bg}>" + "".join(f"<td>{_esc(c)}</td>" for c in r) + "</tr>")
    out.append("</table>")
    return "\n".join(out)


CSS = ("body{font-family:'Helvetica Neue',Helvetica,Arial,sans-serif;font-size:10pt;color:#111}"
       "h1{font-size:16pt;margin-bottom:6px} h2{font-size:13pt;margin-top:18px;margin-bottom:6px;color:#1f3a68}"
       "p{font-size:10pt} table{border-width:1px;border-style:solid;border-color:#c9ced8}"
       "th{font-size:9.5pt;font-weight:bold;background-color:#e6e9ef;text-align:left;padding:4px}"
       "td{font-size:9.5pt;padding:4px;vertical-align:top}")


def write_pdf(html_body: str, dest: str, title: str) -> None:
    """A4 vertical con letra legible (10 pt). El documento se maqueta con la resolución del PDF
    para que los tamaños en puntos salgan a su tamaño real en cualquier sistema."""
    from PySide6.QtGui import QFont
    w = QPdfWriter(dest)
    w.setResolution(300)
    w.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Portrait, QMarginsF(15, 15, 15, 15),
                                QPageLayout.Millimeter))
    w.setTitle(title)
    w.setCreator(f"{APP_NAME} {APP_VERSION}")
    doc = QTextDocument()
    doc.documentLayout().setPaintDevice(w)
    f = QFont("Helvetica")
    f.setStyleHint(QFont.SansSerif)
    f.setPointSizeF(10)
    doc.setDefaultFont(f)
    doc.setDefaultStyleSheet(CSS)
    footer = (f"<p style='color:#666;font-size:8pt'>Generado con {APP_NAME} {APP_VERSION} · FFmpeg "
              f"{_esc(tools.ffmpeg_version())} · {datetime.now().astimezone().isoformat(timespec='seconds')}</p>")
    doc.setHtml(f"<html><body><h1>{_esc(title)}</h1>{html_body}{footer}</body></html>")
    page = w.pageLayout().paintRectPixels(w.resolution())
    doc.setPageSize(QSizeF(page.width(), page.height()))
    doc.print_(w)


def write_csv(rows: list[tuple], headers: list[str], dest: str) -> None:
    with open(dest, "w", newline="", encoding="utf-8-sig") as f:
        wr = csv.writer(f, delimiter=";")
        wr.writerow(headers)
        for r in rows:
            wr.writerow(["" if c is None else c for c in r])
