"""Campus identity and controls used by the account entry window."""
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QVBoxLayout, QWidget

from .campus_widgets import paint_cover
from .themes import blend
from .widgets import label


class EntryPhoto(QWidget):
    def __init__(self, project_dir):
        super().__init__()
        assets = Path(project_dir) / "assets" / "aiu"
        self.photo = QPixmap(str(assets / "aiu_atrium.jpg"))
        self.logo = QSvgRenderer(str(assets / "aiu_logo_white.svg"), self)
        self.setAccessibleName("Астана халықаралық университетінің кампусы")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 35, 32, 40)
        layout.setSpacing(7)
        layout.addStretch()
        layout.addWidget(label("Campus IT", "entryPhotoTitle"))
        layout.addWidget(label("Кампус техникасы мен IT өтінімдерін басқару",
                               "entryPhotoDetail", True))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing |
                               QPainter.RenderHint.SmoothPixmapTransform)
        area = QRectF(self.rect())
        painter.fillRect(area, QColor("#112B43"))
        paint_cover(painter, self.photo, area, (0.48, 0.52))
        shade = QLinearGradient(0, 0, 0, area.height())
        shade.setColorAt(0, QColor(8, 26, 46, 185))
        shade.setColorAt(0.35, QColor(8, 26, 46, 30))
        shade.setColorAt(0.62, QColor(8, 26, 46, 45))
        shade.setColorAt(1, QColor(6, 23, 43, 248))
        painter.fillRect(area, shade)
        if self.logo.isValid():
            bounds = self.logo.viewBoxF()
            width = min(190, area.width() - 72)
            self.logo.render(painter, QRectF(36, 35, width, width * bounds.height() / bounds.width()))
        painter.end()


def password_icon(revealed, color):
    strike = '<path d="m3 3 18 18"/>' if revealed else ''
    data = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
            f'<g fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round">'
            '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Z"/>'
            f'<circle cx="12" cy="12" r="2.7"/>{strike}</g></svg>')
    pixmap = QPixmap(40, 40)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(data.encode()).render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)


def entry_stylesheet(theme):
    c = theme["colors"]
    size = theme["font_size"]
    return f"""
        QDialog#entry, QWidget#entryForm {{ background: {c['card']}; }}
        QTabWidget#authTabs::pane {{ border: 0; background: {c['card']}; }}
        QLabel#entryTitle {{ color: {c['text']}; font-size: {size+18}px; font-weight: 700; }}
        QLabel#entryIntro {{ color: {c['muted']}; font-size: {size+1}px; }}
        QLabel#authFeedback[status="info"] {{ background: {blend(c['primary'], c['card'], .07)}; }}
        QLabel#compactIdentity {{ color: {c['primary']}; font-weight: 700; font-size: {size+2}px; }}
        QLabel#entryPhotoTitle {{ color: white; background: transparent; font-size: 49px; font-weight: 700; }}
        QLabel#entryPhotoDetail {{ color: #E8F3F8; background: transparent; font-size: 16px; }}
        QPushButton#entryLink {{ color: {c['primary']}; border: 1px solid transparent;
            background: transparent; min-height: 18px; padding: 5px 8px; font-weight: 600; }}
        QPushButton#entryLink:hover {{ background: {blend(c['primary'], c['card'], .08)}; }}
        QPushButton#entryLink:focus {{ border: 1px solid {c['primary']}; }}
        QPushButton#primary {{ padding: 10px 16px; min-height: 20px; }}
        QLineEdit {{ min-height: 21px; padding: 7px 11px; }}
        QLineEdit:focus {{ border: 2px solid {c['primary']}; padding: 6px 10px; }}
        QLineEdit[invalid="true"], QLineEdit[invalid="true"]:focus {{ border: 2px solid {c['danger']}; }}
    """
