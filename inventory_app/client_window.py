"""Client workspace for campus IT requests and personal account settings."""

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractButton, QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout, QLineEdit, QMainWindow,
    QPlainTextEdit, QTabWidget, QVBoxLayout, QWidget,
)

from .account_dialogs import AsyncDialog, ChangePasswordDialog, password_field
from .accounts import AccountError
from .campus_service import PRIORITIES, TICKET_STATUSES
from .client_appearance import ClientAppearanceDialog
from .client_portal import ClientPortal
from .client_shell import ClientNavigation, workspace_css
from .client_ui_pages import EquipmentPage, OverviewPage, configure_grid, selected_id, set_rooms
from .i18n_choices import set_translated_choices
from .i18n import language_selector, local_time, tr, watch_language
from .premium_widgets import action, icon, premium_css
from .ticket_history import event_text
from .themes import foreground, stylesheet
from .widgets import button, card, label, set_rows, table


class _VerifyEmailDialog(AsyncDialog):
    def __init__(self, accounts, token, email, parent):
        super().__init__(parent)
        self.accounts, self.token = accounts, token
        self.setWindowTitle("Поштаны растау немесе ауыстыру")
        layout = QVBoxLayout(self)
        body = QWidget()
        form = QFormLayout(body)
        self.email = QLineEdit(email)
        self.email.setMaxLength(254)
        form.addRow("Расталатын пошта", self.email)
        self.password = password_field(form, "Қазіргі құпиясөз")
        self.code = QLineEdit()
        self.code.setMaxLength(8)
        self.code.setPlaceholderText("8 сан · 10 минут")
        form.addRow("Поштадағы код", self.code)
        layout.addWidget(body)
        row = QHBoxLayout()
        send = button("Код жіберу", self.send)
        confirm = button("Кодты растау", self.confirm, "primary")
        row.addWidget(send)
        row.addWidget(confirm)
        layout.addLayout(row)
        layout.addWidget(self.feedback)
        layout.addWidget(self.busy)
        self.controls = [body, send, confirm]
        self.resize(500, 260)

    def send(self):
        email, password = self.email.text(), self.password.text()
        self.password.clear()
        self.perform(lambda: self.accounts.request_verification(self.token, email, password),
                     self.set_feedback)

    def confirm(self):
        email, code = self.email.text(), self.code.text()
        self.perform(lambda: self.accounts.confirm_email(self.token, email, code),
                     lambda _: self.accept())


class ClientWindow(QMainWindow):
    sessionClosed = Signal(bool)

    def __init__(self, raw_db, project_dir, accounts, token, mailer):
        super().__init__()
        self.accounts, self.token = accounts, token
        self.portal = ClientPortal(raw_db, project_dir, accounts, token)
        self.user = self.portal.current_user()
        self._return_to_login = False
        self._expired = False
        self._records = {}
        self._asset = None
        self._detail_id = None
        self._drafts = {}
        self._events = []
        self._notice = ""
        self.setWindowTitle("AIU Campus IT · Клиент кабинеті")
        self._closed = False
        # Let a resize reach the compact rail before Qt applies the wide layout's size hint.
        self.setMinimumWidth(760)
        self.resize(1090, 720)

        body = QWidget()
        body.setObjectName("root")
        outer = QHBoxLayout(body)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.navigation = ClientNavigation(self)
        self.user_chip = self.navigation.user_name
        outer.addWidget(self.navigation)
        main = QVBoxLayout()
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)
        outer.addLayout(main, 1)

        toolbar = QFrame()
        toolbar.setObjectName("clientCommandBar")
        tools = QHBoxLayout(toolbar)
        tools.setContentsMargins(18, 9, 15, 9)
        tools.setSpacing(8)
        self.page_title = label("", "clientPageTitle")
        self.page_title.setProperty("i18nSkipText", True)
        tools.addWidget(self.page_title, 1)
        self.appearance_button = action("Дизайн", self.open_appearance, "settings")
        self.appearance_button.setObjectName("clientAppearance")
        self.appearance_button.setToolTip("Кабинет дизайнын өзгерту")
        tools.addWidget(self.appearance_button)
        self.language_box = language_selector(self)
        tools.addWidget(self.language_box)
        main.addWidget(toolbar)

        content = QVBoxLayout()
        content.setContentsMargins(12, 10, 12, 10)
        content.setSpacing(5)
        main.addLayout(content, 1)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("clientPages")
        self.tabs.setDocumentMode(True)
        self.overview = OverviewPage(project_dir)
        self.catalog_page = EquipmentPage()
        self.tickets_page = self._tickets_page()
        self.new_ticket_page = self._new_ticket_page()
        self.profile_page = self._profile_page()
        pages = (self.overview, self.tickets_page, self.catalog_page, self.new_ticket_page, self.profile_page)
        for page, (caption, _) in zip(pages, self.navigation.pages):
            self.tabs.addTab(page, caption)
        self.tabs.tabBar().hide()
        self.navigation.pageRequested.connect(self.tabs.setCurrentIndex)
        self.navigation.logoutRequested.connect(self.logout)
        self.overview.createRequested.connect(lambda: self.tabs.setCurrentWidget(self.new_ticket_page))
        self.overview.catalogRequested.connect(self.open_catalog_room)
        self.overview.ticketRequested.connect(self.open_ticket)
        self.overview.statusRequested.connect(self.open_ticket_status)
        self.catalog_page.filtersChanged.connect(self.refresh_catalog)
        self.catalog_page.selectionRequested.connect(self.choose_equipment)
        content.addWidget(self.tabs, 1)
        self.feedback = label("", "clientNotice", True)
        self.feedback.setAccessibleName("Операция нәтижесі")
        self.feedback.hide()
        content.addWidget(self.feedback)
        self.setCentralWidget(body)
        self.new_shortcut = QShortcut(QKeySequence.StandardKey.New, self)
        self.new_shortcut.activated.connect(lambda: self.tabs.setCurrentWidget(self.new_ticket_page))
        self.search_shortcut = QShortcut(QKeySequence.StandardKey.Find, self)
        self.search_shortcut.activated.connect(self.focus_search)
        watch_language(self, self._translate_header)
        watch_language(self, self._translate_notice)
        watch_language(self, self._render_activity)
        self.apply_theme(self.portal.appearance_theme())
        self.navigation.select(0)
        self._translate_header()
        self.session_timer = QTimer(self)
        self.session_timer.timeout.connect(self.check_session)
        self.refresh_profile()
        self.refresh_rooms()
        self.refresh_tickets()
        self.tabs.currentChanged.connect(self._tab_changed)
        self.session_timer.start(1000)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "tabs"):
            self._fit_navigation()

    def _fit_navigation(self):
        full_width = max(960, 230 + self.tabs.minimumSizeHint().width())
        self.navigation.set_compact(self.width() < full_width)

    def _translate_header(self):
        current = self.tabs.currentIndex()
        self.page_title.setText(tr(self.navigation.pages[current][0]))
        self._fit_navigation()

    def apply_theme(self, theme):
        self.theme = theme
        self.setStyleSheet(stylesheet(theme) + premium_css(theme) + workspace_css(theme))
        self._fit_navigation()
        colors = theme["colors"]
        self.navigation.apply_colors(colors)
        for control in self.findChildren(QAbstractButton):
            glyph = control.property("glyph")
            if glyph:
                tint = foreground(colors["primary"]) if control.objectName() == "primary" else colors["primary"]
                control.setIcon(icon(glyph, tint))

    def open_appearance(self):
        if not self.check_session():
            return
        dialog = ClientAppearanceDialog(self.portal, parent=self)
        dialog.themePreviewed.connect(self.apply_theme)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.notify("Кабинет дизайны сақталды.")
        dialog.deleteLater()

    def focus_search(self):
        if self.tabs.currentWidget() == self.tickets_page:
            field = self.ticket_search
        else:
            self.tabs.setCurrentWidget(self.catalog_page)
            field = self.catalog_page.search
        field.setFocus()
        field.selectAll()

    def open_ticket_status(self, status):
        self.ticket_search.clear()
        self.ticket_status.setCurrentIndex(self.ticket_status.findData(status))
        self.tabs.setCurrentWidget(self.tickets_page)

    def _tickets_page(self):
        widget, layout = card()
        tools = QHBoxLayout()
        self.ticket_search = QLineEdit()
        self.ticket_search.setClearButtonEnabled(True)
        self.ticket_search.setPlaceholderText("Өтінімді нөмірі, тақырыбы немесе бөлмесі бойынша іздеу")
        tools.addWidget(self.ticket_search, 1)
        self.ticket_status = QComboBox()
        set_translated_choices(self.ticket_status, ("Барлық күй", *TICKET_STATUSES))
        tools.addWidget(self.ticket_status)
        self.refresh_button = action("Тізімді жаңарту", self.refresh_tickets, "refresh")
        self.new_ticket_button = action("Жаңа өтінім", lambda: self.tabs.setCurrentWidget(self.new_ticket_page), "plus", True)
        tools.addWidget(self.refresh_button)
        tools.addWidget(self.new_ticket_button)
        layout.addLayout(tools)
        self.empty_state = label("", "muted", True)
        self.empty_state.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.empty_state)
        self.tickets_table = table(["№", "Тақырып", "Бөлме", "Күйі", "Соңғы өзгеріс"], translated_columns=(3,))
        configure_grid(self.tickets_table, 1)
        self.tickets_table.horizontalHeader().setSortIndicator(0, Qt.SortOrder.DescendingOrder)
        self.tickets_table.itemSelectionChanged.connect(self._show_details)
        layout.addWidget(self.tickets_table, 1)
        self.ticket_search.textChanged.connect(self._filter_tickets)
        self.ticket_status.currentIndexChanged.connect(self._filter_tickets)

        self.details = QTabWidget()
        self.details.tabBar().setDrawBase(False)
        info = QWidget()
        form = QFormLayout(info)
        self.ticket_meta = label("", "muted", True)
        self.ticket_meta.setProperty("i18nSkipText", True)
        self.description_detail = QPlainTextEdit()
        self.resolution_detail = QPlainTextEdit()
        for field in (self.description_detail, self.resolution_detail):
            field.setReadOnly(True)
            field.setTabChangesFocus(True)
            field.setFixedHeight(54)
        form.addRow(self.ticket_meta)
        form.addRow("Сипаттама", self.description_detail)
        form.addRow("Шешімі / түсіндірме", self.resolution_detail)
        self.details.addTab(info, "Өтінім туралы")

        discussion = QWidget()
        thread = QVBoxLayout(discussion)
        self.activity = QPlainTextEdit()
        self.activity.setReadOnly(True)
        self.activity.setAccessibleName("Өтінім тарихы")
        self.activity.setTabChangesFocus(True)
        thread.addWidget(self.activity)
        comment = QHBoxLayout()
        self.comment_text = QLineEdit()
        self.comment_text.setPlaceholderText("Өтінімге қосымша мәлімет жазыңыз")
        self.comment_text.setMaxLength(2000)
        self.comment_text.returnPressed.connect(self.send_comment)
        comment.addWidget(self.comment_text, 1)
        self.comment_button = button("Хабарлама жіберу", self.send_comment, "primary")
        self.comment_button.setEnabled(False)
        self.comment_text.textChanged.connect(self._update_comment_button)
        comment.addWidget(self.comment_button)
        thread.addLayout(comment)
        self.details.addTab(discussion, "Хат алмасу және тарих")
        layout.addWidget(self.details, 1)
        self.repair_act_button = action("Орындалған жұмыс актісі", self.open_repair_act, "print")
        self.repair_act_button.setObjectName("repairActButton")
        self.repair_act_button.hide()
        layout.addWidget(self.repair_act_button, 0, Qt.AlignmentFlag.AlignRight)
        return widget

    def _new_ticket_page(self):
        widget, layout = card()
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        equipment = QHBoxLayout()
        self.selected_equipment = label("Бөлме бойынша", "muted", True)
        self.selected_equipment.setProperty("i18nSkipText", True)
        equipment.addWidget(self.selected_equipment, 1)
        equipment.addWidget(action("Каталогтан таңдау", lambda: self.tabs.setCurrentWidget(self.catalog_page), "search"))
        self.unlink_button = button("Таңдауды алып тастау", self.clear_equipment)
        self.unlink_button.hide()
        equipment.addWidget(self.unlink_button)
        form.addRow("Жабдық", equipment)
        self.ticket_priority = QComboBox()
        set_translated_choices(self.ticket_priority, PRIORITIES, "Орташа")
        self.ticket_title = QLineEdit()
        self.ticket_title.setMaxLength(160)
        self.ticket_location = QLineEdit()
        self.ticket_location.setMaxLength(160)
        self.ticket_location.setPlaceholderText("Мысалы, 305-аудитория")
        self.ticket_description = QPlainTextEdit()
        self.ticket_description.setPlaceholderText("Не болғанын және қандай көмек қажет екенін жазыңыз.")
        self.ticket_description.setMaximumHeight(185)
        form.addRow("Тақырып", self.ticket_title)
        form.addRow("Бөлме", self.ticket_location)
        form.addRow("Маңыздылық", self.ticket_priority)
        form.addRow("Сипаттама", self.ticket_description)
        layout.addLayout(form)
        self.submit_button = action("Өтінімді жіберу", self.submit_ticket, "check", True)
        self.ticket_title.textChanged.connect(self._update_submit_button)
        self.ticket_location.textChanged.connect(self._update_submit_button)
        self.ticket_description.textChanged.connect(self._update_submit_button)
        self._update_submit_button()
        layout.addWidget(self.submit_button, 0, Qt.AlignmentFlag.AlignRight)
        layout.addStretch()
        return widget

    def _profile_page(self):
        widget, layout = card()
        form = QFormLayout()
        self.profile_name = QLineEdit()
        self.profile_department = QLineEdit()
        self.profile_name.setMaxLength(100)
        self.profile_department.setMaxLength(100)
        self.profile_email = QLineEdit()
        self.profile_email.setReadOnly(True)
        self.email_status = label("", "muted")
        form.addRow("Аты-жөні", self.profile_name)
        form.addRow("Бөлім", self.profile_department)
        form.addRow("Қазіргі пошта", self.profile_email)
        form.addRow("", self.email_status)
        layout.addLayout(form)
        actions = QHBoxLayout()
        self.profile_save = action("Профильді сақтау", self.save_profile, "check", True)
        self.profile_name.textChanged.connect(self._update_profile_button)
        self.profile_department.textChanged.connect(self._update_profile_button)
        actions.addWidget(self.profile_save)
        actions.addWidget(button("Құпиясөзді өзгерту", self.change_password))
        actions.addStretch()
        layout.addLayout(actions)
        layout.addWidget(button("Поштаны растау немесе ауыстыру", self.verify_email), 0, Qt.AlignmentFlag.AlignLeft)
        layout.addStretch()
        return widget

    def _tab_changed(self, index):
        self.navigation.select(index)
        self._translate_header()
        self.notify("")
        current = self.tabs.widget(index)
        if current in (self.overview, self.catalog_page):
            self.refresh_rooms()
        if current in (self.overview, self.tickets_page):
            self.refresh_tickets()
        elif current == self.catalog_page:
            self.refresh_catalog()
        elif current == self.new_ticket_page:
            self.ticket_title.setFocus()

    def refresh_rooms(self):
        try:
            rooms = self.portal.catalog_rooms()
            self.overview.update_rooms(rooms)
            set_rooms(self.catalog_page.room, rooms)
        except Exception as exc:
            self._error(exc)

    def open_catalog_room(self, location):
        self.catalog_page.open_room(location)
        self.tabs.setCurrentWidget(self.catalog_page)

    def refresh_catalog(self):
        page = self.catalog_page
        try:
            category = page.category.currentData() if page.category.currentIndex() > 0 else ""
            status = page.status.currentData() if page.status.currentIndex() > 0 else ""
            page.update_records(self.portal.catalog(page.search.text(), category, status, page.room.currentData()))
        except Exception as exc:
            self._error(exc)

    def choose_equipment(self, record):
        self._asset = record
        self.selected_equipment.setText(f"{record['inventory_no']} · {record['name']}")
        self.ticket_location.setText(record["location"])
        self.ticket_location.setReadOnly(True)
        self.unlink_button.show()
        self.tabs.setCurrentWidget(self.new_ticket_page)

    def clear_equipment(self):
        self._asset = None
        self.selected_equipment.setText(tr("Бөлме бойынша"))
        self.ticket_location.setReadOnly(False)
        self.ticket_location.clear()
        self.unlink_button.hide()

    def _update_submit_button(self):
        ready = all((self.ticket_title.text().strip(), self.ticket_location.text().strip(),
                     self.ticket_description.toPlainText().strip()))
        self.submit_button.setEnabled(ready)
        self.submit_button.setToolTip("" if ready else tr("Тақырыпты, бөлмені және сипаттаманы толтырыңыз."))

    def _update_comment_button(self):
        record = self._records.get(self._detail_id)
        active = record is not None and record["status"] != TICKET_STATUSES[-1]
        self.comment_button.setEnabled(active and bool(self.comment_text.text().strip()))

    def _update_profile_button(self):
        name = self.profile_name.text().strip()
        department = self.profile_department.text().strip()
        changed = (name, department) != (self.user["full_name"], self.user["department"])
        self.profile_save.setEnabled(bool(name) and changed)

    def _show_details(self):
        ticket_id = selected_id(self.tickets_table)
        record = self._records.get(ticket_id)
        if self._detail_id != ticket_id:
            if self._detail_id and self.comment_text.text():
                self._drafts[self._detail_id] = self.comment_text.text()
            self.comment_text.setText(self._drafts.pop(ticket_id, ""))
        self._detail_id = ticket_id
        self.details.setVisible(record is not None)
        self.repair_act_button.setVisible(record is not None and record["status"] == "Аяқталды")
        self.description_detail.setPlainText(record["description"] if record else "")
        self.resolution_detail.setPlainText((record["resolution"] or "—") if record else "")
        self._events = []
        if record is not None and self.tabs.currentWidget() == self.tickets_page:
            try:
                self._events = self.portal.ticket_events(ticket_id)
            except Exception as exc:
                self._error(exc)
                return
            active = record["status"] != TICKET_STATUSES[-1]
            self.comment_text.setEnabled(active)
        self._update_comment_button()
        self._render_activity()

    def _render_activity(self):
        self.empty_state.setText(tr("Іздеу шартына сай өтінім жоқ." if self._records else
                                   "Әзірге өтінімдеріңіз жоқ. IT көмегі қажет болса, жаңа өтінім жіберіңіз."))
        if not self._asset:
            self.selected_equipment.setText(tr("Бөлме бойынша"))
        record = self._records.get(self._detail_id)
        if record:
            active = record["status"] != TICKET_STATUSES[-1]
            self.comment_text.setPlaceholderText(tr("Өтінімге қосымша мәлімет жазыңыз" if active else "Өтінім аяқталды"))
            assignee = record["assignee"] or tr("тағайындалмаған")
            asset = tr("Бөлме бойынша") if record["asset_label"] == "Бөлме бойынша" else record["asset_label"]
            self.ticket_meta.setText(f"{asset}   ·   {tr('Маңыздылық')}: {tr(record['priority'])}   ·   {tr('Орындаушы')}: {assignee}")
        self.activity.setPlainText("\n\n".join(
            f"{local_time(event['happened_at'])}   ·   {event['actor']}\n{event_text(event, tr)}"
            for event in self._events
        ))

    def open_repair_act(self):
        from .repair_act import show_repair_act
        if self._detail_id is None:
            return
        try:
            show_repair_act(self, self._detail_id, self.portal.repair_act)
        except (ValueError, OSError, RuntimeError) as exc:
            self._error(exc)
            if not self._closed:
                self.refresh_tickets()

    def send_comment(self):
        if not self.comment_button.isEnabled():
            return
        try:
            self.portal.add_comment(self._detail_id, self.comment_text.text())
        except Exception as exc:
            self._error(exc)
            return
        self._drafts.pop(self._detail_id, None)
        self.comment_text.clear()
        self.refresh_tickets()
        self.notify("Хабарлама жіберілді.")

    def refresh_tickets(self):
        try:
            records = self.portal.my_tickets()
        except Exception as exc:
            self._error(exc)
            return
        self._records = {record["id"]: record for record in records}
        self.overview.update_records(records)
        self._filter_tickets()

    def _filter_tickets(self):
        query = self.ticket_search.text().strip().casefold()
        status = self.ticket_status.currentData() if self.ticket_status.currentIndex() > 0 else ""
        rows, ids = [], []
        for ticket in self._records.values():
            if status and ticket["status"] != status:
                continue
            searchable = f"IT-{ticket['id']:04d} {ticket['title']} {ticket['location']}".casefold()
            if query and query not in searchable:
                continue
            rows.append((ticket["id"], ticket["title"], ticket["location"], ticket["status"], local_time(ticket["updated_at"])))
            ids.append(ticket["id"])
        self.empty_state.setVisible(not rows)
        self.tickets_table.setVisible(bool(rows))
        set_rows(self.tickets_table, rows, ids)

    def open_ticket(self, ticket_id):
        self.ticket_search.clear()
        self.ticket_status.setCurrentIndex(0)
        self.tabs.setCurrentWidget(self.tickets_page)
        for row in range(self.tickets_table.rowCount()):
            if self.tickets_table.item(row, 0).data(Qt.ItemDataRole.UserRole) == ticket_id:
                self.tickets_table.selectRow(row)
                break

    def submit_ticket(self):
        try:
            ticket_id = self.portal.submit_ticket(
                title=self.ticket_title.text(), location=self.ticket_location.text(),
                description=self.ticket_description.toPlainText(), priority=self.ticket_priority.currentData(),
                asset_id=self._asset["id"] if self._asset else None,
            )
        except Exception as exc:
            self._error(exc)
            return
        self.ticket_title.clear()
        self.ticket_description.clear()
        self.clear_equipment()
        self.ticket_priority.setCurrentIndex(self.ticket_priority.findData("Орташа"))
        self.open_ticket(ticket_id)
        self.details.setCurrentIndex(0)
        self.notify(f"IT-{ticket_id:04d} өтінімі жіберілді.")

    def refresh_profile(self):
        self.user = self.portal.current_user()
        self.user_chip.setText(self.user["full_name"])
        self.user_chip.setToolTip(self.user["full_name"])
        self.profile_name.setText(self.user["full_name"])
        self.profile_department.setText(self.user["department"])
        self.profile_email.setText(self.user["email"])
        self.email_status.setText("Пошта расталған" if self.user["email_verified"] else "Пошта әлі расталмаған")
        self._update_profile_button()

    def save_profile(self):
        try:
            self.accounts.update_profile(self.token, self.profile_name.text(), self.profile_department.text())
            self.refresh_profile()
            self.notify("Профиль сақталды.")
        except Exception as exc:
            self._error(exc)

    def change_password(self):
        dialog = ChangePasswordDialog(self.accounts, self.token, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.notify("Құпиясөз өзгерді; басқа сеанстар жабылды.")
        dialog.deleteLater()

    def verify_email(self):
        dialog = _VerifyEmailDialog(self.accounts, self.token, self.user["email"], self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                self.refresh_profile()
                self.notify("Пошта расталды. Қалпына келтіру осы поштаға қолжетімді.")
            except AccountError as exc:
                self._error(exc)
        dialog.deleteLater()

    def notify(self, message):
        self._notice = message
        self._translate_notice()
        self.feedback.setVisible(bool(message))

    def _translate_notice(self):
        self.feedback.setText(tr(self._notice))

    def _error(self, exc):
        if self.check_session():
            self.notify(str(exc))

    def check_session(self):
        if self._closed:
            return False
        try:
            self.portal.current_user()
            return True
        except AccountError:
            self._expired = True
            self.centralWidget().setEnabled(False)
            self._dismiss_dialogs()
            self.logout()
            return False

    def logout(self):
        self._return_to_login = True
        self.close()

    def _dismiss_dialogs(self):
        for dialog in reversed(self.findChildren(QDialog)):
            if dialog.isVisible():
                dialog.setEnabled(False)
                if getattr(dialog, "worker", None) is None:
                    dialog.reject()

    def closeEvent(self, event):
        if self._closed:
            event.accept()
            return
        if any(dialog.worker is not None for dialog in self.findChildren(AsyncDialog)):
            event.ignore()
            return
        self.session_timer.stop()
        self._closed = True
        self._dismiss_dialogs()
        self.accounts.logout(self.token)
        self._records.clear()
        self._drafts.clear()
        self._detail_id = None
        self.tickets_table.setRowCount(0)
        self.overview.update_rooms([])
        self.overview.update_records([])
        self.catalog_page.update_records([])
        self._events.clear()
        self.activity.clear()
        self.ticket_description.clear()
        for field in self.findChildren(QLineEdit):
            with QSignalBlocker(field):
                field.clear()
        self.hide()
        event.accept()
        self.sessionClosed.emit(self._return_to_login)
