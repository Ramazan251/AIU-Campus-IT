"""Completion acts use the authorized ticket, recorded closure and historical asset identity."""
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from inventory_app.accounts import AccountError, AccountService, AuthenticatedDatabase
from inventory_app.campus_service import CampusService
from inventory_app.client_portal import ClientPortal
from inventory_app.db import Database
from inventory_app.history_service import HistoryService
from tests.test_client_portal import PASSWORD, REQUEST, add_monitor, register_client
from tools.migrate_postgres import SOURCE_COLUMNS, inspect_sqlite, migrate_sqlite


FIRST = '2040-01-03T10:45:00+00:00'
SECOND = '2040-01-08T12:20:00+00:00'


class RepairActDataTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.db = Database(self.root / 'campus.db')
        self.addCleanup(self.db.close)
        self.db.initialize(seed=False)
        self.accounts = AccountService(self.db)
        self.accounts.register('Admin User', 'admin@example.org', PASSWORD, PASSWORD)
        self.admin = self.accounts.login('admin@example.org', PASSWORD)
        self.token = register_client(self.accounts, self.admin, 'one@example.org')
        self.portal = ClientPortal(self.db, self.root, self.accounts, self.token)
        self.campus = CampusService(AuthenticatedDatabase(self.db, self.accounts, self.admin), self.root)
        self.accounts.update_profile(self.token, 'Campus User', 'Library')

    def close_ticket(self, ticket_id, stamp=FIRST, **overrides):
        changes = dict(status='Аяқталды', resolution='HDMI cable replaced', assignee='Tech One', actor='Admin One')
        with patch('inventory_app.campus_service.now', return_value=stamp):
            self.campus.update_ticket(ticket_id, **{**changes, **overrides})

    def clear_snapshot(self, ticket_id):
        with self.db._transaction() as conn:
            conn.execute('UPDATE service_tickets SET repair_act_snapshot=NULL,updated_at=? WHERE id=?',
                         (SECOND, ticket_id))

    def test_snapshot_survives_asset_and_profile_changes_but_uses_saved_corrections(self):
        monitor = add_monitor(self.db, 'MON-1', '305')
        ticket = self.portal.submit_ticket(**REQUEST, asset_id=monitor)
        self.close_ticket(ticket)
        first = self.campus.repair_act(ticket)
        self.assertEqual(first, self.portal.repair_act(ticket))
        for key, value in dict(act_number=f'IT-{ticket:04d}', completed_at=FIRST, closed_by='Admin One',
                               reporter='Campus User', reporter_department='Library', assignee='Tech One',
                               title=REQUEST['title'], description=REQUEST['description'],
                               resolution='HDMI cable replaced', asset_name='Үлкен монитор', inventory_no='MON-1',
                               serial_no='SN-MON-1', category='Монитор', location='305', is_room=False).items():
            with self.subTest(field=key):
                self.assertEqual(first[key], value)
        self.assertNotIn('repair_act_snapshot', self.portal.my_tickets()[0])
        self.assertNotIn('repair_act_snapshot', self.campus.ticket(ticket))
        self.assertNotIn('repair_act_snapshot', self.campus.tickets()[0])
        self.assertNotIn('reporter_user_id', first)
        self.assertNotIn('owner', first)
        self.accounts.update_profile(self.token, 'New Name', 'New department')
        self.db.delete_asset(monitor)
        self.close_ticket(ticket, stamp=SECOND, actor='Editor', resolution='HDMI port repaired', assignee='Tech Two')
        corrected = self.portal.repair_act(ticket)
        self.assertEqual(corrected, {**first, 'assignee': 'Tech Two', 'resolution': 'HDMI port repaired'})
        self.campus.update_ticket(ticket, status='Қаралуда', resolution='Inspect again')
        with self.assertRaises(ValueError):
            self.portal.repair_act(ticket)
        with self.assertRaisesRegex(ValueError, 'маманның аты-жөнін'):
            self.close_ticket(ticket, stamp=SECOND, actor='Closer Two', assignee='')
        self.close_ticket(ticket, stamp=SECOND, actor='Closer Two', assignee='Tech Three')
        latest = self.campus.repair_act(ticket)
        self.assertEqual((latest['act_number'], latest['completed_at'], latest['closed_by']),
                         (first['act_number'], SECOND, 'Closer Two'))
        self.assertEqual((latest['inventory_no'], latest['serial_no'], latest['assignee'], latest['is_room']),
                         ('MON-1', '', 'Tech Three', False))
        self.assertEqual(latest['reporter_department'], 'New department')

    def test_closed_only_own_only_and_fresh_authorization(self):
        ticket = self.portal.submit_ticket(**REQUEST)
        other_token = register_client(self.accounts, self.admin, 'two@example.org')
        other = ClientPortal(self.db, self.root, self.accounts, other_token)
        for route in (self.campus.repair_act, self.portal.repair_act):
            for invalid in (True, 0, '1', 2**63, 999, ticket):
                with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                    route(invalid)
        with self.assertRaises(ValueError):
            self.close_ticket(ticket, client_reply='a' * 2001)
        self.assertEqual(self.campus.ticket(ticket)['status'], 'Жаңа')
        self.close_ticket(ticket)
        room = self.portal.repair_act(ticket)
        self.assertTrue(room['is_room'])
        self.assertEqual((room['location'], room['asset_name'], room['inventory_no'], room['serial_no']),
                         ('305', '', '', ''))
        with self.assertRaises(AccountError):
            other.repair_act(ticket)
        self.accounts.logout(self.token)
        with self.assertRaises(AccountError):
            self.portal.repair_act(ticket)
        self.accounts.logout(self.admin)
        with self.assertRaises(AccountError):
            self.campus.repair_act(ticket)

    def test_legacy_transition_history_ignores_later_updates_and_handles_missing_evidence(self):
        monitor = add_monitor(self.db, 'OLD-1', '305')
        ticket = self.portal.submit_ticket(**REQUEST, asset_id=monitor)
        self.campus.claim_ticket(ticket, 'Technician')
        self.close_ticket(ticket)
        self.campus.update_ticket(ticket, status='Қаралуда', resolution='Inspect again')
        self.close_ticket(ticket, stamp=SECOND, actor='Closer Two')
        self.close_ticket(ticket, stamp='2041-01-01T00:00:00+00:00', actor='Later Editor', resolution='Amended')
        self.clear_snapshot(ticket)
        with self.db._transaction() as conn:
            conn.execute('UPDATE assets SET serial_no=?,updated_at=? WHERE id=?',
                         ('REPLACED', '2040-01-08T08:20:00-04:00', monitor))
            conn.execute('INSERT INTO ticket_events(ticket_id,happened_at,actor,message) VALUES (?,?,?,?)',
                         (ticket, '2043-01-01T00:00:00+00:00', 'Staff', 'Follow-up'))
        legacy = self.campus.repair_act(ticket)
        self.assertEqual((legacy['completed_at'], legacy['closed_by'], legacy['resolution']),
                         (SECOND, 'Closer Two', 'Amended'))
        self.assertEqual((legacy['inventory_no'], legacy['serial_no'], legacy['reporter_department']),
                         ('OLD-1', '', 'Library'))
        with self.db._transaction() as conn:
            conn.execute('UPDATE ticket_events SET happened_at=? WHERE ticket_id=? AND actor=?',
                         ('missing time', ticket, 'Closer Two'))
        unknown = self.portal.repair_act(ticket)
        self.assertEqual((unknown['completed_at'], unknown['closed_by']), ('', ''))
        with self.db._transaction() as conn:
            conn.execute('DELETE FROM ticket_events WHERE ticket_id=?', (ticket,))
        incomplete = self.portal.repair_act(ticket)
        self.assertEqual((incomplete['completed_at'], incomplete['closed_by'], incomplete['reporter_department']),
                         ('', '', ''))
        with self.db._transaction() as conn:
            conn.execute("UPDATE service_tickets SET repair_act_snapshot='{}' WHERE id=?", (ticket,))
        with self.assertRaises(ValueError):
            self.campus.repair_act(ticket)

    def make_backup(self):
        monitor = add_monitor(self.db, 'BACK-1', '305')
        ticket = self.portal.submit_ticket(**REQUEST, asset_id=monitor)
        self.close_ticket(ticket)
        HistoryService(self.db, self.accounts)
        return ticket, self.db.backup(self.root / 'portable.db')

    def test_upgrading_an_older_portable_backup_preserves_ticket_and_history(self):
        ticket, backup = self.make_backup()
        index = SOURCE_COLUMNS['service_tickets'].index('repair_act_snapshot')
        self.assertEqual(json.loads(inspect_sqlite(backup).rows['service_tickets'][0][index])['serial_no'], 'SN-BACK-1')
        older = sqlite3.connect(backup)
        try:
            older.execute('ALTER TABLE service_tickets DROP COLUMN repair_act_snapshot')
            older.commit()
        finally:
            older.close()
        self.assertIsNone(inspect_sqlite(backup).rows['service_tickets'][0][index])
        restored = Database(backup)
        self.addCleanup(restored.close)
        campus = CampusService(restored, self.root)
        campus.initialize_schema()
        self.assertEqual(campus.repair_act(ticket), self.campus.repair_act(ticket))

    @unittest.skipUnless(os.environ.get('AIU_TEST_POSTGRES_URL'), 'Disposable PostgreSQL schema required')
    def test_postgresql_round_trip_preserves_existing_and_new_snapshots(self):
        from psycopg import sql
        from inventory_app.postgres_db import PostgresDatabase

        ticket, source = self.make_backup()
        expected = self.campus.repair_act(ticket)
        schema = 'repair_act_test_' + uuid4().hex
        dsn = os.environ['AIU_TEST_POSTGRES_URL']
        db = PostgresDatabase(dsn, schema=schema)
        self.addCleanup(db.close)
        self.addCleanup(lambda: db._raw.execute(sql.SQL('DROP SCHEMA IF EXISTS {} CASCADE').format(sql.Identifier(schema))))
        migrate_sqlite(source, dsn, schema=schema)
        campus = CampusService(db, self.root)
        self.assertEqual(campus.repair_act(ticket), expected)
        newer = campus.create_ticket({**REQUEST, 'reporter': 'On-site reporter'})
        campus.update_ticket(newer, status='Аяқталды', resolution='Checked power', actor='Operator', assignee='Technician')
        later = campus.repair_act(newer)
        self.assertTrue(later['is_room'])
        self.assertEqual((later['closed_by'], later['reporter_department']), ('Operator', ''))
        portable = db.backup(self.root / 'postgres-portable.db')
        restored = Database(portable)
        self.addCleanup(restored.close)
        reader = CampusService(restored, self.root)
        self.assertEqual(reader.repair_act(ticket), expected)
        self.assertEqual(reader.repair_act(newer), later)
        with db._transaction() as conn:
            conn.execute('ALTER TABLE service_tickets DROP COLUMN repair_act_snapshot')
        db.initialize(seed=False)
        self.assertEqual(campus.repair_act(ticket), expected)
        self.assertEqual(campus.repair_act(newer), later)
