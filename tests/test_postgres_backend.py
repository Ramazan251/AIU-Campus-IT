"""PostgreSQL adapter checks and opt-in real server integration, never user tables.

Set AIU_TEST_POSTGRES_URL to a test database. Every integration test gets its own
random schema; cleanup removes only that schema. A missing server is a skip.
"""
import importlib.util
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor

from inventory_app.postgres_db import Cursor, PostgresDatabase, Row, TABLE_ORDER, translate_query


def equipment(index=1, **changes):
    record = dict(inventory_no=f'PG-{index:03}', serial_no=f'PG-SERIAL-{index:03}',
                  name='PostgreSQL тексеруі', category='ДК', department='IT', owner='QA',
                  location='301', status='Қолданыста', purchase_date='2024-01-01',
                  purchase_price=1000.25, replacement_cost=2000.75, condition_score=75,
                  repairs_12m=1, downtime_hours=2.5, criticality=3, notes='', last_seen='')
    record.update(changes)
    return record


class AdapterTests(unittest.TestCase):
    def test_parameter_translation_preserves_quotes_comments_and_dollar_strings(self):
        query = "SELECT ?, '?', 'it''s ? 50%', $$dollar ?$$, \"quoted?\" /* ? */ -- ?\n WHERE id=?"
        changed, returning = translate_query(query)
        self.assertEqual(changed.count('%s'), 2)
        self.assertIn("'it''s ? 50%%'", changed)
        self.assertIn('$$dollar ?$$', changed)
        self.assertIn('/* ? */ -- ?', changed)
        self.assertFalse(returning)

    def test_adapter_only_changes_actual_nocase_syntax(self):
        changed, _ = translate_query("SELECT 'COLLATE NOCASE' FROM assets ORDER BY inventory_no COLLATE NOCASE")
        self.assertIn("'COLLATE NOCASE'", changed)
        self.assertNotIn('inventory_no COLLATE', changed)

    def test_supported_upserts_have_correct_conflict_targets(self):
        settings, returned = translate_query("INSERT OR REPLACE INTO settings(key,value) VALUES (?,?)")
        self.assertIn('ON CONFLICT(key) DO UPDATE SET value=excluded.value', settings)
        self.assertFalse(returned)
        attempts, _ = translate_query("INSERT OR REPLACE INTO auth_attempts(email,failures,blocked_until) VALUES (?,?,?)")
        self.assertIn('ON CONFLICT(email)', attempts)
        rooms, returned = translate_query('INSERT OR IGNORE INTO campus_rooms(name,floor) VALUES (?,?)')
        self.assertTrue(returned)
        self.assertIn('ON CONFLICT(name) DO NOTHING RETURNING id', rooms)
        with self.assertRaises(ValueError):
            translate_query('INSERT OR REPLACE INTO assets(id) VALUES (?)')

    def test_insert_identity_does_not_confuse_returning_literal(self):
        query, added = translate_query("INSERT INTO audit(action) VALUES ('RETURNING id')")
        self.assertTrue(added)
        self.assertTrue(query.endswith(' RETURNING id'))
        query, added = translate_query('INSERT INTO assets(name) VALUES (?) RETURNING id')
        self.assertFalse(added)
        self.assertEqual(query.count('RETURNING'), 1)

    def test_row_supports_mapping_positional_and_buffered_cursor_consumption(self):
        rows = [Row(('id', 'value'), (1, 'бір')), Row(('id', 'value'), (2, 'екі'))]
        cursor = Cursor(rows, rowcount=2, lastrowid=1)
        self.assertEqual(cursor.lastrowid, 1)
        self.assertEqual(cursor.fetchone()['value'], 'бір')
        self.assertEqual(dict(cursor.fetchmany()[0]), {'id': 2, 'value': 'екі'})
        self.assertIsNone(cursor.fetchone())
        self.assertEqual(rows[0][0], 1)

    def test_schema_names_cannot_inject_sql(self):
        with self.assertRaises(ValueError):
            PostgresDatabase('unused', schema='public; DROP TABLE assets')


TEST_DSN = os.environ.get('AIU_TEST_POSTGRES_URL', '')
HAS_DRIVER = importlib.util.find_spec('psycopg') is not None


@unittest.skipUnless(TEST_DSN and HAS_DRIVER, 'Set AIU_TEST_POSTGRES_URL for real PostgreSQL integration')
class PostgreSQLIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.schema = 'aiu_test_' + uuid.uuid4().hex
        self.db = PostgresDatabase(TEST_DSN, schema=self.schema)
        self.db.initialize(seed=False)
        self.temp = tempfile.TemporaryDirectory()

    def tearDown(self):
        import psycopg
        from psycopg import sql
        self.db.close()
        with psycopg.connect(TEST_DSN, autocommit=True) as conn:
            self.assertTrue(self.schema.startswith('aiu_test_'))
            conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(self.schema)))
        self.temp.cleanup()

    def test_table_browser_projects_safe_columns_and_every_application_table(self):
        from inventory_app.database_browser import DatabaseBrowser
        browser = DatabaseBrowser(self.db)
        self.db.add_asset(equipment())
        tables = {row['name']: row['count'] for row in browser.tables()}
        self.assertEqual(set(tables), set(TABLE_ORDER))
        for table, count in tables.items():
            with self.subTest(table=table):
                page = browser.page(table)
                self.assertEqual(page['total'], count)
                self.assertTrue(page['columns'])
        page = browser.page('assets')
        self.assertEqual(page['rows'][0][page['columns'].index('name')], 'PostgreSQL тексеруі')
        self.assertNotIn('password_hash', browser.page('app_users')['columns'])
        self.assertNotIn('code_hash', browser.page('auth_codes')['columns'])

    def test_crud_barcode_literal_data_uniqueness_and_rollback(self):
        text = "50% ? INSERT OR REPLACE 'single quotes'"
        aid = self.db.add_asset(equipment(notes=text, barcode='0000123'))
        self.assertEqual(self.db.get_asset(aid)['notes'], text)
        self.assertEqual(self.db.find_asset_by_barcode('0000123')['id'], aid)
        before = self.db.audit_log()
        with self.assertRaises(ValueError):
            self.db.add_asset(equipment(2, barcode='0000123'))
        self.assertEqual(len(self.db.list_assets()), 1)
        self.assertEqual(self.db.audit_log(), before)
        self.db.update_asset(aid, {'condition_score': 44})
        self.assertEqual(self.db.get_asset(aid)['condition_score'], 44)
        with self.assertRaises(RuntimeError):
            with self.db._transaction() as conn:
                conn.execute("UPDATE assets SET name='rollback' WHERE id=?", (aid,))
                raise RuntimeError('rollback expected')
        self.assertNotEqual(self.db.get_asset(aid)['name'], 'rollback')

    def test_accounts_campus_and_history_use_native_postgres(self):
        from inventory_app.accounts import AccountError, AccountService
        from inventory_app.campus_service import CampusService
        from inventory_app.history_service import HistoryService
        password = 'Postgres account test password 2026!'
        accounts = AccountService(self.db)
        admin = accounts.register('Әкімші', 'admin@example.kz', password, password)
        token = accounts.login(admin['email'], password)
        staff = accounts.register('Қызметкер', 'staff@example.kz', password, password)
        with self.assertRaises(AccountError):
            accounts.login(staff['email'], password)
        accounts.activate(token, staff['id'], True)
        self.assertTrue(accounts.login(staff['email'], password))
        with self.assertRaises(AccountError):
            accounts.login(staff['email'], 'invalid')
        self.assertTrue(self.db._conn.execute('SELECT failures FROM auth_attempts WHERE email=?', (staff['email'],)).fetchone()[0])
        aid = self.db.add_asset(equipment())
        campus = CampusService(self.db, self.temp.name)
        campus.initialize()
        campus.initialize()
        self.assertEqual(len(campus.rooms()), 1)
        tid = campus.create_ticket(dict(asset_id=aid, title='Тексеру', description='Мәселе', reporter='QA'))
        self.assertEqual(campus.ticket(tid)['asset_id'], aid)
        self.assertEqual(len(campus.observations(aid)), 1)
        history = HistoryService(self.db, accounts)
        ident = history.save_analysis(token, 'ЖИ', 'PG analysis', {'assets': []}, [])
        self.assertEqual(history.analysis(token, ident)['title'], 'PG analysis')
        self.assertEqual({row[0] for row in self.db._raw.execute(
            'SELECT table_name FROM information_schema.tables WHERE table_schema=%s', (self.schema,))}, set(TABLE_ORDER))

    def test_separate_clients_serialize_first_admin_and_barcode_allocation(self):
        from inventory_app.accounts import AccountService
        other = PostgresDatabase(TEST_DSN, schema=self.schema)
        other.initialize(seed=False)
        first, second = AccountService(self.db), AccountService(other)
        barrier = threading.Barrier(2)
        password = 'Concurrent PostgreSQL test password!'
        def register(service, index):
            barrier.wait(timeout=10)
            return service.register('Test', f'person{index}@example.kz', password, password)
        try:
            with ThreadPoolExecutor(2) as pool:
                futures = [pool.submit(register, service, index) for index, service in enumerate((first, second))]
                users = [future.result(timeout=25) for future in futures]
            self.assertEqual(sum(user['is_admin'] for user in users), 1)
            with ThreadPoolExecutor(2) as pool:
                futures = [pool.submit(db.add_asset, equipment(i)) for i, db in enumerate((self.db, other), 1)]
                ids = [future.result(timeout=25) for future in futures]
            self.assertEqual(len(set(ids)), 2)
            self.assertEqual({row['barcode'] for row in self.db.list_assets()}, {'AIU-000001', 'AIU-000002'})
        finally:
            other.close()

    def test_portable_backup_preserves_all_rows_password_hashes_and_id_highwater(self):
        from inventory_app.accounts import AccountService
        from inventory_app.db import Database
        accounts = AccountService(self.db)
        password = 'Backup PostgreSQL account password!'
        accounts.register('Test', 'backup@example.kz', password, password)
        aid = self.db.add_asset(equipment(1))
        deleted = self.db.add_asset(equipment(2))
        self.db.delete_asset(deleted)
        self.db.set_setting('precision', 123.123456789)
        path = Path(self.temp.name) / 'snapshot.db'
        self.db.backup(path)
        with Database(path) as restored:
            self.assertEqual(restored.get_asset(aid), self.db.get_asset(aid))
            self.assertIsNone(restored.get_setting('postgres_schema_version'))
            self.assertEqual(restored.get_setting('precision'), 123.123456789)
            recreated = AccountService(restored)
            self.assertTrue(recreated.login('backup@example.kz', password))
            self.assertGreater(restored.add_asset(equipment(3)), deleted)
            self.assertEqual(restored.get_asset(3)['barcode'], 'AIU-000003')

    def test_safe_errors_never_expose_connection_string_or_bound_values(self):
        marker = 'SECRET SENTINEL'
        self.db.add_asset(equipment(barcode='000001'))
        with self.assertRaises(sqlite3.IntegrityError) as error:
            with self.db._transaction() as conn:
                conn.execute('UPDATE assets SET barcode=?', (marker,))
        self.assertNotIn(marker, str(error.exception))
        self.assertNotIn(TEST_DSN, str(error.exception))


if __name__ == '__main__':
    unittest.main(verbosity=2)
