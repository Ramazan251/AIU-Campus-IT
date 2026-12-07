"""Campus v3 domain layer. No Qt dependency; all writes are transactional.

The room layout is a schematic, not an official campus plan. Readiness is based
on recorded inventory and explicitly blocking open tickets, not network pings.
Historical measurements are never invented. Forecasts are labelled extrapolation.
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
import json
import math
import re
import shutil
import uuid

TICKET_STATUSES = ("Жаңа", "Қаралуда", "Орындалуда", "Аяқталды")
PRIORITIES = ("Төмен", "Орташа", "Жоғары", "Шұғыл")
COMPUTER_CATEGORIES = {"ДК", "Ноутбук"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ensure_mobile_ticket_schema(conn, backend):
    """Upgrade only the ticket columns, under the caller's write transaction."""
    if backend == "postgresql":
        columns = {r[0] for r in conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema=current_schema() AND table_name='service_tickets'"
        )}
    else:
        columns = {r["name"] for r in conn.execute("PRAGMA table_info(service_tickets)")}
    if not columns:
        raise ValueError("Алдымен негізгі бағдарламаны ашып, кампус базасын дайындаңыз.")
    if "mobile_request_id" not in columns:
        conn.execute("ALTER TABLE service_tickets ADD COLUMN mobile_request_id TEXT")
    if "mobile_photo_path" not in columns:
        conn.execute("ALTER TABLE service_tickets ADD COLUMN mobile_photo_path TEXT NOT NULL DEFAULT ''")
    conn.execute("""CREATE UNIQUE INDEX IF NOT EXISTS idx_tickets_mobile_request
        ON service_tickets(asset_id, mobile_request_id) WHERE mobile_request_id IS NOT NULL""")


def clean(value: Any, field: str, limit: int = 200, required: bool = True) -> str:
    value = str(value or "").strip()
    if required and not value:
        raise ValueError(f"{field}: бос қалдырмаңыз.")
    if len(value) > limit:
        raise ValueError(f"{field}: ең көбі {limit} таңба.")
    return value


def integer(value: Any, field: str, low: int, high: int) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{field}: бүтін сан қажет.")
    try:
        f = float(value)
        if not math.isfinite(f) or not f.is_integer() or not low <= f <= high:
            raise ValueError()
    except (ValueError, TypeError, OverflowError):
        raise ValueError(f"{field}: {low}–{high} аралығындағы бүтін сан қажет.") from None
    return int(f)


def trend_analysis(rows: list[dict], horizon_days: int = 30) -> dict:
    """Daily least-squares condition trend. Not an ML failure probability."""
    grouped = {str(r["recorded_on"]): r for r in rows}
    points = sorted(grouped.values(), key=lambda r: r["recorded_on"])[-12:]
    result = {"available": False, "points": points, "message": "Кемінде 3 күнгі өлшем және 7 күндік аралық қажет."}
    if len(points) < 3:
        return result
    first = date.fromisoformat(points[0]["recorded_on"])
    xs = [(date.fromisoformat(p["recorded_on"]) - first).days for p in points]
    if max(xs) - min(xs) < 7:
        return result
    ys = [float(p["condition_score"]) for p in points]
    xm, ym = sum(xs) / len(xs), sum(ys) / len(ys)
    denominator = sum((x - xm) ** 2 for x in xs)
    slope = sum((x - xm) * (y - ym) for x, y in zip(xs, ys)) / denominator
    raw = ys[-1] + slope * horizon_days
    projected = max(0.0, min(100.0, raw))
    residual = math.sqrt(sum((y - (ym + slope * (x - xm))) ** 2 for x, y in zip(xs, ys)) / len(xs))
    return {"available": True, "points": points, "slope_per_day": slope,
            "projected_condition": round(projected, 1), "horizon_days": horizon_days,
            "residual_rmse": round(residual, 2), "span_days": max(xs),
            "message": "Сызықтық экстраполяция: соңғы өлшемнен кейінгі шартты бағыт. Ақау ықтималдығы емес; күрт өзгеріс пен жөндеуді болжай алмайды."}


class CampusService:
    def __init__(self, db, project_dir):
        self.db = db
        self.root = Path(project_dir).resolve()
        self.media_dir = self.root / "data" / "media"
        self.migration_backup = None

    def initialize(self):
        version = self.db.get_setting("campus_schema_version", 0)
        if int(version) > 1:
            raise ValueError("Кампус базасы жаңарақ нұсқаға тиесілі.")
        if getattr(self.db, 'backend', 'sqlite') == 'postgresql':
            if int(version) != 1:
                raise ValueError('PostgreSQL кампус кестелері дайын емес. Базаны баптаңыз.')
            self.sync_rooms()
            self.capture_today()
            return
        if not version and self.db.path != ":memory:":
            original = Path(self.db.path)
            dest = original.parent / "backups" / ("before_campus_v3_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f") + ".db")
            self.migration_backup = self.db.backup(dest)
        statements = [
            """CREATE TABLE IF NOT EXISTS campus_rooms (
                id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE,
                building TEXT NOT NULL DEFAULT 'Оқу корпусы', floor INTEGER NOT NULL DEFAULT 1,
                kind TEXT NOT NULL DEFAULT 'Кабинет', required_seats INTEGER NOT NULL DEFAULT 0,
                contact TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
                CHECK(required_seats BETWEEN 0 AND 1000), CHECK(floor BETWEEN -3 AND 100))""",
            """CREATE TABLE IF NOT EXISTS service_tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                asset_id INTEGER REFERENCES assets(id) ON DELETE SET NULL,
                asset_label TEXT NOT NULL DEFAULT '', location TEXT NOT NULL,
                title TEXT NOT NULL, description TEXT NOT NULL,
                reporter TEXT NOT NULL, assignee TEXT NOT NULL DEFAULT '',
                priority TEXT NOT NULL, status TEXT NOT NULL,
                blocks_use INTEGER NOT NULL DEFAULT 1 CHECK(blocks_use IN (0,1)),
                resolution TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                mobile_request_id TEXT, mobile_photo_path TEXT NOT NULL DEFAULT '')""",
            """CREATE TABLE IF NOT EXISTS ticket_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id INTEGER NOT NULL
                REFERENCES service_tickets(id) ON DELETE CASCADE,
                happened_at TEXT NOT NULL, actor TEXT NOT NULL, message TEXT NOT NULL)""",
            """CREATE TABLE IF NOT EXISTS asset_profiles (
                asset_id INTEGER PRIMARY KEY REFERENCES assets(id) ON DELETE CASCADE,
                photo_path TEXT NOT NULL DEFAULT '', warranty_until TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '')""",
            """CREATE TABLE IF NOT EXISTS asset_documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                asset_id INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
                title TEXT NOT NULL, relative_path TEXT NOT NULL, added_at TEXT NOT NULL)""",
            """CREATE TABLE IF NOT EXISTS health_observations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                asset_id INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
                recorded_on TEXT NOT NULL, condition_score REAL NOT NULL,
                repairs_12m INTEGER NOT NULL, downtime_hours REAL NOT NULL,
                note TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT 'manual',
                CHECK(condition_score BETWEEN 0 AND 100), UNIQUE(asset_id, recorded_on))""",
            "CREATE INDEX IF NOT EXISTS idx_tickets_asset_status ON service_tickets(asset_id,status)",
            "CREATE INDEX IF NOT EXISTS idx_observations_asset_date ON health_observations(asset_id,recorded_on)",
        ]
        with self.db._transaction() as conn:
            for sql in statements:
                conn.execute(sql)
            ensure_mobile_ticket_schema(conn, "sqlite")
            conn.execute("INSERT OR REPLACE INTO settings(key,value) VALUES ('campus_schema_version','1')")
        self.sync_rooms()
        self.capture_today()

    def sync_rooms(self):
        """Add only previously unseen inventory locations. User settings stay intact."""
        assets = self.db.list_assets()
        names = sorted({a["location"].strip() for a in assets if a["location"].strip()})
        with self.db._transaction() as conn:
            for name in names:
                m = re.search(r"(?<!\d)([1-9])\d{2}(?!\d)", name)
                conn.execute("INSERT OR IGNORE INTO campus_rooms(name,floor) VALUES (?,?)",
                             (name, int(m.group(1)) if m else 1))

    def rooms(self):
        with self.db._lock:
            return [dict(r) for r in self.db._conn.execute("SELECT * FROM campus_rooms ORDER BY building,floor,name")]

    def save_room(self, data, room_id=None):
        name = clean(data.get("name"), "Орналасу атауы", 160)
        building = clean(data.get("building"), "Ғимарат", 160)
        floor = integer(data.get("floor", 1), "Қабат", -3, 100)
        seats = integer(data.get("required_seats", 0), "Қажетті орын", 0, 1000)
        kind = clean(data.get("kind", "Кабинет"), "Бөлме түрі", 80)
        contact = clean(data.get("contact"), "Жауапты тұлға", 160, False)
        notes = clean(data.get("notes"), "Ескертпе", 2000, False)
        with self.db._transaction() as conn:
            duplicate = conn.execute("SELECT id FROM campus_rooms WHERE name=?", (name,)).fetchone()
            if duplicate and duplicate["id"] != room_id:
                raise ValueError("Бұл орналасу атауы бұрын тіркелген.")
            if room_id:
                old = conn.execute("SELECT * FROM campus_rooms WHERE id=?", (room_id,)).fetchone()
                if not old:
                    raise ValueError("Бөлме табылмады.")
                # Location acts as an exact link; rename only through asset transfer.
                if old["name"] != name:
                    raise ValueError("Бөлме байланысын сақтау үшін атауын өзгертпеңіз. Жабдықты өткізу арқылы жаңа бөлмеге көшіріңіз.")
                conn.execute("UPDATE campus_rooms SET building=?,floor=?,kind=?,required_seats=?,contact=?,notes=? WHERE id=?",
                             (building, floor, kind, seats, contact, notes, room_id))
            else:
                room_id = conn.execute("INSERT INTO campus_rooms(name,building,floor,kind,required_seats,contact,notes) VALUES (?,?,?,?,?,?,?)",
                                       (name, building, floor, kind, seats, contact, notes)).lastrowid
        return room_id

    def create_ticket(self, data):
        with self.db._transaction() as conn:
            return self._insert_ticket(conn, data)

    def _insert_ticket(self, conn, data, *, mobile_request_id=None, mobile_photo_path=""):
        aid = data.get("asset_id") or None
        asset = conn.execute("SELECT inventory_no, name, location FROM assets WHERE id=?", (aid,)).fetchone() if aid else None
        if aid and not asset:
            raise ValueError("Жабдық табылмады.")
        title = clean(data.get("title"), "Тақырып", 160)
        description = clean(data.get("description"), "Сипаттама", 4000)
        reporter = clean(data.get("reporter"), "Өтінім беруші", 160)
        assignee = clean(data.get("assignee"), "Орындаушы", 160, False)
        location = clean(asset["location"] if asset else data.get("location"), "Бөлме", 160)
        priority = data.get("priority", "Орташа")
        if priority not in PRIORITIES:
            raise ValueError("Маңыздылықты тізімнен таңдаңыз.")
        if data.get("blocks_use", True) not in (True, False, 0, 1):
            raise ValueError("Бұғаттау белгісі дұрыс емес.")
        stamp = now()
        tid = conn.execute("""INSERT INTO service_tickets
            (asset_id,asset_label,location,title,description,reporter,assignee,priority,status,
             blocks_use,created_at,updated_at,mobile_request_id,mobile_photo_path)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (aid, f"{asset['inventory_no']} · {asset['name']}" if asset else "Бөлме бойынша", location,
             title, description, reporter, assignee, priority, TICKET_STATUSES[0], int(bool(data.get("blocks_use", True))),
             stamp, stamp, mobile_request_id, mobile_photo_path)).lastrowid
        conn.execute("INSERT INTO ticket_events(ticket_id,happened_at,actor,message) VALUES (?,?,?,?)",
                     (tid, stamp, reporter, "Өтінім ашылды. " + title))
        return tid

    def ticket_photo(self, ticket_id):
        with self.db._lock:
            row = self.db._conn.execute(
                "SELECT mobile_photo_path FROM service_tickets WHERE id=?", (ticket_id,)
            ).fetchone()
        if row and row[0]:
            path = self.resolve_media(row[0])
            if path.is_file():
                return path
        return None

    def tickets(self, search="", status="", asset_id=None):
        with self.db._lock:
            rows = [dict(r) for r in self.db._conn.execute("SELECT * FROM service_tickets ORDER BY id DESC")]
        q = search.strip().casefold()
        return [r for r in rows if (not status or r["status"] == status)
                and (asset_id is None or r["asset_id"] == asset_id)
                and (not q or q in " ".join(str(v) for v in r.values()).casefold())]

    def ticket(self, ticket_id):
        with self.db._lock:
            row = self.db._conn.execute("SELECT * FROM service_tickets WHERE id=?", (ticket_id,)).fetchone()
            return dict(row) if row else None

    def update_ticket(self, ticket_id, *, status, assignee="", priority="Орташа", resolution="", actor="IT маманы", blocks_use=True):
        if status not in TICKET_STATUSES or priority not in PRIORITIES:
            raise ValueError("Күй мен маңыздылықты тізімнен таңдаңыз.")
        assignee = clean(assignee, "Орындаушы", 160, False)
        resolution = clean(resolution, "Шешімі / түсіндірме", 4000, False)
        actor = clean(actor, "Өзгертуші", 160)
        if status == "Аяқталды" and not resolution:
            raise ValueError("Аяқтау үшін мәселенің шешімін жазыңыз.")
        if status == "Орындалуда" and not assignee:
            raise ValueError("Орындаушыны көрсетіңіз.")
        with self.db._transaction() as conn:
            old = conn.execute("SELECT * FROM service_tickets WHERE id=?", (ticket_id,)).fetchone()
            if not old:
                raise ValueError("Өтінім табылмады.")
            if old["status"] == "Аяқталды" and status != "Аяқталды" and not resolution:
                raise ValueError("Қайта ашу себебін жазыңыз.")
            stamp = now()
            conn.execute("UPDATE service_tickets SET status=?,assignee=?,priority=?,resolution=?,blocks_use=?,updated_at=? WHERE id=?",
                         (status, assignee, priority, resolution, int(bool(blocks_use)), stamp, ticket_id))
            message = f"{old['status']} → {status}; орындаушы: {assignee or 'тағайындалмаған'}; маңыздылық: {priority}; пайдалануды бұғаттайды: {'иә' if blocks_use else 'жоқ'}. {resolution}"
            conn.execute("INSERT INTO ticket_events(ticket_id,happened_at,actor,message) VALUES (?,?,?,?)", (ticket_id, stamp, actor, message))

    def ticket_events(self, ticket_id):
        with self.db._lock:
            return [dict(r) for r in self.db._conn.execute("SELECT * FROM ticket_events WHERE ticket_id=? ORDER BY id DESC", (ticket_id,))]

    def readiness(self):
        assets = self.db.list_assets()
        open_tickets = [t for t in self.tickets() if t["status"] != "Аяқталды"]
        blocking = {t["asset_id"] for t in open_tickets if t["asset_id"] is not None and t["blocks_use"]}
        room_blocking = {t["location"] for t in open_tickets if t["asset_id"] is None and t["asset_label"] == "Бөлме бойынша" and t["blocks_use"]}
        result = []
        for room in self.rooms():
            items = [a for a in assets if a["location"] == room["name"] and a["status"] != "Есептен шығарылған"]
            computers = [a for a in items if a["category"] in COMPUTER_CATEGORIES]
            good = [a for a in computers if a["status"] == "Қолданыста" and a["condition_score"] >= 60
                    and a["id"] not in blocking and room["name"] not in room_blocking]
            required = room["required_seats"]
            # An explicit target is essential. No misleading 100% for empty rooms.
            percent = min(100.0, 100 * len(good) / required) if required > 0 else None
            issue_count = sum(t["asset_id"] in {a["id"] for a in items}
                              or (t["asset_id"] is None and t["asset_label"] == "Бөлме бойынша" and t["location"] == room["name"]) for t in open_tickets)
            result.append({**room, "total_assets": len(items), "computers": len(computers),
                           "ready": len(good), "not_ready": len(computers) - len(good),
                           "shortage": max(0, required - len(good)), "percent": percent,
                           "tickets": issue_count, "room_blocked": room["name"] in room_blocking,
                           "assets": items, "ready_ids": [a["id"] for a in good]})
        return result

    def profile(self, asset_id):
        if not self.db.get_asset(asset_id):
            raise ValueError("Жабдық табылмады.")
        with self.db._lock:
            row = self.db._conn.execute("SELECT * FROM asset_profiles WHERE asset_id=?", (asset_id,)).fetchone()
            return dict(row) if row else {"asset_id": asset_id, "photo_path": "", "warranty_until": "", "notes": ""}

    def save_profile(self, asset_id, warranty_until="", notes="", photo_path=None):
        current = self.profile(asset_id)
        warranty_until = clean(warranty_until, "Кепілдік күні", 10, False)
        if warranty_until:
            try:
                date.fromisoformat(warranty_until)
            except ValueError:
                raise ValueError("Кепілдік күнін YYYY-MM-DD пішімінде жазыңыз.") from None
        notes = clean(notes, "Паспорт ескертпесі", 6000, False)
        photo = current["photo_path"] if photo_path is None else photo_path
        if photo:
            self.resolve_media(photo)
        with self.db._transaction() as conn:
            conn.execute("INSERT INTO asset_profiles(asset_id,photo_path,warranty_until,notes) VALUES (?,?,?,?) ON CONFLICT(asset_id) DO UPDATE SET photo_path=excluded.photo_path,warranty_until=excluded.warranty_until,notes=excluded.notes",
                         (asset_id, photo, warranty_until, notes))

    def resolve_media(self, relative_path):
        target = (self.root / relative_path).resolve()
        if not target.is_relative_to(self.media_dir.resolve()):
            raise ValueError("Файл data/media бумасында болуы тиіс.")
        return target

    def import_media(self, source, *, photo=False):
        path = Path(source)
        allowed = {".jpg", ".jpeg", ".png", ".webp"} if photo else {".pdf", ".txt", ".png", ".jpg", ".jpeg", ".webp", ".docx"}
        if path.suffix.lower() not in allowed or not path.is_file():
            raise ValueError("Қолдау көрсетілетін файл түрін таңдаңыз.")
        if path.stat().st_size > 20 * 1024 * 1024:
            raise ValueError("Файл 20 МБ-тан аспауы тиіс.")
        self.media_dir.mkdir(parents=True, exist_ok=True)
        target = self.media_dir / (uuid.uuid4().hex + path.suffix.lower())
        shutil.copy2(path, target)
        return target.relative_to(self.root).as_posix()

    def attach_document(self, asset_id, source):
        self.profile(asset_id)
        rel = self.import_media(source)
        try:
            with self.db._transaction() as conn:
                conn.execute("INSERT INTO asset_documents(asset_id,title,relative_path,added_at) VALUES (?,?,?,?)",
                             (asset_id, Path(source).name[:200], rel, now()))
        except Exception:
            self.resolve_media(rel).unlink(missing_ok=True)
            raise
        return rel

    def documents(self, asset_id):
        with self.db._lock:
            return [dict(r) for r in self.db._conn.execute("SELECT * FROM asset_documents WHERE asset_id=? ORDER BY id DESC", (asset_id,))]

    def observations(self, asset_id):
        with self.db._lock:
            return [dict(r) for r in self.db._conn.execute("SELECT * FROM health_observations WHERE asset_id=? ORDER BY recorded_on", (asset_id,))]

    def capture_today(self):
        # A snapshot of current inventory only. Never backfill invented dates.
        today = date.today().isoformat()
        with self.db._transaction() as conn:
            conn.execute("""INSERT INTO health_observations(asset_id,recorded_on,condition_score,repairs_12m,downtime_hours,note,source)
                SELECT id,?,condition_score,repairs_12m,downtime_hours,'Тізілімнің ағымдағы күндік кесіндісі','inventory'
                FROM assets WHERE status!='Есептен шығарылған'
                ON CONFLICT(asset_id,recorded_on) DO UPDATE SET condition_score=excluded.condition_score,
                repairs_12m=excluded.repairs_12m,downtime_hours=excluded.downtime_hours
                WHERE health_observations.source='inventory'""", (today,))

    def record_observation(self, asset_id, recorded_on, condition, repairs=0, downtime=0, note="", replace=False):
        asset = self.db.get_asset(asset_id)
        if not asset:
            raise ValueError("Жабдық табылмады.")
        try:
            day = date.fromisoformat(recorded_on)
        except (ValueError, TypeError):
            raise ValueError("Өлшем күні YYYY-MM-DD пішімінде болуы тиіс.") from None
        recorded_on = day.isoformat()
        if day > date.today():
            raise ValueError("Өлшем болашақ күнмен сақталмайды.")
        if asset["purchase_date"] and day < date.fromisoformat(asset["purchase_date"]):
            raise ValueError("Өлшем сатып алу күнінен бұрын болмауы тиіс.")
        condition = integer(condition, "Техникалық күй", 0, 100)
        repairs = integer(repairs, "Жөндеу саны", 0, 100)
        try:
            downtime = float(downtime)
            if not math.isfinite(downtime) or not 0 <= downtime <= 8760:
                raise ValueError()
        except (ValueError, TypeError):
            raise ValueError("Тоқтау сағаты 0–8760 аралығында болуы тиіс.") from None
        note = clean(note, "Өлшем ескертпесі", 2000, False)
        with self.db._transaction() as conn:
            existing = conn.execute("SELECT id FROM health_observations WHERE asset_id=? AND recorded_on=?", (asset_id, recorded_on)).fetchone()
            if existing and not replace:
                raise ValueError("Бұл күнге өлшем бар. Ауыстыру белгісін қосыңыз.")
            conn.execute("""INSERT INTO health_observations(asset_id,recorded_on,condition_score,repairs_12m,downtime_hours,note,source)
                VALUES (?,?,?,?,?,?,'manual') ON CONFLICT(asset_id,recorded_on) DO UPDATE SET
                condition_score=excluded.condition_score,repairs_12m=excluded.repairs_12m,
                downtime_hours=excluded.downtime_hours,note=excluded.note,source='manual'""",
                         (asset_id, recorded_on, condition, repairs, downtime, note))
            if day == date.today():
                from .db import validate_asset
                changes = {**asset, "condition_score": condition, "repairs_12m": repairs, "downtime_hours": downtime}
                self.db._update(conn, asset_id, validate_asset(changes), asset)
        return trend_analysis(self.observations(asset_id))

    def backup_bundle(self, destination):
        """Consistent portable SQLite snapshot from either backend, plus media."""
        import tempfile
        import zipfile
        target=Path(destination).resolve()
        if target.suffix.lower()!=".zip" or (self.db.path!=":memory:" and target==Path(self.db.path).resolve()):
            raise ValueError("Толық көшірме үшін бөлек .zip файлын таңдаңыз.")
        if target.is_relative_to(self.media_dir.resolve()):
            raise ValueError("Көшірмені data/media бумасынан тыс сақтаңыз.")
        target.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory() as td:
            snapshot=Path(td)/"inventory.db"
            self.db.backup(snapshot)
            staged=Path(td)/"backup.zip"
            with zipfile.ZipFile(staged,"w",zipfile.ZIP_DEFLATED) as z:
                z.write(snapshot,"data/inventory.db")
                if self.media_dir.exists():
                    for f in sorted(self.media_dir.rglob("*")):
                        if f.is_file() and not f.is_symlink():z.write(f,f.relative_to(self.root).as_posix())
                z.writestr("RESTORE.txt", "Portable SQLite snapshot of AIU Campus IT. Close the app and back up current data first. "
                           "For SQLite: replace data/inventory.db and start with --db data/inventory.db. "
                           "For PostgreSQL: configure an EMPTY destination database, then run "
                           "python tools/migrate_postgres.py --source <extracted inventory.db>. "
                           "Merge data/media into the project folder separately. Database configuration and passwords are not included.\n")
            import os
            fd,tmp_name=tempfile.mkstemp(prefix=".aiu-backup-",suffix=".zip",dir=target.parent)
            os.close(fd)
            try:
                shutil.copy2(staged,tmp_name)
                os.replace(tmp_name,target)
            finally:
                Path(tmp_name).unlink(missing_ok=True)
        return str(target)
