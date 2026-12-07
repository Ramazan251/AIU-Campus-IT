"""Keyboard, validation and small-window regressions for the account form.

All account data is temporary; these tests never send email.
"""
import importlib.util
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
HAS_QT = all(importlib.util.find_spec(name) is not None
             for name in ('PySide6', 'barcode', 'argon2'))
ROOT = Path(__file__).resolve().parents[1]
PASSWORD = 'Account form test passphrase 2026!'


@unittest.skipUnless(HAS_QT, 'Qt/account dependencies are not installed')
class AccountFormTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtGui import QFontDatabase
        from PySide6.QtWidgets import QApplication
        from inventory_app.style import install_vector_style
        from inventory_app.themes import default_theme, stylesheet
        from inventory_app.premium_widgets import premium_css

        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        install_vector_style(cls.app)
        # Windows' offscreen platform has no system font database by default.
        # Load the real UI font so layout measurements include actual glyphs.
        if os.name == 'nt' and os.environ.get('QT_QPA_PLATFORM') == 'offscreen':
            font_dir = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
            for filename in ('segoeui.ttf', 'segoeuib.ttf'):
                if (font_dir / filename).is_file():
                    QFontDatabase.addApplicationFont(str(font_dir / filename))
        cls.previous_stylesheet = cls.app.styleSheet()
        cls.app.setStyleSheet(stylesheet(default_theme()) + premium_css(default_theme()))

    @classmethod
    def tearDownClass(cls):
        cls.app.setStyleSheet(cls.previous_stylesheet)

    def setUp(self):
        from inventory_app.accounts import AccountService
        from inventory_app.db import Database

        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / 'auth-form.db')
        self.db.initialize(seed=False)
        self.accounts = AccountService(self.db)
        self.dialogs = []

    def tearDown(self):
        from PySide6.QtCore import QCoreApplication, QEvent

        for dialog in self.dialogs:
            self.wait_for(lambda: dialog.worker is None)
            dialog.close()
            dialog.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        self.db.close()
        self.tmp.cleanup()

    def wait_for(self, condition, timeout=12):
        from PySide6.QtTest import QTest

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if condition():
                return
            QTest.qWait(10)
        self.fail('Account form operation did not finish')

    def dialog(self):
        from inventory_app.account_dialogs import AuthDialog

        dialog = AuthDialog(self.accounts, ROOT)
        self.dialogs.append(dialog)
        dialog.show()
        dialog.activateWindow()
        self.app.processEvents()
        return dialog

    def fill_registration(self, dialog):
        dialog.register_name.setText('Тест пайдаланушы')
        dialog.register_email.setText('new@example.kz')
        dialog.register_password.setText(PASSWORD)
        dialog.register_confirm.setText(PASSWORD)

    def press_enter(self, edit):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest

        edit.setFocus()
        QTest.keyClick(edit, Qt.Key.Key_Return)
        self.app.processEvents()

    def test_visible_account_links_and_password_control(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QLineEdit, QToolButton

        dialog = self.dialog()
        dialog.resize(520, 480)
        self.app.processEvents()
        for action, destination in (
                (dialog.register_back, 0), (dialog.registration_link, 1),
                (dialog.register_back, 0), (dialog.recovery_link, 2),
                (dialog.recovery_back, 0)):
            dialog.tabs.currentWidget().ensureWidgetVisible(action)
            self.assertTrue(action.isVisible())
            QTest.mouseClick(action, Qt.MouseButton.LeftButton)
            self.assertEqual(dialog.tabs.currentIndex(), destination)
            self.app.processEvents()

        toggle = dialog.login_password.findChild(QToolButton)
        toggle.setFocus()
        QTest.keyClick(toggle, Qt.Key.Key_Space)
        self.assertEqual(dialog.login_password.echoMode(), QLineEdit.EchoMode.Normal)
        QTest.mouseClick(toggle, Qt.MouseButton.LeftButton)
        self.assertEqual(dialog.login_password.echoMode(), QLineEdit.EchoMode.Password)
        dialog.registration_link.setFocus()
        QTest.keyClick(dialog.registration_link, Qt.Key.Key_Return)
        self.assertEqual(dialog.tabs.currentIndex(), 1)

    def test_enter_in_confirmation_registers_once_with_optional_department_empty(self):
        dialog = self.dialog()
        self.fill_registration(dialog)
        with patch.object(self.accounts, 'register', wraps=self.accounts.register) as register:
            self.press_enter(dialog.register_confirm)
            self.wait_for(lambda: dialog.worker is None)
            register.assert_called_once()
        self.assertEqual(self.db._conn.execute('SELECT COUNT(*) FROM app_users').fetchone()[0], 1)
        self.assertEqual(dialog.tabs.currentIndex(), 0)
        self.assertEqual(dialog.login_email.text(), 'new@example.kz')
        self.assertEqual(dialog.register_password.text(), '')
        self.assertEqual(dialog.register_confirm.text(), '')
        self.assertEqual(dialog.feedback.property('status'), 'success')
        token = self.accounts.login('new@example.kz', PASSWORD)
        self.assertEqual(self.accounts.require(token)['department'], '')

    def test_enter_in_login_attempts_authentication_once(self):
        self.accounts.register('Тест әкімші', 'admin@example.kz', PASSWORD, PASSWORD)
        dialog = self.dialog()
        dialog.login_email.setText('admin@example.kz')
        dialog.login_password.setText('incorrect password')
        with patch.object(self.accounts, 'login', wraps=self.accounts.login) as login:
            self.press_enter(dialog.login_password)
            self.wait_for(lambda: dialog.worker is None)
            login.assert_called_once()
        self.assertEqual(self.db._conn.execute(
            'SELECT failures FROM auth_attempts WHERE email=?', ('admin@example.kz',)
        ).fetchone()[0], 1)
        self.assertIsNone(dialog.token)
        self.assertEqual(dialog.feedback.property('status'), 'error')

    def test_invalid_registration_email_focuses_field_without_starting_worker(self):
        dialog = self.dialog()
        self.fill_registration(dialog)
        dialog.register_email.setText('not-an-email')
        with patch.object(self.accounts, 'register') as register:
            dialog.register_button.click()
            self.app.processEvents()
            register.assert_not_called()
        self.assertIsNone(dialog.worker)
        self.assertFalse(self.accounts.has_users())
        self.assertIs(self.app.focusWidget(), dialog.register_email)
        self.assertTrue(dialog.register_email.property('invalid'))
        self.assertEqual(dialog.feedback.property('status'), 'error')

    def test_mismatched_password_focuses_confirmation_without_creating_account(self):
        dialog = self.dialog()
        self.fill_registration(dialog)
        dialog.register_confirm.setText('A different passphrase')
        with patch.object(self.accounts, 'register') as register:
            dialog.register_button.click()
            self.app.processEvents()
            register.assert_not_called()
        self.assertIs(self.app.focusWidget(), dialog.register_confirm)
        self.assertTrue(dialog.register_confirm.property('invalid'))
        self.assertIn('сәйкес', dialog.feedback.text())
        self.assertFalse(self.accounts.has_users())

    def test_overlong_password_is_rejected_instead_of_silently_truncated(self):
        dialog = self.dialog()
        self.fill_registration(dialog)
        dialog.register_password.setText('x' * 129)
        dialog.register_confirm.setText('x' * 129)
        dialog.register_button.click()
        self.assertFalse(self.accounts.has_users())
        self.assertIsNone(dialog.worker)
        self.assertTrue(dialog.register_password.property('invalid'))
        self.assertIn('12–128', dialog.feedback.text())

    def test_overlong_name_and_email_cannot_create_truncated_account(self):
        dialog = self.dialog()
        self.fill_registration(dialog)
        dialog.register_name.setText('А' * 101)
        dialog.register_button.click()
        self.assertTrue(dialog.register_name.property('invalid'))
        dialog.register_name.setText('Тест пайдаланушы')
        valid_maximum_email = 'a' * 64 + '@' + 'b' * 63 + '.' + 'c' * 63 + '.' + 'd' * 61
        self.assertEqual(len(valid_maximum_email), 254)
        dialog.register_email.setText(valid_maximum_email + 'e')
        dialog.register_button.click()
        self.assertTrue(dialog.register_email.property('invalid'))
        self.assertFalse(self.accounts.has_users())
        self.assertIsNone(dialog.worker)

    def test_unicode_password_is_not_cut_at_qt_utf16_boundary(self):
        dialog = self.dialog()
        self.fill_registration(dialog)
        password = '\U0001f510' * 128
        dialog.register_password.setText(password)
        dialog.register_confirm.setText(password)
        self.assertEqual(dialog.register_password.text(), password)
        dialog.register_button.click()
        self.wait_for(lambda: dialog.worker is None)
        token = self.accounts.login('new@example.kz', password)
        self.assertEqual(self.accounts.require(token)['email'], 'new@example.kz')

    def test_registration_clears_old_login_password_and_remasks_password_fields(self):
        dialog = self.dialog()
        dialog.login_password.setText('An old account password')
        self.fill_registration(dialog)
        dialog.register_password.visibility_toggle.setChecked(True)
        dialog.register_confirm.visibility_toggle.setChecked(True)
        dialog.register_button.click()
        self.wait_for(lambda: dialog.worker is None)
        self.assertEqual(dialog.login_password.text(), '')
        for edit in (dialog.register_password, dialog.register_confirm, dialog.login_password):
            self.assertFalse(edit.visibility_toggle.isChecked())
        self.assertFalse(dialog.registration_notice.isHidden())
        self.assertIn('Әкімші аккаунты дайын', dialog.registration_notice.text())

    def test_pending_registration_notice_survives_tab_changes_and_approval_allows_login(self):
        admin = self.accounts.register('Тест әкімші', 'admin@example.kz', PASSWORD, PASSWORD)
        token = self.accounts.login(admin['email'], PASSWORD)
        dialog = self.dialog()
        dialog.tabs.setCurrentIndex(1)
        self.fill_registration(dialog)
        dialog.register_button.click()
        self.wait_for(lambda: dialog.worker is None)
        self.assertIn('Әкімші растауы қажет', dialog.registration_notice.text())
        dialog.tabs.setCurrentIndex(2)
        dialog.tabs.setCurrentIndex(0)
        self.assertFalse(dialog.registration_notice.isHidden())
        dialog.login_email.setText('someone@example.kz')
        self.assertTrue(dialog.registration_notice.isHidden())
        dialog.login_email.setText('new@example.kz')
        dialog.login_password.setText(PASSWORD)
        dialog.login_button.click()
        self.wait_for(lambda: dialog.worker is None)
        self.assertIsNone(dialog.token)
        self.assertIn('әлі белсенді емес', dialog.feedback.text())
        staff = next(user for user in self.accounts.users(token) if user['email'] == 'new@example.kz')
        self.accounts.activate(token, staff['id'], True)
        dialog.login_button.click()
        self.wait_for(lambda: dialog.worker is None)
        self.assertEqual(self.accounts.require(dialog.token)['id'], staff['id'])

    def test_duplicate_email_keeps_registration_editable_without_new_account(self):
        self.accounts.register('Тест әкімші', 'new@example.kz', PASSWORD, PASSWORD)
        dialog = self.dialog()
        dialog.tabs.setCurrentIndex(1)
        self.fill_registration(dialog)
        dialog.register_email.setText(' NEW@EXAMPLE.KZ ')
        dialog.register_button.click()
        self.wait_for(lambda: dialog.worker is None)
        self.assertEqual(self.db._conn.execute('SELECT COUNT(*) FROM app_users').fetchone()[0], 1)
        self.assertEqual(dialog.tabs.currentIndex(), 1)
        self.assertTrue(dialog.tabs.isEnabled())
        self.assertIn('Бұл пошта тіркелген', dialog.feedback.text())
        self.assertEqual(dialog.register_name.text(), 'Тест пайдаланушы')

    def test_switching_tabs_clears_error_feedback(self):
        dialog = self.dialog()
        dialog.register_button.click()
        self.assertEqual(dialog.feedback.property('status'), 'error')
        dialog.tabs.setCurrentIndex(0)
        self.app.processEvents()
        self.assertEqual(dialog.feedback.text(), '')
        self.assertNotEqual(dialog.feedback.property('status'), 'error')

    def test_enter_in_reset_confirmation_submits_reset_once(self):
        dialog = self.dialog()
        dialog.tabs.setCurrentIndex(2)
        dialog.reset_email.setText('admin@example.kz')
        dialog.reset_code.setText('12345678')
        dialog.reset_new.setText(PASSWORD)
        dialog.reset_confirm.setText(PASSWORD)
        # Visiting the secondary button must not steal the dialog's default
        # action when focus returns to a password field.
        dialog.send_reset.setFocus()
        self.app.processEvents()
        # Recovery dispatch is checked independently of any SMTP provider.
        with patch.object(self.accounts, 'reset_password', return_value=None) as reset:
            self.press_enter(dialog.reset_confirm)
            self.wait_for(lambda: dialog.worker is None)
            reset.assert_called_once_with('admin@example.kz', '12345678', PASSWORD, PASSWORD)
        self.assertEqual(dialog.tabs.currentIndex(), 0)
        self.assertEqual(dialog.reset_new.text(), '')
        self.assertEqual(dialog.reset_code.text(), '')

    def test_enter_in_reset_email_requests_code_without_submitting_password(self):
        dialog = self.dialog()
        dialog.tabs.setCurrentIndex(2)
        dialog.reset_email.setText('admin@example.kz')
        # Valid reset values make an accidental default-button submission
        # observable, rather than stopping at validation.
        dialog.reset_code.setText('12345678')
        dialog.reset_new.setText(PASSWORD)
        dialog.reset_confirm.setText(PASSWORD)
        with patch.object(self.accounts, 'request_reset', return_value='Код сұралды') as request, \
                patch.object(self.accounts, 'reset_password') as reset:
            self.press_enter(dialog.reset_email)
            self.wait_for(lambda: dialog.worker is None)
            request.assert_called_once_with('admin@example.kz')
            reset.assert_not_called()
        self.assertEqual(dialog.tabs.currentIndex(), 2)
        self.assertIs(self.app.focusWidget(), dialog.reset_code)

    def test_failed_login_can_be_retried_successfully_with_enter(self):
        self.accounts.register('Тест әкімші', 'admin@example.kz', PASSWORD, PASSWORD)
        dialog = self.dialog()
        dialog.login_email.setText('admin@example.kz')
        dialog.login_password.setText('incorrect password')
        self.press_enter(dialog.login_password)
        self.wait_for(lambda: dialog.worker is None)
        self.assertEqual(dialog.feedback.property('status'), 'error')
        self.assertTrue(dialog.tabs.isEnabled())
        dialog.login_password.setText(PASSWORD)
        self.press_enter(dialog.login_password)
        self.wait_for(lambda: dialog.worker is None)
        self.assertIsNotNone(dialog.token)
        self.assertEqual(self.accounts.require(dialog.token)['email'], 'admin@example.kz')
        self.assertEqual(dialog.login_password.text(), '')
        self.assertFalse(dialog.isVisible())

    def test_small_window_keeps_all_tab_actions_reachable_by_scrolling(self):
        from PySide6.QtCore import QPoint, QRect
        from PySide6.QtWidgets import QScrollArea

        dialog = self.dialog()
        dialog.resize(520, 480)
        self.app.processEvents()
        self.assertLessEqual(dialog.width(), 520)
        self.assertLessEqual(dialog.height(), 480)
        for index, button in enumerate((dialog.login_button, dialog.register_button, dialog.reset_button)):
            with self.subTest(tab=index):
                dialog.tabs.setCurrentIndex(index)
                self.app.processEvents()
                tab = dialog.tabs.widget(index)
                scroll = tab if isinstance(tab, QScrollArea) else tab.findChild(QScrollArea)
                self.assertIsNotNone(scroll)
                scroll.ensureWidgetVisible(button)
                self.app.processEvents()
                bounds = QRect(button.mapTo(scroll.viewport(), QPoint()), button.size())
                self.assertTrue(scroll.viewport().rect().contains(bounds),
                                f'Action outside scroll viewport: {bounds}')
                self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
