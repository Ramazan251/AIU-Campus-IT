"""Loopback-only inventory REST adapter for lab 8; the desktop app stays unchanged.

The fixture supplies an isolated Database and sessions from the real AccountService.
The adapter deliberately offers no network login or public deployment mode.
"""
import json
import sqlite3
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from inventory_app.accounts import AccountError, AuthenticatedDatabase, SessionError
from inventory_app.db import validate_asset


class RequestError(Exception):
    def __init__(self, status, code):
        self.status = status
        self.code = code


def asset_view(row):
    return {key: row[key] for key in ("id", "inventory_no", "name", "location")}


class InventoryHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Write a fixed-format access record below, never a raw URL, token or body.
        return

    def read_object(self):
        length = self.headers.get("Content-Length", "")
        if not length.isascii() or not length.isdecimal() or len(length) > 6:
            raise RequestError(400, "invalid_length")
        if int(length) > 65536:
            raise RequestError(413, "payload_too_large")
        if int(length) == 0:
            raise RequestError(400, "empty_body")
        if self.headers.get_content_type() != "application/json":
            raise RequestError(400, "expected_json")
        try:
            data = json.loads(self.rfile.read(int(length)).decode("utf-8"))
        except (UnicodeError, ValueError, RecursionError):
            raise RequestError(400, "invalid_json") from None
        if not isinstance(data, dict) or not data:
            raise RequestError(400, "expected_object")
        return data

    def authorize(self):
        token = self.headers.get("Authorization", "").removeprefix("Bearer ")
        if self.headers.get("Authorization") != "Bearer " + token:
            raise RequestError(401, "login_required")
        self.server.accounts.require(token)
        return token

    def route(self, token, data):
        method = self.command
        accounts = self.server.accounts
        parts = self.path[1:].split("/")
        if len(parts) not in (1, 2) or parts[0] not in ("assets", "users"):
            raise RequestError(404, "not_found")
        item_id = None
        if len(parts) == 2:
            value = parts[1]
            if not value.isascii() or not value.isdecimal() or len(value) > 19:
                raise RequestError(404, "not_found")
            item_id = int(value)
            if not 1 <= item_id < 2**63:
                raise RequestError(404, "not_found")
        if parts[0] == "users":
            if method != "GET" or item_id is None:
                raise RequestError(405, "unsupported_method")
            user = next((u for u in accounts.users(token) if u["id"] == item_id), None)
            if not user:
                raise RequestError(404, "user_not_found")
            return 200, {"id": user["id"], "is_admin": bool(user["is_admin"])}
        if method == "GET":
            # Signed-in clients can read the limited catalog projection.
            accounts.require(token)
            if item_id is None:
                return 200, {"items": [asset_view(row) for row in self.server.store.list_assets()]}
            row = self.server.store.get_asset(item_id)
            if row is None:
                raise RequestError(404, "asset_not_found")
            return 200, asset_view(row)
        store = AuthenticatedDatabase(self.server.store, accounts, token)
        if item_id is None:
            if method == "POST":
                item_id = store.add_asset(data)
                return 201, asset_view(store.get_asset(item_id))
        else:
            if store.get_asset(item_id) is None:
                raise RequestError(404, "asset_not_found")
            if method == "PUT":
                replacement = validate_asset(data)
                store.update_asset(item_id, replacement)
                return 200, asset_view(store.get_asset(item_id))
            if method == "DELETE":
                store.delete_asset(item_id)
                return 204, None
        raise RequestError(405, "unsupported_method")

    def dispatch(self):
        try:
            token = self.authorize()
            data = self.read_object() if self.command in {"POST", "PUT"} else None
            with self.server.store._lock:
                status, payload = self.route(token, data)
        except RequestError as error:
            status, payload = error.status, {"error": error.code}
        except SessionError:
            status, payload = 401, {"error": "login_required"}
        except AccountError:
            status, payload = 403, {"error": "admin_required"}
        except ValueError as error:
            cause = error.__cause__
            if isinstance(cause, sqlite3.IntegrityError) and cause.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_UNIQUE:
                status, payload = 409, {"error": "duplicate_asset"}
            else:
                status, payload = 400, {"error": "invalid_asset"}
        body = b"" if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        if payload is not None:
            self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.server.audit.info("method=%s status=%d", self.command, status)
        if body:
            self.wfile.write(body)

    do_GET = do_POST = do_PUT = do_DELETE = dispatch


@contextmanager
def running_api(store, accounts, logger):
    with ThreadingHTTPServer(("127.0.0.1", 0), InventoryHandler) as server:
        server.store, server.accounts, server.audit = store, accounts, logger
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()
