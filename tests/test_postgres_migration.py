"""Read-only source checks and optional real PostgreSQL migration regressions.

Set AIU_TEST_POSTGRES_URL for integration tests. They create and remove only a
random test_aiu_migration_* schema, never use application config or inventory.db.
"""
from __future__ import annotations

from contextlib import closing, redirect_stderr, redirect_stdout
import hashlib
import importlib.util
import io
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import traceback
import unittest
from unittest.mock import patch
import uuid

from tools.migrate_postgres import (
    ID_TABLES, MigrationError, SOURCE_COLUMNS, TABLE_ORDER, inspect_sqlite, main, migrate_sqlite,
)

HAS_PSYCOPG = importlib.util.find_spec('psycopg') is not None
TEST_DSN = os.environ.get('AIU_TEST_POSTGRES_URL') or os.environ.get('AIU_TEST_POSTGRES_DSN', '')
PASSWORD = 'Migration fixture password 2026!'


def build_fixture(path: Path) -> None:
    from inventory_app.accounts import AccountService
    from inventory_app.campus_service import CampusService
    from inventory_app.db import Database
    from inventory_app.history_service import HistoryService
    with Database(path) as db:
        db.initialize(seed=False)
        account = AccountService(db)
        admin = account.register('Migration Admin', 'admin@example.kz', PASSWORD, PASSWORD)
        account.register('Pending Staff', 'staff@example.kz', PASSWORD, PASSWORD)
        token = account.login('admin@example.kz', PASSWORD)
        base = dict(name="Құрылғы ' ? %s — тексеру", category='ДК', department='IT', owner='QA',
                    location='301-аудитория', status='Қолданыста', purchase_date='2020-01-01',
                    purchase_price=1200, replacement_cost=2400, condition_score=75, repairs_12m=0,
                    downtime_hours=0, criticality=3, notes='Unicode және бастапқы мәтін', last_seen='')
        aid = db.add_asset({**base, 'inventory_no': 'MIG-001', 'serial_no': 'MIG-S-001', 'barcode': '00001234'})
        deleted = db.add_asset({**base, 'inventory_no': 'MIG-002', 'serial_no': 'MIG-S-002'})
        db.delete_asset(deleted)
        campus = CampusService(db, path.parent)
        campus.initialize()
        campus.profile(aid)
        campus.create_ticket(dict(asset_id=aid, title='Көшіру тексерісі', description='Сақталатын өтінім',
                                  reporter='QA', priority='Орташа', blocks_use=True))
        history = HistoryService(db, account)
        history.save_analysis(token, 'ЖИ', 'Бұрынғы талдау', {'assets': [aid]}, [{'label': 'Қалыпты'}])
        history.record_email(token, 'report@example.kz', 'Тест', 'report.pdf', 'Тест: хат жіберілмеді')
        with db._transaction() as conn:
            conn.execute("INSERT INTO asset_profiles(asset_id,photo_path,notes) VALUES (?,'photos/local.png','Фото орнында қалады')", (aid,))
            conn.execute("INSERT INTO asset_documents(asset_id,title,relative_path,added_at) VALUES (?,?,?,?)", (aid, 'Паспорт.pdf', 'documents/local.pdf', '2026-11-19'))
            conn.execute("INSERT INTO auth_codes(user_id,email,purpose,code_hash,created_at,expires_at,attempts,consumed) VALUES (?,?,?,?,?,?,?,?)", (admin['id'], admin['email'], 'reset', 'test-code-hash', 1.5, 600.5, 1, 1))
            conn.execute("INSERT INTO code_requests(email,purpose,created_at) VALUES (?,?,?)", (admin['email'], 'reset', 1.5))
            conn.execute("INSERT OR REPLACE INTO auth_attempts(email,failures,blocked_until) VALUES (?,?,?)", (admin['email'], 1, 0.0))
        db.set_setting('migration_test_setting', {'kept': 'Өзгермейді'})
        db.record_scan('test.csv', {'matched': [], 'missing': [], 'unknown': [], 'changed': []})


class MigrationFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture_dir = tempfile.TemporaryDirectory()
        cls.fixture = Path(cls.fixture_dir.name) / 'fixture.db'
        build_fixture(cls.fixture)

    @classmethod
    def tearDownClass(cls):
        cls.fixture_dir.cleanup()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.source = Path(self.temp.name) / 'source.db'
        shutil.copy2(self.fixture, self.source)

    def tearDown(self):
        self.temp.cleanup()

    def mutate(self, statement, parameters=()):
        with closing(sqlite3.connect(self.source)) as conn, conn:
            conn.execute(statement, parameters)


class SQLiteSourceTests(MigrationFixture):
    def test_source_snapshot_preserves_all_tables_values_and_deleted_id_highwater(self):
        before = self.source.read_bytes()
        snapshot = inspect_sqlite(self.source)
        self.assertEqual(set(snapshot.counts), set(TABLE_ORDER))
        self.assertTrue(all(snapshot.counts[table] for table in TABLE_ORDER))
        self.assertEqual(snapshot.counts['assets'], 1)
        self.assertEqual(snapshot.sequences['assets'], 2)
        self.assertEqual(snapshot.rows['assets'][0][SOURCE_COLUMNS['assets'].index('barcode')], '00001234')
        self.assertEqual(snapshot.rows['app_users'][0][SOURCE_COLUMNS['app_users'].index('is_admin')], 1)
        self.assertNotIn('$argon2', repr(snapshot))
        self.assertEqual(self.source.read_bytes(), before)

    def test_missing_source_is_not_created_and_destination_is_never_opened(self):
        missing = Path(self.temp.name) / 'missing.db'
        with patch('tools.migrate_postgres.inspect_sqlite', wraps=inspect_sqlite), self.assertRaises(MigrationError):
            migrate_sqlite(missing, 'not-connected')
        self.assertFalse(missing.exists())

    def test_unrecognized_table_refuses_import_before_connecting(self):
        self.mutate('CREATE TABLE newer_feature(id INTEGER)')
        calls = []
        with self.assertRaises(MigrationError):
            migrate_sqlite(self.source, 'not-connected', database_factory=lambda *a, **k: calls.append(True))
        self.assertFalse(calls)

    def test_future_core_and_account_versions_are_rejected(self):
        self.mutate('PRAGMA user_version=999')
        with self.assertRaises(MigrationError):
            inspect_sqlite(self.source)
        self.mutate('PRAGMA user_version=2')
        self.mutate("UPDATE settings SET value='999' WHERE key='accounts_schema_version'")
        with self.assertRaises(MigrationError):
            inspect_sqlite(self.source)

    def test_missing_columns_are_not_silently_ignored(self):
        self.mutate('ALTER TABLE assets ADD COLUMN unrecognized TEXT')
        with self.assertRaises(MigrationError):
            inspect_sqlite(self.source)

    def test_orphan_foreign_key_refuses_import(self):
        self.mutate("INSERT INTO ticket_events(ticket_id,happened_at,actor,message) VALUES (999999,'2026-11-19','QA','orphan')")
        with self.assertRaisesRegex(MigrationError, 'байланысында'):
            inspect_sqlite(self.source)

    def test_committed_wal_rows_are_included_while_writer_remains_open(self):
        with closing(sqlite3.connect(self.source)) as writer:
            writer.execute('PRAGMA journal_mode=WAL')
            writer.execute("INSERT INTO settings VALUES ('wal_test','committed')")
            writer.commit()
            self.assertTrue(Path(str(self.source) + '-wal').exists())
            snapshot = inspect_sqlite(self.source)
            self.assertEqual(dict(snapshot.rows['settings'])['wal_test'], 'committed')

    def test_check_cli_prints_only_counts_not_rows_or_hashes(self):
        out, error = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(error), patch('tools.migrate_postgres.migrate_sqlite') as migrate:
            self.assertEqual(main(['--check', '--source', str(self.source)]), 0)
            migrate.assert_not_called()
        self.assertIn('17', out.getvalue())
        self.assertNotIn('admin@example.kz', out.getvalue())
        self.assertNotIn('$argon2', out.getvalue())
        self.assertFalse(error.getvalue())

    @unittest.skipUnless(HAS_PSYCOPG, 'Optional PostgreSQL driver unavailable')
    def test_driver_exception_does_not_expose_dsn_in_public_traceback(self):
        secret = 'postgresql://account:EXAMPLE_SECRET@localhost/private'
        def fail(*args, **kwargs):
            raise RuntimeError(secret)
        try:
            migrate_sqlite(self.source, secret, database_factory=fail)
        except MigrationError as exc:
            rendered = ''.join(traceback.format_exception(exc))
            self.assertNotIn('EXAMPLE_SECRET', rendered)
        else:
            self.fail('Expected safe migration error')


@unittest.skipUnless(HAS_PSYCOPG and TEST_DSN, 'Set AIU_TEST_POSTGRES_URL for real PostgreSQL migration tests')
class PostgreSQLMigrationTests(MigrationFixture):
    """Every test owns a random schema and a disposable SQLite source."""

    def setUp(self):
        super().setUp()
        self.schema = 'test_aiu_migration_' + uuid.uuid4().hex
        from inventory_app.postgres_db import PostgresDatabase
        self.db = PostgresDatabase(TEST_DSN, schema=self.schema)

    def tearDown(self):
        from psycopg import sql
        try:
            self.db._raw.execute(sql.SQL('DROP SCHEMA IF EXISTS {} CASCADE').format(sql.Identifier(self.schema)))
        finally:
            self.db.close()
            super().tearDown()

    def test_real_copy_keeps_accounts_media_history_and_autoincrement(self):
        from inventory_app.accounts import AccountService
        from psycopg import sql
        before = hashlib.sha256(self.source.read_bytes()).digest()
        result = migrate_sqlite(self.source, TEST_DSN, schema=self.schema)
        self.assertEqual(result['tables'], 17)
        self.assertTrue(result['source_unchanged'])
        self.assertFalse(result['media_files_moved'])
        snapshot = inspect_sqlite(self.source)
        for table in TABLE_ORDER:
            columns = SOURCE_COLUMNS[table]
            query = sql.SQL('SELECT {} FROM {}').format(sql.SQL(',').join(sql.Identifier(c) for c in columns), sql.Identifier(self.schema, table))
            actual = [tuple(row) for row in self.db._raw.execute(query)]
            if table == 'settings':
                actual = [row for row in actual if row[0] != 'postgres_schema_version']
            self.assertEqual({row[0]: row for row in actual}, {row[0]: row for row in snapshot.rows[table]}, table)
        self.assertEqual(hashlib.sha256(self.source.read_bytes()).digest(), before)
        accounts = AccountService(self.db)
        token = accounts.login('admin@example.kz', PASSWORD)
        self.assertTrue(accounts.require(token)['is_admin'])
        asset = self.db.list_assets()[0]
        next_id = self.db.add_asset({**asset, 'inventory_no': 'NEW-003', 'serial_no': 'NEW-S-003', 'barcode': ''})
        self.assertGreater(next_id, snapshot.sequences['assets'])

    def test_populated_destination_is_refused_without_changes(self):
        migrate_sqlite(self.source, TEST_DSN, schema=self.schema)
        assets = self.db.list_assets()
        with self.assertRaises(MigrationError):
            migrate_sqlite(self.source, TEST_DSN, schema=self.schema)
        self.assertEqual(self.db.list_assets(), assets)

    def test_late_failure_rolls_back_rows_and_sequence_restart(self):
        from psycopg import sql
        from tools.migrate_postgres import _reset_sequences
        self.db.initialize(seed=False)
        sequence_query = sql.SQL('SELECT last_value,is_called FROM {}').format(sql.Identifier(self.schema, 'assets_id_seq'))
        previous_sequence = self.db._raw.execute(sequence_query).fetchone()
        def fail_after_restart(*args):
            _reset_sequences(*args)
            raise RuntimeError('injected failure after transactional restart')
        with patch('tools.migrate_postgres._reset_sequences', side_effect=fail_after_restart):
            with self.assertRaises(MigrationError):
                migrate_sqlite(self.source, TEST_DSN, schema=self.schema)
        for table in TABLE_ORDER:
            if table == 'settings':
                continue
            count = self.db._raw.execute(sql.SQL('SELECT COUNT(*) FROM {}').format(sql.Identifier(self.schema, table))).fetchone()[0]
            self.assertEqual(count, 0, table)
        self.assertEqual(self.db._raw.execute(sequence_query).fetchone(), previous_sequence)
        # Retrying after the rollback must work without deleting/recreating data.
        result = migrate_sqlite(self.source, TEST_DSN, schema=self.schema)
        self.assertEqual(result['counts']['assets'], 1)

    def test_failed_first_import_rolls_back_new_schema_as_well_as_rows(self):
        with patch('tools.migrate_postgres._verify_rows', side_effect=RuntimeError('injected validation failure')):
            with self.assertRaises(MigrationError):
                migrate_sqlite(self.source, TEST_DSN, schema=self.schema)
        exists = self.db._raw.execute('SELECT to_regnamespace(%s)', (self.schema,)).fetchone()[0]
        self.assertIsNone(exists)

    def test_portable_postgres_backup_can_be_imported_again_without_id_reuse(self):
        from inventory_app.postgres_db import PostgresDatabase
        from psycopg import sql
        migrate_sqlite(self.source, TEST_DSN, schema=self.schema)
        backup = Path(self.temp.name) / 'portable.db'
        self.db.backup(backup)
        snapshot = inspect_sqlite(backup)
        self.assertEqual(snapshot.sequences['assets'], 2)
        self.assertNotIn('postgres_schema_version', dict(snapshot.rows['settings']))
        restore_schema = 'test_aiu_restore_' + uuid.uuid4().hex
        with closing(PostgresDatabase(TEST_DSN, schema=restore_schema)) as restored:
            try:
                migrate_sqlite(backup, TEST_DSN, schema=restore_schema)
                self.assertEqual(restored.list_assets(), self.db.list_assets())
                item = restored.list_assets()[0]
                ident = restored.add_asset({**item, 'inventory_no': 'RESTORED-003', 'serial_no': 'RESTORED-S-003', 'barcode': ''})
                self.assertGreater(ident, 2)
            finally:
                restored._raw.execute(sql.SQL('DROP SCHEMA IF EXISTS {} CASCADE').format(sql.Identifier(restore_schema)))


if __name__ == '__main__':
    unittest.main(verbosity=2)
