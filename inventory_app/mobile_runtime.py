"""Run the equipment QR pages on the local network while Campus IT is open."""
from __future__ import annotations

import hashlib
import ipaddress
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import tempfile
import time

from .database_config import open_database
from .mail_service import SecretStore
from .mobile_qr import DEFAULT_PORT, MobileQRServer, asset_path, verify_instance
from .mobile_reports import MobileReportStore


LAN_RANGES = tuple(ipaddress.ip_network(cidr) for cidr in
                   ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def lan_address():
    # UDP connect selects a route without transmitting data. A disconnected
    # router can still serve a phone over Wi-Fi, so also check interface IPs.
    candidates = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
            route.connect(("192.0.2.1", 9))
            candidates.append(route.getsockname()[0])
    except OSError:
        pass
    try:
        for entry in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            candidates.append(entry[4][0])
    except OSError:
        pass
    for candidate in candidates:
        if any(ipaddress.IPv4Address(candidate) in network for network in LAN_RANGES):
            return candidate
    raise ValueError("Жергілікті желі табылмады. Компьютерді телефонмен бір Wi-Fi желісіне қосыңыз.")


def key_path_for(config):
    identity = os.path.normcase(str(config.lock_path.resolve())).encode("utf-8")
    name = hashlib.sha256(identity).hexdigest() + ".key"
    if os.name == "nt":
        state = Path(os.environ["LOCALAPPDATA"])
    else:
        state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return state / "AIU Campus IT" / "mobile-qr" / name


def _read_key(path):
    value = path.read_bytes()
    try:
        secret = SecretStore._dpapi(value, decrypt=True) if os.name == "nt" else value
    except ValueError as exc:
        raise ValueError("Осы Windows аккаунтындағы QR кілті ашылмады.") from exc
    if len(secret) != 32:
        raise ValueError("QR кілті жарамсыз.")
    return secret


def _load_or_create_key(path):
    if path.is_file():
        return _read_key(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    secret = secrets.token_bytes(32)
    value = SecretStore._dpapi(secret) if os.name == "nt" else secret
    fd, raw_path = tempfile.mkstemp(dir=path.parent)
    staged = Path(raw_path)
    try:
        with os.fdopen(fd, "wb") as temp:
            temp.write(value)
            temp.flush()
            os.fsync(temp.fileno())
        # Publish the complete key once, even if two project windows start.
        try:
            os.link(staged, path)
        except FileExistsError:
            return _read_key(path)
        return secret
    finally:
        staged.unlink(missing_ok=True)


class MobileQrRuntime:
    def __init__(self, config, project_dir, *, key_path=None, address=lan_address, port=DEFAULT_PORT, language=None):
        self.config = config
        self.project_dir = Path(project_dir)
        self.key_path = Path(key_path) if key_path is not None else key_path_for(config)
        self.address = address
        self.language = language
        self.port = port
        self.host = ""
        self._secret = None
        self._server = None
        self._db = None
        self._next_check = 0.0

    def stop(self):
        if self._server is not None:
            self._server.stop()
            self._server = None
        if self._db is not None:
            self._db.close()
            self._db = None
        self.host = ""

    def _ensure_available(self):
        host = self.address()
        if self.host == host and self._server is not None:
            return
        if self.host and self.host != host:
            self.stop()
        if self._secret is None:
            self._secret = _load_or_create_key(self.key_path)
        if self.port and verify_instance(host, self.port, self._secret):
            self.host = host
            return
        self.host = ""
        database = open_database(self.config)
        try:
            store = MobileReportStore(database, self.project_dir)
            store.prepare()
            server = MobileQRServer(store, self._secret, host, self.port, language=self.language)
            server.start()
        except OSError as exc:
            database.close()
            if verify_instance(host, self.port, self._secret):
                self.host = host
                return
            raise ValueError(f"QR қызметін {host}:{self.port} мекенжайында ашу мүмкін болмады. "
                             "Wi-Fi байланысын және порттың бос екенін тексеріңіз.") from exc
        except Exception:
            database.close()
            raise
        self._server, self._db, self.host = server, database, host
        self.port = server.port

    def resume_if_enabled(self):
        """Keep issued labels usable on restart or a change of Wi-Fi address."""
        if time.monotonic() >= self._next_check:
            self._next_check = time.monotonic() + 10
            if self.key_path.is_file():
                try:
                    self._ensure_available()
                except (OSError, ValueError, RuntimeError, sqlite3.Error):
                    self.stop()
        return bool(self.host)

    def link_for(self, asset_id):
        if type(asset_id) is not int or asset_id <= 0:
            raise ValueError("Алдымен жабдықты таңдаңыз.")
        self._ensure_available()
        return f"http://{self.host}:{self.port}{asset_path(asset_id, self._secret)}"
