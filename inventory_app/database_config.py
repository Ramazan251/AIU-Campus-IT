"""Explicit backend selection and user-protected PostgreSQL credentials.

An explicit SQLite path wins over saved settings. A PostgreSQL failure never
falls back to SQLite: users must not unknowingly edit a different database.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re


class DatabaseConfigError(ValueError):
    pass


@dataclass(frozen=True)
class DatabaseConfig:
    backend: str
    display_name: str
    lock_path: Path
    sqlite_path: Path | None = None
    dsn: str = field(default='', repr=False)
    managed_local: bool = False


def _psycopg_conninfo():
    try:
        from psycopg.conninfo import conninfo_to_dict, make_conninfo
    except ImportError:
        raise DatabaseConfigError(
            'PostgreSQL драйвері орнатылмаған. SETUP_POSTGRESQL.bat файлын ашыңыз.'
        ) from None
    return conninfo_to_dict, make_conninfo


def validate_postgres_fields(value: dict) -> dict:
    if not isinstance(value, dict):
        raise DatabaseConfigError('PostgreSQL баптауы жарамсыз.')
    result = {key: value.get(key, '') for key in ('host', 'port', 'dbname', 'user', 'sslmode')}
    result['host'] = str(result['host']).strip()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.:-]{0,252}', result['host']):
        raise DatabaseConfigError('PostgreSQL серверінің атауын дұрыс енгізіңіз.')
    try:
        port = int(result['port'])
        if (isinstance(result['port'], bool)
                or isinstance(result['port'], float) and not result['port'].is_integer()
                or not 1 <= port <= 65535):
            raise ValueError()
    except (TypeError, ValueError):
        raise DatabaseConfigError('PostgreSQL порты 1–65535 аралығында болсын.') from None
    result['port'] = port
    for key in ('dbname', 'user'):
        result[key] = str(result[key]).strip()
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,62}', result[key]):
            raise DatabaseConfigError('База мен пайдаланушы атауына латын әріптерін, сандарды және _ қолданыңыз.')
    result['sslmode'] = str(result['sslmode'] or 'prefer')
    if result['sslmode'] not in ('disable', 'allow', 'prefer', 'require', 'verify-ca', 'verify-full'):
        raise DatabaseConfigError('PostgreSQL SSL режимі жарамсыз.')
    return result


def _read_secret(root: Path) -> str:
    override = os.environ.get('AIU_DATABASE_PASSWORD')
    if override:
        return override
    path = root / 'config' / 'postgres_secret.dpapi'
    if not path.is_file():
        raise DatabaseConfigError('PostgreSQL құпиясөзі сақталмаған. SETUP_POSTGRESQL.bat файлын ашыңыз.')
    try:
        from .mail_service import SecretStore
        return SecretStore._dpapi(path.read_bytes(), decrypt=True).decode('utf-8')
    except Exception:
        raise DatabaseConfigError('PostgreSQL құпиясөзін осы Windows аккаунты аша алмады. Қосылымды қайта баптаңыз.') from None


def _postgres_config(root: Path, dsn: str, *, managed_local: bool = False) -> DatabaseConfig:
    parse, _ = _psycopg_conninfo()
    try:
        values = parse(dsn)
        fields = validate_postgres_fields({
            'host': values.get('host', 'localhost'),
            'port': values.get('port', '5432'),
            'dbname': values.get('dbname', ''), 'user': values.get('user', ''),
            'sslmode': values.get('sslmode', 'prefer'),
        })
    except Exception:
        raise DatabaseConfigError('PostgreSQL қосылымы жарамсыз. Host, port, dbname және user мәндерін тексеріңіз.') from None
    endpoint = f"{fields['host']}:{fields['port']}/{fields['dbname']}"
    digest = hashlib.sha256(endpoint.encode('utf-8')).hexdigest()[:20]
    return DatabaseConfig('postgresql', f'PostgreSQL · {endpoint}',
                          root / 'data' / f'postgres-{digest}.lock',
                          dsn=dsn, managed_local=managed_local)


def load_database_config(root, sqlite_path=None, *, require_postgres=False) -> DatabaseConfig:
    root = Path(root).resolve()
    if sqlite_path is not None:
        if require_postgres:
            raise DatabaseConfigError('--db және --postgres параметрлерін бірге қолданбаңыз.')
        path = Path(sqlite_path).expanduser().resolve()
        return DatabaseConfig('sqlite', f'SQLite · {path.name}', Path(str(path)+'.lock'), sqlite_path=path)
    override = os.environ.get('AIU_DATABASE_URL')
    if override:
        return _postgres_config(root, override)
    saved = root / 'config' / 'database.json'
    if saved.is_file():
        try:
            values = json.loads(saved.read_text(encoding='utf-8'))
            if not isinstance(values, dict) or values.get('backend') not in ('sqlite', 'postgresql'):
                raise ValueError()
        except (ValueError, OSError):
            raise DatabaseConfigError('config/database.json баптауы жарамсыз. Қосылымды қайта баптаңыз.') from None
        if values['backend'] == 'postgresql':
            fields = validate_postgres_fields(values)
            _, make = _psycopg_conninfo()
            dsn = make(**fields, password=_read_secret(root), connect_timeout=10, application_name='AIU Campus IT')
            return _postgres_config(root, dsn, managed_local=values.get('managed_local') is True)
    if require_postgres:
        raise DatabaseConfigError('PostgreSQL әлі бапталмаған. Алдымен SETUP_POSTGRESQL.bat файлын ашыңыз.')
    path = root / 'data' / 'inventory.db'
    return DatabaseConfig('sqlite', f'SQLite · {path.name}', Path(str(path)+'.lock'), sqlite_path=path)


def save_postgres_config(root, values, password, *, managed_local=False) -> DatabaseConfig:
    root = Path(root).resolve()
    fields = validate_postgres_fields(values)
    if not isinstance(password, str) or not password or len(password) > 4096 or '\x00' in password:
        raise DatabaseConfigError('PostgreSQL құпиясөзі бос немесе жарамсыз.')
    _, make = _psycopg_conninfo()
    result = _postgres_config(root, make(**fields, password=password, connect_timeout=10,
                                       application_name='AIU Campus IT'), managed_local=managed_local)
    try:
        from .mail_service import SecretStore
        encrypted = SecretStore._dpapi(password.encode('utf-8'))
    except Exception:
        raise DatabaseConfigError('Windows құпия қоймасына PostgreSQL құпиясөзін сақтау мүмкін болмады.') from None
    directory = root / 'config'
    directory.mkdir(parents=True, exist_ok=True)
    secret = directory / 'postgres_secret.dpapi'
    config = directory / 'database.json'
    previous = secret.read_bytes() if secret.exists() else None
    secret_tmp = secret.with_suffix('.tmp')
    config_tmp = config.with_suffix('.tmp')
    try:
        secret_tmp.write_bytes(encrypted)
        config_tmp.write_text(json.dumps(dict(backend='postgresql', managed_local=bool(managed_local), **fields),
                                         indent=2, ensure_ascii=False), encoding='utf-8')
        secret_tmp.replace(secret)
        try:
            config_tmp.replace(config)
        except OSError:
            if previous is None:
                secret.unlink(missing_ok=True)
            else:
                secret_tmp.write_bytes(previous)
                secret_tmp.replace(secret)
            raise
    finally:
        secret_tmp.unlink(missing_ok=True)
        config_tmp.unlink(missing_ok=True)
    return result


def open_database(config: DatabaseConfig):
    if config.backend == 'postgresql':
        if config.managed_local:
            from tools.local_postgres import ensure_running
            ensure_running()
        from .postgres_db import PostgresDatabase
        database = PostgresDatabase(config.dsn)
    else:
        from .db import Database
        database = Database(config.sqlite_path)
    database.connection_label = config.display_name
    return database
