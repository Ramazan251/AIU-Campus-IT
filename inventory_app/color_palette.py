"""Visual, keyboard-accessible colour selection without mandatory colour codes.

The editor keeps #RRGGBB internally for compatibility with existing themes.
This module does not change assets, schema or database locations.
"""
from __future__ import annotations

import re
from typing import Iterable
from PySide6.QtCore import Qt, QRectF, QPointF, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QLinearGradient, QPixmap, QIcon, QFont
from PySide6.QtWidgets import (
    QWidget, QDialog, QPushButton, QLabel, QVBoxLayout, QHBoxLayout,
    QGridLayout, QSlider, QSizePolicy, QDialogButtonBox,
)
from .themes import foreground, validate_theme, default_theme
from .i18n import tr, watch_language
from .i18n_buttons import DialogActionButtons

# Named swatches let users choose an actual colour, rather than type a code.
SWATCHES = [
    ("Жылы ақ", "#F8F7F2"), ("Көкшіл ақ", "#E9EFF3"),
    ("Крем", "#F0E7D8"), ("Ашық көк", "#C9DEEF"),
    ("Жұмсақ жасыл", "#D8E7DA"), ("Лаванда", "#E5DDF1"),
    ("Шабдалы", "#F1DBCE"), ("Жұмсақ қызғылт", "#EDD6DE"),
    ("Көк", "#356C91"), ("Көгілдір", "#4C94B5"),
    ("Теңіз жасылы", "#3F837C"), ("Жасыл", "#397B68"),
    ("Шалфей", "#78927A"), ("Зәйтүн", "#8D9457"),
    ("Алтын", "#BC9854"), ("Терракота", "#B87759"),
    ("Күлгін", "#78648F"), ("Бордо", "#8D5064"),
    ("Қызғылт", "#AE5667"), ("Ескерту сарысы", "#A16C2D"),
    ("Қою көк", "#253D4D"), ("Көк-сұр", "#607584"),
    ("Сұр", "#8D969F"), ("Көмір", "#30353D"),
]


def clean_recent(values: Iterable[str] | None) -> list[str]:
    """Validate stored values before using them in painting or stylesheets."""
    result = []
    if not isinstance(values, (list, tuple)):
        return result
    for value in values:
        if isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            value = value.upper()
            if value not in result:
                result.append(value)
    return result[:8]


def swatch_icon(value: str, size: int = 40) -> QIcon:
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor("#A3B1BE"), 1))
    painter.setBrush(QColor(value))
    painter.drawRoundedRect(QRectF(1, 1, size-2, size-2), 10, 10)
    painter.end()
    return QIcon(pix)


class ColorSwatchButton(QPushButton):
    """Large labelled colour tile; no hexadecimal input is displayed."""
    def __init__(self, title: str, value: str, parent=None):
        super().__init__(parent)
        from PySide6.QtCore import QSize
        self.title = title
        self.setObjectName("colorTile")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(66)
        self.setMinimumWidth(190)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setIconSize(QSize(40, 40))
        self.setStyleSheet("QPushButton#colorTile {text-align:left;padding:8px 10px;border-radius:13px;}"
                           "QPushButton#colorTile:focus {border:2px solid #356C91;}")
        self.set_color(value)
        watch_language(self, self._update_captions)

    def set_color(self, value: str):
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            return
        self.color_value = value.upper()
        self.setIcon(swatch_icon(value))
        self._update_captions()

    def _update_captions(self):
        title = tr(self.title)
        self.setText(tr("{title}\nТүсті таңдау  ›").format(title=title))
        self.setAccessibleName(tr("{title}: түсті таңдау").format(title=title))
        self.setToolTip(tr("{title} түсін өзгерту үшін басыңыз").format(title=title))
        self.setAccessibleDescription(f"{title}: {self.color_value}")


class SaturationValueArea(QWidget):
    """Click/drag for saturation & brightness; arrows provide keyboard access."""
    colorChanged = Signal(QColor)

    def __init__(self, color: QColor, parent=None):
        super().__init__(parent)
        self.hue, self.saturation, self.value = 210, 0.6, 0.6
        self.setMinimumSize(330, 178)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setAccessibleName("Түс палитрасы. Бағыттау пернелерімен реңк пен ашықтықты таңдаңыз.")
        self.set_color(color)

    def set_color(self, color: QColor):
        if color.hsvHue() >= 0:
            self.hue = color.hsvHue()
        self.saturation, self.value = color.hsvSaturationF(), color.valueF()
        self.update()

    def current_color(self) -> QColor:
        return QColor.fromHsvF(self.hue / 360.0, self.saturation, self.value)

    def set_hue(self, hue: int):
        self.hue = max(0, min(359, int(hue)))
        self.update()
        self.colorChanged.emit(self.current_color())

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(2, 2, self.width()-4, self.height()-4)
        from PySide6.QtGui import QPainterPath
        path = QPainterPath(); path.addRoundedRect(rect, 10, 10)
        p.setClipPath(path)
        horizontal = QLinearGradient(rect.topLeft(), rect.topRight())
        horizontal.setColorAt(0, QColor("white"))
        horizontal.setColorAt(1, QColor.fromHsv(self.hue, 255, 255))
        p.fillRect(rect, horizontal)
        vertical = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        vertical.setColorAt(0, QColor(0, 0, 0, 0))
        vertical.setColorAt(1, QColor(0, 0, 0, 255))
        p.fillRect(rect, vertical)
        p.setClipping(False)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#356C91" if self.hasFocus() else "#CFDCE5"), 2 if self.hasFocus() else 1))
        p.drawRoundedRect(rect, 10, 10)
        center = QPointF(rect.left() + self.saturation * rect.width(),
                         rect.top() + (1-self.value) * rect.height())
        p.setPen(QPen(QColor("#263D4A"), 3)); p.drawEllipse(center, 6, 6)
        p.setPen(QPen(QColor("#FFFFFF"), 2)); p.drawEllipse(center, 5, 5)
        p.end()

    def _pick(self, position):
        self.saturation = max(0., min(1., (position.x()-2) / max(1, self.width()-4)))
        self.value = 1 - max(0., min(1., (position.y()-2) / max(1, self.height()-4)))
        self.update(); self.colorChanged.emit(self.current_color())

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.setFocus(); self._pick(event.position()); event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._pick(event.position()); event.accept()
        else:
            super().mouseMoveEvent(event)

    def keyPressEvent(self, event):
        keys = {Qt.Key.Key_Left: (-.01,0), Qt.Key.Key_Right: (.01,0),
                Qt.Key.Key_Up: (0,.01), Qt.Key.Key_Down: (0,-.01)}
        if event.key() not in keys:
            return super().keyPressEvent(event)
        ds, dv = keys[event.key()]
        self.saturation = max(0., min(1., self.saturation+ds))
        self.value = max(0., min(1., self.value+dv))
        self.update(); self.colorChanged.emit(self.current_color()); event.accept()


class ColorPaletteDialog(QDialog):
    """A local, code-free palette. Cancel never changes the theme editor."""
    def __init__(self, title: str, initial: str, recent=None, parent=None):
        super().__init__(parent)
        def update_title():
            self.setWindowTitle(tr("{title} — түсті таңдау").format(title=tr(title)))

        update_title()
        watch_language(self, update_title)
        self.setModal(True)
        self.setMinimumWidth(490)
        self.resize(510, 620)
        self.original = QColor(initial)
        self._color = QColor(initial)
        self.swatch_buttons = []
        # Always keep this chooser readable, even when the user's draft has poor contrast.
        self.setStyleSheet("""
            QDialog {background:#F3F6F9;}
            QLabel {color:#253D4D;background:transparent;font-size:13px;}
            QLabel#paletteTitle {font-size:21px;font-weight:700;}
            QPushButton {background:#FFFFFF;color:#253D4D;border:1px solid #CAD9E3;
                border-radius:9px;padding:8px 12px;min-height:20px;}
            QPushButton:hover {background:#E4EDF4;border-color:#356C91;}
            QPushButton:focus {border:2px solid #356C91;}
            QSlider::groove:horizontal {height:15px;border-radius:7px;
                background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #FF0000,
                stop:0.167 #FFFF00,stop:0.333 #00FF00,stop:0.5 #00FFFF,
                stop:0.667 #0000FF,stop:0.833 #FF00FF,stop:1 #FF0000);}
            QSlider::handle:horizontal {background:white;border:2px solid #334F65;
                width:15px;margin:-5px 0;border-radius:8px;}
            QPushButton#chooseColor {background:#356C91;color:white;font-weight:700;}
        """)
        layout = QVBoxLayout(self); layout.setContentsMargins(20,16,20,16); layout.setSpacing(10)
        heading = QLabel(title); heading.setObjectName("paletteTitle"); layout.addWidget(heading)
        hint = QLabel("Алдымен реңкті таңдаңыз, кейін үлкен палитрадағы түсті басыңыз.")
        hint.setWordWrap(True); layout.addWidget(hint)
        self.area = SaturationValueArea(self.original); layout.addWidget(self.area, 1)
        self.hue_slider = QSlider(Qt.Orientation.Horizontal)
        self.hue_slider.setRange(0,359); self.hue_slider.setValue(self.area.hue)
        self.hue_slider.setAccessibleName("Реңкті таңдау")
        self.hue_slider.setMinimumHeight(28); layout.addWidget(self.hue_slider)
        self.hue_slider.valueChanged.connect(self.area.set_hue)
        self.area.colorChanged.connect(self._area_changed)
        layout.addWidget(QLabel("Дайын реңктер"))
        swatches = QGridLayout(); swatches.setSpacing(7)
        for i,(name,value) in enumerate(SWATCHES):
            b = self._swatch(name,value); self.swatch_buttons.append(b)
            swatches.addWidget(b, i//8, i%8)
        layout.addLayout(swatches)
        valid_recent = clean_recent(recent)
        if valid_recent:
            layout.addWidget(QLabel("Соңғы таңдалған түстер"))
            r=QHBoxLayout(); r.setSpacing(7)
            for value in valid_recent:r.addWidget(self._swatch("Соңғы түс",value))
            r.addStretch();layout.addLayout(r)
        comparison=QHBoxLayout()
        self.previous=QPushButton("Бұрынғы түс")
        self.previous.setMinimumHeight(34);self.previous.setCursor(Qt.CursorShape.PointingHandCursor)
        self.previous.clicked.connect(lambda: self.set_color(self.original))
        self.previous.setStyleSheet(self._sample_css(initial))
        self.sample=QLabel("Жаңа түс"); self.sample.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sample.setMinimumHeight(50)
        comparison.addWidget(self.previous,1);comparison.addWidget(self.sample,1);layout.addLayout(comparison)
        self.buttons=DialogActionButtons(QDialogButtonBox.StandardButton.Ok, "Осы түсті таңдау")
        self.buttons.action_button.setObjectName("chooseColor")
        self.buttons.accepted.connect(self.accept);self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons); self._update_sample()

    @staticmethod
    def _sample_css(value):
        return f"background:{value};color:{foreground(value)};border:1px solid #B6C6D1;border-radius:9px;padding:8px;"

    def _swatch(self, name, value):
        b=QPushButton();b.setFixedSize(46,30);b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setAccessibleName(name);b.setToolTip(name)
        b.setStyleSheet(f"QPushButton {{background:{value};border:1px solid #9FAFBC;border-radius:7px;padding:0;min-height:0;}}"
                       "QPushButton:hover,QPushButton:focus {border:3px solid #356C91;}")
        b.clicked.connect(lambda checked=False,c=value:self.set_color(QColor(c)))
        return b

    def set_color(self, color: QColor):
        if not color.isValid():return
        self._color = QColor(color)
        self.area.set_color(color)
        self.hue_slider.blockSignals(True);self.hue_slider.setValue(self.area.hue);self.hue_slider.blockSignals(False)
        self._update_sample()

    def _area_changed(self, color: QColor):
        self._color = QColor(color); self._update_sample()

    def _update_sample(self):
        self.sample.setStyleSheet(self._sample_css(self._color.name()))

    def selected_color(self) -> str:
        return self._color.name().upper()


class ThemePreview(QWidget):
    """Live miniature preview, not an application screenshot or clickable UI."""
    def __init__(self, theme=None, parent=None):
        super().__init__(parent)
        self.theme = validate_theme(theme or default_theme())
        self.setMinimumSize(270,210)
        self.setAccessibleName("Таңдалған түстердің алдын ала көрінісі")

    def set_theme(self, theme):
        self.theme = validate_theme(theme);self.update()

    def paintEvent(self,event):
        c=self.theme['colors'];p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w,h=self.width(),self.height()
        def box(x,y,bw,bh,color,r=9):
            p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor(color));p.drawRoundedRect(QRectF(x,y,bw,bh),r,r)
        def text(x,y,value,color,size=10,bold=False):
            font=QFont(self.font());font.setPixelSize(size);font.setBold(bold);p.setFont(font);p.setPen(QColor(color));p.drawText(x,y,tr(value))
        box(1,1,w-2,h-2,c['background'],13)
        box(10,10,67,h-20,c['sidebar'])
        text(19,33,"AIU",foreground(c['sidebar']),16,True)
        box(17,49,53,25,c['primary'],5)
        text(24,66,"Басты",foreground(c['primary']),10,True)
        for y in [96,118,140]:
            box(21,y,43,4,c['muted'],2)
        bx=88;cw=w-bx-12
        text(bx,31,"Басқару панелі",c['text'],13,True)
        text(bx,51,"Түстер үлгісі",c['muted'],10)
        box(bx,65,cw,64,c['card'])
        p.setPen(QPen(QColor(c['border']),1));p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(bx,65,cw,64),9,9)
        text(bx+10,85,"Жабдықтар",c['muted'],10)
        text(bx+10,112,"18",c['text'],24,True)
        box(bx+55,103,max(20,cw-66),5,c['success'],2)
        box(bx,141,cw,31,c['primary'],7)
        text(bx+12,161,"+ Жабдық қосу",foreground(c['primary']),11,True)
        for i,key in enumerate(['success','warning','danger']):
            box(bx+i*(cw/3),187,9,9,c[key],4)
        p.end()
