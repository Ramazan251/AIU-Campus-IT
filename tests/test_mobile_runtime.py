import http.client
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from urllib.parse import urlsplit
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from inventory_app.campus_service import CampusService
from inventory_app.database_config import load_database_config, open_database
from inventory_app.mobile_runtime import MobileQrRuntime


class MobileRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = load_database_config(self.root, sqlite_path=self.root / "inventory.db")
        self.db = open_database(self.config)
        self.addCleanup(self.db.close)
        self.db.initialize(seed=True)
        CampusService(self.db, self.root).initialize()
        self.asset = self.db.list_assets()[0]

    def runtime(self, port=0, key_file="key"):
        runtime = MobileQrRuntime(self.config, self.root, key_path=self.root / key_file,
                                  address=lambda: "127.0.0.1", port=port)
        self.addCleanup(runtime.stop)
        return runtime

    def test_label_survives_restart_and_can_be_shared_between_windows(self):
        owner = self.runtime()
        self.assertFalse(owner.resume_if_enabled())
        link = owner.link_for(self.asset["id"])
        second = self.runtime(owner.port)
        self.assertEqual(second.link_for(self.asset["id"]), link)
        stranger = self.runtime(owner.port, "other-key")
        with self.assertRaises(ValueError):
            stranger.link_for(self.asset["id"])
        owner.stop()
        self.assertEqual(second.link_for(self.asset["id"]), link)
        url = urlsplit(link)
        connection = http.client.HTTPConnection(url.hostname, url.port, timeout=5)
        self.addCleanup(connection.close)
        connection.request("GET", url.path)
        response = connection.getresponse()
        self.assertEqual(response.status, 200)
        self.assertIn(self.asset["name"], response.read().decode("utf-8"))

    def test_phone_ticket_updates_the_open_desktop(self):
        from PySide6.QtCore import QBuffer, QIODevice, Qt
        from PySide6.QtGui import QImage
        from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton
        from inventory_app.accounts import AccountService
        from inventory_app.account_controller import AccountController
        from inventory_app.mail_service import MailService
        from inventory_app.mobile_reports import MobileReportStore
        from inventory_app.mobile_qr_dialog import MobileQrDialog
        from inventory_app.premium_dialogs import TicketDialog
        from inventory_app.secure_window import SecureMainWindow

        app = QApplication.instance() or QApplication([])
        app.setQuitOnLastWindowClosed(False)
        mail = MailService(self.root)
        accounts = AccountService(self.db, mail)
        password = "Test QR account passphrase!"
        accounts.register("QR test", "test@example.kz", password, password)
        token = accounts.login("test@example.kz", password)
        runtime = self.runtime()
        runtime.link_for(self.asset["id"])
        controller = AccountController(app, self.db, self.root, accounts, mail, mobile_qr=runtime)
        self.addCleanup(controller.mobile_timer.stop)
        project = Path(__file__).resolve().parents[1]
        for directory in ("models", "assets"):
            shutil.copytree(project / directory, self.root / directory)
        window = SecureMainWindow(self.db, self.root, accounts, token, mail)
        self.addCleanup(window.close)
        controller.window = window
        window.mobile_qr = runtime
        window.navigate(1)
        window.search.setText(self.asset["inventory_no"])
        scanned = []
        with patch.object(MobileQrDialog, "exec", lambda dialog: scanned.append(dialog.url)):
            window.asset_qr_button.click()
            window.open_passport(self.asset["id"])
            window.passport_qr_button.click()
        self.assertEqual(scanned, [runtime.link_for(self.asset["id"])] * 2)
        window.navigate(8)
        self.assertIn("0", window.ticket_summary.text())
        store = MobileReportStore(self.db, self.root)
        image = QImage(20, 20, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.red)
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        self.assertTrue(image.save(buffer, "JPEG"))
        ticket_id = store.submit_report(self.asset["id"], "test-request", "Экран қосылмайды", bytes(buffer.data()))
        controller._refresh_mobile_tickets()
        self.assertIn("1", window.ticket_summary.text())
        self.assertIn(f"IT-{ticket_id:04d}", window.statusBar().currentMessage())
        with patch.object(window, "refresh_campus") as refresh:
            controller._refresh_mobile_tickets()
            refresh.assert_not_called()
        viewed = []
        def inspect_dialog(dialog):
            if isinstance(dialog, TicketDialog):
                next(b for b in dialog.findChildren(QPushButton) if b.text() == "Тіркелген фотоны ашу").click()
            else:
                viewed.append(dialog.findChild(QLabel).pixmap().size())
            return QDialog.DialogCode.Rejected
        with patch.object(QDialog, "exec", inspect_dialog):
            window.edit_ticket(ticket_id)
        self.assertEqual(viewed, [image.size()])
