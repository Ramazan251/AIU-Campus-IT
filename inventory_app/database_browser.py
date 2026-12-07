"""Read the application's tables using the active SQLite or PostgreSQL connection."""
from __future__ import annotations

TABLE_LABELS = {
    'assets': 'Жабдықтар',
    'campus_rooms': 'Бөлмелер',
    'service_tickets': 'IT өтінімдері',
    'ticket_events': 'Өтінімдер тарихы',
    'asset_profiles': 'Жабдық паспорттары',
    'asset_documents': 'Жабдық құжаттары',
    'health_observations': 'Техникалық күй',
    'scans': 'Түгендеу нәтижелері',
    'analysis_history': 'Талдаулар тарихы',
    'audit': 'Жабдық өзгерістері',
    'email_history': 'Пошта тарихы',
    'app_users': 'Пайдаланушылар',
    'account_events': 'Аккаунт оқиғалары',
    'auth_attempts': 'Кіру әрекеттері',
    'auth_codes': 'Растау әрекеттері',
    'code_requests': 'Код сұраулары',
    'settings': 'Баптаулар',
}

# Explicit projections keep credentials out of the result set even if columns
# are added to either account table in a later schema.
ACCOUNT_COLUMNS = {
    'app_users': 'id, full_name, email, department, is_admin, active, email_verified, created_at, updated_at',
    'auth_codes': 'id, user_id, email, purpose, created_at, expires_at, attempts, consumed',
}
PRIMARY_KEYS = {'settings': 'key', 'auth_attempts': 'email', 'asset_profiles': 'asset_id'}


class DatabaseBrowser:
    def __init__(self, database):
        self.db = database

    def tables(self):
        with self.db._lock:
            conn = self.db._conn
            if self.db.backend == 'postgresql':
                query = ("SELECT table_name FROM information_schema.tables "
                         "WHERE table_schema=current_schema() AND table_type='BASE TABLE'")
            else:
                query = "SELECT name FROM sqlite_master WHERE type='table'"
            existing = {row[0] for row in conn.execute(query)}
            tables = [name for name in TABLE_LABELS if name in existing]
            if not tables:
                return []
            # Only source-controlled table names enter SQL. One round trip gets
            # all counts, including for an authenticated remote connection.
            query = ' UNION ALL '.join(
                f'SELECT \'{name}\', COUNT(*) FROM "{name}"' for name in tables
            )
            counts = {row[0]: row[1] for row in conn.execute(query)}
        return [dict(name=name, label=TABLE_LABELS[name], count=counts[name]) for name in tables]

    def page(self, table, *, offset=0, limit=100):
        if table not in TABLE_LABELS:
            raise ValueError('Белгісіз кесте.')
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError('Беттің өлшемі немесе орны жарамсыз.')
        projection = ACCOUNT_COLUMNS.get(table, '*')
        order = PRIMARY_KEYS.get(table, 'id')
        with self.db._lock:
            conn = self.db._conn
            total = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            last_offset = (max(0, total - 1) // limit) * limit
            offset = min(offset, last_offset)
            cursor = conn.execute(
                f'SELECT {projection} FROM "{table}" ORDER BY "{order}" LIMIT ? OFFSET ?',
                (limit, offset),
            )
            columns = [field[0] for field in cursor.description]
            rows = [tuple(row[name] for name in columns) for row in cursor.fetchall()]
        return dict(columns=columns, rows=rows, offset=offset, total=total)
