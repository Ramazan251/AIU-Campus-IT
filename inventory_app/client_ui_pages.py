"""Native client ticket overview and equipment explorer."""
from collections import Counter

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QHeaderView, QLineEdit, QPushButton,
    QScrollArea, QSizePolicy, QTabWidget, QVBoxLayout, QWidget,
)

from .campus_service import TICKET_STATUSES
from .db import CATEGORIES, STATUSES
from .i18n import local_time, tr, watch_language
from .i18n_choices import set_translated_choices
from .premium_widgets import action
from .widgets import label, set_rows, table


def selected_id(grid):
    item = grid.item(grid.currentRow(), 0)
    return item.data(Qt.ItemDataRole.UserRole) if item and item.isSelected() else None


def configure_grid(grid, stretch_column):
    header = grid.horizontalHeader()
    header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    header.setMinimumSectionSize(46)
    header.setStretchLastSection(False)
    header.setSectionResizeMode(stretch_column, QHeaderView.ResizeMode.Stretch)
    grid.verticalHeader().setDefaultSectionSize(35)
    grid.setMinimumHeight(105)


def room_picker():
    combo = QComboBox()
    combo.addItem(tr("Барлық бөлме"), "")
    combo.setAccessibleName("Бөлме")
    combo.setMinimumContentsLength(10)
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    watch_language(combo, lambda: combo.setItemText(0, tr("Барлық бөлме")))
    return combo


def set_rooms(combo, rooms):
    previous = combo.currentData()
    with QSignalBlocker(combo):
        combo.clear()
        combo.addItem(tr("Барлық бөлме"), "")
        for room in rooms:
            combo.addItem(room["location"], room["location"])
        combo.setCurrentIndex(max(0, combo.findData(previous)))


def activate_on_return(grid, callback):
    shortcut = QShortcut(QKeySequence(Qt.Key.Key_Return), grid)
    shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
    shortcut.activated.connect(callback)
    grid.doubleClicked.connect(callback)


class OverviewPage(QScrollArea):
    createRequested = Signal()
    catalogRequested = Signal(str)
    ticketRequested = Signal(int)
    statusRequested = Signal(str)

    def __init__(self, project_dir):
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        page = QWidget()
        self.setWidget(page)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        heading = QHBoxLayout()
        heading.addWidget(label("Менің өтінімдерім", "clientPanelTitle"), 1)
        self.create_button = action("Жаңа өтінім", lambda: self.createRequested.emit(), "plus", True)
        heading.addWidget(self.create_button)
        layout.addLayout(heading)

        self.counts = {}
        self.status_buttons = {}
        rail = QFrame()
        rail.setObjectName("clientStatusRail")
        rail.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        rail.setMinimumHeight(72)
        indicators = QHBoxLayout(rail)
        indicators.setContentsMargins(2, 2, 2, 2)
        indicators.setSpacing(1)
        for status, stage in zip(TICKET_STATUSES, ("new", "review", "working", "done")):
            cell = QPushButton()
            cell.setObjectName("clientStatusCell")
            cell.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            cell.setCursor(Qt.CursorShape.PointingHandCursor)
            cell.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            cell.clicked.connect(lambda checked=False, state=status: self.statusRequested.emit(state))
            content = QHBoxLayout(cell)
            content.setContentsMargins(10, 5, 8, 5)
            content.setSpacing(8)
            mark = QFrame()
            mark.setObjectName("clientStatusMark")
            mark.setProperty("stage", stage)
            mark.setFixedSize(3, 30)
            content.addWidget(mark)
            values = QVBoxLayout()
            values.setContentsMargins(0, 0, 0, 0)
            values.setSpacing(0)
            count = label("0", "clientStatusValue")
            text = label(status, "muted")
            for widget in (mark, count, text):
                widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self.counts[status] = count
            self.status_buttons[status] = cell
            values.addWidget(count)
            values.addWidget(text)
            content.addLayout(values, 1)
            indicators.addWidget(cell, 1)
        layout.addWidget(rail)

        self.worklist = QTabWidget()
        self.worklist.setObjectName("clientWorkList")
        self.worklist.setDocumentMode(True)
        self.worklist.tabBar().setExpanding(False)
        self.worklist.tabBar().setDrawBase(False)
        self._has_tickets = False
        self._room_count = self._equipment_count = 0

        rooms = QFrame()
        rooms.setObjectName("clientWorkPane")
        room_layout = QVBoxLayout(rooms)
        room_layout.setContentsMargins(12, 10, 12, 10)
        self.catalog_totals = label("", "clientSelection", True)
        self.catalog_totals.setProperty("i18nSkipText", True)
        room_layout.addWidget(self.catalog_totals)
        self.room_table = table(["Бөлме", "Жабдық саны"])
        configure_grid(self.room_table, 0)
        self.room_table.horizontalHeader().setSortIndicator(1, Qt.SortOrder.DescendingOrder)
        activate_on_return(self.room_table, self._open_room)
        room_layout.addWidget(self.room_table, 1)
        room_tools = QHBoxLayout()
        self.room = room_picker()
        room_tools.addWidget(self.room, 1)
        self.catalog_button = action("Жабдықты табу", self._open_room, "arrow")
        room_tools.addWidget(self.catalog_button)
        room_layout.addLayout(room_tools)
        self.room_table.itemSelectionChanged.connect(self._room_selected)
        self.room.currentIndexChanged.connect(self._match_room_selection)
        self.worklist.addTab(rooms, "Бөлмелер")

        tickets = QFrame()
        tickets.setObjectName("clientWorkPane")
        recent = QVBoxLayout(tickets)
        recent.setContentsMargins(12, 10, 12, 10)
        self.recent_table = table(["№", "Тақырып", "Бөлме", "Күйі", "Соңғы өзгеріс"], translated_columns=(3,))
        configure_grid(self.recent_table, 1)
        self.recent_table.horizontalHeader().setSortIndicator(4, Qt.SortOrder.DescendingOrder)
        activate_on_return(self.recent_table, self.open_selected)
        recent.addWidget(self.recent_table, 1)
        self.empty = label("Бірінші өтініміңізді жібергенде оның күйі осында көрсетіледі.", "muted", True)
        recent.addWidget(self.empty)
        self.open_button = action("Өтінімді ашу", self.open_selected, "arrow")
        recent.addWidget(self.open_button, 0, Qt.AlignmentFlag.AlignRight)
        self.worklist.addTab(tickets, "Соңғы өтінімдерім")
        layout.addWidget(self.worklist, 1)
        watch_language(self, self._translate_totals)

    def update_rooms(self, rooms):
        location = self.room.currentData() or ""
        set_rooms(self.room, rooms)
        with QSignalBlocker(self.room_table):
            set_rows(self.room_table, [(r["location"], r["equipment_count"]) for r in rooms],
                     [r["location"] for r in rooms])
        self.room.setCurrentIndex(max(0, self.room.findData(location)))
        self._match_room_selection()
        self._room_count = len(rooms)
        self._equipment_count = sum(room["equipment_count"] for room in rooms)
        self._translate_totals()

    def _translate_totals(self):
        self.catalog_totals.setText(tr("Жабдық саны — {assets}  ·  Бөлме саны — {rooms}").format(
            assets=self._equipment_count, rooms=self._room_count))
        for status, cell in self.status_buttons.items():
            cell.setAccessibleName(f"{tr(status)} · {self.counts[status].text()}")
            cell.setToolTip(tr("Күй бойынша өтінімдерді ашу") + " · " + tr(status))

    def _room_selected(self):
        location = selected_id(self.room_table) or ""
        with QSignalBlocker(self.room):
            self.room.setCurrentIndex(max(0, self.room.findData(location)))

    def _match_room_selection(self):
        location = self.room.currentData()
        with QSignalBlocker(self.room_table):
            if location:
                for row in range(self.room_table.rowCount()):
                    if self.room_table.item(row, 0).data(Qt.ItemDataRole.UserRole) == location:
                        self.room_table.selectRow(row)
                        return
            self.room_table.setCurrentCell(-1, -1)
            self.room_table.clearSelection()

    def _open_room(self):
        self.catalogRequested.emit(self.room.currentData() or "")

    def update_records(self, records):
        counts = Counter(row["status"] for row in records)
        for status, field in self.counts.items():
            field.setText(str(counts[status]))
        self._translate_totals()
        recent = sorted(records, key=lambda row: (row["updated_at"], row["id"]), reverse=True)[:5]
        rows = [(r["id"], r["title"], r["location"], r["status"], local_time(r["updated_at"])) for r in recent]
        set_rows(self.recent_table, rows, [r["id"] for r in recent])
        self.empty.setVisible(not recent)
        self.open_button.setEnabled(bool(recent))
        if bool(recent) != self._has_tickets:
            self.worklist.setCurrentIndex(1 if recent else 0)
        self._has_tickets = bool(recent)

    def open_selected(self):
        ticket_id = selected_id(self.recent_table)
        if ticket_id is not None:
            self.ticketRequested.emit(ticket_id)


class EquipmentPage(QWidget):
    selectionRequested = Signal(object)
    filtersChanged = Signal()

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        body = QFrame()
        body.setObjectName("clientWorkPane")
        layout.addWidget(body)
        inner = QVBoxLayout(body)
        inner.setContentsMargins(12, 12, 12, 12)
        inner.setSpacing(8)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("Жабдықты атауы, нөмірі немесе бөлмесі бойынша іздеу")
        self.search.setAccessibleName("Іздеу")
        inner.addWidget(self.search)
        filters = QHBoxLayout()
        self.category = QComboBox()
        self.category.setAccessibleName("Санат")
        set_translated_choices(self.category, ("Барлық санат", *CATEGORIES))
        self.status = QComboBox()
        self.status.setAccessibleName("Күйі")
        set_translated_choices(self.status, ("Барлық күй", *STATUSES))
        self.room = room_picker()
        for combo in (self.category, self.status, self.room):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(7)
            filters.addWidget(combo, 1)
        self.clear_button = action("Сүзгілерді тазарту", self.clear_filters, "refresh")
        filters.addWidget(self.clear_button)
        inner.addLayout(filters)

        self.grid = table(["Инвентарлық №", "Атауы", "Санат", "Бөлме", "Күйі"], translated_columns=(2, 4))
        configure_grid(self.grid, 1)
        activate_on_return(self.grid, self.choose)
        self.grid.itemSelectionChanged.connect(self._show_selection)
        inner.addWidget(self.grid, 1)
        self.empty = label("Жабдық табылмады. Іздеуді немесе сүзгіні өзгертіңіз.", "muted", True)
        inner.addWidget(self.empty)
        footer = QHBoxLayout()
        self.selection = label("", "clientSelection", True)
        self.selection.setProperty("i18nSkipText", True)
        self.selection.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        footer.addWidget(self.selection, 1)
        self.report_button = action("Ақауды хабарлау", self.choose, "ticket", True)
        footer.addWidget(self.report_button)
        inner.addLayout(footer)
        self.search.textChanged.connect(lambda _: self.filtersChanged.emit())
        self.category.currentIndexChanged.connect(lambda _: self.filtersChanged.emit())
        self.status.currentIndexChanged.connect(lambda _: self.filtersChanged.emit())
        self.room.currentIndexChanged.connect(lambda _: self.filtersChanged.emit())
        self._records = {}
        watch_language(self, self._show_selection)

    def _focus_search(self):
        self.search.setFocus()
        self.search.selectAll()

    def clear_filters(self):
        self.open_room("")
        self.filtersChanged.emit()
        self._focus_search()

    def open_room(self, location):
        with QSignalBlocker(self):
            self.search.clear()
            self.category.setCurrentIndex(0)
            self.status.setCurrentIndex(0)
            self.room.setCurrentIndex(max(0, self.room.findData(location)))

    def update_records(self, records):
        self._records = {r["id"]: r for r in records}
        rows = [(r["inventory_no"], r["name"], r["category"], r["location"], r["status"]) for r in records]
        set_rows(self.grid, rows, list(self._records))
        self.empty.setVisible(not records)
        self.clear_button.setEnabled(bool(self.search.text() or self.category.currentIndex() > 0
                                          or self.status.currentIndex() > 0 or self.room.currentData()))

    def _show_selection(self):
        record = self._records.get(selected_id(self.grid))
        self.report_button.setEnabled(record is not None)
        summary = tr("Нәтиже саны: {count}").format(count=len(self._records))
        if record:
            summary += f"   ·   {record['inventory_no']}"
        self.selection.setText(summary)
        self.selection.setToolTip(record["name"] if record else "")

    def choose(self):
        record = self._records.get(selected_id(self.grid))
        if record:
            self.selectionRequested.emit(record)
