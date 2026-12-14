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
    out = ["<table border='1' cellspacing='0' cellpadding='3' width='100%' style='border-collapse:collapse'>",
           "<tr>" + "".join(f"<th align='left' bgcolor='#e6e9ef'>{_esc(h)}</th>" for h in headers) + "</tr>"]
    for r in rows:
        out.append("<tr>" + "".join(f"<td>{_esc(c)}</td>" for c in r) + "</tr>")
    out.append("</table>")
    return "\n".join(out)


def write_pdf(html_body: str, dest: str, title: str) -> None:
    doc = QTextDocument()
    doc.setDefaultStyleSheet("body{font-family:sans-serif;font-size:9pt} h1{font-size:15pt} "
                             "h2{font-size:12pt;margin-top:14px} td,th{font-size:8pt}")
    footer = (f"<p style='color:#666;font-size:7pt'>Generado con {APP_NAME} {APP_VERSION} · FFmpeg "
              f"{_esc(tools.ffmpeg_version())} · {datetime.now().astimezone().isoformat(timespec='seconds')}</p>")
    doc.setHtml(f"<html><body><h1>{_esc(title)}</h1>{html_body}{footer}</body></html>")
    w = QPdfWriter(dest)
    w.setPageSize(QPageSize(QPageSize.A4))
    w.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Portrait, QMarginsF(15, 15, 15, 15),
                                QPageLayout.Millimeter))
    w.setResolution(300)
    w.setTitle(title)
    w.setCreator(f"{APP_NAME} {APP_VERSION}")
    doc.setPageSize(QSizeF(w.width(), w.height()))
    doc.print_(w)


def write_csv(rows: list[tuple], headers: list[str], dest: str) -> None:
    with open(dest, "w", newline="", encoding="utf-8-sig") as f:
        wr = csv.writer(f, delimiter=";")
        wr.writerow(headers)
        for r in rows:
            wr.writerow(["" if c is None else c for c in r])
