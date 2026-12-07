"""Consistent native-looking controls with vector-painted indicators.

Fusion caches some small indicators as pixmaps. Drawing these few primitives
directly keeps combo boxes and spin buttons readable and SVG exports editable.
"""

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QPalette, QPolygonF
from PySide6.QtWidgets import QProxyStyle, QStyle, QStyleOptionHeader


class VectorFusionStyle(QProxyStyle):
    """Fusion with clear vector arrows for dropdowns, spinners and sorting."""

    def __init__(self):
        super().__init__("Fusion")

    def drawPrimitive(self, element, option, painter, widget=None):
        directions = {
            QStyle.PrimitiveElement.PE_IndicatorArrowDown: "down",
            QStyle.PrimitiveElement.PE_IndicatorArrowUp: "up",
            QStyle.PrimitiveElement.PE_IndicatorArrowLeft: "left",
            QStyle.PrimitiveElement.PE_IndicatorArrowRight: "right",
            QStyle.PrimitiveElement.PE_IndicatorSpinDown: "down",
            QStyle.PrimitiveElement.PE_IndicatorSpinUp: "up",
        }
        direction = directions.get(element)
        if element == QStyle.PrimitiveElement.PE_IndicatorHeaderArrow:
            direction = (
                "down"
                if option.sortIndicator == QStyleOptionHeader.SortIndicator.SortDown
                else "up"
            )
        if direction:
            center = option.rect.center()
            x, y = float(center.x()), float(center.y())
            size = min(
                4.0, max(2.0, (min(option.rect.width(), option.rect.height()) - 2) / 2)
            )
            if direction == "down":
                points = [
                    (x - size, y - size / 2),
                    (x + size, y - size / 2),
                    (x, y + size / 2),
                ]
            elif direction == "up":
                points = [
                    (x - size, y + size / 2),
                    (x + size, y + size / 2),
                    (x, y - size / 2),
                ]
            elif direction == "left":
                points = [
                    (x + size / 2, y - size),
                    (x + size / 2, y + size),
                    (x - size / 2, y),
                ]
            else:
                points = [
                    (x - size / 2, y - size),
                    (x - size / 2, y + size),
                    (x + size / 2, y),
                ]
            group = (
                QPalette.ColorGroup.Active
                if option.state & QStyle.StateFlag.State_Enabled
                else QPalette.ColorGroup.Disabled
            )
            painter.save()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(option.palette.brush(group, QPalette.ColorRole.Text))
            painter.drawPolygon(QPolygonF([QPointF(px, py) for px, py in points]))
            painter.restore()
            return
        super().drawPrimitive(element, option, painter, widget)


def install_vector_style(app):
    """Install once during QApplication setup and retain the Python subclass."""
    style = VectorFusionStyle()
    app.setStyle(style)
    app._inventory_vector_style = style
    return style
