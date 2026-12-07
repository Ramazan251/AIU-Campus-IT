"""Run unit tests and real Qt widget workflows against a temporary database.

Usage: python tools/verify_project.py --capture
The delivered inventory database is never changed by this verification.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import platform
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--capture",
        action="store_true",
        help="Save screenshots of real application pages",
    )
    args = parser.parse_args()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import __version__ as pyside_version
    from PySide6.QtCore import QTimer, Qt, qVersion
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import (
        QApplication,
        QDialogButtonBox,
        QMessageBox,
        QPushButton,
    )
    from inventory_app.db import Database
    from inventory_app.dialogs import AssetDialog
    from inventory_app.main_window import MainWindow
    from inventory_app.themes import default_theme
    from inventory_app.style import install_vector_style

    stream = io.StringIO()
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
    result = unittest.TextTestRunner(stream=stream, verbosity=1).run(suite)
    report = {
        "checked_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "environment": {
            "python": platform.python_version(),
            "system": platform.system(),
            "PySide6": pyside_version,
            "Qt": qVersion(),
            "platform": os.environ["QT_QPA_PLATFORM"],
        },
        "unit_tests": {
            "run": result.testsRun,
            "failures": len(result.failures),
            "errors": len(result.errors),
            "skipped": len(result.skipped),
            "passed": result.wasSuccessful(),
            "output": stream.getvalue(),
        },
        "gui_checks": [],
        "limitations": [
            "GUI tested with real Qt widgets in offscreen mode on the stated OS.",
            "Windows interactive execution was not performed in this Linux environment.",
            "Windows collector commands are covered with mocks; local Linux collection was exercised.",
        ],
    }
    app = QApplication.instance() or QApplication([])
    install_vector_style(app)
    errors = []

    def check(name, predicate, details=""):
        passed = bool(predicate)
        report["gui_checks"].append(
            {"name": name, "passed": passed, "details": details}
        )
        if not passed:
            raise AssertionError(name + ": " + str(details))

    def settle(window):
        deadline = time.monotonic() + 15
        while window.workers and time.monotonic() < deadline:
            QTest.qWait(10)
        app.processEvents()
        if window.workers:
            raise TimeoutError("Qt worker did not complete")

    def click_text(window, text):
        matches = [b for b in window.findChildren(QPushButton) if b.text() == text]
        if len(matches) != 1:
            raise AssertionError(f"Button {text!r}: {len(matches)} matches")
        QTest.mouseClick(matches[0], Qt.MouseButton.LeftButton)
        app.processEvents()

    def select_id(window, aid):
        for row in range(window.assets_table.rowCount()):
            if window.assets_table.item(row, 0).data(Qt.ItemDataRole.UserRole) == aid:
                window.assets_table.selectRow(row)
                return
        raise AssertionError("Asset not visible in table")

    db = None
    window = None
    with tempfile.TemporaryDirectory(prefix="inventory-verify-") as temp:
        tempdir = Path(temp)
        try:
            db = Database(tempdir / "verification.db")
            db.initialize()
            window = MainWindow(db, ROOT)
            window.error = lambda error: errors.append(str(error))
            window.show()
            QTest.qWait(35)
            for index, nav in enumerate(window.nav_buttons):
                QTest.mouseClick(nav, Qt.MouseButton.LeftButton)
                app.processEvents()
                assert window.stack.currentIndex() == index
            check("eight_pages_navigation", window.stack.count() == 8)
            check(
                "seed_counts",
                db.summary()["total"] == 18 and window.assets_table.rowCount() == 18,
            )
            check(
                "initial_asset_sort", window.assets_table.item(0, 0).text() == "INV-001"
            )

            window.navigate(1)
            window.search.setText("INV-003")
            app.processEvents()
            check(
                "search_signal",
                window.assets_table.rowCount() == 1
                and window.assets_table.item(0, 0).text() == "INV-003",
            )
            window.search.clear()
            window.category_filter.setCurrentText("Ноутбук")
            app.processEvents()
            check("category_filter", window.assets_table.rowCount() == 4)
            window.category_filter.setCurrentIndex(0)

            invalid = AssetDialog(parent=window)
            invalid.accept()
            check(
                "required_fields_rejected",
                invalid.result() != invalid.DialogCode.Accepted
                and bool(invalid.error.text()),
            )
            invalid.deleteLater()

            dialog_errors = []

            def fill_new():
                try:
                    dialog = app.activeModalWidget()
                    assert isinstance(dialog, AssetDialog)
                    for key, value in {
                        "inventory_no": "TEST-001",
                        "name": "GUI тексеріс ноутбугі",
                        "serial_no": "TEST-GUI-001",
                        "department": "Тексеру бөлімі",
                        "owner": "Оқу пайдаланушысы",
                        "location": "Тест кабинеті",
                    }.items():
                        dialog.fields[key].setText(value)
                    dialog.fields["replacement_cost"].setValue(350000.50)
                    dialog.fields["notes"].setPlainText("<b>literal note</b>")
                    dialog.unknown_date.setChecked(True)
                    save = dialog.findChild(QDialogButtonBox).button(
                        QDialogButtonBox.StandardButton.Save
                    )
                    QTest.mouseClick(save, Qt.MouseButton.LeftButton)
                except Exception as exc:
                    dialog_errors.append(str(exc))
                    app.activeModalWidget().reject()

            QTimer.singleShot(25, fill_new)
            window.add_asset()
            inserted = db.list_assets("TEST-001")
            check(
                "add_via_modal_form",
                not dialog_errors
                and len(inserted) == 1
                and db.summary()["total"] == 19,
                str(dialog_errors),
            )
            aid = inserted[0]["id"]
            cost_column = next(
                i
                for i in range(window.assets_table.columnCount())
                if window.assets_table.horizontalHeaderItem(i).text() == "Ауыстыру, ₸"
            )
            window.assets_table.sortItems(cost_column, Qt.SortOrder.DescendingOrder)
            select_id(window, aid)
            check("selection_id_after_sort", window.selected_asset_id() == aid)

            def edit_modal():
                try:
                    dialog = app.activeModalWidget()
                    assert dialog.fields["notes"].toPlainText() == "<b>literal note</b>"
                    assert dialog.unknown_date.isChecked()
                    assert dialog.fields["replacement_cost"].value() == 350000.5
                    dialog.fields["name"].setText("GUI өзгертілген ноутбук")
                    dialog.accept()
                except Exception as exc:
                    dialog_errors.append(str(exc))
                    app.activeModalWidget().reject()

            QTimer.singleShot(25, edit_modal)
            window.edit_asset()
            edited = db.get_asset(aid)
            check(
                "edit_preserves_unknown_date_decimal_notes",
                not dialog_errors
                and edited["name"] == "GUI өзгертілген ноутбук"
                and edited["purchase_date"] == ""
                and edited["replacement_cost"] == 350000.5
                and edited["notes"] == "<b>literal note</b>",
                str(dialog_errors),
            )
            select_id(window, aid)
            with patch(
                "inventory_app.main_window.QMessageBox.question",
                return_value=QMessageBox.StandardButton.No,
            ):
                window.delete_asset()
            check("delete_cancel_keeps_record", db.get_asset(aid) is not None)
            with patch(
                "inventory_app.main_window.QMessageBox.question",
                return_value=QMessageBox.StandardButton.Yes,
            ):
                window.delete_asset()
            check(
                "delete_confirm_removes_record",
                db.get_asset(aid) is None and db.summary()["total"] == 18,
            )
            window.assets_table.sortItems(0, Qt.SortOrder.AscendingOrder)

            window.navigate(2)
            window.inventory_tabs.setCurrentIndex(1)
            click_text(window, "Оқу үлгісін тексеру")
            check(
                "scan_button_and_persistence",
                window.scan_result is not None
                and len(db.list_scans()) == 1
                and window.scan_table.rowCount() > 0,
            )
            report["scan_summary"] = window.scan_result["summary"]

            window.navigate(3)
            QTest.mouseClick(window.ai_run_button, Qt.MouseButton.LeftButton)
            settle(window)
            check(
                "ai_button_worker_results_in_gui",
                len(window.ai_results) == 17
                and window.ai_table.rowCount() == 17
                and bool(window.ai_detail.toPlainText()),
            )
            priorities = [
                float(window.ai_table.item(r, 3).text())
                for r in range(window.ai_table.rowCount())
            ]
            check(
                "ai_priority_descending", priorities == sorted(priorities, reverse=True)
            )
            report["ai_seed_labels"] = dict(
                Counter(row["label"] for row in window.ai_results)
            )
            shown = []
            window.show_text = lambda *values, **kwargs: shown.append(values)
            click_text(window, "3 деректер жиынын тексеру")
            settle(window)
            check(
                "three_scenarios_button",
                len(window.last_scenarios) == 3
                and all(row["passed"] for row in window.last_scenarios)
                and bool(shown),
            )

            window.navigate(4)
            click_text(window, "Салыстыру және жоспар құру")
            settle(window)
            decision = window.decision_result
            check(
                "decision_button_and_budget",
                decision is not None
                and decision["total_cost"] <= window.budget.value()
                and len(decision["ranking"]) == 17
                and window.decision_table.item(0, 0).text() == "1",
            )
            report["decision_example"] = {
                "budget": decision["budget"],
                "total_cost": decision["total_cost"],
                "selected_count": len(decision["selected"]),
                "top3": [
                    {"inventory_no": r["inventory_no"], "score": r["score"]}
                    for r in decision["ranking"][:3]
                ],
            }
            for spin in window.weight_inputs.values():
                spin.setValue(0)
            click_text(window, "Салыстыру және жоспар құру")
            check(
                "zero_weights_rejected",
                len(errors) == 1 and "нөлден үлкен" in errors[0],
            )
            errors.clear()
            for key, value in {
                "ai_priority": 35,
                "downtime_hours": 20,
                "repairs_12m": 15,
                "criticality": 20,
                "replacement_cost": 10,
            }.items():
                window.weight_inputs[key].setValue(value)
            old = window.data_revision
            window.data_revision += 1
            accepted = []
            window.apply_current_result(old, accepted.append, {"stale": True})
            check("stale_worker_result_discarded", not accepted)

            window.navigate(6)
            window.preset_combo.setCurrentText("Шалфей жасыл")
            window.color_edits["primary"].setText("#426D89")
            window.theme_name.setText("GUI сақталған тақырып")
            click_text(window, "Қолдану және сақтау")
            saved = db.get_setting("theme")
            check(
                "theme_controls_persist",
                saved["colors"]["primary"] == "#426D89"
                and saved["name"] == "GUI сақталған тақырып",
            )
            window.close()
            app.processEvents()
            window = MainWindow(db, ROOT)
            window.error = lambda error: errors.append(str(error))
            window.show()
            app.processEvents()
            check(
                "theme_restored_on_reopen",
                window.theme["name"] == saved["name"]
                and window.theme["colors"]["primary"] == "#426D89",
            )
            window.apply_theme(default_theme(), persist=True)
            window.fill_theme_editor(window.theme)
            window.perform_scan(ROOT / "data" / "inventory_sample.csv")
            window.run_ai()
            settle(window)
            window.calculate_decisions()
            settle(window)

            csv_path = tempdir / "export.csv"
            db.export_assets_csv(csv_path)
            backup_path = tempdir / "backup.db"
            db.backup(backup_path)
            with sqlite3.connect(backup_path) as connection:
                backup_ok = (
                    connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
                )
                backup_count = connection.execute(
                    "SELECT COUNT(*) FROM assets"
                ).fetchone()[0]
            pdf_path = tempdir / "report.pdf"
            window.write_pdf_report(pdf_path)
            check(
                "csv_backup_pdf_exports",
                csv_path.read_bytes().startswith(b"\xef\xbb\xbf")
                and backup_ok
                and backup_count == 18
                and pdf_path.read_bytes().startswith(b"%PDF-")
                and pdf_path.stat().st_size > 5000,
            )

            if args.capture:
                destination = ROOT / "docs" / "screenshots"
                destination.mkdir(parents=True, exist_ok=True)
                for index, name in [
                    (0, "dashboard"),
                    (1, "assets"),
                    (2, "inventory"),
                    (3, "ai"),
                    (4, "decisions"),
                    (5, "reports"),
                    (6, "settings"),
                    (7, "about"),
                ]:
                    window.navigate(index)
                    QTest.qWait(30)
                    if not window.grab().save(str(destination / f"{name}.png")):
                        raise RuntimeError("Screenshot could not be saved: " + name)
                report["screenshots"] = [
                    f"docs/screenshots/{name}.png"
                    for name in (
                        "dashboard",
                        "assets",
                        "inventory",
                        "ai",
                        "decisions",
                        "reports",
                        "settings",
                        "about",
                    )
                ]
            check("no_unexpected_gui_errors", not errors, str(errors))
        except Exception as exc:
            report["gui_error"] = f"{type(exc).__name__}: {exc}"
            report["passed"] = False
            raise
        finally:
            if window:
                settle(window)
                window.close()
                app.processEvents()
            if db:
                db.close()
            report["passed"] = (
                result.wasSuccessful()
                and not report.get("gui_error")
                and all(c["passed"] for c in report["gui_checks"])
            )
            output = ROOT / "docs" / "verification_results.json"
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            print(
                json.dumps(
                    {
                        "passed": report["passed"],
                        "unit_tests": result.testsRun,
                        "gui_checks": len(report["gui_checks"]),
                        "report": str(output),
                    },
                    ensure_ascii=False,
                )
            )
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
