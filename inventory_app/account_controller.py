"""One Qt event loop, one session, explicit recovery after window construction errors."""
from pathlib import Path
import sqlite3
import traceback
from PySide6.QtCore import QObject, QTimer, Slot
from .account_dialogs import AuthDialog
from .client_window import ClientWindow
from .secure_window import SecureMainWindow
from .mobile_qr_dialog import MobileQrDialog
from .themes import stylesheet, saved_theme
from .premium_widgets import premium_css


class AccountController(QObject):
    def __init__(self, app, db, root, accounts, mailer, *, mobile_qr=None):
        super().__init__(app)
        self.app, self.db, self.root = app, db, Path(root)
        self.accounts, self.mailer = accounts, mailer
        self.login_dialog = None
        self.window = None
        self.mobile_qr = mobile_qr
        self._latest_mobile_ticket = 0
        if mobile_qr is not None:
            self.mobile_timer = QTimer(self)
            self.mobile_timer.timeout.connect(self._refresh_mobile_tickets)
            self.mobile_timer.start(2500)
        self._next_notice = ''
        self._last_email = ''
        app.setQuitOnLastWindowClosed(False)

    @Slot()
    def show_login(self):
        theme = saved_theme(self.db)
        self.app.setStyleSheet(stylesheet(theme) + premium_css(theme))
        self.login_dialog = AuthDialog(self.accounts, self.root, theme=theme)
        if self._last_email:
            self.login_dialog.login_email.setText(self._last_email)
        if self._next_notice:
            self.login_dialog.set_feedback(self._next_notice)
            self._next_notice = ''
        self.login_dialog.accepted.connect(self._accepted)
        self.login_dialog.rejected.connect(self.app.quit)
        self.login_dialog.show()

    @Slot()
    def _accepted(self):
        dialog = self.login_dialog
        token = dialog.token
        self._last_email = dialog.login_email.text()
        self.login_dialog = None
        dialog.deleteLater()
        # Remove partially built top-level windows if construction fails.
        # Never keep the just-issued session active after a failed startup.
        before = set(self.app.topLevelWidgets())
        try:
            user = self.accounts.require(token)
            if user['is_admin']:
                self.window = SecureMainWindow(self.db, self.root, self.accounts, token, self.mailer)
                self.window.mobile_qr = self.mobile_qr
                if self.mobile_qr is not None:
                    self._latest_mobile_ticket = self._mobile_ticket_id()
            else:
                self.window = ClientWindow(self.db, self.root, self.accounts, token, self.mailer)
            self.window.sessionClosed.connect(self._closed)
            self.window.show()
        except Exception as exc:
            self.accounts.logout(token)
            for partial in set(self.app.topLevelWidgets()) - before:
                if isinstance(partial, (SecureMainWindow, ClientWindow)):
                    partial.hide()
                    partial.deleteLater()
            self.window = None
            try:
                log = self.root / 'logs' / 'errors.log'
                log.parent.mkdir(parents=True, exist_ok=True)
                with log.open('a', encoding='utf-8') as f:
                    f.write(traceback.format_exc() + '\n')
            except OSError:
                pass
            self._next_notice = ("Аккаунт деректері қабылданды, бірақ негізгі терезе ашылмады. "
                                 "Сеанс жабылды. logs/errors.log файлын тексеріңіз.\n" + str(exc))
            QTimer.singleShot(0, self.show_login)

    def _mobile_ticket_id(self):
        with self.db._lock:
            row = self.db._conn.execute(
                "SELECT MAX(id) FROM service_tickets WHERE mobile_request_id IS NOT NULL"
            ).fetchone()
        return row[0] or 0

    @Slot()
    def _refresh_mobile_tickets(self):
        if not self.mobile_qr.resume_if_enabled() or not isinstance(self.window, SecureMainWindow):
            return
        try:
            modal = self.app.activeModalWidget()
            if self.window._expired or (modal is not None and not isinstance(modal, MobileQrDialog)):
                return
            self.accounts.require(self.window.token, admin=True)
            latest = self._mobile_ticket_id()
            if latest != self._latest_mobile_ticket:
                self.window.refresh_campus()
                self._latest_mobile_ticket = latest
                if latest:
                    self.window.notify(f"Телефоннан өтінім түсті · IT-{latest:04d}")
        except (ValueError, RuntimeError, sqlite3.Error):
            # Session expiry is handled by the window. Transient database
            # errors can be retried on the next timer tick.
            return

    @Slot(bool)
    def _closed(self, return_to_login):
        if self.window:
            self.window.deleteLater()
            self.window = None
        if return_to_login:
            self._next_notice = 'Аккаунттан шықтыңыз. Қайта кіру үшін құпиясөзді енгізіңіз.'
            QTimer.singleShot(0, self.show_login)
        else:
            self.app.quit()
