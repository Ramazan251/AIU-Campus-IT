"""A4 work completion certificate for a single finished campus service ticket."""
from html import escape
from pathlib import Path
import sqlite3

from PySide6.QtCore import QIODevice, QMarginsF, QRectF, QSaveFile, QSizeF, Qt, QTimer
from PySide6.QtGui import (
    QAbstractTextDocumentLayout, QColor, QFont, QPageLayout, QPageSize, QPainter, QPalette, QPdfWriter, QPen,
    QTextDocument, QTextOption,
)
from PySide6.QtPrintSupport import QPrintDialog, QPrinter, QPrintPreviewWidget
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QMessageBox, QVBoxLayout

from .i18n import local_time, tr, watch_language
from .widgets import button, label


def _check_record(record):
    if not record or record.get("status") != "Аяқталды":
        raise ValueError(tr("Акт тек аяқталған өтінімге беріледі."))
    return record


def _act_layout():
    return QPageLayout(QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Portrait,
                       QMarginsF(17, 14, 17, 14), QPageLayout.Unit.Millimeter)


def _content(record):
    def field(value):
        return escape(str(value or tr("Тіркелмеген"))).replace("\r\n", "\n").replace("\n", "<br>")

    def caption(source):
        return escape(tr(source))

    def row(left, value, right, other):
        return (f'<tr><td width="21%">{caption(left)}</td><td width="29%"><b>{field(value)}</b></td>'
                f'<td width="21%">{caption(right)}</td><td width="29%"><b>{field(other)}</b></td></tr>')

    def section(source):
        return f'<h2>{caption(source)}</h2>'

    table = '<table width="100%" cellspacing="0" cellpadding="4" style="background-color:#f1f4f7">'
    content = [
        f'<h1>{caption("Орындалған жұмыс актісі")}</h1>',
        f'<p class="reference">{field(record["act_number"])}</p>',
        section("Өтінім деректері"), table,
        row("Ашылған күні", local_time(record["created_at"]), "Орындалған күні", local_time(record["completed_at"])),
        row("Өтінім беруші", record["reporter"], "Бөлім", record["reporter_department"]),
        row("Орындаушы", record["assignee"], "Өтінімді аяқтаған", record["closed_by"]),
        row("Күйі", tr(record["status"]), "Маңыздылық", tr(record["priority"])),
        "</table>", section("Жабдық және орналасқан жері"), table,
    ]
    if record["is_room"]:
        content.append(row("Бөлме", record["location"], "Жабдық", tr("Жабдық көрсетілмеген")))
    else:
        content.extend([
            row("Жабдық", record["asset_name"] or record["asset_label"], "Бөлме", record["location"]),
            row("Инвентарлық №", record["inventory_no"], "Сериялық №", record["serial_no"]),
        ])
    content.extend([
        "</table>", section("Ақаудың сипаттамасы"), f'<p><b>{field(record["title"])}</b></p>',
        f'<p>{field(record["description"])}</p>', section("Орындалған жұмыс"),
        f'<p>{field(record["resolution"])}</p>',
    ])
    return "".join(content)


def _signoff():
    roles = ("Жұмысты орындаған", "Жұмысты қабылдаған")
    rows = "".join(f'<tr><td>{escape(tr(role))}</td><td>__________________</td>'
                   '<td>__________</td><td>__________</td></tr>' for role in roles)
    return (f'<h2>{escape(tr("Қол қою"))}</h2>'
            '<table width="100%" cellspacing="0" cellpadding="6"><tr><td width="34%"></td>'
            f'<td width="30%">{escape(tr("Аты-жөні"))}</td><td width="18%">{escape(tr("Қолы"))}</td>'
            f'<td width="18%">{escape(tr("Күні"))}</td></tr>{rows}</table>')


def _font(size, bold=False):
    font = QFont("Segoe UI")
    font.setPixelSize(size)
    font.setBold(bold)
    return font


def _document(html, width, height):
    doc = QTextDocument()
    doc.setDocumentMargin(0)
    doc.setDefaultFont(_font(11))
    options = doc.defaultTextOption()
    options.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    doc.setDefaultTextOption(options)
    doc.setDefaultStyleSheet("""
        body { color:#172c40; }
        h1 { font-size:22px; color:#163048; margin:6px 0 1px; }
        h2 { font-size:13px; color:#184d68; margin:14px 0 5px; }
        p { margin:4px 0; }
        p.reference { color:#375a71; margin:0 0 6px; }
    """)
    doc.setHtml(html)
    doc.setPageSize(QSizeF(width, height))
    return doc


def _draw_document(doc, painter, width, height, top, offset=0):
    painter.save()
    painter.setClipRect(QRectF(0, top, width, height))
    painter.translate(0, top - offset)
    context = QAbstractTextDocumentLayout.PaintContext()
    context.palette.setColor(QPalette.ColorRole.Text, QColor("#172c40"))
    context.clip = QRectF(0, offset, width, height)
    doc.documentLayout().draw(painter, context)
    painter.restore()


def _paint_act(device, record):
    _check_record(record)
    scale = device.resolution() / 72
    width, height = device.width() / scale, device.height() / scale
    header, footer = 30, 23
    body = height - header - footer
    doc = _document(_content(record), width, body)
    signatures = _document(_signoff(), width, body)
    body_pages = doc.pageCount()
    last_height = doc.size().height() - (body_pages - 1) * body
    signature_top = last_height + 9
    count = body_pages
    if signature_top + signatures.size().height() > body:
        count += 1
        signature_top = 0
    pages = list(range(1, count + 1))
    if isinstance(device, QPrinter):
        ranges = device.pageRanges()
        if not ranges.isEmpty():
            pages = [page for page in pages if ranges.contains(page)]
        if device.pageOrder() == QPrinter.PageOrder.LastPageFirst:
            pages.reverse()
    if not pages:
        return
    painter = QPainter()
    if not painter.begin(device):
        raise OSError(tr("Баспа құрылғысы бетті қабылдамады."))
    try:
        for index, page in enumerate(pages):
            if index and not device.newPage():
                raise OSError(tr("Баспа құрылғысы бетті қабылдамады."))
            painter.save()
            painter.scale(scale, scale)
            painter.setPen(QColor("#194963"))
            painter.setFont(_font(12, True))
            painter.drawText(QRectF(0, 0, width / 3, 16), Qt.AlignmentFlag.AlignLeft, "AIU Campus IT")
            painter.setFont(_font(9))
            painter.drawText(QRectF(width / 3, 0, width * 2 / 3, 16), Qt.AlignmentFlag.AlignRight,
                             tr("Астана халықаралық университеті"))
            painter.setPen(QPen(QColor("#537a8b"), 1))
            painter.drawLine(0, 20, int(width), 20)
            if page <= body_pages:
                _draw_document(doc, painter, width, body, header, (page - 1) * body)
            if page == count:
                _draw_document(signatures, painter, width, body - signature_top, header + signature_top)
            painter.setPen(QPen(QColor("#b1c0c9"), .6))
            painter.drawLine(0, int(height - footer + 6), int(width), int(height - footer + 6))
            painter.setPen(QColor("#385367"))
            painter.setFont(_font(9))
            bottom = QRectF(0, height - 15, width, 14)
            painter.drawText(bottom, Qt.AlignmentFlag.AlignLeft, record["act_number"])
            painter.drawText(bottom, Qt.AlignmentFlag.AlignRight, f"{page} / {count}")
            painter.restore()
    finally:
        if not painter.end():
            raise OSError(tr("Баспа құрылғысы бетті қабылдамады."))


def write_act_pdf(path, record):
    """Save a complete PDF atomically using the same pages as the print preview."""
    _check_record(record)
    output = QSaveFile(str(path))
    if not output.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(output.errorString())
    try:
        writer = QPdfWriter(output)
        writer.setCreator("AIU Campus IT")
        writer.setTitle(f"{tr('Орындалған жұмыс актісі')} · {record['act_number']}")
        writer.setResolution(144)
        writer.setPageLayout(_act_layout())
        try:
            _paint_act(writer, record)
        finally:
            del writer
        if not output.commit():
            raise OSError(output.errorString())
    except Exception:
        output.cancelWriting()
        raise


class RepairActDialog(QDialog):
    def __init__(self, parent, ticket_id, load_record):
        super().__init__(parent)
        self.ticket_id, self.load_record = ticket_id, load_record
        self.record = _check_record(load_record(ticket_id))
        self.setWindowTitle(tr("Орындалған жұмыс актісі") + " · " + self.record["act_number"])
        self.resize(800, 740)
        if self.screen():
            bounds = self.screen().availableGeometry().size()
            self.resize(min(800, bounds.width() - 42), min(740, bounds.height() - 70))
        layout = QVBoxLayout(self)
        toolbar = QHBoxLayout()
        self.previous = button("Алдыңғы бет", self._previous)
        self.next = button("Келесі бет", self._next)
        self.position = label()
        toolbar.addWidget(self.previous)
        toolbar.addWidget(self.position)
        toolbar.addWidget(self.next)
        toolbar.addStretch()
        self.save_button = button("PDF-ке сақтау", self.save_pdf, "primary")
        self.save_button.setObjectName("saveActPdf")
        self.print_button = button("Актіні басып шығару", self.print_act)
        self.print_button.setObjectName("printAct")
        toolbar.addWidget(self.save_button)
        toolbar.addWidget(self.print_button)
        layout.addLayout(toolbar)
        self.printer = QPrinter(QPrinter.PrinterMode.ScreenResolution)
        self.printer.setPageLayout(_act_layout())
        self.preview = QPrintPreviewWidget(self.printer, self)
        self.preview.setZoomMode(QPrintPreviewWidget.ZoomMode.FitInView)
        self.preview.paintRequested.connect(self._paint_preview)
        self.preview.previewChanged.connect(self._page_changed)
        layout.addWidget(self.preview, 1)
        self.feedback = label("", "muted", True)
        self.feedback.hide()
        layout.addWidget(self.feedback)
        self.access_timer = QTimer(self)
        self.access_timer.setInterval(2500)
        self.access_timer.timeout.connect(self._refresh_record)
        self.finished.connect(self.access_timer.stop)
        self.access_timer.start()
        watch_language(self, self.preview.updatePreview)

    def _authorize(self):
        try:
            return _check_record(self.load_record(self.ticket_id))
        except (ValueError, RuntimeError, OSError, sqlite3.Error):
            self.preview.hide()
            self.reject()
            return None

    def _refresh_record(self):
        current = self._authorize()
        if current is not None and current != self.record:
            self.record = current
            self.preview.updatePreview()

    def _paint_preview(self, printer):
        current = self._authorize()
        if current is not None:
            self.record = current
            try:
                _paint_act(printer, current)
            except (ValueError, OSError) as exc:
                self._notice(str(exc))

    def _page_changed(self):
        page, count = self.preview.currentPage(), self.preview.pageCount()
        self.position.setText(f"{page} / {count}")
        self.previous.setEnabled(page > 1)
        self.next.setEnabled(page < count)

    def _previous(self):
        self.preview.setCurrentPage(self.preview.currentPage() - 1)
        self._page_changed()

    def _next(self):
        self.preview.setCurrentPage(self.preview.currentPage() + 1)
        self._page_changed()

    def _notice(self, message):
        self.feedback.setText(message)
        self.feedback.show()

    def save_pdf(self):
        initial = self._authorize()
        if initial is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, tr("PDF-ке сақтау"),
                                               f"AIU_Act_{initial['act_number']}.pdf", "PDF (*.pdf)")
        if path:
            current = self._authorize()
            if current is None:
                return
            if not Path(path).suffix:
                path += ".pdf"
                if Path(path).exists():
                    answer = QMessageBox.question(self, tr("PDF-ке сақтау"),
                                                  tr("Бар PDF файлын ауыстыру керек пе?"))
                    if answer != QMessageBox.StandardButton.Yes:
                        return
                    current = self._authorize()
                    if current is None:
                        return
            try:
                write_act_pdf(path, current)
                self._notice(tr("Акт сақталды."))
            except (ValueError, OSError) as exc:
                self._notice(str(exc))

    def print_act(self):
        initial = self._authorize()
        if initial is None:
            return
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setPageLayout(_act_layout())
        printer.setDocName(f"AIU {initial['act_number']}")
        dialog = QPrintDialog(printer, self)
        dialog.setMinMax(1, max(1, self.preview.pageCount()))
        if dialog.exec() == QDialog.DialogCode.Accepted:
            current = self._authorize()
            if current is not None:
                try:
                    _paint_act(printer, current)
                    if printer.printerState() in (QPrinter.PrinterState.Error, QPrinter.PrinterState.Aborted):
                        raise OSError(tr("Баспа құрылғысы бетті қабылдамады."))
                    self._notice(tr("Акт басып шығаруға жіберілді."))
                except (ValueError, OSError) as exc:
                    self._notice(str(exc))


def show_repair_act(parent, ticket_id, load_record):
    dialog = RepairActDialog(parent, ticket_id, load_record)
    try:
        return dialog.exec()
    finally:
        dialog.deleteLater()
