"""A client's personal color scheme and its live window preview."""
import sqlite3

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup, QDialog, QDialogButtonBox, QGridLayout, QSizePolicy,
    QToolButton, QVBoxLayout,
)

from .i18n import tr, watch_language
from .i18n_buttons import DialogActionButtons
from .themes import PRESETS, blend, default_theme, stylesheet
from .widgets import label


def _scheme_icon(colors):
    """Show the sidebar, content surface and accent of a desktop window."""
    pixmap = QPixmap(224, 84)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    for rect, token, radius in (
        ((1, 1, 110, 40), "border", 5),
        ((2, 2, 108, 38), "background", 4),
        ((4, 4, 21, 34), "sidebar", 3),
        ((7, 11, 15, 4), "primary", 1),
        ((30, 8, 27, 3), "text", 1),
        ((30, 17, 74, 17), "card", 2),
        ((34, 22, 24, 2), "muted", 1),
        ((83, 22, 16, 6), "primary", 2),
    ):
        painter.setBrush(QColor(colors[token]))
        painter.drawRoundedRect(QRectF(*rect), radius, radius)
    painter.end()
    return QIcon(pixmap)


class ClientAppearanceDialog(QDialog):
    themePreviewed = Signal(dict)

    def __init__(self, portal, parent=None):
        super().__init__(parent)
        self.portal = portal
        self.original, self.fallback = portal.appearance_settings()
        self.selected = self.original
        self.options = {}
        self.setObjectName("clientAppearance")
        self.setModal(True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setWindowTitle("Дизайнды өзгерту")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)
        layout.addWidget(label("Тақырыпты таңдағанда кабинетте алдын ала көресіз. Таңдауыңызды сақтау үшін «Сақтау» батырмасын басыңыз.", "muted", True))

        choices = QGridLayout()
        choices.setSpacing(8)
        self.group = QButtonGroup(self)
        for index, name in enumerate((None, *PRESETS)):
            theme = self.theme_for(name)
            option = QToolButton()
            option.setObjectName("schemeOption")
            option.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            option.setIcon(_scheme_icon(theme["colors"]))
            option.setIconSize(QSize(112, 42))
            option.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            option.setCheckable(True)
            option.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            option.setCursor(Qt.CursorShape.PointingHandCursor)
            self.group.addButton(option)
            self.options[name] = option
            option.clicked.connect(lambda checked=False, preset=name: self._preview(preset))
            choices.addWidget(option, index // 3, index % 3)
        self.options[self.selected].setChecked(True)
        layout.addLayout(choices)
        self.feedback = label("", "error", True)
        self.feedback.hide()
        layout.addWidget(self.feedback)
        self.buttons = DialogActionButtons(QDialogButtonBox.StandardButton.Save, "Сақтау")
        self.buttons.action_button.setObjectName("primary")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self._update_captions()
        watch_language(self, self._update_captions)
        self._style(self.theme_for(self.selected))
        self.options[self.selected].setFocus()
        self.resize(540, self.sizeHint().height())

    def theme_for(self, name):
        return self.fallback if name is None else default_theme(name)

    def _update_captions(self):
        for name, option in self.options.items():
            caption = tr("Бағдарлама тақырыбы" if name is None else name)
            option.setText(caption)
            option.setAccessibleName(caption)
            if name is None:
                option.setToolTip(tr("Әкімші таңдаған бағдарлама тақырыбын қолдану"))

    def _style(self, theme):
        c = theme["colors"]
        selected = blend(c["primary"], c["card"], 0.12)
        self.setStyleSheet(stylesheet(theme) + f"""
            QDialog#clientAppearance {{ background: {c['background']}; }}
            QToolButton#schemeOption {{ color: {c['text']}; background: {c['card']};
                border: 2px solid {c['border']}; border-radius: 8px; padding: 6px; }}
            QToolButton#schemeOption:hover, QToolButton#schemeOption:focus {{
                border-color: {c['primary']}; }}
            QToolButton#schemeOption:checked {{ background: {selected};
                border-color: {c['primary']}; font-weight: 700; }}
        """)

    def _preview(self, preset):
        self.selected = preset
        theme = self.theme_for(preset)
        self.feedback.hide()
        self._style(theme)
        self.themePreviewed.emit(theme)

    def accept(self):
        try:
            theme = self.portal.set_appearance(self.selected)
        except (ValueError, RuntimeError, OSError, sqlite3.Error) as exc:
            self.feedback.setText(tr(str(exc)))
            self.feedback.show()
            return
        self.themePreviewed.emit(theme)
        super().accept()

    def reject(self):
        if self.selected != self.original:
            self.themePreviewed.emit(self.theme_for(self.original))
        super().reject()
