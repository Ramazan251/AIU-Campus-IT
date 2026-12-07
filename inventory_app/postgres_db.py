"""PostgreSQL storage retaining the application's existing Database API.

SQL values always remain bound parameters. The small SQL adapter handles only
the three SQLite statement forms used by this project; it is not a general SQL
translator. No connection string or server error detail is exposed to the UI.
"""
from __future__ import annotations

from collections.abc import Mapping
from contextlib import contextmanager
from pathlib import Path
import re
import sqlite3
import threading
from typing import Any

from .db import Database, _sample_assets, validate_asset

TABLE_ORDER = (
    'assets', 'audit', 'settings', 'scans', 'app_users', 'auth_attempts',
    'auth_codes', 'code_requests', 'account_events', 'campus_rooms',
    'service_tickets', 'ticket_events', 'asset_profiles', 'asset_documents',
    'health_observations', 'analysis_history', 'email_history',
)
ID_TABLES = frozenset(TABLE_ORDER) - {'settings', 'auth_attempts', 'asset_profiles'}
WRITE_LOCK_KEY = 0x41495543414D5055


class Row(Mapping):
    """Named and positional access, as provided by sqlite3.Row."""
    def __init__(self, names, values):
        self._names, self._values = tuple(names), tuple(values)
        self._positions = {name: i for i, name in enumerate(self._names)}

    def __getitem__(self, key):
        return self._values[key if isinstance(key, (int, slice)) else self._positions[key]]

    def __iter__(self):
        return iter(self._names)

    def __len__(self):
        return len(self._names)


def _parts(statement):
    """Yield (protected, text) without changing quoted values or SQL comments."""
    pos, start, length = 0, 0, len(statement)
    while pos < length:
        char = statement[pos]
        end = None
        if char in "'\"":
            quote, end = char, pos + 1
            while end < length:
                if statement[end] == quote:
                    if end + 1 < length and statement[end + 1] == quote:
                        end += 2
                        continue
                    end += 1
                    break
                end += 1
        elif statement.startswith('--', pos):
            newline = statement.find('\n', pos + 2)
            end = length if newline < 0 else newline + 1
        elif statement.startswith('/*', pos):
            end, depth = pos + 2, 1
            while end < length and depth:
                if statement.startswith('/*', end):
                    depth += 1
                    end += 2
                elif statement.startswith('*/', end):
                    depth -= 1
                    end += 2
                else:
                    end += 1
        elif char == '$':
            tag = re.match(r'\$(?:[A-Za-z_][A-Za-z_0-9]*)?\$', statement[pos:])
            if tag:
                delimiter = tag.group()
                closing = statement.find(delimiter, pos + len(delimiter))
                end = length if closing < 0 else closing + len(delimiter)
        if end is not None:
            if start < pos:
                yield False, statement[start:pos]
            yield True, statement[pos:end]
            pos = start = end
        else:
            pos += 1
    if start < length:
        yield False, statement[start:]


def translate_query(statement: str, *, parameters: bool = True):
    """Return psycopg SQL and whether an automatic RETURNING id was added."""
    statement = statement.strip().rstrip(';')
    replace = re.match(r'INSERT\s+OR\s+REPLACE\s+INTO\s+(\w+)\b', statement, re.I)
    ignore = re.match(r'INSERT\s+OR\s+IGNORE\s+INTO\s+(\w+)\b', statement, re.I)
    if replace:
        table = replace.group(1).lower()
        suffixes = {
            'settings': ' ON CONFLICT(key) DO UPDATE SET value=excluded.value',
            'auth_attempts': (' ON CONFLICT(email) DO UPDATE SET '
                              'failures=excluded.failures,blocked_until=excluded.blocked_until'),
        }
        if table not in suffixes:
            raise ValueError('Бұл INSERT OR REPLACE сұрауына PostgreSQL бейімдеуі жоқ.')
        statement = 'INSERT INTO ' + table + statement[replace.end():] + suffixes[table]
    elif ignore:
        if ignore.group(1).lower() != 'campus_rooms':
            raise ValueError('Бұл INSERT OR IGNORE сұрауына PostgreSQL бейімдеуі жоқ.')
        statement = 'INSERT INTO campus_rooms' + statement[ignore.end():] + ' ON CONFLICT(name) DO NOTHING'
    pieces, unquoted = [], []
    for protected, part in _parts(statement):
        if parameters:
            part = part.replace('%', '%%')
        if not protected:
            part = re.sub(r'\bCOLLATE\s+NOCASE\b', '', part, flags=re.I)
            part = part.replace('?', '%s')
            unquoted.append(part)
        else:
            unquoted.append(' ' * len(part))
        pieces.append(part)
    result, structural = ''.join(pieces), ''.join(unquoted)
    inserted = re.match(r'\s*INSERT\s+INTO\s+(\w+)\b', structural, re.I)
    returning = bool(inserted and inserted.group(1).lower() in ID_TABLES
                     and not re.search(r'\bRETURNING\b', structural, re.I))
    if returning:
        result += ' RETURNING id'
    return result, returning


class Cursor:
    """Buffered rows release server cursors before UI callbacks run."""
    def __init__(self, rows=(), description=None, rowcount=-1, lastrowid=None):
        self._rows, self._position = list(rows), 0
        self.description, self.rowcount, self.lastrowid = description, rowcount, lastrowid

    def fetchone(self):
        if self._position >= len(self._rows):
            return None
        row = self._rows[self._position]
        self._position += 1
        return row

    def fetchmany(self, size=1):
        if size is None:
            size = 1
        result = self._rows[self._position:self._position + size]
        self._position += len(result)
        return result

    def fetchall(self):
        result = self._rows[self._position:]
        self._position = len(self._rows)
        return result

    def close(self):
        self._rows.clear()

    def __iter__(self):
        return self

    def __next__(self):
        row = self.fetchone()
        if row is None:
            raise StopIteration
        return row


class Connection:
    def __init__(self, database):
        self.database = database

    def execute(self, statement, parameters=()):
        database = self.database
        with database._lock:
            database._ensure_open()
            sql, added_returning = translate_query(statement, parameters=bool(parameters))
            try:
                with database._raw.cursor() as cursor:
                    cursor.execute(sql, parameters or None)
                    description = cursor.description
                    names = [column.name for column in description] if description else []
                    rows = [Row(names, values) for values in cursor.fetchall()] if description else []
                    ident = rows[0]['id'] if added_returning and rows else None
                    return Cursor(rows, description, cursor.rowcount, ident)
            except database._psycopg.Error as exc:
                database._raise_safe(exc)

    def executemany(self, statement, parameters):
        count, last = 0, None
        for values in parameters:
            result = self.execute(statement, values)
            count += max(0, result.rowcount)
            last = result.lastrowid
        return Cursor(rowcount=count, lastrowid=last)

    def close(self):
        self.database._raw.close()


class PostgresDatabase(Database):
    backend = 'postgresql'
    backup_format = 'sqlite'

    def __init__(self, dsn: str, *, connect_timeout: int = 10, schema: str = 'public'):
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,62}', schema):
            raise ValueError('PostgreSQL схема атауы жарамсыз.')
        try:
            import psycopg
            from psycopg import sql
        except ImportError:
            raise RuntimeError('PostgreSQL драйвері жоқ. SETUP_POSTGRESQL.bat файлын іске қосыңыз.') from None
        self._psycopg, self._sql = psycopg, sql
        self._lock, self._closed = threading.RLock(), False
        self.schema = schema
        self.path = 'postgresql'
        self.connection_label = 'PostgreSQL'
        self.migration_backup_path = None
        try:
            self._raw = psycopg.connect(dsn, autocommit=True, connect_timeout=connect_timeout,
                                       application_name='AIU Campus IT')
            self._raw.execute(sql.SQL('SET search_path TO {}, pg_catalog').format(sql.Identifier(schema)))
        except psycopg.Error:
            if hasattr(self, '_raw'):
                self._raw.close()
            raise RuntimeError('PostgreSQL қосылымы ашылмады. Серверді, база атауын, пайдаланушы мен құпиясөз баптауын тексеріңіз.') from None
        self._conn = Connection(self)

    def _raise_safe(self, exc):
        if isinstance(exc, self._psycopg.IntegrityError):
            constraint = getattr(getattr(exc, 'diag', None), 'constraint_name', '') or ''
            field = next((name for name in ('barcode', 'serial_no', 'inventory_no', 'email')
                          if name in constraint), 'record')
            raise sqlite3.IntegrityError('PostgreSQL constraint: ' + field) from None
        code = getattr(exc, 'sqlstate', '') or ''
        suffix = ' (SQLSTATE ' + code + ')' if re.fullmatch(r'[A-Z0-9]{5}', code) else ''
        raise RuntimeError('PostgreSQL операциясы орындалмады. Қосылымды немесе база рұқсаттарын тексеріңіз.' + suffix) from None

    @contextmanager
    def _transaction(self):
        with self._lock:
            self._ensure_open()
            try:
                with self._raw.transaction():
                    self._raw.execute("SET LOCAL lock_timeout = '15s'")
                    self._raw.execute("SET LOCAL statement_timeout = '120s'")
                    # Mirrors SQLite BEGIN IMMEDIATE across different desktops:
                    # first-admin setup, barcode allocation and OTP consumption
                    # all retain their serialized read/modify/write semantics.
                    self._raw.execute('SELECT pg_advisory_xact_lock(%s)', (WRITE_LOCK_KEY,))
                    yield self._conn
            except self._psycopg.Error as exc:
                self._raise_safe(exc)

    def initialize(self, seed: bool = True):
        from .campus_service import ensure_mobile_ticket_schema
        sql = self._sql
        with self._transaction() as conn:
            exists = self._raw.execute('SELECT to_regclass(%s)',
                                       (f'"{self.schema}"."settings"',)).fetchone()[0]
            if exists:
                version = self.get_setting('postgres_schema_version', 0)
                if int(version) > 1:
                    raise ValueError('PostgreSQL базасы жаңарақ бағдарламаға тиесілі.')
                for key in ('accounts_schema_version', 'campus_schema_version'):
                    if int(self.get_setting(key, 0)) > 1:
                        raise ValueError('PostgreSQL кестелері жаңарақ бағдарламаға тиесілі.')
            self._raw.execute(sql.SQL('CREATE SCHEMA IF NOT EXISTS {}').format(sql.Identifier(self.schema)))
            schema = Path(__file__).with_name('postgres_schema.sql').read_text(encoding='utf-8')
            # Schema contains only ordinary CREATE TABLE / CREATE INDEX statements.
            # Execute one at a time inside the same transaction for atomic setup.
            for statement in schema.split(';'):
                if statement.strip():
                    self._raw.execute(statement)
            ensure_mobile_ticket_schema(conn, self.backend)
            for key in ('postgres_schema_version', 'accounts_schema_version', 'campus_schema_version'):
                conn.execute('INSERT INTO settings(key,value) VALUES (?,?) ON CONFLICT(key) DO NOTHING', (key, '1'))
            if seed and not self.get_setting('sample_seeded', False):
                if conn.execute('SELECT COUNT(*) FROM assets').fetchone()[0] == 0:
                    for asset in _sample_assets():
                        self._insert(conn, validate_asset(asset), action='seed')
                conn.execute("INSERT INTO settings(key,value) VALUES ('sample_seeded','true') ON CONFLICT(key) DO UPDATE SET value=excluded.value")

    def backup(self, dest):
        """Export a consistent, portable SQLite copy, including account hashes.

        This .db file can be opened offline or imported into an empty PostgreSQL
        database with tools/migrate_postgres.py. Media remains in the ZIP layer.
        """
        destination = Path(dest).expanduser().resolve()
        from .accounts import AccountService
        from .campus_service import CampusService
        from .history_service import HistoryService
        with self._lock:
            self._ensure_open()
            if self._raw.info.transaction_status != self._psycopg.pq.TransactionStatus.IDLE:
                raise RuntimeError('Резервтік көшірме ашық транзакциядан тыс жасалуы тиіс.')
            try:
                with self._raw.transaction():
                    self._raw.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
                    snapshot = {table: self._conn.execute('SELECT * FROM ' + table).fetchall()
                                for table in TABLE_ORDER}
                    snapshot['settings'] = [row for row in snapshot['settings']
                                            if row['key'] != 'postgres_schema_version']
                    sequence_highwater = {}
                    for table in ID_TABLES:
                        sequence = self._raw.execute('SELECT pg_get_serial_sequence(%s,%s)',
                                                      (f'"{self.schema}"."{table}"', 'id')).fetchone()[0]
                        if sequence:
                            parts = sequence.split('.')
                            # Generated names are returned by PostgreSQL, quoted
                            # via Identifier before querying sequence state.
                            seq_name = parts[-1].strip('"')
                            seq_schema = parts[0].strip('"') if len(parts) > 1 else self.schema
                            row = self._raw.execute(self._sql.SQL('SELECT last_value,is_called FROM {}.{}').format(
                                self._sql.Identifier(seq_schema), self._sql.Identifier(seq_name))).fetchone()
                            # After import ALTER SEQUENCE RESTART WITH n leaves
                            # is_called=false; n-1 remains the reserved highwater.
                            sequence_highwater[table] = int(row[0]) if row[1] else max(0, int(row[0]) - 1)
            except self._psycopg.Error as exc:
                self._raise_safe(exc)
        with Database(':memory:') as portable:
            portable.initialize(seed=False)
            accounts = AccountService(portable)
            CampusService(portable, destination.parent).initialize()
            HistoryService(portable, accounts)
            with portable._transaction() as conn:
                for table in reversed(TABLE_ORDER):
                    conn.execute('DELETE FROM ' + table)
                for table in TABLE_ORDER:
                    rows = snapshot[table]
                    if rows:
                        fields = list(rows[0].keys())
                        query = ('INSERT INTO ' + table + '(' + ','.join(fields) + ') VALUES ('
                                 + ','.join('?' for _ in fields) + ')')
                        conn.executemany(query, [tuple(row[field] for field in fields) for row in rows])
                for table, maximum in sequence_highwater.items():
                    conn.execute('DELETE FROM sqlite_sequence WHERE name=?', (table,))
                    conn.execute('INSERT INTO sqlite_sequence(name,seq) VALUES (?,?)', (table, maximum))
            return portable.backup(destination)

    def close(self):
        with self._lock:
            if not self._closed:
                self._raw.close()
                self._closed = True
