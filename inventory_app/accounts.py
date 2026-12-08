"""Local account boundary for AIU Campus IT 3.1.

Passwords and one-time codes: Argon2id with random salts. Sessions are in memory;
logout, expiry, deactivation and password reset revoke access. This is an
application boundary, NOT encryption of SQLite or protection against a person
who can change local source files. Keep the project folder under OS access control.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import inspect
import re
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Any, Callable

from argon2 import PasswordHasher, Type
from argon2.exceptions import VerificationError, InvalidHashError


class AccountError(ValueError):
    """An expected, user-facing validation or authentication error."""


class SessionError(AccountError):
    pass


def email_address(value: str) -> str:
    """Practical ASCII mailbox validation; deliberately rejects header injection."""
    if not isinstance(value, str) or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise AccountError("Пошта мекенжайын бір жолға дұрыс енгізіңіз.")
    value = value.strip().lower()
    if len(value) > 254 or not re.fullmatch(
        r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+", value
    ):
        raise AccountError("Пошта үлгісі: name@example.kz (латын әріптерімен).")
    local, domain = value.split('@', 1)
    if len(local) > 64 or local.startswith('.') or local.endswith('.') or '..' in local:
        raise AccountError("Электрондық пошта мекенжайы дұрыс емес.")
    if any(len(part) > 63 for part in domain.split('.')):
        raise AccountError("Пошта доменінің әр бөлігі 63 таңбадан аспауы керек.")
    return value


def name_text(value: str, title: str, required: bool = True, maximum: int = 100) -> str:
    value = str(value or '').strip()
    if (required and len(value) < 2) or len(value) > maximum or any(ord(c) < 32 for c in value):
        raise AccountError(f"{title}: {'2' if required else '0'}–{maximum} таңба енгізіңіз.")
    return value


def password_policy(password: str, confirm: str | None = None) -> str:
    if not isinstance(password, str) or not 12 <= len(password) <= 128:
        raise AccountError("Құпиясөз 12–128 таңбадан тұрсын. Бірнеше сөзден тұратын тіркес қолдануға болады.")
    if not password.strip() or '\x00' in password:
        raise AccountError("Бұл құпиясөз жарамсыз.")
    if confirm is not None and password != confirm:
        raise AccountError("Екі құпиясөз сәйкес емес.")
    if password.casefold() in {'password1234','123456789012','qwerty123456','administrator'}:
        raise AccountError("Бұл құпиясөз тым кең таралған. Басқа құпиясөз таңдаңыз.")
    return password


def stamp(epoch: float | None = None) -> str:
    return datetime.fromtimestamp(time.time() if epoch is None else epoch, timezone.utc).isoformat(timespec='seconds')


@dataclass
class Session:
    user_id: int
    version: int
    expires: float


class AccountService:
    SESSION_SECONDS = 8 * 60 * 60
    CODE_SECONDS = 10 * 60
    CODE_ATTEMPTS = 5
    CODE_COOLDOWN = 60
    LOGIN_LIMIT = 5
    LOGIN_BLOCK_SECONDS = 5 * 60

    def __init__(self, db, mailer=None, *, clock: Callable[[], float] = time.time):
        self.db = db
        self.mailer = mailer
        self.clock = clock
        self.hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=1, type=Type.ID)
        self.sessions: dict[str, Session] = {}
        self._dummy = self.hasher.hash(secrets.token_urlsafe(24))
        self.migration_backup = None
        self.initialize()

    def initialize(self):
        version = self.db.get_setting('accounts_schema_version', 0)
        if int(version) > 1:
            raise AccountError("Аккаунт базасы жаңарақ нұсқаға тиесілі.")
        if getattr(self.db, 'backend', 'sqlite') == 'postgresql':
            if int(version) != 1:
                raise AccountError('PostgreSQL аккаунт кестелері дайын емес. Базаны баптаңыз.')
            return
        if not version and self.db.path != ':memory:':
            original = Path(self.db.path)
            path = original.parent / 'backups' / f"before_accounts_31_{time.time_ns()}.db"
            self.migration_backup = self.db.backup(path)
        statements = [
            '''CREATE TABLE IF NOT EXISTS app_users (
                id INTEGER PRIMARY KEY AUTOINCREMENT, full_name TEXT NOT NULL,
                email TEXT NOT NULL COLLATE NOCASE UNIQUE, password_hash TEXT NOT NULL,
                department TEXT NOT NULL DEFAULT '', is_admin INTEGER NOT NULL DEFAULT 0,
                active INTEGER NOT NULL DEFAULT 0, email_verified INTEGER NOT NULL DEFAULT 0,
                auth_version INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)''',
            '''CREATE TABLE IF NOT EXISTS auth_attempts (
                email TEXT PRIMARY KEY COLLATE NOCASE, failures INTEGER NOT NULL DEFAULT 0,
                blocked_until REAL NOT NULL DEFAULT 0)''',
            '''CREATE TABLE IF NOT EXISTS auth_codes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES app_users(id), email TEXT NOT NULL,
                purpose TEXT NOT NULL, code_hash TEXT NOT NULL, created_at REAL NOT NULL,
                expires_at REAL NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                consumed INTEGER NOT NULL DEFAULT 0)''',
            '''CREATE TABLE IF NOT EXISTS code_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT NOT NULL,
                purpose TEXT NOT NULL, created_at REAL NOT NULL)''',
            '''CREATE TABLE IF NOT EXISTS account_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT, happened_at TEXT NOT NULL,
                user_id INTEGER, actor TEXT NOT NULL DEFAULT '', action TEXT NOT NULL,
                details TEXT NOT NULL DEFAULT '')''',
            'CREATE INDEX IF NOT EXISTS idx_auth_codes_lookup ON auth_codes(email,purpose,id)',
            'CREATE INDEX IF NOT EXISTS idx_code_requests ON code_requests(email,purpose,created_at)',
        ]
        with self.db._transaction() as conn:
            for sql in statements:
                conn.execute(sql)
            conn.execute("INSERT OR REPLACE INTO settings(key,value) VALUES ('accounts_schema_version','1')")

    @staticmethod
    def _public(row) -> dict:
        return {k: row[k] for k in ('id','full_name','email','department','is_admin','active','email_verified','created_at','updated_at')}

    def _event(self, conn, action: str, user=None, details: str = ''):
        conn.execute('INSERT INTO account_events(happened_at,user_id,actor,action,details) VALUES (?,?,?,?,?)',
                     (stamp(self.clock()), user['id'] if user else None, user['email'] if user else '', action, details))

    def has_users(self) -> bool:
        with self.db._lock:
            return bool(self.db._conn.execute('SELECT 1 FROM app_users LIMIT 1').fetchone())

    def register(self, full_name: str, email: str, password: str, confirm: str, department: str = '') -> dict:
        name = name_text(full_name, 'Аты-жөні')
        email = email_address(email)
        department = name_text(department, 'Бөлім', required=False)
        hashed = self.hasher.hash(password_policy(password, confirm))
        try:
            with self.db._transaction() as conn:
                first = conn.execute('SELECT COUNT(*) FROM app_users').fetchone()[0] == 0
                now = stamp(self.clock())
                uid = conn.execute('''INSERT INTO app_users(full_name,email,password_hash,department,is_admin,active,created_at,updated_at)
                    VALUES (?,?,?,?,?,?,?,?)''', (name,email,hashed,department,int(first),int(first),now,now)).lastrowid
                row = conn.execute('SELECT * FROM app_users WHERE id=?', (uid,)).fetchone()
                self._event(conn, 'Тіркелу', row, 'Алғашқы жергілікті әкімші' if first else 'Әкімші растауын күтеді')
            return self._public(row)
        except sqlite3.IntegrityError as exc:
            raise AccountError("Бұл пошта тіркелген. Кіруді немесе құпиясөзді қалпына келтіруді қолданыңыз.") from exc

    def _verify(self, hashed: str, password: str) -> bool:
        try:
            return self.hasher.verify(hashed, password)
        except (VerificationError, InvalidHashError):
            return False

    def login(self, email: str, password: str) -> str:
        email = email_address(email)
        if not isinstance(password, str) or len(password) > 128:
            raise AccountError("Пошта немесе құпиясөз дұрыс емес.")
        now = self.clock()
        with self.db._lock:
            row = self.db._conn.execute('SELECT * FROM app_users WHERE email=?', (email,)).fetchone()
            attempt = self.db._conn.execute('SELECT * FROM auth_attempts WHERE email=?', (email,)).fetchone()
        if attempt and attempt['blocked_until'] > now:
            raise AccountError("Кіру уақытша шектелді. 5 минуттан кейін қайта көріңіз.")
        valid = self._verify(row['password_hash'] if row else self._dummy, password)
        if not row or not valid:
            with self.db._transaction() as conn:
                previous = conn.execute('SELECT * FROM auth_attempts WHERE email=?', (email,)).fetchone()
                # Verification runs outside the database lock. Another attempt
                # may have reached the limit while this password was checked.
                now = self.clock()
                if previous and previous['blocked_until'] > now:
                    raise AccountError("Кіру уақытша шектелді. 5 минуттан кейін қайта көріңіз.")
                failures = (previous['failures'] if previous and previous['blocked_until'] == 0 else 0) + 1
                blocked = now + self.LOGIN_BLOCK_SECONDS if failures >= self.LOGIN_LIMIT else 0
                conn.execute('INSERT OR REPLACE INTO auth_attempts(email,failures,blocked_until) VALUES (?,?,?)', (email,failures,blocked))
                self._event(conn, 'Кіру сәтсіз', row, 'Қате тіркелгі деректері')
            raise AccountError("Пошта немесе құпиясөз дұрыс емес.")
        rehashed = self.hasher.hash(password) if self.hasher.check_needs_rehash(row['password_hash']) else None
        with self.db._transaction() as conn:
            current = conn.execute('SELECT * FROM app_users WHERE id=?', (row['id'],)).fetchone()
            # Do not issue a session or overwrite a newly changed password from
            # the snapshot that was read before the slow Argon2 verification.
            if (not current or current['email'] != email
                    or current['password_hash'] != row['password_hash']
                    or current['auth_version'] != row['auth_version']):
                raise AccountError("Тіркелгі деректері өзгерді. Қайта кіріңіз.")
            if not current['active']:
                raise AccountError("Аккаунт әлі белсенді емес. Жергілікті әкімшіден растауды сұраңыз.")
            now = self.clock()
            attempt = conn.execute('SELECT * FROM auth_attempts WHERE email=?', (email,)).fetchone()
            if attempt and attempt['blocked_until'] > now:
                raise AccountError("Кіру уақытша шектелді. 5 минуттан кейін қайта көріңіз.")
            conn.execute('DELETE FROM auth_attempts WHERE email=?', (email,))
            if rehashed is not None:
                conn.execute('UPDATE app_users SET password_hash=? WHERE id=?', (rehashed,current['id']))
            self._event(conn, 'Кіру', current)
            token = secrets.token_urlsafe(32)
            self.sessions[token] = Session(current['id'], current['auth_version'], now+self.SESSION_SECONDS)
        return token

    def require(self, token: str, *, admin: bool = False) -> dict:
        with self.db._lock:
            session = self.sessions.get(token)
            if session is None or session.expires <= self.clock():
                self.sessions.pop(token, None)
                raise SessionError("Сеанс аяқталған. Аккаунтқа қайта кіріңіз.")
            row = self.db._conn.execute('SELECT * FROM app_users WHERE id=?', (session.user_id,)).fetchone()
            if not row or not row['active'] or row['auth_version'] != session.version:
                self.sessions.pop(token, None)
                raise SessionError("Қолжетімділік өзгерген. Аккаунтқа қайта кіріңіз.")
            if admin and not row['is_admin']:
                raise AccountError("Бұл әрекет тек жергілікті әкімшіге рұқсат етілген.")
            return self._public(row)

    def logout(self, token: str):
        with self.db._transaction() as conn:
            session = self.sessions.pop(token, None)
            if session:
                row = conn.execute('SELECT * FROM app_users WHERE id=?', (session.user_id,)).fetchone()
                self._event(conn, 'Шығу', row)

    def update_profile(self, token: str, full_name: str, department: str) -> dict:
        user = self.require(token)
        name, department = name_text(full_name, 'Аты-жөні'), name_text(department, 'Бөлім', False)
        with self.db._transaction() as conn:
            self.require(token)
            conn.execute('UPDATE app_users SET full_name=?,department=?,updated_at=? WHERE id=?', (name,department,stamp(self.clock()),user['id']))
            self._event(conn, 'Профиль өзгерді', user)
        return self.require(token)

    def _check_old(self, user_id: int, password: str):
        with self.db._lock:
            row = self.db._conn.execute('SELECT password_hash FROM app_users WHERE id=?', (user_id,)).fetchone()
        if not isinstance(password,str) or len(password) > 128 or not row or not self._verify(row[0],password):
            raise AccountError("Қазіргі құпиясөз дұрыс емес.")

    def change_password(self, token: str, old_password: str, new_password: str, confirm: str):
        user = self.require(token)
        self._check_old(user['id'], old_password)
        hashed = self.hasher.hash(password_policy(new_password,confirm))
        with self.db._transaction() as conn:
            self.require(token)
            conn.execute('UPDATE app_users SET password_hash=?,auth_version=auth_version+1,updated_at=? WHERE id=?', (hashed,stamp(self.clock()),user['id']))
            conn.execute('UPDATE auth_codes SET consumed=1 WHERE user_id=?', (user['id'],))
            version = conn.execute('SELECT auth_version FROM app_users WHERE id=?',(user['id'],)).fetchone()[0]
            for other,s in list(self.sessions.items()):
                if s.user_id == user['id'] and other != token: self.sessions.pop(other,None)
            self.sessions[token].version = version
            self._event(conn,'Құпиясөз өзгерді',user,'Басқа сеанстар аяқталды')

    def users(self, token: str) -> list[dict]:
        with self.db._lock:
            self.require(token,admin=True)
            return [self._public(row) for row in self.db._conn.execute('SELECT * FROM app_users ORDER BY id')]

    def activate(self, token: str, user_id: int, active: bool):
        with self.db._transaction() as conn:
            admin = self.require(token, admin=True)
            if not isinstance(active, bool):
                raise AccountError("Аккаунт күйі дұрыс емес.")
            row = conn.execute('SELECT id,active,auth_version FROM app_users WHERE id=?',(user_id,)).fetchone()
            if not row: raise AccountError("Пайдаланушы табылмады.")
            user_id = row['id']
            if user_id == admin['id']:
                raise AccountError("Өз аккаунтыңызды бұғаттай алмайсыз.")
            if bool(row['active']) == active:
                return
            conn.execute('UPDATE app_users SET active=?,auth_version=auth_version+1,updated_at=? WHERE id=?', (int(active),stamp(self.clock()),user_id))
            self._event(conn, 'Аккаунт расталды' if active else 'Аккаунт бұғатталды', admin, f"Пайдаланушы ID: {user_id}")
        self._discard_old_sessions(user_id, row['auth_version'])

    def set_admin_role(self, token: str, user_id: int, *, is_admin: bool):
        """Change another user's role and invalidate sessions from the old role."""
        with self.db._transaction() as conn:
            admin = self.require(token, admin=True)
            if not isinstance(is_admin, bool):
                raise AccountError("Аккаунт рөлі дұрыс емес.")
            target = conn.execute('SELECT id,is_admin,active,auth_version FROM app_users WHERE id=?', (user_id,)).fetchone()
            if target is None:
                raise AccountError("Пайдаланушы табылмады.")
            user_id = target['id']
            if user_id == admin['id']:
                raise AccountError("Өз рөліңізді өзгерте алмайсыз.")
            if bool(target['is_admin']) == is_admin:
                return
            if is_admin and not target['active']:
                raise AccountError("Әкімші рөлін беру үшін алдымен аккаунтты белсендіріңіз.")
            conn.execute('''UPDATE app_users SET is_admin=?,auth_version=auth_version+1,updated_at=?
                            WHERE id=?''', (int(is_admin), stamp(self.clock()), user_id))
            action = 'Әкімші рөлі берілді' if is_admin else 'Клиент рөлі берілді'
            self._event(conn, action, admin, f"Пайдаланушы ID: {user_id}")
        self._discard_old_sessions(user_id, target['auth_version'])

    def _discard_old_sessions(self, user_id, previous_version):
        with self.db._lock:
            for key, session in list(self.sessions.items()):
                if session.user_id == user_id and session.version <= previous_version:
                    self.sessions.pop(key, None)

    def _throttle_code(self, email: str, purpose: str):
        now = self.clock()
        with self.db._transaction() as conn:
            conn.execute('DELETE FROM code_requests WHERE created_at<?',(now-86400,))
            recent = conn.execute('SELECT created_at FROM code_requests WHERE email=? AND purpose=? AND created_at>? ORDER BY id DESC', (email,purpose,now-3600)).fetchall()
            if recent and (now-recent[0][0] < self.CODE_COOLDOWN or len(recent) >= 5):
                raise AccountError("Код тым жиі сұралды. Кемінде 60 секунд күтіңіз; сағатына ең көбі 5 рет.")
            conn.execute('INSERT INTO code_requests(email,purpose,created_at) VALUES (?,?,?)',(email,purpose,now))

    def _deliver_code(self, user: dict, target: str, purpose: str):
        code = f"{secrets.randbelow(100_000_000):08d}"
        hashed = self.hasher.hash(code)
        now = self.clock()
        with self.db._transaction() as conn:
            conn.execute('UPDATE auth_codes SET consumed=1 WHERE user_id=? AND purpose=?',(user['id'],purpose))
            ident = conn.execute('''INSERT INTO auth_codes(user_id,email,purpose,code_hash,created_at,expires_at)
                VALUES (?,?,?,?,?,?)''',(user['id'],target,purpose,hashed,now,now+self.CODE_SECONDS)).lastrowid
        title = 'Құпиясөзді қалпына келтіру' if purpose == 'reset' else 'Электрондық поштаны растау'
        body = f"AIU Campus IT\n\n{title}\n\nБір реттік код: {code}\nКод 10 минут жарамды. Оны ешкімге бермеңіз.\nЕгер сұрауды сіз жібермесеңіз, бұл хатты елемеңіз."
        try:
            self.mailer.send(target, f'AIU Campus IT — {title}', body)
        except Exception:
            with self.db._transaction() as conn:
                conn.execute('UPDATE auth_codes SET consumed=1 WHERE id=?',(ident,))
                self._event(conn,'Код жеткізілмеді',user,'SMTP жіберуі сәтсіз; код жарамсыздандырылды')
            raise
        with self.db._transaction() as conn:
            self._event(conn,'Растау коды жіберілді',user,'SMTP сервері қабылдады; код журналға жазылмайды')

    def request_reset(self, email: str) -> str:
        email = email_address(email)
        if self.mailer is None: raise AccountError("SMTP бапталмаған. Әкімшіге хабарласыңыз.")
        self.mailer.ensure_ready()
        self._throttle_code(email,'reset')
        with self.db._lock:
            row = self.db._conn.execute('SELECT * FROM app_users WHERE email=?',(email,)).fetchone()
        if row and row['active'] and row['email_verified']:
            self._deliver_code(dict(row),email,'reset')
        else:
            # Same password-KDF work. Network delivery still has variable timing;
            # this local educational application does not claim constant-time API behaviour.
            self.hasher.hash(secrets.token_urlsafe(16))
        return "Егер белсенді аккаунт пен расталған пошта табылса, оған код жіберіледі. Спам бумасын да тексеріңіз."

    def request_verification(self, token: str, email: str, password: str):
        user = self.require(token)
        self._check_old(user['id'],password)
        email = email_address(email)
        if self.mailer is None: raise AccountError("SMTP бапталмаған.")
        self.mailer.ensure_ready()
        with self.db._lock:
            conflict = self.db._conn.execute('SELECT id FROM app_users WHERE email=? AND id<>?', (email,user['id'])).fetchone()
        if conflict: raise AccountError("Бұл пошта басқа аккаунтқа тіркелген.")
        self._throttle_code(email,'verify')
        self._deliver_code(user,email,'verify')
        return "Растау коды SMTP серверіне берілді. Поштадағы 8 таңбалы кодты енгізіңіз."

    def _consume(self, conn, user_id: int, email: str, purpose: str, code: str) -> bool:
        row = conn.execute('SELECT * FROM auth_codes WHERE user_id=? AND email=? AND purpose=? ORDER BY id DESC LIMIT 1', (user_id,email,purpose)).fetchone()
        if not row or row['consumed'] or row['expires_at'] <= self.clock() or row['attempts'] >= self.CODE_ATTEMPTS:
            return False
        conn.execute('UPDATE auth_codes SET attempts=attempts+1 WHERE id=?',(row['id'],))
        valid = bool(re.fullmatch(r'[0-9]{8}',str(code))) and self._verify(row['code_hash'],str(code))
        if valid or row['attempts']+1 >= self.CODE_ATTEMPTS:
            conn.execute('UPDATE auth_codes SET consumed=1 WHERE id=?',(row['id'],))
        return valid

    def confirm_email(self, token: str, email: str, code: str):
        user = self.require(token)
        email = email_address(email)
        valid = False
        with self.db._transaction() as conn:
            self.require(token)
            conflict = conn.execute('SELECT 1 FROM app_users WHERE email=? AND id<>?',(email,user['id'])).fetchone()
            if conflict: raise AccountError("Бұл пошта басқа аккаунтқа тіркелген.")
            valid = self._consume(conn,user['id'],email,'verify',code)
            if valid:
                conn.execute('UPDATE app_users SET email=?,email_verified=1,auth_version=auth_version+1,updated_at=? WHERE id=?',(email,stamp(self.clock()),user['id']))
                version = conn.execute('SELECT auth_version FROM app_users WHERE id=?',(user['id'],)).fetchone()[0]
                for other, session in list(self.sessions.items()):
                    if session.user_id == user['id'] and other != token: self.sessions.pop(other,None)
                self.sessions[token].version = version
                conn.execute("UPDATE auth_codes SET consumed=1 WHERE user_id=?",(user['id'],))
                self._event(conn,'Пошта расталды',user)
        if not valid: raise AccountError("Код қате, мерзімі өткен немесе қолданылған. Жаңа код сұраңыз.")
        return self.require(token)

    def reset_password(self, email: str, code: str, new_password: str, confirm: str):
        email = email_address(email)
        hashed = self.hasher.hash(password_policy(new_password,confirm))
        valid = False
        with self.db._transaction() as conn:
            row = conn.execute('SELECT * FROM app_users WHERE email=?',(email,)).fetchone()
            if row and row['active'] and row['email_verified']:
                valid = self._consume(conn,row['id'],email,'reset',code)
            if valid:
                conn.execute('UPDATE app_users SET password_hash=?,auth_version=auth_version+1,updated_at=? WHERE id=?', (hashed,stamp(self.clock()),row['id']))
                conn.execute('DELETE FROM auth_attempts WHERE email=?',(email,))
                conn.execute('UPDATE auth_codes SET consumed=1 WHERE user_id=?',(row['id'],))
                for key,s in list(self.sessions.items()):
                    if s.user_id == row['id']: self.sessions.pop(key,None)
                self._event(conn,'Құпиясөз қалпына келді',row,'Барлық сеанстар аяқталды')
        if not valid: raise AccountError("Код қате, мерзімі өткен немесе қолданылған. Жаңа код сұраңыз.")


class _SessionCursor:
    """A cursor retained by a page cannot read more rows after logout.

    This protects application calls, not hostile Python code or direct OS access.
    No raw sqlite connection/cursor is returned through this public interface.
    """
    def __init__(self, cursor, database, accounts, token):
        self.__cursor = cursor
        self.__database, self.__accounts, self.__token = database, accounts, token

    def _call(self, name, *args):
        with self.__database._lock:
            self.__accounts.require(self.__token, admin=True)
            return getattr(self.__cursor, name)(*args)

    def fetchone(self):
        return self._call('fetchone')

    def fetchmany(self, size=None):
        return self._call('fetchmany') if size is None else self._call('fetchmany', size)

    def fetchall(self):
        return self._call('fetchall')

    def close(self):
        # Resource cleanup is safe and necessary even after revocation.
        with self.__database._lock:
            self.__cursor.close()

    def _property(self, name):
        with self.__database._lock:
            self.__accounts.require(self.__token, admin=True)
            return getattr(self.__cursor, name)

    @property
    def lastrowid(self): return self._property('lastrowid')
    @property
    def rowcount(self): return self._property('rowcount')
    @property
    def description(self): return self._property('description')

    def __iter__(self): return self

    def __next__(self):
        with self.__database._lock:
            self.__accounts.require(self.__token, admin=True)
            return next(self.__cursor)


class _SessionConnection:
    """Minimal sqlite interface used by campus services, checked on EVERY call.

    A sqlite3.Connection is callable, but it is not a database method. Earlier
    code incorrectly wrapped it in a Python function and lost .execute().
    """
    def __init__(self, database, accounts, token):
        self.__database, self.__accounts, self.__token = database, accounts, token

    def _execute(self, method, *args):
        with self.__database._lock:
            self.__accounts.require(self.__token, admin=True)
            cursor = getattr(self.__database._conn, method)(*args)
            return _SessionCursor(cursor, self.__database, self.__accounts, self.__token)

    def execute(self, sql, parameters=()):
        return self._execute('execute', sql, parameters)

    def executemany(self, sql, parameters):
        return self._execute('executemany', sql, parameters)


class AuthenticatedDatabase:
    """Administrator workspace access to inventory, settings and campus operations.

    Check the current role again when using a retained method, connection or cursor.
    """
    def __init__(self, database, accounts: AccountService, token: str):
        accounts.require(token, admin=True)
        self._database, self._accounts, self._token = database, accounts, token
        self.__connection = _SessionConnection(database, accounts, token)

    @property
    def _conn(self):
        self._accounts.require(self._token, admin=True)
        return self.__connection

    def __getattr__(self, name: str):
        self._accounts.require(self._token, admin=True)
        value = getattr(self._database, name)
        # Do not treat arbitrary callable data objects as methods.
        if inspect.ismethod(value) or inspect.isfunction(value):
            def guarded(*args, **kwargs):
                with self._database._lock:
                    user = self._accounts.require(self._token, admin=True)
                    result = value(*args, **kwargs)
                    if name in {'add_asset','update_asset','delete_asset','move_asset',
                                'import_assets_csv','record_scan'}:
                        details = f"Жабдық операциясы: {name}"
                        if args and isinstance(args[0], int): details += f"; ID {args[0]}"
                        with self._database._transaction() as conn:
                            self._accounts._event(conn, 'Деректер өзгерді', user, details)
                    return result
            return guarded
        return value

    @contextmanager
    def _transaction(self):
        self._accounts.require(self._token, admin=True)
        with self._database._transaction():
            self._accounts.require(self._token, admin=True)
            yield self.__connection
            # Expiry during a transaction must roll it back, not commit it.
            self._accounts.require(self._token, admin=True)
