"""Open this application's local psql console without printing credentials."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    from inventory_app.database_config import load_database_config
    from tools.local_postgres import ensure_running, get_db_credentials
    config = load_database_config(ROOT, require_postgres=True)
    if not config.managed_local:
        print('Бұл консоль осы компьютерде SETUP_POSTGRESQL.bat арқылы қосылған базаға арналған.')
        return 1
    runtime = ensure_running()
    credentials = get_db_credentials()
    environment = os.environ.copy()
    environment.update(PGPASSWORD=credentials['password'], PGCLIENTENCODING='UTF8',
                       PGCONNECT_TIMEOUT='10', PGSSLMODE='disable')
    print('AIU Campus IT · PostgreSQL консоль')
    print('Кестелер: \\dt | Кесте құрылымы: \\d assets | Шығу: \\q')
    print('Мысал: SELECT inventory_no, name, status FROM assets;')
    return subprocess.call([
        str(Path(runtime['bin_dir'])/'psql.exe'), '-X', '-w',
        '-h', credentials['host'], '-p', str(credentials['port']),
        '-U', credentials['user'], '-d', credentials['dbname'],
    ], env=environment)


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception:
        print('PostgreSQL консоль ашылмады. Алдымен SETUP_POSTGRESQL.bat файлын іске қосыңыз.', file=sys.stderr)
        raise SystemExit(1)
