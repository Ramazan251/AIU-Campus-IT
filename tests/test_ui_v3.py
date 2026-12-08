"""Actual Qt smoke tests. A missing Qt binding is reported as SKIPPED, not passed."""
import importlib.util,os,tempfile,unittest
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
HAS_QT=importlib.util.find_spec("PySide6") is not None and importlib.util.find_spec("barcode") is not None
ROOT=Path(__file__).resolve().parents[1]

@unittest.skipUnless(HAS_QT,"PySide6/python-barcode unavailable: real Qt GUI checks were not executed")
class RealQtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        from inventory_app.style import install_vector_style
        cls.app=QApplication.instance() or QApplication([]);install_vector_style(cls.app)
    def setUp(self):
        from inventory_app.db import Database
        from inventory_app.premium_window import PremiumMainWindow
        from test_campus_service import asset
        self.tmp=tempfile.TemporaryDirectory();self.db=Database(Path(self.tmp.name)/"test.db");self.db.initialize(seed=False)
        self.aid=self.db.add_asset(asset());self.db.set_setting("motion_enabled",False)
        self.win=PremiumMainWindow(self.db,ROOT);self.win.show();self.app.processEvents()
    def tearDown(self):
        self.win.close();self.win.deleteLater();self.app.processEvents();self.db.close();self.tmp.cleanup()
    def test_all_13_pages_open(self):
        self.assertEqual(self.win.stack.count(),13)
        for i in range(13):
            self.win.navigate(i);self.app.processEvents();self.assertEqual(self.win.stack.currentIndex(),i)
    def test_passport_opens_from_selected_asset(self):
        self.win.open_passport(self.aid);self.app.processEvents();self.assertEqual(self.win.stack.currentIndex(),10)
        self.assertEqual(self.win.current_passport_id,self.aid)

    def test_overview_charts_follow_inventory_and_unfiltered_ticket_totals(self):
        from collections import Counter
        from test_campus_service import asset

        second_id = self.win.save_asset_data(asset(2, category="Ноутбук", status="Жөндеуде"))
        self.assertEqual(Counter(self.win.donut.values), Counter({"ДК": 1, "Ноутбук": 1}))
        self.assertEqual(Counter(self.win.status_donut.values), Counter({"Қолданыста": 1, "Жөндеуде": 1}))

        self.win.save_asset_data(asset(2, category="ДК", status="Қоймада"), second_id)
        self.assertEqual(Counter(self.win.donut.values), Counter({"ДК": 2}))
        self.assertEqual(Counter(self.win.status_donut.values), Counter({"Қолданыста": 1, "Қоймада": 1}))

        ticket_id = self.win.campus.create_ticket({
            "asset_id": self.aid, "title": "Монитор", "description": "Кескін жоқ", "reporter": "QA",
        })
        self.win.ticket_search.setText("unmatched-search")
        self.win.refresh_campus()
        self.assertEqual(Counter(self.win.ticket_donut.values), Counter({"Жаңа": 1}))
        self.win.campus.update_ticket(ticket_id, status="Аяқталды", resolution="Кабель ауыстырылды", assignee="Маман")
        self.win.refresh_campus()
        self.assertEqual(Counter(self.win.ticket_donut.values), Counter({"Аяқталды": 1}))

    def test_overview_charts_show_zero_when_inventory_and_tickets_are_empty(self):
        self.db.delete_asset(self.aid)
        self.win.refresh_data()
        for chart in (self.win.donut, self.win.status_donut, self.win.ticket_donut):
            self.assertTrue(chart.isVisible())
            self.assertEqual(sum(chart.values.values()), 0)
            self.assertFalse(chart.grab().isNull())

    @unittest.skipUnless(importlib.util.find_spec("qrcode"), "QR rendering requires qrcode")
    def test_header_qr_opens_from_board_and_follows_selected_equipment(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from inventory_app.mobile_qr_dialog import MobileQrDialog
        from test_campus_service import asset

        def equipment_link(asset_id):
            return f"http://127.0.0.1:8765/a/{asset_id}/test-token"

        displayed_links = []
        self.win.mobile_qr = SimpleNamespace(link_for=equipment_link)
        button = self.win.global_qr_button
        self.assertEqual(button.text(), "QR-кодты ашу")
        self.win.navigate(8)
        self.assertTrue(button.isVisible())
        with patch.object(MobileQrDialog, "exec", lambda dialog: displayed_links.append(dialog.address.text())):
            button.click()
            self.assertEqual(displayed_links, [equipment_link(self.aid)])

            second_id = self.win.save_asset_data(asset(2))
            self.win.navigate(1)
            self.win.search.setText("T-2")
            self.win.assets_table.selectRow(0)
            self.assertEqual(self.win.selected_asset_id(), second_id)
            button.click()
            self.assertEqual(displayed_links[-1], equipment_link(second_id))

            self.win.open_passport(self.aid)
            button.click()
            self.assertEqual(displayed_links, [
                equipment_link(self.aid), equipment_link(second_id), equipment_link(self.aid),
            ])
    def test_ticket_board_refresh(self):
        tid=self.win.campus.create_ticket(dict(asset_id=self.aid,title="Тест",description="Тест",reporter="QA"))
        self.win.refresh_campus();self.win.navigate(8);self.app.processEvents()
        self.assertIn("1",self.win.ticket_summary.text())
    def test_room_map_and_readiness_open(self):
        r=self.win.campus.rooms()[0];self.win.campus.save_room({**r,"required_seats":2},r["id"])
        self.win.refresh_campus();self.win.go_room(r["id"]);self.app.processEvents()
        self.assertIn("50%",self.win.room_details.text());self.assertTrue(self.win.room_map.rects)
    def test_health_has_real_snapshot(self):
        self.win.navigate(11);self.app.processEvents();self.assertGreater(self.win.health_table.rowCount(),0)
    def test_theme_and_motion_roundtrip(self):
        from inventory_app.themes import default_theme
        self.win.apply_theme(default_theme("Шалфей жасыл"));self.win.set_motion(False)
        self.assertEqual(self.db.get_setting("theme")["name"],"Шалфей жасыл")
        self.assertFalse(self.db.get_setting("motion_enabled"))
    def test_passport_pdf_export(self):
        f=Path(self.tmp.name)/"passport.pdf";self.win.write_passport_pdf(f,self.aid)
        self.assertTrue(f.read_bytes().startswith(b"%PDF"));self.assertGreater(f.stat().st_size,1000)
    def test_barcode_opens_passport(self):
        a=self.db.get_asset(self.aid);self.win.barcode_lookup.setText(a["barcode"]);self.win.find_barcode()
        self.assertEqual(self.win.stack.currentIndex(),10)
    def test_register_actions_follow_the_visible_selection(self):
        asset = self.db.get_asset(self.aid)
        self.win.global_search.setText(asset["name"])
        self.win.search_icon.trigger()
        self.assertEqual(self.win.stack.currentIndex(), 1)
        self.assertTrue(self.win.asset_edit_button.isEnabled())
        self.win.asset_detail_button.click()
        self.assertEqual(self.win.current_passport_id, self.aid)
        self.assertEqual(self.win.stack.currentIndex(), 10)

        self.win.navigate(1)
        self.win.search.setText("missing-inventory-number-9999")
        self.assertFalse(self.win.asset_detail_button.isEnabled())
        self.assertFalse(self.win.asset_edit_button.isEnabled())
        self.assertFalse(any(a.isEnabled() for a in self.win.asset_selection_actions))
        self.assertFalse(self.win.list_labels_action.isEnabled())
        self.win.search.clear()
        self.assertTrue(all(a.isEnabled() for a in self.win.asset_selection_actions))
    def test_screenshots_are_real_widgets(self):
        for i in [0,8,9,10,11,12]:
            self.win.navigate(i);self.app.processEvents()
            pixmap=self.win.grab();self.assertFalse(pixmap.isNull());self.assertGreater(pixmap.width(),600)
    def test_forms_build(self):
        from inventory_app.premium_dialogs import TicketDialog,RoomDialog,ProfileDialog,ObservationDialog
        ds=[TicketDialog(self.db.list_assets(),parent=self.win),RoomDialog(parent=self.win),
            ProfileDialog(self.win.campus.profile(self.aid),self.win),ObservationDialog(self.db.get_asset(self.aid),self.win)]
        for d in ds:d.show();self.app.processEvents();self.assertTrue(d.isVisible());d.close();d.deleteLater()
