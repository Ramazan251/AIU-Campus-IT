"""Regression tests for the two database table viewer entry points."""
import importlib.util
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from inventory_app.database_browser import DatabaseBrowser
from inventory_app.database_browser_app import open_readonly_database
from inventory_app.db import Database


class DatabaseBrowserTests(unittest.TestCase):
    def test_standalone_sqlite_does_not_initialize_or_change_the_journal(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'older.db'
            with self.assertRaises(ValueError):
                open_readonly_database(directory, sqlite_path=path)
            self.assertFalse(path.exists())
            writer = sqlite3.connect(path)
            writer.execute('CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)')
            writer.execute('CREATE TABLE unrelated (value TEXT)')
            writer.commit()
            writer.close()
            with open_readonly_database(directory, sqlite_path=path) as reader:
                self.assertEqual(reader._conn.execute('PRAGMA journal_mode').fetchone()[0], 'delete')
                self.assertEqual([r['name'] for r in DatabaseBrowser(reader).tables()], ['settings'])
                with self.assertRaises(sqlite3.OperationalError):
                    reader._conn.execute("INSERT INTO settings VALUES ('test', 'value')")

    @unittest.skipUnless(importlib.util.find_spec('PySide6'), 'Qt unavailable')
    def test_dialog_pagination_refresh_and_session_revocation(self):
        from PySide6.QtWidgets import QApplication
        from inventory_app.database_browser_dialog import DatabaseBrowserDialog
        app = QApplication.instance() or QApplication([])
        with Database(':memory:') as db:
            db.initialize(seed=False)
            for number in range(102):
                db.set_setting(f'item_{number:03}', number)
            before = db._conn.total_changes
            authorized = True
            dialog = DatabaseBrowserDialog(db, authorize=lambda: authorized)
            self.addCleanup(dialog.close)
            settings_row = list(dialog._table_labels).index('settings')
            dialog.tables_list.setCurrentRow(settings_row)
            self.assertEqual(dialog.data_table.rowCount(), 100)
            self.assertIn('item_000', dialog.record_detail.toPlainText())
            dialog.next_button.click()
            self.assertEqual(dialog.offset, 100)
            self.assertIn('item_100', dialog.record_detail.toPlainText())
            dialog.refresh_button.click()
            self.assertEqual(dialog.offset, 100)
            dialog.previous_button.click()
            self.assertEqual(dialog.offset, 0)
            self.assertEqual(db._conn.total_changes, before)
            authorized = False
            dialog._check_authorization()
            self.assertEqual(dialog.data_table.rowCount(), 0)
            self.assertEqual(dialog.tables_list.count(), 0)
            self.assertEqual(dialog.record_detail.toPlainText(), '')
            dialog.close()
            app.processEvents()


if __name__ == '__main__':
    unittest.main()
