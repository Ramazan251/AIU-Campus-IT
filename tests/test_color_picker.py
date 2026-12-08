"""Real Qt tests for the visual palette. Missing Qt is SKIPPED, never a pass."""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
HAS_QT = importlib.util.find_spec('PySide6') is not None
HAS_APP = HAS_QT and importlib.util.find_spec('barcode') is not None
ROOT = Path(__file__).resolve().parents[1]

@unittest.skipUnless(HAS_QT, 'PySide6 unavailable; palette GUI not executed')
class PaletteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_recent_colors_are_valid_unique_and_limited(self):
        from inventory_app.color_palette import clean_recent
        self.assertEqual(clean_recent(['#aabbcc', '#AABBCC', 'bad', None]), ['#AABBCC'])
        self.assertEqual(clean_recent('invalid'), [])
        self.assertEqual(len(clean_recent([f'#{i:06x}' for i in range(12)])), 8)

    def test_color_tile_updates_without_input_field(self):
        from inventory_app.color_palette import ColorSwatchButton
        from PySide6.QtWidgets import QLineEdit
        b = ColorSwatchButton('Фон', '#EEEEEE'); b.set_color('#356c91')
        self.assertEqual(b.color_value, '#356C91')
        self.assertFalse(b.findChildren(QLineEdit));self.assertFalse(b.icon().isNull())
        b.deleteLater()

    def test_dialog_has_no_mandatory_code_field(self):
        from inventory_app.color_palette import ColorPaletteDialog
        from PySide6.QtWidgets import QLineEdit
        d = ColorPaletteDialog('Фон', '#E9EFF3')
        self.assertEqual(len(d.swatch_buttons), 24)
        self.assertFalse(d.findChildren(QLineEdit));d.deleteLater()

    def test_swatch_click_selects_color(self):
        from inventory_app.color_palette import ColorPaletteDialog, SWATCHES
        d = ColorPaletteDialog('Фон', '#E9EFF3')
        d.swatch_buttons[8].click()
        self.assertEqual(d.selected_color(), SWATCHES[8][1]);d.deleteLater()

    def test_cancel_and_original_button(self):
        from inventory_app.color_palette import ColorPaletteDialog
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QDialog
        d = ColorPaletteDialog('Фон', '#E9EFF3')
        d.set_color(QColor('#356C91'));d.previous.click()
        self.assertEqual(d.selected_color(), '#E9EFF3')
        d.reject();self.assertEqual(d.result(), QDialog.DialogCode.Rejected);d.deleteLater()

    def test_keyboard_changes_palette(self):
        from inventory_app.color_palette import SaturationValueArea
        from PySide6.QtGui import QColor
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt
        w = SaturationValueArea(QColor('#356C91'));w.show()
        before = w.saturation;QTest.keyClick(w, Qt.Key.Key_Left)
        self.assertLess(w.saturation, before);w.close();w.deleteLater()

    def test_preview_renders(self):
        from inventory_app.color_palette import ThemePreview
        from inventory_app.themes import default_theme
        p = ThemePreview();p.resize(300,220);p.show()
        p.set_theme(default_theme('Шалфей жасыл'));self.app.processEvents()
        self.assertFalse(p.grab().isNull());p.close();p.deleteLater()


@unittest.skipUnless(HAS_APP, 'PySide6/python-barcode unavailable; editor GUI not executed')
class EditorIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from inventory_app.db import Database
        from inventory_app.premium_window import PremiumMainWindow
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name)/'colors.db');self.db.initialize(seed=False)
        self.db.set_setting('motion_enabled', False)
        self.win = PremiumMainWindow(self.db, ROOT)
        self.win.navigate(6);self.win.show();self.app.processEvents()

    def tearDown(self):
        self.win.close();self.win.deleteLater();self.app.processEvents()
        self.db.close();self.tmp.cleanup()

    def test_advanced_codes_hidden_and_save_restore(self):
        self.assertTrue(self.win.advanced_colors.isHidden())
        self.assertEqual(len(self.win.color_buttons), 10)
        self.win.color_edits['primary'].setText('#397B68')
        self.win.use_editor_theme(True)
        self.assertEqual(self.db.get_setting('theme')['colors']['primary'], '#397B68')
        self.win.color_edits['primary'].setText('#78648F');self.win.restore_theme()
        self.assertEqual(self.win.color_edits['primary'].text(), '#397B68')

    def test_pinned_design_button_and_preset_preview_save_restore(self):
        from PySide6.QtCore import QPoint
        from inventory_app.themes import PRESETS

        window = self.win
        window.resize(1280, 720)
        window.navigate(0)
        design = window.nav_buttons[6]
        self.assertTrue(design.isVisible())
        design.click()
        self.app.processEvents()
        self.assertEqual(window.stack.currentIndex(), 6)
        viewport = window.stack.currentWidget().viewport()
        for control in (window.preview_colors_button, window.save_colors_button, window.restore_colors_button):
            self.assertTrue(viewport.rect().contains(control.mapTo(viewport, QPoint(1, 1))))
        combo = window.preset_combo
        window.font_spin.setValue(15)
        index = combo.findData('Шалфей жасыл')
        combo.setCurrentIndex(index)
        self.assertEqual(window.font_spin.value(), 15)
        window.color_edits['primary'].setText('#12')
        self.assertEqual(combo.currentIndex(), -1)
        self.assertFalse(window.preview_colors_button.isEnabled())
        self.assertFalse(window.save_colors_button.isEnabled())
        combo.setCurrentIndex(index)
        self.assertEqual(window.editor_theme()['colors'], PRESETS['Шалфей жасыл'])
        self.assertTrue(window.preview_colors_button.isEnabled())
        stored = self.db.get_setting('theme', None)
        window.preview_colors_button.click()
        self.assertEqual(window.theme['name'], 'Шалфей жасыл')
        self.assertEqual(self.db.get_setting('theme', None), stored)
        window.save_colors_button.click()
        saved = self.db.get_setting('theme')
        self.assertEqual(saved, window.editor_theme())
        combo.setCurrentIndex(combo.findData('Жылы кеңсе'))
        window.preview_colors_button.click()
        self.assertEqual(window.theme['name'], 'Жылы кеңсе')
        window.restore_colors_button.click()
        self.assertEqual(window.editor_theme(), saved)
        self.assertEqual(window.theme, saved)

    def test_cancel_leaves_editor_and_theme_unchanged(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtGui import QColor
        from inventory_app.color_palette import ColorPaletteDialog
        before = self.win.editor_theme()
        def reject():
            d = self.win.findChildren(ColorPaletteDialog)[-1]
            d.set_color(QColor('#78648F'));d.reject()
        QTimer.singleShot(0, reject);self.win.choose_color('primary')
        self.assertEqual(self.win.editor_theme(), before)

    def test_accepted_choice_updates_preview_and_recent_only(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtGui import QColor
        from inventory_app.color_palette import ColorPaletteDialog
        stored = self.db.get_setting('theme', None)
        def accept():
            d = self.win.findChildren(ColorPaletteDialog)[-1]
            d.set_color(QColor('#78648F'));d.accept()
        QTimer.singleShot(0, accept);self.win.choose_color('primary')
        self.assertEqual(self.win.palette_preview.theme['colors']['primary'], '#78648F')
        self.assertEqual(self.db.get_setting('recent_colors')[0], '#78648F')
        self.assertEqual(self.db.get_setting('theme', None), stored)

if __name__ == '__main__':
    unittest.main(verbosity=2)
