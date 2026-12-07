"""Configuration precedence and credential persistence in disposable roots."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import tempfile
import traceback
import unittest
from unittest.mock import patch

from inventory_app.database_config import (
    DatabaseConfigError, load_database_config, open_database, save_postgres_config,
    validate_postgres_fields,
)

HAS_PSYCOPG = importlib.util.find_spec('psycopg') is not None
FIELDS = {'host': 'localhost', 'port': 5432, 'dbname': 'aiu_test', 'user': 'aiu_user', 'sslmode': 'prefer'}


class DatabaseConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.environment = patch.dict(os.environ, {}, clear=False)
        self.environment.start()
        os.environ.pop('AIU_DATABASE_URL', None)
        os.environ.pop('AIU_DATABASE_PASSWORD', None)

    def tearDown(self):
        self.environment.stop()
        self.temp.cleanup()

    def save_json(self, value):
        path = self.root / 'config' / 'database.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding='utf-8')
        return path

    def test_default_stays_sqlite_but_explicit_postgres_cannot_fall_back(self):
        config = load_database_config(self.root)
        self.assertEqual(config.backend, 'sqlite')
        self.assertEqual(config.sqlite_path, self.root / 'data' / 'inventory.db')
        self.assertFalse(config.sqlite_path.exists())
        with self.assertRaises(DatabaseConfigError):
            load_database_config(self.root, require_postgres=True)

    def test_explicit_sqlite_path_wins_over_environment_and_saved_settings(self):
        os.environ['AIU_DATABASE_URL'] = 'deliberately invalid but ignored by --db'
        self.save_json({'backend': 'invalid'})
        path = self.root / 'specific.db'
        config = load_database_config(self.root, sqlite_path=path)
        self.assertEqual(config.backend, 'sqlite')
        self.assertEqual(config.sqlite_path, path)
        with self.assertRaises(DatabaseConfigError):
            load_database_config(self.root, sqlite_path=path, require_postgres=True)

    def test_malformed_saved_settings_do_not_silently_open_sqlite(self):
        for value in (None, [], {'backend': 'mysql'}, {'host': 'localhost'}):
            with self.subTest(value=value):
                self.save_json(value)
                with self.assertRaises(DatabaseConfigError):
                    load_database_config(self.root)
        path = self.save_json({})
        path.write_text('{not json', encoding='utf-8')
        with self.assertRaises(DatabaseConfigError):
            load_database_config(self.root)

    def test_invalid_port_cannot_be_truncated_or_treated_as_boolean(self):
        for value in (True, False, 0, 65536, -1, 'abc', '5432.5', 5432.5, None):
            with self.subTest(port=value), self.assertRaises(DatabaseConfigError):
                validate_postgres_fields({**FIELDS, 'port': value})
        self.assertEqual(validate_postgres_fields({**FIELDS, 'port': '5432'})['port'], 5432)

    def test_invalid_host_identity_and_ssl_are_rejected(self):
        for key, value in (('host', 'http://localhost'), ('host', 'localhost\nsecret'),
                           ('dbname', 'app;DROP DATABASE other'), ('user', ''), ('sslmode', 'unsafe')):
            with self.subTest(field=key), self.assertRaises(DatabaseConfigError):
                validate_postgres_fields({**FIELDS, key: value})

    @unittest.skipUnless(HAS_PSYCOPG, 'Optional PostgreSQL driver unavailable')
    def test_environment_url_has_precedence_and_credentials_are_not_repr_or_label(self):
        secret = 'UnitTestSecret_Only'
        self.save_json({'backend': 'malformed'})
        os.environ['AIU_DATABASE_URL'] = f'postgresql://aiu_user:{secret}@localhost:5544/aiu_test'
        config = load_database_config(self.root)
        self.assertEqual(config.backend, 'postgresql')
        self.assertIn(secret, config.dsn)
        self.assertNotIn(secret, repr(config))
        self.assertNotIn(secret, config.display_name)
        self.assertNotIn('aiu_user', config.display_name)
        self.assertNotIn(secret, str(config.lock_path))
        self.assertIn('localhost:5544/aiu_test', config.display_name)

    @unittest.skipUnless(HAS_PSYCOPG, 'Optional PostgreSQL driver unavailable')
    def test_invalid_url_error_does_not_leak_credentials_or_select_sqlite(self):
        secret = 'NOT_FOR_OUTPUT'
        os.environ['AIU_DATABASE_URL'] = f'postgresql://aiu_user:{secret}@localhost:wrong/aiu_test'
        try:
            load_database_config(self.root)
        except DatabaseConfigError as exc:
            self.assertNotIn(secret, ''.join(traceback.format_exception(exc)))
        else:
            self.fail('Invalid URL must fail explicitly')

    @unittest.skipUnless(HAS_PSYCOPG, 'Optional PostgreSQL driver unavailable')
    def test_password_environment_override_works_without_local_secret_file(self):
        self.save_json(dict(backend='postgresql', **FIELDS))
        os.environ['AIU_DATABASE_PASSWORD'] = "Unit password ' with symbols"
        config = load_database_config(self.root)
        from psycopg.conninfo import conninfo_to_dict
        self.assertEqual(conninfo_to_dict(config.dsn)['password'], os.environ['AIU_DATABASE_PASSWORD'])
        self.assertFalse((self.root / 'config' / 'postgres_secret.dpapi').exists())

    @unittest.skipUnless(HAS_PSYCOPG, 'Optional PostgreSQL driver unavailable')
    def test_postgres_connection_failure_does_not_open_a_different_sqlite_database(self):
        os.environ['AIU_DATABASE_URL'] = 'postgresql://aiu_user:dummy@localhost/aiu_test'
        config = load_database_config(self.root)
        with patch('inventory_app.postgres_db.PostgresDatabase', side_effect=RuntimeError('Cannot connect')) as postgres, \
                patch('inventory_app.db.Database') as sqlite:
            with self.assertRaises(RuntimeError):
                open_database(config)
            postgres.assert_called_once()
            sqlite.assert_not_called()

    @unittest.skipUnless(HAS_PSYCOPG and os.name == 'nt', 'Windows DPAPI and PostgreSQL driver required')
    def test_windows_save_roundtrip_keeps_password_out_of_json_and_saved_bytes(self):
        secret = "Құпия unit password ' 2026!"
        config = save_postgres_config(self.root, FIELDS, secret, managed_local=True)
        persisted = (self.root / 'config' / 'database.json').read_text(encoding='utf-8')
        encrypted = (self.root / 'config' / 'postgres_secret.dpapi').read_bytes()
        self.assertNotIn(secret, persisted)
        self.assertNotIn(secret.encode('utf-8'), encrypted)
        self.assertNotIn('password', json.loads(persisted))
        self.assertNotIn('dsn', json.loads(persisted))
        loaded = load_database_config(self.root)
        from psycopg.conninfo import conninfo_to_dict
        self.assertEqual(conninfo_to_dict(loaded.dsn)['password'], secret)
        self.assertEqual(loaded.display_name, config.display_name)
        self.assertTrue(loaded.managed_local)

    @unittest.skipUnless(HAS_PSYCOPG and os.name == 'nt', 'Windows DPAPI and PostgreSQL driver required')
    def test_failed_configuration_replace_restores_previous_secret(self):
        old_password, new_password = 'Old unit secret', 'New unit secret'
        save_postgres_config(self.root, FIELDS, old_password)
        previous = (self.root / 'config' / 'database.json').read_bytes()
        replace = Path.replace
        def fail_configuration(path, target):
            if Path(target).name == 'database.json':
                raise OSError('Injected config replace failure')
            return replace(path, target)
        with patch.object(Path, 'replace', new=fail_configuration), self.assertRaises(OSError):
            save_postgres_config(self.root, {**FIELDS, 'port': 5544}, new_password)
        self.assertEqual((self.root / 'config' / 'database.json').read_bytes(), previous)
        from psycopg.conninfo import conninfo_to_dict
        self.assertEqual(conninfo_to_dict(load_database_config(self.root).dsn)['password'], old_password)
        self.assertEqual(list((self.root / 'config').glob('*.tmp')), [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
