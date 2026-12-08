"""Administrator workspace for reviewing access and changing account roles."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QLineEdit, QMessageBox, QVBoxLayout

from .accounts import AccountError
from .i18n import tr, watch_language
from .i18n_choices import set_translated_choices
from .premium_widgets import action
from .widgets import button, label, set_rows, table


class AccountManagementDialog(QDialog):
    def __init__(self, accounts, token, parent=None):
        super().__init__(parent)
        self.accounts, self.token = accounts, token
        self.actor_id = accounts.require(token, admin=True)['id']
        self._users = {}
        self._notice = ""
        self.setWindowTitle("Пайдаланушыларды басқару")
        self.resize(900, 540)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Аты-жөні немесе пошта бойынша іздеу")
        self.search.setAccessibleName("Аты-жөні немесе пошта бойынша іздеу")
        self.search.setClearButtonEnabled(True)
        self.role_filter = QComboBox()
        self.role_filter.setAccessibleName("Аккаунт рөлі")
        set_translated_choices(self.role_filter, ("Барлық рөл", "Клиент", "Әкімші"))
        self.status_filter = QComboBox()
        self.status_filter.setAccessibleName("Аккаунт күйі")
        set_translated_choices(self.status_filter, ("Барлық күй", "Белсенді", "Белсенді емес"))
        filters.addWidget(self.search, 1)
        filters.addWidget(self.role_filter)
        filters.addWidget(self.status_filter)
        filters.addWidget(action("Тізімді жаңарту", self.refresh, "refresh"))
        layout.addLayout(filters)

        self.user_table = table(
            ["Аты-жөні", "Пошта", "Бөлім", "Аккаунт рөлі", "Күйі"],
            translated_columns=(3, 4),
        )
        layout.addWidget(self.user_table, 1)
        self.empty_state = label("Сүзгіге сәйкес аккаунт табылмады.", "muted", True)
        layout.addWidget(self.empty_state)
        self.feedback = label("", "muted", True)
        self.feedback.hide()
        layout.addWidget(self.feedback)

        actions = QHBoxLayout()
        self.status_button = button("", self.change_status, "primary")
        self.role_button = button("", self.change_role)
        actions.addWidget(self.status_button)
        actions.addWidget(self.role_button)
        actions.addStretch()
        actions.addWidget(button("Жабу", self.accept))
        layout.addLayout(actions)
        self.user_table.itemSelectionChanged.connect(self._selection_changed)
        self.search.textChanged.connect(self.refresh)
        self.role_filter.currentIndexChanged.connect(self.refresh)
        self.status_filter.currentIndexChanged.connect(self.refresh)
        watch_language(self, self._translate_actions)
        self.refresh()

    def refresh(self, *_):
        try:
            users = self.accounts.users(self.token)
        except AccountError:
            self._users.clear()
            self.user_table.setRowCount(0)
            self.reject()
            return
        self._users = {user['id']: user for user in users}
        query = self.search.text().strip().casefold()
        rows, ids = [], []
        for user in users:
            role = "Әкімші" if user['is_admin'] else "Клиент"
            status = "Белсенді" if user['active'] else "Белсенді емес"
            if self.role_filter.currentData() not in ("Барлық рөл", role):
                continue
            if self.status_filter.currentData() not in ("Барлық күй", status):
                continue
            if query and query not in user['full_name'].casefold() and query not in user['email'].casefold():
                continue
            rows.append((user['full_name'], user['email'], user['department'], role, status))
            ids.append(user['id'])
        set_rows(self.user_table, rows, ids)
        self.empty_state.setVisible(not rows)

    def _selected(self):
        item = self.user_table.item(self.user_table.currentRow(), 0)
        return self._users.get(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def _selection_changed(self):
        user = self._selected()
        other = user is not None and user['id'] != self.actor_id
        active = bool(user and user['active'])
        admin = bool(user and user['is_admin'])
        self.status_button.setText(tr("Аккаунтты бұғаттау" if active else "Аккаунтты белсендіру"))
        self.role_button.setText(tr("Клиент рөліне ауыстыру" if admin else "Әкімші рөлін беру"))
        self.status_button.setEnabled(other)
        self.role_button.setEnabled(other and (active or admin))

    def _confirmed(self, question, email):
        answer = QMessageBox.question(
            self, tr("Қолжетімділікті өзгерту"), tr(question).format(email=email),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        return answer == QMessageBox.StandardButton.Yes

    def change_status(self):
        user = self._selected()
        if user is None or user['id'] == self.actor_id:
            return
        question = ("{email} аккаунтын бұғаттайсыз ба?" if user['active']
                    else "{email} аккаунтын белсендіресіз бе?")
        if self._confirmed(question, user['email']):
            try:
                self.accounts.activate(self.token, user['id'], not user['active'])
                self._finish("Аккаунт күйі жаңарды.")
            except AccountError as exc:
                self._finish(str(exc))

    def change_role(self):
        user = self._selected()
        if user is None or user['id'] == self.actor_id:
            return
        question = ("{email} аккаунтын клиент рөліне ауыстырасыз ба? Қайта кіру қажет болады."
                    if user['is_admin'] else
                    "{email} аккаунтына әкімші рөлін бересіз бе? Пайдаланушы жүйеге қайта кіргенде жабдықтар мен аккаунттарды басқара алады.")
        if self._confirmed(question, user['email']):
            try:
                self.accounts.set_admin_role(self.token, user['id'], is_admin=not user['is_admin'])
                self._finish("Аккаунт рөлі жаңарды.")
            except AccountError as exc:
                self._finish(str(exc))

    def _finish(self, message):
        self._notice = message
        self.refresh()
        self._translate_actions()

    def _translate_actions(self):
        self._selection_changed()
        self.feedback.setText(tr(self._notice))
        self.feedback.setVisible(bool(self._notice))
