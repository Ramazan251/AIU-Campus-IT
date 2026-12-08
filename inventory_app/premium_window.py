"""AIU Campus IT 3.0 — campus operations on top of the existing inventory app.

Old page indices remain stable so existing CRUD/barcode/TOPSIS callbacks still
work. New pages are real Qt widgets backed by campus_service, not web mockups.
"""
from __future__ import annotations

from collections import Counter
from datetime import date
from html import escape
import csv
import json

from PySide6.QtCore import Qt, QSize, QUrl, QPropertyAnimation, QEasingCurve
from PySide6.QtGui import QDesktopServices, QTextDocument, QPixmap, QPageSize, QShortcut, QKeySequence
from PySide6.QtPrintSupport import QPrinter
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import (
    QApplication,QWidget,QFrame,QLabel,QVBoxLayout,QHBoxLayout,QGridLayout,QStackedWidget,
    QPushButton,QButtonGroup,QLineEdit,QComboBox,QDialog,QFileDialog,QTextEdit,
    QCheckBox,QProgressBar,QHeaderView,QTabWidget,QGraphicsOpacityEffect,
    QTableWidget,QAbstractItemView,
)
from .main_window import MainWindow, money
from .i18n import language_selector, tr, watch_language
from .i18n_choices import set_translated_choices
from .widgets import label,button,card,page,scroll_page,table,set_rows
from .dashboard_widgets import AttentionList, DashboardDonut, DashboardGrid
from .db import CATEGORIES, STATUSES
from .themes import stylesheet,foreground,blend
from .campus_service import CampusService,TICKET_STATUSES,TicketConflict,trend_analysis
from .premium_widgets import (icon,action,AnimatedNumber,SmoothProgress,Hero,TrendChart,
                              EquipmentArt,RoomMap,StatusBadgeDelegate,premium_css,motion_enabled)
from .premium_dialogs import TicketDialog,RoomDialog,ObservationDialog,ProfileDialog
from .ai_explanation import prediction_html


NAV_ICONS={0:"grid",1:"monitor",2:"scan",3:"ai",4:"chart",5:"file",6:"settings",7:"building",
           8:"ticket",9:"map",10:"passport",11:"health",12:"check"}


def clear_layout(layout):
    while layout.count():
        item=layout.takeAt(0)
        if item.widget():
            item.widget().hide()
            item.widget().deleteLater()
        if item.layout():
            clear_layout(item.layout())


def pill(text, color, background):
    w=label(text,"badge",True)
    w.setStyleSheet(f"QLabel {{color:{color};background:{blend(color,background,.10)};padding:5px 9px;border-radius:8px;}}")
    return w


def record_label(text, role="", wrap=False):
    widget = label(text, role, wrap)
    widget.setProperty("i18nSkipText", True)
    return widget


class PremiumMainWindow(MainWindow):
    WORKSPACE_LABEL = "Жұмыс кеңістігі"
    ASSET_DETAIL_LABEL = "Цифрлық паспортты ашу"
    PAGE_NAMES=MainWindow.PAGE_NAMES+[
        "IT өтінімдері","Кампус картасы","Цифрлық паспорт","Күй динамикасы","Аудитория дайындығы"]
    PAGE_HINTS=MainWindow.PAGE_HINTS+[
        "Ақауды тіркеу, орындаушы тағайындау және шешімін бақылау.",
        "Бөлмені басып, жабдықтар мен дайындығын көріңіз. Бұл — сызбалық карта.",
        "Әр нақты құрылғының фотосы, штрихкоды, құжаттары және тарихы.",
        "Өлшем тарихы, түсіндірілетін ЖИ ұсынысы және шартты тренд.",
        "Сабаққа қажет орындар мен жұмысқа жарамды компьютерлерді салыстыру."]

    def __init__(self,db,project_dir):
        self.campus=CampusService(db,project_dir)
        self.campus.initialize()
        self._enhanced_ready=False
        self._page_anim=None
        self.current_passport_id=None
        self._last_qr_asset_id = None
        self.current_room_id=None
        app=QApplication.instance()
        app.setProperty("motion_enabled",bool(db.get_setting("motion_enabled",True)))
        super().__init__(db,project_dir)
        self.setWindowTitle("AIU Campus IT 3.1.2 • Кампустың IT кеңістігі")
        self._fit_window_to_screen()
        self._build_tickets()       # 8
        self._build_map()           # 9
        self._build_passport()      # 10
        self._build_health()        # 11
        self._build_readiness()     # 12
        self._enhanced_ready=True
        self._style_tables()
        self.apply_theme(self.theme,persist=False)
        self.navigate(0)
        if self.campus.migration_backup:
            self.notify("v3 бөлімдері қосылды. Бұрынғы база көшірмесі data/backups бумасында сақталды.")

    def _translate_result_details(self):
        super()._translate_result_details()
        refresh_page = {8: self.refresh_tickets, 9: self.render_room_detail, 10: self.refresh_passport,
                        11: self.refresh_health, 12: self.refresh_rooms}
        refresh = refresh_page.get(self.stack.currentIndex())
        if refresh is not None:
            refresh()

    def _fit_window_to_screen(self):
        """Leave room for Windows' title bar and taskbar on laptop displays."""
        screen=self.screen() or QApplication.primaryScreen()
        if screen is None:
            self.setMinimumSize(1000,620)
            self.resize(1280,800)
            return
        available=screen.availableGeometry()
        width=max(1,min(1480,available.width()-32))
        height=max(1,min(940,available.height()-64))
        self.setMinimumSize(min(1000,width),min(620,height))
        self.resize(width,height)
        self.move(available.x()+(available.width()-width)//2,
                  available.y()+(available.height()-height)//2)

    def _build_shell(self):
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(218)
        nav = QVBoxLayout(sidebar)
        nav.setContentsMargins(12, 20, 12, 13)
        nav.setSpacing(5)
        brand = QHBoxLayout()
        brand.setContentsMargins(7, 0, 4, 10)
        brand.setSpacing(10)
        mark = label("AIU", "appMark")
        mark.setFixedSize(40, 38)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand.addWidget(mark)
        brand.addWidget(label("Campus IT", "appName"), 1)
        nav.addLayout(brand)

        nav_content = QWidget()
        nav_content.setObjectName("sidebarNav")
        items = QVBoxLayout(nav_content)
        items.setContentsMargins(0, 0, 2, 0)
        items.setSpacing(2)
        self.nav_buttons = [None] * len(self.PAGE_NAMES)
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        groups = [
            (self.WORKSPACE_LABEL, [0, 1, 2, 8, 10]),
            ("Кампус және талдау", [9, 12, 11, 3, 4]),
            ("Басқару", [5, 14, 7]),
        ]
        for heading, indices in groups:
            caption = label(heading, "navGroup")
            caption.setContentsMargins(10, 9, 0, 3)
            items.addWidget(caption)
            for index in indices:
                if index < len(self.PAGE_NAMES):
                    items.addWidget(self._nav_button(index))
        items.addStretch()
        nav_scroll = scroll_page(nav_content)
        nav_scroll.setObjectName("navScroll")
        nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        nav.addWidget(nav_scroll, 1)
        nav.addWidget(self._nav_button(6))
        nav.addWidget(language_selector(sidebar))
        outer.addWidget(sidebar)

        right = QVBoxLayout()
        right.setContentsMargins(24, 19, 24, 6)
        right.setSpacing(14)
        outer.addLayout(right, 1)
        top = QHBoxLayout()
        top.setSpacing(10)
        self.page_title = label("", "title", True)
        top.addWidget(self.page_title, 1)
        self.global_search = QLineEdit()
        self.global_search.setObjectName("globalSearch")
        self.global_search.setClearButtonEnabled(True)
        self.global_search.setAccessibleName("Жабдықты жылдам іздеу")
        self.global_search.setPlaceholderText("Жабдық іздеу")
        self.global_search.setToolTip("Жабдық атауы, INV немесе штрихкод бойынша іздеу (Ctrl+K)")
        self.global_search.setMinimumWidth(130)
        self.global_search.setMaximumWidth(285)
        self.search_icon = self.global_search.addAction(icon("search"), QLineEdit.ActionPosition.LeadingPosition)
        self.search_icon.triggered.connect(self.global_lookup)
        self.global_search.returnPressed.connect(self.global_lookup)
        self.search_shortcut = QShortcut(QKeySequence("Ctrl+K"), self)
        self.search_shortcut.activated.connect(self._focus_search)
        top.addWidget(self.global_search, 1)
        self.global_qr_button = action("QR-кодты ашу", self.show_global_mobile_qr, "qr", primary=True)
        self.global_qr_button.setToolTip("Жабдықтың ақауын телефоннан хабарлауға арналған QR-код")
        top.addWidget(self.global_qr_button)
        backend = "PostgreSQL" if getattr(self.db, "backend", "sqlite") == "postgresql" else "SQLite"
        self.database_chip = action(backend, self.open_database_browser, "database")
        self.database_chip.setObjectName("databaseButton")
        self.database_chip.setAccessibleName(f"{backend} кестелерін ашу")
        self.database_chip.setToolTip(f"{backend} кестелері мен жазбаларын ашу")
        top.addWidget(self.database_chip)
        right.addLayout(top)
        self.page_hint = label("", "muted", True)
        right.addWidget(self.page_hint)
        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)
        self.busy = QProgressBar()
        self.busy.setRange(0, 0)
        self.busy.setMaximumHeight(4)
        self.busy.hide()
        right.addWidget(self.busy)
        self.statusBar().setSizeGripEnabled(False)

    def _nav_button(self, index):
        widget = button(self.PAGE_NAMES[index], lambda checked=False: self.navigate(index), "nav")
        widget.setCheckable(True)
        widget.setProperty("glyph", NAV_ICONS[index])
        widget.setIconSize(QSize(17, 17))
        widget.setToolTip(self.PAGE_HINTS[index])
        self.nav_group.addButton(widget, index)
        self.nav_buttons[index] = widget
        return widget

    def _focus_search(self):
        self.global_search.setFocus()
        self.global_search.selectAll()

    def open_database_browser(self):
        from .database_browser_dialog import DatabaseBrowserDialog
        try:
            dialog=DatabaseBrowserDialog(self.db,self)
            dialog.exec()
        except Exception as exc:self.error(exc)

    def _build_dashboard(self):
        content, layout = page()
        layout.setSpacing(12)
        self.campus_banner = Hero(self.campus_media.path("hero"), self.add_asset, self.new_ticket)
        self.campus_visuals.append(self.campus_banner)
        layout.addWidget(self.campus_banner)

        charts = DashboardGrid(3, 224)
        self.donut = DashboardDonut("жабдық", order=CATEGORIES)
        self.status_donut = DashboardDonut("жабдық", order=STATUSES, palette={
            "Қолданыста": "#138575", "Қоймада": "#528CC6",
            "Жөндеуде": "#D28A32", "Есептен шығарылған": "#78869A",
        })
        self.ticket_donut = DashboardDonut("өтінім", order=TICKET_STATUSES, palette={
            "Жаңа": "primary", "Қаралуда": "#CC8731",
            "Орындалуда": "#8265B9", "Аяқталды": "#138575",
        })
        for title, chart in (
            ("Жабдық санаттары", self.donut),
            ("Жабдықтың күйі", self.status_donut),
            ("IT өтінімдерінің күйі", self.ticket_donut),
        ):
            chart.setAccessibleName(title)
            box, body = card(title)
            body.setContentsMargins(16, 14, 16, 14)
            body.setSpacing(6)
            body.addWidget(chart, 1)
            charts.add_card(box)
        layout.addWidget(charts)

        metrics = DashboardGrid(4, 142)
        self.metric_labels, self.metric_frames, self.metric_icons = {}, {}, {}
        for key, title, glyph in [
            ("total", "Барлық жабдық", "monitor"), ("active", "Қолданыста", "check"),
            ("repair", "Жөндеуде", "health"), ("stock", "Қоймада", "box"),
        ]:
            box, body = card()
            body.setContentsMargins(16, 10, 16, 10)
            body.setSpacing(0)
            title_row = QHBoxLayout()
            title_row.addWidget(label(title, "muted"), 1)
            glyph_label = QLabel()
            glyph_label.setFixedSize(24, 24)
            title_row.addWidget(glyph_label)
            body.addLayout(title_row)
            number = AnimatedNumber("0")
            number.setAccessibleName(title)
            body.addWidget(number)
            self.metric_labels[key] = number
            self.metric_frames[key] = box
            self.metric_icons[key] = (glyph_label, glyph)
            metrics.add_card(box)
        layout.addWidget(metrics)

        links = DashboardGrid(3, 260)
        queue, body = card()
        header = QHBoxLayout()
        header.addWidget(label("Тексеру кезегі", "section", True), 1)
        header.addWidget(action("ЖИ талдауы", lambda: self.navigate(3), "ai"))
        body.addLayout(header)
        self.attention = AttentionList(self.open_passport)
        body.addWidget(self.attention)
        body.addStretch()
        links.add_card(queue)
        self.dashboard_service = label("", "muted", True)
        self.dashboard_rooms = label("", "muted", True)
        for title, summary, target, cta in [
            ("IT өтінімдері", self.dashboard_service, 8, "Өтінімдерді ашу"),
            ("Аудитория дайындығы", self.dashboard_rooms, 12, "Аудиторияларды ашу"),
        ]:
            box, body = card(title)
            body.addWidget(summary)
            body.addStretch()
            link = action(cta, lambda checked=False, n=target: self.navigate(n), "arrow")
            body.addWidget(link, 0, Qt.AlignmentFlag.AlignLeft)
            links.add_card(box)
        layout.addWidget(links)
        layout.addStretch()
        self._add_page(content)

    def _set_overview_asset_charts(self, summary):
        super()._set_overview_asset_charts(summary)
        self.status_donut.set_data(summary["statuses"], self.theme["colors"])

    def _show_attention(self, assets):
        self.attention.set_assets(assets[:3])

    def _build_assets(self):
        super()._build_assets()
        self.asset_qr_button = action("QR-код", lambda: self.show_mobile_qr(self.selected_asset_id()), "qr")
        self.asset_qr_button.setToolTip("Таңдалған жабдықты телефонмен ашу")
        self.asset_toolbar.insertWidget(1, self.asset_qr_button)
        self.assets_table.doubleClicked.disconnect()
        self.assets_table.doubleClicked.connect(lambda _:self.open_passport(self.selected_asset_id()))
        self.assets_table.setToolTip("Жолды екі рет басу — цифрлық паспорт. Өңдеу үшін төмендегі батырманы басыңыз.")

    def update_asset_actions(self):
        super().update_asset_actions()
        self.asset_qr_button.setEnabled(self.selected_asset_id() is not None)

    def show_global_mobile_qr(self):
        page_index = self.stack.currentIndex()
        asset_id = None
        if page_index == 1:
            asset_id = self.selected_asset_id()
        elif page_index == 10:
            asset_id = self.current_passport_id
        self.show_mobile_qr(asset_id)

    def show_mobile_qr(self, asset_id):
        from .mobile_qr_dialog import MobileQrDialog
        try:
            assets = self.db.list_assets()
            if not assets:
                self.notify("QR-код жасау үшін «Жабдықтар» бөліміне жабдық қосыңыз.")
                return
            by_id = {asset["id"]: asset for asset in assets}
            if asset_id is None:
                asset = by_id.get(self._last_qr_asset_id, assets[0])
            elif asset_id in by_id:
                asset = by_id[asset_id]
            else:
                raise ValueError("Жабдық табылмады.")
            runtime = getattr(self, "mobile_qr", None)
            if runtime is None:
                raise ValueError("QR-кодты ашу үшін негізгі бағдарламаны main.py арқылы іске қосыңыз.")
            dialog = MobileQrDialog(asset, runtime.link_for(asset["id"]), self,
                                    assets=assets, link_for=runtime.link_for)
            dialog.exec()
            self._last_qr_asset_id = dialog.asset_selector.currentData()
            dialog.deleteLater()
        except Exception as exc:
            self.error(exc)

    def _build_reports(self):
        super()._build_reports()
        self.report_backup_menu.addAction("База, фото және құжаттар (.zip)", self.backup_full)

    def backup_full(self):
        dest,_=QFileDialog.getSaveFileName(self,tr("Толық резервтік көшірме"),f"AIU_Backup_{date.today().isoformat()}.zip","ZIP (*.zip)")
        if not dest:return
        try:self.campus.backup_bundle(dest);self.notify("База, фотолар және құжаттар бір ZIP-ке сақталды.")
        except (OSError,ValueError) as exc:self.error(exc)

    def _build_settings(self):
        super()._build_settings()
        holder=self.stack.widget(6).widget();layout=holder.layout()
        box,bl=card("Қозғалыс және қолжетімділік")
        self.motion_toggle=QCheckBox("Жеңіл анимациялар: бет ауысуы, сандар және дайындық жолағы")
        self.motion_toggle.setChecked(motion_enabled());self.motion_toggle.toggled.connect(self.set_motion);bl.addWidget(self.motion_toggle)
        bl.addWidget(label("Қозғалысты азайту үшін белгіні өшіріңіз. Барлық функция анимациясыз да жұмыс істейді.","muted",True))
        layout.insertWidget(layout.count()-1,box)

    def set_motion(self,enabled):
        QApplication.instance().setProperty("motion_enabled",bool(enabled));self.db.set_setting("motion_enabled",bool(enabled))
        if not enabled and self._page_anim is not None:
            self._page_anim.stop();self._page_anim.deleteLater();self.stack.setGraphicsEffect(None);self._page_anim=None
        self.notify("Анимация баптауы сақталды.")

    def navigate(self,index):
        if index>=self.stack.count():return
        previous=self.stack.currentIndex()
        super().navigate(index)
        self.page_hint.setVisible(index != 0)
        if self._enhanced_ready:
            if index==8:self.refresh_tickets()
            elif index in (9,12):self.refresh_rooms()
            elif index==10:self.refresh_passport()
            elif index==11:self.refresh_health()
        self._update_nav_icons(index)
        if previous!=index and motion_enabled() and self.isVisible():
            if self._page_anim:
                self._page_anim.stop();self._page_anim.deleteLater();self._page_anim=None
            effect=QGraphicsOpacityEffect(self.stack);self.stack.setGraphicsEffect(effect)
            animation=QPropertyAnimation(effect,b"opacity",self);animation.setStartValue(.35);animation.setEndValue(1.0)
            animation.setDuration(140);animation.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._page_anim=animation
            animation.finished.connect(lambda a=animation:self._end_page_animation(a))
            animation.start()

    def _end_page_animation(self,animation):
        if self._page_anim is animation:
            self.stack.setGraphicsEffect(None);self._page_anim=None
        animation.deleteLater()

    def _update_nav_icons(self,index):
        c=self.theme["colors"]
        for i,b in enumerate(self.nav_buttons):
            color=foreground(c["primary"]) if i==index else foreground(c["sidebar"])
            b.setIcon(icon(NAV_ICONS[i],color))

    def window_stylesheet(self, theme):
        return stylesheet(theme) + premium_css(theme)

    def apply_theme(self,theme,persist=True):
        super().apply_theme(theme,persist)
        c=self.theme["colors"]
        self.search_icon.setIcon(icon("search",c["muted"]))
        for key,box in self.metric_frames.items():box.setStyleSheet("")
        for key,(target,glyph) in getattr(self,"metric_icons",{}).items():
            color={"active":c["success"],"repair":c["warning"],"stock":c["muted"]}.get(key,c["primary"])
            target.setPixmap(icon(glyph,color,23).pixmap(23,23))
        for b in self.findChildren(QPushButton):
            glyph=b.property("glyph")
            if glyph and b.objectName()!="nav":
                color = foreground(c["primary"]) if b.objectName() == "primary" else c["primary"]
                if b.objectName() == "logout":
                    color = foreground(c["sidebar"])
                b.setIcon(icon(glyph, color))
        self._update_nav_icons(self.stack.currentIndex())
        if self._enhanced_ready:self.refresh_campus()

    def _style_tables(self):
        for t in self.findChildren(QTableWidget):
            t.verticalHeader().setDefaultSectionSize(48)
            t.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
            t.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
            t.setWordWrap(False)
        for name,column in [("assets_table",5),("room_assets",2),("passport_tickets",2),("ai_table",2)]:
            target=getattr(self,name,None)
            if target is not None:
                target.setItemDelegateForColumn(column,StatusBadgeDelegate(lambda:self.theme,target))
        # Match existing controls to a small consistent icon vocabulary.
        for b in self.findChildren(QPushButton):
            if b.property("glyph") or b.objectName()=="nav":continue
            text=b.text().casefold()
            glyph=next((g for needle,g in [("қосу","plus"),("өңдеу","edit"),("жою","trash"),("экспорт","download"),("pdf","file"),("жапсырма","scan"),("сақтау","check"),("тарих","clock"),("талдау","ai"),("өткізу","arrow")] if needle in text),None)
            if glyph:b.setProperty("glyph",glyph)

    def global_lookup(self):
        query=self.global_search.text().strip()
        if not query:return
        try:a=self.db.find_asset_by_barcode(query)
        except ValueError:a=None
        if a:self.open_passport(a["id"]);return
        self.navigate(1);self.category_filter.setCurrentIndex(0);self.status_filter.setCurrentIndex(0);self.search.setText(query)
        self.notify("Іздеу нәтижелері жабдықтар бөлімінде көрсетілді.")

    def asset_details(self):
        self.open_passport(self.selected_asset_id())

    def find_barcode(self):
        asset = super().find_barcode()
        if asset:
            self.open_passport(asset["id"])

    def refresh_assets(self,*args):
        super().refresh_assets(*args)
        if hasattr(self,"asset_count"):
            self.asset_count.setText(f"{len(self.filtered_assets)} жабдық")

    def refresh_data(self):
        super().refresh_data()
        self.campus.sync_rooms();self.campus.capture_today()
        if self._enhanced_ready:self.refresh_campus()

    def refresh_campus(self):
        if not self._enhanced_ready:return
        self.refresh_tickets();self.refresh_rooms();self.fill_asset_selectors();self.refresh_passport();self.refresh_health()
        tickets = self.campus.tickets()
        counts = Counter(ticket["status"] for ticket in tickets)
        self.ticket_donut.set_data({status: counts[status] for status in TICKET_STATUSES}, self.theme["colors"])
        opened=[t for t in tickets if t["status"]!="Аяқталды"]
        urgent=sum(t["priority"] in ("Жоғары","Шұғыл") for t in opened)
        self.dashboard_service.setText(
            f"Ашық өтінім саны — {len(opened)}. Басымдығы жоғары немесе шұғыл — {urgent}."
            if opened else "Ашық өтінім жоқ."
        )
        configured=[r for r in self.campus.readiness() if r["required_seats"]>0]
        ready=sum(r["percent"]>=90 for r in configured)
        self.dashboard_rooms.setText(
            f"Дайындығы 90% немесе одан жоғары аудиториялар — {ready}/{len(configured)}."
            if configured else "Дайындықты есептеу үшін аудиториядағы қажетті орын санын енгізіңіз."
        )

    # ----- Service Desk -----
    def _build_tickets(self):
        content,layout=page()
        tools=QHBoxLayout()
        self.ticket_search=QLineEdit();self.ticket_search.setPlaceholderText("IT-0001, тақырып, бөлме, жабдық немесе орындаушы…")
        self.ticket_search.textChanged.connect(self.refresh_tickets);tools.addWidget(self.ticket_search,1)
        self.ticket_queue = QComboBox()
        self.ticket_queue.setAccessibleName("Өтінімдер кезегі")
        set_translated_choices(self.ticket_queue, [
            "Барлық өтінімдер", "Орындаушысы жоқ ашық өтінімдер",
            "Басымдығы жоғары ашық өтінімдер", "Клиенттерден түскен өтінімдер",
        ])
        self.ticket_queue.currentIndexChanged.connect(self.refresh_tickets)
        tools.addWidget(self.ticket_queue)
        tools.addWidget(action("Жаңа өтінім",self.new_ticket,"plus",True));layout.addLayout(tools)
        self.ticket_summary=label("","muted",True);layout.addWidget(self.ticket_summary)
        board=QHBoxLayout();board.setSpacing(12);self.ticket_columns={}
        for status in TICKET_STATUSES:
            col=QFrame();col.setObjectName("kanbanColumn");col.setMinimumWidth(235);v=QVBoxLayout(col);v.setContentsMargins(10,13,10,12);v.setSpacing(11)
            heading=label(status,"section",True);v.addWidget(heading)
            listing=QWidget();vl=QVBoxLayout(listing);vl.setContentsMargins(0,0,0,0);vl.setSpacing(10)
            area=scroll_page(listing);area.setMinimumHeight(450);area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            v.addWidget(area,1);board.addWidget(col,1);self.ticket_columns[status]=(heading,vl)
        layout.addLayout(board,1)
        layout.addWidget(label("Карточкадағы «Ашу» батырмасы арқылы орындаушы, күй және шешім өзгереді. Бұғаттаушы өтінім дайындық есебіне бірден әсер етеді.","caption",True))
        self._add_page(content)

    def refresh_tickets(self,*args):
        if not hasattr(self,"ticket_columns"):return
        c=self.theme["colors"];tickets=self.campus.tickets(search=self.ticket_search.text())
        queue = self.ticket_queue.currentData()
        if queue == "Орындаушысы жоқ ашық өтінімдер":
            tickets = [t for t in tickets if not t["assignee"] and t["status"] != "Аяқталды"]
        elif queue == "Басымдығы жоғары ашық өтінімдер":
            tickets = [t for t in tickets if t["priority"] in ("Жоғары", "Шұғыл") and t["status"] != "Аяқталды"]
        elif queue == "Клиенттерден түскен өтінімдер":
            tickets = [t for t in tickets if t["reporter_user_id"] is not None]
        self.ticket_summary.setText(f"{len(tickets)} өтінім · Аяқталған: {sum(t['status']=='Аяқталды' for t in tickets)} · Іздеу барлық бағанға қолданылады.")
        for status,(heading,vl) in self.ticket_columns.items():
            clear_layout(vl);rows=[t for t in tickets if t["status"]==status];heading.setText(tr(f"{status}  {len(rows)}"))
            for t in rows:
                box=QFrame();box.setObjectName("ticketCard");bl=QVBoxLayout(box);bl.setContentsMargins(12,12,12,12);bl.setSpacing(9)
                top=QHBoxLayout();top.addWidget(label(f"IT-{t['id']:04d}","caption"));top.addStretch()
                col=c["danger"] if t["priority"]=="Шұғыл" else c["warning"] if t["priority"]=="Жоғары" else c["primary"]
                top.addWidget(pill(t["priority"],col,c["card"]));bl.addLayout(top)
                title=record_label(t["title"],wrap=True);title.setStyleSheet("font-weight:700;");bl.addWidget(title)
                bl.addWidget(record_label(t["location"],"muted",True))
                if t["asset_id"]:bl.addWidget(record_label(t["asset_label"],"caption",True))
                bl.addWidget(record_label(tr("Орындаушы: {name}").format(name=t["assignee"] or tr("тағайындалмаған")),"caption",True))
                if t["blocks_use"] and status!="Аяқталды":bl.addWidget(pill("Пайдалануды бұғаттайды",c["danger"],c["card"]))
                bl.addWidget(action("Ашу",lambda checked=False,tid=t["id"]:self.edit_ticket(tid),"arrow",color=c["primary"]))
                if status == "Аяқталды":
                    act_button = action("Орындалған жұмыс актісі", lambda checked=False, tid=t["id"]: self.open_repair_act(tid), "print", color=c["primary"])
                    act_button.setObjectName("repairActButton")
                    bl.addWidget(act_button)
                if hasattr(self, "accounts") and not t["assignee"] and status != "Аяқталды":
                    bl.addWidget(action("Өзіме тағайындау", lambda checked=False, tid=t["id"]: self.claim_ticket(tid), "check", color=c["primary"]))
                vl.addWidget(box)
            if not rows:
                vl.addWidget(label("Өтінім жоқ\n\nЖаңа мәселе тіркелгенде осы жерде көрінеді.","muted",True))
            vl.addStretch()

    def claim_ticket(self, ticket_id):
        try:
            actor = self.accounts.require(self.token, admin=True)["full_name"]
            self.campus.claim_ticket(ticket_id, actor)
        except TicketConflict as exc:
            self.refresh_campus()
            self.notify(str(exc))
            return
        except ValueError as exc:
            self.error(exc)
            return
        self.refresh_campus()
        self.notify("Өтінім сізге тағайындалды.")

    def new_ticket(self,checked=False,asset_id=None):
        assets=[a for a in self.db.list_assets() if a["status"]!="Есептен шығарылған"]
        dialog=TicketDialog(assets,preselect=asset_id,parent=self)
        while dialog.exec()==QDialog.DialogCode.Accepted:
            try:
                tid=self.campus.create_ticket(dialog.values());self.refresh_campus();self.navigate(8)
                self.notify(f"IT-{tid:04d} өтінімі сақталды.");return
            except (ValueError,OSError) as exc:dialog.error_label.setText(str(exc))

    def open_repair_act(self, ticket_id):
        from .repair_act import show_repair_act
        try:
            show_repair_act(self, ticket_id, self.campus.repair_act)
        except (ValueError, OSError, RuntimeError) as exc:
            self.error(exc)

    def edit_ticket(self,tid):
        ticket=self.campus.ticket(tid)
        if not ticket:return self.notify("Өтінім табылмады.")
        dialog=TicketDialog(self.db.list_assets(),ticket=ticket,parent=self)
        signed_in = hasattr(self, "accounts")
        if signed_in:
            dialog.actor.setText(self.accounts.require(self.token, admin=True)["full_name"])
            dialog.actor.setReadOnly(True)
        if ticket.get("mobile_photo_path"):
            from .mobile_qr_dialog import show_ticket_photo
            def open_photo():
                try:
                    path = self.campus.ticket_photo(tid)
                    if path is None:
                        raise ValueError("Фото файлы табылмады.")
                    show_ticket_photo(path, tid, dialog)
                except (ValueError, OSError) as exc:
                    dialog.error_label.setText(str(exc))
            dialog.layout.insertWidget(dialog.layout.count()-1, action("Тіркелген фотоны ашу", open_photo, "photo", color=self.theme["colors"]["primary"]))
        def send_reply(message):
            actor = self.accounts.require(self.token, admin=True)["full_name"]
            self.campus.reply_to_client(tid, actor, message)
            self.notify("Жауап клиентке жіберілді.")

        can_reply = signed_in and ticket["reporter_user_id"] is not None and ticket["status"] != "Аяқталды"
        dialog.add_activity(lambda: self.campus.ticket_events(tid), send_reply if can_reply else None)
        while dialog.exec()==QDialog.DialogCode.Accepted:
            open_act = dialog.act_requested
            dialog.act_requested = False
            try:
                v=dialog.values()
                if signed_in:
                    v["actor"] = self.accounts.require(self.token, admin=True)["full_name"]
                draft = dialog.reply.toPlainText() if dialog.reply is not None else ""
                self.campus.update_ticket(tid,expected=ticket,client_reply=draft,**{k:v[k] for k in ["status","assignee","priority","resolution","actor","blocks_use"]})
            except TicketConflict as exc:
                self.refresh_campus();self.notify(str(exc));return
            except ValueError as exc:
                dialog.error_label.setText(tr(str(exc)))
                continue
            self.refresh_campus()
            self.notify("Өтінім күйі және тарихы сақталды.")
            if open_act:
                self.open_repair_act(tid)
            return

    # ----- Map and readiness -----
    def _build_map(self):
        content,layout=page();tools=QHBoxLayout()
        self.building_filter=QComboBox();self.floor_filter=QComboBox()
        watch_language(self.floor_filter, self._translate_floors)
        self.building_filter.currentTextChanged.connect(self.rebuild_floor_filter);self.floor_filter.currentIndexChanged.connect(self.render_map)
        tools.addWidget(label("Ғимарат"));tools.addWidget(self.building_filter,1)
        tools.addWidget(label("Қабат"));tools.addWidget(self.floor_filter)
        tools.addWidget(action("Бөлме қосу",self.new_room,"plus",True));layout.addLayout(tools)
        layout.addWidget(label("Сызбалық орналасу: нақты AIU қабат жоспары емес. Бөлмелер тізілімдегі орындардан алынады; корпус пен қабатты баптауға болады.","muted",True))
        box,bl=card();self.room_map=RoomMap();self.room_map.roomClicked.connect(self.select_room);bl.addWidget(self.room_map);layout.addWidget(box)
        details,dl=card("Таңдалған бөлме")
        bar=QHBoxLayout();self.room_title=label("Картадан бөлме таңдаңыз","section");bar.addWidget(self.room_title,1)
        bar.addWidget(action("Бөлмені баптау",self.edit_current_room,"settings"));dl.addLayout(bar)
        self.room_details=label("","muted",True);dl.addWidget(self.room_details)
        self.room_assets=table(["Штрихкод","Жабдық","Күйі","Жағдай /100","Жауапты тұлға"], translated_columns=(2,))
        self.room_assets.doubleClicked.connect(lambda _:self.open_passport(self._selected_id(self.room_assets)))
        dl.addWidget(self.room_assets);layout.addWidget(details)
        self._add_page(content)

    def _build_readiness(self):
        content,layout=page();top=QHBoxLayout()
        top.addWidget(label("Қажетті орындар және нақты дайын компьютерлер","section"),1)
        top.addWidget(action("Картаға өту",lambda:self.navigate(9),"map"));top.addWidget(action("CSV экспорт",self.export_readiness,"download"))
        layout.addLayout(top)
        layout.addWidget(label("Дайын компьютер: қолданыста + күйі ≥60/100 + ашық бұғаттаушы өтінім жоқ. Пайыз = дайын компьютер / қажет орын × 100. Монитор, принтер және қоймадағы техника орын ретінде саналмайды.","muted",True))
        self.readiness_summary=label("","badge");layout.addWidget(self.readiness_summary)
        self.readiness_content=QWidget();self.readiness_grid=QGridLayout(self.readiness_content)
        self.readiness_grid.setContentsMargins(0,0,0,0);self.readiness_grid.setSpacing(14)
        layout.addWidget(self.readiness_content);layout.addStretch();self._add_page(content)

    def refresh_rooms(self):
        if not hasattr(self,"building_filter"):return
        self.campus.sync_rooms();rooms=self.campus.rooms();prev=self.building_filter.currentText()
        self.building_filter.blockSignals(True);self.building_filter.clear();self.building_filter.addItems(sorted({r["building"] for r in rooms}))
        i=self.building_filter.findText(prev)
        if i>=0:self.building_filter.setCurrentIndex(i)
        self.building_filter.blockSignals(False);self.rebuild_floor_filter()
        if hasattr(self,"readiness_grid"):
            clear_layout(self.readiness_grid);rows=self.campus.readiness();c=self.theme["colors"]
            required=sum(r["required_seats"] for r in rows)
            covered=sum(min(r["ready"],r["required_seats"]) for r in rows if r["required_seats"]>0)
            configured=sum(r["required_seats"]>0 for r in rows)
            self.readiness_summary.setText(f"Бапталған: {configured}/{len(rows)} бөлме · Қамтылған: {covered}/{required} жоспарлы орын" if required else "Қажетті компьютер орындарын «Баптау» арқылы енгізіңіз. Пайыз әзірге есептелмейді.")
            for i,r in enumerate(rows):
                box,bl=card();header=QHBoxLayout();header.addWidget(record_label(r["name"],"section",True),1)
                color=c["muted"] if r["percent"] is None else c["success"] if r["percent"]>=90 else c["warning"] if r["percent"]>=70 else c["danger"]
                header.addWidget(pill("—" if r["percent"] is None else f"{r['percent']:.0f}%",color,c["card"]));bl.addLayout(header)
                description = tr("{building} · {floor}-қабат · {kind}").format(
                    building=r["building"],floor=r["floor"],kind=tr(r["kind"]))
                bl.addWidget(record_label(description,"caption",True))
                progress=SmoothProgress();progress.setStyleSheet(f"QProgressBar::chunk {{background:{color};}}")
                bl.addWidget(progress);progress.go(r["percent"] or 0)
                bl.addWidget(label(f"Дайын {r['ready']} / Қажетті {r['required_seats']}\nТіркелген компьютер: {r['computers']} · Ашық өтінім: {r['tickets']}","muted",True))
                if r["room_blocked"]:bl.addWidget(pill("Бөлмені пайдалануға кедергі бар",c["danger"],c["card"]))
                actions=QHBoxLayout();actions.addWidget(action("Бөлмені ашу",lambda checked=False,rid=r["id"]:self.go_room(rid),"arrow",color=c["primary"]))
                actions.addWidget(action("Баптау",lambda checked=False,rid=r["id"]:self.edit_room(rid),"settings",color=c["primary"]));bl.addLayout(actions)
                self.readiness_grid.addWidget(box,i//2,i%2)
            if not rows:self.readiness_grid.addWidget(label("Бөлме жоқ. Алдымен карта бөлімінде бөлме қосыңыз.","muted",True),0,0)

    def rebuild_floor_filter(self,*args):
        current=self.floor_filter.currentData();building=self.building_filter.currentText()
        floors=sorted({r["floor"] for r in self.campus.rooms() if r["building"]==building})
        self.floor_filter.blockSignals(True);self.floor_filter.clear()
        for f in floors:self.floor_filter.addItem(tr(f"{f}-қабат"),f)
        i=self.floor_filter.findData(current)
        if i>=0:self.floor_filter.setCurrentIndex(i)
        self.floor_filter.blockSignals(False);self.render_map()

    def _translate_floors(self):
        for index in range(self.floor_filter.count()):
            floor = self.floor_filter.itemData(index)
            self.floor_filter.setItemText(index, tr(f"{floor}-қабат"))

    def render_map(self,*args):
        if not hasattr(self,"room_map"):return
        rows=[r for r in self.campus.readiness() if r["building"]==self.building_filter.currentText() and r["floor"]==self.floor_filter.currentData()]
        if self.current_room_id not in {r["id"] for r in rows}:
            self.current_room_id=rows[0]["id"] if rows else None
        self.room_map.set_data(rows,self.theme["colors"],self.current_room_id)
        self.render_room_detail()

    def select_room(self,rid):
        self.current_room_id=rid;self.render_map()

    def render_room_detail(self):
        room=next((r for r in self.campus.readiness() if r["id"]==self.current_room_id),None)
        self.room_title.setProperty("i18nSkipText", room is not None)
        if not room:
            self.room_title.setText("Картадан бөлме таңдаңыз");self.room_details.setText("");set_rows(self.room_assets,[]);return
        self.room_title.setText(room["name"])
        score=tr("Орын саны бапталмаған") if room["percent"] is None else tr("Дайындық {score}% · {ready}/{total} орын").format(score=f"{room['percent']:.0f}",ready=room['ready'],total=room['required_seats'])
        self.room_details.setText(tr("{score} · {tickets} ашық өтінім\nЖауапты: {contact}").format(
            score=score, tickets=room["tickets"], contact=room["contact"] or tr("көрсетілмеген")))
        assets=room["assets"];set_rows(self.room_assets,[[a["barcode"],a["name"],a["status"],a["condition_score"],a["owner"]] for a in assets],[a["id"] for a in assets])
        self.room_assets.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeMode.Stretch)

    def new_room(self):self.edit_room(None)
    def edit_current_room(self):self.edit_room(self.current_room_id)

    def edit_room(self,rid):
        room=next((r for r in self.campus.rooms() if r["id"]==rid),None)
        dialog=RoomDialog(room,parent=self)
        while dialog.exec()==QDialog.DialogCode.Accepted:
            try:
                self.current_room_id=self.campus.save_room(dialog.values(),rid);self.refresh_campus();self.notify("Бөлме параметрлері сақталды.");return
            except ValueError as exc:dialog.error_label.setText(str(exc))

    def go_room(self,rid):
        r=next((r for r in self.campus.rooms() if r["id"]==rid),None)
        if not r:return
        self.navigate(9);self.building_filter.setCurrentText(r["building"])
        i=self.floor_filter.findData(r["floor"])
        if i>=0:self.floor_filter.setCurrentIndex(i)
        self.select_room(rid)

    def export_readiness(self):
        dest,_=QFileDialog.getSaveFileName(self,tr("Дайындық есебін сақтау"),"AIU_Readiness.csv","CSV (*.csv)")
        if not dest:return
        try:
            with open(dest,"w",newline="",encoding="utf-8-sig") as f:
                w=csv.writer(f,delimiter=";");w.writerow(["Бөлме","Ғимарат","Қабат","Қажетті орын","Компьютер","Дайын","Пайыз","Ашық өтінім"])
                for r in self.campus.readiness():
                    w.writerow([r["name"],r["building"],r["floor"],r["required_seats"],r["computers"],r["ready"],"" if r["percent"] is None else round(r["percent"],1),r["tickets"]])
            self.notify("Дайындық есебі CSV ретінде сақталды.")
        except OSError as exc:self.error(exc)

    # ----- Passport -----
    def _build_passport(self):
        content,layout=page();tools=QHBoxLayout();self.passport_select=QComboBox()
        self.passport_select.setMinimumWidth(200);self.passport_select.currentIndexChanged.connect(self._passport_selection)
        tools.addWidget(self.passport_select,1);tools.addWidget(action("Паспорт PDF",self.export_passport,"download"))
        self.passport_qr_button = action("QR-код", lambda: self.show_mobile_qr(self.current_passport_id), "qr")
        self.passport_qr_button.setToolTip("Осы жабдықты телефонмен ашу")
        tools.addWidget(self.passport_qr_button)
        tools.addWidget(action("Ақау тіркеу",lambda:self.new_ticket(asset_id=self.current_passport_id),"ticket",True));layout.addLayout(tools)
        row=QHBoxLayout();row.setSpacing(16)
        left,ll=card();self.equipment_art=EquipmentArt();ll.addWidget(self.equipment_art)
        ll.addWidget(action("Фото таңдау",self.choose_asset_photo,"photo"))
        self.passport_barcode=QSvgWidget();self.passport_barcode.setMinimumHeight(90);self.passport_barcode.setMaximumHeight(125)
        ll.addWidget(self.passport_barcode);self.passport_code=label("","badge");ll.addWidget(self.passport_code)
        ll.addWidget(action("Жапсырма шығару",self.passport_label,"scan"));row.addWidget(left,2)
        right,rl=card();self.passport_name=label("Жабдық таңдаңыз","title",True);rl.addWidget(self.passport_name)
        self.passport_state=label("","badge");rl.addWidget(self.passport_state)
        self.passport_info=QTextEdit();self.passport_info.setReadOnly(True);self.passport_info.setMinimumHeight(200);rl.addWidget(self.passport_info)
        btns=QHBoxLayout();btns.addWidget(action("Мәліметтер",self.edit_passport_profile,"edit"));btns.addWidget(action("Күйді өлшеу",lambda:self.add_observation(self.current_passport_id),"health"));rl.addLayout(btns)
        row.addWidget(right,3);layout.addLayout(row)
        tabs=QTabWidget();self.passport_history=QTextEdit();self.passport_history.setReadOnly(True)
        self.passport_tickets=table(["№","Өтінім","Күйі","Маңыздылық","Орындаушы"], translated_columns=(2,3))
        self.passport_tickets.doubleClicked.connect(lambda _:self.edit_ticket(self._selected_id(self.passport_tickets)))
        self.passport_ai=QTextEdit();self.passport_ai.setReadOnly(True)
        documents=QWidget();dl=QVBoxLayout(documents)
        self.passport_documents=table(["Файл","Қосылған күні"]);self.passport_documents.doubleClicked.connect(lambda _:self.open_document())
        dl.addWidget(self.passport_documents);dr=QHBoxLayout();dr.addWidget(action("Құжат тіркеу",self.attach_document,"plus"));dr.addWidget(action("Таңдалғанды ашу",self.open_document,"file"));dl.addLayout(dr)
        tabs.addTab(self.passport_history,"Оқиға тарихы");tabs.addTab(self.passport_tickets,"Өтінімдер");tabs.addTab(self.passport_ai,"ЖИ ұсынысы");tabs.addTab(documents,"Құжаттар")
        tabs.setMinimumHeight(290);layout.addWidget(tabs)
        layout.addWidget(label("Фотолар мен тіркелген құжаттар data/media бумасына көшіріледі. Толық резервтік көшірмеде бұл буманы да сақтаңыз.","caption",True))
        self._add_page(content)

    def fill_asset_selectors(self):
        assets=self.db.list_assets()
        for name in ["passport_select","health_select"]:
            combo=getattr(self,name,None)
            if combo is None:continue
            selected=self.current_passport_id if name=="passport_select" else combo.currentData()
            combo.blockSignals(True);combo.clear()
            for a in assets:combo.addItem(f"{a['barcode']} · {a['name']}",a["id"])
            i=combo.findData(selected)
            if i>=0:combo.setCurrentIndex(i)
            combo.blockSignals(False)
        if hasattr(self,"passport_select"):self.current_passport_id=self.passport_select.currentData()

    def _passport_selection(self,*args):
        self.current_passport_id=self.passport_select.currentData();self.refresh_passport()

    def open_passport(self,aid):
        if aid is None:return self.notify("Алдымен жабдық таңдаңыз.")
        if not self.db.get_asset(aid):return self.notify("Жабдық табылмады.")
        self.current_passport_id=aid;self.fill_asset_selectors();self.navigate(10)

    def refresh_passport(self):
        if not hasattr(self,"passport_name"):return
        aid=self.current_passport_id;a=self.db.get_asset(aid) if aid else None
        self.passport_name.setProperty("i18nSkipText", a is not None)
        self.passport_qr_button.setEnabled(a is not None)
        if not a:
            self.passport_name.setText("Жабдық таңдаңыз");self.passport_info.clear();self.passport_state.setText("")
            self.passport_code.setText("");self.passport_barcode.hide();self.passport_history.clear();self.passport_ai.clear()
            set_rows(self.passport_tickets,[]);set_rows(self.passport_documents,[])
            self.equipment_art.set_data(None,"ДК",self.theme["colors"]);return
        profile=self.campus.profile(aid)
        path=self.campus.resolve_media(profile["photo_path"]) if profile["photo_path"] else None
        self.equipment_art.set_data(path,a["category"],self.theme["colors"])
        self.passport_name.setText(a["name"])
        self.passport_state.setText(tr("{status} · Техникалық күйі {score}/100").format(status=tr(a["status"]),score=a["condition_score"]))
        self.passport_code.setText(a["barcode"])
        from .barcodes import barcode_svg
        self.passport_barcode.load(barcode_svg(a["barcode"]));self.passport_barcode.show()
        info=[("Инвентарлық №",a["inventory_no"]),("Сериялық №",a["serial_no"]),("Орналасуы",a["location"]),
              ("Бөлім",a["department"]),("Жауапты тұлға",a["owner"]),("Сатып алу күні",a["purchase_date"] or tr("Көрсетілмеген")),
              ("Кепілдік аяқталуы",profile["warranty_until"] or tr("Көрсетілмеген")),("Ауыстыру құны",money(a["replacement_cost"])+" ₸")]
        html='<table cellspacing="0" cellpadding="7" width="100%">'+"".join(f'<tr><td style="color:{self.theme["colors"]["muted"]}">{escape(tr(k))}</td><td><b>{escape(str(v))}</b></td></tr>' for k,v in info)+"</table>"
        if profile["notes"]:html+="<p>"+escape(profile["notes"]).replace("\n","<br>")+"</p>"
        self.passport_info.setHtml(html)
        self.passport_history.setPlainText(self.history_text(aid))
        tickets=self.campus.tickets(asset_id=aid)
        set_rows(self.passport_tickets,[[f"IT-{t['id']:04d}",t["title"],t["status"],t["priority"],t["assignee"]] for t in tickets],[t["id"] for t in tickets])
        result=self.engine.predict(a)
        self.passport_ai.setHtml(prediction_html(result,a,translate=tr))
        docs=self.campus.documents(aid);set_rows(self.passport_documents,[[d["title"],d["added_at"][:10]] for d in docs],[d["id"] for d in docs])

    def history_text(self,aid):
        history=[]
        for event in self.db.asset_history(aid):
            # Audit schema varies only in naming between existing releases.
            stamp=event.get("created_at",event.get("timestamp",event.get("at","")))
            action_name = {"add": "Қосу", "create": "Тіркеу", "update": "Өзгерту", "move": "Жабдықты өткізу",
                           "seed": "Оқу үлгісі", "scan_seen": "Түгендеуде оқылды", "import_add": "Импортпен тіркеу",
                           "import_update": "Импортпен өзгерту", "barcode_migration": "Штрихкод беру"}.get(event.get("action"),event.get("action",""))
            text=f"{str(stamp)[:19]} · {tr(action_name)}"
            if event.get("details"):text+="\n"+str(event["details"])
            before=event.get("before_json");after=event.get("after_json")
            try:
                before=json.loads(before) if isinstance(before,str) else before or {}
                after=json.loads(after) if isinstance(after,str) else after or {}
                captions={"location":"Орналасуы","owner":"Жауапты","status":"Күйі","condition_score":"Техникалық күйі","barcode":"Штрихкод","department":"Бөлім"}
                changes=[]
                for key, caption in captions.items():
                    if before.get(key) == after.get(key):continue
                    old, new = before.get(key, "—"), after.get(key, "—")
                    if key == "status":old, new = tr(old or "—"), tr(new or "—")
                    changes.append(f"{tr(caption)}: {old} → {new}")
                if changes:text+="\n"+"\n".join(changes)
            except (ValueError,TypeError):pass
            history.append(text)
        return "\n\n".join(history) or tr("Өзгерістер тарихы әзірге жоқ.")

    def choose_asset_photo(self):
        if not self.current_passport_id:return self.notify("Жабдық таңдаңыз.")
        path,_=QFileDialog.getOpenFileName(self,tr("Жабдық фотосын таңдау"),"",tr("Суреттер (*.png *.jpg *.jpeg *.webp)"))
        if not path:return
        try:
            if QPixmap(path).isNull():raise ValueError("Бұл сурет ашылмады. Басқа PNG немесе JPG таңдаңыз.")
            rel=self.campus.import_media(path,photo=True);profile=self.campus.profile(self.current_passport_id)
            self.campus.save_profile(self.current_passport_id,profile["warranty_until"],profile["notes"],rel)
            self.refresh_passport();self.notify("Фото жобаға көшіріліп, паспортқа сақталды.")
        except (OSError,ValueError) as exc:self.error(exc)

    def edit_passport_profile(self):
        if not self.current_passport_id:return
        dialog=ProfileDialog(self.campus.profile(self.current_passport_id),self)
        while dialog.exec()==QDialog.DialogCode.Accepted:
            try:
                self.campus.save_profile(self.current_passport_id,dialog.warranty.text(),dialog.notes.toPlainText())
                self.refresh_passport();return
            except ValueError as exc:dialog.error_label.setText(str(exc))

    def passport_label(self):
        if not self.current_passport_id:return
        from .barcode_labels import BarcodeLabelsDialog
        a=self.db.get_asset(self.current_passport_id)
        if a:
            BarcodeLabelsDialog([a],parent=self).exec()

    def attach_document(self):
        if not self.current_passport_id:return
        path,_=QFileDialog.getOpenFileName(self,tr("Құжат тіркеу"),"",tr("Құжаттар (*.pdf *.txt *.png *.jpg *.jpeg *.webp *.docx)"))
        if not path:return
        try:self.campus.attach_document(self.current_passport_id,path);self.refresh_passport();self.notify("Құжат сақталды.")
        except (OSError,ValueError) as exc:self.error(exc)

    def open_document(self):
        docid=self._selected_id(self.passport_documents)
        doc=next((d for d in self.campus.documents(self.current_passport_id) if d["id"]==docid),None) if self.current_passport_id else None
        if not doc:return
        try:
            path=self.campus.resolve_media(doc["relative_path"])
            if not path.is_file():raise ValueError("Тіркелген файл табылмады. data/media бумасын тексеріңіз.")
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):raise ValueError("Бұл файлды ашатын бағдарлама табылмады.")
        except ValueError as exc:self.error(exc)

    def export_passport(self):
        a=self.db.get_asset(self.current_passport_id) if self.current_passport_id else None
        if not a:return
        dest,_=QFileDialog.getSaveFileName(self,tr("Цифрлық паспортты сақтау"),f"AIU_Passport_{a['id']}.pdf","PDF (*.pdf)")
        if not dest:return
        try:self.write_passport_pdf(dest,a["id"]);self.notify("Паспорт PDF ретінде сақталды.")
        except Exception as exc:self.error(exc)

    def write_passport_pdf(self,path,aid):
        a=self.db.get_asset(aid)
        if not a:raise ValueError("Жабдық табылмады.")
        profile=self.campus.profile(aid)
        html=(f"<h1>AIU Campus IT · {tr('Цифрлық паспорт')}</h1>"
              f"<p>{tr('Астана халықаралық университетіне арналған оқу жобасы')} · {date.today():%d.%m.%Y}</p><h2>{escape(a['name'])}</h2>")
        if profile["photo_path"]:
            src=QUrl.fromLocalFile(str(self.campus.resolve_media(profile["photo_path"]))).toString()
            html+=f'<img src="{escape(src,quote=True)}" width="280"><br>'
        html+='<table border="1" cellspacing="0" cellpadding="7" width="100%">'
        for k,title in [("inventory_no","Инвентарлық №"),("barcode","Штрихкод"),("serial_no","Сериялық №"),("category","Санат"),("department","Бөлім"),("owner","Жауапты"),("location","Орналасуы"),("status","Күйі"),("condition_score","Жағдай /100")]:
            value=tr(a[k]) if k in ("status","category") else str(a[k])
            html+=f"<tr><td>{tr(title)}</td><td>{escape(value)}</td></tr>"
        html+=f"<tr><td>{tr('Кепілдік')}</td><td>{escape(profile['warranty_until'] or tr('Көрсетілмеген'))}</td></tr></table>"
        if profile["notes"]:html+="<p>"+escape(profile["notes"]).replace("\n","<br>")+"</p>"
        result=self.engine.predict(a)
        html+=prediction_html(result,a,translate=tr)
        tickets=self.campus.tickets(asset_id=aid)
        if tickets:
            html+=f"<h2>{tr('Өтінімдер тарихы')}</h2>"+"".join(f"<p><b>IT-{t['id']:04d}</b> {escape(t['title'])} · {escape(tr(t['status']))}<br>{escape(t['resolution'])}</p>" for t in tickets)
        doc=QTextDocument();doc.setDefaultStyleSheet('body {font-family:"Segoe UI","DejaVu Sans";font-size:10pt;color:#233D50;} h1 {font-size:18pt;} td {padding:5px;}')
        doc.setHtml(html);printer=QPrinter(QPrinter.PrinterMode.HighResolution);printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4));printer.setOutputFileName(str(path));doc.print_(printer)

    # ----- Health history and explainable model -----
    def _build_health(self):
        content,layout=page();tools=QHBoxLayout();self.health_select=QComboBox()
        self.health_select.currentIndexChanged.connect(self.refresh_health);tools.addWidget(self.health_select,1)
        tools.addWidget(action("Өлшем енгізу",lambda:self.add_observation(self.health_select.currentData()),"plus",True));layout.addLayout(tools)
        row=QHBoxLayout();row.setSpacing(16)
        chart,cl=card("Техникалық күйдің өзгеруі")
        cl.addWidget(label("Қою сызық — тіркелген өлшем. Үзік сызық — шартты экстраполяция.","caption",True))
        self.health_chart=TrendChart();cl.addWidget(self.health_chart);self.health_trend_message=label("","muted",True);cl.addWidget(self.health_trend_message);row.addWidget(chart,3)
        prediction,pl=card("ЖИ ұсынысы")
        self.health_result=label("","section",True);pl.addWidget(self.health_result)
        self.health_priority=label("","metric");pl.addWidget(self.health_priority)
        pl.addWidget(label("Жаңартуға қатысты оқу басымдығы /100\nАқау ықтималдығы емес.","caption",True))
        self.health_bar=SmoothProgress();pl.addWidget(self.health_bar)
        self.health_model_note=label("","muted",True);pl.addWidget(self.health_model_note)
        pl.addWidget(action("Паспортты ашу",lambda:self.open_passport(self.health_select.currentData()),"passport"));pl.addStretch();row.addWidget(prediction,2)
        layout.addLayout(row)
        detail,dl=card("Неге осындай ұсыныс берілді?")
        self.health_explanation=QTextEdit();self.health_explanation.setReadOnly(True);self.health_explanation.setMinimumHeight(300);dl.addWidget(self.health_explanation);layout.addWidget(detail)
        measurements,ml=card("Тіркелген өлшемдер")
        self.health_table=table(["Күні","Күй /100","Жөндеу /12 ай","Тоқтау сағаты","Дерек көзі","Ескертпе"], translated_columns=(4,))
        ml.addWidget(self.health_table);layout.addWidget(measurements)
        layout.addWidget(label("Модель синтетикалық деректермен оқытылған. Тренд — бөлек сызықтық есеп, оқытылған ақау моделі емес. Соңғы шешімді жауапты IT маманы қабылдайды.","warning",True))
        self._add_page(content)

    def refresh_health(self,*args):
        if not hasattr(self,"health_chart"):return
        aid=self.health_select.currentData();a=self.db.get_asset(aid) if aid else None
        if not a:
            self.health_chart.set_data([],self.theme["colors"]);self.health_result.setText("Жабдық таңдаңыз")
            self.health_priority.setText("—");self.health_bar.go(0);self.health_model_note.setText("");self.health_explanation.clear();self.health_trend_message.setText("");set_rows(self.health_table,[]);return
        obs=self.campus.observations(aid);trend=trend_analysis(obs)
        self.health_chart.set_data(trend["points"],self.theme["colors"],trend.get("projected_condition"))
        message=tr(trend["message"])
        if trend["available"]:
            projection = tr("Соңғы өлшемнен +30 күн: {condition}/100 · Күніне {points} ұпай.")
            message = projection.format(condition=trend["projected_condition"], points=f"{trend['slope_per_day']:+.2f}") + "\n" + message
        if any(o["source"]=="demo" for o in obs):
            message = tr("ОҚУ ҮЛГІСІ: тарихта синтетикалық демонстрациялық өлшемдер бар.") + "\n" + message
        self.health_trend_message.setText(message)
        r=self.engine.predict(a);self.health_result.setText(tr(r["label"]))
        self.health_priority.setText(f"{r['priority_score']:.0f}");self.health_bar.go(r["priority_score"])
        self.health_model_note.setText(tr("Модель жапырағындағы басым сынып үлесі: {p}. Бұл калибрленген сенімділік емес.").format(p=f"{r['confidence']:.0%}"))
        self.health_explanation.setHtml(prediction_html(r,a,translate=tr))
        set_rows(self.health_table,[[o["recorded_on"],o["condition_score"],o["repairs_12m"],o["downtime_hours"],{"manual":"Қолмен","inventory":"Тізілім кесіндісі","demo":"ОҚУ ҮЛГІСІ"}.get(o["source"],o["source"]),o["note"]] for o in obs])

    def add_observation(self,aid):
        if not aid:return self.notify("Алдымен жабдық таңдаңыз.")
        a=self.db.get_asset(aid)
        if not a:return
        dialog=ObservationDialog(a,self)
        while dialog.exec()==QDialog.DialogCode.Accepted:
            try:
                self.campus.record_observation(aid,**dialog.values());self.refresh_data();self.notify("Өлшем сақталды. Бүгінгі өлшем болса, тізілім де жаңартылды.");return
            except ValueError as exc:dialog.error_label.setText(str(exc))

    @staticmethod
    def _selected_id(t):
        r=t.currentRow()
        return t.item(r,0).data(Qt.ItemDataRole.UserRole) if r>=0 and t.item(r,0) else None
