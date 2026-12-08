"""Structured service history, conservative upgrades and live translations in both workspaces."""
import os
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4

from inventory_app import i18n_client_features, i18n_dialogs, i18n_main
from inventory_app.accounts import AccountService
from inventory_app.campus_service import CampusService
from inventory_app.client_portal import ClientPortal
from inventory_app.db import Database
from inventory_app.history_service import HistoryService
from inventory_app.ticket_history import CLAIMED, event_text
from tests.test_client_portal import PASSWORD, REQUEST, register_client
from tools.migrate_postgres import SOURCE_COLUMNS, inspect_sqlite, migrate_sqlite


class TicketEventHistoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = Database(self.root / "source.db")
        self.addCleanup(self.db.close)
        self.db.initialize(seed=False)
        self.accounts = AccountService(self.db)
        self.accounts.register("Admin", "admin@example.org", PASSWORD, PASSWORD)
        admin = self.accounts.login("admin@example.org", PASSWORD)
        self.token = register_client(self.accounts, admin, "client@example.org")
        self.portal = ClientPortal(self.db, self.root, self.accounts, self.token)
        self.campus = CampusService(self.db, self.root)
        self.ticket = self.portal.submit_ticket(**{**REQUEST, "title": "Жаңа"})
        self.portal.add_comment(self.ticket, CLAIMED)
        self.campus.claim_ticket(self.ticket, "Аяқталды")
        self.campus.update_ticket(self.ticket, status="Аяқталды", assignee="Аяқталды", priority="Жоғары",
                                  resolution="Төмен\n{assignee}", actor="Жаңа", blocks_use=False)

    def test_typed_events_keep_user_fields_and_lookalike_notes(self):
        events = self.portal.ticket_events(self.ticket)
        self.assertEqual(events, self.campus.ticket_events(self.ticket))
        changed, claimed, note, opened = events
        en = {**i18n_dialogs.EN, **i18n_main.EN, **i18n_client_features.EN}
        translate = lambda text: en.get(text, text)
        self.assertEqual(event_text(opened, translate), "Ticket opened. Жаңа")
        self.assertEqual(event_text(note, translate), CLAIMED)
        self.assertEqual(event_text(claimed, translate), "Work started on the ticket.")
        self.assertEqual(event_text(changed, translate),
                         "In progress → Completed; assignee: Аяқталды; priority: High; blocks use: no. Төмен\n{assignee}")
        self.assertEqual(changed["actor"], "Жаңа")
        self.assertEqual(event_text(changed, str), changed["message"])

    def test_older_schema_retains_untyped_user_words_and_recovers_classic_system_history(self):
        classic = self.campus.create_ticket({**REQUEST, "reporter": "Office"})
        self.campus.claim_ticket(classic, "Орындалуда")
        self.campus.update_ticket(classic, status="Аяқталды", assignee="Орындалуда", resolution="Жаңа")
        HistoryService(self.db, self.accounts)
        with self.db._transaction() as conn:
            conn.execute("ALTER TABLE ticket_events DROP COLUMN event_data")
        snapshot = inspect_sqlite(self.db.path)
        index = SOURCE_COLUMNS["ticket_events"].index("event_data")
        self.assertTrue(all(row[index] is None for row in snapshot.rows["ticket_events"]))
        self.campus.initialize_schema()
        self.campus.initialize_schema()
        updated, claimed, opened = self.campus.ticket_events(classic)
        self.assertEqual((updated["system_event"]["assignee"], updated["system_event"]["resolution"]),
                         ("Орындалуда", "Жаңа"))
        self.assertEqual(claimed["system_event"]["kind"], "claimed")
        self.assertEqual(opened["system_event"]["kind"], "opened")
        events = self.portal.ticket_events(self.ticket)
        self.assertIsNone(events[2]["system_event"])
        self.assertEqual(event_text(events[2], str), CLAIMED)
        self.assertEqual(events[-1]["system_event"]["kind"], "opened")

    @unittest.skipUnless(os.environ.get("AIU_TEST_POSTGRES_URL"), "Disposable PostgreSQL required")
    def test_postgresql_portable_round_trip_and_upgrade(self):
        from psycopg import sql
        from inventory_app.postgres_db import PostgresDatabase

        HistoryService(self.db, self.accounts)
        source = self.db.backup(self.root / "source-backup.db")
        schema = "test_event_history_" + uuid4().hex
        dsn = os.environ["AIU_TEST_POSTGRES_URL"]
        pg = PostgresDatabase(dsn, schema=schema)
        self.addCleanup(pg.close)
        self.addCleanup(lambda: pg._raw.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema))))
        migrate_sqlite(source, dsn, schema=schema)
        campus = CampusService(pg, self.root)
        expected = self.portal.ticket_events(self.ticket)
        self.assertEqual(campus.ticket_events(self.ticket), expected)
        portable = Database(pg.backup(self.root / "from-pg.db"))
        self.addCleanup(portable.close)
        self.assertEqual(CampusService(portable, self.root).ticket_events(self.ticket), expected)
        with pg._transaction() as conn:
            conn.execute("ALTER TABLE ticket_events DROP COLUMN event_data")
        pg.initialize(seed=False)
        updated = campus.ticket_events(self.ticket)
        self.assertEqual(updated[-1]["system_event"]["kind"], "opened")
        self.assertIsNone(updated[2]["system_event"])

    def test_live_switch_updates_both_open_history_widgets(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PySide6.QtCore import QSettings
            from PySide6.QtWidgets import QApplication, QPlainTextEdit
        except ImportError:
            self.skipTest("PySide6 required for UI check")
        from inventory_app.client_window import ClientWindow
        from inventory_app.i18n import install_language
        from inventory_app.premium_dialogs import TicketDialog

        app = QApplication.instance() or QApplication([])
        settings = QSettings(str(self.root / "ui.ini"), QSettings.Format.IniFormat)
        manager = install_language(app, settings)
        old_settings, old_language = manager.settings, manager.code
        manager.settings = settings
        self.addCleanup(setattr, manager, "settings", old_settings)
        self.addCleanup(manager.set_language, old_language)
        client = ClientWindow(self.db, self.root, self.accounts, self.token, None)
        self.addCleanup(client.close)
        client.open_ticket(self.ticket)
        admin = TicketDialog([], self.campus.ticket(self.ticket))
        self.addCleanup(admin.close)
        admin.add_activity(lambda: self.campus.ticket_events(self.ticket))
        history = admin.findChild(QPlainTextEdit, "ticketHistory")
        for lang, opened, changed in (("ru", "Заявка открыта. Жаңа", "исполнитель: Аяқталды"),
                                      ("en", "Ticket opened. Жаңа", "assignee: Аяқталды"),
                                      ("kk", "Өтінім ашылды. Жаңа", "орындаушы: Аяқталды")):
            with self.subTest(lang=lang):
                manager.set_language(lang)
                app.processEvents()
                for widget in (client.activity, history):
                    value = widget.toPlainText()
                    self.assertIn(opened, value)
                    self.assertIn(changed, value)
                    self.assertIn(CLAIMED, value)
                    self.assertIn("Төмен\n{assignee}", value)
