"""Exercise barcode user workflows on a disposable database; --capture saves UI evidence."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QMessageBox
from inventory_app.db import Database
from inventory_app.dialogs import AssetDialog, MoveAssetDialog
from inventory_app.main_window import MainWindow
from inventory_app.barcode_labels import BarcodeLabelsDialog
from inventory_app.inventory_service import read_scan_csv
from inventory_app.style import install_vector_style


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", action="store_true")
    args = parser.parse_args()
    app = QApplication.instance() or QApplication([])
    install_vector_style(app)
    report = {
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "checks": [],
        "limitations": [
            "Real Qt widgets with keyboard events, Linux offscreen.",
            "No physical USB scanner or printer was available. Camera recognition is not implemented.",
        ],
    }
    errors = []

    def check(name, passed, detail=""):
        report["checks"].append(
            {"name": name, "passed": bool(passed), "detail": detail}
        )
        assert passed, name + ": " + detail

    def capture(widget, name):
        if args.capture:
            app.processEvents()
            folder = ROOT / "docs/screenshots"
            folder.mkdir(parents=True, exist_ok=True)
            assert widget.grab().save(str(folder / name))

    def select(window, aid):
        window.search.clear()
        for row in range(window.assets_table.rowCount()):
            if window.assets_table.item(row, 0).data(Qt.ItemDataRole.UserRole) == aid:
                window.assets_table.selectRow(row)
                return
        raise AssertionError("Asset not shown")

    with tempfile.TemporaryDirectory(prefix="aiu-barcode-gui-") as temp:
        db = Database(Path(temp) / "test.db")
        db.initialize()
        win = MainWindow(db, ROOT)
        win.error = lambda exc: errors.append(str(exc))
        win.show()
        QTest.qWait(50)
        try:
            source = db.list_assets()[0]
            win.navigate(1)
            select(win, source["id"])
            template_verified = []

            def fill_template():
                try:
                    dialog = app.activeModalWidget()
                    assert isinstance(dialog, AssetDialog)
                    template_verified.append(
                        all(
                            not dialog.fields[k].text()
                            for k in ["barcode", "inventory_no", "serial_no", "owner"]
                        )
                        and dialog.unknown_date.isChecked()
                        and dialog.fields["repairs_12m"].value() == 0
                    )
                    for key, value in {
                        "inventory_no": "INV-019",
                        "serial_no": "LNV-T14-GUI-019",
                        "barcode": "000123456789",
                        "owner": "Тексеру жауаптысы",
                    }.items():
                        dialog.fields[key].setText(value)
                    capture(dialog, "asset_edit.png")
                    QTest.mouseClick(
                        dialog.findChild(QDialogButtonBox).button(
                            QDialogButtonBox.StandardButton.Save
                        ),
                        Qt.MouseButton.LeftButton,
                    )
                except Exception as exc:
                    errors.append(repr(exc))
                    app.activeModalWidget().reject()

            QTimer.singleShot(35, fill_template)
            win.duplicate_asset()
            duplicate = db.find_asset_by_barcode("000123456789")
            check(
                "same_model_new_unit_from_ui_template",
                bool(duplicate)
                and duplicate["name"] == source["name"]
                and duplicate["id"] != source["id"]
                and db.summary()["total"] == 19,
            )
            check("template_clears_identity_and_usage", template_verified == [True])
            check(
                "leading_zero_barcode_preserved", duplicate["barcode"] == "000123456789"
            )
            win.search.setText(source["name"])
            check(
                "same_names_remain_two_separate_rows", win.assets_table.rowCount() == 2
            )
            capture(win, "assets.png")

            win.barcode_lookup.clear()
            QTest.keyClicks(win.barcode_lookup, duplicate["barcode"])
            QTest.keyClick(win.barcode_lookup, Qt.Key.Key_Return)
            check(
                "keyboard_scanner_enter_selects_exact_unit",
                win.selected_asset_id() == duplicate["id"]
                and "INV-019" in win.barcode_feedback.text(),
            )
            win.barcode_lookup.setText("AIU-999999")
            QTest.keyClick(win.barcode_lookup, Qt.Key.Key_Return)
            check(
                "unknown_lookup_does_not_leave_wrong_unit_selected",
                win.selected_asset_id() is None
                and "жоқ" in win.barcode_feedback.text(),
            )

            select(win, duplicate["id"])

            def fill_move():
                try:
                    dialog = app.activeModalWidget()
                    assert isinstance(dialog, MoveAssetDialog)
                    dialog.fields["location"].setText("204 аудитория (үлгі)")
                    dialog.fields["owner"].setText("Жаңа жауапты тұлға")
                    dialog.reason.setPlainText("Практикалық сабаққа беру")
                    dialog.accept()
                except Exception as exc:
                    errors.append(repr(exc))
                    app.activeModalWidget().reject()

            QTimer.singleShot(35, fill_move)
            win.move_asset()
            moved = db.get_asset(duplicate["id"])
            check(
                "transfer_form_commits_new_custodian_and_location",
                moved["location"] == "204 аудитория (үлгі)"
                and moved["owner"] == "Жаңа жауапты тұлға",
            )
            logs = db.asset_history(duplicate["id"])
            check(
                "transfer_history_keeps_before_after_and_reason",
                any(
                    r["action"] == "move"
                    and r["before"]["location"] == duplicate["location"]
                    and r["after"]["location"] == moved["location"]
                    and "Практикалық" in r["details"]
                    for r in logs
                ),
            )

            win.navigate(2)
            scanner = win.barcode_inventory
            scanner.location_combo.setCurrentIndex(
                scanner.location_combo.findData(moved["location"])
            )
            QTest.mouseClick(scanner.start_button, Qt.MouseButton.LeftButton)
            for code in [
                moved["barcode"],
                source["barcode"],
                source["barcode"],
                "AIU-999999",
            ]:
                QTest.keyClicks(scanner.code_input, code)
                QTest.keyClick(scanner.code_input, Qt.Key.Key_Return)
            result = scanner.result
            check(
                "scope_filters_missing_to_selected_room",
                result["summary"]["expected"] == 1 and len(result["missing"]) == 0,
            )
            check(
                "duplicate_scan_counts_physical_unit_once",
                len(result["matched"]) + len(result["changed"]) == 2
                and bool(result["duplicates"]),
            )
            check(
                "unknown_barcode_is_reviewable",
                len(result["unknown"]) == 1
                and result["unknown"][0]["barcode"] == "AIU-999999",
            )
            check(
                "other_room_asset_reported_changed",
                len(result["changed"]) == 1
                and result["changed"][0]["asset_id"] == source["id"],
            )
            check(
                "preview_does_not_change_database",
                not db.list_scans() and db.get_asset(source["id"])["last_seen"] == "",
            )
            export_path = Path(temp) / "scanned.csv"
            scanner.export_observations(export_path)
            observations = read_scan_csv(export_path)
            check(
                "scanner_csv_roundtrip_preserves_leading_zeros",
                len(observations) == 4
                and observations[0]["barcode"] == moved["barcode"],
            )
            QTest.mouseClick(scanner.save_button, Qt.MouseButton.LeftButton)
            check(
                "explicit_save_stamps_seen_units_once",
                len(db.list_scans()) == 1
                and bool(db.get_asset(source["id"])["last_seen"])
                and not scanner.has_pending,
            )
            check(
                "scan_does_not_silently_move_asset",
                db.get_asset(source["id"])["location"] == source["location"],
            )
            capture(win, "inventory.png")

            QTest.mouseClick(scanner.start_button, Qt.MouseButton.LeftButton)
            for code in [moved["barcode"], "AIU-999999"]:
                scanner.code_input.setText(code)
                scanner.scan_code()
            scanner.undo_last()
            check(
                "undo_removes_only_last_scan",
                len(scanner.observations) == 1 and not scanner.result["unknown"],
            )
            db.update_asset(source["id"], {"owner": "Сеанс кезіндегі өзгеріс"})
            scanner.save_session()
            check(
                "changed_registry_blocks_stale_save",
                len(db.list_scans()) == 1
                and "тізілім өзгерді" in scanner.feedback.text(),
            )
            with patch(
                "inventory_app.barcode_inventory.QMessageBox.question",
                return_value=QMessageBox.StandardButton.Yes,
            ):
                scanner.start_session()

            labels = BarcodeLabelsDialog([source, moved], win)
            labels.asset_combo.setCurrentIndex(1)
            labels.show()
            app.processEvents()
            capture(labels, "barcodes.png")
            for extension, button_widget in [
                ("png", labels.png_button),
                ("svg", labels.svg_button),
                ("pdf", labels.pdf_button),
            ]:
                path = Path(temp) / ("labels." + extension)
                with patch(
                    "inventory_app.barcode_labels.QFileDialog.getSaveFileName",
                    return_value=(str(path), extension),
                ):
                    QTest.mouseClick(button_widget, Qt.MouseButton.LeftButton)
                check(
                    "label_dialog_exports_" + extension,
                    path.is_file() and path.stat().st_size > 100,
                    labels.status.text(),
                )
            labels.close()
            scanner.cancel_session()
            check(
                "empty_session_can_cancel_and_change_scope",
                not scanner.active and scanner.location_combo.isEnabled(),
            )
            long_data = dict(moved)
            long_data.update(
                inventory_no="GUI-LONG-001",
                serial_no="GUI-LONG-SERIAL",
                barcode="A" * 32,
            )
            long_id = db.add_asset(long_data)
            win.refresh_data()
            win.navigate(1)
            win.barcode_lookup.setText("A" * 32 + "B")
            QTest.keyClick(win.barcode_lookup, Qt.Key.Key_Return)
            check(
                "overlong_lookup_rejected_without_prefix_match",
                win.selected_asset_id() is None
                and len(win.barcode_lookup.text()) == 33
                and "32" in win.barcode_feedback.text(),
            )
            invalid_dialog = AssetDialog(db.get_asset(long_id), win)
            invalid_dialog.fields["barcode"].setText("A" * 32 + "B")
            invalid_dialog.accept()
            check(
                "overlong_asset_form_rejected_without_truncation",
                invalid_dialog.result() != invalid_dialog.DialogCode.Accepted
                and len(invalid_dialog.fields["barcode"].text()) == 33
                and "32" in invalid_dialog.error.text(),
            )
            invalid_dialog.deleteLater()
            win.navigate(2)
            scanner.location_combo.setCurrentIndex(0)
            scanner.start_session()
            scanner.code_input.setText("A" * 32 + "B")
            QTest.keyClick(scanner.code_input, Qt.Key.Key_Return)
            check(
                "overlong_scan_does_not_stamp_prefix_asset",
                not scanner.observations
                and len(scanner.code_input.text()) == 33
                and "32" in scanner.feedback.text(),
            )
            scanner.code_input.setText("A" * 32)
            QTest.keyClick(scanner.code_input, Qt.Key.Key_Return)
            with patch(
                "inventory_app.barcode_inventory.QMessageBox.question",
                return_value=QMessageBox.StandardButton.No,
            ):
                scanner.cancel_session()
            check(
                "cancel_no_preserves_pending_scans",
                scanner.has_pending and len(scanner.observations) == 1,
            )
            with patch(
                "inventory_app.barcode_inventory.QMessageBox.question",
                return_value=QMessageBox.StandardButton.Yes,
            ):
                scanner.cancel_session()
            check(
                "cancel_yes_unlocks_scope_without_database_write",
                not scanner.has_pending
                and scanner.location_combo.isEnabled()
                and len(db.list_scans()) == 1
                and db.get_asset(long_id)["last_seen"] == "",
            )
            db.update_asset(source["id"], {"replacement_cost": 580025})
            win.refresh_data()
            win.navigate(1)
            select(win, source["id"])
            shown = []
            with patch.object(
                win,
                "show_text",
                side_effect=lambda *values, **kwargs: shown.append(values),
            ):
                win.asset_history()
            check(
                "history_includes_changed_decision_fields",
                bool(shown)
                and "Ауыстыру құны" in shown[0][1]
                and "580025" in shown[0][1],
            )
            check("no_gui_errors", not errors, str(errors))
            report["scenario"] = {
                "same_model": source["name"],
                "unit_codes": [source["barcode"], moved["barcode"]],
                "observed": 4,
                "distinct_known": 2,
                "unknown": 1,
                "repeated_reads": 1,
                "scope_expected": 1,
            }
            report["passed"] = True
        finally:
            scanner = getattr(win, "barcode_inventory", None)
            if scanner:
                scanner.saved_flag = True
            win.close()
            db.close()
            report["passed"] = report.get("passed", False)
            (ROOT / "docs/barcode_verification.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
            )
    print(
        json.dumps(
            {
                "passed": report["passed"],
                "gui_checks": len(report["checks"]),
                "report": str(ROOT / "docs/barcode_verification.json"),
            }
        )
    )


if __name__ == "__main__":
    main()
