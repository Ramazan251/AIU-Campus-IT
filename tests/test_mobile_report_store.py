"""Persistence behind the QR form, using disposable inventory only."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import tempfile
import unittest
from uuid import uuid4
from zipfile import ZipFile

from inventory_app.accounts import AccountService
from inventory_app.campus_service import CampusService
from inventory_app.db import Database
from inventory_app.history_service import HistoryService
from inventory_app.mobile_reports import MobileReportStore
from tools.migrate_postgres import SOURCE_COLUMNS, inspect_sqlite


class MobileReportStoreTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.db = Database(self.root / 'source.db')
        self.addCleanup(self.db.close)
        self.db.initialize(seed=True)
        self.campus = CampusService(self.db, self.root)
        self.campus.initialize()
        self.store = MobileReportStore(self.db, self.root)
        self.aid = self.db.list_assets()[0]['id']

    def test_public_columns_and_idempotence_across_connections(self):
        self.assertEqual(set(self.store.get_public_asset(self.aid)),
                         {'id', 'name', 'location', 'category', 'inventory_no'})
        self.assertIsNone(self.store.get_public_asset(999999))
        with Database(self.db.path) as other:
            mobile = MobileReportStore(other, self.root)
            mobile.prepare()
            with ThreadPoolExecutor(2) as pool:
                ids = list(pool.map(
                    lambda s: s.submit_report(self.aid, 'same-form', 'Экран қосылмайды'),
                    [self.store, mobile],
                ))
        self.assertEqual(ids[0], ids[1])
        self.assertEqual(len(self.campus.ticket_events(ids[0])), 1)
        ticket = self.campus.ticket(ids[0])
        self.assertEqual(ticket['asset_id'], self.aid)
        self.assertFalse(ticket['blocks_use'])
        self.assertIsNone(self.campus.ticket_photo(ids[0]))
        self.assertEqual(self.store.submit_report(self.aid, 'same-form', 'retry', blocks_use=True), ids[0])
        self.assertFalse(self.campus.ticket(ids[0])['blocks_use'])

    def test_photo_and_blocked_seat_survive_backup(self):
        computer = next(a for a in self.db.list_assets() if a['category'] in {'ДК', 'Ноутбук'}
                        and a['condition_score'] >= 60 and a['status'] == 'Қолданыста')
        aid = computer['id']
        jpeg = b'\xff\xd8\xff\xe0' + bytes(30) + b'\xff\xd9'
        tid = self.store.submit_report(aid, 'phone-report', 'Экран қосылмайды', jpeg, blocks_use=True)
        photo = self.campus.ticket_photo(tid)
        self.assertEqual(photo.read_bytes(), jpeg)
        self.assertNotIn(aid, {rid for room in self.campus.readiness() for rid in room['ready_ids']})
        self.campus.update_ticket(tid, status='Аяқталды', resolution='Жөнделді', assignee='Маман')
        self.assertIn(aid, {rid for room in self.campus.readiness() for rid in room['ready_ids']})
        backup = self.root / 'backup.zip'
        self.campus.backup_bundle(backup)
        with ZipFile(backup) as bundle:
            self.assertEqual(bundle.read(photo.relative_to(self.root).as_posix()), jpeg)
        with self.assertRaises(ValueError):
            self.store.submit_report(999999, 'missing-asset', 'Ақау', jpeg)
        self.assertEqual(list(self.campus.media_dir.glob('*.jpg')), [photo])

    def test_previous_snapshot_and_standalone_upgrade_keep_old_tickets(self):
        accounts = AccountService(self.db)
        HistoryService(self.db, accounts)
        tid = self.campus.create_ticket(dict(asset_id=self.aid, title='Бұрынғы',
                                             description='Бұрынғы ақау', reporter='Техник'))
        with self.db._transaction() as conn:
            conn.execute('DROP INDEX idx_tickets_mobile_request')
            conn.execute('ALTER TABLE service_tickets DROP COLUMN mobile_request_id')
            conn.execute('ALTER TABLE service_tickets DROP COLUMN mobile_photo_path')
        old_snapshot = inspect_sqlite(self.db.path)
        old_ticket = dict(zip(SOURCE_COLUMNS['service_tickets'], old_snapshot.rows['service_tickets'][0]))
        self.assertIsNone(old_ticket['mobile_request_id'])
        self.assertEqual(old_ticket['mobile_photo_path'], '')
        with self.db._lock:
            self.db._conn.execute('DELETE FROM health_observations')
        self.store.prepare()
        self.store.prepare()
        self.assertFalse(self.campus.observations(self.aid))
        self.assertEqual(self.campus.ticket(tid)['description'], 'Бұрынғы ақау')
        self.assertIsNone(self.campus.ticket_photo(tid))
        self.store.submit_report(self.aid, 'new-form', 'Ақау')
        current = inspect_sqlite(self.db.path)
        values = {row[0]: dict(zip(SOURCE_COLUMNS['service_tickets'], row))
                  for row in current.rows['service_tickets']}
        self.assertIn('new-form', [row['mobile_request_id'] for row in values.values()])


@unittest.skipUnless(os.environ.get('AIU_TEST_POSTGRES_URL'), 'Disposable PostgreSQL schema test')
class PostgresMobileReportTests(unittest.TestCase):
    def test_old_schema_upgrades_and_portable_backup_keeps_photo_link(self):
        from psycopg import sql
        from inventory_app.postgres_db import PostgresDatabase
        schema = 'qr_report_test_' + uuid4().hex
        db = PostgresDatabase(os.environ['AIU_TEST_POSTGRES_URL'], schema=schema)
        try:
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                db.initialize(seed=True)
                campus = CampusService(db, root)
                aid = db.list_assets()[0]['id']
                tid = campus.create_ticket(dict(asset_id=aid, title='Ескі', description='Өтінім', reporter='QA'))
                db._raw.execute('ALTER TABLE service_tickets DROP COLUMN mobile_request_id, DROP COLUMN mobile_photo_path')
                store = MobileReportStore(db, root)
                store.prepare()
                self.assertEqual(campus.ticket(tid)['title'], 'Ескі')
                jpeg = b'\xff\xd8\xff\xe0' + bytes(30) + b'\xff\xd9'
                new_id = store.submit_report(aid, 'submission', 'Тексеру', jpeg, blocks_use=True)
                self.assertEqual(store.submit_report(aid, 'submission', 'Тексеру'), new_id)
                self.assertEqual(len(campus.ticket_events(new_id)), 1)
                file = db.backup(root / 'portable.db')
                with Database(file) as restored:
                    self.assertEqual(CampusService(restored, root).ticket_photo(new_id).read_bytes(), jpeg)
                self.assertEqual(inspect_sqlite(file).counts['service_tickets'], 2)
        finally:
            try:
                db._raw.execute(sql.SQL('DROP SCHEMA IF EXISTS {} CASCADE').format(sql.Identifier(schema)))
            finally:
                db.close()
