"""Client requests stay with their account through status updates and upgrades."""
import os
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4

from inventory_app.accounts import AccountError, AccountService, SessionError
from inventory_app.campus_service import CampusService
from inventory_app.client_portal import ClientPortal
from inventory_app.db import Database
from inventory_app.history_service import HistoryService
from tools.migrate_postgres import SOURCE_COLUMNS, inspect_sqlite


PASSWORD = "Campus portal test password 2026"
REQUEST = dict(title="Projector", location="305", description="No image on the screen")


def add_monitor(db, number, location, status="Қолданыста"):
    return db.add_asset(dict(
        inventory_no=number, serial_no="SN-" + number, name="Үлкен монитор",
        category="Монитор", department="IT", owner="Private Staff", location=location,
        status=status, notes="Internal note",
    ))


def register_client(accounts, admin_token, email):
    user = accounts.register("Campus User", email, PASSWORD, PASSWORD)
    accounts.activate(admin_token, user["id"], True)
    return accounts.login(email, PASSWORD)


class ClientPortalTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.db = Database(self.root / "test.db")
        self.addCleanup(self.db.close)
        self.db.initialize(seed=False)
        self.accounts = AccountService(self.db)
        self.accounts.register("Admin User", "admin@example.org", PASSWORD, PASSWORD)
        self.admin = self.accounts.login("admin@example.org", PASSWORD)
        self.token = register_client(self.accounts, self.admin, "one@example.org")
        self.portal = ClientPortal(self.db, self.root, self.accounts, self.token)
        self.campus = CampusService(self.db, self.root)

    def test_account_identity_and_admin_workflow(self):
        token_two = register_client(self.accounts, self.admin, "two@example.org")
        second = ClientPortal(self.db, self.root, self.accounts, token_two)
        self.campus.create_ticket({**REQUEST, "reporter": "Campus User"})
        first_id = self.portal.submit_ticket(**REQUEST)
        second_id = second.submit_ticket(**REQUEST)
        self.assertEqual({row["id"] for row in self.campus.tickets()}, {1, first_id, second_id})
        record = self.campus.ticket(first_id)
        self.assertEqual(record["reporter"], "Campus User")
        self.assertEqual(record["reporter_user_id"], self.accounts.require(self.token)["id"])
        self.assertFalse(record["blocks_use"])
        self.assertEqual(record["status"], "Жаңа")
        self.accounts.update_profile(self.token, "Renamed Client", "")
        self.campus.update_ticket(first_id, status="Аяқталды", resolution="HDMI cable replaced", assignee="IT Technician")
        history = self.portal.my_tickets()
        self.assertEqual([row["id"] for row in history], [first_id])
        self.assertEqual((history[0]["status"], history[0]["resolution"]), ("Аяқталды", "HDMI cable replaced"))
        self.assertEqual([row["id"] for row in second.my_tickets()], [second_id])
        self.assertEqual(len(self.campus.ticket_events(first_id)), 2)

    def test_invalid_input_does_not_create_ticket_or_event(self):
        for field, value in (("title", " "), ("description", ""), ("location", ""),
                             ("title", "a" * 161), ("description", "a" * 4001)):
            with self.subTest(field=field, size=len(value)), self.assertRaises(ValueError):
                self.portal.submit_ticket(**{**REQUEST, field: value})
        self.assertEqual(self.campus.tickets(), [])
        with self.db._lock:
            self.assertEqual(self.db._conn.execute("SELECT COUNT(*) FROM ticket_events").fetchone()[0], 0)

    def test_catalog_projects_and_searches_only_public_fields(self):
        monitor = add_monitor(self.db, "MON-1", "Қабат 3")
        add_monitor(self.db, "MON-2", "207", "Жөндеуде")
        expected = dict(id=monitor, inventory_no="MON-1", name="Үлкен монитор",
                        category="Монитор", location="Қабат 3", status="Қолданыста")
        self.assertEqual(self.portal.catalog("ҮЛКЕН", "Монитор", "Қолданыста"), [expected])
        self.assertEqual(self.portal.catalog("қабат"), [expected])
        self.assertEqual(len(self.portal.catalog("mon-")), 2)
        add_monitor(self.db, "MON-3", "207")
        self.assertEqual(self.portal.catalog_rooms(), [
            {"location": "207", "equipment_count": 2}, {"location": "Қабат 3", "equipment_count": 1},
        ])
        self.assertEqual(self.portal.catalog(location="Қабат 3"), [expected])
        self.assertEqual(self.portal.catalog(location="Қабат"), [])
        for private_value in ("Private Staff", "SN-MON-1", "Internal note"):
            with self.subTest(private_value=private_value):
                self.assertEqual(self.portal.catalog(private_value), [])

    def test_linked_tickets_use_actual_asset_location_and_requested_priority(self):
        monitor = add_monitor(self.db, "MON-1", "Қабат 3")
        ticket = self.portal.submit_ticket(**REQUEST, asset_id=monitor, priority="Жоғары")
        view = self.portal.my_tickets()[0]
        self.assertEqual(view["id"], ticket)
        self.assertEqual((view["asset_id"], view["location"], view["priority"]), (monitor, "Қабат 3", "Жоғары"))
        self.assertIn("MON-1", view["asset_label"])
        self.assertFalse(self.campus.ticket(ticket)["blocks_use"])
        for invalid in ({"asset_id": 999}, {"asset_id": 0}, {"asset_id": True}, {"priority": "invalid"}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.portal.submit_ticket(**REQUEST, **invalid)
        self.assertEqual(len(self.campus.tickets()), 1)

    def test_conversation_scoped_to_owner_until_and_after_ticket_closes(self):
        ticket = self.portal.submit_ticket(**REQUEST)
        second_token = register_client(self.accounts, self.admin, "two@example.org")
        second = ClientPortal(self.db, self.root, self.accounts, second_token)
        for other_id in (ticket, 999):
            with self.subTest(other_id=other_id):
                with self.assertRaises(AccountError):
                    second.ticket_events(other_id)
                with self.assertRaises(AccountError):
                    second.add_comment(other_id, "Someone else's ticket")
        for invalid in ("   ", "Х" * 2001):
            with self.assertRaises(ValueError):
                self.portal.add_comment(ticket, invalid)
        self.assertEqual(len(self.portal.ticket_events(ticket)), 1)
        with self.db._transaction() as conn:
            conn.execute("UPDATE service_tickets SET updated_at='2001-01-01' WHERE id=?", (ticket,))
        comment_id = self.portal.add_comment(ticket, "  I tried another cable.  ")
        event = self.campus.ticket_events(ticket)[0]
        self.assertEqual((event["id"], event["actor"], event["message"]),
                         (comment_id, "Campus User", "I tried another cable."))
        self.assertEqual(self.portal.my_tickets()[0]["updated_at"], event["happened_at"])
        self.campus.update_ticket(ticket, status="Аяқталды", resolution="New projector installed", assignee="IT Technician")
        with self.assertRaises(AccountError):
            self.portal.add_comment(ticket, "One more")
        events = self.portal.ticket_events(ticket)
        self.assertEqual(len(events), 3)
        self.assertIn("New projector installed", events[0]["message"])
        self.assertEqual(events[1]["id"], comment_id)

    def test_invalid_admin_and_revoked_sessions(self):
        for token in ("", self.admin):
            with self.assertRaises(AccountError):
                ClientPortal(self.db, self.root, self.accounts, token)
        ticket = self.portal.submit_ticket(**REQUEST)
        self.accounts.activate(self.admin, self.accounts.require(self.token)["id"], False)
        with self.assertRaises(SessionError):
            self.portal.my_tickets()
        with self.assertRaises(SessionError):
            self.portal.submit_ticket(**REQUEST)
        with self.assertRaises(SessionError):
            self.portal.catalog()
        with self.assertRaises(SessionError):
            self.portal.catalog_rooms()
        with self.assertRaises(SessionError):
            self.portal.ticket_events(ticket)
        with self.assertRaises(SessionError):
            self.portal.add_comment(ticket, "Text")
        self.assertEqual(len(self.campus.tickets()), 1)

    def test_upgrade_never_assigns_old_tickets_by_display_name(self):
        legacy = self.campus.create_ticket({**REQUEST, "reporter": "Campus User"})
        HistoryService(self.db, self.accounts)
        with self.db._transaction() as conn:
            conn.execute("DROP INDEX idx_tickets_reporter_user")
            conn.execute("ALTER TABLE service_tickets DROP COLUMN reporter_user_id")
        owner = SOURCE_COLUMNS["service_tickets"].index("reporter_user_id")
        self.assertIsNone(inspect_sqlite(self.db.path).rows["service_tickets"][0][owner])
        upgraded = ClientPortal(self.db, self.root, self.accounts, self.token)
        self.assertEqual(upgraded.my_tickets(), [])
        self.assertIsNone(self.campus.ticket(legacy)["reporter_user_id"])
        new = upgraded.submit_ticket(**REQUEST)
        backup = self.db.backup(self.root / "backup.db")
        snapshot = inspect_sqlite(backup)
        owners = {row[0]: row[owner] for row in snapshot.rows["service_tickets"]}
        self.assertEqual(owners, {legacy: None, new: self.accounts.require(self.token)["id"]})


@unittest.skipUnless(os.environ.get("AIU_TEST_POSTGRES_URL"), "Disposable PostgreSQL schema required")
class PostgresClientPortalTests(unittest.TestCase):
    def test_owner_column_upgrade_and_portable_backup(self):
        from psycopg import sql
        from inventory_app.postgres_db import PostgresDatabase

        schema = "client_portal_test_" + uuid4().hex
        db = PostgresDatabase(os.environ["AIU_TEST_POSTGRES_URL"], schema=schema)
        self.addCleanup(db.close)
        self.addCleanup(lambda: db._raw.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema))))
        with tempfile.TemporaryDirectory() as folder:
            db.initialize(seed=False)
            accounts = AccountService(db)
            accounts.register("Admin User", "admin@example.org", PASSWORD, PASSWORD)
            admin = accounts.login("admin@example.org", PASSWORD)
            token = register_client(accounts, admin, "one@example.org")
            campus = CampusService(db, folder)
            legacy = campus.create_ticket({**REQUEST, "reporter": "Campus User"})
            db._raw.execute("ALTER TABLE service_tickets DROP COLUMN reporter_user_id")
            db.initialize(seed=False)
            portal = ClientPortal(db, folder, accounts, token)
            self.assertEqual(portal.my_tickets(), [])
            monitor = add_monitor(db, "PG-1", "Қабат 3")
            self.assertEqual(portal.catalog_rooms(), [{"location": "Қабат 3", "equipment_count": 1}])
            self.assertEqual([r["id"] for r in portal.catalog("қабат", "Монитор", "Қолданыста", "Қабат 3")], [monitor])
            new = portal.submit_ticket(**REQUEST, asset_id=monitor, priority="Жоғары")
            comment_id = portal.add_comment(new, "HDMI tested")
            self.assertEqual(portal.ticket_events(new)[0]["id"], comment_id)
            campus.update_ticket(new, status="Аяқталды", resolution="Fixed", assignee="IT Technician")
            self.assertEqual([r["resolution"] for r in portal.my_tickets()], ["Fixed"])
            backup = db.backup(Path(folder) / "portable.db")
            index = SOURCE_COLUMNS["service_tickets"].index("reporter_user_id")
            rows = inspect_sqlite(backup).rows["service_tickets"]
            self.assertEqual({r[0]: r[index] for r in rows}, {legacy: None, new: accounts.require(token)["id"]})
