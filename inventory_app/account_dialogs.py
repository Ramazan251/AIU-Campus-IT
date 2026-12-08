"""Account and mail forms. Slow Argon2/SMTP work never runs in the GUI thread."""
from __future__ import annotations
import os
from PySide6.QtCore import Qt, Slot, QTimer
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QFormLayout,QLineEdit,
    QTabWidget,QWidget,QCheckBox,QComboBox,QSpinBox,QPlainTextEdit,QMessageBox,QProgressBar,
    QScrollArea,QFrame,QPushButton,QSizePolicy,QToolButton)
from .widgets import label,button,Worker
from .auth_appearance import EntryPhoto, entry_stylesheet, password_icon
from .themes import default_theme
from .accounts import AccountError, email_address, name_text, password_policy
from .i18n import language_selector, tr, watch_language


class AsyncDialog(QDialog):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.worker=None
        self._value=None
        self._problem=None
        self._callback=None
        self.busy=QProgressBar(self);self.busy.setRange(0,0);self.busy.setFixedHeight(5);self.busy.hide()
        self.feedback=label('','muted',True)
        self.feedback.setObjectName('authFeedback')
        self.feedback.setTextFormat(Qt.TextFormat.PlainText)
        self.feedback.setProperty('status','info')
        self.feedback.setAccessibleName('Операция нәтижесі')
        self._feedback_source = ''
        watch_language(self.feedback, self._translate_feedback)
        self.controls=[]

    def _translate_feedback(self):
        self.feedback.setText(tr(self._feedback_source))

    def set_feedback(self, text, status='info'):
        self._feedback_source = text
        self._translate_feedback()
        self.feedback.setProperty('status',status)
        self.feedback.style().unpolish(self.feedback)
        self.feedback.style().polish(self.feedback)

    def perform(self, fn, callback):
        if self.worker:return
        self.set_feedback('Орындалып жатыр…')
        self.busy.show()
        for control in self.controls:control.setEnabled(False)
        self._value=None;self._problem=None;self._callback=callback
        self.worker=Worker(fn,self)
        self.worker.result.connect(self._result)
        self.worker.failed.connect(self._failed)
        self.worker.finished.connect(self._finished)
        self.worker.start()

    @Slot(object)
    def _result(self,value):self._value=value

    @Slot(str)
    def _failed(self,text):self._problem=text

    @Slot()
    def _finished(self):
        worker=self.worker;self.worker=None
        self.busy.hide()
        for control in self.controls:control.setEnabled(True)
        callback=self._callback;self._callback=None
        if worker:worker.deleteLater()
        if self._problem:
            self.set_feedback(self._problem,'error')
        else:
            self.set_feedback('')
            try:callback(self._value)
            except Exception as exc:self.set_feedback(str(exc),'error')
        self._value=None

    def reject(self):
        if self.worker:
            self.set_feedback('Операция аяқталғаннан кейін терезені жабуға болады.')
            return
        super().reject()

    def closeEvent(self,event):
        if self.worker:event.ignore()
        else:super().closeEvent(event)


def password_field(form, title, icon_color="#657787"):
    # Qt counts UTF-16 units while policy counts Unicode characters. Leave
    # enough room for 128 astral characters and an overflow character, so
    # validation rejects long input instead of accepting a truncated password.
    field=QLineEdit();field.setEchoMode(QLineEdit.EchoMode.Password);field.setMaxLength(258)
    field.setProperty('i18nSkipText', True)
    field.setAccessibleName(title)
    icons = (password_icon(False, icon_color), password_icon(True, icon_color))
    toggle = field.addAction(icons[0], QLineEdit.ActionPosition.TrailingPosition)
    toggle.setCheckable(True)
    tool = field.findChild(QToolButton)
    tool.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    tool.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_revealed(revealed):
        field.setEchoMode(QLineEdit.EchoMode.Normal if revealed else QLineEdit.EchoMode.Password)
        title_text = tr(title) + " — " + tr("жасыру" if revealed else "көрсету")
        toggle.setIcon(icons[revealed])
        toggle.setText(title_text)
        toggle.setToolTip(title_text)
        tool.setAccessibleName(title_text)

    toggle.toggled.connect(set_revealed)
    watch_language(field, lambda: set_revealed(toggle.isChecked()))
    set_revealed(False)
    field.visibility_toggle = toggle
    form.addRow(title, field)
    return field


def field(form,title,placeholder='',maximum=254):
    edit=QLineEdit();edit.setPlaceholderText(placeholder);edit.setMaxLength(2*(maximum+1))
    edit.setProperty('i18nSkipText', True)
    edit.setAccessibleName(title)
    form.addRow(title,edit);return edit


class AuthDialog(AsyncDialog):
    def __init__(self, accounts, project_dir, parent=None, *, theme=None):
        super().__init__(parent)
        self.accounts = accounts
        self.token = None
        self._registration_user = None
        theme = theme or default_theme()
        icon_color = theme["colors"]["muted"]
        self.setObjectName("entry")
        self.setWindowTitle("AIU Campus IT 3.1.2 • Аккаунтқа кіру")
        self.setMinimumSize(440, 400)
        self.setStyleSheet(entry_stylesheet(theme))

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.visual = EntryPhoto(project_dir)
        outer.addWidget(self.visual, 5)

        self.form_host = QHBoxLayout()
        self.form_host.setContentsMargins(30, 18, 30, 18)
        outer.addLayout(self.form_host, 6)
        panel = QWidget()
        panel.setObjectName("entryForm")
        panel.setMaximumWidth(490)
        self.form_host.addWidget(panel)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)
        self.compact_identity = label("AIU Campus IT", "compactIdentity")
        header = QHBoxLayout()
        header.addWidget(self.compact_identity)
        header.addStretch()
        self.language_combo = language_selector(panel)
        header.addWidget(self.language_combo)
        layout.addLayout(header)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("authTabs")
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().hide()
        layout.addWidget(self.tabs, 1)

        login, login_layout, _ = self._form_page(
            "Қош келдіңіз", "Аккаунтыңызбен кіргенде клиент немесе әкімші кабинеті ашылады.")
        form = self._form_layout()
        self.login_email = field(form, "Электрондық пошта", "name@example.kz")
        self.login_password = password_field(form, "Құпиясөз", icon_color)
        login_layout.addLayout(form)
        self.recovery_link = self._link("Құпиясөзді ұмыттыңыз ба?", 2)
        login_layout.addWidget(self.recovery_link, 0, Qt.AlignmentFlag.AlignRight)
        self.registration_notice = label("", "authFeedback", True)
        self.registration_notice.setAccessibleName("Тіркелу мәртебесі")
        self.registration_notice.hide()
        login_layout.addWidget(self.registration_notice)
        self.login_button = button("Кіру", self.login, "primary")
        login_layout.addWidget(self.login_button)
        self.registration_link = self._link("Жаңа аккаунт құру", 1)
        login_layout.addWidget(self.registration_link, 0, Qt.AlignmentFlag.AlignHCenter)
        login_layout.addStretch()
        self.tabs.addTab(login, "Кіру")

        register, register_layout, self.register_intro = self._form_page("Аккаунт құру", "")
        form = self._form_layout()
        self.register_name = field(form, "Аты-жөні", "Толық аты-жөніңіз", 100)
        self.register_email = field(form, "Электрондық пошта", "name@example.kz")
        self.register_department = field(form, "Бөлім (міндетті емес)", "Мысалы, IT қызметі", 100)
        self.register_password = password_field(form, "Құпиясөз", icon_color)
        self.register_password.setPlaceholderText("12–128 таңба")
        self.register_confirm = password_field(form, "Құпиясөзді қайталаңыз", icon_color)
        register_layout.addLayout(form)
        self.password_hint = label("", "caption", True)
        self.password_hint.setAccessibleName("Құпиясөз талабы")
        self.password_hint.hide()
        register_layout.addWidget(self.password_hint)
        self.confirmation_hint = label("", "caption", True)
        self.confirmation_hint.hide()
        register_layout.addWidget(self.confirmation_hint)
        self.register_button = button("Тіркелу", self.register, "primary")
        register_layout.addWidget(self.register_button)
        self.register_back = self._link("Кіру бетіне оралу", 0)
        register_layout.addWidget(self.register_back, 0, Qt.AlignmentFlag.AlignHCenter)
        register_layout.addStretch()
        self.tabs.addTab(register, "Тіркелу")

        recovery, recovery_layout, _ = self._form_page(
            "Құпиясөзді қалпына келтіру", "Профильде расталған поштаңызға бір реттік код сұратыңыз.")
        form = self._form_layout()
        self.reset_email = field(form, "Электрондық пошта", "name@example.kz")
        recovery_layout.addLayout(form)
        self.send_reset = button("Код жіберу", self.request_reset)
        recovery_layout.addWidget(self.send_reset)
        form = self._form_layout()
        self.reset_code = field(form, "Поштадағы код", "8 сан · 10 минут жарамды", 8)
        self.reset_new = password_field(form, "Жаңа құпиясөз", icon_color)
        self.reset_new.setPlaceholderText("12–128 таңба")
        self.reset_confirm = password_field(form, "Құпиясөзді қайталаңыз", icon_color)
        recovery_layout.addLayout(form)
        self.reset_button = button("Жаңа құпиясөзді сақтау", self.reset_password, "primary")
        recovery_layout.addWidget(self.reset_button)
        self.recovery_back = self._link("Кіру бетіне оралу", 0)
        recovery_layout.addWidget(self.recovery_back, 0, Qt.AlignmentFlag.AlignHCenter)
        recovery_layout.addStretch()
        self.tabs.addTab(recovery, "Қалпына келтіру")

        layout.addWidget(self.feedback)
        layout.addWidget(self.busy)
        self.controls = [self.tabs]
        # Enter submits the active page once, even after visiting a secondary control.
        for control in self.findChildren(QPushButton):
            control.setAutoDefault(False)
        for edit in self.findChildren(QLineEdit):
            edit.textChanged.connect(lambda _, edit=edit: self._clear_invalid(edit))
        self.register_password.textChanged.connect(self._password_guidance)
        self.register_confirm.textChanged.connect(self._password_guidance)
        self.login_email.textChanged.connect(self._show_registration_notice)
        self.tabs.setCurrentIndex(0 if accounts.has_users() else 1)
        self.tabs.currentChanged.connect(self._tab_changed)
        self._tab_changed(self.tabs.currentIndex())
        screen = self.screen().availableGeometry()
        self.resize(min(1080, max(440, screen.width() - 40)),
                    min(730, max(400, screen.height() - 58)))

    def _link(self, text, page):
        return button(text, lambda: self.tabs.setCurrentIndex(page), "entryLink")

    @staticmethod
    def _form_layout():
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setVerticalSpacing(7)
        return form

    @staticmethod
    def _form_page(title, description):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(6, 10, 12, 10)
        layout.setSpacing(10)
        layout.addStretch()
        layout.addWidget(label(title, "entryTitle", True))
        intro = label(description, "entryIntro", True)
        layout.addWidget(intro)
        layout.addSpacing(10)
        scroll.setWidget(body)
        return scroll, layout, intro

    def resizeEvent(self, event):
        wide = event.size().width() >= 800
        self.visual.setVisible(wide)
        self.compact_identity.setVisible(not wide)
        margin = 36 if wide else 20
        self.form_host.setContentsMargins(margin, 16, margin, 16)
        super().resizeEvent(event)

    def set_feedback(self, text, status="info"):
        super().set_feedback(text, status)
        self.feedback.setVisible(bool(text))

    def _tab_changed(self, index):
        self.set_feedback("")
        for edit in self.findChildren(QLineEdit):
            if hasattr(edit, "visibility_toggle"):
                edit.visibility_toggle.setChecked(False)
        if index == 1:
            self.register_intro.setText(
                "Тіркелген соң әкімші клиент аккаунтыңызды белсендіреді." if self.accounts.has_users()
                else "Бұл базадағы алғашқы аккаунт әкімші болады.")
        for i, control in enumerate((self.login_button, self.register_button, self.reset_button)):
            control.setDefault(i == index)
        if index == 2 and not self.reset_email.text():
            self.reset_email.setText(self.login_email.text())
        def focus_first_field():
            if self.tabs.currentIndex() == index:
                login_target = self.login_password if self.login_email.text() else self.login_email
                self._focus_field((login_target, self.register_name, self.reset_email)[index])

        QTimer.singleShot(0, self, focus_first_field)

    def _password_guidance(self):
        password=self.register_password.text()
        self.password_hint.setVisible(bool(password))
        if password:
            try:
                password_policy(password)
                self.password_hint.setText(f'{len(password)} таңба · Құпиясөз талабы орындалды.')
            except AccountError as exc:
                self.password_hint.setText(str(exc))
        confirmation=self.register_confirm.text()
        self.confirmation_hint.setVisible(bool(confirmation))
        self.confirmation_hint.setText('Құпиясөздер сәйкес.' if password==confirmation else 'Құпиясөздер әлі сәйкес емес.')

    def _show_registration_notice(self):
        user=self._registration_user
        visible=bool(user and self.login_email.text().strip().casefold()==user['email'])
        self.registration_notice.setVisible(visible)
        if not visible:return
        if user['active']:
            text='Әкімші аккаунты дайын. Осы пошта және өзіңіз қойған құпиясөзбен кіріңіз.'
            status='success'
        else:
            text=('Әкімші растауы қажет. Әкімші «Жеке профиль → Әкімші құралдары» '
                  'бөлімінде аккаунтыңызды белсендірген соң кіре аласыз.')
            status='info'
        self.registration_notice.setText(text)
        self.registration_notice.setProperty('status',status)
        self.registration_notice.style().unpolish(self.registration_notice)
        self.registration_notice.style().polish(self.registration_notice)

    @staticmethod
    def _clear_password(edit):
        edit.clear()
        edit.visibility_toggle.setChecked(False)

    def _focus_field(self,edit):
        edit.setFocus(Qt.FocusReason.OtherFocusReason)
        page=self.tabs.currentWidget()
        page.ensureWidgetVisible(edit)

    def _clear_invalid(self,edit):
        if edit.property('invalid'):
            edit.setProperty('invalid',False);edit.setToolTip('')
            edit.style().unpolish(edit);edit.style().polish(edit)

    def _validate(self,checks):
        if self.worker:return False
        for edit in self.findChildren(QLineEdit):self._clear_invalid(edit)
        for edit,check in checks:
            try:check()
            except AccountError as exc:
                edit.setProperty('invalid',True);edit.setToolTip(str(exc))
                edit.style().unpolish(edit);edit.style().polish(edit)
                self.set_feedback(str(exc),'error');self._focus_field(edit)
                return False
        return True

    @staticmethod
    def _required_password(value):
        if not value:raise AccountError('Құпиясөзді енгізіңіз.')
        if len(value)>128:raise AccountError('Құпиясөз 128 таңбадан аспауы керек.')

    @staticmethod
    def _confirmation(password,confirm):
        if password!=confirm:raise AccountError('Екі құпиясөз сәйкес емес.')

    @staticmethod
    def _code(value):
        if len(value)!=8 or not value.isascii() or not value.isdigit():
            raise AccountError('Поштаға келген 8 саннан тұратын кодты енгізіңіз.')

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            focused = self.focusWidget()
            if isinstance(focused, (QPushButton, QToolButton)) and focused.isEnabled():
                focused.click()
                event.accept()
                return
            if focused is self.reset_email and self.tabs.currentIndex() == 2:
                self.request_reset()
                event.accept()
                return
        super().keyPressEvent(event)

    def login(self):
        email,pw=self.login_email.text(),self.login_password.text()
        if not self._validate([(self.login_email,lambda:email_address(email)),
                (self.login_password,lambda:self._required_password(pw))]):return
        self.perform(lambda:self.accounts.login(email,pw),self._logged_in)

    def _logged_in(self,token):
        self.token=token;self._clear_password(self.login_password);self.accept()

    def register(self):
        values=(self.register_name.text(),self.register_email.text(),self.register_password.text(),self.register_confirm.text(),self.register_department.text())
        if not self._validate([
                (self.register_name,lambda:name_text(values[0],'Аты-жөні')),
                (self.register_email,lambda:email_address(values[1])),
                (self.register_department,lambda:name_text(values[4],'Бөлім',False)),
                (self.register_password,lambda:password_policy(values[2])),
                (self.register_confirm,lambda:self._confirmation(values[2],values[3]))]):return
        def done(user):
            self._registration_user=user
            self._clear_password(self.register_password);self._clear_password(self.register_confirm)
            self._clear_password(self.login_password)
            self.login_email.setText(user['email']);self.tabs.setCurrentIndex(0)
            self._show_registration_notice()
            self.set_feedback('', 'success')
        self.perform(lambda:self.accounts.register(*values),done)

    def request_reset(self):
        email=self.reset_email.text()
        if not self._validate([(self.reset_email,lambda:email_address(email))]):return
        def done(result):
            self.set_feedback(result,'info');self._focus_field(self.reset_code)
        self.perform(lambda:self.accounts.request_reset(email),done)

    def reset_password(self):
        values=(self.reset_email.text(),self.reset_code.text(),self.reset_new.text(),self.reset_confirm.text())
        if not self._validate([
                (self.reset_email,lambda:email_address(values[0])),
                (self.reset_code,lambda:self._code(values[1])),
                (self.reset_new,lambda:password_policy(values[2])),
                (self.reset_confirm,lambda:self._confirmation(values[2],values[3]))]):return
        def done(_):
            self._clear_password(self.reset_new);self._clear_password(self.reset_confirm);self.reset_code.clear()
            self._clear_password(self.login_password)
            self.login_email.setText(values[0]);self.tabs.setCurrentIndex(0)
            self.set_feedback('Құпиясөз өзгерді. Жаңа құпиясөзбен кіріңіз.','success')
        self.perform(lambda:self.accounts.reset_password(*values),done)


class ChangePasswordDialog(AsyncDialog):
    def __init__(self,accounts,token,parent=None):
        super().__init__(parent);self.accounts=accounts;self.token=token
        self.setWindowTitle('Құпиясөзді өзгерту');self.resize(590,380)
        layout=QVBoxLayout(self);layout.setContentsMargins(24,24,24,24)
        layout.addWidget(label('Құпиясөзді жаңарту','section'))
        body=QWidget();form=QFormLayout(body)
        self.old=password_field(form,'Қазіргі құпиясөз')
        self.new=password_field(form,'Жаңа құпиясөз')
        self.confirm=password_field(form,'Қайталау')
        layout.addWidget(body)
        layout.addWidget(label('12–128 таңба. Өзгергенде басқа ашық сеанстар аяқталады.','muted',True))
        self.save=button('Өзгерісті сақтау',self.submit,'primary');layout.addWidget(self.save)
        layout.addWidget(self.feedback);layout.addWidget(self.busy)
        self.controls=[body,self.save]

    def submit(self):
        values=(self.token,self.old.text(),self.new.text(),self.confirm.text())
        def done(_):
            self.old.clear();self.new.clear();self.confirm.clear();self.accept()
        self.perform(lambda:self.accounts.change_password(*values),done)


class SMTPDialog(AsyncDialog):
    def __init__(self,accounts,token,mailer,parent=None):
        super().__init__(parent);self.accounts=accounts;self.token=token;self.mailer=mailer
        user=accounts.require(token,admin=True)
        self.setWindowTitle('SMTP пошта баптауы');self.resize(650,650)
        layout=QVBoxLayout(self);layout.setContentsMargins(24,24,24,24)
        layout.addWidget(label('Хаттарды өз поштаңыздан жіберіңіз','section',True))
        layout.addWidget(label('Қызмет провайдерінің SMTP деректерін енгізіңіз. AIU/Platonus құпиясөзін бұл жерге енгізбеңіз.','muted',True))
        self.body=QWidget();form=QFormLayout(self.body);form.setVerticalSpacing(12)
        self.host=field(form,'SMTP сервері','Мысалы, smtp.gmail.com')
        self.port=QSpinBox();self.port.setRange(1,65535);form.addRow('Порт',self.port)
        self.security=QComboBox();self.security.addItems(['SSL','STARTTLS']);form.addRow('Қорғау',self.security)
        self.username=field(form,'SMTP логині','Пошта логині')
        self.sender=field(form,'Жіберуші','name@example.kz')
        self.password=password_field(form,'SMTP құпиясөзі')
        self.password.setMaxLength(4096)
        self.persist=QCheckBox('Windows қоймасында сақтау (осы Windows пайдаланушысына ғана)')
        self.persist.setEnabled(os.name=='nt');form.addRow('',self.persist)
        self.test_recipient=field(form,'Сынақ хатының алушысы')
        self.test_recipient.setText(user['email'])
        layout.addWidget(self.body)
        c=mailer.config()
        self.host.setText(str(c['host']));self.port.setValue(int(c['port']));self.security.setCurrentText(c['security'])
        self.username.setText(c['username']);self.sender.setText(c['sender'])
        self.persist.setChecked(os.name=='nt' and mailer.secrets.path.exists())
        layout.addWidget(label('Сақтамасаңыз, SMTP құпиясөзі осы іске қосылуда ғана қолданылады. Қалпына келтіру үшін оны Windows-та сақтау немесе AIU_SMTP_PASSWORD орталық айнымалысын беру керек.','caption',True))
        row=QHBoxLayout();self.save=button('Баптауды сақтау',self.save_config,'primary');self.test=button('Сынақ хатын жіберу',self.test_send)
        row.addWidget(self.save);row.addWidget(self.test);layout.addLayout(row)
        layout.addWidget(self.feedback);layout.addWidget(self.busy)
        self.controls=[self.body,self.save,self.test]

    def save_config(self):
        try:
            self.accounts.require(self.token,admin=True)
            c={'host':self.host.text(),'port':self.port.value(),'security':self.security.currentText(),
               'username':self.username.text(),'sender':self.sender.text()}
            self.mailer.save(c,self.password.text(),persist=self.persist.isChecked())
            self.password.clear();self.set_feedback('SMTP баптауы сақталды. Бұл әлі хат жіберілді дегенді білдірмейді.')
            return True
        except Exception as exc:self.set_feedback(str(exc),'error');return False

    def test_send(self):
        if not self.save_config():return
        try:recipient=email_address(self.test_recipient.text())
        except Exception as exc:self.set_feedback(str(exc),'error');return
        answer=QMessageBox.question(self,tr('Сынақ хаты'),tr(f'{recipient} мекенжайына сынақ хатын жіберу керек пе?'),
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
        if answer!=QMessageBox.StandardButton.Yes:return
        subject = tr('AIU Campus IT — SMTP сынағы')
        body = tr('Бұл — сіз бастаған сынақ хаты. SMTP қосылымы жұмыс істейді.')
        def send():
            self.accounts.require(self.token,admin=True)
            return self.mailer.send(recipient, subject, body)
        self.perform(send,lambda _:self.set_feedback('SMTP сервері хатыңызды қабылдады. Кіріс/спам жәшігін тексеріңіз.','success'))


class EmailReportDialog(AsyncDialog):
    def __init__(self,accounts,token,mailer,history,attachments,parent=None):
        user=accounts.require(token,admin=True)
        super().__init__(parent)
        self.accounts,self.token,self.mailer,self.history=accounts,token,mailer,history
        self.attachments=attachments
        self.setWindowTitle('Есепті поштаға жіберу');self.resize(640,520)
        layout=QVBoxLayout(self);layout.setContentsMargins(24,24,24,24)
        layout.addWidget(label('Есепті бөлісу','title'))
        self.body=QWidget();form=QFormLayout(self.body)
        self.recipient=field(form,'Алушы',user['email'])
        self.subject=field(form,'Тақырып','',200);self.subject.setText(tr('AIU Campus IT — жабдықтар есебі'))
        self.message=QPlainTextEdit(tr('Сәлеметсіз бе!\n\nТіркемеде AIU Campus IT оқу жобасының есебі жіберілді.'))
        self.message.setProperty('i18nSkipText', True)
        self.message.setMaximumHeight(140);form.addRow('Хат мәтіні',self.message);layout.addWidget(self.body)
        attachment_label = label('', 'muted', True)
        attachment_label.setTextFormat(Qt.TextFormat.PlainText)
        attachment_label.setProperty('i18nSkipText', True)
        def refresh_attachments():
            files = ', '.join(f"{name} ({len(data)//1024} {tr('КБ')})" for name, data, mime in attachments)
            attachment_label.setText(tr('Тіркеме: {files}').format(files=files))
        watch_language(attachment_label, refresh_attachments)
        refresh_attachments()
        layout.addWidget(attachment_label)
        layout.addWidget(label('Есепте жабдықтар мен жауапты адамдар туралы мәлімет болуы мүмкін. Алушыны тексеріңіз. Жіберу тек төмендегі батырманы басқанда орындалады.','caption',True))
        self.send=button('Есепті жіберу',self.submit,'primary');layout.addWidget(self.send)
        layout.addWidget(self.feedback);layout.addWidget(self.busy)
        self.controls=[self.body,self.send];self.sent=False

    def submit(self):
        try:recipient=email_address(self.recipient.text())
        except Exception as exc:self.set_feedback(str(exc),'error');return
        subject,body=self.subject.text(),self.message.toPlainText()
        if self.sent:
            if QMessageBox.question(self,tr('Қайта жіберу'),tr('Осы есепті қайта жіберу керек пе?'),QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        def send():
            self.accounts.require(self.token,admin=True)
            name=', '.join(a[0] for a in self.attachments)
            try:
                message_id=self.mailer.send(recipient,subject,body,self.attachments)
            except Exception as exc:
                self.history.record_email(self.token,recipient,subject,name,'Жіберілмеді',str(exc))
                raise
            self.history.record_email(self.token,recipient,subject,name,'SMTP қабылдады',message_id)
            return message_id
        def done(_):
            self.sent=True;self.set_feedback('SMTP сервері хатты қабылдады. Алушының жәшігіне жеткізілгенін поштадан тексеріңіз.','success')
        self.perform(send,done)
