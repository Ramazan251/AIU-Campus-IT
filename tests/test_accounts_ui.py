"""Real Qt checks: a missing GUI library is a skip, never a pass."""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
HAS_QT=all(importlib.util.find_spec(name) is not None for name in ['PySide6','barcode','argon2'])
ROOT=Path(__file__).resolve().parents[1]

@unittest.skipUnless(HAS_QT,'PySide6/python-barcode unavailable: new GUI not executed')
class AccountGUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        from inventory_app.style import install_vector_style
        cls.app=QApplication.instance() or QApplication([]);install_vector_style(cls.app)
        cls.app.setQuitOnLastWindowClosed(False)
    def setUp(self):
        from inventory_app.db import Database
        from inventory_app.accounts import AccountService
        from inventory_app.mail_service import MailService
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.db=Database(self.root/'test.db');self.db.initialize();self.db.set_setting('motion_enabled',False)
        self.mail=MailService(self.root);self.auth=AccountService(self.db,self.mail)
        self.auth.register('Test Admin','admin@example.kz','A test campus passphrase','A test campus passphrase')
        self.token=self.auth.login('admin@example.kz','A test campus passphrase')
        self.dialogs=[];self.window=None
    def tearDown(self):
        for d in self.dialogs:d.close();d.deleteLater()
        if self.window:self.window.close();self.window.deleteLater()
        self.app.processEvents();self.db.close();self.tmp.cleanup()
    def open_window(self):
        from inventory_app.secure_window import SecureMainWindow
        self.window=SecureMainWindow(self.db,ROOT,self.auth,self.token,self.mail)
        self.window.show();self.app.processEvents();return self.window
    def test_login_registration_reset_tabs(self):
        from inventory_app.account_dialogs import AuthDialog
        d=AuthDialog(self.auth,ROOT);self.dialogs.append(d);d.show();self.app.processEvents()
        self.assertEqual(d.tabs.count(),3)
        for i in range(3):d.tabs.setCurrentIndex(i);self.app.processEvents()
        self.assertFalse(d.grab().isNull())
    def test_all_fifteen_pages_open(self):
        w=self.open_window();self.assertEqual(w.stack.count(),15)
        for i in range(15):w.navigate(i);self.app.processEvents();self.assertEqual(w.stack.currentIndex(),i)
    def test_profile_name_matches_session(self):
        w=self.open_window();w.navigate(13);self.assertEqual(w.profile_name.text(),'Test Admin')
    def test_profile_save_updates_database(self):
        w=self.open_window();w.profile_name.setText('Updated Admin');w.save_profile_account()
        self.assertEqual(self.auth.require(self.token)['full_name'],'Updated Admin')
    def test_sidebar_container_has_correct_name(self):
        from PySide6.QtWidgets import QWidget
        w=self.open_window();self.assertIsNotNone(w.findChild(QWidget,'sidebarNav'))
    def test_invalid_session_constructor_rejected(self):
        from inventory_app.secure_window import SecureMainWindow
        from inventory_app.accounts import SessionError
        with self.assertRaises(SessionError):SecureMainWindow(self.db,ROOT,self.auth,'bad',self.mail)
    def test_logout_revokes_token(self):
        from inventory_app.accounts import SessionError
        w=self.open_window();seen=[];w.sessionClosed.connect(seen.append);w.logout();self.app.processEvents()
        self.assertEqual(seen,[True])
        with self.assertRaises(SessionError):self.auth.require(self.token)
    def test_change_password_dialog_constructs(self):
        from inventory_app.account_dialogs import ChangePasswordDialog
        d=ChangePasswordDialog(self.auth,self.token);self.dialogs.append(d);d.show();self.app.processEvents()
        self.assertFalse(d.grab().isNull())
    def test_smtp_dialog_constructs(self):
        from inventory_app.account_dialogs import SMTPDialog
        d=SMTPDialog(self.auth,self.token,self.mail);self.dialogs.append(d);d.show();self.app.processEvents()
        self.assertEqual(d.port.value(),465)
    def test_report_email_form_does_not_auto_send(self):
        from inventory_app.account_dialogs import EmailReportDialog
        from inventory_app.history_service import HistoryService
        history=HistoryService(self.db,self.auth)
        with patch.object(self.mail,'send') as send:
            d=EmailReportDialog(self.auth,self.token,self.mail,history,[('x.pdf',b'%PDF','application/pdf')]);self.dialogs.append(d);d.show();self.app.processEvents()
            send.assert_not_called()
    def test_history_filter_shows_saved_analysis(self):
        w=self.open_window();w.history.save_analysis(self.token,'ЖИ','UI test',{},[])
        w.history_kind.setCurrentText('ЖИ');w.refresh_history();self.assertEqual(w.history_table.rowCount(),1)
    def test_export_pdf_still_works(self):
        w=self.open_window();dest=self.root/'report.pdf';w.write_pdf_report(dest)
        self.assertTrue(dest.read_bytes().startswith(b'%PDF'))
    def test_smtp_real_failure_shown_in_dialog(self):
        from inventory_app.account_dialogs import AuthDialog
        from PySide6.QtTest import QTest
        d=AuthDialog(self.auth,ROOT);self.dialogs.append(d);d.reset_email.setText('admin@example.kz');d.request_reset()
        for _ in range(200):
            self.app.processEvents()
            if d.worker is None:break
            QTest.qWait(10)
        self.assertIsNone(d.worker);self.assertIn('Пошта бапталмаған',d.feedback.text())
