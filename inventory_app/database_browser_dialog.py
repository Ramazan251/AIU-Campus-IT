"""Read-only, paginated view of the application's database tables."""
from __future__ import annotations

import json
from math import ceil

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication, QAbstractItemView, QDialog, QHBoxLayout, QHeaderView,
    QListWidget, QListWidgetItem, QPlainTextEdit, QSplitter, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from .database_browser import DatabaseBrowser
from .i18n import language_selector, tr, watch_language
from .premium_widgets import icon
from .themes import blend, default_theme
from .widgets import button, label


class DatabaseBrowserDialog(QDialog):
    PAGE_SIZE = 100

    def __init__(self, db, parent=None, authorize=None, theme=None):
        super().__init__(parent)
        self.browser = DatabaseBrowser(db)
        self.authorize = authorize
        self.current_table = None
        self.offset = 0
        self.total = 0
        self._columns = []
        self._rows = []
        self._table_labels = {}
        colors = (theme or getattr(parent, 'theme', None) or default_theme())['colors']
        backend = 'PostgreSQL' if getattr(db, 'backend', '') == 'postgresql' else 'SQLite'
        self.setWindowTitle(f'{backend} · Деректер базасы')
        self.setObjectName('databaseBrowser')
        self.setSizeGripEnabled(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)
        heading = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(label('Деректер базасы', 'title'))
        titles.addWidget(label(getattr(db, 'connection_label', backend), 'muted', True))
        heading.addLayout(titles, 1)
        if parent is None:
            heading.addWidget(language_selector(self))
        access = label('Тек оқу', 'badge')
        access.setToolTip('Бұл терезеде жазбаларды көруге болады. Құпиясөздер мен растау кодтары жасырылған.')
        heading.addWidget(access, 0, Qt.AlignmentFlag.AlignVCenter)
        self.refresh_button = button('Жаңарту', self.refresh)
        self.refresh_button.setIcon(icon('refresh', colors['primary']))
        heading.addWidget(self.refresh_button)
        layout.addLayout(heading)

        self.main_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.main_splitter.setChildrenCollapsible(False)
        self.main_splitter.setHandleWidth(10)
        sidebar = QWidget()
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)
        self.list_title = label('Кестелер', 'section')
        sidebar_layout.addWidget(self.list_title)
        self.tables_list = QListWidget()
        self.tables_list.setAccessibleName('Деректер базасының кестелері')
        self.tables_list.setMinimumWidth(160)
        self.tables_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tables_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.tables_list.setStyleSheet(f"""
            QListWidget {{ background:{colors['card']}; border:1px solid {colors['border']};
                           border-radius:10px; padding:4px; outline:0; }}
            QListWidget::item {{ padding:8px 6px; border-radius:6px; }}
            QListWidget::item:hover {{ background:{blend(colors['primary'], colors['card'], .07)}; }}
            QListWidget::item:selected {{ color:{colors['text']};
                background:{blend(colors['primary'], colors['card'], .16)}; font-weight:600; }}
            QListWidget:focus {{ border:1px solid {colors['primary']}; }}
        """)
        self.tables_list.currentItemChanged.connect(self._table_selected)
        sidebar_layout.addWidget(self.tables_list, 1)
        self.main_splitter.addWidget(sidebar)

        records = QWidget()
        records_layout = QVBoxLayout(records)
        records_layout.setContentsMargins(0, 0, 0, 0)
        self.table_title = label('Кестені таңдаңыз', 'section', True)
        records_layout.addWidget(self.table_title)
        self.records_splitter = QSplitter(Qt.Orientation.Vertical)
        self.records_splitter.setChildrenCollapsible(False)
        self.records_splitter.setHandleWidth(8)
        self.data_table = QTableWidget()
        self.data_table.setAccessibleName('Кесте жазбалары')
        self.data_table.setAlternatingRowColors(True)
        self.data_table.setShowGrid(False)
        self.data_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.data_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.data_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.data_table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.data_table.setWordWrap(False)
        self.data_table.setSortingEnabled(False)
        self.data_table.verticalHeader().setVisible(False)
        self.data_table.verticalHeader().setDefaultSectionSize(36)
        self.data_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.data_table.horizontalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.data_table.horizontalHeader().setMinimumSectionSize(75)
        self.data_table.setMinimumHeight(90)
        self.data_table.itemSelectionChanged.connect(self._show_record)
        self.records_splitter.addWidget(self.data_table)
        detail_widget = QWidget()
        detail_layout = QVBoxLayout(detail_widget)
        detail_layout.setContentsMargins(0, 0, 0, 0)
        detail_layout.addWidget(label('Жазба мәліметтері', 'section'))
        self.record_detail = QPlainTextEdit()
        self.record_detail.setReadOnly(True)
        self.record_detail.setAccessibleName('Таңдалған жазбаның толық мәліметі')
        self.record_detail.setPlaceholderText('Толық мәліметті көру үшін кестедегі жолды таңдаңыз.')
        self.record_detail.setMinimumHeight(65)
        detail_layout.addWidget(self.record_detail)
        self.records_splitter.addWidget(detail_widget)
        self.records_splitter.setSizes([360, 160])
        records_layout.addWidget(self.records_splitter, 1)
        pager = QHBoxLayout()
        self.previous_button = button('← Алдыңғы', self.previous_page)
        self.next_button = button('Келесі →', self.next_page)
        self.page_label = label('', 'caption', True)
        pager.addWidget(self.page_label, 1)
        pager.addWidget(self.previous_button)
        pager.addWidget(self.next_button)
        self.close_button = button('Жабу', self.close)
        pager.addWidget(self.close_button)
        records_layout.addLayout(pager)
        self.main_splitter.addWidget(records)
        self.main_splitter.setStretchFactor(1, 1)
        self.main_splitter.setSizes([240, 820])
        layout.addWidget(self.main_splitter, 1)

        self.status_label = label('', 'error', True)
        self.status_label.hide()
        layout.addWidget(self.status_label)

        screen = self.screen() or QApplication.primaryScreen()
        available = screen.availableGeometry() if screen else None
        width = min(1140, max(480, available.width() - 50)) if available else 1140
        height = min(760, max(380, available.height() - 65)) if available else 760
        self.setMinimumSize(min(680, width), min(430, height))
        self.resize(width, height)
        self.refresh()
        watch_language(self, self._translate_table_names)
        self.authorization_timer = QTimer(self)
        if authorize is not None:
            self.authorization_timer.timeout.connect(self._check_authorization)
            self.authorization_timer.start(5000)

    def _authorized(self):
        if self.authorize is not None and self.authorize() is False:
            raise PermissionError('Database access is unavailable')

    def _check_authorization(self):
        try:
            self._authorized()
        except Exception:
            self._failed('Базаны көру құқығы аяқталды. Аккаунтқа қайта кіріңіз.')

    def _clear_records(self):
        self._columns = []
        self._rows = []
        self.total = 0
        self.data_table.setRowCount(0)
        self.data_table.setColumnCount(0)
        self.record_detail.clear()
        self.page_label.clear()
        self.previous_button.setEnabled(False)
        self.next_button.setEnabled(False)

    def _failed(self, message='Кестелерді оқу мүмкін болмады. База байланысын және кіру құқығын тексеріп, «Жаңарту» басыңыз.'):
        self._clear_records()
        self.tables_list.blockSignals(True)
        self.tables_list.clear()
        self.tables_list.blockSignals(False)
        self._table_labels = {}
        self.list_title.setText('Кестелер')
        self.current_table = None
        self.offset = 0
        self.table_title.setText('Кестелер қолжетімсіз')
        self.status_label.setText(message)
        self.status_label.show()

    def _translate_table_names(self):
        for index in range(self.tables_list.count()):
            item = self.tables_list.item(index)
            name = item.data(Qt.ItemDataRole.UserRole)
            count = item.data(Qt.ItemDataRole.UserRole + 1)
            caption = tr(self._table_labels[name])
            item.setText(f"{caption}  ·  {count}")
            total = tr("{total} жазба").format(total=count)
            item.setToolTip(f"{caption}\n{name} · {total}")
        if self.current_table in self._table_labels:
            self.table_title.setText(f'{tr(self._table_labels[self.current_table])} · {self.current_table}')

    def refresh(self):
        old_table, old_offset = self.current_table, self.offset
        try:
            self._authorized()
            tables = self.browser.tables()
            self.tables_list.blockSignals(True)
            self.tables_list.clear()
            self._table_labels = {}
            self.list_title.setText(f'Кестелер · {len(tables)}')
            selected = None
            for info in tables:
                name, caption = info['name'], info['label']
                self._table_labels[name] = caption
                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, name)
                item.setData(Qt.ItemDataRole.UserRole + 1, info['count'])
                self.tables_list.addItem(item)
                if name == old_table:
                    selected = item
            self._translate_table_names()
            selected = selected or self.tables_list.item(0)
            self.tables_list.setCurrentItem(selected)
            self.tables_list.blockSignals(False)
            self.status_label.clear()
            self.status_label.hide()
            if selected is None:
                self.current_table = None
                self._clear_records()
                self.table_title.setText('Кестелер табылмады')
                return
            self.current_table = selected.data(Qt.ItemDataRole.UserRole)
            self.offset = old_offset if self.current_table == old_table else 0
            self._load_page()
        except Exception:
            self.tables_list.blockSignals(False)
            self._failed()

    def _table_selected(self, current, previous=None):
        if current is None:
            return
        self.current_table = current.data(Qt.ItemDataRole.UserRole)
        self.offset = 0
        self._load_page()

    def _load_page(self):
        if self.current_table is None:
            return
        try:
            self._authorized()
            page = self.browser.page(self.current_table, offset=self.offset, limit=self.PAGE_SIZE)
            self._columns, self._rows = page['columns'], page['rows']
            self.total, self.offset = page['total'], page['offset']
            self.status_label.clear()
            self.status_label.hide()
            caption = tr(self._table_labels[self.current_table])
            self.table_title.setText(f'{caption} · {self.current_table}')
            self.data_table.blockSignals(True)
            self.data_table.clear()
            self.data_table.setColumnCount(len(self._columns))
            self.data_table.setHorizontalHeaderLabels(self._columns)
            self.data_table.setRowCount(len(self._rows))
            for row_index, row in enumerate(self._rows):
                for column_index, value in enumerate(row):
                    text = 'NULL' if value is None else str(value)
                    preview = text.replace('\n', ' ').replace('\r', ' ')
                    if len(preview) > 180:
                        preview = preview[:177] + '…'
                    self.data_table.setItem(row_index, column_index, QTableWidgetItem(preview))
            self.data_table.resizeColumnsToContents()
            for index in range(len(self._columns)):
                self.data_table.setColumnWidth(index, min(280, max(90, self.data_table.columnWidth(index))))
            self.data_table.blockSignals(False)
            self.record_detail.clear()
            self.record_detail.setPlaceholderText('Жолды таңдаңыз.' if self._rows else 'Кестеде жазба жоқ.')
            if self._rows:
                self.data_table.selectRow(0)
                self._show_record()
            self.previous_button.setEnabled(self.offset > 0)
            self.next_button.setEnabled(self.offset + len(self._rows) < self.total)
            self.previous_button.setVisible(self.total > self.PAGE_SIZE)
            self.next_button.setVisible(self.total > self.PAGE_SIZE)
            first = self.offset + 1 if self._rows else 0
            last = self.offset + len(self._rows) if self._rows else 0
            pages = max(1, ceil(self.total / self.PAGE_SIZE))
            current = self.offset // self.PAGE_SIZE + 1
            summary = (f'{first}–{last} / {self.total} жазба · {current}/{pages} бет'
                       if pages > 1 else f'{self.total} жазба')
            self.page_label.setText(summary)
        except Exception:
            self.data_table.blockSignals(False)
            self._failed()

    def _show_record(self):
        index = self.data_table.currentRow()
        if not 0 <= index < len(self._rows):
            self.record_detail.clear()
            return
        lines = []
        for column, value in zip(self._columns, self._rows[index]):
            text = 'NULL' if value is None else str(value)
            if isinstance(value, str) and value.lstrip().startswith(('{', '[')):
                try:
                    text = json.dumps(json.loads(value), ensure_ascii=False, indent=2)
                except (ValueError, TypeError, RecursionError):
                    pass
            lines.append(f'{column}\t{text}')
        widest = max(self.record_detail.fontMetrics().horizontalAdvance(name) for name in self._columns)
        self.record_detail.setTabStopDistance(widest + 24)
        self.record_detail.setPlainText('\n'.join(lines))

    def previous_page(self):
        if self.offset > 0:
            self.offset = max(0, self.offset - self.PAGE_SIZE)
            self._load_page()

    def next_page(self):
        if self.offset + self.PAGE_SIZE < self.total:
            self.offset += self.PAGE_SIZE
            self._load_page()
