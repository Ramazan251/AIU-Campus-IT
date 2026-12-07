"""Kazakh label preview and PNG/SVG/A4-PDF export for physical asset units."""

from __future__ import annotations

from pathlib import Path
import re

from PySide6.QtCore import QIODevice, QSaveFile, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from .barcodes import barcode_image, barcode_svg, export_labels_pdf, normalize_code
from .widgets import label
from .i18n import tr


class BarcodeLabelsDialog(QDialog):
    """The supplied list is a snapshot; no asset fields are changed here."""

    def __init__(self, assets, parent=None):
        super().__init__(parent)
        self.assets = [dict(asset) for asset in assets]
        self.preview_image = None
        self.setWindowTitle("Штрихкод жапсырмалары")
        self.resize(850, 690)
        self.setMinimumSize(640, 560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(label("Штрихкод жапсырмалары", "title"))
        layout.addWidget(
            label(
                "Әр код тізілімдегі жеке жабдық бірлігіне тиесілі. Қажетті жабдықты таңдап, жапсырмасын сақтаңыз.",
                "muted",
                True,
            )
        )
        self.asset_combo = QComboBox()
        self.asset_combo.setAccessibleName("Жапсырмаға арналған жабдық")
        for asset in self.assets:
            self.asset_combo.addItem(
                f"{asset.get('inventory_no', '')} · {asset.get('name', '')}"
            )
        layout.addWidget(self.asset_combo)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumHeight(230)
        self.preview.setStyleSheet(
            "QLabel {background: #FFFFFF; color: #000000; border: 1px solid #C8CCD3; border-radius: 10px; padding: 14px;}"
        )
        self.preview.setAccessibleName("Ақ фондағы Code 128 штрихкоды")
        layout.addWidget(self.preview, 1)
        self.code_text = QLineEdit()
        self.code_text.setReadOnly(True)
        self.code_text.setAccessibleName("Толық штрихкод мәтіні")
        layout.addWidget(self.code_text)
        self.details = label("", "muted", True)
        layout.addWidget(self.details)
        layout.addWidget(
            label(
                "PDF: A4, қалыпты жапсырма 92 × 50 мм. Ұзын кодқа 188 × 50 мм қолданылады. Басып шығарғанда «Нақты өлшем / 100%» таңдаңыз.",
                "caption",
                True,
            )
        )
        actions = QHBoxLayout()
        self.png_button = QPushButton("Таңдалғанын PNG сақтау")
        self.svg_button = QPushButton("Таңдалғанын SVG сақтау")
        self.pdf_button = QPushButton(f"Барлығын PDF сақтау ({len(self.assets)})")
        self.pdf_button.setObjectName("primary")
        for widget in (self.png_button, self.svg_button, self.pdf_button):
            actions.addWidget(widget)
        layout.addLayout(actions)
        self.status = label("", "muted", True)
        self.status.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        layout.addWidget(self.status)
        close_row = QHBoxLayout()
        close_row.addStretch()
        close = QPushButton("Жабу")
        close.clicked.connect(self.accept)
        close_row.addWidget(close)
        layout.addLayout(close_row)
        self.asset_combo.currentIndexChanged.connect(self.update_preview)
        self.png_button.clicked.connect(self.save_png)
        self.svg_button.clicked.connect(self.save_svg)
        self.pdf_button.clicked.connect(self.save_pdf)
        self.update_preview()

    def current_asset(self):
        index = self.asset_combo.currentIndex()
        return self.assets[index] if 0 <= index < len(self.assets) else None

    def update_preview(self, *_):
        asset = self.current_asset()
        self.status.setText("")
        self.preview_image = None
        self.code_text.clear()
        self.details.clear()
        for widget in (self.png_button, self.svg_button, self.pdf_button):
            widget.setEnabled(bool(asset))
        if asset is None:
            self.preview.setText("Жапсырмаға арналған жабдық табылмады.")
            return
        try:
            code = normalize_code(asset.get("barcode"))
            self.preview_image = barcode_image(code)
            self.code_text.setText(code)
            self.details.setText(
                f"{asset.get('name', '')}\nИнв. №: {asset.get('inventory_no', '')} · Орны: {asset.get('location', '')}"
            )
            self._resize_preview()
        except (ValueError, RuntimeError) as error:
            self.preview.setText("Жабдықтың штрихкоды жарамсыз.")
            self.status.setText(str(error))
            self.png_button.setEnabled(False)
            self.svg_button.setEnabled(False)

    def _resize_preview(self):
        if self.preview_image is not None:
            self.preview.setPixmap(
                QPixmap.fromImage(self.preview_image).scaled(
                    max(200, self.preview.width() - 34),
                    max(150, self.preview.height() - 34),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.FastTransformation,
                )
            )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "preview"):
            self._resize_preview()

    def _choose_file(self, extension):
        asset = self.current_asset()
        if asset is None:
            return None
        code = normalize_code(asset.get("barcode"))
        safe_name = re.sub(r"[^A-Z0-9._-]", "_", code)
        default = (
            f"AIU_{safe_name}.{extension}"
            if extension != "pdf"
            else "AIU_barcode_labels.pdf"
        )
        path, _ = QFileDialog.getSaveFileName(
            self,
            tr("Жапсырманы сақтау" if extension != "pdf" else "Барлық жапсырманы сақтау"),
            default,
            f"{extension.upper()} (*.{extension})",
        )
        if not path:
            return None
        if not path.lower().endswith("." + extension):
            path += "." + extension
        return Path(path)

    def _save_selected(self, extension):
        try:
            path = self._choose_file(extension)
            if path is None:
                return None
            code = normalize_code(self.current_asset().get("barcode"))
            output = QSaveFile(str(path))
            if not output.open(QIODevice.OpenModeFlag.WriteOnly):
                raise OSError(output.errorString())
            if extension == "png":
                if not barcode_image(code).save(output, "PNG"):
                    output.cancelWriting()
                    raise OSError("PNG суреті сақталмады.")
            else:
                data = barcode_svg(code)
                if output.write(data) != len(data):
                    output.cancelWriting()
                    raise OSError("SVG файлы толық жазылмады.")
            if not output.commit():
                raise OSError(output.errorString())
            self.status.setText(f"Сақталды: {path}")
            return str(path)
        except (ValueError, RuntimeError, OSError) as error:
            self.status.setText(f"Сақтау қатесі: {error}")
            return None

    def save_png(self):
        return self._save_selected("png")

    def save_svg(self):
        return self._save_selected("svg")

    def save_pdf(self):
        try:
            path = self._choose_file("pdf")
            if path is None:
                return None
            metadata = export_labels_pdf(path, self.assets)
            message = f"{metadata['count']} жапсырма, {metadata['pages']} бет сақталды: {path}. Басып шығару масштабы — 100%."
            if metadata["truncated_fields"]:
                message += " Ұзын атау немесе орналасу мәтіні көпнүктемен қысқартылды; толық дерек тізілімде сақталған."
            self.status.setText(message)
            return metadata
        except (ValueError, RuntimeError, OSError) as error:
            self.status.setText(f"Сақтау қатесі: {error}")
            return None
