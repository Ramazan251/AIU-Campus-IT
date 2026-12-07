"""Actual selection, history and laptop-layout regressions; all data is temporary."""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
HAS_QT = all(importlib.util.find_spec(name) is not None for name in ('PySide6', 'barcode', 'argon2'))
ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(HAS_QT, 'Actual Qt/account dependencies are unavailable')
class ExplanationUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtGui import QFontDatabase
        from PySide6.QtWidgets import QApplication
        from inventory_app.style import install_vector_style
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        install_vector_style(cls.app)
        if os.name == 'nt':
            for name in ('segoeui.ttf', 'segoeuib.ttf', 'seguisb.ttf'):
                font = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts' / name
                if font.is_file():
                    QFontDatabase.addApplicationFont(str(font))

    def setUp(self):
        from inventory_app.db import Database
        from inventory_app.premium_window import PremiumMainWindow
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / 'explanation.db')
        self.db.initialize(seed=False)
        self.db.set_setting('motion_enabled', False)
        for i, condition in enumerate((95, 48, 12), 1):
            self.db.add_asset(dict(
                inventory_no=f'QA-{i}', serial_no=f'QA-SERIAL-{i}', name=f'QA machine {i}',
                category='ДК', department='IT', owner='QA', location='301-аудитория',
                status='Қолданыста', purchase_date='2020-01-01', purchase_price=1000,
                replacement_cost=2000 * i, condition_score=condition, repairs_12m=i-1,
                downtime_hours=10 * (i-1), criticality=3, notes='', last_seen='',
            ))
        self.window = PremiumMainWindow(self.db, ROOT)
        self.window.show()
        self.flush()

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.flush()
        self.db.close()
        self.tmp.cleanup()

    def flush(self):
        from PySide6.QtCore import QCoreApplication, QEvent
        from PySide6.QtTest import QTest
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        QTest.qWait(10)

    def predictions(self):
        return self.window.engine.predict_many(self.db.list_assets())

    def test_sorted_ai_selection_shows_the_selected_asset_evidence(self):
        from PySide6.QtCore import Qt
        self.window.render_ai(self.predictions())
        self.window.ai_table.sortItems(0, Qt.SortOrder.DescendingOrder)
        for row in range(self.window.ai_table.rowCount()):
            self.window.ai_table.selectRow(row)
            self.flush()
            number = self.window.ai_table.item(row, 0).text()
            text = self.window.ai_detail.toPlainText()
            self.assertIn(number, text)
            self.assertIn('Қандай деректер қолданылды?', text)
            self.assertIn('Модель қандай шарттарды тексерді?', text)
            self.assertIn('Басымдық ұпайы қалай есептелді?', text)
            self.assertTrue(self.window.ai_expand_button.isEnabled())

    def test_empty_result_and_data_refresh_remove_old_explanations(self):
        self.window.render_ai(self.predictions())
        self.assertTrue(self.window.ai_detail.toPlainText())
        self.window.render_ai([])
        self.assertEqual(self.window.ai_detail.toPlainText(), '')
        self.assertFalse(self.window.ai_expand_button.isEnabled())
        self.window.render_ai(self.predictions())
        self.window.refresh_data()
        self.assertEqual(self.window.ai_table.rowCount(), 0)
        self.assertEqual(self.window.ai_detail.toPlainText(), '')
        self.assertFalse(self.window.ai_expand_button.isEnabled())

    def test_refresh_preserves_selected_entity_when_sorted_rows_move(self):
        from PySide6.QtCore import Qt
        predictions = self.predictions()
        self.window.render_ai(predictions)
        self.window.ai_table.selectRow(1)
        selected_id = self.window.ai_table.item(1, 0).data(Qt.ItemDataRole.UserRole)
        selected_number = self.window.ai_table.item(1, 0).text()
        seen = []
        self.window.ai_table.itemSelectionChanged.connect(
            lambda: seen.append(self.window.ai_detail.toPlainText()))
        # Recompute the selected asset's score from different measurements,
        # making its sort position change while its database identity remains.
        asset = self.db.get_asset(selected_id)
        changed = self.window.engine.predict({**asset, 'condition_score': 0,
                                             'repairs_12m': 10, 'downtime_hours': 200})
        replacement = {**asset, **changed}
        self.window.render_ai([replacement if row['id'] == selected_id else row
                               for row in reversed(predictions)])
        current = self.window.ai_table.item(self.window.ai_table.currentRow(), 0)
        self.assertEqual(current.data(Qt.ItemDataRole.UserRole), selected_id)
        self.assertIn(selected_number, self.window.ai_detail.toPlainText())
        self.assertEqual(len(seen), 1, 'Partially populated rows must not emit selection changes')
        self.assertIn(selected_number, seen[0])

    def test_expanded_explanation_contains_the_current_result(self):
        self.window.render_ai(self.predictions())
        with patch.object(self.window, 'show_text') as show:
            self.window.ai_expand_button.click()
            show.assert_called_once()
            self.assertTrue(show.call_args.kwargs['html'])
            self.assertIn(self.window.ai_table.item(0, 0).text(), show.call_args.args[1])

    def test_sorted_topsis_selection_matches_the_budget_explanation(self):
        from PySide6.QtCore import Qt
        from inventory_app.decision import rank_assets
        result = rank_assets(self.db.list_assets(), self.predictions(), budget=5000)
        self.window.render_decisions(result)
        self.window.decision_table.sortItems(1, Qt.SortOrder.DescendingOrder)
        for index in range(self.window.decision_table.rowCount()):
            self.window.decision_table.selectRow(index)
            self.flush()
            number = self.window.decision_table.item(index, 1).text()
            row = next(row for row in result['ranking'] if row['inventory_no'] == number)
            text = self.window.decision_detail.toPlainText()
            self.assertIn(number, text)
            self.assertIn(row['budget_reason'], text)
            self.assertIn('Осы салыстырудағы ЖИ бағасының негізі', text)

    def test_ai_panels_adapt_without_overlapping_on_laptop_and_desktop(self):
        from PySide6.QtCore import Qt
        self.window.navigate(3)
        for width, height, orientation in ((1000, 620, Qt.Orientation.Vertical),
                                            (1366, 768, Qt.Orientation.Horizontal)):
            self.window.resize(width, height)
            self.flush()
            panels = self.window.ai_panels
            self.assertEqual(panels.orientation(), orientation)
            first, second = panels.widget(0).geometry(), panels.widget(1).geometry()
            self.assertFalse(first.intersects(second))
            self.assertGreaterEqual(first.height(), 210)
            self.assertGreaterEqual(second.height(), 240)
            scroll = self.window.stack.currentWidget()
            scroll.ensureWidgetVisible(self.window.ai_expand_button)
            self.flush()
            self.assertGreater(self.window.ai_expand_button.visibleRegion().boundingRect().height(), 0)

    def test_asset_actions_do_not_cover_table_with_large_font_on_small_screen(self):
        from PySide6.QtCore import QPoint, QRect
        from PySide6.QtWidgets import QPushButton, QScrollArea
        from inventory_app.themes import default_theme
        theme = default_theme()
        theme['font_size'] = 18
        self.window.apply_theme(theme, persist=False)
        self.window.resize(1000, 620)
        self.window.navigate(1)
        self.flush()
        scroll = self.window.stack.currentWidget()
        self.assertIsInstance(scroll, QScrollArea)
        body = scroll.widget()
        table = self.window.assets_table
        bounds = QRect(table.mapTo(body, QPoint()), table.size())
        actions = body.findChildren(QPushButton)
        for action in actions:
            rect = QRect(action.mapTo(body, QPoint()), action.size())
            self.assertFalse(bounds.intersects(rect), action.text())
            self.assertGreaterEqual(action.height(), action.minimumSizeHint().height())
        final = next(button for button in actions if button.text() == 'Цифрлық паспортты ашу')
        scroll.ensureWidgetVisible(final)
        self.flush()
        self.assertGreater(final.visibleRegion().boundingRect().height(), 0)

    def test_history_displays_saved_evidence_after_live_data_changes_and_sort(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QDialog, QTableWidget, QTextEdit
        from inventory_app.accounts import AccountService
        from inventory_app.mail_service import MailService
        from inventory_app.secure_window import SecureMainWindow
        self.window.close()
        self.window.deleteLater()
        self.flush()
        mail = MailService(Path(self.tmp.name))
        accounts = AccountService(self.db, mail)
        password = 'Explanation history password 2026!'
        accounts.register('QA', 'qa@example.kz', password, password)
        token = accounts.login('qa@example.kz', password)
        self.window = SecureMainWindow(self.db, ROOT, accounts, token, mail)
        records = self.predictions()
        self.window.history.save_analysis(token, 'ЖИ', 'Saved evidence QA', {}, records)
        self.window.history_kind.setCurrentText('ЖИ')
        self.window.refresh_history()
        first = self.db.list_assets()[0]
        self.db.update_asset(first['id'], {**first, 'name': 'CHANGED LIVE NAME', 'condition_score': 1})
        inspected = []

        def inspect(dialog):
            table = dialog.findChild(QTableWidget)
            detail = dialog.findChild(QTextEdit)
            table.sortItems(0, Qt.SortOrder.DescendingOrder)
            for index in range(table.rowCount()):
                table.selectRow(index)
                number = table.item(index, 0).text()
                text = detail.toPlainText()
                self.assertIn(number, text)
                self.assertNotIn('CHANGED LIVE NAME', text)
                self.assertIn('Қандай деректер қолданылды?', text)
            inspected.append(True)
            return QDialog.DialogCode.Accepted

        with patch.object(QDialog, 'exec', new=inspect), patch.object(self.window, 'error') as error:
            self.window.open_history_result()
            error.assert_not_called()
        self.assertEqual(inspected, [True])


if __name__ == '__main__':
    unittest.main(verbosity=2)
