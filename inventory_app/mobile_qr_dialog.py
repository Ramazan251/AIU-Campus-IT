"""Display and export an equipment QR code without sending its URL to a third party."""
from __future__ import annotations

from pathlib import Path
import re

from PySide6.QtCore import QIODevice, QSaveFile, QSize, Qt
from PySide6.QtGui import QImage, QImageReader, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QVBoxLayout,
)

from .i18n import tr
from .widgets import button, label


def show_ticket_photo(path, ticket_id, parent):
    reader = QImageReader(str(path), b"JPEG")
    size = reader.size()
    if not size.isValid() or not 0 < size.width() * size.height() <= 50_000_000:
        raise ValueError("Өтінімнің фотосуреті оқылмады.")
    screen = parent.screen().availableGeometry()
    limit = QSize(max(120, min(1000, screen.width() - 100)), max(120, min(780, screen.height() - 180)))
    if size.width() > limit.width() or size.height() > limit.height():
        reader.setScaledSize(size.scaled(limit, Qt.AspectRatioMode.KeepAspectRatio))
    photo = reader.read()
    if photo.isNull():
        raise ValueError("Өтінімнің фотосуреті оқылмады.")
    dialog = QDialog(parent)
    dialog.setWindowTitle(f"IT-{ticket_id:04d} · Тіркелген фото")
    layout = QVBoxLayout(dialog)
    preview = QLabel()
    preview.setPixmap(QPixmap.fromImage(photo))
    preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
    layout.addWidget(preview)
    layout.addWidget(button("Жабу", dialog.accept))
    dialog.exec()
    dialog.deleteLater()


class MobileQrDialog(QDialog):
    def __init__(self, asset, url, parent=None, *, assets=None, link_for=None):
        super().__init__(parent)
        self.link_for = link_for
        self.asset_selector = None

        shell = QVBoxLayout(self)
        shell.setContentsMargins(20, 20, 20, 16)
        shell.setSpacing(12)
        body = QHBoxLayout()
        body.setSpacing(20)
        shell.addLayout(body, 1)
        frame = QFrame()
        frame.setObjectName("qrPaper")
        frame.setStyleSheet("QFrame#qrPaper {background: white; border: 1px solid #dae3eb; border-radius: 12px;}")
        paper = QVBoxLayout(frame)
        paper.setContentsMargins(4, 4, 4, 4)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setAccessibleName("Жабдықтың мобильді бетіне арналған QR-код")
        self.preview.setMinimumWidth(225)
        paper.addWidget(self.preview)
        body.addWidget(frame)

        info = QVBoxLayout()
        info.setSpacing(7)
        info.addStretch()
        info.addWidget(label("Телефонмен ашу", "title", True))
        if assets is not None and link_for is not None:
            self.assets_by_id = {item["id"]: item for item in assets}
            self.assets_by_id[asset["id"]] = asset
            self.asset_selector = QComboBox()
            self.asset_selector.setAccessibleName("Жабдықты таңдау")
            self.asset_selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            self.asset_selector.setMinimumContentsLength(16)
            for item in self.assets_by_id.values():
                self.asset_selector.addItem(f"{item['inventory_no']} · {item['name']}", item["id"])
            self.asset_selector.setCurrentIndex(self.asset_selector.findData(asset["id"]))
            info.addWidget(self.asset_selector)
        else:
            asset_name = label(asset["name"], "section", True)
            asset_name.setProperty("i18nSkipText", True)
            info.addWidget(asset_name)
        self.asset_details = label("", "muted", True)
        self.asset_details.setProperty("i18nSkipText", True)
        info.addWidget(self.asset_details)
        info.addSpacing(6)
        info.addWidget(label("Телефонды компьютермен бір желіге қосып, QR-кодты сканерлеңіз. Осы жабдықтың ақауын хабарлау беті ашылады.", wrap=True))
        self.address = QLineEdit()
        self.address.setReadOnly(True)
        self.address.setAccessibleName("Мобильді беттің сілтемесі")
        info.addWidget(self.address)
        self.copy_button = button("Сілтемені көшіру", self.copy_url)
        info.addWidget(self.copy_button)
        self.retry_button = button("Қайта жүктеу", self._load_selection)
        self.retry_button.hide()
        info.addWidget(self.retry_button)
        info.addStretch()
        body.addLayout(info, 1)
        self.status = label("", "muted", True)
        self.status.hide()
        shell.addWidget(self.status)
        actions = QHBoxLayout()
        actions.addStretch()
        actions.addWidget(button("Жабу", self.accept))
        self.save_button = button("QR-кодты PNG сақтау", self.save_png, "primary")
        actions.addWidget(self.save_button)
        shell.addLayout(actions)
        self._show_asset(asset)
        self._show_code(url)
        if self.asset_selector is not None:
            self.asset_selector.currentIndexChanged.connect(self._load_selection)
        self.resize(630, 355)

    def _show_asset(self, asset):
        self.asset_id = asset.get("id")
        self.asset_number = asset["inventory_no"]
        self.setWindowTitle("Телефонмен ашу · " + self.asset_number)
        location = asset.get("location") or ""
        details = location if self.asset_selector is not None else " · ".join(filter(None, (self.asset_number, location)))
        self.asset_details.setText(details)

    def _show_code(self, url):
        import qrcode

        encoder = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4)
        encoder.add_data(url)
        encoder.make(fit=True)
        self.matrix = encoder.get_matrix()
        self.url = url
        self.preview.setPixmap(QPixmap.fromImage(self.code_image(max(3, 260 // len(self.matrix)))))
        self.address.setText(url)
        self.address.setCursorPosition(0)
        self.copy_button.setEnabled(True)
        self.save_button.setEnabled(True)
        self.retry_button.hide()
        self.status.hide()

    def _load_selection(self):
        asset_id = self.asset_selector.currentData()
        self._show_asset(self.assets_by_id[asset_id])
        try:
            self._show_code(self.link_for(asset_id))
        except Exception as exc:
            self.url = ""
            self.matrix = []
            self.preview.clear()
            self.address.clear()
            self.copy_button.setEnabled(False)
            self.save_button.setEnabled(False)
            self.retry_button.show()
            self._feedback(f"QR-код ашылмады. {exc}")

    def code_image(self, module_px=12):
        """Use whole, square modules and a four-module paper-white quiet zone."""
        side = len(self.matrix) * module_px
        image = QImage(side, side, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.white)
        image.setDotsPerMeterX(11811)
        image.setDotsPerMeterY(11811)
        painter = QPainter(image)
        try:
            for row, modules in enumerate(self.matrix):
                for column, dark in enumerate(modules):
                    if dark:
                        painter.fillRect(column * module_px, row * module_px, module_px, module_px, Qt.GlobalColor.black)
        finally:
            painter.end()
        return image

    def _feedback(self, message):
        self.status.setText(message)
        self.status.show()

    def copy_url(self):
        QApplication.clipboard().setText(self.url)
        self._feedback("Сілтеме көшірілді.")

    def save_png(self):
        name = re.sub(r"[^\w.-]+", "_", self.asset_number).strip(" .") or "asset"
        target, _ = QFileDialog.getSaveFileName(self, tr("QR-кодты сақтау"), f"QR-{name}.png", "PNG (*.png)")
        if not target:
            return
        path = Path(target)
        if path.suffix.lower() != ".png":
            path = Path(str(path) + ".png")
        file = QSaveFile(str(path))
        if not file.open(QIODevice.OpenModeFlag.WriteOnly):
            self._feedback("Сақтау қатесі. " + file.errorString())
            return
        if not self.code_image().save(file, "PNG"):
            file.cancelWriting()
            self._feedback("QR-кодты жазу мүмкін болмады.")
            return
        if not file.commit():
            self._feedback("Сақтау қатесі. " + file.errorString())
            return
        self._feedback(f"QR-код сақталды. {path.name}")
