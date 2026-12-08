"""Equipment catalog and personal IT requests for an authenticated campus client."""
import json

from .accounts import AccountError
from .campus_service import CampusService, append_ticket_message, repair_act_record
from .ticket_history import read_ticket_history
from .themes import PRESETS, default_theme, saved_theme


class ClientPortal:
    def __init__(self, db, project_dir, accounts, token):
        self._db = db
        self._accounts = accounts
        self._token = token
        self.current_user()
        self._campus = CampusService(db, project_dir)
        self._campus.initialize_schema()

    def current_user(self):
        user = self._accounts.require(self._token)
        if user["is_admin"]:
            raise AccountError("Бұл кабинет клиенттерге арналған.")
        return user

    def appearance_settings(self):
        """Return this account's preset name and the shared fallback theme."""
        with self._db._lock:
            user = self.current_user()
            preset = self._db.get_setting(f"client_theme:{user['id']}")
            if not isinstance(preset, str) or preset not in PRESETS:
                preset = None
            return preset, saved_theme(self._db)

    def appearance_theme(self):
        preset, fallback = self.appearance_settings()
        return default_theme(preset) if preset is not None else fallback

    def set_appearance(self, preset):
        """Save only the signed-in client's preset. None follows the shared theme."""
        with self._db._transaction() as conn:
            user = self.current_user()
            key = f"client_theme:{user['id']}"
            if preset is None:
                conn.execute("DELETE FROM settings WHERE key=?", (key,))
                return saved_theme(self._db)
            if not isinstance(preset, str) or preset not in PRESETS:
                raise ValueError("Тақырыпты тізімнен таңдаңыз.")
            conn.execute(
                """INSERT INTO settings(key,value) VALUES (?,?)
                   ON CONFLICT(key) DO UPDATE SET value=excluded.value""",
                (key, json.dumps(preset, ensure_ascii=False)),
            )
            return default_theme(preset)

    def catalog_rooms(self):
        with self._db._lock:
            self.current_user()
            rows = self._db._conn.execute(
                """SELECT location, COUNT(*) AS equipment_count FROM assets
                   GROUP BY location ORDER BY location"""
            )
            return [dict(row) for row in rows]

    def catalog(self, search="", category="", status="", location=""):
        with self._db._lock:
            self.current_user()
            rows = self._db._conn.execute(
                """SELECT id, inventory_no, name, category, location, status FROM assets
                   WHERE (?='' OR category=?) AND (?='' OR status=?) AND (?='' OR location=?)
                   ORDER BY inventory_no, id""",
                (category, category, status, status, location, location),
            )
            # SQLite's default case-insensitive search only folds ASCII.
            query = search.strip().casefold()
            return [
                dict(row) for row in rows
                if not query or any(query in row[field].casefold()
                                    for field in ("inventory_no", "name", "category", "location", "status"))
            ]

    def my_tickets(self):
        with self._db._lock:
            user = self.current_user()
            rows = self._db._conn.execute(
                """SELECT id, title, location, status, description, resolution, updated_at,
                          created_at, asset_id, asset_label, priority, assignee
                   FROM service_tickets WHERE reporter_user_id=? ORDER BY id DESC""",
                (user["id"],),
            )
            return [dict(row) for row in rows]

    def submit_ticket(self, *, title, location, description, asset_id=None, priority="Орташа"):
        with self._db._transaction() as conn:
            user = self.current_user()
            if asset_id is not None and (type(asset_id) is not int or not 0 < asset_id < 2**63):
                raise ValueError("Жабдық табылмады.")
            return self._campus._insert_ticket(
                conn,
                {"title": title, "location": location, "description": description,
                 "asset_id": asset_id, "priority": priority,
                 "reporter": user["full_name"], "blocks_use": False},
                reporter_user_id=user["id"],
            )

    def _owned_ticket(self, conn, ticket_id, user_id):
        if type(ticket_id) is not int or not 0 < ticket_id < 2**63:
            raise AccountError("Өтінім табылмады.")
        row = conn.execute(
            "SELECT * FROM service_tickets WHERE id=? AND reporter_user_id=?",
            (ticket_id, user_id),
        ).fetchone()
        if row is None:
            raise AccountError("Өтінім табылмады.")
        return row

    def repair_act(self, ticket_id):
        with self._db._lock:
            user = self.current_user()
            conn = self._db._conn
            ticket = self._owned_ticket(conn, ticket_id, user["id"])
            return repair_act_record(conn, ticket)

    def ticket_events(self, ticket_id):
        with self._db._lock:
            user = self.current_user()
            conn = self._db._conn
            ticket = self._owned_ticket(conn, ticket_id, user["id"])
            return read_ticket_history(conn, ticket_id, ticket)

    def add_comment(self, ticket_id, message):
        with self._db._transaction() as conn:
            user = self.current_user()
            ticket = self._owned_ticket(conn, ticket_id, user["id"])
            if ticket["status"] == "Аяқталды":
                raise AccountError("Аяқталған өтінімге хабарлама қосу мүмкін емес.")
            return append_ticket_message(conn, ticket_id, user["full_name"], message)
