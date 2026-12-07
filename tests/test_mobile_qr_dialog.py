"""Verify that the desktop QR shown on screen and printed PNG encode the mobile URL."""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

if not all(importlib.util.find_spec(name) for name in ("PySide6", "qrcode")):
    raise unittest.SkipTest("Qt and qrcode are required for desktop QR checks")

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from inventory_app.mobile_qr_dialog import MobileQrDialog


class MobileQrDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.url = "http://192.168.10.21:8765/a/17/example-Test_Token_1234567890abc"
        asset = {"name": "Оқу ноутбугі", "inventory_no": "INV-017", "location": "305"}
        self.dialog = MobileQrDialog(asset, self.url)
        self.addCleanup(self.dialog.deleteLater)
        self.addCleanup(self.dialog.close)

    def save_image(self, dialog=None):
        target = Path(self.temp.name) / "qr-print"
        with patch("inventory_app.mobile_qr_dialog.QFileDialog.getSaveFileName",
                   return_value=(str(target), "PNG (*.png)")):
            (dialog or self.dialog).save_button.click()
        return QImage(str(target.with_suffix(".png")))

    def make_chooser(self, link_for):
        assets = [
            {"id": 8, "name": "Монитор", "inventory_no": "INV-008", "location": "101"},
            {"id": 17, "name": "Ноутбук", "inventory_no": "INV-017", "location": "305"},
        ]
        dialog = MobileQrDialog(assets[1], self.url, assets=assets, link_for=link_for)
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.close)
        return dialog

    def test_switch_equipment_updates_display_copy_and_print(self):
        next_url = "http://192.168.10.21:8765/a/8/other-signed-link"
        lookup = Mock(return_value=next_url)
        dialog = self.make_chooser(lookup)
        self.assertEqual(dialog.asset_selector.currentData(), 17)
        dialog.asset_selector.setCurrentIndex(dialog.asset_selector.findData(8))
        lookup.assert_called_once_with(8)
        self.assertIn("INV-008", dialog.windowTitle())
        self.assertIn("Монитор", dialog.asset_selector.currentText())
        self.assertEqual(dialog.asset_details.text(), "101")
        self.assertEqual(dialog.address.text(), next_url)
        dialog.copy_button.click()
        self.assertEqual(QApplication.clipboard().text(), next_url)

        expected = MobileQrDialog({"inventory_no": "INV-008", "name": "Монитор"}, next_url)
        self.addCleanup(expected.deleteLater)
        self.assertEqual(dialog.preview.pixmap().toImage(), expected.preview.pixmap().toImage())
        saved = self.save_image(dialog)
        self.assertEqual(saved.convertToFormat(QImage.Format.Format_RGB32), expected.code_image())

    def test_chooser_clears_previous_code_on_failure_and_retries_selected_equipment(self):
        next_url = "http://192.168.10.21:8765/a/8/reconnected"
        lookup = Mock(side_effect=[ValueError("Wi-Fi желісін тексеріңіз."), next_url])
        dialog = self.make_chooser(lookup)
        dialog.asset_selector.setCurrentIndex(dialog.asset_selector.findData(8))
        self.assertTrue(dialog.preview.pixmap().isNull())
        self.assertEqual(dialog.address.text(), "")
        self.assertFalse(dialog.copy_button.isEnabled())
        self.assertFalse(dialog.save_button.isEnabled())
        self.assertFalse(dialog.retry_button.isHidden())
        dialog.retry_button.click()
        self.assertEqual(dialog.asset_selector.currentData(), 8)
        self.assertEqual(dialog.address.text(), next_url)
        self.assertTrue(dialog.save_button.isEnabled())
        self.assertTrue(dialog.retry_button.isHidden())

    def test_copy_preserves_the_complete_link(self):
        self.assertTrue(self.dialog.address.isReadOnly())
        self.assertEqual(self.dialog.address.text(), self.url)
        self.dialog.copy_button.click()
        self.assertEqual(QApplication.clipboard().text(), self.url)
        self.assertIn("көшірілді", self.dialog.status.text())

    def test_png_has_a_printable_square_grid_and_white_quiet_zone(self):
        image = self.save_image()
        self.assertFalse(image.isNull())
        self.assertEqual(image.width(), len(self.dialog.matrix) * 12)
        self.assertEqual(image.height(), image.width())
        self.assertEqual(image.dotsPerMeterX(), 11811)
        self.assertEqual(image.dotsPerMeterY(), 11811)
        for x, y in ((47, 48), (48, 47), (image.width() - 48, 48), (48, image.height() - 48)):
            self.assertEqual(image.pixelColor(x, y).name(), "#ffffff")
        self.assertEqual(image.pixelColor(48, 48).name(), "#000000")

    @unittest.skipUnless(importlib.util.find_spec("zxingcpp"), "Optional independent decoder zxing-cpp")
    def test_independent_decoder_reads_exact_url_from_preview_and_saved_png(self):
        import zxingcpp

        for image in (self.dialog.preview.pixmap().toImage(), self.save_image()):
            codes = zxingcpp.read_barcodes(image, formats=zxingcpp.BarcodeFormat.QRCode)
            self.assertEqual([code.text for code in codes], [self.url])


if __name__ == "__main__":
    unittest.main()
