"""Account management through the real service and the administrator's directory."""
import importlib.util
import os
from pathlib import Path
import unittest
from unittest.mock import patch
from uuid import uuid4

from inventory_app.accounts import AccountError, AccountService, SessionError
from inventory_app.db import Database


ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "Campus permissions test passphrase"
HAS_QT = all(importlib.util.find_spec(package) for package in ("PySide6", "barcode"))


class AdminManagementTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.addCleanup(self.db.close)
        self.db.initialize(seed=False)
        self.accounts = AccountService(self.db)
        self.admin = self.accounts.register("First Admin", "admin@example.test", PASSWORD, PASSWORD)
        self.token = self.accounts.login(self.admin["email"], PASSWORD)
        self.client = self.accounts.register("Campus Client", "client@example.test", PASSWORD, PASSWORD)

    def test_role_change_applies_on_next_login_across_services_and_is_audited(self):
        accounts, uid = self.accounts, self.client["id"]
        accounts.activate(self.token, uid, True)
        second_service = AccountService(self.db)
        previous = second_service.login(self.client["email"], PASSWORD)
        accounts.set_admin_role(self.token, uid, is_admin=True)
        with self.assertRaises(SessionError):
            second_service.require(previous)
        promoted = second_service.login(self.client["email"], PASSWORD)
        self.assertEqual(second_service.require(promoted, admin=True)["id"], uid)
        accounts.set_admin_role(self.token, uid, is_admin=True)
        self.assertTrue(second_service.require(promoted, admin=True)["is_admin"])
        accounts.set_admin_role(self.token, uid, is_admin=False)
        with self.assertRaises(SessionError):
            second_service.require(promoted)
        client_token = accounts.login(self.client["email"], PASSWORD)
        self.assertFalse(accounts.require(client_token)["is_admin"])
        actions = self.db._conn.execute(
            "SELECT user_id,action,details FROM account_events WHERE action IN (?,?) ORDER BY id",
            ("Әкімші рөлі берілді", "Клиент рөлі берілді"),
        ).fetchall()
        self.assertEqual([a['action'] for a in actions], ["Әкімші рөлі берілді", "Клиент рөлі берілді"])
        self.assertTrue(all(a['user_id'] == self.admin["id"] and str(uid) in a['details'] for a in actions))

    def test_client_pending_and_self_changes_are_denied(self):
        accounts = self.accounts
        with self.assertRaises(AccountError):
            accounts.set_admin_role(self.token, self.client["id"], is_admin=True)
        with self.assertRaises(AccountError):
            accounts.set_admin_role(self.token, self.admin["id"], is_admin=False)
        with self.assertRaises(AccountError):
            accounts.activate(self.token, self.admin["id"], False)
        with self.assertRaises(AccountError):
            accounts.set_admin_role(self.token, str(self.admin["id"]), is_admin=False)
        with self.assertRaises(AccountError):
            accounts.activate(self.token, str(self.admin["id"]), False)
        accounts.activate(self.token, self.client["id"], True)
        client_token = accounts.login(self.client["email"], PASSWORD)
        with self.assertRaises(AccountError):
            accounts.set_admin_role(client_token, self.client["id"], is_admin=True)
        self.assertTrue(accounts.require(self.token, admin=True)["active"])

    def test_account_changes_reject_invalid_boolean_flags(self):
        for value in ("false", "true", 0, 1, None):
            with self.subTest(value=value):
                with self.assertRaises(AccountError):
                    self.accounts.activate(self.token, self.client["id"], value)
                with self.assertRaises(AccountError):
                    self.accounts.set_admin_role(self.token, self.client["id"], is_admin=value)
        client = self.accounts.users(self.token)[1]
        self.assertFalse(client["active"])
        self.assertFalse(client["is_admin"])

    @unittest.skipUnless(HAS_QT, "Requires the desktop UI")
    def test_directory_filters_approval_confirmation_and_role_actions(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QMessageBox
        from inventory_app.account_management import AccountManagementDialog

        app = QApplication.instance() or QApplication([])
        dialog = AccountManagementDialog(self.accounts, self.token)
        self.addCleanup(dialog.close)
        dialog.show()
        app.processEvents()
        dialog.search.setText("CAMPUS")
        self.assertEqual(dialog.user_table.rowCount(), 1)
        self.assertFalse(dialog.role_button.isEnabled())
        self.assertTrue(dialog.status_button.isEnabled())
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No):
            dialog.status_button.click()
        self.assertFalse(self.accounts.users(self.token)[1]['active'])
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
            dialog.status_button.click()
            dialog.role_button.click()
        self.assertTrue(self.accounts.users(self.token)[1]['is_admin'])
        self.assertTrue(self.accounts.users(self.token)[1]['active'])
        dialog.role_filter.setCurrentIndex(dialog.role_filter.findData('Клиент'))
        self.assertEqual(dialog.user_table.rowCount(), 0)
        self.assertTrue(dialog.empty_state.isVisible())
        dialog.role_filter.setCurrentIndex(0)
        dialog.status_filter.setCurrentIndex(dialog.status_filter.findData('Белсенді емес'))
        self.assertEqual(dialog.user_table.rowCount(), 0)
        dialog.status_filter.setCurrentIndex(0)
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
            dialog.role_button.click()
            dialog.status_button.click()
        self.assertFalse(self.accounts.users(self.token)[1]['is_admin'])
        self.assertFalse(self.accounts.users(self.token)[1]['active'])
        dialog.search.setText("ADMIN@EXAMPLE")
        self.assertFalse(dialog.status_button.isEnabled())
        self.assertFalse(dialog.role_button.isEnabled())

    @unittest.skipUnless(HAS_QT, "Requires the desktop UI")
    def test_admin_can_open_directory_from_sidebar(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QDialog
        from inventory_app.account_management import AccountManagementDialog
        from inventory_app.secure_window import SecureMainWindow

        app = QApplication.instance() or QApplication([])
        window = SecureMainWindow(self.db, ROOT, self.accounts, self.token, None)
        try:
            window.show()
            app.processEvents()
            self.assertTrue(window.manage_users_button.isVisible())
            with patch.object(AccountManagementDialog, "exec", return_value=QDialog.DialogCode.Accepted) as opened:
                window.manage_users_button.click()
            opened.assert_called_once()
        finally:
            window.close()


@unittest.skipUnless(os.environ.get("AIU_TEST_POSTGRES_URL"), "Requires a PostgreSQL test database")
class PostgresRolesTests(unittest.TestCase):
    def test_directory_permissions_on_postgresql(self):
        from psycopg import sql
        from inventory_app.postgres_db import PostgresDatabase

        schema = "roles_test_" + uuid4().hex
        db = PostgresDatabase(os.environ["AIU_TEST_POSTGRES_URL"], schema=schema)
        self.addCleanup(db.close)
        self.addCleanup(lambda: db._raw.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema))))
        db.initialize(seed=False)
        accounts = AccountService(db)
        original = accounts.register("Admin User", "admin@example.test", PASSWORD, PASSWORD)
        token = accounts.login("admin@example.test", PASSWORD)
        client = accounts.register("Client User", "client@example.test", PASSWORD, PASSWORD)
        accounts.activate(token, client["id"], True)
        old_session = accounts.login(client["email"], PASSWORD)
        accounts.set_admin_role(token, client["id"], is_admin=True)
        with self.assertRaises(SessionError):
            accounts.require(old_session)
        promoted = accounts.login(client["email"], PASSWORD)
        self.assertTrue(accounts.require(promoted, admin=True)["is_admin"])
        accounts.set_admin_role(promoted, original["id"], is_admin=False)
        with self.assertRaises(SessionError):
            accounts.set_admin_role(token, client["id"], is_admin=False)
        self.assertTrue(accounts.require(promoted, admin=True)["is_admin"])
