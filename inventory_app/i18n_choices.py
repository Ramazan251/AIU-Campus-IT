"""Display translated choices while keeping their original values for application logic."""
from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QComboBox

from .i18n import tr, watch_language


def _update_choices(combo):
    selected = combo.findText(combo.currentText()) if combo.isEditable() else combo.currentIndex()
    custom_text = combo.currentText() if selected < 0 else None
    with QSignalBlocker(combo):
        for index in range(combo.count()):
            source = combo.itemData(index)
            if isinstance(source, str):
                combo.setItemText(index, tr(source))
        if custom_text is not None:
            combo.setEditText(custom_text)
        elif combo.isEditable():
            combo.setCurrentIndex(selected)
            combo.setEditText(combo.itemText(selected))


def set_translated_choices(combo, choices, selected=None):
    """Populate a combo with canonical string values, including editable custom values."""
    if not combo.property("translatedChoices"):
        combo.setProperty("translatedChoices", True)
        if combo.isEditable():
            combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        watch_language(combo, lambda: _update_choices(combo))
    with QSignalBlocker(combo):
        combo.clear()
        for source in choices:
            combo.addItem(tr(source), source)
        if selected is not None:
            index = combo.findData(selected)
            if index >= 0:
                combo.setCurrentIndex(index)
            elif combo.isEditable():
                combo.setEditText(selected)


def editable_choice_value(combo):
    """Return a canonical predefined choice or the user's original custom text."""
    index = combo.findText(combo.currentText())
    if index >= 0:
        value = combo.itemData(index)
        if value is not None:
            return value
    return combo.currentText()

