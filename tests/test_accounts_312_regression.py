"""Regression checks for the user's actual .execute() failure and account flow.
Real SQLite/Argon2; no Qt dependency and no outbound network/email.
"""
from pathlib import Path
import csv
import json
import tempfile
import unittest
from inventory_app.accounts import AccountService, AccountError, SessionError, AuthenticatedDatabase
from inventory_app.db import Database
from inventory_app.campus_service import CampusService
from inventory_app.history_service import HistoryService
from inventory_app.ai_engine import AIEngine
from inventory_app.decision import rank_assets

ROOT = Path(__file__).resolve().parents[1]
PASSWORD='Local test account passphrase 2026!'
NEW_PASSWORD='New local test passphrase 2026!'

class Clock:
    def __init__(self): self.time=1794441600.0
    def __call__(self): return self.time

class SessionRegressionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
        self.db=Database(self.root/'test.db'); self.db.initialize()
        self.clock=Clock(); self.auth=AccountService(self.db,clock=self.clock)
        self.user=self.auth.register('Тест әкімші','admin@example.kz',PASSWORD,PASSWORD,'IT')
        self.token=self.auth.login(self.user['email'],PASSWORD)
        self.proxy=AuthenticatedDatabase(self.db,self.auth,self.token)
        self.campus=CampusService(self.proxy,self.root)
    def tearDown(self): self.db.close();self.tmp.cleanup()
    def test_connection_is_not_a_python_function(self):
        self.assertTrue(callable(self.db._conn)) # the cause of the original bug
        self.assertFalse(callable(self.proxy._conn))
        self.assertEqual(self.proxy._conn.execute('SELECT 42').fetchone()[0],42)
    def test_full_campus_initialization_through_authenticated_database(self):
        self.campus.initialize()
        self.assertGreater(len(self.campus.rooms()),0)
        self.assertEqual(len(self.proxy.list_assets()),18)
    def test_all_campus_readers_have_execute(self):
        self.campus.initialize();asset=self.proxy.list_assets()[0]
        self.campus.rooms();self.campus.tickets();self.campus.profile(asset['id'])
        self.campus.documents(asset['id']);self.campus.observations(asset['id'])
    def test_campus_reinitialization_preserves_equipment_and_theme(self):
        self.db.set_setting('theme',{'custom':'not overwritten'})
        self.campus.initialize();before=self.db.list_assets()
        self.campus.initialize()
        self.assertEqual(before,self.db.list_assets())
        self.assertEqual(self.db.get_setting('theme'),{'custom':'not overwritten'})
    def test_cached_connection_denied_after_logout(self):
        connection=self.proxy._conn
        self.auth.logout(self.token)
        with self.assertRaises(SessionError):connection.execute('SELECT * FROM assets')
    def test_cached_execute_method_denied_after_logout(self):
        execute=self.proxy._conn.execute
        self.auth.logout(self.token)
        with self.assertRaises(SessionError):execute('SELECT * FROM assets')
    def test_cached_cursor_fetch_denied_after_logout(self):
        cursor=self.proxy._conn.execute('SELECT * FROM assets')
        self.auth.logout(self.token)
        with self.assertRaises(SessionError):cursor.fetchall()
        cursor.close()
    def test_cached_iterator_denied_after_logout(self):
        cursor=self.proxy._conn.execute('SELECT * FROM assets')
        self.assertIsNotNone(next(cursor))
        self.auth.logout(self.token)
        with self.assertRaises(SessionError):next(cursor)
    def test_cursor_has_no_public_raw_connection_escape(self):
        cursor=self.proxy._conn.execute('SELECT 1')
        self.assertFalse(hasattr(cursor,'connection'))
        self.assertFalse(hasattr(self.proxy._conn,'cursor'))
    def test_cached_connection_denied_after_password_reset_version_change(self):
        second=self.auth.login(self.user['email'],PASSWORD)
        connection=AuthenticatedDatabase(self.db,self.auth,second)._conn
        self.auth.change_password(self.token,PASSWORD,NEW_PASSWORD,NEW_PASSWORD)
        with self.assertRaises(SessionError):connection.execute('SELECT 1')
        self.assertEqual(self.proxy._conn.execute('SELECT 1').fetchone()[0],1)
    def test_expired_session_denies_campus_read(self):
        self.campus.initialize();self.clock.time+=self.auth.SESSION_SECONDS+1
        with self.assertRaises(SessionError):self.campus.rooms()
    def test_transaction_rolls_back_if_expiry_occurs_during_write(self):
        with self.assertRaises(SessionError):
            with self.proxy._transaction() as conn:
                conn.execute("INSERT INTO settings(key,value) VALUES('test_expiry','1')")
                self.clock.time+=self.auth.SESSION_SECONDS+1
        self.assertIsNone(self.db.get_setting('test_expiry'))
    def test_guarded_transaction_cursor_lastrowid(self):
        with self.proxy._transaction() as conn:
            cursor=conn.execute("INSERT INTO account_events(happened_at,action) VALUES('2026-11-12','test')")
            self.assertGreater(cursor.lastrowid,0);self.assertEqual(cursor.rowcount,1)
    def test_client_cannot_open_management_database(self):
        client = self.auth.register('Екінші студент', 'staff@example.kz', PASSWORD, PASSWORD, 'IT')
        self.auth.activate(self.token, client['id'], True)
        client_token = self.auth.login(client['email'], PASSWORD)
        with self.assertRaises(AccountError):
            AuthenticatedDatabase(self.db, self.auth, client_token)

    def test_admin_methods_and_cursors_recheck_role(self):
        list_assets = self.proxy.list_assets
        conn = self.proxy._conn
        cursor = conn.execute("SELECT 1")
        with self.db._transaction() as raw:
            raw.execute("UPDATE app_users SET is_admin=0 WHERE id=?", (self.user['id'],))
        for operation in (list_assets, cursor.fetchone, lambda: conn.execute("SELECT 1")):
            with self.subTest(operation=operation), self.assertRaises(AccountError):
                operation()
        cursor.close()

    def test_reopened_database_preserves_account_profile_and_new_password(self):
        self.auth.update_profile(self.token,'Өзгерген есім','Кітапхана')
        self.auth.change_password(self.token,PASSWORD,NEW_PASSWORD,NEW_PASSWORD)
        self.auth.logout(self.token)
        other=Database(self.root/'test.db')
        try:
            other.initialize();service=AccountService(other)
            with self.assertRaises(AccountError):service.login(self.user['email'],PASSWORD)
            token=service.login(self.user['email'],NEW_PASSWORD)
            self.assertEqual(service.require(token)['full_name'],'Өзгерген есім')
            self.assertEqual(service.require(token)['department'],'Кітапхана')
        finally:other.close()
    def test_history_action_filter(self):
        self.auth.update_profile(self.token,'Жаңартылған есім','IT')
        h=HistoryService(self.db,self.auth)
        result=h.search(self.token,kind='Аккаунт',action='Профиль өзгерді')
        self.assertEqual(len(result),1);self.assertEqual(result[0]['action'],'Профиль өзгерді')
        self.assertIn('Профиль өзгерді',h.actions(self.token,'Аккаунт'))
    def test_history_combined_query_date_kind_action(self):
        h=HistoryService(self.db,self.auth);key=h.save_analysis(self.token,'ЖИ','Зертхана тексеруі',{},[])
        day=h.analysis(self.token,key)['happened_at'][:10]
        rows=h.search(self.token,'зертхана','ЖИ',day,day,action='Талдау сақталды')
        self.assertEqual([r['ref'] for r in rows],[f'analysis:{key}'])
        self.assertEqual(h.search(self.token,'табылмайтын сөз','ЖИ'),[])
    def test_invalid_history_kind_is_validation_error(self):
        h=HistoryService(self.db,self.auth)
        with self.assertRaises(AccountError):h.search(self.token,kind='invented')
    def test_broken_snapshot_has_clear_error(self):
        h=HistoryService(self.db,self.auth);key=h.save_analysis(self.token,'ЖИ','x',{},[])
        self.db._conn.execute('UPDATE analysis_history SET result_json=? WHERE id=?',('{not JSON',key))
        with self.assertRaisesRegex(AccountError,'бүлінген'):h.analysis(self.token,key)
    def test_changed_snapshot_inputs_detected(self):
        h=HistoryService(self.db,self.auth);key=h.save_analysis(self.token,'ЖИ','x',{},[])
        self.db._conn.execute('UPDATE analysis_history SET input_json=? WHERE id=?',('{"changed":1}',key))
        with self.assertRaisesRegex(AccountError,'бүлінген'):h.analysis(self.token,key)
    def test_history_csv_preserves_unicode_and_escapes_formula(self):
        h=HistoryService(self.db,self.auth);key=h.save_analysis(self.token,'ЖИ','  =1+1',{},[])
        rows=h.search(self.token,kind='ЖИ');dest=self.root/'history.csv'
        h.export_csv(self.token,dest,rows)
        with dest.open(encoding='utf-8-sig',newline='') as f:data=list(csv.reader(f,delimiter=';'))
        self.assertEqual(data[1][1],'ЖИ');self.assertTrue(data[1][-1].startswith("'"))
    def test_history_csv_after_logout_denied(self):
        h=HistoryService(self.db,self.auth);rows=h.search(self.token)
        self.auth.logout(self.token);dest=self.root/'history.csv'
        with self.assertRaises(SessionError):h.export_csv(self.token,dest,rows)
        self.assertFalse(dest.exists())
    def test_ai_result_saved_reopened_and_ownership_checked(self):
        h=HistoryService(self.db,self.auth);assets=self.proxy.list_assets()
        engine=AIEngine(ROOT/'models'/'maintenance_tree.json')
        result=engine.predict_many(assets)
        key=h.save_analysis(self.token,'ЖИ','Тексеру',{'assets':assets},result)
        # Create a new service instance reading the same file, not an in-memory replay.
        other=Database(self.root/'test.db')
        try:
            account=AccountService(other);token=account.login(self.user['email'],PASSWORD)
            snapshot=HistoryService(other,account).analysis(token,key)
            self.assertEqual(snapshot['results'],result)
        finally:other.close()
    def test_topsis_archive_contains_weights_budget_and_result(self):
        h=HistoryService(self.db,self.auth);assets=self.proxy.list_assets()
        results=AIEngine(ROOT/'models'/'maintenance_tree.json').predict_many(assets)
        rank=rank_assets(assets,results,budget=1_000_000)
        key=h.save_analysis(self.token,'TOPSIS','Бюджет',{'budget':1_000_000,'assets':assets},rank)
        snapshot=h.analysis(self.token,key)
        self.assertEqual(snapshot['results'],rank)
        self.assertEqual(snapshot['inputs']['budget'],1_000_000)
    def test_history_staff_cannot_open_other_users_analysis(self):
        h=HistoryService(self.db,self.auth)
        key=h.save_analysis(self.token,'ЖИ','Private analysis',{},[])
        staff=self.auth.register('Басқа студент','other@example.kz',PASSWORD,PASSWORD)
        self.auth.activate(self.token,staff['id'],True)
        token=self.auth.login(staff['email'],PASSWORD)
        with self.assertRaises(AccountError):h.analysis(token,key)
        self.assertEqual(h.search(token,kind='ЖИ'),[])
    def test_no_smtp_never_reports_code_sent(self):
        with self.assertRaisesRegex(AccountError,'SMTP'):
            self.auth.request_reset(self.user['email'])

if __name__=='__main__':unittest.main(verbosity=2)
