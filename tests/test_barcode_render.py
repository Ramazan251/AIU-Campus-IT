"""Barcode output and label behavior, including optional independent decoding.

Normal runtime dependencies are enough for generation/UI checks. Install
`zxing-cpp` for PNG/SVG round trips and `PyMuPDF` for rasterized-PDF round trips:
    python -m pip install zxing-cpp PyMuPDF
    python -m unittest discover -s tests -p test_barcode_render.py -v

Neither optional verifier is imported by the application or listed as a runtime
dependency. These tests use no physical printer or barcode scanner hardware.
"""

from __future__ import annotations

import importlib.util
import math
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import xml.etree.ElementTree as ET

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

if importlib.util.find_spec("PySide6") is None or importlib.util.find_spec("barcode") is None:
    raise unittest.SkipTest("Barcode rendering requires PySide6 and python-barcode; not executed")

from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

from inventory_app.barcode_labels import BarcodeLabelsDialog
from inventory_app.barcodes import (
    BAR_HEIGHT_MM,
    DPI,
    MODULE_PIXELS,
    QUIET_MODULES,
    barcode_image,
    barcode_svg,
    export_labels_pdf,
    normalize_code,
)

HAS_DECODER = importlib.util.find_spec("zxingcpp") is not None
HAS_PDF_RENDERER = importlib.util.find_spec("fitz") is not None
SVG_NS = "http://www.w3.org/2000/svg"
CODES = (
    "AIU-000001",
    "AIU-000002",
    "0" * 31 + "1",
    "LAB_A.01/PC-07",
    "ABCDEFGHIJKLMNOPQRSTUVWXYZABCDEF",  # Exactly 32 uncompressible characters.
)


def asset(index=1, **changes):
    result = {
        "id": index,
        "barcode": f"AIU-{index:06d}",
        "name": "Оқу ноутбугі",
        "inventory_no": f"INV-{index:03d}",
        "location": "AIU · 301-кабинет",
    }
    result.update(changes)
    return result


def decode_image(image):
    import zxingcpp

    return [
        result.text
        for result in zxingcpp.read_barcodes(
            image, formats=zxingcpp.BarcodeFormat.Code128
        )
    ]


def render_svg(data):
    root = ET.fromstring(data)
    width = math.ceil(float(root.get("width").removesuffix("mm")) * DPI / 25.4)
    height = math.ceil(float(root.get("height").removesuffix("mm")) * DPI / 25.4)
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    renderer = QSvgRenderer(data)
    if not renderer.isValid():
        raise AssertionError("SVG renderer rejected the barcode")
    painter = QPainter(image)
    try:
        renderer.render(painter, QRectF(0, 0, width, height))
    finally:
        painter.end()
    return image


def render_pdf_page(page, dpi):
    pixmap = page.get_pixmap(dpi=dpi, alpha=False)
    return QImage(
        pixmap.samples,
        pixmap.width,
        pixmap.height,
        pixmap.stride,
        QImage.Format.Format_RGB888,
    ).copy()


class BarcodeRenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["barcode-tests"])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="aiu-barcode-test-")
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_ascii_policy_preserves_zeroes_and_rejects_confusables(self):
        self.assertEqual(normalize_code(" aiu-000001 "), "AIU-000001")
        self.assertEqual(normalize_code("000001"), "000001")
        for value in (
            None,
            123,
            "",
            "AB",
            "A" * 33,
            "AIU 001",
            "АIU-001",
            "ＡＩＵ-001",
            "ßAA",
            "ABC\nDEF",
            "AIU:001",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                barcode_svg(value)

    def test_png_has_300_dpi_and_full_white_quiet_zones(self):
        image = barcode_image(CODES[0])
        self.assertAlmostEqual(image.dotsPerMeterX() * 0.0254, 300, delta=0.02)
        quiet = QUIET_MODULES * MODULE_PIXELS
        middle = quiet + round(BAR_HEIGHT_MM * DPI / 25.4 / 2)
        for x in range(quiet):
            self.assertEqual(image.pixelColor(x, middle), QColor("white"))
            self.assertEqual(
                image.pixelColor(image.width() - 1 - x, middle), QColor("white")
            )
        self.assertEqual(image.pixelColor(quiet, middle), QColor("black"))
        self.assertEqual(
            {image.pixelColor(x, middle).name() for x in range(image.width())},
            {"#000000", "#ffffff"},
        )

    def test_svg_is_real_vector_with_full_readable_code(self):
        for code in CODES:
            root = ET.fromstring(barcode_svg(code))
            self.assertEqual(root.tag, f"{{{SVG_NS}}}svg")
            self.assertFalse(root.findall(f".//{{{SVG_NS}}}image"))
            self.assertIn(
                code, [node.text for node in root.findall(f".//{{{SVG_NS}}}text")]
            )
            self.assertGreater(len(root.findall(f".//{{{SVG_NS}}}rect")), 10)

    def test_pdf_is_paginated_and_preserves_original_on_invalid_job(self):
        path = self.root / "labels.pdf"
        metadata = export_labels_pdf(path, [asset(i) for i in range(1, 12)])
        self.assertEqual(metadata["count"], 11)
        self.assertEqual(metadata["pages"], 2)
        self.assertEqual(metadata["columns"], 2)
        self.assertEqual(metadata["label_size_mm"], [92.0, 50.0])
        self.assertEqual(metadata["quiet_zone_mm"], 2.54)
        self.assertEqual(metadata["print_scale_percent"], 100)
        before = path.read_bytes()
        self.assertTrue(before.startswith(b"%PDF-"))
        for invalid in (
            [],
            [asset(), asset()],
            [asset(barcode="")],
            [asset(location="")],
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                export_labels_pdf(path, invalid)
            self.assertEqual(path.read_bytes(), before)

    def test_long_code_uses_wide_labels_and_long_fields_are_explicitly_elided(self):
        path = self.root / "long.pdf"
        item = asset(
            barcode=CODES[-1],
            name="Қазақ тіліндегі ұзын жабдық атауы " * 14,
            location="AIU кампусы, оқу зертханалары мен әкімшілік бөлімдер " * 12,
        )
        metadata = export_labels_pdf(path, [item])
        self.assertEqual(metadata["columns"], 1)
        self.assertEqual(metadata["label_size_mm"], [188.0, 50.0])
        self.assertEqual(metadata["module_width_mm"], 0.254)
        self.assertEqual(
            metadata["truncated_fields"],
            [{"barcode": CODES[-1], "fields": ["name", "location"]}],
        )

    def test_dialog_selection_exports_the_selected_physical_unit(self):
        rows = [asset(1), asset(2)]  # Same model name, different unit identities.
        dialog = BarcodeLabelsDialog(rows)
        try:
            dialog.asset_combo.setCurrentIndex(1)
            self.assertEqual(dialog.code_text.text(), "AIU-000002")
            self.assertEqual(rows[1]["barcode"], "AIU-000002")
            svg_path = self.root / "selected.svg"
            with mock.patch(
                "inventory_app.barcode_labels.QFileDialog.getSaveFileName",
                return_value=(str(svg_path), "SVG (*.svg)"),
            ):
                self.assertEqual(dialog.save_svg(), str(svg_path))
            root = ET.parse(svg_path).getroot()
            self.assertIn(
                "AIU-000002",
                [node.text for node in root.findall(f".//{{{SVG_NS}}}text")],
            )
            png_path = self.root / "selected.png"
            with mock.patch(
                "inventory_app.barcode_labels.QFileDialog.getSaveFileName",
                return_value=(str(png_path), "PNG (*.png)"),
            ):
                self.assertEqual(dialog.save_png(), str(png_path))
            self.assertFalse(QImage(str(png_path)).isNull())
            pdf_path = self.root / "both.pdf"
            with mock.patch(
                "inventory_app.barcode_labels.QFileDialog.getSaveFileName",
                return_value=(str(pdf_path), "PDF (*.pdf)"),
            ):
                self.assertEqual(dialog.save_pdf()["count"], 2)
        finally:
            dialog.close()
            dialog.deleteLater()
            self.app.processEvents()

    @unittest.skipUnless(
        HAS_DECODER, "Optional independent verifier: pip install zxing-cpp"
    )
    def test_independent_decoder_recovers_full_codes_from_saved_png_and_svg(self):
        for index, code in enumerate(CODES):
            with self.subTest(code=code):
                path = self.root / f"code-{index}.png"
                self.assertTrue(barcode_image(code).save(str(path), "PNG"))
                self.assertEqual(decode_image(QImage(str(path))), [code])
                self.assertEqual(decode_image(render_svg(barcode_svg(code))), [code])

    @unittest.skipUnless(HAS_PDF_RENDERER, "Optional PDF verifier: pip install PyMuPDF")
    def test_pdf_uses_vector_bars_and_a4_with_no_text_outside_the_label(self):
        import fitz

        path = self.root / "geometry.pdf"
        export_labels_pdf(
            path, [asset(name="Өте ұзын атау " * 30, location="Кампус орналасуы " * 30)]
        )
        with fitz.open(path) as document:
            page = document[0]
            self.assertAlmostEqual(page.rect.width, 210 / 25.4 * 72, delta=0.5)
            self.assertAlmostEqual(page.rect.height, 297 / 25.4 * 72, delta=0.5)
            self.assertFalse(page.get_images())
            self.assertGreater(len(page.get_drawings()), 10)
            self.assertIn("AIU-000001", page.get_text())
            label_rect = fitz.Rect(
                11 / 25.4 * 72, 15.5 / 25.4 * 72, 103 / 25.4 * 72, 65.5 / 25.4 * 72
            )
            for block in page.get_text("blocks"):
                self.assertTrue(label_rect.contains(fitz.Rect(block[:4])), block[:4])

    @unittest.skipUnless(
        HAS_DECODER and HAS_PDF_RENDERER,
        "Optional verifiers: pip install zxing-cpp PyMuPDF",
    )
    def test_independent_decoder_recovers_every_pdf_label_at_200_and_300_dpi(self):
        import fitz

        rows = [asset(i) for i in range(1, 12)]
        path = self.root / "roundtrip.pdf"
        export_labels_pdf(path, rows)
        with fitz.open(path) as document:
            for dpi in (200, 300):
                with self.subTest(dpi=dpi):
                    decoded = [
                        code
                        for page in document
                        for code in decode_image(render_pdf_page(page, dpi))
                    ]
                    self.assertCountEqual(decoded, [item["barcode"] for item in rows])
        export_labels_pdf(path, [asset(barcode=CODES[-1]), asset(2, barcode=CODES[2])])
        with fitz.open(path) as document:
            self.assertCountEqual(
                decode_image(render_pdf_page(document[0], 200)), [CODES[-1], CODES[2]]
            )


if __name__ == "__main__":
    unittest.main()
