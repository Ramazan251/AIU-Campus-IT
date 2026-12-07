"""Local university photography and vector identity for the campus interface.

Original photographs stay in assets/aiu. Qt crops them only at display time;
logos keep their original proportions. No network request runs in the UI.
"""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget

from .themes import default_theme
from .i18n import tr
from .widgets import button, label


class CampusMedia:
    def __init__(self, project_dir):
        self.root = Path(project_dir) / "assets" / "aiu"
        manifest = self.root / "manifest.json"
        self.metadata = (
            json.loads(manifest.read_text(encoding="utf-8"))
            if manifest.is_file()
            else {}
        )

    def path(self, role):
        filename = self.metadata.get(role, "")
        return (
            self.root / filename
            if isinstance(filename, str) and filename
            else self.root / "__unavailable__"
        )

    def gallery(self):
        return self.metadata.get("gallery", [])


def paint_cover(painter, pixmap, target, focus=(0.5, 0.5)):
    """Aspect-preserving crop with an explicit focal point, never a stretch."""
    if pixmap.isNull() or target.width() <= 0 or target.height() <= 0:
        return
    factor = max(target.width() / pixmap.width(), target.height() / pixmap.height())
    source_w, source_h = target.width() / factor, target.height() / factor
    x = min(
        max(0.0, pixmap.width() * focus[0] - source_w / 2), pixmap.width() - source_w
    )
    y = min(
        max(0.0, pixmap.height() * focus[1] - source_h / 2), pixmap.height() - source_h
    )
    painter.drawPixmap(target, pixmap, QRectF(x, y, source_w, source_h))


class UniversityLogo(QWidget):
    def __init__(self, path, parent=None):
        super().__init__(parent)
        self.renderer = QSvgRenderer(str(path), self)
        self.setFixedHeight(65)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("Астана халықаралық университетінің логотипі")

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRectF(self.rect()).adjusted(0, 0, -1, -1)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#F8F7F2"))
        painter.drawRoundedRect(area, 11, 11)
        if self.renderer.isValid():
            box = self.renderer.viewBoxF()
            factor = min(
                (area.width() - 22) / box.width(), (area.height() - 18) / box.height()
            )
            width, height = box.width() * factor, box.height() * factor
            self.renderer.render(
                painter,
                QRectF(
                    (area.width() - width) / 2,
                    (area.height() - height) / 2,
                    width,
                    height,
                ),
            )
        else:
            painter.setPen(QColor("#393185"))
            font = QFont(self.font())
            font.setPixelSize(25)
            font.setBold(True)
            painter.setFont(font)
            painter.drawText(area, Qt.AlignmentFlag.AlignCenter, "AIU")
        painter.end()


class CampusPhoto(QWidget):
    def __init__(self, path, height=185, caption="", focus=(0.5, 0.5), parent=None):
        super().__init__(parent)
        self.pixmap = QPixmap(str(path))
        self.caption, self.focus = caption, focus
        self.colors = default_theme()["colors"]
        self.setFixedHeight(height)
        self.setMinimumWidth(160)
        self.setAccessibleName(caption or "AIU кампус суреті")

    def set_colors(self, colors):
        self.colors = colors
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        rect = QRectF(self.rect()).adjusted(0, 0, -1, -1)
        clip = QPainterPath()
        clip.addRoundedRect(rect, 12, 12)
        p.setClipPath(clip)
        p.fillRect(rect, QColor(self.colors["border"]))
        paint_cover(p, self.pixmap, rect, self.focus)
        if self.caption:
            gradient = QLinearGradient(0, self.height() * 0.42, 0, self.height())
            gradient.setColorAt(0, QColor(15, 24, 44, 0))
            gradient.setColorAt(1, QColor(15, 24, 44, 205))
            p.fillRect(rect, gradient)
            p.setPen(QColor("#FFFFFF"))
            font = QFont(self.font())
            font.setPixelSize(15)
            font.setBold(True)
            p.setFont(font)
            p.drawText(
                rect.adjusted(16, 12, -16, -15),
                Qt.AlignmentFlag.AlignBottom | Qt.TextFlag.TextWordWrap,
                tr(self.caption),
            )
        p.end()


class CampusBanner(QWidget):
    def __init__(self, photo_path, add_callback, about_callback, parent=None):
        super().__init__(parent)
        self.pixmap = QPixmap(str(photo_path))
        self.colors = default_theme()["colors"]
        self.setMinimumHeight(260)
        self.setMaximumHeight(280)
        self.setAccessibleName(
            "Астана халықаралық университеті — кампус техникасын басқару"
        )
        outer = QHBoxLayout(self)
        outer.setContentsMargins(26, 20, 26, 20)
        self.text_panel = QWidget()
        self.text_panel.setObjectName("campusTextPanel")
        left = QVBoxLayout(self.text_panel)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(8)
        left.addWidget(label("AIU  /  CAMPUS IT", "eyebrow"))
        left.addWidget(label("Астана халықаралық\nуниверситеті", "heroTitle"))
        left.addWidget(
            label(
                "Кампустың IT-жабдықтарын есепке алу,\nтүгендеу және жаңартуды жоспарлау.",
                "heroSubtitle",
                True,
            )
        )
        left.addStretch()
        controls = QHBoxLayout()
        controls.setSpacing(9)
        controls.addWidget(button("+  Жабдық қосу", add_callback, "primary"))
        controls.addWidget(button("Кампус туралы", about_callback))
        controls.addStretch()
        left.addLayout(controls)
        outer.addWidget(self.text_panel)
        outer.addStretch()

    def set_colors(self, colors):
        self.colors = colors
        self.update()

    def resizeEvent(self, event):
        self.text_panel.setFixedWidth(min(555, max(350, int(self.width() * 0.49))))
        super().resizeEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        rect = QRectF(self.rect()).adjusted(0, 0, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(rect, 17, 17)
        p.setClipPath(path)
        base = QColor(self.colors["card"])
        p.fillRect(rect, base)
        image_rect = QRectF(self.width() * 0.34, 0, self.width() * 0.66, self.height())
        paint_cover(p, self.pixmap, image_rect, (0.52, 0.46))
        fade = QLinearGradient(self.width() * 0.29, 0, self.width() * 0.65, 0)
        opaque = QColor(base)
        opaque.setAlpha(255)
        softened = QColor(base)
        softened.setAlpha(235)
        transparent = QColor(base)
        transparent.setAlpha(0)
        fade.setColorAt(0, opaque)
        fade.setColorAt(0.36, softened)
        fade.setColorAt(1, transparent)
        p.fillRect(rect, fade)
        p.setClipping(False)
        p.setPen(QPen(QColor(self.colors["border"]), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(rect, 17, 17)
        p.setPen(QPen(QColor("#D2AE6D"), 3))
        p.drawLine(28, self.height() - 2, 192, self.height() - 2)
        p.end()
