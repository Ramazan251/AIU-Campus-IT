"""Portable local-server bootstrap safety, plus opt-in real Windows checks."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import traceback
import unittest
from unittest.mock import MagicMock, patch

from tools import local_postgres as local


@unittest.skipUnless(os.name == 'nt', 'Local managed runtime is Windows-only')
class LocalBootstrapTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_default_installation_uses_local_appdata_not_project_or_onedrive(self):
        with patch.dict(os.environ, {'LOCALAPPDATA': str(self.root)}):
            self.assertEqual(local.installation_root(), self.root / 'AIU Campus IT' / 'PostgreSQL')

    def test_nonempty_unrecognized_cluster_is_not_overwritten(self):
        data = self.root / 'data'; data.mkdir()
        marker = data / 'important.bin'; marker.write_bytes(b'preserve me')
        with patch.object(local, '_run') as run:
            with self.assertRaises(local.LocalPostgresError):
                local._init_cluster(self.root, self.root / 'bin')
            run.assert_not_called()
        self.assertEqual(marker.read_bytes(), b'preserve me')

    def test_existing_other_major_cluster_is_not_reinitialized(self):
        data = self.root / 'data'; data.mkdir()
        (data / 'PG_VERSION').write_text('17', encoding='ascii')
        with patch.object(local, '_run') as run:
            with self.assertRaises(local.LocalPostgresError):
                local._init_cluster(self.root, self.root / 'bin')
            run.assert_not_called()
        self.assertEqual((data / 'PG_VERSION').read_text(encoding='ascii'), '17')

    def test_corrupt_metadata_is_rejected_without_contents_in_error(self):
        sensitive = 'not-a-real-password-METADATA'
        (self.root / 'managed.json').write_text(sensitive, encoding='utf-8')
        try:
            local._metadata(self.root)
        except local.LocalPostgresError as error:
            self.assertNotIn(sensitive, ''.join(traceback.format_exception(error)))
        else:
            self.fail('Corrupt metadata accepted')

    def test_process_failures_never_echo_output_or_password(self):
        sensitive = b'not-a-real-password-PROCESS'
        with patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 1, sensitive, sensitive)):
            with self.assertRaises(local.LocalPostgresError) as error:
                local._run(['postgres.exe', '--version'])
        self.assertNotIn(sensitive.decode(), str(error.exception))

    def test_background_start_has_no_capture_pipe_and_hides_console(self):
        result = subprocess.CompletedProcess([], 0, None, None)
        with patch.object(subprocess, 'run', return_value=result) as run:
            local._run(['pg_ctl.exe', 'start'], capture=False)
        self.assertEqual(run.call_args.kwargs['stdout'], subprocess.DEVNULL)
        self.assertEqual(run.call_args.kwargs['stderr'], subprocess.DEVNULL)
        self.assertEqual(run.call_args.kwargs['creationflags'], subprocess.CREATE_NO_WINDOW)
        self.assertNotIn('shell', run.call_args.kwargs)

    def test_dpapi_secret_roundtrip_is_not_overridden_by_smtp_environment(self):
        value = local._secret(self.root, 'app_secret', create=True)
        raw = (self.root / 'app_secret.dpapi').read_bytes()
        self.assertNotIn(value.encode(), raw)
        with patch.dict(os.environ, {'AIU_SMTP_PASSWORD': 'unrelated-smtp-secret'}):
            self.assertEqual(local._secret(self.root, 'app_secret'), value)

    def test_get_credentials_is_read_only_and_does_not_start_a_server(self):
        data = self.root / 'data'; data.mkdir()
        (data / 'PG_VERSION').write_text(local.MAJOR, encoding='ascii')
        local._write_json(self.root / 'managed.json', {'schema_version': 1, 'major': local.MAJOR, 'port': 54329})
        password = local._secret(self.root, 'app_secret', create=True)
        before = {file.name: file.read_bytes() for file in self.root.iterdir() if file.is_file()}
        with patch.object(local, 'ensure_running') as run:
            credentials = local.get_db_credentials(self.root)
            run.assert_not_called()
        self.assertEqual(credentials['password'], password)
        self.assertEqual(credentials['host'], '127.0.0.1')
        self.assertEqual(before, {file.name: file.read_bytes() for file in self.root.iterdir() if file.is_file()})


@unittest.skipUnless(os.environ.get('AIU_TEST_LOCAL_POSTGRES') == '1', 'Opt-in real local PostgreSQL check')
class RealLocalBootstrapTests(unittest.TestCase):
    def test_existing_cluster_is_preserved_and_application_role_is_not_superuser(self):
        import psycopg
        root = local.installation_root()
        before = (root / 'managed.json').read_bytes()
        info = local.ensure_running()
        self.assertEqual(before, (root / 'managed.json').read_bytes())
        self.assertNotIn('password', info)
        with psycopg.connect(**local.get_db_credentials()) as connection:
            self.assertEqual(connection.execute('SHOW server_encoding').fetchone()[0], 'UTF8')
            self.assertEqual(connection.execute('SHOW listen_addresses').fetchone()[0], '127.0.0.1')
            self.assertEqual(connection.execute('SELECT rolsuper, rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname=current_user').fetchone(), (False, False, False))
        config = (root / 'data' / 'pg_hba.conf').read_text(encoding='utf-8')
        rules = [line for line in config.splitlines() if line.strip() and not line.lstrip().startswith('#')]
        self.assertTrue(rules)
        self.assertTrue(all('scram-sha-256' in line for line in rules))


if __name__ == '__main__':
    unittest.main(verbosity=2)
