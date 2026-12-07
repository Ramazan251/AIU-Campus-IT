"""Data-driven components for the campus overview."""
from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QGridLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from .themes import DEFAULT, PRESETS, blend, contrast
from .widgets import label
from .i18n import tr, watch_language


class DashboardGrid(QWidget):
    """Keep related cards on one row, then wrap them as the viewport narrows."""

    def __init__(self, columns, card_width, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.max_columns = columns
        self.card_width = card_width
        self.columns = 0
        self.cards = []
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(12)

    def add_card(self, card):
        self.cards.append(card)
        self.arrange(self.width(), force=True)

    def arrange(self, width, force=False):
        min_width = max([self.card_width] + [card.minimumSizeHint().width() for card in self.cards])
        available = (width + self.grid.spacing()) // (min_width + self.grid.spacing())
        columns = max(1, min(self.max_columns, available))
        if self.max_columns == 4 and columns == 3:
            columns = 2
        if columns == self.columns and not force:
            return
        self.columns = columns
        for column in range(self.max_columns):
            self.grid.setColumnStretch(column, int(column < columns))
        for index, card in enumerate(self.cards):
            self.grid.addWidget(card, index // columns, index % columns)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange(event.size().width())


class DashboardDonut(QWidget):
    """A compact ring with a total and a keyed, quantitative legend."""

    PALETTE = ("#3B73D4", "#138480", "#8368C2", "#C78228", "#C25475", "#478EA6")
    DIAMETER = 138

    def __init__(self, center_caption, *, order=(), palette=None):
        super().__init__()
        self.center_caption = center_caption
        self.order = tuple(order)
        self.color_by_name = dict(palette or {})
        self.values = {}
        self.colors = PRESETS[DEFAULT]
        self.rows = []
        self.total = 0
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setAccessibleName(center_caption)
        watch_language(self, lambda: self.set_data(self.values, self.colors))

    def set_data(self, values, theme_colors):
        self.values = dict(values)
        self.colors = theme_colors
        self.total = sum(self.values.values())
        names = list(dict.fromkeys((*self.order, *sorted(values))))
        self.rows = []
        details = []
        for index, name in enumerate(names):
            if name not in values:
                continue
            count = values[name]
            swatch = self.color_by_name.get(name, self.PALETTE[index % len(self.PALETTE)])
            color = theme_colors.get(swatch, swatch)
            if contrast(color, theme_colors["card"]) < 2.5:
                color = blend(theme_colors["text"], color, .35)
            self.rows.append((name, count, color))
            percent = 100 * count / self.total if self.total else 0
            details.append(f"{tr(name) if name in self.order else name} — {count} ({percent:.1f}%)")
        # Older imports can contain categories outside the standard six.
        if len(self.rows) > len(self.PALETTE):
            rest = self.rows[len(self.PALETTE) - 1:]
            self.rows = self.rows[:len(self.PALETTE) - 1]
            self.rows.append((f"Қалғандары ({len(rest)})", sum(row[1] for row in rest), theme_colors["muted"]))
        description = "\n".join(details) if self.total else "Дерек жоқ"
        self.setToolTip(description)
        self.setAccessibleDescription(description)
        self.updateGeometry()
        self.update()

    def minimumSizeHint(self):
        row_height = max(22, self.fontMetrics().height() + 3)
        return QSize(182, self.DIAMETER + 12 + row_height * (len(self.rows) if self.total else 1))

    def sizeHint(self):
        return QSize(242, self.minimumSizeHint().height())

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(self.DIAMETER, self.width() - 4)
        ring = QRectF((self.width() - side) / 2, 1, side, side)
        self._draw_ring(painter, ring)
        self._draw_legend(painter, ring.bottom() + 10)

    def _draw_ring(self, painter, ring):
        side = ring.width()
        thickness = side * .15
        arc = ring.adjusted(thickness / 2, thickness / 2, -thickness / 2, -thickness / 2)
        pen = QPen(QColor(self.colors["border"]), thickness)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        if not self.total:
            painter.setPen(pen)
            painter.drawEllipse(arc)
        filled = [row for row in self.rows if row[1] > 0]
        start = 90 * 16
        cumulative = 0
        for _, count, color in filled:
            cumulative += count
            end = round((90 - 360 * cumulative / self.total) * 16)
            gap = min(32, (start - end) // 5) if len(filled) > 1 else 0
            pen.setColor(QColor(color))
            painter.setPen(pen)
            painter.drawArc(arc, start - gap // 2, end - start + gap)
            start = end

        font = QFont(self.font())
        font.setPixelSize(33)
        font.setWeight(QFont.Weight.DemiBold)
        number = str(self.total)
        text_width = QFontMetrics(font).horizontalAdvance(number)
        max_width = side - 2 * thickness - 6
        if text_width > max_width:
            font.setPixelSize(max(10, int(33 * max_width / text_width)))
        painter.setFont(font)
        painter.setPen(QColor(self.colors["text"]))
        painter.drawText(QRectF(ring.left(), ring.center().y() - 27, side, 40), Qt.AlignmentFlag.AlignCenter, number)
        font.setPixelSize(12)
        font.setWeight(QFont.Weight.Normal)
        painter.setFont(font)
        painter.setPen(QColor(self.colors["muted"]))
        painter.drawText(QRectF(ring.left(), ring.center().y() + 10, side, 19),
                         Qt.AlignmentFlag.AlignCenter, tr(self.center_caption))

    def _draw_legend(self, painter, y):
        painter.setFont(self.font())
        metrics = painter.fontMetrics()
        row_height = max(22, metrics.height() + 3)
        if not self.total:
            painter.drawText(QRectF(0, y, self.width(), row_height), Qt.AlignmentFlag.AlignCenter, tr("Дерек жоқ"))
            return
        width = self.width() - 2
        percent_width = metrics.horizontalAdvance("100%") + 8
        count_width = max(metrics.horizontalAdvance(str(row[1])) for row in self.rows) + 8
        for name, count, color in self.rows:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(color))
            painter.drawEllipse(QRectF(2, y + (row_height - 8) / 2, 8, 8))
            painter.setPen(QColor(self.colors["text"]))
            label_width = max(0, width - percent_width - count_width - 18)
            displayed_name = tr(name) if name in self.order or name not in self.values else name
            title = metrics.elidedText(displayed_name, Qt.TextElideMode.ElideRight, label_width)
            painter.drawText(QRectF(17, y, label_width, row_height), Qt.AlignmentFlag.AlignVCenter, title)
            align = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            painter.drawText(QRectF(width - percent_width - count_width, y, count_width, row_height), align, str(count))
            percent = count * 100 / self.total
            percent_text = "<1%" if 0 < percent < 1 else f"{percent:.0f}%"
            painter.setPen(QColor(self.colors["muted"]))
            painter.drawText(QRectF(width - percent_width, y, percent_width, row_height), align, percent_text)
            y += row_height


class ElidedLabel(QLabel):
    def __init__(self, text):
        super().__init__()
        self.full_text = text
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setText(text)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setText(self.fontMetrics().elidedText(
            self.full_text, Qt.TextElideMode.ElideRight, event.size().width()
        ))


class AttentionList(QWidget):
    def __init__(self, open_passport):
        super().__init__()
        self.open_passport = open_passport
        self.assets = []
        self.listing = QVBoxLayout(self)
        self.listing.setContentsMargins(0, 0, 0, 0)
        self.listing.setSpacing(5)
        watch_language(self, lambda: self.set_assets(self.assets))

    def set_assets(self, assets):
        self.assets = assets
        while self.listing.count():
            old = self.listing.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        for asset in assets:
            name = asset["name"]
            score = f"{asset['condition_score']}/100"
            meta = f"{asset['inventory_no']}  ·  {tr(asset['status'])}"
            item = QPushButton()
            item.setObjectName("dashboardAsset")
            item.setCursor(Qt.CursorShape.PointingHandCursor)
            item.setAccessibleName(f"{name}, {meta}, {score}. {tr('Паспортты ашу')}")
            item.setToolTip(item.accessibleName())
            item.clicked.connect(lambda checked=False, aid=asset["id"]: self.open_passport(aid))
            row = QGridLayout(item)
            row.setContentsMargins(10, 5, 10, 5)
            row.setHorizontalSpacing(8)
            row.setVerticalSpacing(0)
            row.setColumnStretch(0, 1)
            title = ElidedLabel(name)
            title.setProperty("i18nSkipText", True)
            title.setStyleSheet("font-weight: 600;")
            row.addWidget(title, 0, 0)
            details = ElidedLabel(meta)
            details.setObjectName("caption")
            row.addWidget(details, 1, 0)
            row.addWidget(label(score, "muted"), 0, 1, 2, 1)
            for child in item.findChildren(QLabel):
                child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self.listing.addWidget(item)
        if not assets:
            self.listing.addWidget(label("Тексеруді қажет ететін жабдық жоқ.", "muted", True))
