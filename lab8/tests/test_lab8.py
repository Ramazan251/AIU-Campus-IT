"""Run from the repository root with python -m pytest -v lab8/tests."""
from contextlib import closing
import json
import logging
import os
from pathlib import Path
import secrets
import sqlite3
from types import SimpleNamespace

import pytest
import requests

from inventory_app.accounts import AccountError, AccountService, password_policy
from inventory_app.db import Database, validate_asset
from lab8.server import running_api


def equipment(number="L8-001"):
    return dict(inventory_no=number, name="Lab monitor", category="Монитор",
                serial_no=f"SN-{number}", department="IT", owner="Lab",
                location="A-101", status="Қоймада")


@pytest.fixture(scope="module")
def evidence():
    results = {"http": [], "security": [], "database": []}
    yield results
    output = os.environ.get("LAB8_EVIDENCE_DIR")
    if output:
        dest = Path(output)
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "integration.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


@pytest.fixture(scope="module")
def api(tmp_path_factory, evidence):
    root = tmp_path_factory.mktemp("lab8")
    with closing(Database(root / "test.db")) as db:
        db.initialize(seed=False)
        accounts = AccountService(db)
        first, second = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        admin = accounts.register("Lab Admin", "admin@example.test", first, first)
        admin_key = accounts.login(admin["email"], first)
        user = accounts.register("Lab Member", "member@example.test", second, second)
        accounts.activate(admin_key, user["id"], True)
        user_key = accounts.login(user["email"], second)
        logger = logging.Logger("lab8.access", level=logging.INFO)
        logfile = root / "access.log"
        with closing(logging.FileHandler(logfile, encoding="utf-8")) as sink:
            logger.addHandler(sink)
            with running_api(db, accounts, logger) as url, requests.Session() as http:
                http.trust_env = False
                def call(method, route, *, role="admin", expected, **kwargs):
                    headers = dict(kwargs.pop("headers", {}))
                    if role:
                        headers["Authorization"] = "Bearer " + {"admin": admin_key, "member": user_key}[role]
                    response = http.request(method, url + route, headers=headers, timeout=5, **kwargs)
                    body = response.json() if response.content else None
                    evidence["http"].append(dict(method=method, path=route, role=role or "anonymous",
                                                  expected=expected, actual=response.status_code, body=body))
                    assert response.status_code == expected, response.text
                    return body
                yield SimpleNamespace(call=call, db=db, accounts=accounts, logfile=logfile)


def test_http_crud_commits_to_project_database(api, evidence):
    call = api.call
    empty = call("GET", "/assets", expected=200)
    assert empty == {"items": []}
    data = equipment()
    added = call("POST", "/assets", json=data, expected=201)
    route = f"/assets/{added['id']}"
    assert api.db.get_asset(added['id'])['inventory_no'] == data['inventory_no']
    assert call("GET", route, expected=200) == added
    changed = call("PUT", route, json=dict(data, location="B-203"), expected=200)
    assert changed['location'] == api.db.get_asset(added['id'])['location'] == "B-203"
    assert call("DELETE", route, expected=204) is None
    assert api.db.get_asset(added['id']) is None
    assert call("GET", route, expected=404) == {"error": "asset_not_found"}
    evidence["database"].append({"test": "CRUD", "number": data["inventory_no"],
                                 "before": added["location"], "after": changed["location"],
                                 "after_delete": None, "remaining": len(api.db.list_assets())})


@pytest.mark.parametrize(("data", "error"), [
    ({}, "expected_object"), ([], "expected_object"), ({"name": "Only a name"}, "invalid_asset"),
], ids=["empty_object", "array_body", "missing_required"])
def test_api_invalid_body(api, data, error):
    assert api.call("POST", "/assets", expected=400, json=data) == {"error": error}


def test_api_malformed_json(api, evidence):
    body = api.call("POST", "/assets", expected=400, data=b"{", headers={"Content-Type": "application/json"})
    assert body == {"error": "invalid_json"}
    evidence["security"].append({"test": "malformed_json", "actual": body, "http": 400})


def test_api_zero_byte_body(api):
    assert api.call("POST", "/assets", data=b"", headers={"Content-Type": "application/json"},
                    expected=400) == {"error": "empty_body"}


def test_admin_cannot_duplicate_inventory_number(api):
    data = equipment("L8-COPY")
    first = api.call("POST", "/assets", json=data, expected=201)
    other = dict(data, serial_no="SN-SECOND")
    try:
        conflict = api.call("POST", "/assets", role="admin", json=other, expected=409)
        assert conflict == {"error": "duplicate_asset"}
        assert [row["id"] for row in api.db.list_assets(search="L8-COPY")] == [first["id"]]
    finally:
        api.call("DELETE", f"/assets/{first['id']}", expected=204)


def test_client_can_read_catalog_but_cannot_change_assets(api):
    data = equipment("L8-ROLES")
    asset = api.call("POST", "/assets", json=data, expected=201)
    item = f"/assets/{asset['id']}"
    assert set(asset) == {"id", "inventory_no", "name", "location"}
    assert api.call("GET", item, role="member", expected=200) == asset
    for method, path, options in [
        ("POST", "/assets", {"json": equipment("L8-OTHER")}),
        ("PUT", item, {"json": dict(data, location="B-203")}),
        ("DELETE", item, {}),
    ]:
        assert api.call(method, path, role="member", expected=403, **options) == {"error": "admin_required"}
    assert asset in api.call("GET", "/assets", role="member", expected=200)["items"]
    assert api.db.list_assets(search="L8-OTHER") == []
    api.call("DELETE", item, expected=204)


def test_api_unknown_user_id(api):
    assert api.call("GET", "/users/999999", expected=404) == {"error": "user_not_found"}


def test_api_login_required(api, evidence):
    assert api.call("GET", "/assets", role=None, expected=401) == {"error": "login_required"}
    evidence["security"].append({"test": "no_session", "http": 401})


def test_api_admin_action_is_role_scoped(api, evidence):
    assert api.call("GET", "/users/1", role="admin", expected=200) == {"id": 1, "is_admin": True}
    body = api.call("GET", "/users/1", role="member", expected=403)
    assert body == {"error": "admin_required"}
    evidence["security"].append({"test": "admin_only_users", "admin": 200, "member": 403})


@pytest.mark.parametrize(("test_name", "password"), [
    ("empty_password", ""), ("common_password", "123456789012"),
], ids=["empty", "common"])
def test_registration_rejects_weak_password(api, evidence, test_name, password):
    with pytest.raises(AccountError) as exc:
        api.accounts.register("Lab User", "new@example.test", password, password)
    evidence["security"].append({"test": test_name, "actual": str(exc.value)})


def test_unknown_login_does_not_create_session(api, evidence):
    before = len(api.accounts.sessions)
    with pytest.raises(AccountError) as exc:
        api.accounts.login("absent@example.test", secrets.token_urlsafe(18))
    assert len(api.accounts.sessions) == before
    evidence["security"].append({"test": "unknown_login", "actual": str(exc.value), "new_sessions": 0})


def test_error_and_log_omit_synthetic_marker(api, evidence):
    marker = "lab8-marker-" + secrets.token_hex(12)
    body = api.call("POST", "/assets", expected=400, json={"name": marker})
    assert body == {"error": "invalid_asset"}
    lines = api.logfile.read_text(encoding="utf-8")
    assert "method=POST status=400" in lines
    assert marker not in lines and marker not in json.dumps(body)
    marker_password = secrets.token_urlsafe(20)
    with pytest.raises(AccountError):
        api.accounts.login("absent@example.test", marker_password)
    with api.db._lock:
        account_events = list(api.db._conn.execute("SELECT action,details FROM account_events"))
    assert account_events and all(marker_password not in str(tuple(row)) for row in account_events)
    evidence["security"].append({"test": "log_and_error_redaction", "actual": body,
                                 "access_sample": "method=POST status=400", "account_event_count": len(account_events)})


def test_sqlite_rollback_is_durable(tmp_path, evidence):
    path = tmp_path / "rollback.db"
    with closing(Database(path)) as db:
        db.initialize(seed=False)
        aid = db.add_asset(equipment("TX-1"))
        before = db.get_asset(aid)
        audit_before = db.audit_log()
        with pytest.raises(sqlite3.IntegrityError) as error, db._transaction() as conn:
            conn.execute("UPDATE assets SET location=? WHERE id=?", ("B-203", aid))
            assert conn.execute("SELECT location FROM assets WHERE id=?", (aid,)).fetchone()[0] == "B-203"
            conn.execute("UPDATE assets SET name=NULL WHERE id=?", (aid,))
        assert db.get_asset(aid) == before
        assert db.audit_log() == audit_before
    with closing(Database(path)) as db:
        assert db.get_asset(aid) == before
        with db._lock:
            integrity = db._conn.execute("PRAGMA integrity_check").fetchone()[0]
            foreign = list(db._conn.execute("PRAGMA foreign_key_check"))
        assert integrity == "ok" and not foreign
    evidence["database"].append(dict(test="rollback", original="A-101", provisional="B-203",
                                     reopened=before["location"], message=str(error.value),
                                     audit_entries=len(audit_before), integrity=integrity, fk_errors=len(foreign)))


@pytest.mark.parametrize("score", [0, 100], ids=["min", "max"])
def test_condition_boundaries(score):
    assert validate_asset(dict(equipment(), condition_score=score))["condition_score"] == score


@pytest.mark.parametrize("score", [-1, 101], ids=["below_min", "above_max"])
def test_condition_outside_range(score):
    with pytest.raises(ValueError):
        validate_asset(dict(equipment(), condition_score=score))


def test_minimum_password_length_is_accepted():
    value = secrets.token_hex(6)
    assert password_policy(value) == value


@pytest.mark.parametrize("value", [["Lab monitor"], {"text": "Lab monitor"}], ids=["list", "object"])
def test_structured_asset_name_is_rejected(api, value):
    size = len(api.db.list_assets())
    assert api.call("POST", "/assets", json=dict(equipment(), name=value), expected=400) == {"error": "invalid_asset"}
    assert len(api.db.list_assets()) == size
