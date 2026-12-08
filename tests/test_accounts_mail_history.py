"""Account/security tests use real Argon2id and real SQLite; SMTP is a test double.

No mail is sent to an external address. A mock acceptance is NOT proof that a
user's provider, credentials or mailbox delivery work.
"""
import json
import os
from contextlib import closing
from pathlib import Path
import sqlite3
import smtplib
import ssl
import tempfile
import unittest
from unittest.mock import patch,MagicMock

from inventory_app.db import Database
from inventory_app.accounts import (AccountService,AccountError,SessionError,AuthenticatedDatabase,email_address,password_policy)
from inventory_app.history_service import HistoryService
from inventory_app.mail_service import MailService,MailError,SecretStore

PASSWORD='My local campus passphrase 2026'
NEW_PASSWORD='A different campus passphrase 2026'


class FakeClock:
    def __init__(self):self.now=1794441600.0
    def __call__(self):return self.now
    def advance(self,seconds):self.now+=seconds


class FakeMail:
    def __init__(self):self.messages=[];self.ready=True;self.fail=False
    def ensure_ready(self):
        if not self.ready:raise MailError('SMTP бапталмаған')
    def send(self,recipient,subject,body,attachments=()):
        self.ensure_ready()
        if self.fail:raise MailError('SMTP сынақ қатесі')
        self.messages.append((recipient,subject,body,attachments))
        return 'test-message-id'
    def code(self):
        import re
        return re.search(r'Бір реттік код: (\d{8})',self.messages[-1][2]).group(1)


class AccountTests(unittest.TestCase):
    def setUp(self):
        self.db=Database(':memory:');self.db.initialize(seed=True)
        self.clock=FakeClock();self.mail=FakeMail();self.auth=AccountService(self.db,self.mail,clock=self.clock)
        self.user=self.auth.register('Муса Рамазан','ramazan@example.kz',PASSWORD,PASSWORD,'IT')
        self.token=self.auth.login('ramazan@example.kz',PASSWORD)
    def tearDown(self):self.db.close()
    def register_staff(self):return self.auth.register('Екінші студент','daryn@example.kz',PASSWORD,PASSWORD)
    def verify_email(self):
        self.auth.request_verification(self.token,self.user['email'],PASSWORD)
        self.auth.confirm_email(self.token,self.user['email'],self.mail.code())
    def test_first_admin_later_pending(self):
        self.assertTrue(self.user['is_admin']);self.assertTrue(self.user['active'])
        u=self.register_staff();self.assertFalse(u['is_admin']);self.assertFalse(u['active'])
    def test_password_is_argon2id_and_not_plaintext(self):
        row=self.db._conn.execute('SELECT * FROM app_users').fetchone()
        self.assertTrue(row['password_hash'].startswith('$argon2id$'))
        self.assertNotIn(PASSWORD,row['password_hash']);self.assertNotIn('password_hash',self.user)
    def test_unique_salt_for_same_password(self):
        self.register_staff()
        hashes=[r[0] for r in self.db._conn.execute('SELECT password_hash FROM app_users')]
        self.assertNotEqual(*hashes)
    def test_email_case_duplicate(self):
        with self.assertRaises(AccountError):self.auth.register('Тест аты','RAMAZAN@EXAMPLE.KZ',PASSWORD,PASSWORD)
    def test_email_domain_label_length_is_validated(self):
        with self.assertRaises(AccountError):
            self.auth.register('Тест аты','user@'+'a'*64+'.kz',PASSWORD,PASSWORD)
        self.assertEqual(email_address('user@'+'a'*63+'.kz'),'user@'+'a'*63+'.kz')
    def test_password_mismatch(self):
        with self.assertRaises(AccountError):self.auth.register('Тест аты','other@example.kz',PASSWORD,'different')
    def test_short_password_rejected(self):
        with self.assertRaises(AccountError):self.auth.register('Тест аты','other@example.kz','123','123')
    def test_empty_name_rejected(self):
        with self.assertRaises(AccountError):self.auth.register('','other@example.kz',PASSWORD,PASSWORD)
    def test_pending_cannot_login(self):
        self.register_staff()
        with self.assertRaises(AccountError):self.auth.login('daryn@example.kz',PASSWORD)
    def test_admin_approval_allows_login(self):
        u=self.register_staff();self.auth.activate(self.token,u['id'],True)
        t=self.auth.login(u['email'],PASSWORD);self.assertEqual(self.auth.require(t)['id'],u['id'])
    def test_staff_cannot_administer(self):
        u=self.register_staff();self.auth.activate(self.token,u['id'],True);t=self.auth.login(u['email'],PASSWORD)
        with self.assertRaises(AccountError):self.auth.users(t)
        with self.assertRaises(AccountError):self.auth.activate(t,self.user['id'],False)
    def test_admin_cannot_block_self(self):
        with self.assertRaises(AccountError):self.auth.activate(self.token,self.user['id'],False)
    def test_deactivation_revokes_session(self):
        u=self.register_staff();self.auth.activate(self.token,u['id'],True);t=self.auth.login(u['email'],PASSWORD)
        self.auth.activate(self.token,u['id'],False)
        with self.assertRaises(SessionError):self.auth.require(t)
    def test_login_bad_and_unknown_same_message(self):
        errors=[]
        for email in ['ramazan@example.kz','unknown@example.kz']:
            try:self.auth.login(email,'wrong-password')
            except AccountError as exc:errors.append(str(exc))
        self.assertEqual(errors[0],errors[1])
    def test_login_lock_and_timeout(self):
        for _ in range(5):
            with self.assertRaises(AccountError):self.auth.login(self.user['email'],'wrong-password')
        with self.assertRaises(AccountError):self.auth.login(self.user['email'],PASSWORD)
        self.clock.advance(301);self.auth.login(self.user['email'],PASSWORD)
    def test_logout_guards_existing_database_reference(self):
        guarded=AuthenticatedDatabase(self.db,self.auth,self.token)
        read=guarded.list_assets
        self.assertEqual(len(read()),18)
        self.auth.logout(self.token)
        with self.assertRaises(SessionError):read()
        with self.assertRaises(SessionError):guarded.summary()
        with self.assertRaises(SessionError):
            with guarded._transaction():pass
    def test_invalid_token_no_database(self):
        with self.assertRaises(SessionError):AuthenticatedDatabase(self.db,self.auth,'bad')
    def test_session_expiry(self):
        self.clock.advance(self.auth.SESSION_SECONDS+1)
        with self.assertRaises(SessionError):self.auth.require(self.token)
    def test_profile_updates_survive_new_service(self):
        self.auth.update_profile(self.token,'Рамазан Муса','Зертхана')
        other=AccountService(self.db,self.mail,clock=self.clock)
        t=other.login(self.user['email'],PASSWORD)
        self.assertEqual(other.require(t)['full_name'],'Рамазан Муса')
    def test_change_password_checks_old(self):
        with self.assertRaises(AccountError):self.auth.change_password(self.token,'wrong',NEW_PASSWORD,NEW_PASSWORD)
    def test_change_password_revokes_other_sessions(self):
        t2=self.auth.login(self.user['email'],PASSWORD)
        self.auth.change_password(self.token,PASSWORD,NEW_PASSWORD,NEW_PASSWORD)
        self.auth.require(self.token)
        with self.assertRaises(SessionError):self.auth.require(t2)
        with self.assertRaises(AccountError):self.auth.login(self.user['email'],PASSWORD)
        self.auth.login(self.user['email'],NEW_PASSWORD)
    def test_verification_and_email_change(self):
        target='new-address@example.kz'
        self.auth.request_verification(self.token,target,PASSWORD)
        self.assertEqual(self.auth.require(self.token)['email'],self.user['email'])
        self.auth.confirm_email(self.token,target,self.mail.code())
        u=self.auth.require(self.token);self.assertEqual(u['email'],target);self.assertTrue(u['email_verified'])
    def test_verification_requires_current_password(self):
        with self.assertRaises(AccountError):self.auth.request_verification(self.token,'new@example.kz','wrong')
    def test_unverified_password_reset_sends_nothing(self):
        self.auth.request_reset(self.user['email']);self.assertEqual(self.mail.messages,[])
    def test_reset_unknown_same_message(self):
        self.verify_email()
        a=self.auth.request_reset(self.user['email']);b=self.auth.request_reset('nobody@example.kz')
        self.assertEqual(a,b)
    def test_reset_happy_path_old_sessions_invalid(self):
        self.verify_email();self.auth.request_reset(self.user['email']);code=self.mail.code()
        self.auth.reset_password(self.user['email'],code,NEW_PASSWORD,NEW_PASSWORD)
        with self.assertRaises(SessionError):self.auth.require(self.token)
        self.auth.login(self.user['email'],NEW_PASSWORD)
    def test_reset_code_one_time(self):
        self.verify_email();self.auth.request_reset(self.user['email']);code=self.mail.code()
        self.auth.reset_password(self.user['email'],code,NEW_PASSWORD,NEW_PASSWORD)
        with self.assertRaises(AccountError):self.auth.reset_password(self.user['email'],code,PASSWORD,PASSWORD)
    def test_code_expiry(self):
        self.verify_email();self.auth.request_reset(self.user['email']);code=self.mail.code();self.clock.advance(601)
        with self.assertRaises(AccountError):self.auth.reset_password(self.user['email'],code,NEW_PASSWORD,NEW_PASSWORD)
    def test_five_wrong_codes_invalidate_correct_code(self):
        self.auth.request_verification(self.token,self.user['email'],PASSWORD);code=self.mail.code()
        wrong='99999999' if code!='99999999' else '00000000'
        for _ in range(5):
            with self.assertRaises(AccountError):self.auth.confirm_email(self.token,self.user['email'],wrong)
        with self.assertRaises(AccountError):self.auth.confirm_email(self.token,self.user['email'],code)
    def test_throttle_code_requests(self):
        self.auth.request_reset('someone@example.kz')
        with self.assertRaises(AccountError):self.auth.request_reset('someone@example.kz')
        self.clock.advance(61);self.auth.request_reset('someone@example.kz')
    def test_hourly_code_cap(self):
        for _ in range(5):self.auth.request_reset('someone@example.kz');self.clock.advance(61)
        with self.assertRaises(AccountError):self.auth.request_reset('someone@example.kz')
    def test_new_code_revokes_old(self):
        self.auth.request_verification(self.token,self.user['email'],PASSWORD);old=self.mail.code();self.clock.advance(61)
        self.auth.request_verification(self.token,self.user['email'],PASSWORD);new=self.mail.code()
        with self.assertRaises(AccountError):self.auth.confirm_email(self.token,self.user['email'],old)
        self.auth.confirm_email(self.token,self.user['email'],new)
    def test_smtp_error_not_success_and_code_revoked(self):
        self.mail.fail=True
        with self.assertRaises(MailError):self.auth.request_verification(self.token,self.user['email'],PASSWORD)
        row=self.db._conn.execute('SELECT consumed FROM auth_codes ORDER BY id DESC LIMIT 1').fetchone()
        self.assertEqual(row[0],1)
    def test_no_plain_codes_in_database(self):
        self.auth.request_verification(self.token,self.user['email'],PASSWORD);code=self.mail.code()
        self.assertNotIn(code,'\n'.join(self.db._conn.iterdump()))
    def test_wrong_account_cannot_use_code(self):
        self.verify_email();self.auth.request_reset(self.user['email']);code=self.mail.code()
        with self.assertRaises(AccountError):self.auth.reset_password('someone@example.kz',code,NEW_PASSWORD,NEW_PASSWORD)
    def test_missing_smtp_is_explicit(self):
        self.mail.ready=False
        with self.assertRaises(MailError):self.auth.request_reset(self.user['email'])
    def test_sql_injection_email_rejected(self):
        with self.assertRaises(AccountError):self.auth.login("' OR 1=1 --",PASSWORD)
    def test_old_inventory_and_theme_preserved(self):
        self.db.set_setting('theme',{'test':'retained'})
        old=self.db.list_assets()
        self.auth.initialize()
        self.assertEqual(old,self.db.list_assets());self.assertEqual(self.db.get_setting('theme'),{'test':'retained'})
    def test_staff_cannot_export_full_database(self):
        u=self.register_staff();self.auth.activate(self.token,u['id'],True);t=self.auth.login(u['email'],PASSWORD)
        with self.assertRaises(AccountError):
            AuthenticatedDatabase(self.db,self.auth,t).backup('unexpected.db')


class MailTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.mail=MailService(Path(self.tmp.name))
        self.config={'host':'smtp.example.kz','port':465,'security':'SSL','username':'sender@example.kz','sender':'sender@example.kz'}
        self.mail.save(self.config,'smtp-test-not-real-secret')
    def tearDown(self):self.tmp.cleanup()
    def test_config_never_plain_password(self):
        self.assertNotIn('smtp-test-not-real-secret',self.mail.path.read_text())
    def test_memory_secret_not_persisted(self):
        self.assertEqual(self.mail.secrets.get(),'smtp-test-not-real-secret')
        self.assertFalse(self.mail.secrets.path.exists())
    def test_no_credentials_is_error(self):
        self.mail.secrets.memory=''
        with patch.dict(os.environ,{},clear=True):
            with self.assertRaises(MailError):self.mail.ensure_ready()
    def test_invalid_security(self):
        with self.assertRaises(MailError):self.mail.save({**self.config,'security':'NONE'},'password')
    def test_invalid_host(self):
        with self.assertRaises(MailError):self.mail.save({**self.config,'host':'https://smtp.example.kz'},'password')
    def test_invalid_port(self):
        with self.assertRaises(MailError):self.mail.save({**self.config,'port':70000},'password')
    def test_changed_host_requires_password(self):
        with self.assertRaises(MailError):self.mail.save({**self.config,'host':'new.example.kz'})
    def test_subject_injection_rejected(self):
        with self.assertRaises(MailError):self.mail.send('to@example.kz','hello\r\nBcc: other@example.kz','test')
    def test_recipient_injection_rejected(self):
        with self.assertRaises(AccountError):self.mail.send('to@example.kz\r\nBcc: a@example.kz','hello','test')
    @patch('inventory_app.mail_service.smtplib.SMTP_SSL')
    def test_ssl_sends_real_mime_and_attachment(self,mock):
        smtp=mock.return_value.__enter__.return_value;smtp.send_message.return_value={}
        ident=self.mail.send('to@example.kz','Есеп','Сәлем',[('report.pdf',b'%PDF-test','application/pdf')])
        self.assertIn('@',ident);smtp.login.assert_called_once()
        message=smtp.send_message.call_args.args[0]
        self.assertEqual(message['To'],'to@example.kz')
        self.assertEqual(list(message.iter_attachments())[0].get_filename(),'report.pdf')
        self.assertEqual(mock.call_args.kwargs['context'].verify_mode,ssl.CERT_REQUIRED)
        self.assertTrue(mock.call_args.kwargs['context'].check_hostname)
    @patch('inventory_app.mail_service.smtplib.SMTP')
    def test_starttls_before_login(self,mock):
        self.mail.save({**self.config,'port':587,'security':'STARTTLS'},'secret')
        smtp=mock.return_value.__enter__.return_value;smtp.send_message.return_value={}
        self.mail.send('to@example.kz','Hello','body')
        calls=[call[0] for call in smtp.mock_calls]
        self.assertLess(calls.index('starttls'),calls.index('login'))
    @patch('inventory_app.mail_service.smtplib.SMTP_SSL')
    def test_auth_failure_is_not_success(self,mock):
        import smtplib
        smtp=mock.return_value.__enter__.return_value;smtp.login.side_effect=smtplib.SMTPAuthenticationError(535,b'bad')
        with self.assertRaises(MailError):self.mail.send('to@example.kz','Hello','body')
        smtp.send_message.assert_not_called()
    @patch('inventory_app.mail_service.smtplib.SMTP_SSL')
    def test_network_failure(self,mock):
        mock.side_effect=TimeoutError()
        with self.assertRaises(MailError):self.mail.send('to@example.kz','Hello','body')
    @patch('inventory_app.mail_service.smtplib.SMTP_SSL')
    def test_refused_recipient(self,mock):
        mock.return_value.__enter__.return_value.send_message.return_value={'to@example.kz':(550,b'refused')}
        with self.assertRaises(MailError):self.mail.send('to@example.kz','Hello','body')
    @patch('inventory_app.mail_service.smtplib.SMTP_SSL')
    def test_quit_error_after_acceptance_does_not_claim_failure(self,mock):
        connection=mock.return_value
        connection.__enter__.return_value.send_message.return_value={}
        connection.__exit__.side_effect=smtplib.SMTPResponseException(421,b'closing')
        result=self.mail.send('to@example.kz','Hello','body')
        self.assertIn('@',result)
    @patch('inventory_app.mail_service.smtplib.SMTP_SSL')
    def test_data_error_before_acceptance_is_failure(self,mock):
        mock.return_value.__enter__.return_value.send_message.side_effect=smtplib.SMTPDataError(550,b'rejected')
        with self.assertRaises(MailError):self.mail.send('to@example.kz','Hello','body')
    def test_large_attachment_rejected(self):
        with self.assertRaises(MailError):self.mail.send('to@example.kz','Hello','body',[('x.pdf',b'x'*(self.mail.MAX_ATTACHMENT+1),'application/pdf')])
    def test_arbitrary_attachment_type_rejected(self):
        with self.assertRaises(MailError):self.mail.send('to@example.kz','Hello','body',[('x.exe',b'x','application/octet-stream')])
    def test_attachment_path_rejected(self):
        with self.assertRaises(MailError):self.mail.send('to@example.kz','Hello','body',[('../x.pdf',b'x','application/pdf')])
    def test_env_secret(self):
        with patch.dict(os.environ,{'AIU_SMTP_PASSWORD':'from-env'}):self.assertEqual(self.mail.secrets.get(),'from-env')
    @unittest.skipUnless(os.name=='nt','Windows DPAPI cannot run on Linux')
    def test_windows_dpapi_round_trip(self):
        self.mail.secrets.set('secret 123',persist=True);self.mail.secrets.memory=''
        self.assertNotIn(b'secret 123',self.mail.secrets.path.read_bytes())
        self.assertEqual(self.mail.secrets.get(),'secret 123')


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.db=Database(':memory:');self.db.initialize()
        self.clock=FakeClock();self.auth=AccountService(self.db,FakeMail(),clock=self.clock)
        self.u=self.auth.register('Test admin','test@example.kz',PASSWORD,PASSWORD);self.token=self.auth.login(self.u['email'],PASSWORD)
        self.history=HistoryService(self.db,self.auth)
    def tearDown(self):self.db.close()
    def test_snapshot_roundtrip(self):
        ident=self.history.save_analysis(self.token,'ЖИ','Test',{'assets':[1]},[{'label':'Қалыпты'}])
        snap=self.history.analysis(self.token,ident)
        self.assertEqual(snap['inputs'],{'assets':[1]});self.assertEqual(snap['results'],[{'label':'Қалыпты'}])
    def test_snapshot_is_immutable_after_source_mutation(self):
        source={'assets':[1]};ident=self.history.save_analysis(self.token,'ЖИ','Test',source,[]);source['assets'].append(2)
        self.assertEqual(self.history.analysis(self.token,ident)['inputs']['assets'],[1])
    def test_search_kind_and_text(self):
        self.history.save_analysis(self.token,'TOPSIS','Жаңарту бюджеті',{},[])
        self.assertEqual(len(self.history.search(self.token,'БЮДЖЕТ','TOPSIS')),1)
        self.assertEqual(self.history.search(self.token,'БЮДЖЕТ','ЖИ'),[])
    def test_date_filter(self):
        self.history.save_analysis(self.token,'ЖИ','Test',{},[])
        self.assertEqual(self.history.search(self.token,kind='ЖИ',start='2030-01-01'),[])
    def test_date_order_rejected(self):
        with self.assertRaises(AccountError):self.history.search(self.token,start='2030-01-01',end='2020-01-01')
    def test_date_format_rejected(self):
        with self.assertRaises(AccountError):self.history.search(self.token,start='no-date')
    def test_staff_cannot_read_other_personal_snapshot(self):
        ident=self.history.save_analysis(self.token,'ЖИ','Admin private',{},[])
        u=self.auth.register('Staff user','staff@example.kz',PASSWORD,PASSWORD);self.auth.activate(self.token,u['id'],True)
        t=self.auth.login(u['email'],PASSWORD)
        with self.assertRaises(AccountError):self.history.analysis(t,ident)
        self.assertEqual(self.history.search(t,kind='ЖИ'),[])
    def test_inventory_audit_is_visible_only_to_admin(self):
        asset = self.db.list_assets()[0]
        self.db.delete_asset(asset['id'])
        client = self.auth.register('Client user', 'client@example.kz', PASSWORD, PASSWORD)
        self.auth.activate(self.token, client['id'], True)
        client_token = self.auth.login(client['email'], PASSWORD)
        self.assertTrue(self.history.search(self.token, kind='Жабдық'))
        self.assertEqual(self.history.search(client_token, kind='Жабдық'), [])

    def test_client_cannot_create_admin_history_or_export_it(self):
        client = self.auth.register('Client user', 'client@example.kz', PASSWORD, PASSWORD)
        self.auth.activate(self.token, client['id'], True)
        token = self.auth.login(client['email'], PASSWORD)
        with self.assertRaises(AccountError):
            self.history.save_analysis(token, 'ЖИ', 'Test', {}, [])
        with self.assertRaises(AccountError):
            self.history.record_email(token, 'to@example.kz', 'Test', 'report.pdf', 'Test')
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'history.csv'
            with self.assertRaises(AccountError):
                self.history.export_csv(token, path, [])
            self.assertFalse(path.exists())

    def test_logout_blocks_history(self):
        self.auth.logout(self.token)
        with self.assertRaises(SessionError):self.history.search(self.token)
    def test_email_history_failure_and_acceptance(self):
        for status in ['Жіберілмеді','SMTP қабылдады']:
            self.history.record_email(self.token,'to@example.kz','Есеп','report.pdf',status)
        self.assertEqual(len(self.history.search(self.token,kind='Пошта')),2)
    def test_sql_like_characters_in_query_are_data(self):
        self.assertEqual(self.history.search(self.token,"' OR 1=1 --"),[])
    def test_input_hash_changes_with_input(self):
        a=self.history.save_analysis(self.token,'ЖИ','1',{'x':1},[]);b=self.history.save_analysis(self.token,'ЖИ','2',{'x':2},[])
        self.assertNotEqual(self.history.analysis(self.token,a)['input_sha256'],self.history.analysis(self.token,b)['input_sha256'])


class MigrationTests(unittest.TestCase):
    def test_existing_disk_db_backup_and_theme_survive(self):
        with tempfile.TemporaryDirectory() as td:
            db=Database(Path(td)/'inventory.db');db.initialize();db.set_setting('theme',{'custom':True})
            before=db.list_assets();auth=AccountService(db)
            self.assertTrue(Path(auth.migration_backup).is_file())
            self.assertEqual(db.list_assets(),before);self.assertEqual(db.get_setting('theme'),{'custom':True})
            with closing(sqlite3.connect(auth.migration_backup)) as copy:
                self.assertEqual(copy.execute('SELECT COUNT(*) FROM assets').fetchone()[0],18)
                self.assertIsNone(copy.execute("SELECT 1 FROM sqlite_master WHERE name='app_users'").fetchone())
            db.close()

if __name__=='__main__':unittest.main()
