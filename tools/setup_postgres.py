"""Provision local PostgreSQL, migrate first, then activate the connection.

The application's existing SQLite file is never replaced or deleted. Both
application locks remain held until data verification and config activation end.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime
import os
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def setup_local(root=ROOT):
    from PySide6.QtCore import QLockFile
    from psycopg.conninfo import make_conninfo
    from inventory_app.database_config import (
        load_database_config, save_postgres_config, _postgres_config,
    )
    from inventory_app.postgres_db import PostgresDatabase
    from tools.local_postgres import ensure_running, get_db_credentials
    from tools.migrate_postgres import (
        migrate_sqlite, inspect_sqlite, _verify_rows, TABLE_ORDER,
    )

    root = Path(root).resolve()
    if os.environ.get('AIU_DATABASE_URL'):
        raise ValueError('AIU_DATABASE_URL орнатылған. Жергілікті базаны баптау үшін осы орта айнымалысын алып тастаңыз.')
    source = root / 'data' / 'inventory.db'
    source.parent.mkdir(parents=True, exist_ok=True)
    source_lock = QLockFile(str(source)+'.lock')
    source_lock.setStaleLockTime(30000)
    if not source_lock.tryLock(0):
        raise ValueError('AIU Campus IT ашық тұр. Бағдарламаны жабыңыз да, SETUP_POSTGRESQL.bat файлын қайта ашыңыз.')
    pg_lock = None
    try:
        print('PostgreSQL сервері дайындалып жатыр…', flush=True)
        ensure_running()
        credentials = get_db_credentials()
        dsn = make_conninfo(**credentials, connect_timeout=10, application_name='AIU Campus IT setup')
        pending = _postgres_config(root, dsn, managed_local=True)
        pg_lock = QLockFile(str(pending.lock_path))
        pg_lock.setStaleLockTime(30000)
        if not pg_lock.tryLock(0):
            raise ValueError('PostgreSQL базасымен ашылған AIU Campus IT терезесін алдымен жабыңыз.')
        current = load_database_config(root)
        with closing(PostgresDatabase(dsn)) as db:
            tables = {r[0] for r in db._raw.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'"
            )}
            if tables - set(TABLE_ORDER):
                raise ValueError('PostgreSQL базасында басқа жобаның кестелері бар. Олар өзгертілмеді.')
            populated = any(db._conn.execute('SELECT 1 FROM '+table+' LIMIT 1').fetchone()
                            for table in TABLE_ORDER if table != 'settings' and table in tables)
            if populated:
                if not (current.backend == 'postgresql' and current.managed_local
                        and current.display_name == pending.display_name):
                    # A previous import may have committed before configuration
                    # could be saved. Only recover it if every source row agrees.
                    if tables != set(TABLE_ORDER) or not source.is_file():
                        raise ValueError('PostgreSQL ішінде деректер бар. Қайта көшіру орындалмады.')
                    with db._raw.transaction():
                        db._raw.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
                        _verify_rows(db._raw, 'public', inspect_sqlite(source))
                result = {'existing': True}
            else:
                result = None
        backup = None
        if result is None:
            if source.is_file():
                # SQLite backup API includes committed WAL pages. Import this
                # immutable copy, leaving the source and its identifiers intact.
                backup = root / 'data' / 'backups' / ('before_postgres_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f')+'.db')
                backup.parent.mkdir(parents=True, exist_ok=True)
                with closing(sqlite3.connect(source.as_uri()+'?mode=ro', uri=True)) as src:
                    with closing(sqlite3.connect(backup)) as dest:
                        src.backup(dest)
                print('SQLite деректері көшіріліп, салыстырылып жатыр…', flush=True)
                result = migrate_sqlite(backup, dsn)
            else:
                with closing(PostgresDatabase(dsn)) as db:
                    db.initialize(seed=False)
                result = {'tables': len(TABLE_ORDER), 'rows': 0, 'existing': False}
        fields = {key: credentials[key] for key in ('host', 'port', 'dbname', 'user', 'sslmode')}
        config = save_postgres_config(root, fields, credentials['password'], managed_local=True)
        return dict(result, display_name=config.display_name, backup=str(backup) if backup else None)
    finally:
        if pg_lock is not None:
            pg_lock.unlock()
        source_lock.unlock()


def main(argv=None):
    parser = argparse.ArgumentParser(description='Жергілікті PostgreSQL орнату және SQLite деректерін көшіру')
    parser.add_argument('--local', action='store_true', help='Осы компьютердегі PostgreSQL (әдепкі)')
    parser.parse_args(argv)
    from PySide6.QtCore import QCoreApplication
    app = QCoreApplication.instance() or QCoreApplication([])
    try:
        result = setup_local()
        print('Дайын: '+result['display_name'])
        if result.get('existing'):
            print('Бұрынғы PostgreSQL деректері сақталды; қайта көшірілмеді.')
        else:
            print(f"Көшірілген кесте: {result['tables']}; жазба: {result['rows']}.")
        if result['backup']:
            print('Көшіру алдындағы резерв: '+result['backup'])
        print('OPEN_POSTGRESQL.bat арқылы кіріңіз. Қолданбадағы логин мен құпиясөз сақталған.')
        return 0
    except Exception as exc:
        # Never print traceback/driver diagnostics containing DSNs or row values.
        if isinstance(exc, (ValueError, RuntimeError)):
            print(str(exc), file=sys.stderr)
        else:
            print('Баптау аяқталмады. Сервер мен жоба бумасының қолжетімділігін тексеріңіз.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
