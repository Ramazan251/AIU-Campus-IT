from __future__ import annotations

from datetime import date
from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QFormLayout,
    QLineEdit,
    QComboBox,
    QDoubleSpinBox,
    QSpinBox,
    QDateEdit,
    QTextEdit,
    QDialogButtonBox,
    QLabel,
    QScrollArea,
    QWidget,
    QCheckBox,
    QPushButton,
)
from .widgets import label
from .i18n_buttons import DialogActionButtons
from .i18n_choices import set_translated_choices

CATEGORIES = ["Ноутбук", "ДК", "Монитор", "Принтер", "Желі", "Периферия"]
STATUSES = ["Қолданыста", "Қоймада", "Жөндеуде", "Есептен шығарылған"]


class AssetDialog(QDialog):
    """Pure editing dialog. Database validation happens in the owner before commit."""

    def __init__(
        self, asset=None, parent=None, *, template=False, barcode_supplier=None
    ):
        super().__init__(parent)
        self.asset = asset or {}
        self.fields = {}
        self.barcode_supplier = barcode_supplier
        self.setWindowTitle(
            "Ұқсас жабдық қосу"
            if template
            else ("Жабдықты өңдеу" if asset else "Жаңа жабдық қосу")
        )
        self.resize(820, 730)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.addWidget(label(self.windowTitle(), "title"))
        layout.addWidget(
            label(
                "Әр жол — бір нақты құрылғы. Модель атауы қайталана алады; INV, сериялық нөмір және штрихкод жеке болуы тиіс.",
                "muted",
                True,
            )
        )
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        form = QFormLayout(body)
        form.setSpacing(10)
        scroll.setWidget(body)
        layout.addWidget(scroll)
        text_fields = [
            ("inventory_no", "Инвентарлық нөмір *"),
            ("barcode", "Жеке штрихкод"),
            ("name", "Жабдық атауы *"),
            ("serial_no", "Сериялық нөмір *"),
            ("department", "Бөлім *"),
            ("owner", "Жауапты тұлға *"),
            ("location", "Орналасуы *"),
        ]
        for key, title in text_fields:
            w = QLineEdit(str(self.asset.get(key, "")))
            w.setMaxLength(160)
            w.setObjectName(key)
            self.fields[key] = w
            if key == "barcode":
                w.setMaxLength(512)
                w.setPlaceholderText(
                    "Бос қалса, қазіргі код сақталады"
                    if self.asset.get("id")
                    else "Бос қалса, AIU коды автоматты беріледі"
                )
                barcode_row = QHBoxLayout()
                barcode_row.setContentsMargins(0, 0, 0, 0)
                barcode_row.addWidget(w, 1)
                self.generate_barcode_button = QPushButton("Код беру")
                self.generate_barcode_button.clicked.connect(self.generate_barcode)
                barcode_row.addWidget(self.generate_barcode_button)
                form.addRow(title, barcode_row)
                form.addRow(
                    "",
                    label(
                        "3–32 таңба: A–Z, 0–9, нүкте, _, /, -. Мысалы: AIU-000019. Алдыңғы нөлдер сақталады.",
                        "caption",
                        True,
                    ),
                )
            else:
                form.addRow(title, w)
        self.fields["inventory_no"].setPlaceholderText("INV-019")
        self.fields["serial_no"].setPlaceholderText("Мысалы: LNV-T14-019")
        for key, title, choices in [
            ("category", "Санат", CATEGORIES),
            ("status", "Күйі", STATUSES),
        ]:
            w = QComboBox()
            set_translated_choices(w, choices, self.asset.get(key, choices[0]))
            self.fields[key] = w
            form.addRow(title, w)
        w = QDateEdit()
        w.setCalendarPopup(True)
        w.setDisplayFormat("dd.MM.yyyy")
        w.setMaximumDate(QDate.currentDate())
        w.setMinimumDate(QDate(1980, 1, 1))
        dt = QDate.fromString(self.asset.get("purchase_date", ""), "yyyy-MM-dd")
        w.setDate(dt if dt.isValid() else QDate.currentDate())
        self.fields["purchase_date"] = w
        form.addRow("Сатып алу күні", w)
        self.unknown_date = QCheckBox("Сатып алу күні белгісіз")
        self.unknown_date.setChecked(bool(asset) and not dt.isValid())
        w.setEnabled(not self.unknown_date.isChecked())
        self.unknown_date.toggled.connect(
            lambda checked: self.fields["purchase_date"].setEnabled(not checked)
        )
        form.addRow("", self.unknown_date)
        for key, title, default, upper in [
            ("purchase_price", "Сатып алу бағасы, ₸", 0, 1_000_000_000),
            ("replacement_cost", "Ауыстыру бағасы, ₸", 0, 1_000_000_000),
            ("downtime_hours", "12 айдағы тоқтау, сағат", 0, 8760),
        ]:
            w = QDoubleSpinBox()
            w.setRange(0, upper)
            w.setDecimals(2 if key != "downtime_hours" else 1)
            w.setGroupSeparatorShown(True)
            w.setSingleStep(10000 if "price" in key or "cost" in key else 1)
            w.setValue(float(self.asset.get(key, default)))
            self.fields[key] = w
            form.addRow(title, w)
        for key, title, default, lo, hi in [
            ("condition_score", "Техникалық жағдайы, 0–100", 85, 0, 100),
            ("repairs_12m", "12 айдағы жөндеу саны", 0, 0, 100),
            ("criticality", "Жұмыс үшін маңыздылығы, 1–5", 3, 1, 5),
        ]:
            w = QSpinBox()
            w.setRange(lo, hi)
            w.setValue(int(self.asset.get(key, default)))
            self.fields[key] = w
            form.addRow(title, w)
        w = QTextEdit()
        w.setPlainText(self.asset.get("notes", ""))
        w.setMaximumHeight(75)
        self.fields["notes"] = w
        form.addRow("Ескерту", w)
        self.error = label("", "error", True)
        layout.addWidget(self.error)
        buttons = DialogActionButtons(QDialogButtonBox.StandardButton.Save, "Сақтау")
        buttons.action_button.setObjectName("primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def generate_barcode(self):
        if self.barcode_supplier is not None:
            try:
                self.fields["barcode"].setText(self.barcode_supplier())
                self.error.clear()
            except Exception as exc:
                self.error.setText(str(exc))
        else:
            self.fields["barcode"].clear()
            self.fields["barcode"].setFocus()

    def values(self):
        result = {}
        for key, w in self.fields.items():
            if isinstance(w, QLineEdit):
                value = w.text().strip()
            elif isinstance(w, QComboBox):
                value = w.currentData()
            elif isinstance(w, QDateEdit):
                value = (
                    ""
                    if self.unknown_date.isChecked()
                    else w.date().toString("yyyy-MM-dd")
                )
            elif isinstance(w, (QSpinBox, QDoubleSpinBox)):
                value = w.value()
            else:
                value = w.toPlainText().strip()
            result[key] = value
        return result

    def accept(self):
        for key in (
            "inventory_no",
            "name",
            "serial_no",
            "department",
            "owner",
            "location",
        ):
            if not self.fields[key].text().strip():
                self.error.setText("Міндетті өрістерді толтырыңыз.")
                self.fields[key].setFocus()
                return
        from .db import normalize_barcode

        try:
            normalized = normalize_barcode(self.fields["barcode"].text())
            self.fields["barcode"].setText(normalized)
        except ValueError as exc:
            self.error.setText(str(exc))
            self.fields["barcode"].setFocus()
            return
        super().accept()


class MoveAssetDialog(QDialog):
    """Confirm a physical unit's new custodian and location with an audit reason."""

    def __init__(self, asset, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Жабдықты өткізу")
        self.resize(610, 470)
        self.fields = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        name = label(asset["name"], "section", True)
        name.setProperty("i18nSkipText", True)
        layout.addWidget(name)
        layout.addWidget(
            label(f"{asset['inventory_no']} · {asset['barcode']}", "muted", True)
        )
        layout.addWidget(
            label(
                f"Қазіргі орын: {asset['location']}\nЖауапты тұлға: {asset['owner']}",
                wrap=True,
            )
        )
        form = QFormLayout()
        for key, title in [
            ("department", "Жаңа бөлім"),
            ("owner", "Жауапты тұлға"),
            ("location", "Жаңа орын"),
        ]:
            field = QLineEdit(asset.get(key, ""))
            field.setObjectName("move_" + key)
            field.setMaxLength(160)
            self.fields[key] = field
            form.addRow(title, field)
        self.reason = QTextEdit()
        self.reason.setObjectName("move_reason")
        self.reason.setPlaceholderText(
            "Мысалы: 204-аудиториядағы жұмыс орнын жабдықтау"
        )
        self.reason.setMaximumHeight(85)
        form.addRow("Өткізу себебі *", self.reason)
        layout.addLayout(form)
        self.error = label("", "error", True)
        layout.addWidget(self.error)
        buttons = DialogActionButtons(QDialogButtonBox.StandardButton.Save, "Өткізу және сақтау")
        buttons.action_button.setObjectName("primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self):
        return {
            **{key: field.text().strip() for key, field in self.fields.items()},
            "reason": self.reason.toPlainText().strip(),
        }

    def accept(self):
        if not all(self.values().values()):
            self.error.setText(
                "Бөлім, жауапты тұлға, орын және өткізу себебін толтырыңыз."
            )
            return
        super().accept()
