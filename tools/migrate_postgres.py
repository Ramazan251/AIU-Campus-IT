"""Copy a current AIU SQLite snapshot to an empty PostgreSQL schema atomically.

The source is opened read-only and read in one SQLite transaction, including
committed WAL data. Credentials come from the application's configuration; no
password or connection-string command-line argument is accepted or printed.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
import sqlite3
import sys
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from inventory_app.db import ASSET_FIELDS, SCHEMA_VERSION


TABLE_ORDER = (
    'assets', 'audit', 'settings', 'scans', 'app_users', 'auth_attempts',
    'auth_codes', 'code_requests', 'account_events', 'campus_rooms',
    'service_tickets', 'ticket_events', 'asset_profiles', 'asset_documents',
    'health_observations', 'analysis_history', 'email_history',
)
SOURCE_COLUMNS = {
    'assets': ASSET_FIELDS,
    'audit': ('id', 'created_at', 'action', 'asset_id', 'inventory_no', 'asset_name', 'before_json', 'after_json', 'details'),
    'settings': ('key', 'value'),
    'scans': ('id', 'created_at', 'source', 'results_json', 'matched_count', 'missing_count', 'unknown_count', 'changed_count'),
    'app_users': ('id', 'full_name', 'email', 'password_hash', 'department', 'is_admin', 'active', 'email_verified', 'auth_version', 'created_at', 'updated_at'),
    'auth_attempts': ('email', 'failures', 'blocked_until'),
    'auth_codes': ('id', 'user_id', 'email', 'purpose', 'code_hash', 'created_at', 'expires_at', 'attempts', 'consumed'),
    'code_requests': ('id', 'email', 'purpose', 'created_at'),
    'account_events': ('id', 'happened_at', 'user_id', 'actor', 'action', 'details'),
    'campus_rooms': ('id', 'name', 'building', 'floor', 'kind', 'required_seats', 'contact', 'notes'),
    'service_tickets': ('id', 'asset_id', 'asset_label', 'location', 'title', 'description', 'reporter', 'assignee', 'priority', 'status', 'blocks_use', 'resolution', 'created_at', 'updated_at', 'reporter_user_id', 'mobile_request_id', 'mobile_photo_path', 'repair_act_snapshot'),
    'ticket_events': ('id', 'ticket_id', 'happened_at', 'actor', 'message', 'event_data'),
    'asset_profiles': ('asset_id', 'photo_path', 'warranty_until', 'notes'),
    'asset_documents': ('id', 'asset_id', 'title', 'relative_path', 'added_at'),
    'health_observations': ('id', 'asset_id', 'recorded_on', 'condition_score', 'repairs_12m', 'downtime_hours', 'note', 'source'),
    'analysis_history': ('id', 'user_id', 'happened_at', 'kind', 'title', 'input_json', 'result_json', 'input_sha256'),
    'email_history': ('id', 'user_id', 'happened_at', 'recipient', 'subject', 'attachment_name', 'status', 'details'),
}
ID_TABLES = tuple(table for table in TABLE_ORDER if 'id' in SOURCE_COLUMNS[table])
BOOTSTRAP_SETTINGS = {
    'postgres_schema_version': '1', 'accounts_schema_version': '1', 'campus_schema_version': '1',
}


class MigrationError(ValueError):
    """A safe user-facing message containing no connection or row contents."""


@dataclass(frozen=True)
class SQLiteSnapshot:
    counts: dict[str, int]
    rows: dict[str, list[tuple[Any, ...]]] = field(repr=False)
    sequences: dict[str, int] = field(repr=False)


def inspect_sqlite(source: str | Path) -> SQLiteSnapshot:
    """Validate and freeze all application tables without modifying the file."""
    path = Path(source).expanduser().resolve()
    if not path.is_file():
        raise MigrationError('SQLite базасы табылмады. --source жолын тексеріңіз.')
    try:
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=15)) as conn:
            conn.execute('PRAGMA query_only = ON')
            conn.execute('BEGIN')
            version = conn.execute('PRAGMA user_version').fetchone()[0]
            if version != SCHEMA_VERSION:
                raise MigrationError('SQLite нұсқасы сәйкес емес. Алдымен осы бағдарламада базаны жаңартыңыз.')
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            if tables != set(TABLE_ORDER):
                raise MigrationError('SQLite кестелері толық емес немесе белгісіз кестелер бар. Ағымдағы AIU базасын таңдаңыз.')
            if [row[0] for row in conn.execute('PRAGMA integrity_check')] != ['ok']:
                raise MigrationError('SQLite тұтастық тексерісінен өтпеді. Көшіру тоқтатылды.')
            if conn.execute('PRAGMA foreign_key_check').fetchone() is not None:
                raise MigrationError('SQLite кестелерінің байланысында қате бар. Көшіру тоқтатылды.')
            rows = {}
            for table in TABLE_ORDER:
                columns = {row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')}
                expected = SOURCE_COLUMNS[table]
                if columns == set(expected):
                    names = ','.join(f'"{name}"' for name in expected)
                elif table == 'ticket_events' and columns == set(expected) - {'event_data'}:
                    names = ','.join(f'"{name}"' if name != 'event_data' else 'NULL' for name in expected)
                elif (table == 'service_tickets' and columns.issubset(expected)
                      and set(expected) - columns - {'repair_act_snapshot'} in (
                          set(), {'reporter_user_id'}, {'mobile_request_id', 'mobile_photo_path'},
                          {'reporter_user_id', 'mobile_request_id', 'mobile_photo_path'},
                      )):
                    defaults = {'reporter_user_id': 'NULL', 'mobile_request_id': 'NULL',
                                'mobile_photo_path': "''", 'repair_act_snapshot': 'NULL'}
                    names = ','.join(f'"{name}"' if name in columns else defaults[name] for name in expected)
                else:
                    raise MigrationError(f'{table}: бағандар нұсқасы сәйкес емес. Көшіру тоқтатылды.')
                rows[table] = list(conn.execute(f'SELECT {names} FROM "{table}"'))
            settings = dict(rows['settings'])
            if any(settings.get(key) != '1' for key in ('accounts_schema_version', 'campus_schema_version')):
                raise MigrationError('Аккаунт немесе кампус схемасы сәйкес емес. Алдымен SQLite базасын жаңартыңыз.')
            if 'postgres_schema_version' in settings:
                raise MigrationError('Бұл бастапқы SQLite базасында PostgreSQL нұсқасының белгісі бар.')
            sequences = {table: 0 for table in ID_TABLES}
            for table, value in conn.execute('SELECT name,seq FROM sqlite_sequence'):
                if table in sequences:
                    if not isinstance(value, int) or value < 0 or value >= 9223372036854775807:
                        raise MigrationError('SQLite жазба нөмірінің санауышы жарамсыз немесе таусылған.')
                    sequences[table] = value
            for table in ID_TABLES:
                maximum = max((row[0] for row in rows[table]), default=0)
                sequences[table] = max(sequences[table], maximum, 0)
                if sequences[table] >= 9223372036854775807:
                    raise MigrationError('SQLite жазба нөмірінің санауышы таусылған.')
            return SQLiteSnapshot({table: len(values) for table, values in rows.items()}, rows, sequences)
    except MigrationError:
        raise
    except (sqlite3.Error, OSError, TypeError, ValueError):
        raise MigrationError('SQLite базасын оқу мүмкін болмады. Жолын және файлдың тұтастығын тексеріңіз.') from None


def _existing_destination(raw, schema: str) -> set[str]:
    tables = {row[0] for row in raw.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema=%s AND table_type='BASE TABLE'",
        (schema,),
    )}
    if tables - set(TABLE_ORDER):
        raise MigrationError('PostgreSQL схемасында басқа кестелер бар. Бос арнайы база немесе схема таңдаңыз.')
    return tables


def _assert_empty_destination(raw, schema: str, tables: set[str]) -> None:
    from psycopg import sql
    if tables:
        names = sql.SQL(',').join(sql.Identifier(schema, table) for table in TABLE_ORDER if table in tables)
        raw.execute(sql.SQL('LOCK TABLE {} IN SHARE ROW EXCLUSIVE MODE').format(names))
    for table in TABLE_ORDER:
        if table not in tables:
            continue
        target = sql.Identifier(schema, table)
        if table == 'settings':
            settings = dict(raw.execute(sql.SQL('SELECT key,value FROM {}').format(target)))
            if any(BOOTSTRAP_SETTINGS.get(key) != value for key, value in settings.items()):
                raise MigrationError('PostgreSQL базасында баптаулар сақталған. Бос база таңдаңыз; деректер ауыстырылмады.')
        elif raw.execute(sql.SQL('SELECT 1 FROM {} LIMIT 1').format(target)).fetchone() is not None:
            raise MigrationError('PostgreSQL базасында деректер бар. Бос база таңдаңыз; деректер ауыстырылмады.')


def _verify_rows(raw, schema: str, snapshot: SQLiteSnapshot) -> None:
    from psycopg import sql
    for table in TABLE_ORDER:
        columns = SOURCE_COLUMNS[table]
        query = sql.SQL('SELECT {} FROM {}').format(
            sql.SQL(',').join(sql.Identifier(name) for name in columns), sql.Identifier(schema, table),
        )
        actual = [tuple(row) for row in raw.execute(query)]
        if table == 'settings':
            actual = [row for row in actual if row[0] != 'postgres_schema_version']
        expected = snapshot.rows[table]
        # Primary keys are the first column in each source column list. Compare
        # mappings rather than relying on PostgreSQL and SQLite collations.
        if len(actual) != len(expected) or {row[0]: row for row in actual} != {row[0]: row for row in expected}:
            raise MigrationError(f'{table}: көшірілген деректер сәйкес емес. Өзгерістер кері қайтарылды.')


def _reset_sequences(raw, schema: str, snapshot: SQLiteSnapshot) -> None:
    from psycopg import sql
    for table, last_id in snapshot.sequences.items():
        name = sql.Identifier(schema, table).as_string(raw)
        sequence = raw.execute(
            "SELECT n.nspname,c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE c.oid=pg_get_serial_sequence(%s,'id')::regclass", (name,),
        ).fetchone()
        if sequence is None:
            raise MigrationError(f'{table}: PostgreSQL нөмірлеу санауышы табылмады.')
        # RESTART is transactional; setval() would survive rollback. Keep IDs
        # above sqlite_sequence, including IDs deleted before this migration.
        raw.execute(sql.SQL('ALTER SEQUENCE {} RESTART WITH {}').format(
            sql.Identifier(sequence[0], sequence[1]), sql.Literal(last_id + 1),
        ))


def migrate_sqlite(source: str | Path, database_url: str, *, schema: str = 'public',
                   database_factory: Callable | None = None) -> dict[str, Any]:
    """Import an untouched source snapshot; any destination failure rolls back."""
    snapshot = inspect_sqlite(source)
    if not database_url:
        raise MigrationError('PostgreSQL қосылымы бапталмаған. SETUP_POSTGRESQL.bat файлын іске қосыңыз.')
    try:
        from psycopg import sql
        if database_factory is None:
            from inventory_app.postgres_db import PostgresDatabase
            database_factory = PostgresDatabase
        with closing(database_factory(database_url, schema=schema)) as db:
            with db._transaction():
                raw = db._raw
                raw.execute("SET LOCAL lock_timeout = '10s'")
                _assert_empty_destination(raw, schema, _existing_destination(raw, schema))
                db.initialize(seed=False)
                _assert_empty_destination(raw, schema, set(TABLE_ORDER))
                for table in TABLE_ORDER:
                    columns = SOURCE_COLUMNS[table]
                    target = sql.Identifier(schema, table)
                    if table == 'settings':
                        raw.execute(sql.SQL('DELETE FROM {} WHERE key <> %s').format(target), ('postgres_schema_version',))
                    query = sql.SQL('INSERT INTO {} ({}) VALUES ({})').format(
                        target, sql.SQL(',').join(sql.Identifier(name) for name in columns),
                        sql.SQL(',').join(sql.Placeholder() for _ in columns),
                    )
                    with raw.cursor() as cursor:
                        cursor.executemany(query, snapshot.rows[table])
                # Check immediate and deferred FK constraints before committing.
                raw.execute('SET CONSTRAINTS ALL IMMEDIATE')
                _verify_rows(raw, schema, snapshot)
                _reset_sequences(raw, schema, snapshot)
    except MigrationError:
        raise
    except ImportError:
        raise MigrationError('PostgreSQL кітапханасы орнатылмаған. SETUP_POSTGRESQL.bat файлын іске қосыңыз.') from None
    except Exception:
        # Driver diagnostics can include usernames, URLs and SQL row contents.
        # Keep the public/CLI error safe; all original data remains in SQLite.
        raise MigrationError('PostgreSQL көшіруі аяқталмады; өзгерістер кері қайтарылды. Қосылымды, рұқсаттарды және бос базаны тексеріңіз.') from None
    return {'tables': len(TABLE_ORDER), 'rows': sum(snapshot.counts.values()),
            'counts': snapshot.counts, 'source_unchanged': True, 'media_files_moved': False}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='AIU SQLite базасын бос PostgreSQL базасына қауіпсіз көшіру')
    parser.add_argument('--source', type=Path, default=ROOT / 'data' / 'inventory.db')
    parser.add_argument('--check', action='store_true', help='Тек бастапқы SQLite базасын тексеру; PostgreSQL-ге жазбау')
    args = parser.parse_args(argv)
    try:
        if args.check:
            snapshot = inspect_sqlite(args.source)
            print(f'SQLite дайын: {len(snapshot.counts)} кесте, {sum(snapshot.counts.values())} жазба. Деректер өзгерген жоқ.')
            return 0
        from inventory_app.database_config import load_database_config
        config = load_database_config(ROOT)
        if config.backend != 'postgresql':
            raise MigrationError('Алдымен SETUP_POSTGRESQL.bat арқылы PostgreSQL қосылымын баптаңыз.')
        if config.managed_local:
            from tools.local_postgres import ensure_running
            ensure_running()
        result = migrate_sqlite(args.source, config.dsn)
        print(f"Көшірілді: {result['tables']} кесте, {result['rows']} жазба.")
        print('Бастапқы SQLite базасы өзгермеді. Аккаунттар мен құпиясөздер сақталды.')
        print('Фотолар мен құжаттар осы жобаның data/media бумасында қалады.')
        return 0
    except MigrationError as exc:
        print(str(exc), file=sys.stderr)
    except Exception:
        print('Баптауды оқу мүмкін болмады. SETUP_POSTGRESQL.bat файлын қайта іске қосыңыз.', file=sys.stderr)
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
