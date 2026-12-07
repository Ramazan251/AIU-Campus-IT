"""Managed, loopback-only PostgreSQL for the Windows desktop application.

The official EDB ZIP is linked by postgresql.org/download/windows/. Binaries,
cluster data and DPAPI-protected bootstrap secrets stay outside OneDrive.
No Windows service or machine-wide PATH change is made. Public functions never
print credentials; get_db_credentials() is for the application's setup code.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import zipfile


VERSION = '18.7'
MAJOR = '18'
ARCHIVE_NAME = 'postgresql-18.7-1-windows-x64-binaries.zip'
DOWNLOAD_URL = 'https://get.enterprisedb.com/postgresql/' + ARCHIVE_NAME
DOWNLOAD_SOURCE = 'https://www.enterprisedb.com/download-postgresql-binaries'
ARCHIVE_BYTES = 389_515_503
DEFAULT_PORT = 54329
ADMIN_USER = 'aiu_bootstrap'
APP_USER = 'aiu_app'
APP_DATABASE = 'aiu_campus'


class LocalPostgresError(RuntimeError):
    pass


def installation_root(root=None) -> Path:
    if os.name != 'nt':
        raise LocalPostgresError('Жергілікті PostgreSQL орнатуы Windows үшін жасалған.')
    if root is not None:
        return Path(root).expanduser().resolve()
    base = os.environ.get('LOCALAPPDATA')
    if not base:
        raise LocalPostgresError('Windows жергілікті деректер бумасы табылмады.')
    return (Path(base) / 'AIU Campus IT' / 'PostgreSQL').resolve()


def _run(arguments, *, timeout=60, check=True, capture=True):
    """Launch native helpers hidden and never include their output in errors."""
    try:
        result = subprocess.run(
            [str(arg) for arg in arguments],
            stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
            stderr=subprocess.PIPE if capture else subprocess.DEVNULL, timeout=timeout,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        raise LocalPostgresError('PostgreSQL құралы орындалмады немесе күту уақыты аяқталды.') from None
    if check and result.returncode:
        raise LocalPostgresError('PostgreSQL құралы қатемен аяқталды. Сервер журналы мен орнату бумасын тексеріңіз.')
    return result


@contextmanager
def _setup_lock(root: Path):
    import msvcrt
    root.mkdir(parents=True, exist_ok=True)
    with (root / 'setup.lock').open('a+b') as handle:
        handle.seek(0, 2)
        if handle.tell() == 0:
            handle.write(b'0'); handle.flush()
        deadline = time.monotonic() + 60
        while True:
            try:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise LocalPostgresError('PostgreSQL басқа терезеде бапталып жатыр. Аяқталуын күтіңіз.') from None
                time.sleep(.2)
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def _write_json(path: Path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(path)


def _metadata(root: Path):
    path = root / 'managed.json'
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
        if (value.get('schema_version') != 1 or value.get('major') != MAJOR
                or not isinstance(value.get('port'), int) or isinstance(value['port'], bool)
                or not 1024 <= value['port'] <= 65535):
            raise ValueError()
        return value
    except (OSError, TypeError, ValueError, KeyError):
        raise LocalPostgresError('Жергілікті PostgreSQL баптауы жарамсыз. Бар деректер өзгертілген жоқ.') from None


def _secret(root: Path, name: str, *, create=False) -> str:
    # Do not use SecretStore.get(): that intentionally reads the SMTP env var.
    from inventory_app.mail_service import SecretStore
    path = root / (name + '.dpapi')
    try:
        if path.is_file():
            return SecretStore._dpapi(path.read_bytes(), decrypt=True).decode('utf-8')
        if not create:
            raise ValueError()
        value = secrets.token_urlsafe(36)
        encoded = SecretStore._dpapi(value.encode('utf-8'))
        temporary = path.with_suffix('.tmp')
        temporary.write_bytes(encoded)
        temporary.replace(path)
        return value
    except Exception:
        raise LocalPostgresError('PostgreSQL құпия қоймасын осы Windows аккаунты аша алмады.') from None


def _validate_binary(binary: Path):
    if not binary.is_file():
        raise LocalPostgresError('PostgreSQL бағдарламасы толық орнатылмаған.')
    result = _run([binary, '--version'])
    if ('PostgreSQL) ' + VERSION).encode() not in result.stdout:
        raise LocalPostgresError('PostgreSQL бағдарламасының нұсқасы күтілген нұсқаға сәйкес емес.')


def _install(root: Path) -> Path:
    destination = root / ('runtime-' + VERSION)
    binary = destination / 'pgsql' / 'bin' / 'postgres.exe'
    if destination.exists():
        _validate_binary(binary)
        return destination / 'pgsql' / 'bin'
    downloads = root / 'downloads'
    downloads.mkdir(parents=True, exist_ok=True)
    archive = downloads / ARCHIVE_NAME
    if not archive.exists():
        partial = archive.with_suffix('.zip.part')
        curl = shutil.which('curl.exe')
        if not curl:
            raise LocalPostgresError('Windows curl құралы табылмады. PostgreSQL ZIP архивін ресми EDB сайтынан жүктеңіз.')
        _run([curl, '--fail', '--silent', '--show-error', '--location',
              '--proto', '=https', '--proto-redir', '=https', '--max-time', '600',
              '--output', partial, DOWNLOAD_URL], timeout=620)
        partial.replace(archive)
    if archive.stat().st_size != ARCHIVE_BYTES:
        raise LocalPostgresError('PostgreSQL архиві толық жүктелмеген. downloads бумасындағы архивті тексеріңіз.')
    with archive.open('rb') as handle:
        digest = hashlib.file_digest(handle, 'sha256').hexdigest()
    # Only a successful new extraction is renamed to the final runtime folder.
    # Existing cluster/runtime folders are never recursively removed or replaced.
    stage = root / ('extract-' + secrets.token_hex(6))
    stage.mkdir()
    try:
        with zipfile.ZipFile(archive) as package:
            for member in package.infolist():
                parts = PurePosixPath(member.filename).parts
                if not parts or parts[0] != 'pgsql':
                    continue
                if len(parts) > 1 and parts[1] not in ('bin', 'lib', 'share', 'doc', 'include'):
                    continue
                target = (stage / member.filename).resolve()
                if not target.is_relative_to(stage.resolve()) or '..' in parts:
                    raise LocalPostgresError('PostgreSQL архивіндегі файл жолы жарамсыз.')
                if member.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with package.open(member) as source, target.open('wb') as output:
                        shutil.copyfileobj(source, output)
        _validate_binary(stage / 'pgsql' / 'bin' / 'postgres.exe')
        stage.rename(destination)
    except (OSError, zipfile.BadZipFile):
        raise LocalPostgresError('PostgreSQL архивін шығару мүмкін болмады. Диск орнын және архивті тексеріңіз.') from None
    _write_json(root / 'download-provenance.json', {
        'version': VERSION, 'source_page': DOWNLOAD_SOURCE, 'download_url': DOWNLOAD_URL,
        'archive_bytes': archive.stat().st_size, 'download_sha256': digest,
        'vendor_checksum_supplied': False,
    })
    return destination / 'pgsql' / 'bin'


def install(root=None) -> Path:
    root = installation_root(root)
    with _setup_lock(root):
        return _install(root)


def _choose_port():
    for port in range(DEFAULT_PORT, DEFAULT_PORT + 20):
        with socket.socket() as probe:
            try:
                probe.bind(('127.0.0.1', port))
                return port
            except OSError:
                pass
    raise LocalPostgresError('Жергілікті PostgreSQL үшін бос порт табылмады.')


def _init_cluster(root: Path, binaries: Path):
    data = root / 'data'
    metadata = _metadata(root)
    if (data / 'PG_VERSION').is_file():
        if (data / 'PG_VERSION').read_text(encoding='ascii').strip() != MAJOR or metadata is None:
            raise LocalPostgresError('Бар PostgreSQL деректерінің нұсқасы не баптауы сәйкес емес. Деректер өзгертілген жоқ.')
        _secret(root, 'bootstrap_secret')
        _secret(root, 'app_secret')
        return metadata
    if data.exists() and any(data.iterdir()):
        raise LocalPostgresError('PostgreSQL деректер бумасы бос емес. Оның үстіне жаңа база жасалмады.')
    metadata = metadata or {'schema_version': 1, 'major': MAJOR, 'version': VERSION,
                            'port': _choose_port(), 'cluster_id': secrets.token_hex(16)}
    _write_json(root / 'managed.json', metadata)
    password = _secret(root, 'bootstrap_secret', create=True)
    _secret(root, 'app_secret', create=True)
    descriptor, password_file = tempfile.mkstemp(prefix='.initdb-password-', dir=root)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8', newline='\n') as handle:
            handle.write(password + '\n')
        _run([binaries / 'initdb.exe', '-D', data, '--username=' + ADMIN_USER,
              '--pwfile=' + password_file, '--encoding=UTF8', '--locale=C',
              '--auth-host=scram-sha-256', '--auth-local=scram-sha-256', '--no-instructions'],
             timeout=120)
    finally:
        Path(password_file).unlink(missing_ok=True)
    with (data / 'postgresql.conf').open('a', encoding='utf-8') as config:
        config.write("\n# AIU Campus IT managed local PostgreSQL\n")
        config.write("listen_addresses = '127.0.0.1'\n")
        config.write(f"port = {metadata['port']}\n")
        config.write("password_encryption = 'scram-sha-256'\n")
        config.write("max_connections = 40\nshared_buffers = '64MB'\n")
        config.write("log_statement = 'none'\nlog_min_error_statement = 'panic'\n")
        config.write("log_parameter_max_length_on_error = 0\n")
    return metadata


def _connect(root: Path, metadata, *, application=False):
    try:
        import psycopg
        return psycopg.connect(host='127.0.0.1', port=metadata['port'],
                               dbname=APP_DATABASE if application else 'postgres',
                               user=APP_USER if application else ADMIN_USER,
                               password=_secret(root, 'app_secret' if application else 'bootstrap_secret'),
                               sslmode='disable', connect_timeout=5, autocommit=True)
    except Exception:
        raise LocalPostgresError('Жергілікті PostgreSQL-ге қосылу мүмкін болмады. Сервер мен драйверді тексеріңіз.') from None


def _start(root: Path, binaries: Path, metadata):
    data = root / 'data'
    status = _run([binaries / 'pg_ctl.exe', 'status', '-D', data], check=False)
    if status.returncode != 0:
        _run([binaries / 'pg_ctl.exe', 'start', '-D', data, '-l', root / 'server.log',
              '-w', '-t', '45'], timeout=55, capture=False)
    with _connect(root, metadata) as connection:
        actual = Path(connection.execute('SHOW data_directory').fetchone()[0]).resolve()
        if actual != data.resolve():
            raise LocalPostgresError('Портта басқа PostgreSQL базасы ашық. Ол өзгертілген жоқ.')


def _configure(root: Path, metadata):
    from psycopg import sql
    try:
        with _connect(root, metadata) as connection:
            role = connection.execute('SELECT rolname FROM pg_roles WHERE rolname=%s', (APP_USER,)).fetchone()
            if role is None:
                connection.execute(sql.SQL('CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {}').format(
                    sql.Identifier(APP_USER), sql.Literal(_secret(root, 'app_secret'))))
            database = connection.execute('SELECT datname FROM pg_database WHERE datname=%s', (APP_DATABASE,)).fetchone()
            if database is None:
                connection.execute(sql.SQL("CREATE DATABASE {} OWNER {} ENCODING 'UTF8' TEMPLATE template0").format(
                    sql.Identifier(APP_DATABASE), sql.Identifier(APP_USER)))
        with _connect(root, metadata, application=True) as connection:
            if connection.execute('SELECT current_user, current_database()').fetchone() != (APP_USER, APP_DATABASE):
                raise LocalPostgresError('Жергілікті PostgreSQL пайдаланушысы немесе базасы сәйкес емес.')
    except LocalPostgresError:
        raise
    except Exception:
        raise LocalPostgresError('PostgreSQL қолданба пайдаланушысы мен базасын баптау орындалмады.') from None


def ensure_running(root=None):
    """Install once, start the existing cluster, and return non-secret status."""
    root = installation_root(root)
    with _setup_lock(root):
        binaries = _install(root)
        metadata = _init_cluster(root, binaries)
        _start(root, binaries, metadata)
        _configure(root, metadata)
        return {'host': '127.0.0.1', 'port': metadata['port'], 'dbname': APP_DATABASE,
                'user': APP_USER, 'root': str(root), 'bin_dir': str(binaries),
                'data_dir': str(root / 'data'), 'version': VERSION}


def start(root=None):
    return ensure_running(root)


def configure(root=None):
    return ensure_running(root)


def get_db_credentials(root=None):
    """Read local application credentials. Callers must never print the result."""
    root = installation_root(root)
    metadata = _metadata(root)
    if metadata is None or not (root / 'data' / 'PG_VERSION').is_file():
        raise LocalPostgresError('Жергілікті PostgreSQL әлі орнатылмаған.')
    return {'host': '127.0.0.1', 'port': metadata['port'], 'dbname': APP_DATABASE,
            'user': APP_USER, 'password': _secret(root, 'app_secret'), 'sslmode': 'disable'}


def stop(root=None):
    """Explicitly stop only this managed cluster, without deleting any files."""
    root = installation_root(root)
    with _setup_lock(root):
        if _metadata(root) is None or not (root / 'data' / 'PG_VERSION').is_file():
            return
        binaries = root / ('runtime-' + VERSION) / 'pgsql' / 'bin'
        if _run([binaries / 'pg_ctl.exe', 'status', '-D', root / 'data'], check=False).returncode == 0:
            _run([binaries / 'pg_ctl.exe', 'stop', '-D', root / 'data', '-m', 'fast', '-w', '-t', '40'], timeout=50)


if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    try:
        info = ensure_running()
        print(f"PostgreSQL {info['version']} дайын: {info['host']}:{info['port']}/{info['dbname']}")
        print('Құпиясөз Windows DPAPI қоймасында сақталған.')
    except LocalPostgresError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
