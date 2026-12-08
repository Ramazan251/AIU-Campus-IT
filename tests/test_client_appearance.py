"""Personal themes, session permissions and desktop preview behavior."""
import os
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4

from inventory_app.accounts import AccountError, AccountService
from inventory_app.client_portal import ClientPortal
from inventory_app.db import Database
from inventory_app.themes import default_theme
from tests.test_client_portal import PASSWORD, register_client

DARK = "Түнгі графит"
SAGE = "Шалфей жасыл"


def setup_accounts(db, root):
    db.initialize(seed=False)
    accounts = AccountService(db)
    accounts.register("Administrator", "admin@example.org", PASSWORD, PASSWORD)
    admin = accounts.login("admin@example.org", PASSWORD)
    token = register_client(accounts, admin, "client@example.org")
    return accounts, admin, ClientPortal(db, root, accounts, token)


class ClientAppearanceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.db = Database(self.root / "theme.db")
        self.addCleanup(self.db.close)
        self.accounts, self.admin, self.portal = setup_accounts(self.db, self.root)

    def test_per_account_persistence_and_fallback(self):
        other_token = register_client(self.accounts, self.admin, "other@example.org")
        other = ClientPortal(self.db, self.root, self.accounts, other_token)
        fallback = default_theme(SAGE)
        fallback["font_size"] = 16
        self.db.set_setting("theme", fallback)
        self.assertEqual(self.portal.appearance_theme(), fallback)
        self.portal.set_appearance(DARK)
        self.assertEqual(other.appearance_theme(), fallback)
        self.assertEqual(self.db.get_setting("theme"), fallback)
        reopened = Database(self.db.path)
        self.addCleanup(reopened.close)
        accounts = AccountService(reopened)
        client = ClientPortal(reopened, self.root, accounts, accounts.login("client@example.org", PASSWORD))
        self.assertEqual(client.appearance_theme(), default_theme(DARK))
        self.assertEqual(client.set_appearance(None), fallback)
        self.assertEqual(self.portal.appearance_settings(), (None, fallback))

    def test_corrupt_preference_and_revocation(self):
        uid = self.portal.current_user()["id"]
        self.db.set_setting(f"client_theme:{uid}", {"invalid": True})
        self.assertEqual(self.portal.appearance_theme(), default_theme())
        with self.assertRaises(ValueError):
            self.portal.set_appearance("theme:another_account")
        self.accounts.activate(self.admin, uid, False)
        with self.assertRaises(AccountError):
            self.portal.set_appearance(DARK)
        with self.assertRaises(AccountError):
            self.portal.appearance_theme()
        self.assertEqual(self.db.get_setting(f"client_theme:{uid}"), {"invalid": True})

    def test_preview_cancel_save_and_reset_by_keyboard(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PySide6.QtCore import Qt
            from PySide6.QtTest import QTest
            from PySide6.QtWidgets import QApplication, QDialog
        except ImportError as exc:
            self.skipTest(str(exc))
        from inventory_app.client_appearance import ClientAppearanceDialog
        app = QApplication.instance() or QApplication([])
        app.setQuitOnLastWindowClosed(False)
        dialog = ClientAppearanceDialog(self.portal)
        previews = []
        dialog.themePreviewed.connect(previews.append)
        dialog.show()
        app.processEvents()
        dark = dialog.options[DARK]
        dark.setFocus()
        QTest.keyClick(dark, Qt.Key.Key_Space)
        self.assertEqual(previews[-1], default_theme(DARK))
        self.assertEqual(self.portal.appearance_theme(), default_theme())
        QTest.keyClick(dialog, Qt.Key.Key_Escape)
        self.assertEqual(previews[-1], default_theme())
        self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
        dialog = ClientAppearanceDialog(self.portal)
        dialog.options[DARK].click()
        dialog.buttons.action_button.click()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(self.portal.appearance_theme(), default_theme(DARK))
        dialog = ClientAppearanceDialog(self.portal)
        self.assertTrue(dialog.options[DARK].isChecked())
        dialog.options[None].click()
        dialog.buttons.action_button.click()
        self.assertEqual(self.portal.appearance_theme(), default_theme())


@unittest.skipUnless(os.environ.get("AIU_TEST_POSTGRES_URL"), "Disposable PostgreSQL schema required")
class PostgresAppearanceTests(unittest.TestCase):
    def test_preferences_are_account_scoped_on_postgres(self):
        from psycopg import sql
        from inventory_app.postgres_db import PostgresDatabase

        schema = "client_theme_" + uuid4().hex
        db = PostgresDatabase(os.environ["AIU_TEST_POSTGRES_URL"], schema=schema)
        self.addCleanup(db.close)
        self.addCleanup(lambda: db._raw.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema))))
        with tempfile.TemporaryDirectory() as folder:
            accounts, admin, client = setup_accounts(db, folder)
            other = ClientPortal(db, folder, accounts, register_client(accounts, admin, "peer@example.org"))
            client.set_appearance(DARK)
            self.assertEqual(client.appearance_theme(), default_theme(DARK))
            self.assertEqual(other.appearance_theme(), default_theme())
            self.assertIsNone(db.get_setting("theme"))
            self.assertEqual(client.set_appearance(None), other.appearance_theme())
