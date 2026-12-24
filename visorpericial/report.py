"""Informes en PDF y CSV (ficha técnica y registro de custodia)."""
from __future__ import annotations

import csv
import html
from datetime import datetime

from PySide6.QtCore import QMarginsF, QSizeF, QUrl
from PySide6.QtGui import QImage, QPageLayout, QPageSize, QPdfWriter, QTextDocument, QTextOption

from . import APP_NAME, APP_VERSION, tools


def _esc(v) -> str:
    return html.escape(str(v if v is not None else "—"))


def _cell(v) -> str:
    return _esc(v).replace("\n", "<br>")


def html_table(rows: list[tuple], headers: list[str], widths: tuple = (), alert: set | frozenset = frozenset()) -> str:
    """`widths`: anchos de las columnas en %. `alert`: filas que se resaltan en rojo (por su posición)."""
    size = [f" width='{w}%'" for w in widths] or [""] * len(headers)
    out = ["<table cellspacing='0' cellpadding='4' width='100%'>",
           "<tr>" + "".join(f"<th{s}>{_esc(h)}</th>" for h, s in zip(headers, size)) + "</tr>"]
    for n, r in enumerate(rows):
        bg = " bgcolor='#f8d0d0'" if n in alert else " bgcolor='#f4f6f9'" if n % 2 else ""
        out.append(f"<tr{bg}>" + "".join(f"<td>{_cell(c)}</td>" for c in r) + "</tr>")
    out.append("</table>")
    return "\n".join(out)


CSS = ("body{font-family:'Helvetica Neue',Helvetica,Arial,sans-serif;font-size:10pt;color:#111}"
       "h1{font-size:16pt;margin-bottom:6px} h2{font-size:13pt;margin-top:18px;margin-bottom:6px;color:#1f3a68}"
       "h3{font-size:10.5pt;margin-top:14px;margin-bottom:4px} p{font-size:10pt} table{border-width:1px;border-style:solid;border-color:#c9ced8}"
       "th{font-size:9.5pt;font-weight:bold;background-color:#e6e9ef;text-align:left;padding:4px}"
       "td{font-size:9.5pt;padding:4px;vertical-align:top}")


def write_pdf(html_body: str, dest: str, title: str, images: dict[str, str] | None = None, header: str = "") -> None:
    """A4 vertical con letra legible (10 pt). El documento se maqueta con la resolución del PDF
    para que los tamaños en puntos salgan a su tamaño real en cualquier sistema.
    `images`: nombre en el documento y archivo de cada imagen.
    `header`: si se da, cada página lleva ese texto arriba y su número abajo."""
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
    # rutas, huellas y órdenes largas no tienen espacios: se parten donde haga falta en vez de salirse de la celda
    opt = doc.defaultTextOption()
    opt.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
    doc.setDefaultTextOption(opt)
    footer = (f"<p style='color:#666;font-size:8pt'>Generado con {APP_NAME} {APP_VERSION} · FFmpeg "
              f"{_esc(tools.ffmpeg_version())} · {datetime.now().astimezone().isoformat(timespec='seconds')}</p>")
    for name, path in (images or {}).items():
        doc.addResource(QTextDocument.ImageResource, QUrl(name), QImage(path))
    doc.setHtml(f"<html><body><h1>{_esc(title)}</h1>{html_body}{footer}</body></html>")
    page = w.pageLayout().paintRectPixels(w.resolution())
    if not header:
        doc.setPageSize(QSizeF(page.width(), page.height()))
        doc.print_(w)
        return
    _print_numbered(doc, w, page, header)


def _print_numbered(doc, w, page, header: str) -> None:
    """Como `QTextDocument.print_`, con cabecera y «Página 3 de 12»."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QAbstractTextDocumentLayout, QColor, QFont, QFontMetricsF, QPainter
    small = QFont("Helvetica")
    small.setStyleHint(QFont.SansSerif)
    small.setPointSizeF(8)
    fm = QFontMetricsF(small, w)
    band = fm.height() * 2
    height = page.height() - 2 * band
    doc.setPageSize(QSizeF(page.width(), height))
    total = doc.pageCount()
    p = QPainter(w)
    try:
        for n in range(total):
            if n:
                w.newPage()
            p.setFont(small)
            p.setPen(QColor("#555555"))
            p.drawText(QRectF(0, 0, page.width(), band), int(Qt.AlignLeft | Qt.AlignTop),
                       fm.elidedText(header, Qt.ElideMiddle, page.width()))
            p.drawText(QRectF(0, page.height() - fm.height(), page.width(), fm.height()), int(Qt.AlignRight | Qt.AlignBottom),
                       f"Página {n + 1} de {total}")
            p.save()
            p.translate(0, band - n * height)
            view = QRectF(0, n * height, page.width(), height)
            p.setClipRect(view)
            ctx = QAbstractTextDocumentLayout.PaintContext()
            ctx.clip = view
            ctx.palette.setColor(ctx.palette.ColorRole.Text, QColor("#111111"))
            doc.documentLayout().draw(p, ctx)
            p.restore()
    finally:
        p.end()


def write_csv(rows: list[tuple], headers: list[str], dest: str) -> None:
    with open(dest, "w", newline="", encoding="utf-8-sig") as f:
        wr = csv.writer(f, delimiter=";")
        wr.writerow(headers)
        for r in rows:
            wr.writerow(["" if c is None else c for c in r])
