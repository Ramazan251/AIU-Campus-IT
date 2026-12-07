"""Regression coverage for laptop sizing and readable search controls."""
import importlib.util
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
HAS_QT=all(importlib.util.find_spec(name) is not None for name in ('PySide6','barcode','argon2'))
ROOT=Path(__file__).resolve().parents[1]


@unittest.skipUnless(HAS_QT,'Qt/Code128/Argon2 unavailable')
class LaptopLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        from PySide6.QtGui import QFontDatabase
        from inventory_app.style import install_vector_style
        cls.app=QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        install_vector_style(cls.app)
        # Windows' offscreen platform does not enumerate installed system fonts.
        if not QFontDatabase.families():
            for name in ('segoeui.ttf','segoeuib.ttf','seguisb.ttf'):
                path=Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'/name
                if path.is_file():QFontDatabase.addApplicationFont(str(path))

    def setUp(self):
        from inventory_app.db import Database
        from inventory_app.accounts import AccountService
        from inventory_app.mail_service import MailService
        from inventory_app.secure_window import SecureMainWindow
        self.tmp=tempfile.TemporaryDirectory()
        root=Path(self.tmp.name)
        self.db=Database(root/'layout.db');self.db.initialize(seed=False)
        self.db.set_setting('motion_enabled',False)
        mail=MailService(root);accounts=AccountService(self.db,mail)
        password='Layout test passphrase 2026!'
        accounts.register('Layout Test','layout@example.kz',password,password)
        self.window=SecureMainWindow(self.db,ROOT,accounts,accounts.login('layout@example.kz',password),mail)

    def tearDown(self):
        self.window.close();self.window.deleteLater();self.app.processEvents()
        self.db.close();self.tmp.cleanup()

    def fit_screen(self,width,height):
        from PySide6.QtCore import QRect
        screen=SimpleNamespace(availableGeometry=lambda:QRect(0,0,width,height))
        with patch.object(self.window,'screen',return_value=screen):
            self.window._fit_window_to_screen()
        self.window.show();self.app.processEvents()

    def test_laptop_window_leaves_room_for_title_bar(self):
        self.fit_screen(1366,728)
        self.assertLessEqual(self.window.width(),1366)
        self.assertLessEqual(self.window.height()+32,728)
        self.assertLessEqual(self.window.minimumHeight(),620)

    def test_scaled_screen_can_fit_window_and_reach_profile(self):
        self.fit_screen(1024,600)
        self.window.navigate(13);self.app.processEvents()
        self.assertLessEqual(self.window.width(),1024)
        self.assertLessEqual(self.window.height()+32,600)
        self.assertTrue(self.window.logout_button.isVisible())
        profile_scroll=self.window.stack.currentWidget()
        self.assertGreater(profile_scroll.verticalScrollBar().maximum(),0)

    def test_search_text_keeps_full_styled_height_at_minimum_window(self):
        self.fit_screen(1366,728)
        self.window.resize(1000,620);self.app.processEvents()
        search=self.window.global_search
        self.assertGreaterEqual(search.height(),search.sizeHint().height())


if __name__=='__main__':unittest.main(verbosity=2)
