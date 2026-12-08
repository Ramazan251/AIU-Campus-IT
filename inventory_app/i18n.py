"""Live translation of desktop UI captions, with a per-user language preference."""
from functools import lru_cache
import re
from string import Formatter

from PySide6.QtCore import QDateTime, QEvent, QLibraryInfo, QLocale, QObject, QSettings, QSignalBlocker, Qt, QTranslator, Signal, Slot
from PySide6.QtWidgets import (
    QApplication, QAbstractButton, QComboBox, QGroupBox, QHeaderView, QLabel,
    QLineEdit, QMenu, QPlainTextEdit, QTabBar, QTableWidget, QTextEdit, QWidget,
)


LANGUAGES = {"kk": "Қазақша", "ru": "Русский", "en": "English"}
SETTING = "interface/language"


def local_time(value):
    timestamp = QDateTime.fromString(value, Qt.DateFormat.ISODate)
    return timestamp.toLocalTime().toString("yyyy-MM-dd HH:mm") if timestamp.isValid() else value


@lru_cache(maxsize=2)
def _catalog(code):
    from . import i18n_accounts, i18n_analysis, i18n_dialogs, i18n_inventory, i18n_main
    from . import i18n_admin_features, i18n_client_features
    from . import i18n_client_appearance, i18n_client_pages_design, i18n_repair_act

    messages, patterns = {}, {}
    for catalog in (i18n_accounts, i18n_analysis, i18n_dialogs, i18n_inventory, i18n_main,
                    i18n_admin_features, i18n_client_features, i18n_client_appearance,
                    i18n_client_pages_design, i18n_repair_act):
        messages.update(getattr(catalog, code.upper()))
        templates = catalog.TEMPLATES if code == "ru" else catalog.EN_TEMPLATES
        for source, target in templates.items():
            messages[source] = target
            parts = list(Formatter().parse(source))
            expression = []
            names = set()
            for literal, field, _, _ in parts:
                expression.append(re.escape(literal))
                if field:
                    if field in names:
                        expression.append(f"(?P={field})")
                    else:
                        expression.append(f"(?P<{field}>.*?)")
                        names.add(field)
            prefix = parts[0][0] if parts else ""
            patterns.setdefault(prefix[:1], []).append(
                (prefix, re.compile("".join(expression), re.DOTALL), target)
            )
    return messages, patterns


def _translate(text, code):
    if code == "kk" or not text:
        return text
    messages, patterns = _catalog(code)
    if text in messages:
        return messages[text]
    cleaned = text.strip()
    if cleaned in messages and cleaned != text:
        return text.replace(cleaned, messages[cleaned], 1)
    for bucket in (text[:1], ""):
        for prefix, pattern, target in patterns.get(bucket, ()):
            if text.startswith(prefix) and (match := pattern.fullmatch(text)):
                values = match.groupdict()
                # Localize embedded UI labels. Names, locations and other data
                # must retain the exact spelling entered by the user.
                for key in values.keys() & {"field", "feature", "error"}:
                    values[key] = messages.get(values[key], values[key])
                return target.format_map(values)
    return text


def current_language():
    app = QApplication.instance()
    manager = getattr(app, "_aiu_languages", None)
    return manager.code if manager is not None else "kk"


def tr(text):
    return _translate(text, current_language())


def _caption(widget, key, current, setter, code):
    # Preserve the precise original even when two captions share a translation.
    # Qt properties survive wrapper destruction (e.g. auto-created form labels).
    key = "_aiu_lang_" + key
    previous = widget.property(key)
    if previous and current == previous[1] and code == previous[2]:
        return
    source = previous[0] if previous and current == previous[1] else current
    translated = _translate(source, code)
    if source != translated:
        widget.setProperty(key, [source, translated, code])
    elif previous:
        widget.setProperty(key, None)
    if translated != current:
        setter(translated)


class _LanguageManager(QObject):
    changed = Signal()

    def __init__(self, app, settings):
        super().__init__(app)
        self.app = app
        self.settings = settings
        saved = settings.value(SETTING, "kk")
        self.code = saved if saved in LANGUAGES else "kk"
        self._busy = False
        self._qt_translator = None

    def _translate_qt(self):
        self.locale = QLocale(self.code)
        QLocale.setDefault(self.locale)
        if self._qt_translator:
            self.app.removeTranslator(self._qt_translator)
        translator = QTranslator()
        path = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
        if translator.load("qtbase_" + self.code, path):
            self.app.installTranslator(translator)
        self._qt_translator = translator

    def set_language(self, code):
        if code not in LANGUAGES or code == self.code:
            return
        if self.code != "kk":
            self.app.removeEventFilter(self)
        self.code = code
        self.settings.setValue(SETTING, code)
        self.settings.sync()
        self._translate_qt()
        self.changed.emit()
        for widget in self.app.allWidgets():
            self.translate_widget(widget)
            if widget.isVisible():
                widget.update()
        if code != "kk":
            self.app.installEventFilter(self)

    def translate_widget(self, widget, *, text_only=False):
        code = self.code
        if isinstance(widget, (QLabel, QAbstractButton)) and not widget.property("i18nSkipText"):
            _caption(widget, "text", widget.text(), widget.setText, code)
        if text_only:
            return
        if widget.isWindow():
            if widget.locale() != self.locale:
                widget.setLocale(self.locale)
            _caption(widget, "title", widget.windowTitle(), widget.setWindowTitle, code)
        _caption(widget, "help", widget.toolTip(), widget.setToolTip, code)
        _caption(widget, "accessible", widget.accessibleName(), widget.setAccessibleName, code)
        _caption(widget, "description", widget.accessibleDescription(), widget.setAccessibleDescription, code)
        if isinstance(widget, (QLineEdit, QPlainTextEdit, QTextEdit, QComboBox)):
            _caption(widget, "hint", widget.placeholderText(), widget.setPlaceholderText, code)
        elif isinstance(widget, QGroupBox):
            _caption(widget, "group", widget.title(), widget.setTitle, code)
        elif isinstance(widget, QTabBar):
            for index in range(widget.count()):
                _caption(widget, f"tab{index}", widget.tabText(index),
                         lambda text, i=index: widget.setTabText(i, text), code)
        elif isinstance(widget, QMenu):
            for action in widget.actions():
                _caption(action, "text", action.text(), action.setText, code)
                _caption(action, "status", action.statusTip(), action.setStatusTip, code)
        elif isinstance(widget, QTableWidget):
            self._headers(widget, code)

    @staticmethod
    def _headers(table, code):
        for index in range(table.columnCount()):
            item = table.horizontalHeaderItem(index)
            if item:
                _caption(table, f"column{index}", item.text(), item.setText, code)

    def eventFilter(self, obj, event):
        if self._busy or not isinstance(obj, QWidget):
            return False
        kind = event.type()
        if kind not in (QEvent.Type.Show, QEvent.Type.Polish, QEvent.Type.Paint,
                        QEvent.Type.ToolTipChange, QEvent.Type.WindowTitleChange):
            return False
        self._busy = True
        try:
            if kind == QEvent.Type.Paint:
                if isinstance(obj, (QLabel, QAbstractButton)):
                    self.translate_widget(obj, text_only=True)
                elif isinstance(obj, (QTabBar, QLineEdit, QComboBox, QGroupBox, QMenu)):
                    self.translate_widget(obj)
                elif isinstance(parent := obj.parentWidget(), (QPlainTextEdit, QTextEdit)):
                    if obj == parent.viewport():
                        _caption(parent, "hint", parent.placeholderText(), parent.setPlaceholderText, self.code)
                elif isinstance(parent, QHeaderView):
                    table = parent.parentWidget()
                    if isinstance(table, QTableWidget) and parent == table.horizontalHeader():
                        self._headers(table, self.code)
            else:
                self.translate_widget(obj)
        finally:
            self._busy = False
        return False


def install_language(app, settings=None):
    manager = getattr(app, "_aiu_languages", None)
    if manager is None:
        if settings is None:
            settings = QSettings("AIU Student Project", "AIU Campus IT")
        manager = _LanguageManager(app, settings)
        app._aiu_languages = manager
        manager._translate_qt()
        if manager.code != "kk":
            app.installEventFilter(manager)
    return manager


class _LanguageListener(QObject):
    def __init__(self, widget, callback):
        super().__init__(widget)
        self.callback = callback

    @Slot()
    def refresh(self):
        self.callback()


def watch_language(widget, callback):
    """Run a parameterless callback on switches for the lifetime of the widget."""
    manager = install_language(QApplication.instance())
    listener = _LanguageListener(widget, callback)
    manager.changed.connect(listener.refresh)


def language_selector(parent=None):
    manager = install_language(QApplication.instance())
    combo = QComboBox(parent)
    combo.setObjectName("languageSelector")
    combo.setAccessibleName("Интерфейс тілі")
    combo.setToolTip("Интерфейс тілі")
    for code, name in LANGUAGES.items():
        combo.addItem(name, code)

    def sync():
        with QSignalBlocker(combo):
            combo.setCurrentIndex(combo.findData(manager.code))

    sync()
    watch_language(combo, sync)
    combo.currentIndexChanged.connect(lambda index: manager.set_language(combo.itemData(index)))
    return combo
