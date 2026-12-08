"""SQLite storage and validation for the educational IT inventory application.

This module has no GUI or third-party dependencies.  CSV imports are atomic:
if one row is invalid, no row or audit entry from that import is retained.
"""

from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import sqlite3
import tempfile
import threading
import unicodedata
from contextlib import contextmanager, closing
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterator

CATEGORIES = ("Ноутбук", "ДК", "Монитор", "Принтер", "Желі", "Периферия")
STATUSES = ("Қолданыста", "Қоймада", "Жөндеуде", "Есептен шығарылған")
SCHEMA_VERSION = 2
ASSET_FIELDS = (
    "id",
    "inventory_no",
    "barcode",
    "name",
    "category",
    "serial_no",
    "department",
    "owner",
    "location",
    "status",
    "purchase_date",
    "purchase_price",
    "replacement_cost",
    "condition_score",
    "repairs_12m",
    "downtime_hours",
    "criticality",
    "notes",
    "created_at",
    "updated_at",
    "last_seen",
)
EDITABLE_FIELDS = (
    "inventory_no", "barcode", "name", "category", "serial_no", "department",
    "owner", "location", "status", "purchase_date", "purchase_price",
    "replacement_cost", "condition_score", "repairs_12m", "downtime_hours",
    "criticality", "notes", "last_seen",
)
REQUIRED_FIELDS = (
    "inventory_no",
    "name",
    "category",
    "serial_no",
    "department",
    "owner",
    "location",
    "status",
)
_LABELS = {
    "inventory_no": "Инвентарлық нөмір",
    "barcode": "Штрихкод",
    "name": "Жабдық атауы",
    "category": "Санат",
    "serial_no": "Сериялық нөмір",
    "department": "Бөлім",
    "owner": "Жауапты тұлға",
    "location": "Орналасуы",
    "status": "Күйі",
    "purchase_price": "Сатып алу бағасы",
    "replacement_cost": "Ауыстыру құны",
    "condition_score": "Техникалық күй бағасы",
    "repairs_12m": "Соңғы 12 айдағы жөндеу саны",
    "downtime_hours": "Тоқтап тұру сағаты",
    "criticality": "Маңыздылық",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize_identifier(value: Any) -> str:
    """Canonical identifiers: NFKC, no surrounding/repeated whitespace, upper case."""
    if value is None:
        return ""
    return " ".join(unicodedata.normalize("NFKC", str(value)).split()).upper()


def normalize_barcode(value: Any, *, allow_empty: bool = True) -> str:
    """Normalize an ASCII physical-unit code without numeric coercion or NFKC.

    The value stays text, so leading zeroes survive. Non-ASCII is checked before
    uppercasing: characters such as ß must not turn into a different valid code.
    An empty code is an allocation request on creation, never a stored code.
    """
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ValueError("Штрихкод мәтін болуы керек; бастапқы нөлдерін сақтаңыз.")
    code = value.strip()
    if not code and allow_empty:
        return ""
    if not re.fullmatch(r"[A-Za-z0-9._/-]{3,32}", code, flags=re.ASCII):
        raise ValueError("Штрихкод 3–32 ASCII таңбасынан тұрады: A–Z, 0–9, нүкте, _, / немесе -.")
    return code.upper()


def _text(value: Any) -> str:
    if value is None:
        return ""
    return unicodedata.normalize("NFKC", str(value)).strip()


def _number(
    value: Any,
    field: str,
    default: float,
    maximum: float | None = None,
    integer: bool = False,
) -> int | float:
    if value is None or value == "":
        value = default
    if isinstance(value, bool):
        raise ValueError(f"{_LABELS[field]}: сан енгізіңіз.")
    if isinstance(value, str):
        value = value.strip().replace(" ", "").replace("\u00a0", "")
        if "," in value and "." not in value:
            value = value.replace(",", ".")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{_LABELS[field]}: дұрыс сан енгізіңіз.") from exc
    if (
        not math.isfinite(result)
        or result < 0
        or (maximum is not None and result > maximum)
    ):
        bound = f"0–{maximum:g}" if maximum is not None else "нөлден кем емес"
        raise ValueError(f"{_LABELS[field]}: {bound} аралығындағы шекті сан қажет.")
    if integer:
        if not result.is_integer():
            raise ValueError(f"{_LABELS[field]}: бүтін сан енгізіңіз.")
        return int(result)
    return result


def validate_asset(
    data: dict[str, Any], *, existing: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Validate and normalize an asset without touching the database.

    Updates may contain only changed fields; immutable metadata is ignored.
    Purchase date is optional, but a supplied value must be exact YYYY-MM-DD.
    """
    if not isinstance(data, dict):
        raise ValueError("Жабдық деректері сөздік түрінде берілуі керек.")
    merged = dict(existing or {})
    merged.update({key: value for key, value in data.items() if key in EDITABLE_FIELDS})
    result: dict[str, Any] = {}
    for field in REQUIRED_FIELDS:
        if isinstance(merged.get(field), (list, dict, tuple, set)):
            raise ValueError(f"{_LABELS[field]} бір мәннен тұруы керек.")
        value = (
            normalize_identifier(merged.get(field))
            if field in ("inventory_no", "serial_no")
            else _text(merged.get(field))
        )
        if not value:
            raise ValueError(f"{_LABELS[field]} міндетті түрде толтырылады.")
        if len(value) > 250:
            raise ValueError(f"{_LABELS[field]} 250 таңбадан аспауы керек.")
        if any(ord(char) < 32 for char in value):
            raise ValueError(
                f"{_LABELS[field]} ішінде басқару таңбалары болмауы керек."
            )
        result[field] = value
    code = normalize_barcode(merged.get("barcode"))
    # Blank in an edit form does not silently invalidate an existing label.
    result["barcode"] = code or normalize_barcode((existing or {}).get("barcode"))
    if result["category"] not in CATEGORIES:
        raise ValueError("Санат тізімнен таңдалуы керек: " + ", ".join(CATEGORIES))
    if result["status"] not in STATUSES:
        raise ValueError("Күйі тізімнен таңдалуы керек: " + ", ".join(STATUSES))

    purchase_date = _text(merged.get("purchase_date"))
    if purchase_date:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", purchase_date):
            raise ValueError("Сатып алу күні YYYY-MM-DD пішімінде болуы керек.")
        try:
            parsed_date = date.fromisoformat(purchase_date)
        except ValueError as exc:
            raise ValueError("Сатып алу күні жарамсыз.") from exc
        if parsed_date > date.today():
            raise ValueError("Сатып алу күні болашақта болмауы керек.")
    result["purchase_date"] = purchase_date
    result["purchase_price"] = _number(
        merged.get("purchase_price"), "purchase_price", 0
    )
    result["replacement_cost"] = _number(
        merged.get("replacement_cost"), "replacement_cost", 0
    )
    result["condition_score"] = _number(
        merged.get("condition_score"), "condition_score", 100, 100, True
    )
    result["repairs_12m"] = _number(
        merged.get("repairs_12m"), "repairs_12m", 0, 100, True
    )
    result["downtime_hours"] = _number(
        merged.get("downtime_hours"), "downtime_hours", 0, 8760
    )
    result["criticality"] = _number(
        merged.get("criticality"), "criticality", 3, 5, True
    )
    if result["criticality"] < 1:
        raise ValueError("Маңыздылық 1–5 аралығында болуы керек.")
    result["notes"] = _text(merged.get("notes"))
    if len(result["notes"]) > 10000:
        raise ValueError("Ескертпе 10000 таңбадан аспауы керек.")
    last_seen = _text(merged.get("last_seen"))
    if last_seen:
        try:
            datetime.fromisoformat(last_seen.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("Соңғы тексеру уақыты ISO пішімінде болуы керек.") from exc
    result["last_seen"] = last_seen
    return result


def _sample_assets() -> list[dict[str, Any]]:
    """Fictional university teaching records, not AIU's actual inventory.

    Departments, assignments and locations are invented for the coursework.
    The '(үлгі)' location suffix and each asset's note make this explicit.
    """
    # inv, name, category, serial, department, owner, location, status,
    # bought, purchase KZT, replacement KZT, condition /100, repairs, downtime, criticality
    rows = [
        (
            "INV-001",
            "Lenovo ThinkPad T14",
            "Ноутбук",
            "LNV-T14-001",
            "IT қызметі",
            "Муса Рамазан",
            "IT зертханасы (үлгі)",
            "Қолданыста",
            "2024-09-01",
            520000,
            580000,
            91,
            0,
            2,
            5,
        ),
        (
            "INV-002",
            "Dell OptiPlex 7010",
            "ДК",
            "DELL-7010-002",
            "Оқу зертханалары",
            "Айдана Әбілова",
            "Компьютер сыныбы (үлгі)",
            "Қолданыста",
            "2023-03-15",
            365000,
            420000,
            82,
            1,
            8,
            5,
        ),
        (
            "INV-003",
            "HP LaserJet M404",
            "Принтер",
            "HP-M404-003",
            "Деканат",
            "Нұржан Сейітов",
            "IT сервис аймағы (үлгі)",
            "Жөндеуде",
            "2020-02-20",
            185000,
            245000,
            38,
            4,
            72,
            4,
        ),
        (
            "INV-004",
            "Samsung S24R350",
            "Монитор",
            "SAM-S24-004",
            "Кітапхана",
            "Алина Сәрсен",
            "Кітапхана: оқу залы (үлгі)",
            "Қолданыста",
            "2022-10-10",
            79000,
            105000,
            84,
            0,
            0,
            2,
        ),
        (
            "INV-005",
            "Cisco Catalyst 9200",
            "Желі",
            "CISCO-9200-005",
            "IT қызметі",
            "Дарын Ораз",
            "Сервер бөлмесі (үлгі)",
            "Қолданыста",
            "2021-06-05",
            780000,
            950000,
            76,
            1,
            4,
            5,
        ),
        (
            "INV-006",
            "Apple MacBook Air M2",
            "Ноутбук",
            "MBA-M2-006",
            "Мультимедиа зертханасы",
            "Дана Бекен",
            "Мультимедиа сыныбы (үлгі)",
            "Қолданыста",
            "2024-01-17",
            640000,
            710000,
            93,
            0,
            1,
            4,
        ),
        (
            "INV-007",
            "Epson L3250",
            "Принтер",
            "EPS-L3250-007",
            "Оқу бөлімі",
            "Айдана Әбілова",
            "Оқу жабдықтары қоймасы (үлгі)",
            "Қоймада",
            "2023-05-08",
            139000,
            165000,
            89,
            0,
            0,
            2,
        ),
        (
            "INV-008",
            "Logitech MX Keys",
            "Периферия",
            "LOG-MX-008",
            "Деканат",
            "Аружан Төлеген",
            "Деканат (үлгі)",
            "Қолданыста",
            "2024-11-02",
            62000,
            75000,
            90,
            0,
            0,
            2,
        ),
        (
            "INV-009",
            "Dell P2422H",
            "Монитор",
            "DELL-P24-009",
            "IT қызметі",
            "Муса Рамазан",
            "Оқу аудиториясы (үлгі)",
            "Қолданыста",
            "2023-08-22",
            115000,
            138000,
            92,
            0,
            0,
            3,
        ),
        (
            "INV-010",
            "HP ProBook 450 G5",
            "Ноутбук",
            "HP-P450-010",
            "Деканат",
            "Нұржан Сейітов",
            "Оқу жабдықтары қоймасы (үлгі)",
            "Қоймада",
            "2019-09-05",
            305000,
            470000,
            43,
            3,
            28,
            3,
        ),
        (
            "INV-011",
            "Acer Veriton X",
            "ДК",
            "ACER-VX-011",
            "Оқу зертханалары",
            "Ербол Жақып",
            "Компьютер сыныбы A (үлгі)",
            "Қолданыста",
            "2018-09-01",
            230000,
            390000,
            35,
            5,
            96,
            4,
        ),
        (
            "INV-012",
            "Lenovo ThinkCentre M70",
            "ДК",
            "LNV-M70-012",
            "Оқу зертханалары",
            "Ербол Жақып",
            "IT зертханасы B (үлгі)",
            "Қолданыста",
            "2025-02-15",
            415000,
            440000,
            97,
            0,
            0,
            4,
        ),
        (
            "INV-013",
            "TP-Link Archer AX55",
            "Желі",
            "TPL-AX55-013",
            "Кітапхана",
            "Айша Серік",
            "Кітапхана: оқу залы (үлгі)",
            "Қолданыста",
            "2022-04-12",
            67000,
            85000,
            74,
            1,
            12,
            3,
        ),
        (
            "INV-014",
            "Canon i-SENSYS MF3010",
            "Принтер",
            "CAN-MF3010-014",
            "Студенттерге қызмет",
            "Аружан Төлеген",
            "IT сервис аймағы (үлгі)",
            "Жөндеуде",
            "2019-11-11",
            110000,
            180000,
            29,
            6,
            112,
            3,
        ),
        (
            "INV-015",
            "LG 24MP400",
            "Монитор",
            "LG-24MP-015",
            "Оқу зертханалары",
            "Ербол Жақып",
            "Компьютер сыныбы A (үлгі)",
            "Қолданыста",
            "2021-03-21",
            68000,
            92000,
            70,
            1,
            6,
            2,
        ),
        (
            "INV-016",
            "APC Back-UPS 1200",
            "Периферия",
            "APC-BUPS-016",
            "IT қызметі",
            "Дарын Ораз",
            "Сервер бөлмесі (үлгі)",
            "Қолданыста",
            "2020-07-16",
            145000,
            215000,
            46,
            2,
            18,
            5,
        ),
        (
            "INV-017",
            "ASUS VivoBook 15",
            "Ноутбук",
            "ASUS-V15-017",
            "Кітапхана",
            "Айша Серік",
            "Кітапхана қоймасы (үлгі)",
            "Қоймада",
            "2025-06-03",
            350000,
            375000,
            98,
            0,
            0,
            2,
        ),
        (
            "INV-018",
            "HP Compaq 6200",
            "ДК",
            "HP-C6200-018",
            "Оқу зертханалары",
            "Ербол Жақып",
            "Есептен шығару аймағы (үлгі)",
            "Есептен шығарылған",
            "2016-10-15",
            190000,
            390000,
            8,
            8,
            200,
            1,
        ),
    ]
    fields = (
        "inventory_no",
        "name",
        "category",
        "serial_no",
        "department",
        "owner",
        "location",
        "status",
        "purchase_date",
        "purchase_price",
        "replacement_cost",
        "condition_score",
        "repairs_12m",
        "downtime_hours",
        "criticality",
    )
    usage_notes = {
        "INV-001": "Бағдарламалау сабағына арналған ноутбук.",
        "INV-002": "Компьютер сыныбындағы студенттік жұмыс орны.",
        "INV-003": "Деканат құжаттарына арналған принтер, жөндеуге берілген.",
        "INV-004": "Кітапханадағы электрондық каталогқа арналған монитор.",
        "INV-005": "Оқу желісін біріктіретін коммутатор.",
        "INV-006": "Графика және мультимедиа практикумына арналған ноутбук.",
        "INV-007": "Оқу материалдарына арналған резервтік принтер.",
        "INV-008": "Деканаттағы жұмыс орнына арналған пернетақта.",
        "INV-009": "Оқу аудиториясының демонстрациялық мониторы.",
        "INV-010": "Деканатқа арналған резервтік ноутбук.",
        "INV-011": "Компьютер сыныбындағы бағдарламалау жұмыс станциясы.",
        "INV-012": "IT зертханасындағы практикалық тапсырмаларға арналған ДК.",
        "INV-013": "Кітапханадағы оқу желісіне арналған маршрутизатор.",
        "INV-014": "Студенттік құжаттарға арналған принтер, жөндеуге берілген.",
        "INV-015": "Компьютер сыныбындағы студенттік монитор.",
        "INV-016": "Сервер бөлмесінің резервтік электр қорегіне арналған UPS.",
        "INV-017": "Кітапханаға арналған резервтік ноутбук.",
        "INV-018": "Зертханадағы есептен шығарылған оқу ДК-і.",
    }
    result = []
    for row in rows:
        item = dict(zip(fields, row))
        # This also permits using the demo on a computer whose clock predates 2025.
        item["purchase_date"] = min(item["purchase_date"], date.today().isoformat())
        item["notes"] = (
            f"Оқу сценарийі. {usage_notes[item['inventory_no']]} "
            "Жабдықтың берілуі, жауапты тұлғасы және орны шартты; "
            "Астана халықаралық университетінің нақты тізілімі емес."
        )
        item["last_seen"] = ""
        result.append(item)
    return result


class Database:
    backend = 'sqlite'

    def __init__(self, path: str | os.PathLike[str], *, readonly: bool = False):
        self.path = (
            str(path)
            if str(path) == ":memory:"
            else str(Path(path).expanduser().resolve())
        )
        if self.path != ":memory:" and not readonly:
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._closed = False
        self.connection_label = 'SQLite · ' + (Path(self.path).name if self.path != ':memory:' else ':memory:')
        self.migration_backup_path: str | None = None
        target = Path(self.path).as_uri() + "?mode=ro" if readonly else self.path
        self._conn = sqlite3.connect(
            target, uri=readonly, timeout=15, check_same_thread=False, isolation_level=None
        )
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA busy_timeout = 15000")
        if readonly:
            self._conn.execute("PRAGMA query_only = ON")
        elif self.path != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._ensure_open()
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                self._conn.rollback()
                raise
            else:
                self._conn.commit()

    def _ensure_open(self):
        if self._closed:
            raise RuntimeError("Дерекқор жабылған.")

    def initialize(self, seed: bool = True):
        with self._lock:
            self._ensure_open()
            existing_table = self._conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='assets'"
            ).fetchone()
            old_version = self._conn.execute("PRAGMA user_version").fetchone()[0]
            if old_version > SCHEMA_VERSION:
                raise ValueError("Дерекқор жаңарақ бағдарламаға тиесілі; ескі нұсқамен өзгертілмеді.")
            old_columns = {row["name"] for row in self._conn.execute("PRAGMA table_info(assets)")}
            needs_upgrade = bool(existing_table) and (
                "barcode" not in old_columns or old_version < SCHEMA_VERSION
            )
            if needs_upgrade and self.path != ":memory:":
                original = Path(self.path)
                stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
                backup_path = original.parent / "backups" / f"{original.stem}_before_barcodes_{stamp}.db"
                # sqlite backup runs before BEGIN IMMEDIATE. Failure prevents any
                # schema change, and includes committed WAL data in the copy.
                self.migration_backup_path = self.backup(backup_path)
            schema_sql = """
                CREATE TABLE IF NOT EXISTS assets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    inventory_no TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    barcode TEXT NOT NULL COLLATE NOCASE,
                    name TEXT NOT NULL,
                    category TEXT NOT NULL,
                    serial_no TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    department TEXT NOT NULL,
                    owner TEXT NOT NULL,
                    location TEXT NOT NULL,
                    status TEXT NOT NULL,
                    purchase_date TEXT NOT NULL DEFAULT '',
                    purchase_price REAL NOT NULL DEFAULT 0 CHECK(purchase_price >= 0),
                    replacement_cost REAL NOT NULL DEFAULT 0 CHECK(replacement_cost >= 0),
                    condition_score INTEGER NOT NULL DEFAULT 100 CHECK(condition_score BETWEEN 0 AND 100),
                    repairs_12m INTEGER NOT NULL DEFAULT 0 CHECK(repairs_12m BETWEEN 0 AND 100),
                    downtime_hours REAL NOT NULL DEFAULT 0 CHECK(downtime_hours BETWEEN 0 AND 8760),
                    criticality INTEGER NOT NULL DEFAULT 3 CHECK(criticality BETWEEN 1 AND 5),
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    last_seen TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    action TEXT NOT NULL,
                    asset_id INTEGER,
                    inventory_no TEXT NOT NULL DEFAULT '',
                    asset_name TEXT NOT NULL DEFAULT '',
                    before_json TEXT,
                    after_json TEXT,
                    details TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS scans (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    source TEXT NOT NULL,
                    results_json TEXT NOT NULL,
                    matched_count INTEGER NOT NULL DEFAULT 0,
                    missing_count INTEGER NOT NULL DEFAULT 0,
                    unknown_count INTEGER NOT NULL DEFAULT 0,
                    changed_count INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_assets_category ON assets(category);
                CREATE INDEX IF NOT EXISTS idx_assets_status ON assets(status);
                CREATE INDEX IF NOT EXISTS idx_audit_created ON audit(created_at);
                CREATE INDEX IF NOT EXISTS idx_audit_asset ON audit(asset_id,id);
            """
            with self._transaction() as conn:
                # executescript would commit a pending transaction implicitly;
                # execute each schema statement so the whole upgrade rolls back.
                for statement in schema_sql.split(";"):
                    if statement.strip():
                        conn.execute(statement)
                columns = {row["name"] for row in conn.execute("PRAGMA table_info(assets)")}
                if "barcode" not in columns:
                    conn.execute("ALTER TABLE assets ADD COLUMN barcode TEXT NOT NULL DEFAULT '' COLLATE NOCASE")
                self._migrate_barcodes(conn)
                conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_assets_barcode ON assets(barcode COLLATE NOCASE)")
                invalid_code = (
                    "NEW.barcode IS NULL OR typeof(NEW.barcode) != 'text' "
                    "OR length(NEW.barcode) < 3 OR length(NEW.barcode) > 32 "
                    "OR NEW.barcode GLOB '*[^A-Z0-9._/-]*'"
                )
                for operation in ("INSERT", "UPDATE OF barcode"):
                    suffix = "insert" if operation == "INSERT" else "update"
                    conn.execute(
                        f"CREATE TRIGGER IF NOT EXISTS validate_barcode_{suffix} "
                        f"BEFORE {operation} ON assets WHEN {invalid_code} "
                        "BEGIN SELECT RAISE(ABORT, 'Invalid barcode'); END"
                    )
                conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            if seed:
                with self._transaction() as conn:
                    already = conn.execute(
                        "SELECT value FROM settings WHERE key = ?", ("sample_seeded",)
                    ).fetchone()
                    if not already:
                        count = conn.execute("SELECT COUNT(*) FROM assets").fetchone()[
                            0
                        ]
                        if count == 0:
                            for asset in _sample_assets():
                                self._insert(conn, validate_asset(asset), action="seed")
                        # First default initialization settles the demo-seed
                        # decision even if real/imported rows already existed.
                        conn.execute(
                            "INSERT OR REPLACE INTO settings(key,value) VALUES (?,?)",
                            ("sample_seeded", "true"),
                        )

    @staticmethod
    def _barcode_counter(conn) -> int:
        row = conn.execute("SELECT value FROM settings WHERE key='barcode_sequence'").fetchone()
        if not row:
            return 0
        try:
            value = json.loads(row[0])
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError
            return value
        except (TypeError, ValueError) as exc:
            raise ValueError("Штрихкод санауышы жарамсыз; дерекқорды тексеріңіз.") from exc

    @classmethod
    def _reserve_barcode_number(cls, conn, barcode: str):
        match = re.fullmatch(r"AIU-(\d{6,})", barcode, flags=re.ASCII)
        if match and int(match.group(1)) > cls._barcode_counter(conn):
            conn.execute(
                "INSERT INTO settings(key,value) VALUES('barcode_sequence',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(int(match.group(1))),),
            )

    @classmethod
    def _next_barcode(cls, conn, *, reserve: bool) -> str:
        number = cls._barcode_counter(conn)
        while True:
            number += 1
            code = f"AIU-{number:06d}"
            if len(code) > 32:
                raise ValueError("Автоматты штрихкодтар аралығы таусылды.")
            if conn.execute("SELECT 1 FROM assets WHERE barcode=? COLLATE NOCASE", (code,)).fetchone() is None:
                if reserve:
                    cls._reserve_barcode_number(conn, code)
                return code

    @classmethod
    def _migrate_barcodes(cls, conn):
        rows = [dict(row) for row in conn.execute("SELECT id,barcode FROM assets ORDER BY id")]
        seen = set()
        for row in rows:
            code = normalize_barcode(row["barcode"])
            if code:
                if code in seen:
                    raise ValueError(f"Ескі дерекқорда қайталанатын штрихкод бар: {code}. Өзгеріс кері қайтарылды.")
                seen.add(code)
                cls._reserve_barcode_number(conn, code)
        for row in rows:
            code = normalize_barcode(row["barcode"]) or cls._next_barcode(conn, reserve=True)
            if code != row["barcode"]:
                conn.execute("UPDATE assets SET barcode=? WHERE id=?", (code, row["id"]))

    def next_barcode(self) -> str:
        """Read-only preview; add_asset allocates again inside its transaction."""
        with self._lock:
            self._ensure_open()
            return self._next_barcode(self._conn, reserve=False)

    @staticmethod
    def _audit(conn, action: str, before=None, after=None, details: str = ""):
        asset = after or before or {}
        dump = lambda value: (
            json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)
            if value is not None
            else None
        )
        conn.execute(
            "INSERT INTO audit(created_at,action,asset_id,inventory_no,asset_name,before_json,after_json,details) VALUES(?,?,?,?,?,?,?,?)",
            (
                _now(),
                action,
                asset.get("id"),
                asset.get("inventory_no", ""),
                asset.get("name", ""),
                dump(before),
                dump(after),
                details,
            ),
        )

    @staticmethod
    def _uniqueness_error(exc: sqlite3.IntegrityError) -> ValueError:
        field = (
            "Штрихкод"
            if "barcode" in str(exc).lower()
            else (
                "Сериялық нөмір" if "serial_no" in str(exc)
                else "Инвентарлық нөмір" if "inventory_no" in str(exc)
                else "Жабдық деректері"
            )
        )
        return ValueError(
            f"{field} бұрын тіркелген немесе дерекқор шектеуіне сәйкес емес."
        )

    def _insert(self, conn, clean: dict[str, Any], action="add") -> int:
        now = _now()
        values = dict(clean, created_at=now, updated_at=now)
        values["barcode"] = normalize_barcode(values.get("barcode")) or self._next_barcode(conn, reserve=True)
        self._reserve_barcode_number(conn, values["barcode"])
        fields = [field for field in ASSET_FIELDS if field != "id"]
        placeholders = ",".join("?" for _ in fields)
        try:
            cursor = conn.execute(
                f"INSERT INTO assets({','.join(fields)}) VALUES({placeholders})",
                [values[field] for field in fields],
            )
        except sqlite3.IntegrityError as exc:
            raise self._uniqueness_error(exc) from exc
        asset_id = int(cursor.lastrowid)
        after = dict(
            conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
        )
        self._audit(conn, action, after=after)
        return asset_id

    def _update(
        self,
        conn,
        asset_id: int,
        clean: dict[str, Any],
        before: dict[str, Any],
        action="update",
        details="",
    ):
        values = dict(clean, updated_at=_now())
        values["barcode"] = normalize_barcode(values.get("barcode")) or before["barcode"]
        self._reserve_barcode_number(conn, values["barcode"])
        fields = list(EDITABLE_FIELDS) + ["updated_at"]
        try:
            conn.execute(
                "UPDATE assets SET "
                + ",".join(f"{field}=?" for field in fields)
                + " WHERE id=?",
                [values[field] for field in fields] + [asset_id],
            )
        except sqlite3.IntegrityError as exc:
            raise self._uniqueness_error(exc) from exc
        after = dict(
            conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
        )
        self._audit(conn, action, before, after, details=details)
        return after

    def list_assets(
        self, search: str = "", category: str = "", status: str = ""
    ) -> list[dict[str, Any]]:
        # Python casefold makes Cyrillic/Kazakh search reliably case-insensitive;
        # SQLite's built-in NOCASE and LIKE cover ASCII only without ICU.
        with self._lock:
            self._ensure_open()
            clauses, params = [], []
            if category:
                clauses.append("category = ?")
                params.append(category)
            if status:
                clauses.append("status = ?")
                params.append(status)
            sql = (
                "SELECT * FROM assets"
                + (" WHERE " + " AND ".join(clauses) if clauses else "")
                + " ORDER BY inventory_no COLLATE NOCASE, id"
            )
            rows = [dict(row) for row in self._conn.execute(sql, params).fetchall()]
        query = _text(search).casefold()
        if query:
            searchable = (
                "inventory_no",
                "barcode",
                "name",
                "serial_no",
                "department",
                "owner",
                "location",
                "category",
                "status",
                "notes",
            )
            rows = [
                row
                for row in rows
                if any(query in str(row[field]).casefold() for field in searchable)
            ]
        return rows

    def get_asset(self, asset_id: int) -> dict[str, Any] | None:
        with self._lock:
            self._ensure_open()
            row = self._conn.execute(
                "SELECT * FROM assets WHERE id = ?", (asset_id,)
            ).fetchone()
            return dict(row) if row else None

    def find_asset_by_barcode(self, barcode: str) -> dict[str, Any] | None:
        """Exact normalized lookup, never a substring match or a model-name lookup."""
        code = normalize_barcode(barcode, allow_empty=False)
        with self._lock:
            self._ensure_open()
            row = self._conn.execute(
                "SELECT * FROM assets WHERE barcode=? COLLATE NOCASE", (code,)
            ).fetchone()
            return dict(row) if row else None

    def add_asset(self, data: dict[str, Any]) -> int:
        clean = validate_asset(data)
        with self._transaction() as conn:
            return self._insert(conn, clean)

    def update_asset(self, asset_id: int, data: dict[str, Any]):
        with self._transaction() as conn:
            row = conn.execute(
                "SELECT * FROM assets WHERE id = ?", (asset_id,)
            ).fetchone()
            if row is None:
                raise ValueError("Өңделетін жабдық табылмады.")
            before = dict(row)
            self._update(conn, asset_id, validate_asset(data, existing=before), before)

    def move_asset(self, asset_id: int, department: str, owner: str, location: str, reason: str) -> dict[str, Any]:
        """Validate and record a deliberate assignment/location change atomically."""
        reason = _text(reason)
        if not reason or len(reason) > 2000 or any(ord(char) < 32 for char in reason):
            raise ValueError("Ауыстыру себебін 1–2000 таңбамен көрсетіңіз.")
        with self._transaction() as conn:
            row = conn.execute("SELECT * FROM assets WHERE id=?", (asset_id,)).fetchone()
            if row is None:
                raise ValueError("Ауыстырылатын жабдық табылмады.")
            before = dict(row)
            fields = {"department": department, "owner": owner, "location": location}
            clean = validate_asset(fields, existing=before)
            if all(clean[key] == before[key] for key in fields):
                raise ValueError("Бөлім, жауапты тұлға және орналасуы өзгерген жоқ.")
            return self._update(conn, asset_id, clean, before, "move", details=reason)

    def delete_asset(self, asset_id: int):
        with self._transaction() as conn:
            row = conn.execute(
                "SELECT * FROM assets WHERE id = ?", (asset_id,)
            ).fetchone()
            if row is None:
                raise ValueError("Жойылатын жабдық табылмады.")
            before = dict(row)
            conn.execute("DELETE FROM assets WHERE id = ?", (asset_id,))
            self._audit(conn, "delete", before=before)

    def summary(self) -> dict[str, Any]:
        assets = self.list_assets()
        categories = {category: 0 for category in CATEGORIES}
        statuses = {status: 0 for status in STATUSES}
        for asset in assets:
            categories[asset["category"]] += 1
            statuses[asset["status"]] += 1
        return {
            "total": len(assets),
            "active": statuses["Қолданыста"],
            "repair": statuses["Жөндеуде"],
            "stock": statuses["Қоймада"],
            "retired": statuses["Есептен шығарылған"],
            "total_value": round(
                math.fsum(asset["purchase_price"] for asset in assets), 2
            ),
            "categories": categories,
            "statuses": statuses,
        }

    def audit_log(self, limit: int = 200) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 100000))
        with self._lock:
            self._ensure_open()
            rows = [
                dict(row)
                for row in self._conn.execute(
                    "SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,)
                )
            ]
        for row in rows:
            row["before"] = (
                json.loads(row["before_json"]) if row["before_json"] else None
            )
            row["after"] = json.loads(row["after_json"]) if row["after_json"] else None
        return rows

    def asset_history(self, asset_id: int, limit: int = 200) -> list[dict[str, Any]]:
        """Newest-first history also remains available after the asset is deleted."""
        limit = max(1, min(int(limit), 100000))
        with self._lock:
            self._ensure_open()
            rows = [dict(row) for row in self._conn.execute(
                "SELECT * FROM audit WHERE asset_id=? ORDER BY id DESC LIMIT ?",
                (asset_id, limit),
            )]
        for row in rows:
            row["before"] = json.loads(row["before_json"]) if row["before_json"] else None
            row["after"] = json.loads(row["after_json"]) if row["after_json"] else None
        return rows

    def get_setting(self, key: str, default=None):
        with self._lock:
            self._ensure_open()
            row = self._conn.execute(
                "SELECT value FROM settings WHERE key = ?", (str(key),)
            ).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row[0])
        except (TypeError, json.JSONDecodeError):
            return row[0]

    def set_setting(self, key: str, value: Any):
        if not _text(key):
            raise ValueError("Параметр кілті бос болмауы керек.")
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
        with self._transaction() as conn:
            conn.execute(
                "INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(key), encoded),
            )

    def backup(self, dest: str | os.PathLike[str]) -> str:
        destination = Path(dest).expanduser().resolve()
        if self.path != ":memory:" and destination == Path(self.path).resolve():
            raise ValueError(
                "Резервтік көшірмені негізгі дерекқордың үстіне сақтауға болмайды."
            )
        destination.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            prefix=".inventory-backup-", suffix=".db", dir=destination.parent
        )
        os.close(fd)
        try:
            with self._lock:
                self._ensure_open()
                with closing(sqlite3.connect(tmp_name)) as backup_conn:
                    self._conn.backup(backup_conn)
                    if (
                        backup_conn.execute("PRAGMA integrity_check").fetchone()[0]
                        != "ok"
                    ):
                        raise RuntimeError(
                            "Резервтік көшірмені тексеру сәтсіз аяқталды."
                        )
            os.replace(tmp_name, destination)
        finally:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        return str(destination)

    def export_assets_csv(self, path: str | os.PathLike[str]):
        destination = Path(path).expanduser().resolve()
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=ASSET_FIELDS)
            writer.writeheader()
            writer.writerows(self.list_assets())
        return str(destination)

    @staticmethod
    def _read_csv_rows(path) -> list[dict[str, Any]]:
        raw = Path(path).read_bytes()
        if len(raw) > 25 * 1024 * 1024:
            raise ValueError("CSV файлы 25 МБ-тан аспауы керек.")
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError(
                "CSV UTF-8 пішімінде сақталуы керек (Excel: CSV UTF-8)."
            ) from exc
        if not text.strip():
            raise ValueError("CSV файлы бос.")
        try:
            dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        reader = csv.DictReader(io.StringIO(text, newline=""), dialect=dialect)
        headers = reader.fieldnames or []
        headers = [_text(field) for field in headers]
        if len(headers) != len(set(headers)):
            raise ValueError("CSV ішінде қайталанатын баған атаулары бар.")
        reader.fieldnames = headers
        missing = [field for field in REQUIRED_FIELDS if field not in headers]
        if missing:
            raise ValueError("CSV ішінде міндетті бағандар жоқ: " + ", ".join(missing))
        rows = []
        try:
            for line, row in enumerate(reader, 2):
                if None in row:
                    raise ValueError(f"CSV {line}-жолында артық баған бар.")
                if not any(_text(value) for value in row.values()):
                    continue
                rows.append(row)
                if len(rows) > 100000:
                    raise ValueError("CSV ішінде 100000 жолдан артық болмауы керек.")
        except csv.Error as exc:
            raise ValueError("CSV құрылымы дұрыс емес.") from exc
        if not rows:
            raise ValueError("CSV ішінде жабдық жолдары жоқ.")
        return rows

    def import_assets_csv(self, path: str | os.PathLike[str]) -> dict[str, int]:
        rows = self._read_csv_rows(path)
        counts = {"added": 0, "updated": 0, "skipped": 0, "total": len(rows)}
        seen_inventory, seen_serial = set(), set()
        with self._transaction() as conn:
            # Reserve explicit AIU numbers first so an earlier blank row cannot
            # consume a manual code appearing later in the same atomic import.
            manual_codes = set()
            for index, data in enumerate(rows, 2):
                try:
                    code = normalize_barcode(data.get("barcode"))
                    if code and code in manual_codes:
                        raise ValueError("Файлда бір штрихкод бірнеше рет берілген.")
                    if code:
                        manual_codes.add(code)
                        self._reserve_barcode_number(conn, code)
                except (ValueError, TypeError) as exc:
                    raise ValueError(f"CSV {index}-жолы: {exc} Барлық импорт кері қайтарылды.") from exc
            for index, data in enumerate(rows, 2):
                try:
                    inventory_no = normalize_identifier(data.get("inventory_no"))
                    serial_no = normalize_identifier(data.get("serial_no"))
                    if inventory_no in seen_inventory:
                        raise ValueError(
                            "Файлда бір инвентарлық нөмір бірнеше рет берілген."
                        )
                    if serial_no in seen_serial:
                        raise ValueError(
                            "Файлда бір сериялық нөмір бірнеше рет берілген."
                        )
                    seen_inventory.add(inventory_no)
                    seen_serial.add(serial_no)
                    existing = conn.execute(
                        "SELECT * FROM assets WHERE inventory_no = ?", (inventory_no,)
                    ).fetchone()
                    before = dict(existing) if existing else None
                    clean = validate_asset(data, existing=before)
                    if before:
                        self._update(conn, before["id"], clean, before, "import_update")
                        counts["updated"] += 1
                    else:
                        self._insert(conn, clean, "import_add")
                        counts["added"] += 1
                except (ValueError, TypeError) as exc:
                    raise ValueError(
                        f"CSV {index}-жолы: {exc} Барлық импорт кері қайтарылды."
                    ) from exc
        return counts

    def record_scan(self, source: str, results: dict[str, Any]) -> int:
        source = _text(source)
        if not source:
            raise ValueError("Тексеру көзі көрсетілуі керек.")
        if not isinstance(results, dict):
            raise ValueError("Тексеру нәтижесі сөздік болуы керек.")
        encoded = json.dumps(results, ensure_ascii=False, allow_nan=False)
        counts = []
        for key in ("matched", "missing", "unknown", "changed"):
            items = results.get(key, [])
            if not isinstance(items, list):
                raise ValueError(f"Тексеру нәтижесіндегі {key} тізім болуы керек.")
            counts.append(len(items))
        with self._transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO scans(created_at,source,results_json,matched_count,missing_count,unknown_count,changed_count) VALUES(?,?,?,?,?,?,?)",
                [_now(), source, encoded] + counts,
            )
            scan_id = int(cursor.lastrowid)
            # Only positively observed, known devices receive a last_seen stamp.
            # Missing/unknown devices keep their state and timestamps unchanged.
            touched = set()
            recorded_at = datetime.now(timezone.utc)
            for observation in results.get("matched", []) + results.get("changed", []):
                if not isinstance(observation, dict):
                    raise ValueError("Тексеру жолы сөздік болуы керек.")
                asset_id = observation.get("asset_id")
                inventory_no = normalize_identifier(observation.get("inventory_no"))
                barcode = normalize_barcode(observation.get("barcode"))
                serial_no = normalize_identifier(observation.get("serial_no"))
                if asset_id is not None:
                    row = conn.execute(
                        "SELECT * FROM assets WHERE id = ?", (asset_id,)
                    ).fetchone()
                elif inventory_no and inventory_no != "—":
                    row = conn.execute(
                        "SELECT * FROM assets WHERE inventory_no = ?", (inventory_no,)
                    ).fetchone()
                elif barcode:
                    row = conn.execute("SELECT * FROM assets WHERE barcode=? COLLATE NOCASE", (barcode,)).fetchone()
                else:
                    row = None
                if row is None or row["id"] in touched:
                    continue
                before = dict(row)
                # Do not stamp a reassigned ID after the inventory changed while
                # a background comparison was running.
                if inventory_no and inventory_no != normalize_identifier(
                    before["inventory_no"]
                ):
                    continue
                if barcode and barcode != before["barcode"]:
                    continue
                if serial_no and serial_no != normalize_identifier(before["serial_no"]):
                    continue
                touched.add(before["id"])
                observed_at = recorded_at
                raw_time = _text(observation.get("observed_at"))
                if raw_time:
                    try:
                        parsed = datetime.fromisoformat(raw_time.replace("Z", "+00:00"))
                        parsed = (
                            parsed.replace(tzinfo=timezone.utc)
                            if parsed.tzinfo is None
                            else parsed.astimezone(timezone.utc)
                        )
                        if parsed <= recorded_at:
                            observed_at = parsed
                    except ValueError:
                        pass
                if before["last_seen"]:
                    try:
                        old = datetime.fromisoformat(
                            before["last_seen"].replace("Z", "+00:00")
                        )
                        old = (
                            old.replace(tzinfo=timezone.utc)
                            if old.tzinfo is None
                            else old.astimezone(timezone.utc)
                        )
                        if old >= observed_at:
                            continue
                    except ValueError:
                        pass
                stamp = observed_at.isoformat(timespec="seconds")
                conn.execute(
                    "UPDATE assets SET last_seen = ?, updated_at = ? WHERE id = ?",
                    (stamp, _now(), before["id"]),
                )
                after = dict(
                    conn.execute(
                        "SELECT * FROM assets WHERE id = ?", (before["id"],)
                    ).fetchone()
                )
                self._audit(
                    conn, "scan_seen", before, after, details=f"Тексеру #{scan_id}"
                )
            self._audit(conn, "scan", details=f"Тексеру #{scan_id}: {source}")
            return scan_id

    def list_scans(self, limit: int = 50) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 10000))
        with self._lock:
            self._ensure_open()
            rows = [
                dict(row)
                for row in self._conn.execute(
                    "SELECT * FROM scans ORDER BY id DESC LIMIT ?", (limit,)
                )
            ]
        for row in rows:
            row["results"] = json.loads(row.pop("results_json"))
            for key in ("matched", "missing", "unknown", "changed"):
                row[key] = row[f"{key}_count"]
        return rows

    def close(self):
        with self._lock:
            if not self._closed:
                self._conn.close()
                self._closed = True

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Create the educational inventory database."
    )
    parser.add_argument("--database", default="data/inventory.db")
    parser.add_argument("--csv", default="data/inventory_sample.csv")
    args = parser.parse_args()
    with Database(args.database) as database:
        database.initialize(seed=True)
        database.export_assets_csv(args.csv)
        print(json.dumps(database.summary(), ensure_ascii=False, indent=2))
