"""Regression tests for account changes while a login worker checks its password."""
import unittest
from unittest.mock import patch
from argon2 import PasswordHasher

from inventory_app.accounts import AccountError, AccountService
from inventory_app.db import Database


PASSWORD = 'Campus login test passphrase 2026!'
NEW_PASSWORD = 'Changed campus passphrase 2026!'


class LoginConsistencyTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(':memory:')
        self.db.initialize(seed=False)
        self.now = 1_800_000_000.0
        self.auth = AccountService(self.db, clock=lambda: self.now)
        self.user = self.auth.register('Тест әкімші', 'admin@example.kz', PASSWORD, PASSWORD)

    def tearDown(self):
        self.db.close()

    def during_verification(self, action):
        verify = self.auth._verify

        def check(hashed, password):
            result = verify(hashed, password)
            action()
            return result

        return patch.object(self.auth, '_verify', side_effect=check)

    def assert_no_login(self):
        self.assertEqual(self.auth.sessions, {})
        self.assertEqual(self.db._conn.execute(
            "SELECT COUNT(*) FROM account_events WHERE action='Кіру'"
        ).fetchone()[0], 0)

    def install_legacy_hash(self):
        hashed = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=1).hash(PASSWORD)
        with self.db._transaction() as conn:
            conn.execute('UPDATE app_users SET password_hash=? WHERE id=?', (hashed, self.user['id']))
        return hashed

    def test_password_change_during_login_is_not_overwritten_by_rehash(self):
        self.install_legacy_hash()
        changed_hash = self.auth.hasher.hash(NEW_PASSWORD)

        def change_password():
            with self.db._transaction() as conn:
                conn.execute('UPDATE app_users SET password_hash=?,auth_version=auth_version+1 WHERE id=?',
                             (changed_hash, self.user['id']))

        with self.during_verification(change_password):
            with self.assertRaisesRegex(AccountError, 'өзгерді'):
                self.auth.login(self.user['email'], PASSWORD)
        self.assert_no_login()
        self.assertEqual(self.db._conn.execute('SELECT password_hash FROM app_users').fetchone()[0], changed_hash)
        token = self.auth.login(self.user['email'], NEW_PASSWORD)
        self.assertEqual(self.auth.require(token)['id'], self.user['id'])

    def test_account_deactivated_during_login_does_not_get_session(self):
        def deactivate():
            with self.db._transaction() as conn:
                conn.execute('UPDATE app_users SET active=0,auth_version=auth_version+1 WHERE id=?', (self.user['id'],))

        with self.during_verification(deactivate):
            with self.assertRaises(AccountError):
                self.auth.login(self.user['email'], PASSWORD)
        self.assert_no_login()

    def test_email_changed_during_login_does_not_get_session(self):
        def change_email():
            with self.db._transaction() as conn:
                conn.execute("UPDATE app_users SET email='changed@example.kz',auth_version=auth_version+1 WHERE id=?",
                             (self.user['id'],))

        with self.during_verification(change_email):
            with self.assertRaises(AccountError):
                self.auth.login(self.user['email'], PASSWORD)
        self.assert_no_login()

    def set_login_block(self):
        with self.db._transaction() as conn:
            conn.execute('INSERT INTO auth_attempts(email,failures,blocked_until) VALUES (?,?,?)',
                         (self.user['email'], self.auth.LOGIN_LIMIT, self.now + self.auth.LOGIN_BLOCK_SECONDS))

    def test_inflight_bad_password_does_not_clear_concurrent_login_block(self):
        with self.during_verification(self.set_login_block):
            with self.assertRaisesRegex(AccountError, 'шектелді'):
                self.auth.login(self.user['email'], 'Wrong password')
        with self.assertRaisesRegex(AccountError, 'шектелді'):
            self.auth.login(self.user['email'], PASSWORD)
        self.assert_no_login()
        self.now += self.auth.LOGIN_BLOCK_SECONDS + 1
        token = self.auth.login(self.user['email'], PASSWORD)
        self.assertEqual(self.auth.require(token)['id'], self.user['id'])

    def test_inflight_valid_password_respects_concurrent_login_block(self):
        with self.during_verification(self.set_login_block):
            with self.assertRaisesRegex(AccountError, 'шектелді'):
                self.auth.login(self.user['email'], PASSWORD)
        self.assert_no_login()

    def test_password_hash_upgrade_still_allows_login(self):
        old_hash = self.install_legacy_hash()
        token = self.auth.login(self.user['email'], PASSWORD)
        self.assertEqual(self.auth.require(token)['id'], self.user['id'])
        current_hash = self.db._conn.execute('SELECT password_hash FROM app_users').fetchone()[0]
        self.assertNotEqual(current_hash, old_hash)
        self.assertTrue(self.auth.hasher.verify(current_hash, PASSWORD))


if __name__ == '__main__':
    unittest.main()
