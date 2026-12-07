from __future__ import annotations

from PySide6.QtCore import Qt, QRectF, QSignalBlocker, QThread, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QFont
from PySide6.QtWidgets import (
    QFrame,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QAbstractItemView,
    QHeaderView,
    QScrollArea,
    QSplitter,
)
from .themes import PRESETS, DEFAULT, blend
from .i18n import tr, watch_language


SOURCE_TEXT_ROLE = Qt.ItemDataRole.UserRole + 1


def label(text="", role="", wrap=False):
    w = QLabel(str(text))
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setWordWrap(wrap)
    if role:
        w.setObjectName(role)
    return w


def button(text, callback=None, role=""):
    w = QPushButton(text)
    if role:
        w.setObjectName(role)
    w.setCursor(Qt.CursorShape.PointingHandCursor)
    if callback:
        w.clicked.connect(callback)
    return w


def card(title=None):
    w = QFrame()
    w.setObjectName("card")
    layout = QVBoxLayout(w)
    layout.setContentsMargins(18, 16, 18, 16)
    layout.setSpacing(12)
    if title:
        layout.addWidget(label(title, "section"))
    return w, layout


def page():
    w = QWidget()
    w.setObjectName("page")
    layout = QVBoxLayout(w)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(15)
    return w, layout


def scroll_page(content):
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidget(content)
    return area


class AnalysisPanels(QSplitter):
    """Keep a selected result beside its evidence on a wide desktop."""

    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setChildrenCollapsible(False)
        self.setHandleWidth(10)
        self.setMinimumHeight(410)

    def resizeEvent(self, event):
        orientation = (Qt.Orientation.Horizontal if event.size().width() >= 920
                       else Qt.Orientation.Vertical)
        if self.orientation() != orientation:
            self.setOrientation(orientation)
            self.setMinimumHeight(410 if orientation == Qt.Orientation.Horizontal else 650)
            self.setSizes([520, 520] if orientation == Qt.Orientation.Horizontal else [300, 420])
        super().resizeEvent(event)


class NumericItem(QTableWidgetItem):
    def __init__(self, value, text=None):
        super().__init__(str(value) if text is None else str(text))
        self.number = float(value)

    def __lt__(self, other):
        if isinstance(other, NumericItem):
            return self.number < other.number
        return super().__lt__(other)


def _translate_table_values(table):
    sorting = table.isSortingEnabled()
    with QSignalBlocker(table):
        table.setSortingEnabled(False)
        for row in range(table.rowCount()):
            for column in table.translated_columns:
                item = table.item(row, column)
                if item is not None and (source := item.data(SOURCE_TEXT_ROLE)) is not None:
                    item.setText(tr(source))
                    item.setToolTip(item.text())
        table.setSortingEnabled(sorting)


def table(headers, *, translated_columns=()):
    t = QTableWidget(0, len(headers))
    t.translated_columns = translated_columns
    if translated_columns:
        watch_language(t, lambda: _translate_table_values(t))
    t.setHorizontalHeaderLabels(headers)
    t.setAlternatingRowColors(True)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.verticalHeader().setVisible(False)
    t.verticalHeader().setDefaultSectionSize(43)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    t.horizontalHeader().setStretchLastSection(True)
    t.horizontalHeader().setMinimumSectionSize(90)
    t.setTextElideMode(Qt.TextElideMode.ElideRight)
    t.setShowGrid(False)
    t.horizontalHeader().setSortIndicator(0, Qt.SortOrder.AscendingOrder)
    t.setMinimumHeight(210)
    return t


def set_rows(t, rows, ids=None):
    # Avoid rendering details from half-updated rows, and keep the selected
    # entity when a filter/refresh changes its row number.
    current = t.item(t.currentRow(), 0) if t.currentRow() >= 0 else None
    selected_id = current.data(Qt.ItemDataRole.UserRole) if current else None
    signals_blocked = t.blockSignals(True)
    t.setSortingEnabled(False)
    t.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            item = (
                value
                if isinstance(value, QTableWidgetItem)
                else (
                    NumericItem(value)
                    if isinstance(value, (int, float)) and not isinstance(value, bool)
                    else QTableWidgetItem(str(value if value is not None else ""))
                )
            )
            if c == 0 and ids is not None:
                item.setData(Qt.ItemDataRole.UserRole, ids[r])
            if c in getattr(t, "translated_columns", ()) and isinstance(value, str):
                item.setData(SOURCE_TEXT_ROLE, value)
                item.setText(tr(value))
            item.setTextAlignment(
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
            )
            item.setToolTip(item.text())
            t.setItem(r, c, item)
    t.setSortingEnabled(True)
    if rows:
        selected_row = 0
        if ids is not None and selected_id is not None:
            for r in range(t.rowCount()):
                if t.item(r, 0).data(Qt.ItemDataRole.UserRole) == selected_id:
                    selected_row = r
                    break
        t.selectRow(selected_row)
    t.blockSignals(signals_blocked)
    if not signals_blocked:
        t.itemSelectionChanged.emit()


class DonutChart(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.values = {}
        self.colors = dict(PRESETS[DEFAULT])
        self.setMinimumSize(380, 250)

    def set_data(self, values, colors):
        self.values = dict(values)
        self.colors = colors
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = self.colors
        total = sum(self.values.values())
        side = min(self.height() - 28, 210)
        rect = QRectF(8, (self.height() - side) / 2, side, side)
        palette = [
            c["primary"],
            c["success"],
            "#65A5B3",
            c["warning"],
            "#9E8DB6",
            "#8FA7B3",
        ]
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["border"]))
        p.drawEllipse(rect)
        angle = 90 * 16
        if total:
            for i, (name, value) in enumerate(self.values.items()):
                span = round(-360 * 16 * value / total)
                p.setBrush(QColor(palette[i % len(palette)]))
                p.drawPie(rect, angle, span)
                angle += span
        inner = rect.adjusted(34, 34, -34, -34)
        p.setBrush(QColor(c["card"]))
        p.drawEllipse(inner)
        p.setPen(QColor(c["text"]))
        font = QFont(self.font())
        font.setPixelSize(31)
        font.setBold(True)
        p.setFont(font)
        p.drawText(inner, Qt.AlignmentFlag.AlignCenter, str(total))
        x = side + 35
        y = max(24, (self.height() - len(self.values) * 32) / 2)
        font.setPixelSize(13)
        font.setBold(False)
        p.setFont(font)
        for i, (name, value) in enumerate(self.values.items()):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(palette[i % len(palette)]))
            p.drawEllipse(QRectF(x, y + 5, 9, 9))
            p.setPen(QColor(c["text"]))
            p.drawText(
                QRectF(x + 18, y, self.width() - x - 53, 25),
                Qt.AlignmentFlag.AlignVCenter,
                tr(str(name)),
            )
            p.drawText(
                QRectF(self.width() - 32, y, 28, 25),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                str(value),
            )
            y += 32
        p.end()


class BarChart(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.values = {}
        self.colors = dict(PRESETS[DEFAULT])
        self.setMinimumHeight(260)

    def set_data(self, values, colors):
        self.values = dict(values)
        self.colors = colors
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = self.colors
        maximum = max(self.values.values(), default=1) or 1
        row = max(34, min(45, (self.height() - 20) / max(1, len(self.values))))
        for i, (name, value) in enumerate(self.values.items()):
            y = 10 + i * row
            p.setPen(QColor(c["text"]))
            p.drawText(QRectF(4, y, 135, row), Qt.AlignmentFlag.AlignVCenter, tr(str(name)))
            width = max(25, self.width() - 210)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(c["border"]))
            p.drawRoundedRect(QRectF(142, y + 10, width, 15), 6, 6)
            p.setBrush(QColor(c["primary"] if i % 2 == 0 else c["success"]))
            p.drawRoundedRect(QRectF(142, y + 10, width * value / maximum, 15), 6, 6)
            p.setPen(QColor(c["text"]))
            p.drawText(
                QRectF(151 + width, y, 55, row),
                Qt.AlignmentFlag.AlignVCenter,
                str(value),
            )
        p.end()


class Worker(QThread):
    result = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn

    def run(self):
        try:
            self.result.emit(self.fn())
        except Exception as exc:
            self.failed.emit(str(exc))
