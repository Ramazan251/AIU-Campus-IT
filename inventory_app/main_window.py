from __future__ import annotations

import csv
from datetime import datetime
from html import escape
import json
from pathlib import Path
import subprocess
import sys

from PySide6.QtCore import QSignalBlocker, Slot, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QTextDocument, QIcon
from PySide6.QtPrintSupport import QPrinter
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QFrame,
    QLabel,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QStackedWidget,
    QPushButton,
    QButtonGroup,
    QLineEdit,
    QComboBox,
    QDialog,
    QMessageBox,
    QMenu,
    QFileDialog,
    QTextEdit,
    QPlainTextEdit,
    QSpinBox,
    QDoubleSpinBox,
    QColorDialog,
    QCheckBox,
    QProgressBar,
    QHeaderView,
    QTabWidget,
)

from .widgets import (
    label,
    button,
    card,
    page,
    scroll_page,
    table,
    set_rows,
    DonutChart,
    BarChart,
    Worker,
    NumericItem,
    AnalysisPanels,
)
from .dialogs import AssetDialog, MoveAssetDialog, CATEGORIES, STATUSES
from .i18n import language_selector, tr, watch_language
from .i18n_choices import set_translated_choices
from .barcode_inventory import BarcodeInventoryWidget
from .barcode_labels import BarcodeLabelsDialog
from .themes import (
    PRESETS,
    DEFAULT,
    COLOR_LABELS,
    default_theme,
    saved_theme,
    validate_theme,
    stylesheet,
    contrast,
    foreground,
    blend,
)
from .ai_engine import AIEngine
from .decision import rank_assets
from .ai_explanation import prediction_html, ranking_html
from .inventory_service import read_scan_csv, reconcile_assets
from .campus_widgets import CampusMedia, CampusBanner, CampusPhoto, UniversityLogo
from .color_palette import ColorSwatchButton, ColorPaletteDialog, ThemePreview, clean_recent


def money(value):
    value = float(value)
    return (f"{value:,.0f}" if value.is_integer() else f"{value:,.2f}").replace(
        ",", " "
    )


class MainWindow(QMainWindow):
    ASSET_DETAIL_LABEL = "Толық мәлімет"
    PAGE_NAMES = [
        "Кампус шолуы",
        "Жабдықтар",
        "Түгендеу",
        "ЖИ талдауы",
        "Шешім қабылдау",
        "Есептер",
        "Дизайн",
        "Жоба туралы",
    ]
    PAGE_HINTS = [
        "AIU Campus IT · Кампус жабдықтарын басқару кеңістігі.",
        "Тізілімді іздеу, сүзу және мәліметтерді өзгерту.",
        "Жиналған деректерді тізіліммен автоматты салыстыру.",
        "Оқытылған модель жабдықты бағалап, ұсынысының себебін көрсетеді.",
        "TOPSIS әдісі арқылы жаңарту кезегін және бюджет жоспарын салыстыру.",
        "Нәтижелер, өзгерістер тарихы және экспорт.",
        "Түстерді, қаріп өлшемін және анимацияны реттеңіз.",
        "Астана халықаралық университетінің оқу жобасы.",
    ]

    def __init__(self, db, project_dir):
        super().__init__()
        self.db = db
        self.project_dir = Path(project_dir)
        self.setWindowTitle("AIU Campus IT v2.1 • Штрихкодпен есепке алу")
        self.resize(1420, 890)
        self.setMinimumSize(1100, 730)
        self.workers = []
        self.ai_results = []
        self.decision_result = None
        self.scan_result = None
        self.last_scenarios = []
        self.data_revision = 0
        self.campus_media = CampusMedia(self.project_dir)
        self.campus_visuals = []
        self.setWindowIcon(QIcon(str(self.campus_media.path("logo"))))
        self.theme = saved_theme(db)
        self.engine = AIEngine(self.project_dir / "models" / "maintenance_tree.json")
        self._build_shell()
        self._build_dashboard()
        self._build_assets()
        self._build_inventory()
        self._build_ai()
        self._build_decisions()
        self._build_reports()
        self._build_settings()
        self._build_about()
        self.apply_theme(self.theme, persist=False)
        self.refresh_data()
        self.navigate(0)
        watch_language(self, self._translate_result_details)

    def _translate_result_details(self):
        if self.statusBar().currentMessage() and hasattr(self, "_notification"):
            self.notify(self._notification)
        self.ai_selection()
        if self.decision_result and not self.decision_result.get("ranking"):
            self.decision_detail.setHtml(ranking_html(self.decision_result, translate=tr))
        else:
            self.decision_selection()
        if self.stack.currentIndex() == 5:
            self.refresh_reports()

    def _build_shell(self):
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(17, 17, 17, 9)
        outer.setSpacing(20)
        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(232)
        nav = QVBoxLayout(side)
        nav.setContentsMargins(16, 17, 16, 18)
        nav.setSpacing(6)
        self.university_logo = UniversityLogo(self.campus_media.path("logo"))
        nav.addWidget(self.university_logo)
        nav.addSpacing(9)
        nav.addWidget(label("CAMPUS IT", "campusBrand"))
        nav.addWidget(label("Кампус техникасын басқару", "caption"))
        nav.addSpacing(19)
        nav.addWidget(label("ЖҰМЫС КЕҢІСТІГІ", "caption"))
        nav.addSpacing(7)
        self.nav_buttons = []
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        for i, name in enumerate(self.PAGE_NAMES):
            b = button(name, lambda checked=False, n=i: self.navigate(n), "nav")
            b.setCheckable(True)
            self.nav_group.addButton(b, i)
            nav.addWidget(b)
            self.nav_buttons.append(b)
        nav.addStretch()
        nav.addWidget(label("АСТАНА ХАЛЫҚАРАЛЫҚ\nУНИВЕРСИТЕТІ", "caption", True))
        nav.addSpacing(5)
        nav.addWidget(label("Муса Рамазан · Ораз Дарын", "caption", True))
        nav.addSpacing(8)
        nav.addWidget(
            label(
                "Оқу жобасы · Жергілікті база\nИнтернетсіз ЖИ талдауы", "caption", True
            )
        )
        outer.addWidget(side)
        right = QVBoxLayout()
        right.setSpacing(13)
        outer.addLayout(right, 1)
        top = QHBoxLayout()
        left = QVBoxLayout()
        left.setSpacing(3)
        self.page_title = label("", "title")
        self.page_hint = label("", "muted", True)
        left.addWidget(self.page_title)
        left.addWidget(self.page_hint)
        top.addLayout(left, 1)
        self.theme_chip = button("Дизайн", lambda: self.navigate(6))
        top.addWidget(self.theme_chip)
        right.addLayout(top)
        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)
        self.busy = QProgressBar()
        self.busy.setRange(0, 0)
        self.busy.setMaximumHeight(7)
        self.busy.hide()
        right.addWidget(self.busy)
        self.statusBar().showMessage(
            "Дайын. Барлық мәлімет SQLite базасында сақталады."
        )

    def _add_page(self, content, scroll=True):
        self.stack.addWidget(scroll_page(content) if scroll else content)

    def navigate(self, index):
        self.stack.setCurrentIndex(index)
        self.nav_buttons[index].setChecked(True)
        self.page_title.setText(self.PAGE_NAMES[index])
        self.page_hint.setText(self.PAGE_HINTS[index])
        if index == 5:
            self.refresh_reports()
        if index == 2:
            self.barcode_inventory.refresh_locations()

    def notify(self, text):
        self._notification = text
        self.statusBar().showMessage(tr(text), 14000)

    def error(self, exc):
        QMessageBox.warning(self, "Тексеріңіз", str(exc))

    def run_task(self, fn, callback, message):
        if self.workers:
            self.notify("Алдыңғы әрекет әлі орындалып жатыр.")
            return
        self.busy.show()
        self.notify(message)
        self._task_callback = callback
        self._task_value = None
        self._task_problem = None
        worker = Worker(fn, self)
        self.workers.append(worker)
        # Explicit queued QObject slots: all UI work stays on the GUI thread.
        worker.result.connect(self._task_result, Qt.ConnectionType.QueuedConnection)
        worker.failed.connect(self._task_failed, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(self._task_finished, Qt.ConnectionType.QueuedConnection)
        worker.start()

    @Slot(object)
    def _task_result(self, value):
        self._task_value = value

    @Slot(str)
    def _task_failed(self, text):
        self._task_problem = text

    @Slot()
    def _task_finished(self):
        worker = self.sender()
        if worker in self.workers:
            self.workers.remove(worker)
        self.busy.hide()
        callback, value, problem = self._task_callback, self._task_value, self._task_problem
        self._task_callback = self._task_value = self._task_problem = None
        if worker is not None:
            worker.deleteLater()
        try:
            if problem:
                self.error(problem)
            else:
                callback(value)
        except Exception as exc:
            self.error(exc)

    def _build_dashboard(self):
        content, layout = page()
        self.campus_banner = CampusBanner(
            self.campus_media.path("hero"), self.add_asset, lambda: self.navigate(7)
        )
        self.campus_visuals.append(self.campus_banner)
        layout.addWidget(self.campus_banner)
        metrics = QHBoxLayout()
        metrics.setSpacing(13)
        self.metric_labels = {}
        self.metric_frames = {}
        for key, title in [
            ("total", "Барлық жабдық"),
            ("active", "Қолданыста"),
            ("repair", "Жөндеуде"),
            ("stock", "Қоймада"),
        ]:
            box, bl = card()
            bl.setContentsMargins(17, 10, 17, 11)
            bl.setSpacing(3)
            bl.addWidget(label(title, "muted"))
            v = label("0", "metric")
            bl.addWidget(v)
            self.metric_labels[key] = v
            self.metric_frames[key] = box
            metrics.addWidget(box)
        layout.addLayout(metrics)
        row = QHBoxLayout()
        row.setSpacing(15)
        chartbox, cl = card("Жабдық санаттары")
        self.donut = DonutChart()
        cl.addWidget(self.donut)
        row.addWidget(chartbox, 1)
        attentionbox, al = card("Назар аудару")
        self.attention = QTextEdit()
        self.attention.setReadOnly(True)
        self.attention.setMinimumHeight(135)
        al.addWidget(self.attention)
        al.addWidget(
            button("ЖИ арқылы толық талдау", lambda: self.navigate(3), "primary")
        )
        row.addWidget(attentionbox, 1)
        layout.addLayout(row)
        campus_row = QHBoxLayout()
        campus_row.setSpacing(15)
        photo_box, photo_layout = card()
        photo_layout.setContentsMargins(0, 0, 0, 0)
        supporting = CampusPhoto(
            self.campus_media.path("secondary"), 145, "AIU · Оқу кеңістігі"
        )
        self.campus_visuals.append(supporting)
        photo_layout.addWidget(supporting)
        campus_row.addWidget(photo_box, 1)
        note, nt = card("Кампусқа арналған жұмыс кеңістігі")
        nt.addWidget(
            label(
                "Зертханалар, кітапхана және оқу аудиторияларындағы IT-жабдықтарды бір жерден басқарыңыз.",
                wrap=True,
            )
        )
        nt.addWidget(
            label(
                "Бастапқы 18 жазба — оқу мысалы. Бөлімдер мен кабинеттер нақты мүлік есебін білдірмейді.",
                "caption",
                True,
            )
        )
        quick = QHBoxLayout()
        quick.addWidget(button("Тізілімді ашу", lambda: self.navigate(1)))
        quick.addWidget(button("Түгендеуді бастау", lambda: self.navigate(2)))
        quick.addWidget(button("Жаңарту жоспары", lambda: self.navigate(4)))
        nt.addLayout(quick)
        campus_row.addWidget(note, 2)
        layout.addLayout(campus_row)
        layout.addStretch()
        self._add_page(content)

    def _build_assets(self):
        content, layout = page()
        scan_row = QHBoxLayout()
        self.barcode_lookup = QLineEdit()
        self.barcode_lookup.setObjectName("barcode_lookup")
        self.barcode_lookup.setMaxLength(512)
        self.barcode_lookup.setPlaceholderText(
            "Штрихкодты оқыңыз немесе жазыңыз → Enter"
        )
        self.barcode_lookup.returnPressed.connect(self.find_barcode)
        scan_row.addWidget(self.barcode_lookup, 1)
        scan_row.addWidget(button("Кодпен табу", self.find_barcode, "primary"))
        scan_row.addWidget(button("Штрихкодпен түгендеу", lambda: self.navigate(2)))
        layout.addLayout(scan_row)
        self.barcode_feedback = label("", "muted", True)
        self.barcode_feedback.hide()
        layout.addWidget(self.barcode_feedback)
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(
            "Атауы, штрихкод, INV, сериялық нөмірі, бөлім..."
        )
        self.search.textChanged.connect(self.refresh_assets)
        filters.addWidget(self.search, 1)
        self.category_filter = QComboBox()
        set_translated_choices(self.category_filter, ["Барлық санат", *CATEGORIES])
        self.category_filter.currentIndexChanged.connect(self.refresh_assets)
        filters.addWidget(self.category_filter)
        self.status_filter = QComboBox()
        set_translated_choices(self.status_filter, ["Барлық күй", *STATUSES])
        self.status_filter.currentIndexChanged.connect(self.refresh_assets)
        filters.addWidget(self.status_filter)
        filters.addWidget(button("Жабдық қосу", self.add_asset, "primary"))
        layout.addLayout(filters)
        self.assets_table = table(
            [
                "INV нөмірі",
                "Штрихкод",
                "Жабдық атауы",
                "Санат",
                "Бөлім",
                "Күйі",
                "Орналасуы",
                "Жағдайы /100",
                "Ауыстыру, ₸",
            ], translated_columns=(3, 5)
        )
        self.assets_table.setMinimumHeight(280)
        self.assets_table.doubleClicked.connect(lambda _: self.edit_asset())
        layout.addWidget(self.assets_table, 1)
        controls = QHBoxLayout()
        self.asset_toolbar = controls
        self.asset_detail_button = button(self.ASSET_DETAIL_LABEL, self.asset_details)
        self.asset_detail_button.setProperty("glyph", "passport")
        self.asset_edit_button = button("Өңдеу", self.edit_asset)
        controls.addWidget(self.asset_detail_button)
        controls.addWidget(self.asset_edit_button)
        more_button = button("Қосымша")
        more_menu = QMenu(more_button)
        self.asset_selection_actions = [
            more_menu.addAction("Ұқсасын қосу", self.duplicate_asset),
            more_menu.addAction("Жабдықты өткізу", self.move_asset),
            more_menu.addAction("Жабдық тарихы", self.asset_history),
            more_menu.addAction("Жапсырма шығару", self.selected_label),
        ]
        self.list_labels_action = more_menu.addAction("Тізім жапсырмалары", self.filtered_labels)
        more_menu.addSeparator()
        self.asset_selection_actions.append(more_menu.addAction("Жабдықты жою…", self.delete_asset))
        more_button.setMenu(more_menu)
        controls.addWidget(more_button)
        controls.addStretch()
        csv_button = button("CSV")
        csv_button.setAccessibleName("CSV импорт және экспорт")
        csv_menu = QMenu(csv_button)
        csv_menu.addAction("CSV импорт", self.import_csv)
        csv_menu.addAction("CSV экспорт", self.export_csv)
        csv_button.setMenu(csv_menu)
        controls.addWidget(csv_button)
        layout.addLayout(controls)
        self.asset_count = label("", "muted")
        layout.addWidget(self.asset_count)
        self.assets_table.itemSelectionChanged.connect(self.update_asset_actions)
        self._add_page(content)

    def update_asset_actions(self):
        selected = self.selected_asset_id() is not None
        self.asset_detail_button.setEnabled(selected)
        self.asset_edit_button.setEnabled(selected)
        for action in self.asset_selection_actions:
            action.setEnabled(selected)
        self.list_labels_action.setEnabled(self.assets_table.rowCount() > 0)

    def selected_asset_id(self):
        if not self.assets_table.selectionModel().hasSelection():
            return None
        row = self.assets_table.currentRow()
        return (
            self.assets_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
            if row >= 0 and self.assets_table.item(row, 0)
            else None
        )

    def refresh_assets(self, *args):
        if not hasattr(self, "assets_table"):
            return
        rows = self.db.list_assets(
            self.search.text(),
            (
                self.category_filter.currentData()
                if self.category_filter.currentIndex() > 0
                else ""
            ),
            (
                self.status_filter.currentData()
                if self.status_filter.currentIndex() > 0
                else ""
            ),
        )
        self.filtered_assets = rows
        data = [
            [
                a["inventory_no"],
                a["barcode"],
                a["name"],
                a["category"],
                a["department"],
                a["status"],
                a["location"],
                a["condition_score"],
                NumericItem(a["replacement_cost"], money(a["replacement_cost"])),
            ]
            for a in rows
        ]
        set_rows(self.assets_table, data, [a["id"] for a in rows])
        self.asset_count.setText(
            f"{len(rows)} жазба. Өңдеу үшін жолды екі рет басуға болады."
        )
        self.assets_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.Interactive
        )
        self.assets_table.setColumnWidth(2, max(220, self.assets_table.columnWidth(2)))

    def save_asset_data(self, data, asset_id=None):
        if asset_id is None:
            asset_id = self.db.add_asset(data)
        else:
            self.db.update_asset(asset_id, data)
        self.refresh_data()
        return asset_id

    def add_asset(self):
        dialog = AssetDialog(parent=self, barcode_supplier=self.db.next_barcode)
        while dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                self.save_asset_data(dialog.values())
                self.notify("Жаңа жабдық сақталды.")
                return
            except Exception as exc:
                dialog.error.setText(str(exc))

    def edit_asset(self):
        aid = self.selected_asset_id()
        if aid is None:
            self.notify("Алдымен кестеден жабдықты таңдаңыз.")
            return
        dialog = AssetDialog(
            self.db.get_asset(aid), self, barcode_supplier=self.db.next_barcode
        )
        while dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                self.save_asset_data(dialog.values(), aid)
                self.notify("Өзгерістер сақталды.")
                return
            except Exception as exc:
                dialog.error.setText(str(exc))

    def find_barcode(self):
        self.barcode_feedback.show()
        try:
            asset = self.db.find_asset_by_barcode(self.barcode_lookup.text())
        except ValueError as exc:
            self.barcode_feedback.setText(str(exc))
            self.assets_table.setCurrentCell(-1, -1)
            self.barcode_lookup.selectAll()
            return
        if asset is None:
            self.barcode_feedback.setText(
                "Бұл штрихкод тізілімде жоқ. Кодты тексеріңіз немесе жаңа жабдық тіркеңіз."
            )
            self.assets_table.setCurrentCell(-1, -1)
        else:
            self.category_filter.setCurrentIndex(0)
            self.status_filter.setCurrentIndex(0)
            self.search.setText(asset["barcode"])
            for row in range(self.assets_table.rowCount()):
                if (
                    self.assets_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
                    == asset["id"]
                ):
                    self.assets_table.selectRow(row)
                    self.assets_table.scrollToItem(self.assets_table.item(row, 0))
                    break
            self.barcode_feedback.setText(
                f"Табылды: {asset['name']} · {asset['inventory_no']} · {asset['location']} · {asset['owner']}"
            )
        self.barcode_lookup.setFocus()
        self.barcode_lookup.selectAll()
        return asset

    def duplicate_asset(self):
        aid = self.selected_asset_id()
        if aid is None:
            self.notify("Үлгі ретінде бір жабдықты таңдаңыз.")
            return
        source = self.db.get_asset(aid)
        template = {
            key: source[key]
            for key in (
                "name",
                "category",
                "department",
                "location",
                "purchase_price",
                "replacement_cost",
                "criticality",
            )
        }
        template.update(
            status="Қоймада",
            condition_score=100,
            purchase_date="",
            repairs_12m=0,
            downtime_hours=0,
        )
        dialog = AssetDialog(
            template, self, template=True, barcode_supplier=self.db.next_barcode
        )
        while dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                self.save_asset_data(dialog.values())
                self.notify("Сол модельдің жаңа данасы жеке нөмірлерімен тіркелді.")
                return
            except Exception as exc:
                dialog.error.setText(str(exc))

    def move_asset(self):
        aid = self.selected_asset_id()
        if aid is None:
            self.notify("Өткізілетін жабдықты таңдаңыз.")
            return
        dialog = MoveAssetDialog(self.db.get_asset(aid), self)
        while dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                self.db.move_asset(aid, **dialog.values())
                self.refresh_data()
                self.notify(
                    "Жабдықтың берілуі сақталды. Бұрынғы және жаңа мәліметтер тарихта бар."
                )
                return
            except Exception as exc:
                dialog.error.setText(str(exc))

    def selected_label(self):
        aid = self.selected_asset_id()
        if aid is None:
            self.notify("Жапсырма үшін жабдықты таңдаңыз.")
            return
        BarcodeLabelsDialog([self.db.get_asset(aid)], self).exec()

    def filtered_labels(self):
        assets = getattr(self, "filtered_assets", [])
        if not assets:
            self.notify("Кестеде жапсырма жасайтын жабдық жоқ.")
            return
        BarcodeLabelsDialog(assets, self).exec()

    def asset_history(self):
        aid = self.selected_asset_id()
        if aid is None:
            self.notify("Тарихын көру үшін жабдықты таңдаңыз.")
            return
        asset = self.db.get_asset(aid)
        titles = {
            "name": "Атауы",
            "inventory_no": "INV",
            "barcode": "Штрихкод",
            "serial_no": "Сериялық нөмір",
            "department": "Бөлім",
            "owner": "Жауапты тұлға",
            "location": "Орналасуы",
            "status": "Күйі",
            "condition_score": "Техникалық жағдайы",
            "category": "Санат",
            "purchase_date": "Сатып алу күні",
            "purchase_price": "Сатып алу бағасы, ₸",
            "replacement_cost": "Ауыстыру құны, ₸",
            "repairs_12m": "12 айдағы жөндеу саны",
            "downtime_hours": "Тоқтап тұру, сағат",
            "criticality": "Маңыздылық /5",
            "last_seen": "Соңғы тексеру",
            "notes": "Ескерту",
        }
        actions = {
            "add": "Тіркеу",
            "create": "Тіркеу",
            "update": "Өзгерту",
            "move": "Жабдықты өткізу",
            "scan_seen": "Түгендеуде оқылды",
            "import_add": "Импортпен тіркеу",
            "import_update": "Импортпен өзгерту",
            "seed": "Оқу үлгісі",
            "barcode_migration": "Штрихкод беру",
        }
        html = f"<h2>{escape(asset['name'])}</h2><p>{escape(asset['inventory_no'])} · {escape(asset['barcode'])}</p>"
        entries = self.db.asset_history(aid)
        for entry in entries:
            action = actions.get(entry.get("action"), entry.get("action", ""))
            html += f"<h3>{escape(tr(action))} · {escape(entry.get('created_at', ''))}</h3>"
            if entry.get("details"):
                html += f"<p>{escape(str(entry['details']))}</p>"
            before, after = entry.get("before") or {}, entry.get("after") or {}
            changes = [
                (key, before.get(key, "—"), after.get(key, "—"))
                for key in titles
                if before.get(key) != after.get(key)
            ]
            if changes:
                html += '<table border="1" cellpadding="6" cellspacing="0"><tr>' + "".join(
                    f"<th>{tr(caption)}</th>" for caption in ("Өріс", "Бұрын", "Қазір")) + "</tr>"
                html += "".join(
                    f"<tr><td>{escape(tr(titles[key]))}</td><td>{escape(str(old))}</td><td>{escape(str(new))}</td></tr>"
                    for key, old, new in changes
                )
                html += "</table>"
        if not entries:
            html += f"<p>{tr('Бұл жабдық бойынша журнал жазбасы жоқ.')}</p>"
        self.show_text("Жабдықтың тарихы", html, html=True)

    def delete_asset(self):
        aid = self.selected_asset_id()
        if aid is None:
            return
        a = self.db.get_asset(aid)
        answer = QMessageBox.question(
            self,
            "Жоюды растау",
            f"{a['inventory_no']} — {a['name']}\nОсы жазбаны жою керек пе?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            try:
                self.db.delete_asset(aid)
                self.refresh_data()
                self.notify("Жазба жойылды. Әрекет журналда сақталды.")
            except Exception as exc:
                self.error(exc)

    def show_text(self, title, text, html=False):
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        screen = self.screen() or QApplication.primaryScreen()
        available = screen.availableGeometry() if screen else None
        dialog.resize(min(1000, available.width()-60) if available else 900,
                      min(760, available.height()-80) if available else 650)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label(title, "section"))
        edit = QTextEdit()
        edit.setReadOnly(True)
        edit.setHtml(text) if html else edit.setPlainText(text)
        layout.addWidget(edit)
        layout.addWidget(button("Жабу", dialog.accept, "primary"))
        dialog.exec()

    def asset_details(self):
        aid = self.selected_asset_id()
        if aid is None:
            return
        a = self.db.get_asset(aid)
        titles = {
            "inventory_no": "Инвентарлық нөмір",
            "barcode": "Штрихкод",
            "name": "Жабдық атауы",
            "category": "Санат",
            "serial_no": "Сериялық нөмір",
            "department": "Бөлім",
            "owner": "Жауапты тұлға",
            "location": "Орналасуы",
            "status": "Күйі",
            "purchase_date": "Сатып алу күні",
            "purchase_price": "Сатып алу бағасы, ₸",
            "replacement_cost": "Ауыстыру құны, ₸",
            "condition_score": "Техникалық жағдайы /100",
            "repairs_12m": "12 айдағы жөндеу саны",
            "downtime_hours": "Тоқтап тұру, сағат",
            "criticality": "Маңыздылық /5",
            "notes": "Ескерту",
            "last_seen": "Соңғы тексеру",
        }
        lines = [
            f"{title}: {a.get(key) if a.get(key) not in ('', None) else '—'}"
            for key, title in titles.items()
        ]
        pred = self.engine.predict(a)
        lines += [
            "",
            "ЖИ ұсынысы: " + pred["label"],
            pred["explanation"],
            pred["warning"],
        ]
        self.show_text(a["name"], "\n".join(lines))

    def import_csv(self):
        name, _ = QFileDialog.getOpenFileName(
            self, tr("Тізілімді импорттау"), str(self.project_dir / "data"), "CSV (*.csv)"
        )
        if not name:
            return
        answer = QMessageBox.question(
            self,
            "CSV импорт",
            "Бірдей INV нөмірі бар жазбалар жаңартылады. Алдымен резервтік көшірме жасап алған жөн. Жалғастыру керек пе?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            counts = self.db.import_assets_csv(name)
            self.refresh_data()
            self.notify(
                f"Импорт: қосылды {counts.get('added',0)}, жаңартылды {counts.get('updated',0)}."
            )
        except Exception as exc:
            self.error(exc)

    def export_csv(self):
        name, _ = QFileDialog.getSaveFileName(
            self, tr("CSV экспорт"), "inventory_export.csv", "CSV (*.csv)"
        )
        if name:
            try:
                self.db.export_assets_csv(name)
                self.notify("CSV файлы сақталды. Excel арқылы ашуға болады.")
            except Exception as exc:
                self.error(exc)

    def _build_inventory(self):
        content, layout = page()
        intro, il = card("Автоматты салыстыру")
        il.addWidget(
            label(
                "Коллектор немесе CSV файлы нақты байқалған жабдықтарды береді. Қолданба оларды штрихкод, инвентарлық және сериялық нөмірлер бойынша базамен салыстырады.",
                wrap=True,
            )
        )
        il.addWidget(
            label(
                "«Бақыланбады» жабдық жоғалды дегенді білдірмейді. Бұл тек осы тексерісте оның дерегі түспегенін көрсетеді.",
                "warning",
                True,
            )
        )
        layout.addWidget(intro)
        actions = QHBoxLayout()
        actions.addWidget(button("CSV бойынша тексеру", self.choose_scan, "primary"))
        actions.addWidget(button("Осы компьютерді жинау", self.collect_local))
        actions.addWidget(
            button(
                "Оқу үлгісін тексеру",
                lambda: self.perform_scan(
                    self.project_dir / "data" / "inventory_sample.csv"
                ),
            )
        )
        layout.addLayout(actions)
        self.scan_summary = label("Тексеру файлын таңдаңыз.", "section", True)
        layout.addWidget(self.scan_summary)
        self.scan_table = table(
            [
                "Нәтиже",
                "INV нөмірі",
                "Жабдық",
                "Базадағы орын",
                "Байқалған орын",
                "Түсіндірме",
            ], translated_columns=(0,)
        )
        self.scan_table.setMinimumHeight(320)
        layout.addWidget(self.scan_table)
        self.scan_warnings = label("", "warning", True)
        layout.addWidget(self.scan_warnings)
        self.scan_history = label("", "muted", True)
        layout.addWidget(self.scan_history)
        layout.addStretch()
        self.inventory_tabs = QTabWidget()
        self.barcode_inventory = BarcodeInventoryWidget(self.db, self)
        self.barcode_inventory.saved.connect(self.barcode_scan_saved)
        self.inventory_tabs.addTab(
            scroll_page(self.barcode_inventory), "Штрихкодпен түгендеу"
        )
        self.inventory_tabs.addTab(scroll_page(content), "CSV және компьютер")
        self._add_page(self.inventory_tabs, False)

    def barcode_scan_saved(self, result):
        self.scan_result = result
        self.refresh_data()
        self.notify("Штрихкодпен түгендеу нәтижесі сақталды.")

    def choose_scan(self):
        name, _ = QFileDialog.getOpenFileName(
            self, tr("Түгендеу деректері"), str(self.project_dir / "data"), "CSV (*.csv)"
        )
        if name:
            self.perform_scan(Path(name))

    def perform_scan(self, path):
        try:
            observations = read_scan_csv(path)
            result = reconcile_assets(self.db.list_assets(), observations)
            self.db.record_scan(str(Path(path).name), result)
            self.scan_result = result
            rows = []
            for group, title in [
                ("matched", "Сәйкес"),
                ("changed", "Өзгерген"),
                ("missing", "Бақыланбады"),
                ("unknown", "Сәйкестенбеді"),
            ]:
                for item in result.get(group, []):
                    rows.append(
                        [
                            title,
                            item.get("inventory_no", ""),
                            item.get("name", ""),
                            item.get("expected_location", ""),
                            item.get("observed_location", ""),
                            item.get("details", ""),
                        ]
                    )
            set_rows(self.scan_table, rows)
            self.scan_summary.setText(
                "  ·  ".join(
                    f"{title}: {len(result.get(key,[]))}"
                    for key, title in [
                        ("matched", "Сәйкес"),
                        ("changed", "Өзгерген"),
                        ("missing", "Бақыланбады"),
                        ("unknown", "Тексеру қажет"),
                    ]
                )
            )
            self.scan_warnings.setText("\n".join(map(str, result.get("warnings", []))))
            history = self.db.list_scans(3)
            self.scan_history.setText(
                "Соңғы тексерістер: "
                + "; ".join(
                    f"{s.get('source','')} ({s.get('created_at','')})" for s in history
                )
            )
            self.notify("Түгендеу аяқталды. Нәтиже базада сақталды.")
            self.refresh_reports()
        except Exception as exc:
            self.error(exc)

    def collect_local(self):
        output = self.project_dir / "data" / "local_scan.csv"

        def collect():
            proc = subprocess.run(
                [
                    sys.executable,
                    str(self.project_dir / "tools" / "collect_device.py"),
                    "--output",
                    str(output),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                cwd=self.project_dir,
            )
            if proc.returncode:
                raise RuntimeError(proc.stderr or proc.stdout or "Коллектор қатесі")
            return output

        self.run_task(
            collect, self.perform_scan, "Осы компьютер туралы мәлімет жиналып жатыр..."
        )

    def _build_ai(self):
        content, layout = page()
        intro, il = card("ЖИ шешімі неден шығады?")
        il.addWidget(
            label(
                "1. Жабдықты талдаңыз  →  2. Жолды таңдаңыз  →  3. Көрсеткіштер мен шешім шарттарын тексеріңіз.",
                wrap=True,
            )
        )
        il.addWidget(
            label(
                "Модель синтетикалық оқу деректерімен оқытылған. Ұсынысты жауапты маман тексереді; ұпай ақау ықтималдығы емес.",
                "warning",
                True,
            )
        )
        layout.addWidget(intro)
        actions = QHBoxLayout()
        self.ai_run_button = button(
            "Жабдықтарды талдау", self.run_ai, "primary"
        )
        actions.addWidget(self.ai_run_button)
        actions.addWidget(button("Оқу мысалдарын тексеру", self.run_scenarios))
        actions.addStretch()
        layout.addLayout(actions)
        self.ai_status = label("Талдауды бастау үшін батырманы басыңыз.", "muted", True)
        layout.addWidget(self.ai_status)
        self.ai_table = table(
            ["INV нөмірі", "Жабдық", "ЖИ ұсынысы", "Ұпай /100", "Жапырақтағы үлес"], translated_columns=(2,)
        )
        # Identity and training support are shown in the evidence panel, leaving
        # the list readable alongside it on a laptop.
        self.ai_table.setColumnHidden(0, True)
        self.ai_table.setColumnHidden(4, True)
        self.ai_table.horizontalHeader().setStretchLastSection(False)
        self.ai_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.ai_table.setMinimumHeight(210)
        self.ai_table.setAccessibleName("ЖИ ұсыныстары. Түсіндірмесін көру үшін жабдықты таңдаңыз.")
        self.ai_table.itemSelectionChanged.connect(self.ai_selection)
        self.ai_panels = AnalysisPanels()
        self.ai_panels.addWidget(self.ai_table)
        self.ai_table.horizontalHeader().setSortIndicator(
            3, Qt.SortOrder.DescendingOrder
        )
        self.ai_detail = QTextEdit()
        self.ai_detail.setReadOnly(True)
        self.ai_detail.setMinimumHeight(240)
        self.ai_detail.setAccessibleName("ЖИ шешімінің негіздемесі")
        self.ai_detail.setPlaceholderText(
            "Жолды таңдасаңыз, модельдің нақты шешім жолы мен кіріс мәндері көрсетіледі."
        )
        detail, dl = card()
        detail_header = QHBoxLayout()
        detail_header.addWidget(label("Шешімнің негіздемесі", "section", True), 1)
        self.ai_expand_button = button("Толық ашу", self.open_ai_explanation)
        self.ai_expand_button.setEnabled(False)
        detail_header.addWidget(self.ai_expand_button)
        dl.addLayout(detail_header)
        dl.addWidget(self.ai_detail, 1)
        self.ai_panels.addWidget(detail)
        self.ai_panels.setSizes([500, 560])
        layout.addWidget(self.ai_panels, 1)
        self._add_page(content)

    def run_ai(self):
        assets = self.db.list_assets()
        revision = self.data_revision
        self.run_task(
            lambda: self.engine.predict_many(assets),
            lambda result: self.apply_current_result(revision, self.render_ai, result),
            "ЖИ базадағы мәліметтерді талдап жатыр...",
        )

    def apply_current_result(self, revision, callback, result):
        if revision != self.data_revision:
            self.notify(
                "Талдау кезінде деректер өзгерді. Нәтижені жаңарту үшін қайта есептеңіз."
            )
            return
        callback(result)

    def render_ai(self, results):
        self.ai_results = sorted(
            results, key=lambda r: r["priority_score"], reverse=True
        )
        rows = [
            [
                r["inventory_no"],
                r["name"],
                r["label"],
                round(r["priority_score"], 1),
                f"{r['confidence']*100:.1f}%",
            ]
            for r in self.ai_results
        ]
        set_rows(self.ai_table, rows, [r.get("id") for r in self.ai_results])
        self.ai_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        self.ai_table.setColumnWidth(1, 170)
        self.ai_status.setText(
            f"{len(results)} жабдық талданды · {datetime.now():%d.%m.%Y %H:%M}. Жолды таңдаңыз — негіздемесі қасында көрсетіледі."
            if results else "Талдауға жарамды жабдық жоқ. Жабдық қосыңыз немесе есептен шығарылған күйін тексеріңіз."
        )
        self.ai_expand_button.setEnabled(bool(results))
        self.notify("ЖИ талдауы дайын. Жолды таңдап, түсіндірмесін қараңыз.")
        self.ai_selection()

    def ai_selection(self):
        row = self.ai_table.currentRow()
        if row < 0 or not self.ai_table.item(row, 0):
            self.ai_detail.clear()
            self.ai_expand_button.setEnabled(False)
            return
        aid = self.ai_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        r = next((r for r in self.ai_results if r.get("id") == aid), None)
        if not r:
            return
        self.ai_detail.setHtml(prediction_html(r, translate=tr))
        self.ai_expand_button.setEnabled(True)

    def open_ai_explanation(self):
        if self.ai_detail.toPlainText().strip():
            self.show_text("ЖИ шешімінің толық негіздемесі", self.ai_detail.toHtml(), html=True)

    def run_scenarios(self):
        self.run_task(
            self.engine.run_scenarios,
            self.display_scenarios,
            "Үш тәуелсіз оқу деректер жиыны тексеріліп жатыр...",
        )

    def display_scenarios(self, results):
        self.last_scenarios = results
        lines = []
        for r in results:
            lines.append(
                f"{tr(r['label'])}\n{tr('Күтілгені')}: {r['expected']}\n{tr('Алынғаны')}: {r['predicted']}\n"
                f"{tr('Нәтиже')}: {tr('ӨТТІ' if r['passed'] else 'АЙЫРМА БАР')}\n{tr(r['detail'])}\n"
            )
        self.show_text(
            "ЖИ моделі • үш деректер жиыны",
            "\n".join(lines)
            + "\n" + tr("Сценарийлер синтетикалық. Бұл тексеріс нақты ұйымдағы тиімділікті дәлелдемейді."),
        )

    def _build_decisions(self):
        content, layout = page()
        box, bl = card("Жаңарту басымдығын салыстыру")
        bl.addWidget(
            label(
                "Әр жабдық жеке балама ретінде қаралады. ЖИ бағасы, тоқтау уақыты, жөндеу саны, маңыздылығы және ауыстыру бағасы TOPSIS әдісімен салыстырылады.",
                wrap=True,
            )
        )
        grid = QGridLayout()
        self.weight_inputs = {}
        criteria = [
            ("ai_priority", "ЖИ басымдығы", 35),
            ("downtime_hours", "Тоқтау уақыты", 20),
            ("repairs_12m", "Жөндеу саны", 15),
            ("criticality", "Маңыздылығы", 20),
            ("replacement_cost", "Ауыстыру бағасы", 10),
        ]
        for i, (key, title, default) in enumerate(criteria):
            grid.addWidget(label(title, "muted"), 0, i)
            spin = QSpinBox()
            spin.setRange(0, 100)
            spin.setSuffix(" %")
            spin.setValue(default)
            self.weight_inputs[key] = spin
            grid.addWidget(spin, 1, i)
        bl.addLayout(grid)
        budgetrow = QHBoxLayout()
        self.use_budget = QCheckBox("Бюджет шектеуі")
        self.use_budget.setChecked(True)
        budgetrow.addWidget(self.use_budget)
        self.budget = QDoubleSpinBox()
        self.budget.setRange(0, 100_000_000)
        self.budget.setDecimals(0)
        self.budget.setGroupSeparatorShown(True)
        self.budget.setSingleStep(100000)
        self.budget.setValue(1000000)
        self.budget.setSuffix(" ₸")
        self.use_budget.toggled.connect(self.budget.setEnabled)
        budgetrow.addWidget(self.budget)
        budgetrow.addStretch()
        budgetrow.addWidget(
            button("Салыстыру және жоспар құру", self.calculate_decisions, "primary")
        )
        bl.addLayout(budgetrow)
        layout.addWidget(box)
        self.decision_summary = label(
            "Критерийлердің салмағын өзгертіп, нұсқаларды салыстырыңыз.",
            "section",
            True,
        )
        layout.addWidget(self.decision_summary)
        self.decision_table = table(
            [
                "Орын",
                "INV нөмірі",
                "Жабдық",
                "TOPSIS /1",
                "ЖИ /100",
                "Бағасы, ₸",
                "Бюджет жоспары",
            ], translated_columns=(6,)
        )
        self.decision_table.setMinimumHeight(290)
        self.decision_table.itemSelectionChanged.connect(self.decision_selection)
        layout.addWidget(self.decision_table)
        self.decision_detail = QTextEdit()
        self.decision_detail.setReadOnly(True)
        self.decision_detail.setMinimumHeight(280)
        self.decision_detail.setPlaceholderText("Жабдықты таңдаңыз: критерийлердің салмағы, есептеу және бюджетке кіру себебі көрсетіледі.")
        layout.addWidget(self.decision_detail)
        layout.addWidget(
            label(
                "Бюджет жоспары рейтинг ретімен қолжетімді жабдықтарды таңдайды. Ол барлық комбинацияны тексеретін жаһандық оңтайландыру емес. Бағасы енгізілмеген және есептен шығарылған активтер жоспарға кірмейді.",
                "warning",
                True,
            )
        )
        layout.addStretch()
        self._add_page(content)

    def calculate_decisions(self):
        assets = self.db.list_assets()
        weights = {k: w.value() for k, w in self.weight_inputs.items()}
        budget = self.budget.value() if self.use_budget.isChecked() else None
        if sum(weights.values()) == 0:
            self.error("Кемінде бір критерийдің салмағы нөлден үлкен болуы тиіс.")
            return
        revision = self.data_revision
        self.run_task(
            lambda: rank_assets(
                assets, self.engine.predict_many(assets), weights=weights, budget=budget
            ),
            lambda result: self.apply_current_result(
                revision, self.render_decisions, result
            ),
            "TOPSIS есептеуі орындалып жатыр...",
        )

    def render_decisions(self, result):
        self.decision_result = result
        ranking = result.get("ranking", [])
        rows = [
            [
                r["rank"],
                r["inventory_no"],
                r["name"],
                round(r["score"], 4),
                round(r["ai_priority"], 1),
                NumericItem(r["cost"], money(r["cost"])),
                "Жоспарда" if r["selected"] else "Кейін",
            ]
            for r in ranking
        ]
        set_rows(self.decision_table, rows, [r["id"] for r in ranking])
        self.decision_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.Stretch
        )
        first = ranking[0]["name"] if ranking else "Бағалауға жарамды жабдық жоқ"
        self.decision_summary.setText(
            f"Басым балама: {first}\nЖоспарға кірді: {len(result.get('selected',[]))} жабдық. Жалпы құны: {money(result.get('total_cost',0))} ₸"
        )
        self.notify("Есептеу аяқталды. Әр жолда есептің қадамдары бар.")
        self.decision_selection()
        if not ranking:
            self.decision_detail.setHtml(ranking_html(result, translate=tr))

    def decision_selection(self):
        row = self.decision_table.currentRow()
        if not self.decision_result or row < 0 or not self.decision_table.item(row, 0):
            self.decision_detail.clear()
            return
        aid = self.decision_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        r = next((r for r in self.decision_result["ranking"] if r["id"] == aid), None)
        if not r:
            return
        self.decision_detail.setHtml(ranking_html(self.decision_result, r, translate=tr))

    def _build_reports(self):
        content, layout = page()
        self.report_actions = QHBoxLayout()
        self.report_actions.addWidget(button("PDF сақтау", self.export_pdf, "primary"))
        self.report_actions.addWidget(button("Жабдықтар CSV", self.export_csv))
        self.report_backup_button = button("Резервтік көшірме")
        self.report_backup_menu = QMenu(self.report_backup_button)
        self.report_backup_menu.addAction("Деректер базасы (.db)", self.backup_db)
        self.report_backup_button.setMenu(self.report_backup_menu)
        self.report_actions.addWidget(self.report_backup_button)
        self.report_actions.addStretch()
        layout.addLayout(self.report_actions)
        row = QHBoxLayout()
        a, al = card("Санаттар бойынша")
        self.report_chart = BarChart()
        al.addWidget(self.report_chart)
        row.addWidget(a, 1)
        b, bl = card("Жиынтық")
        self.report_summary = QTextEdit()
        self.report_summary.setReadOnly(True)
        self.report_summary.setMinimumHeight(260)
        bl.addWidget(self.report_summary)
        row.addWidget(b, 1)
        layout.addLayout(row)
        auditbox, ab = card("Өзгерістер журналы")
        self.audit_table = table(["Уақыт", "Әрекет", "Актив ID", "Түсіндірме"], translated_columns=(1,))
        self.audit_table.setMinimumHeight(260)
        ab.addWidget(self.audit_table)
        layout.addWidget(auditbox)
        layout.addStretch()
        self._add_page(content)
        self.audit_table.horizontalHeader().setSortIndicator(
            0, Qt.SortOrder.DescendingOrder
        )

    def refresh_reports(self):
        if not hasattr(self, "report_chart"):
            return
        s = self.db.summary()
        self.report_chart.set_data(s["categories"], self.theme["colors"])
        statuses = (("Қолданыста", "active"), ("Жөндеуде", "repair"),
                    ("Қоймада", "stock"), ("Есептен шығарылған", "retired"))
        status_lines = "<br>".join(f"{tr(caption)}: {s[key]}" for caption, key in statuses)
        html = (f"<h3>{tr('{n} жабдық').format(n=s['total'])}</h3><p>{status_lines}</p>"
                f"<h3>{money(s['total_value'])} ₸</h3><p>{tr('Тіркелген сатып алу құны, барлық жазбалар бойынша.')}</p>"
                f"<p>{tr('Түгендеу сеанстары')}: {len(self.db.list_scans(10000))}</p>")
        self.report_summary.setHtml(html)
        actions = {
            "add": "Қосу",
            "update": "Өңдеу",
            "delete": "Жою",
            "create": "Қосу",
            "scan": "Түгендеу",
            "seen": "Байқалды",
            "seed": "Оқу деректері",
            "import_add": "Импортпен қосу",
            "import_update": "Импортпен жаңарту",
            "scan_seen": "Түгендеуде байқалды",
            "move": "Жабдықты өткізу",
            "barcode_migration": "Штрихкод беру",
        }
        logs = self.db.audit_log(100)
        rows = []
        for r in logs:
            details = r.get("details", r.get("description", ""))
            if not details:
                after = r.get("after") or {}
                before = r.get("before") or {}
                item = after or before
                details = (
                    str(item.get("inventory_no", "")) + " " + str(item.get("name", ""))
                    if isinstance(item, dict)
                    else ""
                )
            rows.append(
                [
                    r.get("created_at", r.get("timestamp", "")),
                    actions.get(r.get("action"), r.get("action", "")),
                    r.get("asset_id", ""),
                    details,
                ]
            )
        set_rows(self.audit_table, rows)

    def backup_db(self):
        name, _ = QFileDialog.getSaveFileName(
            self,
            tr("Базаның резервтік көшірмесі"),
            f"inventory_backup_{datetime.now():%Y%m%d_%H%M}.db",
            "SQLite (*.db)",
        )
        if name:
            try:
                self.db.backup(name)
                self.notify(
                    "Резервтік көшірме дайын. Оны --db параметрімен ашуға болады."
                )
            except Exception as exc:
                self.error(exc)

    def export_pdf(self):
        name, _ = QFileDialog.getSaveFileName(
            self, tr("Есепті PDF сақтау"), "inventory_report.pdf", "PDF (*.pdf)"
        )
        if not name:
            return
        try:
            self.write_pdf_report(Path(name))
            self.notify("PDF есеп сақталды.")
        except Exception as exc:
            self.error(exc)

    def write_pdf_report(self, path):
        assets = self.db.list_assets()
        s = self.db.summary()
        html = (f"<h1>AIU Campus IT • {tr('Жабдықтар есебі')}</h1><p>{tr('Астана халықаралық университетіне арналған оқу жобасы')}</p>"
                f"<p>{tr('Құрылған уақыты')}: {datetime.now():%d.%m.%Y %H:%M}</p>"
                f"<p>{tr('Барлық жабдық')}: {s['total']}. {tr('Қолданыста')}: {s['active']}. "
                f"{tr('Жөндеуде')}: {s['repair']}. {tr('Қоймада')}: {s['stock']}.</p>"
                f"<p>{tr('Сатып алу құны')}: {money(s['total_value'])} ₸.</p>")
        html += '<table border="1" cellspacing="0" cellpadding="5" width="100%"><tr>'
        html += "".join(f"<th>{tr(caption)}</th>" for caption in ("Нөмірі","Штрихкод","Жабдық","Бөлім","Күйі","Жағдайы")) + "</tr>"
        for a in assets:
            html += (
                "<tr>"
                + "".join(
                    f"<td>{escape(tr(a[k]) if k == 'status' else str(a[k]))}</td>"
                    for k in (
                        "inventory_no",
                        "barcode",
                        "name",
                        "department",
                        "status",
                        "condition_score",
                    )
                )
                + "</tr>"
            )
        html += "</table>"
        if self.ai_results:
            html += f"<h2>{tr('ЖИ талдауы')}</h2><p>{tr('Синтетикалық дерекпен оқытылған оқу моделі. Нақты істен шығу ықтималдығы емес.')}</p>"
            for r in self.ai_results[:8]:
                html += f"<p><b>{escape(r['inventory_no'])} {escape(r['name'])}</b>: {escape(tr(r['label']))}, {tr('басымдық')} {r['priority_score']:.1f}/100.</p>"
        if self.decision_result:
            html += f"<h2>{tr('TOPSIS бойынша жаңарту жоспары')}</h2>"
            html += f"<p>{tr('Құны')}: {money(self.decision_result['total_cost'])} ₸. {tr('Бұл рейтинг бойынша құрылған бюджет жоспары, жаһандық оңтайландыру емес.')}</p>"
            for r in self.decision_result.get("selected", []):
                html += f"<p>{r['rank']}. {escape(r['name'])}: {r['score']:.4f}, {money(r['cost'])} ₸.</p>"
        document = QTextDocument()
        document.setDefaultStyleSheet(
            'body{font-family:"DejaVu Sans","Segoe UI";font-size:10pt;color:#20384B;}h1{font-size:20pt;}h2{font-size:15pt;}th{background:#E4EDF3;}'
        )
        document.setHtml(html)
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(str(path))
        document.print_(printer)

    def _build_settings(self):
        content, layout = page()
        language_box, language_layout = card("Интерфейс тілі")
        self.language_combo = language_selector(language_box)
        language_layout.addWidget(self.language_combo, 0, Qt.AlignmentFlag.AlignLeft)
        top, tl = card("Түстерді өзіңіз таңдаңыз")
        tl.addWidget(label("Түс кодын жазудың қажеті жоқ: төмендегі түсті карточканы басып, палитрадан ұнаған реңкті таңдаңыз.", "muted", True))
        row = QHBoxLayout()
        self.preset_combo = QComboBox()
        set_translated_choices(self.preset_combo, list(PRESETS), self.theme["name"] if self.theme["name"] in PRESETS else DEFAULT)
        self.preset_combo.setPlaceholderText("Жеке түстер")
        self.preset_combo.setAccessibleName("Дайын үйлесім")
        row.addWidget(label("Дайын үйлесім"))
        row.addWidget(self.preset_combo, 1)
        self.font_spin = QSpinBox()
        self.font_spin.setRange(11, 18)
        self.font_spin.setValue(self.theme["font_size"])
        self.font_spin.setSuffix(" px")
        self.font_spin.setAccessibleName("Қаріп")
        row.addWidget(label("Қаріп"))
        row.addWidget(self.font_spin)
        tl.addLayout(row)
        name_row = QHBoxLayout()
        name_row.addWidget(label("Тақырып атауы"))
        self.theme_name = QLineEdit(self.theme["name"])
        self.theme_name.setMaxLength(60)
        self.theme_name.setAccessibleName("Тақырып атауы")
        name_row.addWidget(self.theme_name, 1)
        tl.addLayout(name_row)
        actions = QHBoxLayout()
        self.preview_colors_button = button("Алдын ала қолдану", lambda: self.use_editor_theme(False))
        self.save_colors_button = button("Қолдану және сақтау", lambda: self.use_editor_theme(True), "primary")
        self.restore_colors_button = button("Сақталғанын қайтару", self.restore_theme)
        actions.addWidget(self.preview_colors_button)
        actions.addWidget(self.save_colors_button)
        actions.addStretch()
        actions.addWidget(self.restore_colors_button)
        tl.addLayout(actions)
        self.palette_state = label("", "muted", True)
        tl.addWidget(self.palette_state)
        layout.addWidget(top)

        colorsbox, cl = card("Қай бөліктің түсін өзгертеміз?")
        color_row = QHBoxLayout()
        color_row.setSpacing(20)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        self.color_edits = {}
        self.color_buttons = {}
        # The old string fields remain available for JSON compatibility and
        # optional advanced editing, but are not the main controls any more.
        self.advanced_colors = QWidget()
        advanced_layout = QGridLayout(self.advanced_colors)
        advanced_layout.setContentsMargins(0, 8, 0, 8)
        for i, (key, title) in enumerate(COLOR_LABELS.items()):
            edit = QLineEdit(self.theme["colors"][key])
            edit.setMaxLength(7)
            edit.setMaximumWidth(120)
            edit.setObjectName("color_" + key)
            edit.setAccessibleName(title + " — қосымша түс коды")
            self.color_edits[key] = edit
            advanced_layout.addWidget(label(title), i // 2, (i % 2) * 2)
            advanced_layout.addWidget(edit, i // 2, (i % 2) * 2 + 1)
            btn = ColorSwatchButton(title, self.theme["colors"][key])
            btn.clicked.connect(lambda checked=False, k=key: self.choose_color(k))
            self.color_buttons[key] = btn
            grid.addWidget(btn, i // 2, i % 2)
            edit.textChanged.connect(lambda text, k=key: self.update_color_swatch(k, text))
        color_row.addLayout(grid, 3)
        preview_column = QVBoxLayout()
        preview_column.addWidget(label("АЛДЫН АЛА КӨРІНІС", "caption"))
        self.palette_preview = ThemePreview(self.theme)
        preview_column.addWidget(self.palette_preview)
        preview_column.addStretch()
        color_row.addLayout(preview_column, 2)
        cl.addLayout(color_row)
        self.contrast_label = label("", "muted", True)
        cl.addWidget(self.contrast_label)
        cl.addWidget(button("Мәтінді анық ету", self.auto_contrast), 0, Qt.AlignmentFlag.AlignLeft)
        self.advanced_colors_toggle = QCheckBox("Кодпен енгізу (қосымша, міндетті емес)")
        self.advanced_colors_toggle.toggled.connect(self.advanced_colors.setVisible)
        cl.addWidget(self.advanced_colors_toggle)
        cl.addWidget(self.advanced_colors)
        self.advanced_colors.hide()
        layout.addWidget(colorsbox)

        storage, sl = card("Тақырыпты сақтау және қайтару")
        r = QHBoxLayout()
        r.addWidget(button("Тақырыпты JSON сақтау", self.export_theme))
        r.addWidget(button("JSON тақырып ашу", self.import_theme))
        sl.addLayout(r)
        sl.addWidget(label("«Қолдану және сақтау» басылғаннан кейін түстер келесі ашқанда да сақталады. «Сақталғанын қайтару» сақталмаған өзгерістерді алып тастайды.", "muted", True))
        layout.addWidget(storage)
        layout.addWidget(language_box)
        layout.addStretch()
        self.preset_combo.currentIndexChanged.connect(self._select_design_preset)
        self.font_spin.valueChanged.connect(self.update_contrast)
        self.theme_name.textEdited.connect(self.update_contrast)
        self._add_page(content)
        self.fill_theme_editor(self.theme)
        self.palette_state.setText("Сақталған түстер. Түсті карточканы басып таңдаңыз.")

    def _select_design_preset(self, index):
        if index >= 0:
            theme = default_theme(self.preset_combo.itemData(index))
            theme["font_size"] = self.font_spin.value()
            self.fill_theme_editor(theme)

    def update_color_swatch(self, key, value):
        color = QColor(value)
        if len(value) == 7 and color.isValid():
            self.color_buttons[key].set_color(value)
        name = self.theme_name.text()
        if name in PRESETS and value.upper() != PRESETS[name][key]:
            self.theme_name.setText("Менің түстерім")
        self.update_contrast()

    def update_contrast(self, *args):
        if not hasattr(self, "contrast_label") or len(self.color_edits) != len(COLOR_LABELS):
            return
        try:
            theme = self.editor_theme()
            c = theme["colors"]
            index = self.preset_combo.findData(theme["name"]) if PRESETS.get(theme["name"]) == c else -1
            with QSignalBlocker(self.preset_combo):
                self.preset_combo.setCurrentIndex(index)
            self.preview_colors_button.setEnabled(True)
            self.save_colors_button.setEnabled(True)
            card_ratio = contrast(c["text"], c["card"])
            bg_ratio = contrast(c["text"], c["background"])
            muted_ratio = contrast(c["muted"], c["card"])
            if min(card_ratio, bg_ratio, muted_ratio) < 4.5:
                message = "Мәтін мен фон бір-біріне тым жақын. Басқа түс таңдаңыз немесе «Мәтінді анық ету» батырмасын басыңыз."
            else:
                message = "Мәтін мен фон жеткілікті ажыратылады."
            message += f"  Контраст: {card_ratio:.1f}:1 / {bg_ratio:.1f}:1 / {muted_ratio:.1f}:1"
            self.contrast_label.setText(message)
            if hasattr(self, "palette_preview"):
                self.palette_preview.set_theme(theme)
            if hasattr(self, "palette_state"):
                self.palette_state.setText("Алдын ала көрініс. Өзгерістерді сақтау үшін «Қолдану және сақтау» басыңыз.")
        except (ValueError, TypeError):
            with QSignalBlocker(self.preset_combo):
                self.preset_combo.setCurrentIndex(-1)
            self.preview_colors_button.setEnabled(False)
            self.save_colors_button.setEnabled(False)
            message = "Қосымша код өрісіндегі мән жарамсыз. Оны түзетіңіз немесе түсті карточкадан қайта таңдаңыз."
            self.contrast_label.setText(message)
            self.palette_state.setText(message)

    def choose_color(self, key):
        current = self.color_edits[key].text()
        if not current.startswith("#") or not QColor(current).isValid() or len(current) != 7:
            current = self.theme["colors"][key]
        dialog = ColorPaletteDialog(COLOR_LABELS[key], current,
                                    clean_recent(self.db.get_setting("recent_colors", [])), self)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                value = dialog.selected_color()
                self.color_edits[key].setText(value)
                recent = clean_recent([value] + clean_recent(self.db.get_setting("recent_colors", [])))
                self.db.set_setting("recent_colors", recent)
        finally:
            dialog.deleteLater()

    def editor_theme(self):
        return validate_theme(
            {
                "name": self.theme_name.text() or "Менің түстерім",
                "colors": {k: e.text() for k, e in self.color_edits.items()},
                "font_size": self.font_spin.value(),
            }
        )

    def fill_theme_editor(self, theme):
        theme = validate_theme(theme)
        self.theme_name.setText(theme["name"])
        with QSignalBlocker(self.font_spin):
            self.font_spin.setValue(theme["font_size"])
        for key, value in theme["colors"].items():
            with QSignalBlocker(self.color_edits[key]):
                self.color_edits[key].setText(value)
            self.color_buttons[key].set_color(value)
        self.update_contrast()

    def auto_contrast(self):
        try:
            c = self.editor_theme()["colors"]
            candidate = max(
                ["#172B38", "#FFFFFF"],
                key=lambda s: min(contrast(s, c["card"]), contrast(s, c["background"])),
            )
            self.color_edits["text"].setText(candidate)
            self.color_edits["muted"].setText(candidate)
            self.update_contrast()
        except Exception as exc:
            self.error(exc)

    def use_editor_theme(self, persist):
        try:
            self.apply_theme(self.editor_theme(), persist)
            if hasattr(self, "palette_state"):
                self.palette_state.setText("Түстер сақталды. Келесі ашқанда да осы көрініс болады." if persist else "Негізгі терезеге уақытша қолданылды. Сақтау үшін «Қолдану және сақтау» басыңыз.")
            self.notify(
                "Тақырып сақталды."
                if persist
                else "Алдын ала көрініс. Сақтау үшін «Қолдану және сақтау» батырмасын басыңыз."
            )
        except Exception as exc:
            self.error(exc)

    def window_stylesheet(self, theme):
        return stylesheet(theme)

    def apply_theme(self, theme, persist=True):
        self.theme = validate_theme(theme)
        sheet = self.window_stylesheet(self.theme)
        app = QApplication.instance()
        if app.styleSheet() != sheet:
            app.setStyleSheet(sheet)
        c = self.theme["colors"]
        if hasattr(self, "theme_chip"):
            self.theme_chip.setToolTip(tr(self.theme["name"]))
        if persist:
            self.db.set_setting("theme", self.theme)
        for key, col in [
            ("total", c["primary"]),
            ("active", c["success"]),
            ("repair", c["warning"]),
            ("stock", c["danger"]),
        ]:
            self.metric_frames[key].setStyleSheet(
                f"QFrame#card {{border-top:3px solid {col};background:{blend(col,c['card'],.07)};}}"
            )
        summary = self.db.summary()
        self._set_overview_asset_charts(summary)
        if hasattr(self, "report_chart"):
            self.report_chart.set_data(summary["categories"], c)
        for visual in self.campus_visuals:
            visual.set_colors(c)

    def restore_theme(self):
        stored = saved_theme(self.db)
        self.apply_theme(stored, False)
        self.fill_theme_editor(self.theme)
        if hasattr(self, "palette_state"):
            self.palette_state.setText("Сақталған түстер қайтарылды.")
        self.notify("Соңғы сақталған тақырып қайтарылды.")

    def export_theme(self):
        try:
            theme = self.editor_theme()
        except Exception as exc:
            self.error(exc)
            return
        name, _ = QFileDialog.getSaveFileName(
            self, tr("Тақырыпты сақтау"), "my_theme.json", "JSON (*.json)"
        )
        if name:
            try:
                Path(name).write_text(
                    json.dumps(theme, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                self.notify("Тақырып JSON файлына сақталды.")
            except Exception as exc:
                self.error(exc)

    def import_theme(self):
        name, _ = QFileDialog.getOpenFileName(
            self, tr("Тақырыпты ашу"), "", "JSON (*.json)"
        )
        if name:
            try:
                path = Path(name)
                if path.stat().st_size > 100000:
                    raise ValueError("Тақырып файлы тым үлкен.")
                theme = validate_theme(json.loads(path.read_text(encoding="utf-8-sig")))
                self.fill_theme_editor(theme)
                self.apply_theme(theme, False)
                self.notify(
                    "Тақырып ашылды. Ұнаса, «Қолдану және сақтау» батырмасын басыңыз."
                )
            except Exception as exc:
                self.error(exc)

    def _build_about(self):
        content, layout = page()
        title_box, title_layout = card("Астана халықаралық университеті")
        title_layout.addWidget(
            label(
                "AIU Campus IT · Кампустың IT-жабдықтарын басқаруға арналған оқу жобасы",
                "section",
                True,
            )
        )
        title_layout.addWidget(
            label(
                "Университеттің визуалдық стилі мен кампус суреттері қолданылды. Бастапқы жабдықтар мен кабинеттер — оқу сценарийінің мысалдары.",
                "muted",
                True,
            )
        )
        layout.addWidget(title_box)
        gallery = QHBoxLayout()
        gallery.setSpacing(15)
        for item in self.campus_media.gallery()[:3]:
            frame, column = card()
            column.setContentsMargins(12, 12, 12, 14)
            photo = CampusPhoto(
                self.campus_media.root / item["file"],
                185,
                focus=tuple(item.get("focus", [0.5, 0.5])),
            )
            self.campus_visuals.append(photo)
            column.addWidget(photo)
            column.addWidget(label(item.get("title", "AIU кампусы"), "section", True))
            column.addWidget(
                label(
                    item.get("caption", "Университет сайтындағы көрініс"),
                    "caption",
                    True,
                )
            )
            gallery.addWidget(frame, 1)
        layout.addLayout(gallery)
        box, bl = card("Жоба туралы")
        backend = "PostgreSQL" if getattr(self.db, "backend", "sqlite") == "postgresql" else "SQLite"
        bl.addWidget(label(f"Қолданылатын база · {backend}"))
        bl.addWidget(label("Жабдық күйін шешім ағашы бағалайды. TOPSIS әдісі жаңарту кезегін есептейді.", "muted", True))
        bl.addWidget(label("Орындағандар · Муса Рамазан және Ораз Дарын", "muted", True))
        layout.addWidget(box)
        row = QHBoxLayout()
        row.addWidget(
            button(
                "Жоба бумасын ашу",
                lambda: QDesktopServices.openUrl(
                    QUrl.fromLocalFile(str(self.project_dir))
                ),
            )
        )
        row.addWidget(
            button(
                "AIU ресми сайты",
                lambda: QDesktopServices.openUrl(QUrl("https://aiu.kz/?lang=kk")),
            )
        )
        row.addWidget(
            button(
                "README нұсқаулығы",
                lambda: QDesktopServices.openUrl(
                    QUrl.fromLocalFile(str(self.project_dir / "README_KZ.md"))
                ),
            )
        )
        layout.addLayout(row)
        layout.addStretch()
        self._add_page(content)

    def _set_overview_asset_charts(self, summary):
        self.donut.set_data(summary["categories"], self.theme["colors"])

    def refresh_data(self):
        self.data_revision += 1
        s = self.db.summary()
        for key, w in self.metric_labels.items():
            w.setText(str(s[key]))
        self._set_overview_asset_charts(s)
        assets = self.db.list_assets()
        attention = [
            a
            for a in assets
            if a["status"] == "Жөндеуде"
            or (a["condition_score"] < 65 and a["status"] != "Есептен шығарылған")
        ]
        self._show_attention(sorted(attention, key=lambda a: a["condition_score"]))
        self.refresh_assets()
        self.refresh_reports()
        if hasattr(self, "barcode_inventory"):
            self.barcode_inventory.refresh_locations()
        if hasattr(self, "ai_table"):
            self.ai_results = []
            set_rows(self.ai_table, [])
            self.ai_detail.clear()
            self.ai_status.setText("Деректер жаңарды. ЖИ талдауын іске қосыңыз.")
        if hasattr(self, "decision_table"):
            self.decision_result = None
            set_rows(self.decision_table, [])
            self.decision_detail.clear()
            self.decision_summary.setText(
                "Деректер жаңарды. Салыстыруды қайта іске қосыңыз."
            )

    def _show_attention(self, assets):
        html = "".join(
            f"<p><b>{escape(a['name'])}</b><br>{escape(a['inventory_no'])} · "
            f"{escape(a['status'])} · жағдайы {a['condition_score']}/100</p>"
            for a in assets[:5]
        )
        self.attention.setHtml(
            html or "<p>Ағымдағы өлшемдер бойынша назар аударуды қажет ететін жабдық жоқ.</p>"
        )

    def closeEvent(self, event):
        if self.workers:
            event.ignore()
            self.notify(
                "Орындалып жатқан әрекеттің аяқталуын күтіңіз, содан кейін терезені жабыңыз."
            )
            return
        if self.barcode_inventory.has_pending:
            answer = QMessageBox.question(
                self,
                "Сақталмаған түгендеу",
                "Оқылған штрихкодтар әлі сақталмады. Сақтамай шығу керек пе?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        event.accept()
