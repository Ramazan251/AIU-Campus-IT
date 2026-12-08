"""Real client-window flows for catalog selection, discussion and private dashboard filters."""
import os
from pathlib import Path
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication = None


@unittest.skipUnless(QApplication, "PySide6 is required")
class ClientWorkspaceTests(unittest.TestCase):
    def setUp(self):
        from inventory_app.accounts import AccountService
        from inventory_app.client_window import ClientWindow
        from inventory_app.db import Database
        from inventory_app.i18n import install_language
        from tests.test_client_portal import PASSWORD, add_monitor, register_client

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.app = QApplication.instance() or QApplication([])
        settings = QSettings(str(root / "language.ini"), QSettings.Format.IniFormat)
        self.language = install_language(self.app)
        old_settings, old_language = self.language.settings, self.language.code
        self.language.settings = settings
        self.language.set_language("kk")
        self.addCleanup(setattr, self.language, "settings", old_settings)
        self.addCleanup(self.language.set_language, old_language)
        self.db = Database(root / "test.db")
        self.addCleanup(self.db.close)
        self.db.initialize(seed=False)
        add_monitor(self.db, "LAB-17", "203")
        add_monitor(self.db, "LAB-18", "203A")
        accounts = AccountService(self.db)
        accounts.register("Campus Admin", "admin@example.org", PASSWORD, PASSWORD)
        admin = accounts.login("admin@example.org", PASSWORD)
        self.window = ClientWindow(self.db, root, accounts, register_client(accounts, admin, "client@example.org"), None)
        self.addCleanup(self.window.close)
        self.window.show()
        self.app.processEvents()

    def test_catalog_to_ticket_and_follow_up(self):
        from inventory_app.campus_service import CampusService

        w = self.window
        self.assertIs(w.tabs.currentWidget(), w.overview)
        self.assertTrue(w.overview.room_table.isVisible())
        self.assertEqual(w.overview.room_table.rowCount(), 2)
        w.overview.room.setCurrentIndex(w.overview.room.findData("203"))
        w.overview.catalog_button.click()
        self.assertIs(w.tabs.currentWidget(), w.catalog_page)
        self.assertEqual(w.catalog_page.grid.rowCount(), 1)
        w.catalog_page.search.setText("LAB-17")
        self.assertEqual(w.catalog_page.grid.rowCount(), 1)
        w.catalog_page.report_button.click()
        self.assertIs(w.tabs.currentWidget(), w.new_ticket_page)
        self.assertEqual(w.ticket_location.text(), "203")
        self.assertTrue(w.ticket_location.isReadOnly())
        self.assertFalse(w.submit_button.isEnabled())
        w.ticket_title.setText("Blank display")
        w.ticket_description.setPlainText("The display stays dark.")
        w.ticket_priority.setCurrentIndex(w.ticket_priority.findData("Жоғары"))
        w.submit_button.click()
        self.assertIs(w.tabs.currentWidget(), w.tickets_page)
        row = w.portal.my_tickets()[0]
        self.assertIsNotNone(row["asset_id"])
        self.assertEqual(row["priority"], "Жоғары")
        self.assertEqual(w.overview.counts["Жаңа"].text(), "1")
        w.details.setCurrentIndex(1)
        self.assertFalse(w.comment_button.isEnabled())
        w.comment_text.setText("Room is open after lunch.")
        self.assertTrue(w.comment_button.isEnabled())
        w.comment_button.click()
        self.assertFalse(w.comment_button.isEnabled())
        self.assertIn("Room is open after lunch.", w.activity.toPlainText())
        campus = CampusService(self.db, Path(self.db.path).parent)
        campus.reply_to_client(row["id"], "Campus Admin", "A spare cable is on the way.")
        w.refresh_button.click()
        self.assertIn("A spare cable is on the way.", w.activity.toPlainText())
        campus.update_ticket(row["id"], status="Аяқталды", actor="Campus Admin", resolution="Cable replaced.", assignee="IT Technician")
        w.refresh_button.click()
        self.assertEqual(w.resolution_detail.toPlainText(), "Cable replaced.")
        self.assertIn("Campus Admin", w.activity.toPlainText())
        self.assertFalse(w.comment_button.isEnabled())
        self.assertEqual(w.overview.counts["Аяқталды"].text(), "1")
        w.ticket_status.setCurrentIndex(w.ticket_status.findData("Жаңа"))
        self.assertEqual(w.tickets_table.rowCount(), 0)
        w.tabs.setCurrentWidget(w.overview)
        w.overview.open_button.click()
        self.assertEqual(w.tickets_table.currentItem().data(Qt.ItemDataRole.UserRole), row["id"])
        self.assertTrue(w.details.isVisible())

    def test_personal_design_control_keeps_draft_and_current_page(self):
        from unittest.mock import patch
        from inventory_app.client_appearance import ClientAppearanceDialog

        w = self.window
        w.navigation.buttons[3].click()
        self.assertIs(w.tabs.currentWidget(), w.new_ticket_page)
        w.ticket_title.setText("Check this monitor")
        initial = w.theme
        app_style = self.app.styleSheet()

        def preview_and_cancel(dialog):
            dialog.options["Түнгі графит"].click()
            self.assertEqual(w.theme["name"], "Түнгі графит")
            dialog.reject()
            return dialog.result()

        def save(dialog):
            dialog.options["Түнгі графит"].click()
            dialog.buttons.action_button.click()
            return dialog.result()

        with patch.object(ClientAppearanceDialog, "exec", preview_and_cancel):
            w.appearance_button.click()
        self.assertEqual(w.theme, initial)
        with patch.object(ClientAppearanceDialog, "exec", save):
            w.appearance_button.click()
        self.assertEqual(w.portal.appearance_theme()["name"], "Түнгі графит")
        self.assertEqual(self.app.styleSheet(), app_style)
        self.assertEqual(w.ticket_title.text(), "Check this monitor")
        self.assertIs(w.tabs.currentWidget(), w.new_ticket_page)
        self.assertTrue(w.navigation.buttons[3].isChecked())

    def test_compact_navigation_status_filter_and_profile_save(self):
        w = self.window
        w.resize(860, 650)
        self.app.processEvents()
        self.assertTrue(w.navigation.compact)
        self.assertTrue(w.appearance_button.isVisible())
        self.language.set_language("en")
        w.overview.status_buttons["Қаралуда"].click()
        self.assertTrue(w.navigation.buttons[1].isChecked())
        self.assertEqual(w.page_title.text(), "My tickets")
        self.assertEqual(w.ticket_status.currentData(), "Қаралуда")
        w.navigation.buttons[4].click()
        self.assertFalse(w.profile_save.isEnabled())
        w.profile_department.setText("IT West")
        self.assertTrue(w.profile_save.isEnabled())
        w.profile_save.click()
        self.assertEqual(w.portal.current_user()["department"], "IT West")
        self.assertFalse(w.profile_save.isEnabled())

    def test_language_switch_filters_catalog_and_leaves_user_text_intact(self):
        w = self.window
        self.language.set_language("en")
        self.assertEqual(w.tabs.tabText(w.tabs.indexOf(w.overview)), "Overview")
        w.overview.catalog_button.click()
        w.catalog_page.search.setText("unknown")
        self.assertFalse(w.catalog_page.report_button.isEnabled())
        w.catalog_page.search.clear()
        w.catalog_page.search.setText("LAB-17")
        w.catalog_page.report_button.click()
        w.ticket_title.setText("Жаңа")
        self.language.set_language("ru")
        self.assertEqual(w.tabs.tabText(w.tabs.indexOf(w.catalog_page)), "Каталог оборудования")
        self.assertEqual(w.ticket_priority.currentData(), "Орташа")
        self.assertEqual(w.ticket_title.text(), "Жаңа")
        w.unlink_button.click()
        self.assertFalse(w.ticket_location.isReadOnly())
        self.assertEqual(w.selected_equipment.text(), "Заявка по аудитории")
