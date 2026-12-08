"""Assignment, replies and queue filters in the administrator workspace."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from inventory_app.accounts import AccountService, AuthenticatedDatabase
from inventory_app.campus_service import CampusService, TicketConflict
from inventory_app.client_portal import ClientPortal
from inventory_app.db import Database


class TicketDeskTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.db = Database(self.root / "desk.db")
        self.addCleanup(self.db.close)
        self.db.initialize(seed=False)
        self.db.set_setting("motion_enabled", False)
        self.accounts = AccountService(self.db)
        password = "Temporary passphrase for campus tests"
        self.accounts.register("Desk Admin", "desk@example.test", password, password)
        self.token = self.accounts.login("desk@example.test", password)
        client = self.accounts.register("Client One", "client@example.test", password, password)
        self.accounts.activate(self.token, client["id"], True)
        self.client_token = self.accounts.login(client["email"], password)
        self.portal = ClientPortal(self.db, self.root, self.accounts, self.client_token)
        self.campus = CampusService(AuthenticatedDatabase(self.db, self.accounts, self.token), self.root)
        self.ticket = self.portal.submit_ticket(title="Projector", location="305", description="No signal")

    def test_assignment_and_concurrent_editor(self):
        snapshot = self.campus.ticket(self.ticket)
        self.campus.claim_ticket(self.ticket, "Desk Admin")
        with self.assertRaises(TicketConflict):
            self.campus.claim_ticket(self.ticket, "Another admin")
        with self.assertRaises(TicketConflict):
            self.campus.update_ticket(self.ticket, expected=snapshot, status="Қаралуда")
        row = self.portal.my_tickets()[0]
        self.assertEqual((row["assignee"], row["status"]), ("Desk Admin", "Орындалуда"))

    def test_closing_with_reply_is_atomic(self):
        changes = dict(status="Аяқталды", resolution="New cable", actor="Desk Admin", assignee="Cable Technician")
        with self.assertRaises(ValueError):
            self.campus.update_ticket(self.ticket, **changes, client_reply="x" * 2001)
        self.assertEqual(self.portal.my_tickets()[0]["status"], "Жаңа")
        self.campus.update_ticket(self.ticket, **changes, client_reply="Please try the projector now.")
        events = self.portal.ticket_events(self.ticket)
        self.assertEqual((events[0]["actor"], events[0]["message"]), ("Desk Admin", "Please try the projector now."))
        with self.assertRaises(ValueError):
            self.campus.reply_to_client(self.ticket, "Desk Admin", "This ticket is closed.")
        self.assertEqual(self.portal.ticket_events(self.ticket), events)

    def test_authenticated_window_filters_claims_and_replies(self):
        try:
            from PySide6.QtWidgets import QApplication, QDialog, QPlainTextEdit, QPushButton, QTabWidget
            from inventory_app.premium_dialogs import TicketDialog
            from inventory_app.secure_window import SecureMainWindow
        except ImportError as exc:
            self.skipTest(str(exc))
        from inventory_app.i18n import tr
        app = QApplication.instance() or QApplication([])
        app.setQuitOnLastWindowClosed(False)
        win = SecureMainWindow(self.db, Path(__file__).resolve().parents[1], self.accounts, self.token, None)
        self.addCleanup(win.deleteLater)
        self.addCleanup(win.close)
        win.navigate(8)
        win.ticket_queue.setCurrentIndex(win.ticket_queue.findData("Басымдығы жоғары ашық өтінімдер"))
        self.assertTrue(win.ticket_summary.text().startswith("0"))
        win.ticket_queue.setCurrentIndex(win.ticket_queue.findData("Орындаушысы жоқ ашық өтінімдер"))
        self.assertTrue(win.ticket_summary.text().startswith("1"))
        card = win.ticket_columns["Жаңа"][1].itemAt(0).widget()
        next(b for b in card.findChildren(QPushButton) if b.text() == tr("Өзіме тағайындау")).click()
        self.assertTrue(win.ticket_summary.text().startswith("0"))
        win.ticket_queue.setCurrentIndex(win.ticket_queue.findData("Клиенттерден түскен өтінімдер"))
        self.assertTrue(win.ticket_summary.text().startswith("1"))

        def send_reply(dialog):
            self.assertTrue(dialog.actor.isReadOnly())
            dialog.show()
            dialog.findChild(QTabWidget).setCurrentIndex(1)
            app.processEvents()
            draft = dialog.findChild(QPlainTextEdit, "clientReply")
            self.assertTrue(draft.isVisible())
            draft.setPlainText("Which cable did you use?")
            next(b for b in dialog.findChildren(QPushButton) if b.text() == tr("Жауапты жіберу")).click()
            self.assertEqual(draft.toPlainText(), "")
            dialog.hide()
            return QDialog.DialogCode.Rejected

        with patch.object(TicketDialog, "exec", send_reply):
            win.edit_ticket(self.ticket)
        event = self.portal.ticket_events(self.ticket)[0]
        self.assertEqual((event["message"], event["actor"]), ("Which cable did you use?", "Desk Admin"))
        self.assertEqual(self.campus.ticket(self.ticket)["status"], "Орындалуда")
        win.close()
        with patch.object(win.campus, "tickets") as load:
            win._translate_result_details()
            load.assert_not_called()

    def test_save_and_open_act_and_client_reprint(self):
        try:
            from PySide6.QtWidgets import QApplication, QDialogButtonBox, QPushButton
            from inventory_app.client_window import ClientWindow
            from inventory_app.premium_dialogs import TicketDialog
            from inventory_app.secure_window import SecureMainWindow
        except ImportError as exc:
            self.skipTest(str(exc))
        app = QApplication.instance() or QApplication([])
        app.setQuitOnLastWindowClosed(False)
        directory = Path(__file__).resolve().parents[1]
        admin = SecureMainWindow(self.db, directory, self.accounts, self.token, None)
        client = ClientWindow(self.db, directory, self.accounts, self.client_token, None)
        for window in (admin, client):
            self.addCleanup(window.deleteLater)
            self.addCleanup(window.close)
            window.show()
        admin.navigate(8)
        client.open_ticket(self.ticket)
        self.assertFalse(client.repair_act_button.isVisible())
        initial_card = admin.ticket_columns["Жаңа"][1].itemAt(0).widget()
        self.assertIsNone(initial_card.findChild(QPushButton, "repairActButton"))

        printed = []
        def collect(parent, ticket_id, load_record):
            record = load_record(ticket_id)
            printed.append((parent, record["id"], record["resolution"]))

        def complete(dialog):
            self.assertFalse(dialog.act_requested)
            dialog.show()
            dialog.status.setCurrentIndex(dialog.status.findData("Аяқталды"))
            dialog.assignee.setText("   ")
            save = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save)
            self.assertFalse(save.isEnabled())
            self.assertTrue(dialog.assignee_hint.isVisible())
            self.assertFalse(dialog.act_button.isEnabled())
            dialog.act_button.click()
            self.assertFalse(dialog.act_requested)
            dialog.assignee.setText("Campus Technician")
            self.assertTrue(save.isEnabled())
            self.assertFalse(dialog.assignee_hint.isVisible())
            self.assertTrue(dialog.act_button.isEnabled())
            dialog.resolution.setPlainText("Replaced the video cable.")
            self.assertTrue(dialog.act_button.isVisible())
            dialog.act_button.click()
            return dialog.result()

        with patch("inventory_app.repair_act.show_repair_act", side_effect=collect):
            with patch.object(TicketDialog, "exec", complete):
                admin.edit_ticket(self.ticket)
            card = admin.ticket_columns["Аяқталды"][1].itemAt(0).widget()
            card.findChild(QPushButton, "repairActButton").click()
            client.refresh_tickets()
            self.assertTrue(client.repair_act_button.isVisible())
            client.repair_act_button.click()
            self.assertEqual(printed, [(window, self.ticket, "Replaced the video cable.")
                                       for window in (admin, admin, client)])
            self.campus.update_ticket(self.ticket, status="Қаралуда", resolution="The issue returned.")
            client.repair_act_button.click()
            self.assertEqual(len(printed), 3)
            self.assertFalse(client.repair_act_button.isVisible())
