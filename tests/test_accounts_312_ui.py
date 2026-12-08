"""Actual widget/click/worker tests. A missing Qt installation is a SKIP.
Run CHECK_31_2.bat on the Windows computer; all accounts live in temporary DBs.
"""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
HAS_QT=all(importlib.util.find_spec(s) is not None for s in ('PySide6','barcode','argon2'))
ROOT=Path(__file__).resolve().parents[1]
PASSWORD='UI test campus passphrase 2026!'
NEW_PASSWORD='UI changed campus passphrase 2026!'

@unittest.skipUnless(HAS_QT,'Real Qt/Code128 not installed: GUI interaction tests not executed')
class AccountFlowUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        from inventory_app.style import install_vector_style
        cls.app=QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False);install_vector_style(cls.app)
    def setUp(self):
        from inventory_app.db import Database
        from inventory_app.accounts import AccountService
        from inventory_app.mail_service import MailService
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.db=Database(self.root/'ui_test.db');self.db.initialize()
        self.db.set_setting('motion_enabled',False)
        self.mail=MailService(self.root);self.auth=AccountService(self.db,self.mail)
        self.widgets=[];self.controllers=[]
    def wait(self,predicate,timeout=12000):
        from PySide6.QtTest import QTest
        import time
        end=time.monotonic()+timeout/1000
        while time.monotonic()<end:
            self.app.processEvents()
            if predicate():return
            QTest.qWait(10)
        self.fail('Qt operation did not finish within timeout')
    def tearDown(self):
        for w in list(self.widgets):
            if getattr(w,'worker',None):self.wait(lambda:getattr(w,'worker',None) is None)
            try:w.close();w.deleteLater()
            except RuntimeError:pass
        for c in self.controllers:
            if c.window:
                window=c.window;window.close();window.deleteLater();c.window=None
            if c.login_dialog:c.login_dialog.close();c.login_dialog.deleteLater();c.login_dialog=None
            c.deleteLater()
        self.app.processEvents();self.db.close();self.tmp.cleanup()
    def click(self,button):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        QTest.mouseClick(button,Qt.MouseButton.LeftButton)
    def seed(self):
        self.auth.register('UI Әкімші','admin@example.kz',PASSWORD,PASSWORD,'IT')
        return self.auth.login('admin@example.kz',PASSWORD)
    def dialog(self):
        from inventory_app.account_dialogs import AuthDialog
        d=AuthDialog(self.auth,ROOT);self.widgets.append(d);d.show();self.app.processEvents();return d
    def window(self):
        from inventory_app.secure_window import SecureMainWindow
        token=self.seed();w=SecureMainWindow(self.db,ROOT,self.auth,token,self.mail)
        self.widgets.append(w);w.show();self.app.processEvents();return w
    def test_register_click_saves_account_and_selects_login(self):
        d=self.dialog();d.register_name.setText('UI Тіркелген')
        d.register_email.setText('new@example.kz');d.register_department.setText('IT')
        d.register_password.setText(PASSWORD);d.register_confirm.setText(PASSWORD)
        self.click(d.register_button);self.wait(lambda:d.worker is None)
        self.assertTrue(self.auth.has_users());self.assertEqual(d.tabs.currentIndex(),0)
        self.assertEqual(d.login_email.text(),'new@example.kz');self.assertEqual(d.register_password.text(),'')
    def test_register_bad_confirmation_shows_feedback_without_user(self):
        d=self.dialog();d.register_name.setText('UI Тіркелген');d.register_email.setText('new@example.kz')
        d.register_password.setText(PASSWORD);d.register_confirm.setText('other password')
        self.click(d.register_button);self.wait(lambda:d.worker is None)
        self.assertFalse(self.auth.has_users());self.assertIn('сәйкес',d.feedback.text())
    def test_bad_login_keeps_dialog_and_has_feedback(self):
        self.seed();d=self.dialog();d.tabs.setCurrentIndex(0)
        d.login_email.setText('admin@example.kz');d.login_password.setText('bad-password')
        self.click(d.login_button);self.wait(lambda:d.worker is None)
        self.assertIsNone(d.token);self.assertIn('дұрыс емес',d.feedback.text())
    def test_controller_login_reaches_full_main_window(self):
        from inventory_app.account_controller import AccountController
        self.seed();c=AccountController(self.app,self.db,ROOT,self.auth,self.mail);self.controllers.append(c)
        c.show_login();d=c.login_dialog;d.login_email.setText('admin@example.kz');d.login_password.setText(PASSWORD)
        self.click(d.login_button);self.wait(lambda:c.window is not None)
        self.assertEqual(c.window.stack.count(),15);self.assertIn('3.1.2',c.window.windowTitle())
    def test_client_logout_then_admin_login_opens_distinct_workspaces(self):
        from unittest.mock import Mock, patch
        from inventory_app.account_controller import AccountController
        from inventory_app.accounts import AccountError, SessionError
        from inventory_app.client_window import ClientWindow
        from inventory_app.secure_window import SecureMainWindow

        admin_token = self.seed()
        client = self.auth.register('UI Клиент', 'client@example.kz', PASSWORD, PASSWORD)
        self.auth.activate(admin_token, client['id'], True)
        controller = AccountController(self.app, self.db, ROOT, self.auth, self.mail)
        self.controllers.append(controller)
        controller.show_login()

        def sign_in(email):
            dialog = controller.login_dialog
            dialog.login_email.setText(email)
            dialog.login_password.setText(PASSWORD)
            self.click(dialog.login_button)
            self.wait(lambda: controller.window is not None)

        sign_in('client@example.kz')
        self.assertIsInstance(controller.window, ClientWindow)
        client_token = controller.window.token
        with self.assertRaises(AccountError):
            SecureMainWindow(self.db, ROOT, self.auth, client_token, self.mail)
        controller.mobile_qr = Mock()
        controller.mobile_qr.resume_if_enabled.return_value = True
        with patch.object(controller, '_mobile_ticket_id') as latest_ticket:
            controller._refresh_mobile_tickets()
            latest_ticket.assert_not_called()
        controller.window.logout()
        self.wait(lambda: controller.login_dialog is not None)
        with self.assertRaises(SessionError):
            self.auth.require(client_token)
        sign_in('admin@example.kz')
        self.assertIsInstance(controller.window, SecureMainWindow)
        self.assertEqual(controller.window.stack.count(), 15)

    def test_removing_admin_rights_closes_the_open_admin_workspace(self):
        from inventory_app.accounts import SessionError

        window = self.window()
        closed = []
        window.sessionClosed.connect(closed.append)
        with self.db._transaction() as conn:
            conn.execute('UPDATE app_users SET is_admin=0 WHERE id=?', (window.user['id'],))
        window.navigate(13)
        self.assertEqual(closed, [True])
        self.assertFalse(window.isVisible())
        with self.assertRaises(SessionError):
            self.auth.require(window.token)

    def test_prepared_report_rechecks_admin_rights_before_sending(self):
        from unittest.mock import patch
        from inventory_app.account_dialogs import EmailReportDialog

        window = self.window()
        dialog = EmailReportDialog(self.auth, window.token, self.mail, window.history,
                                   [('test.pdf', b'%PDF', 'application/pdf')], window)
        dialog.recipient.setText('recipient@example.kz')
        with self.db._transaction() as conn:
            conn.execute('UPDATE app_users SET is_admin=0 WHERE id=?', (window.user['id'],))
        with patch.object(self.mail, 'send') as send:
            dialog.submit()
            self.wait(lambda: dialog.worker is None)
            send.assert_not_called()
        self.assertFalse(dialog.sent)

    def test_profile_edit_saves_and_refreshes_chip(self):
        w=self.window();w.navigate(13);w.profile_name.setText('Өзгерген UI есім')
        w.profile_department.setText('Кітапхана');w.save_profile_account()
        self.assertEqual(w.user_chip.text(),'Өзгерген UI есім')
        self.assertEqual(self.auth.require(w.token)['department'],'Кітапхана')
    def test_password_submit_changes_password(self):
        from inventory_app.account_dialogs import ChangePasswordDialog
        token=self.seed();d=ChangePasswordDialog(self.auth,token);self.widgets.append(d);d.show()
        d.old.setText(PASSWORD);d.new.setText(NEW_PASSWORD);d.confirm.setText(NEW_PASSWORD)
        self.click(d.save);self.wait(lambda:d.worker is None)
        self.assertEqual(d.old.text(),'');self.auth.login('admin@example.kz',NEW_PASSWORD)
    def test_history_action_search_clear(self):
        w=self.window();w.navigate(14)
        self.auth.update_profile(w.token,'Өзгертілген UI','IT')
        w.refresh_history_actions();w.history_kind.setCurrentText('Аккаунт')
        w.history_action.setCurrentText('Профиль өзгерді');w.refresh_history()
        self.assertEqual(w.history_table.rowCount(),1)
        w.history_query.setText('NO SUCH EVENT');w.refresh_history()
        self.assertEqual(w.history_table.rowCount(),0);self.assertEqual(w.history_detail.toPlainText(),'')
        w.clear_history_filters();self.assertGreater(w.history_table.rowCount(),0)
    def test_background_callback_runs_in_gui_thread(self):
        from PySide6.QtCore import QThread
        w=self.window();seen=[]
        w.run_task(lambda:42,lambda value:seen.append((value,QThread.currentThread()==self.app.thread())),'test')
        self.wait(lambda:len(seen)==1);self.assertEqual(seen,[(42,True)])
    def test_logout_revokes_cached_connection(self):
        from inventory_app.accounts import SessionError
        w=self.window();connection=w.db._conn;seen=[];w.sessionClosed.connect(seen.append)
        w.logout();self.app.processEvents();self.assertEqual(seen,[True])
        with self.assertRaises(SessionError):connection.execute('SELECT 1')
    def test_no_smtp_shows_error_not_success(self):
        self.seed();d=self.dialog();d.tabs.setCurrentIndex(2);d.reset_email.setText('admin@example.kz')
        self.click(d.send_reset);self.wait(lambda:d.worker is None)
        self.assertIn('Пошта бапталмаған',d.feedback.text())

if __name__=='__main__':unittest.main(verbosity=2)
