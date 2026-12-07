"""A real Qt + PostgreSQL desktop workflow inside a disposable database schema."""
import importlib.util
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid
import zipfile

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
DSN = os.environ.get('AIU_TEST_POSTGRES_URL', '')
AVAILABLE = bool(DSN) and all(importlib.util.find_spec(name) is not None
                              for name in ('psycopg', 'PySide6', 'barcode', 'argon2'))
ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(AVAILABLE, 'Set AIU_TEST_POSTGRES_URL and install Qt/PostgreSQL dependencies')
class PostgreSQLWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        from PySide6.QtGui import QFontDatabase
        from inventory_app.style import install_vector_style
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        install_vector_style(cls.app)
        if os.name == 'nt':
            for name in ('segoeui.ttf', 'segoeuib.ttf', 'seguisb.ttf'):
                path = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts' / name
                if path.is_file():
                    QFontDatabase.addApplicationFont(str(path))

    def test_all_pages_analysis_profile_and_portable_archive(self):
        import psycopg
        from psycopg import sql
        from PySide6.QtCore import QCoreApplication, QEvent
        from PySide6.QtTest import QTest
        from inventory_app.accounts import AccountService
        from inventory_app.database_browser_dialog import DatabaseBrowserDialog
        from inventory_app.mail_service import MailService
        from inventory_app.postgres_db import PostgresDatabase
        from inventory_app.secure_window import SecureMainWindow
        schema = 'aiu_ui_test_' + uuid.uuid4().hex
        db = PostgresDatabase(DSN, schema=schema)
        window = None
        try:
            db.initialize(seed=False)
            db.set_setting('motion_enabled', False)
            aid = db.add_asset(dict(
                inventory_no='PG-UI-001', serial_no='PG-SERIAL-001', name='PostgreSQL UI компьютер',
                category='ДК', department='IT', owner='QA', location='301', status='Қолданыста',
                purchase_date='2020-01-01', purchase_price=1000, replacement_cost=2000,
                condition_score=35, repairs_12m=4, downtime_hours=50, criticality=4,
                notes='', last_seen='',
            ))
            with tempfile.TemporaryDirectory() as directory:
                mail = MailService(directory)
                accounts = AccountService(db, mail)
                password = 'PostgreSQL graphical integration 2026!'
                accounts.register('PG GUI QA', 'pg-ui@example.kz', password, password)
                token = accounts.login('pg-ui@example.kz', password)
                window = SecureMainWindow(db, ROOT, accounts, token, mail)
                errors = []
                with patch.object(window, 'error', side_effect=lambda error: errors.append(str(error))):
                    window.resize(1366, 768)
                    window.show()
                    self.app.processEvents()
                    self.assertEqual(window.database_chip.text(), 'PostgreSQL')
                    viewers = []
                    with patch.object(DatabaseBrowserDialog, 'exec', lambda dialog: viewers.append(dialog)):
                        window.database_chip.click()
                    self.assertEqual(len(viewers), 1)
                    viewer = viewers[0]
                    self.assertEqual(viewer.tables_list.count(), 17)
                    self.assertEqual(viewer.current_table, 'assets')
                    self.assertIn('PG-UI-001', viewer.record_detail.toPlainText())
                    viewer.close()
                    self.assertEqual(window.stack.count(), 15)
                    for index in range(15):
                        window.navigate(index)
                        self.app.processEvents()
                        self.assertEqual(window.stack.currentIndex(), index)
                    window.check_database_connection()
                    self.assertIn('PostgreSQL', window.statusBar().currentMessage())
                    window.profile_name.setText('PostgreSQL тексерілген профиль')
                    window.save_profile_account()
                    self.assertEqual(accounts.require(token)['full_name'], 'PostgreSQL тексерілген профиль')

                    def wait_for_task():
                        deadline = time.monotonic() + 20
                        while window.workers and time.monotonic() < deadline:
                            QTest.qWait(20)
                        self.app.processEvents()
                        self.assertFalse(window.workers, 'Background analysis did not finish')
                        self.assertEqual(errors, [])

                    window.navigate(3)
                    window.run_ai()
                    wait_for_task()
                    self.assertEqual(window.ai_table.rowCount(), 1)
                    self.assertIn('PG-UI-001', window.ai_detail.toPlainText())
                    self.assertIn('Модель қандай шарттарды тексерді?', window.ai_detail.toPlainText())
                    window.navigate(4)
                    window.calculate_decisions()
                    wait_for_task()
                    self.assertEqual(window.decision_table.rowCount(), 1)
                    self.assertIn('Басымдық ұпайы қалай есептелді?', window.decision_detail.toPlainText())
                    self.assertEqual(len(window.history.search(token, kind='ЖИ')), 1)
                    self.assertEqual(len(window.history.search(token, kind='TOPSIS')), 1)
                    window.open_passport(aid)
                    self.app.processEvents()
                    self.assertIn('PG-UI-001', window.passport_ai.toPlainText())
                    self.assertFalse(window.grab().isNull())
                    bundle = Path(directory) / 'postgres-backup.zip'
                    window.campus.backup_bundle(bundle)
                    with zipfile.ZipFile(bundle) as archive:
                        self.assertTrue(archive.read('data/inventory.db').startswith(b'SQLite format 3\x00'))
                        self.assertIn('PostgreSQL', archive.read('RESTORE.txt').decode())
                    self.assertEqual(errors, [])
                window.close()
                window.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.app.processEvents()
                window = None
        finally:
            if window is not None:
                window.close()
                window.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.app.processEvents()
            db.close()
            with psycopg.connect(DSN, autocommit=True) as conn:
                self.assertTrue(schema.startswith('aiu_ui_test_'))
                conn.execute(sql.SQL('DROP SCHEMA IF EXISTS {} CASCADE').format(sql.Identifier(schema)))


if __name__ == '__main__':
    unittest.main(verbosity=2)
