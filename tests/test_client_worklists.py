"""Keyboard and selection behavior of the desktop client's two worklists."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication = None


@unittest.skipUnless(QApplication, "PySide6 is required")
class ClientWorklistTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_status_counter_and_room_table_open_the_selected_target(self):
        from PySide6.QtWidgets import QLabel
        from inventory_app.client_shell import workspace_css
        from inventory_app.client_ui_pages import OverviewPage
        from inventory_app.premium_widgets import premium_css
        from inventory_app.themes import default_theme, stylesheet

        page = OverviewPage(".")
        self.addCleanup(page.deleteLater)
        self.addCleanup(page.close)
        theme = default_theme("Түнгі графит")
        page.setStyleSheet(stylesheet(theme) + premium_css(theme) + workspace_css(theme))
        page.resize(640, 460)
        page.update_rooms([{"location": "204", "equipment_count": 5},
                           {"location": "204A", "equipment_count": 1}])
        page.update_records([])
        rooms, statuses = [], []
        page.catalogRequested.connect(rooms.append)
        page.statusRequested.connect(statuses.append)
        page.show()
        self.app.processEvents()
        for status, cell in page.status_buttons.items():
            number = page.counts[status]
            caption = next(w for w in cell.findChildren(QLabel) if w is not number)
            self.assertGreaterEqual(caption.height(), caption.fontMetrics().height())
            self.assertGreaterEqual(number.height(), number.fontMetrics().height())
            self.assertLess(number.geometry().bottom(), caption.geometry().top())
        page.room.setCurrentIndex(page.room.findData("204A"))
        self.assertEqual(page.room_table.currentItem().text(), "204A")
        page.room_table.setFocus()
        QTest.keyClick(page.room_table, Qt.Key.Key_Return)
        self.assertEqual(rooms, ["204A"])
        page.status_buttons["Қаралуда"].click()
        self.assertEqual(statuses, ["Қаралуда"])

    def test_catalog_filters_and_selection_keyboard_actions(self):
        from inventory_app.client_ui_pages import EquipmentPage

        page = EquipmentPage()
        self.addCleanup(page.deleteLater)
        self.addCleanup(page.close)
        record = {"id": 1, "inventory_no": "H-1", "name": "Projector",
                  "category": "Монитор", "location": "204", "status": "Қолданыста"}
        page.update_records([record])
        page.show()
        self.app.processEvents()
        chosen = []
        page.selectionRequested.connect(chosen.append)
        page.grid.setFocus()
        QTest.keyClick(page.grid, Qt.Key.Key_Return)
        self.assertEqual(chosen, [record])
        page.search.setText("missing")
        page.update_records([])
        self.assertFalse(page.report_button.isEnabled())
        self.assertTrue(page.clear_button.isEnabled())
        page.clear_button.click()
        self.assertEqual(page.search.text(), "")
        self.assertTrue(page.search.hasFocus())
