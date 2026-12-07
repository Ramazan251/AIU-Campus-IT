"""Keep dialog action captions in the selected language when Qt relabels its buttons."""
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QDialogButtonBox

from .i18n import tr, watch_language


class DialogActionButtons(QDialogButtonBox):
    def __init__(self, action, caption):
        super().__init__(action | self.StandardButton.Cancel)
        self.action_button = self.button(action)
        self._caption = caption
        self._update_captions()
        watch_language(self, self._update_captions)

    def _update_captions(self):
        self.action_button.setText(tr(self._caption))
        self.button(self.StandardButton.Cancel).setText(tr("Бас тарту"))

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.LanguageChange:
            self._update_captions()
