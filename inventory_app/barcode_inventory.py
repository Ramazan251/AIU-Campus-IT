"""Keyboard-wedge scanner workflow with an explicit, reviewable save step."""

from __future__ import annotations

import csv
from collections import Counter
from datetime import datetime, timezone

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QComboBox,
    QLineEdit,
    QMessageBox,
    QFileDialog,
    QTableWidgetItem,
)

from .db import normalize_barcode
from .i18n import tr, watch_language
from .inventory_service import reconcile_assets
from .widgets import label, button, table, set_rows


class BarcodeInventoryWidget(QWidget):
    saved = Signal(object)

    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.db = db
        self.observations = []
        self.snapshot = []
        self.scope_location = ""
        self.result = None
        self.active = False
        self.saved_flag = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)
        layout.addWidget(label("Штрихкодпен түгендеу", "section"))
        layout.addWidget(
            label(
                "Орынды таңдаңыз → сеансты бастаңыз → кодтарды оқыңыз → нәтижені сақтаңыз. USB-сканер пернетақта режимінде кодты енгізіп, Enter жіберуі керек; қолмен де жазуға болады.",
                "muted",
                True,
            )
        )
        scope = QHBoxLayout()
        scope.addWidget(label("Тексеру орны"))
        self.location_combo = QComboBox()
        self.location_combo.setMinimumWidth(240)
        self.refresh_locations()
        scope.addWidget(self.location_combo, 1)
        self.start_button = button("Сеансты бастау", self.start_session, "primary")
        scope.addWidget(self.start_button)
        self.cancel_button = button("Тоқтату", self.cancel_session)
        self.cancel_button.setEnabled(False)
        scope.addWidget(self.cancel_button)
        layout.addLayout(scope)
        scan = QHBoxLayout()
        self.code_input = QLineEdit()
        self.code_input.setObjectName("inventory_barcode_input")
        self.code_input.setMaxLength(512)
        self.code_input.setPlaceholderText("Штрихкодты оқыңыз немесе жазыңыз → Enter")
        self.code_input.returnPressed.connect(self.scan_code)
        self.code_input.setEnabled(False)
        scan.addWidget(self.code_input, 1)
        self.add_button = button("Кодты қосу", self.scan_code)
        self.add_button.setEnabled(False)
        scan.addWidget(self.add_button)
        layout.addLayout(scan)
        self.feedback = label("Сеанс әлі басталған жоқ.", "muted", True)
        layout.addWidget(self.feedback)
        self.summary_label = label("", "section", True)
        layout.addWidget(self.summary_label)
        self.results_table = table(
            ["Нәтиже", "Штрихкод", "INV", "Жабдық", "Тіркелген орын", "Байқалған орын"]
        )
        self.results_table.setMinimumHeight(250)
        layout.addWidget(self.results_table, 1)
        self.result_detail = label(
            "Жолды таңдағанда тексеру себебі көрсетіледі.", "muted", True
        )
        self.results_table.itemSelectionChanged.connect(self.show_result_detail)
        layout.addWidget(self.result_detail)
        self.warnings = label(
            "«Бақыланбады» — осы сеанста оқылмаған жабдық. Оның жоғалғанын білдірмейді. Орын мен жауапты тұлға автоматты өзгермейді.",
            "warning",
            True,
        )
        layout.addWidget(self.warnings)
        controls = QHBoxLayout()
        self.undo_button = button("Соңғы кодты алып тастау", self.undo_last)
        self.undo_button.setEnabled(False)
        controls.addWidget(self.undo_button)
        self.export_button = button("Оқылған кодтар CSV", self.choose_export)
        self.export_button.setEnabled(False)
        controls.addWidget(self.export_button)
        controls.addStretch()
        self.save_button = button("Сеансты сақтау", self.save_session, "primary")
        self.save_button.setEnabled(False)
        controls.addWidget(self.save_button)
        layout.addLayout(controls)
        watch_language(self, self._update_language)

    @property
    def has_pending(self):
        return bool(self.observations) and not self.saved_flag

    def refresh_locations(self):
        if self.active:
            return
        selected = self.location_combo.currentData()
        self.location_combo.clear()
        self.location_combo.addItem(tr("Барлық орын"), "")
        for name in sorted(
            {
                a["location"]
                for a in self.db.list_assets()
                if a["status"] != "Есептен шығарылған"
            }
        ):
            self.location_combo.addItem(name, name)
        index = self.location_combo.findData(selected)
        if index >= 0:
            self.location_combo.setCurrentIndex(index)

    def _update_language(self):
        self.location_combo.setItemText(0, tr("Барлық орын"))
        if self.result is not None:
            self._translate_results()

    def _translate_results(self):
        table = self.results_table
        sorting = table.isSortingEnabled()
        table.setSortingEnabled(False)
        for row in range(table.rowCount()):
            item = table.item(row, 0)
            title, details = item.data(Qt.ItemDataRole.UserRole)
            item.setText(tr(title))
            item.setToolTip(tr(details))
        table.setSortingEnabled(sorting)
        self.show_result_detail()
        scope = tr("Тексеру орны: {location}. Бақыланбаған жабдық жоғалды деп есептелмейді.").format(
            location=self.scope_location or tr("барлық орын")
        )
        self.warnings.setText("\n".join([
            scope, *(tr(message) for message in self.result.get("warnings", [])[:4]),
            tr("Орын мен жауапты тұлға автоматты өзгермейді; өткізу әрекетін бөлек орындаңыз."),
        ]))

    @staticmethod
    def registry_fingerprint(assets):
        fields = (
            "id",
            "barcode",
            "inventory_no",
            "serial_no",
            "location",
            "department",
            "owner",
            "status",
        )
        return sorted(tuple(a.get(k, "") for k in fields) for a in assets)

    def start_session(self):
        if self.has_pending:
            answer = QMessageBox.question(
                self,
                "Жаңа сеанс",
                "Ағымдағы оқылған кодтар әлі сақталмады. Оларды алып тастап, жаңа сеанс бастау керек пе?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.snapshot = self.db.list_assets()
        self.scope_location = self.location_combo.currentData() or ""
        self.observations = []
        self.active = True
        self.saved_flag = False
        self.location_combo.setEnabled(False)
        self.code_input.setEnabled(True)
        self.code_input.clear()
        self.add_button.setEnabled(True)
        self.start_button.setText("Жаңа сеанс")
        self.cancel_button.setEnabled(True)
        self.save_button.setText("Сеансты сақтау")
        self.feedback.setText(
            "Тексеру орны: "
            + (self.scope_location or "барлық орын")
            + ". Кодтарды оқуды бастаңыз."
        )
        self.refresh_preview()
        self.code_input.setFocus()

    def cancel_session(self):
        if self.has_pending:
            answer = QMessageBox.question(
                self,
                "Сеансты тоқтату",
                "Оқылған кодтарды сақтамай алып тастау керек пе?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.active = False
        self.saved_flag = False
        self.observations = []
        self.snapshot = []
        self.result = None
        self.location_combo.setEnabled(True)
        self.refresh_locations()
        self.code_input.clear()
        self.code_input.setEnabled(False)
        self.add_button.setEnabled(False)
        self.save_button.setEnabled(False)
        self.undo_button.setEnabled(False)
        self.export_button.setEnabled(False)
        self.cancel_button.setEnabled(False)
        self.start_button.setText("Сеансты бастау")
        self.save_button.setText("Сеансты сақтау")
        self.summary_label.clear()
        self.warnings.setText("Тексеру орнын таңдап, жаңа сеанс бастауға болады.")
        set_rows(self.results_table, [])
        self.feedback.setText("Сеанс тоқтатылды. Базаға өзгеріс енгізілген жоқ.")

    def scan_code(self):
        if not self.active or self.saved_flag:
            return
        try:
            code = normalize_barcode(self.code_input.text(), allow_empty=False)
        except ValueError as exc:
            self.feedback.setText(str(exc))
            self.code_input.selectAll()
            return
        if len(self.observations) >= 5000:
            self.feedback.setText(
                "Бір сеанста 5000 оқуға дейін. Нәтижені сақтап, жаңа сеанс бастаңыз."
            )
            return
        repeated = any(row["barcode"] == code for row in self.observations)
        self.observations.append(
            {
                "barcode": code,
                "location": self.scope_location,
                "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "source": "keyboard_barcode",
            }
        )
        self.refresh_preview()
        asset = next((a for a in self.snapshot if a["barcode"] == code), None)
        if repeated:
            self.feedback.setText(
                f"{code}: қайта оқылды. Бір жабдық екі рет саналмайды."
            )
        elif asset is None:
            self.feedback.setText(
                f"{code}: тізілімде жоқ. Кодты тексеріңіз немесе «Жабдықтар» бетінде тіркеңіз."
            )
        elif asset["status"] == "Есептен шығарылған":
            self.feedback.setText(
                f"{code}: есептен шығарылған жабдық оқылды; нәтижедегі ескертуді қараңыз."
            )
        else:
            self.feedback.setText(
                f"{code} · {asset['name']} · {asset['inventory_no']} — оқылды."
            )
        self.code_input.clear()
        self.code_input.setFocus()

    def refresh_preview(self):
        result = reconcile_assets(self.snapshot, self.observations)
        expected_ids = {
            a["id"]
            for a in self.snapshot
            if a["status"] != "Есептен шығарылған"
            and (not self.scope_location or a["location"] == self.scope_location)
        }
        result["missing"] = [
            item for item in result["missing"] if item["asset_id"] in expected_ids
        ]
        result["summary"]["missing"] = len(result["missing"])
        result["summary"]["expected"] = len(expected_ids)
        result["scope_location"] = self.scope_location
        result["scope_note"] = (
            "Тексеру орны: "
            + (self.scope_location or "барлық орын")
            + ". Бақыланбаған жабдық жоғалды деп есептелмейді."
        )
        self.result = result
        rows = []
        for group, title in [
            ("matched", "Сәйкес"),
            ("changed", "Өзгерген"),
            ("unknown", "Тексеру керек"),
            ("missing", "Бақыланбады"),
        ]:
            for item in result[group]:
                status_item = QTableWidgetItem(tr(title))
                status_item.setData(Qt.ItemDataRole.UserRole, [title, item.get("details", "")])
                rows.append(
                    [
                        status_item,
                        item.get("barcode", ""),
                        item.get("inventory_no", ""),
                        item.get("name", ""),
                        item.get("expected_location", ""),
                        item.get("observed_location", ""),
                    ]
                )
        set_rows(self.results_table, rows)
        counts = Counter(row["barcode"] for row in self.observations)
        repeats = sum(n - 1 for n in counts.values())
        self.summary_label.setText(
            f"Оқылды: {len(counts)} жеке код  ·  Сәйкес: {len(result['matched'])}  ·  Өзгерген: {len(result['changed'])}  ·  Тексеру: {len(result['unknown'])}  ·  Бақыланбады: {len(result['missing'])}  ·  Қайталау: {repeats}"
        )
        self._translate_results()
        enabled = bool(self.observations) and not self.saved_flag
        self.save_button.setEnabled(enabled)
        self.undo_button.setEnabled(enabled)
        self.export_button.setEnabled(bool(self.observations))

    def show_result_detail(self):
        row = self.results_table.currentRow()
        item = self.results_table.item(row, 0) if row >= 0 else None
        self.result_detail.setText(
            item.toolTip() if item else "Жолды таңдағанда тексеру себебі көрсетіледі."
        )

    def undo_last(self):
        if self.has_pending:
            code = self.observations.pop()["barcode"]
            self.refresh_preview()
            self.feedback.setText(code + ": соңғы оқу алып тасталды.")
            self.code_input.setFocus()

    def save_session(self):
        if not self.has_pending:
            return
        if self.registry_fingerprint(
            self.db.list_assets()
        ) != self.registry_fingerprint(self.snapshot):
            self.feedback.setText(
                "Сеанс кезінде тізілім өзгерді. Оқылған кодтарды CSV-ге сақтап, жаңа сеанс бастаңыз немесе CSV арқылы қайта тексеріңіз."
            )
            return
        try:
            scan_id = self.db.record_scan(
                "Штрихкод · " + (self.scope_location or "Барлық орын"), self.result
            )
        except Exception as exc:
            self.feedback.setText(str(exc))
            return
        self.saved_flag = True
        self.active = False
        self.cancel_button.setEnabled(False)
        self.location_combo.setEnabled(True)
        self.code_input.setEnabled(False)
        self.add_button.setEnabled(False)
        self.save_button.setEnabled(False)
        self.save_button.setText("Сеанс сақталды")
        self.undo_button.setEnabled(False)
        self.feedback.setText(
            f"№{scan_id} сеанс сақталды. Табылған жабдықтардың соңғы тексеру уақыты жаңартылды."
        )
        self.saved.emit(self.result)

    def export_observations(self, path):
        with open(path, "w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(
                stream, fieldnames=["barcode", "location", "observed_at", "source"]
            )
            writer.writeheader()
            writer.writerows(self.observations)

    def choose_export(self):
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Оқылған кодтарды сақтау"), "barcode_scan.csv", "CSV (*.csv)"
        )
        if path:
            try:
                self.export_observations(path)
                self.feedback.setText("Оқылған кодтар CSV файлына сақталды.")
            except Exception as exc:
                self.feedback.setText(str(exc))
