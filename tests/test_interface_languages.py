"""Switching the desktop language must preserve input and keep selectors in sync."""
import importlib.util
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class LanguageCatalogTests(unittest.TestCase):
    def test_translations_cover_the_same_messages_and_preserve_placeholders(self):
        from string import Formatter
        from inventory_app import i18n_accounts, i18n_analysis, i18n_dialogs, i18n_inventory, i18n_main

        def fields(template):
            return {name for _, name, _, _ in Formatter().parse(template) if name}

        for catalog in (i18n_accounts, i18n_analysis, i18n_dialogs, i18n_inventory, i18n_main):
            with self.subTest(catalog=catalog.__name__):
                self.assertEqual(catalog.RU.keys(), catalog.EN.keys())
                self.assertEqual(catalog.TEMPLATES.keys(), catalog.EN_TEMPLATES.keys())
                for translations in (catalog.TEMPLATES, catalog.EN_TEMPLATES):
                    for source, target in translations.items():
                        self.assertEqual(fields(source), fields(target), source)


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "Qt is required")
class InterfaceLanguageTests(unittest.TestCase):
    def setUp(self):
        from PySide6.QtCore import QLocale, QSettings
        from PySide6.QtWidgets import QApplication, QWidget
        from inventory_app.i18n import install_language

        self.app = QApplication.instance() or QApplication([])
        self.saved_locale = QLocale()
        self.temp = TemporaryDirectory()
        self.settings = QSettings(str(Path(self.temp.name) / "language.ini"), QSettings.Format.IniFormat)
        self.previous = getattr(self.app, "_aiu_languages", None)
        self.manager = install_language(self.app, self.settings)
        self.old_settings, self.old_code = self.manager.settings, self.manager.code
        self.manager.settings = self.settings
        self.manager.set_language("kk")
        self.window = QWidget()

    def tearDown(self):
        from PySide6.QtCore import QLocale

        self.window.close()
        self.window.deleteLater()
        self.manager.set_language(self.old_code)
        self.manager.settings = self.old_settings
        if self.previous is None:
            self.app.removeEventFilter(self.manager)
            self.app.removeTranslator(self.manager._qt_translator)
            del self.app._aiu_languages
            self.manager.deleteLater()
        QLocale.setDefault(self.saved_locale)
        self.temp.cleanup()

    def test_three_languages_round_trip_and_late_captions(self):
        from PySide6.QtWidgets import QLabel, QLineEdit, QMenu, QTableWidget, QTableWidgetItem, QVBoxLayout
        from inventory_app.i18n import language_selector

        layout = QVBoxLayout(self.window)
        first = language_selector(self.window)
        second = language_selector(self.window)
        caption = QLabel("Кіру")
        entry = QLineEdit("Жабдықтар")
        entry.setPlaceholderText("Санат")
        table = QTableWidget(0, 1)
        table.setHorizontalHeaderItem(0, QTableWidgetItem("Санат"))
        menu = QMenu(self.window)
        action = menu.addAction("Жабдықтар")
        for widget in (first, second, caption, entry, table):
            layout.addWidget(widget)
        self.window.show()
        self.app.processEvents()
        self.assertEqual([first.itemText(i) for i in range(first.count())], ["Қазақша", "Русский", "English"])

        for code, login, category, equipment in (
            ("ru", "Войти", "Категория", "Оборудование"),
            ("en", "Sign in", "Category", "Equipment"),
            ("kk", "Кіру", "Санат", "Жабдықтар"),
            ("en", "Sign in", "Category", "Equipment"),
        ):
            first.setCurrentIndex(first.findData(code))
            self.app.processEvents()
            self.assertEqual(second.currentData(), code)
            self.assertEqual(caption.text(), login)
            self.assertEqual(table.horizontalHeaderItem(0).text(), category)
            self.assertEqual(entry.placeholderText(), category)
            self.assertEqual(action.text(), equipment)
            self.assertEqual(entry.text(), "Жабдықтар")
        caption.setText("Санат")
        caption.repaint()
        self.assertEqual(caption.text(), "Category")
        late = QLabel("Жабдықтар", self.window)
        layout.addWidget(late)
        late.show()
        self.app.processEvents()
        self.assertEqual(late.text(), "Equipment")
        second.setCurrentIndex(second.findData("kk"))
        self.assertEqual(caption.text(), "Санат")
        self.assertEqual(late.text(), "Жабдықтар")

    def test_preferences_can_be_read_by_a_new_manager(self):
        from PySide6.QtCore import QSettings
        from inventory_app.i18n import SETTING, _LanguageManager

        self.manager.set_language("en")
        fresh = QSettings(self.settings.fileName(), QSettings.Format.IniFormat)
        self.assertEqual(_LanguageManager(self.app, fresh).code, "en")
        fresh.setValue(SETTING, "unknown")
        self.assertEqual(_LanguageManager(self.app, fresh).code, "kk")
