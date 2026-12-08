"""Actual PDF pagination and the authorization boundaries around native dialogs."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QDialog
except ImportError:
    QApplication = None
try:
    import pymupdf
except ImportError:
    pymupdf = None


def sample_record():
    return dict(
        id=42, act_number="IT-0042", status="Аяқталды", priority="Орташа",
        title="Монитор сурет көрсетпейді", description="Ақау <img src='missing'> & №42",
        resolution="Жарамсыз кабель ауыстырылды. Қайта тексеру сәтті аяқталды.",
        reporter="Айсұлу Әлиева", reporter_department="Кітапхана", assignee="Марат Сәрсен",
        closed_by="Дана Нұрланова", created_at="2026-12-07T10:30:00+05:00",
        completed_at="2026-12-08T13:45:00+05:00", is_room=False, location="305-аудитория",
        asset_name="Dell OptiPlex 7090", inventory_no="AIU-PC-004", serial_no="AZ2026-0004",
        category="ДК", asset_label="Dell OptiPlex 7090",
    )


class _RepairActOutputChecks:
    def setUp(self):
        from inventory_app.i18n import install_language
        platform = os.environ.get("QT_QPA_PLATFORM", "windows" if sys.platform == "win32" else "offscreen")
        self.app = QApplication.instance() or QApplication(["repair-act-tests", "-platform", platform])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.record = sample_record()
        self.manager = install_language(self.app)
        old_settings, old_language = self.manager.settings, self.manager.code
        self.manager.settings = QSettings(str(self.root / "ui.ini"), QSettings.Format.IniFormat)
        self.manager.set_language("kk")
        self.addCleanup(setattr, self.manager, "settings", old_settings)
        self.addCleanup(self.manager.set_language, old_language)

    @unittest.skipUnless(pymupdf, "PDF parser required")
    def test_equipment_record_is_a4_literal_complete_and_readable(self):
        from inventory_app.repair_act import write_act_pdf
        path = self.root / "акт.pdf"
        write_act_pdf(path, self.record)
        with pymupdf.open(path) as pages:
            self.assertEqual(len(pages), 1)
            page = pages[0]
            self.assertAlmostEqual(page.rect.width, 595, delta=1)
            self.assertAlmostEqual(page.rect.height, 842, delta=1)
            text = " ".join(page.get_text().split())
            for key in ("act_number", "title", "description", "resolution", "reporter", "assignee",
                        "closed_by", "location", "serial_no", "inventory_no", "asset_name"):
                self.assertIn(self.record[key], text)
            spans = [s for b in page.get_text("dict")["blocks"] if "lines" in b
                     for line in b["lines"] for s in line["spans"]]
            self.assertTrue(any(s["color"] < 0x888888 and "Марат" in s["text"] for s in spans))
            self.assertIn("Жұмысты қабылдаған", text)

    @unittest.skipUnless(pymupdf, "PDF parser required")
    def test_long_room_only_record_keeps_tail_and_signatures_in_each_language(self):
        from inventory_app.repair_act import write_act_pdf
        record = dict(self.record, is_room=True, completed_at="", closed_by="",
                      description="Желі тексерілді.\n" * 130 + "END-OF-PROBLEM",
                      resolution="Обладнання перевірили ще раз. " * 70 + "X" * 550 + " END-OF-WORK")
        for language, sign, missing in (("kk", "Жұмысты қабылдаған", "Тіркелмеген"),
                                        ("ru", "Работу принял(а)", "Не зафиксировано"),
                                        ("en", "Accepted by", "Not recorded")):
            with self.subTest(language=language):
                self.manager.set_language(language)
                path = self.root / (language + ".pdf")
                write_act_pdf(path, record)
                with pymupdf.open(path) as pdf:
                    self.assertGreater(len(pdf), 1)
                    combined = " ".join(" ".join(p.get_text().split()) for p in pdf)
                    self.assertIn("END-OF-PROBLEM", combined)
                    self.assertIn("END-OF-WORK", combined)
                    self.assertIn(missing, combined)
                    self.assertNotIn("AZ2026-0004", combined)
                    self.assertIn(sign, " ".join(pdf[-1].get_text().split()))
                    for index, page in enumerate(pdf):
                        self.assertIn(f"{index + 1} / {len(pdf)}", page.get_text())
                        for block in page.get_text("blocks"):
                            self.assertLessEqual(block[2], page.rect.width - 35)

    def test_reopened_ticket_cannot_replace_existing_pdf(self):
        from inventory_app.repair_act import write_act_pdf
        path = self.root / "existing.pdf"
        path.write_bytes(b"preserve")
        with self.assertRaises(ValueError):
            write_act_pdf(path, dict(self.record, status="Қаралуда"))
        self.assertEqual(path.read_bytes(), b"preserve")

    @unittest.skipUnless(pymupdf, "PDF parser required")
    def test_accepted_print_dialog_uses_newest_authorized_record(self):
        from inventory_app import repair_act
        latest = dict(self.record)
        path = self.root / "print-device.pdf"
        dialog = repair_act.RepairActDialog(None, 42, lambda _: dict(latest))

        def choose_test_device(native_dialog):
            latest["resolution"] = "Confirmed last repair before dispatch."
            device = native_dialog.printer()
            device.setOutputFormat(repair_act.QPrinter.OutputFormat.PdfFormat)
            device.setOutputFileName(str(path))
            return QDialog.DialogCode.Accepted

        with patch.object(repair_act.QPrintDialog, "exec", choose_test_device):
            dialog.print_button.click()
        with pymupdf.open(path) as pdf:
            self.assertIn(latest["resolution"], " ".join(pdf[0].get_text().split()))
        dialog.reject()
        dialog.deleteLater()

    def test_revocation_during_save_and_physical_print(self):
        from inventory_app import repair_act
        allowed = True

        def load(ticket_id):
            self.assertEqual(ticket_id, 42)
            if not allowed:
                raise ValueError("Access revoked")
            return self.record

        path = self.root / "private.pdf"
        for action in ("save", "print"):
            with self.subTest(action=action):
                allowed = True
                dialog = repair_act.RepairActDialog(None, 42, load)

                def select(*_):
                    nonlocal allowed
                    allowed = False
                    return (str(path), "") if action == "save" else QDialog.DialogCode.Accepted

                if action == "save":
                    with patch.object(repair_act.QFileDialog, "getSaveFileName", side_effect=select):
                        dialog.save_button.click()
                    self.assertFalse(path.exists())
                else:
                    with patch.object(repair_act.QPrintDialog, "exec", side_effect=select), \
                         patch.object(repair_act, "_paint_act") as render:
                        dialog.print_button.click()
                    render.assert_not_called()
                dialog.deleteLater()


if sys.platform == "win32" and __name__ != "__main__":
    @unittest.skipUnless(QApplication, "PySide6 required")
    class RepairActOutputTests(unittest.TestCase):
        def test_pdf_and_print_workflows_with_windows_fonts(self):
            # Other tests use the offscreen plugin. On Windows it lacks the native
            # font engine, and QApplication's platform cannot change after startup.
            result = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "tests.test_repair_act_output"],
                cwd=Path(__file__).resolve().parents[1],
                env={**os.environ, "QT_QPA_PLATFORM": "windows", "PYTHONIOENCODING": "utf-8"},
                capture_output=True, encoding="utf-8", errors="replace", timeout=90,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
else:
    @unittest.skipUnless(QApplication, "PySide6 required")
    class RepairActOutputTests(_RepairActOutputChecks, unittest.TestCase):
        pass


if __name__ == "__main__":
    unittest.main()
