"""Physical-unit barcodes, transactional legacy migration, transfer and scan safety."""

from __future__ import annotations

import copy
import csv
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from inventory_app.db import ASSET_FIELDS, Database, normalize_barcode
from inventory_app.inventory_service import read_scan_csv, reconcile_assets


def asset(number=1, **changes):
    value = {
        "inventory_no": f"UNIT-{number:03d}",
        "name": "Dell OptiPlex 7010",  # Same model intentionally allowed.
        "category": "ДК", "serial_no": f"SERIAL-{number:03d}",
        "department": "Оқу зертханасы", "owner": "Оқу қызметкері",
        "location": "Компьютер сыныбы (үлгі)", "status": "Қолданыста",
        "purchase_date": "2020-01-02", "purchase_price": 300000,
        "replacement_cost": 400000, "condition_score": 75, "repairs_12m": 1,
        "downtime_hours": 3, "criticality": 3, "notes": "Оқу дерегі.", "last_seen": "",
    }
    value.update(changes)
    return value


def legacy_database(path):
    """A genuine schema-v1 fixture, with existing audit, scan and theme data."""
    # sqlite3's transaction context commits/rolls back but does not close.
    # Close the fixture connection before Windows removes its temporary file.
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE assets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                inventory_no TEXT NOT NULL COLLATE NOCASE UNIQUE,
                name TEXT NOT NULL, category TEXT NOT NULL,
                serial_no TEXT NOT NULL COLLATE NOCASE UNIQUE,
                department TEXT NOT NULL, owner TEXT NOT NULL, location TEXT NOT NULL,
                status TEXT NOT NULL, purchase_date TEXT NOT NULL DEFAULT '',
                purchase_price REAL NOT NULL DEFAULT 0,
                replacement_cost REAL NOT NULL DEFAULT 0,
                condition_score INTEGER NOT NULL DEFAULT 100,
                repairs_12m INTEGER NOT NULL DEFAULT 0,
                downtime_hours REAL NOT NULL DEFAULT 0,
                criticality INTEGER NOT NULL DEFAULT 3,
                notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL, last_seen TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL,
                action TEXT NOT NULL, asset_id INTEGER, inventory_no TEXT NOT NULL DEFAULT '',
                asset_name TEXT NOT NULL DEFAULT '', before_json TEXT, after_json TEXT,
                details TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
            CREATE TABLE scans (
                id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL,
                source TEXT NOT NULL, results_json TEXT NOT NULL,
                matched_count INTEGER NOT NULL DEFAULT 0, missing_count INTEGER NOT NULL DEFAULT 0,
                unknown_count INTEGER NOT NULL DEFAULT 0, changed_count INTEGER NOT NULL DEFAULT 0
            );
            PRAGMA user_version=1;
        """)
        for number in (1, 2):
            row = asset(number, created_at="2021-01-01T00:00:00+00:00", updated_at="2025-01-01T00:00:00+00:00")
            fields = list(row)
            db.execute(f"INSERT INTO assets({','.join(fields)}) VALUES({','.join('?' for _ in fields)})", [row[key] for key in fields])
        db.execute("INSERT INTO audit(created_at,action,asset_id,inventory_no,asset_name,after_json,details) VALUES(?,?,?,?,?,?,?)", ("2025-01-01", "add", 1, "UNIT-001", "Dell OptiPlex 7010", json.dumps(asset(1)), "Keep this history"))
        db.execute("INSERT INTO settings VALUES('sample_seeded','true')")
        db.execute("INSERT INTO settings VALUES('theme',?)", (json.dumps({"name": "My saved theme"}),))
        db.execute("INSERT INTO scans(created_at,source,results_json) VALUES('2025-01-01','old.csv','{}')")


def read_rows(path, table):
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY 1")]


class BarcodeMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.path = self.root / "legacy.db"
        legacy_database(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def test_migration_backs_up_and_preserves_every_old_field_and_history(self):
        old = {name: read_rows(self.path, name) for name in ("assets", "audit", "scans", "settings")}
        with Database(self.path) as db:
            db.initialize(seed=True)
            backup = Path(db.migration_backup_path)
            self.assertTrue(backup.is_file())
            self.assertEqual(backup.parent.name, "backups")
            for name in old:
                self.assertEqual(read_rows(backup, name), old[name])
            after = db.list_assets()
            self.assertEqual([row["barcode"] for row in after], ["AIU-000001", "AIU-000002"])
            self.assertEqual([{key: value for key, value in row.items() if key != "barcode"} for row in after], old["assets"])
            self.assertEqual(read_rows(self.path, "audit"), old["audit"])
            self.assertEqual(read_rows(self.path, "scans"), old["scans"])
            self.assertEqual(db.get_setting("theme"), {"name": "My saved theme"})
            self.assertEqual(db.next_barcode(), "AIU-000003")
            self.assertEqual(db._conn.execute("PRAGMA user_version").fetchone()[0], 2)
            db.initialize()
            self.assertEqual([row["barcode"] for row in db.list_assets()], ["AIU-000001", "AIU-000002"])
        with Database(self.path) as db:
            db.initialize()
            self.assertIsNone(db.migration_backup_path)
            self.assertEqual(len(db.list_assets()), 2)
        self.assertEqual(len(list((self.root / "backups").glob("*.db"))), 1)

    def test_mid_migration_failure_rolls_back_column_codes_version_and_counter(self):
        original = Database._migrate_barcodes
        before = {name: read_rows(self.path, name) for name in ("assets", "audit", "scans", "settings")}

        def fail_after_assignment(conn):
            original(conn)
            raise RuntimeError("Injected migration failure")

        with Database(self.path) as db:
            with mock.patch.object(Database, "_migrate_barcodes", side_effect=fail_after_assignment):
                with self.assertRaisesRegex(RuntimeError, "Injected"):
                    db.initialize()
            self.assertTrue(Path(db.migration_backup_path).is_file())
            self.assertNotIn("barcode", {row["name"] for row in db._conn.execute("PRAGMA table_info(assets)")})
            self.assertEqual(db._conn.execute("PRAGMA user_version").fetchone()[0], 1)
        for name in before:
            self.assertEqual(read_rows(self.path, name), before[name])

    def test_backup_failure_prevents_schema_mutation(self):
        with Database(self.path) as db:
            with mock.patch.object(db, "backup", side_effect=PermissionError("Cannot save backup")):
                with self.assertRaises(PermissionError):
                    db.initialize()
            self.assertNotIn("barcode", {row["name"] for row in db._conn.execute("PRAGMA table_info(assets)")})
            self.assertEqual(db._conn.execute("PRAGMA user_version").fetchone()[0], 1)


class BarcodeDatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = Database(self.root / "inventory.db")
        self.db.initialize(seed=False)

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def csv_file(self, rows, name="assets.csv"):
        path = self.root / name
        fields = list(dict.fromkeys(key for row in rows for key in row))
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        return path

    def test_manual_codes_preserve_leading_zeroes_and_same_model_is_allowed(self):
        first = self.db.add_asset(asset(1, barcode=" 00001230 "))
        second = self.db.add_asset(asset(2, barcode=" lab-a/02_x.1 "))
        self.assertEqual(self.db.get_asset(first)["barcode"], "00001230")
        self.assertEqual(self.db.get_asset(second)["barcode"], "LAB-A/02_X.1")
        self.assertEqual(self.db.get_asset(first)["name"], self.db.get_asset(second)["name"])
        self.assertEqual(self.db.find_asset_by_barcode(" lab-a/02_x.1 ")["id"], second)
        self.assertIsNone(self.db.find_asset_by_barcode("LAB-A/02"))
        self.assertEqual([row["id"] for row in self.db.list_assets(search="00001230")], [first])
        self.assertEqual(set(self.db.get_asset(first)), set(ASSET_FIELDS))

    def test_bad_barcode_inputs_are_rejected_without_writing(self):
        for code in ("AB", "A" * 33, "A B", "ＡＢＣ", "ßAB", "КОД-001", "ABC\nDEF", 123, True):
            with self.subTest(code=code), self.assertRaises(ValueError):
                self.db.add_asset(asset(1, barcode=code))
        self.assertEqual(self.db.list_assets(), [])
        self.assertEqual(self.db.audit_log(), [])
        self.assertEqual(normalize_barcode("a.b/_-01"), "A.B/_-01")

    def test_preview_does_not_reserve_and_auto_codes_are_not_reused_after_delete(self):
        settings_before = read_rows(self.db.path, "settings")
        self.assertEqual(self.db.next_barcode(), "AIU-000001")
        self.assertEqual(self.db.next_barcode(), "AIU-000001")
        self.assertEqual(read_rows(self.db.path, "settings"), settings_before)
        first = self.db.add_asset(asset(1))
        self.db.delete_asset(first)
        second = self.db.add_asset(asset(2, barcode=""))
        self.assertEqual(self.db.get_asset(second)["barcode"], "AIU-000002")
        self.db.add_asset(asset(3, barcode="AIU-000010"))
        self.assertEqual(self.db.next_barcode(), "AIU-000011")

    def test_partial_and_blank_updates_keep_code_and_duplicate_edit_rolls_back(self):
        first = self.db.add_asset(asset(1, barcode="000001"))
        second = self.db.add_asset(asset(2, barcode="000002"))
        self.db.update_asset(first, {"location": "Жаңа сынып"})
        self.db.update_asset(first, {"barcode": ""})
        self.assertEqual(self.db.get_asset(first)["barcode"], "000001")
        before = self.db.get_asset(second)
        audit = self.db.audit_log()
        with self.assertRaisesRegex(ValueError, "Штрихкод"):
            self.db.update_asset(second, {"barcode": "000001", "location": "Do not keep"})
        self.assertEqual(self.db.get_asset(second), before)
        self.assertEqual(self.db.audit_log(), audit)

    def test_sqlite_itself_rejects_duplicates_and_invalid_codes(self):
        first = self.db.add_asset(asset(1, barcode="CODE-001"))
        second = self.db.add_asset(asset(2, barcode="CODE-002"))
        for code in ("CODE-001", "code-002", "", "X Y", "КОД", "A" * 33):
            with self.subTest(code=code), self.assertRaises(sqlite3.IntegrityError):
                with closing(sqlite3.connect(self.db.path)) as conn, conn:
                    conn.execute("UPDATE assets SET barcode=? WHERE id=?", (code, second))
        self.assertEqual(self.db.get_asset(first)["barcode"], "CODE-001")
        self.assertEqual(self.db.get_asset(second)["barcode"], "CODE-002")

    def test_old_csv_is_compatible_and_export_retains_zero_prefix(self):
        first = self.db.add_asset(asset(1, barcode="000009"))
        counts = self.db.import_assets_csv(self.csv_file([asset(1, location="Оқу залы"), asset(2)]))
        self.assertEqual(counts["updated"], 1)
        self.assertEqual(counts["added"], 1)
        self.assertEqual(self.db.get_asset(first)["barcode"], "000009")
        output = self.root / "export.csv"
        self.db.export_assets_csv(output)
        with output.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(rows[0]["barcode"], "000009")
        with Database(":memory:") as other:
            other.initialize(seed=False)
            other.import_assets_csv(output)
            self.assertEqual(other.find_asset_by_barcode("000009")["inventory_no"], "UNIT-001")

    def test_csv_duplicate_and_existing_barcode_conflict_roll_back_all_changes(self):
        self.db.add_asset(asset(1, barcode="FIRST-001"))
        self.db.add_asset(asset(2, barcode="SECOND-002"))
        before_assets, before_audit, before_next = self.db.list_assets(), self.db.audit_log(), self.db.next_barcode()
        batches = [
            [asset(3, barcode="DUP-001"), asset(4, barcode="dup-001")],
            [asset(1, location="Do not retain", barcode="AIU-000090"), asset(3, barcode="SECOND-002")],
        ]
        for rows in batches:
            with self.subTest(rows=rows), self.assertRaisesRegex(ValueError, "кері қайтарылды"):
                self.db.import_assets_csv(self.csv_file(rows))
            self.assertEqual(self.db.list_assets(), before_assets)
            self.assertEqual(self.db.audit_log(), before_audit)
            self.assertEqual(self.db.next_barcode(), before_next)

    def test_csv_manual_codes_are_reserved_before_auto_assignments(self):
        self.db.import_assets_csv(self.csv_file([asset(1), asset(2, barcode="AIU-000001")]))
        self.assertEqual(self.db.list_assets()[0]["barcode"], "AIU-000002")
        self.assertEqual(self.db.list_assets()[1]["barcode"], "AIU-000001")
        self.assertEqual(self.db.next_barcode(), "AIU-000003")

    def test_move_is_validated_and_history_contains_before_after_and_reason(self):
        identifier = self.db.add_asset(asset(1))
        before = self.db.get_asset(identifier)
        result = self.db.move_asset(identifier, "Кітапхана", "Жаңа жауапты", "Оқу залы", "Сабақ кестесіне сай ауыстыру")
        self.assertEqual(result["barcode"], before["barcode"])
        event = self.db.asset_history(identifier)[0]
        self.assertEqual(event["action"], "move")
        self.assertEqual(event["before"]["location"], before["location"])
        self.assertEqual(event["after"]["location"], "Оқу залы")
        self.assertEqual(event["details"], "Сабақ кестесіне сай ауыстыру")
        audit = self.db.audit_log()
        for args in (("Кітапхана", "Жаңа жауапты", "Оқу залы", "No actual change"), ("", "Person", "Room", "Reason"), ("Dept", "Person", "Room", "")):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.db.move_asset(identifier, *args)
        self.assertEqual(self.db.audit_log(), audit)
        self.db.delete_asset(identifier)
        self.assertEqual([row["action"] for row in self.db.asset_history(identifier)], ["delete", "move", "add"])


class BarcodeReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.db.initialize(seed=False)
        self.first = self.db.add_asset(asset(1, barcode="0000123"))
        self.second = self.db.add_asset(asset(2, barcode="LAB-002", location="Кітапхана"))
        self.assets = self.db.list_assets()

    def tearDown(self):
        self.db.close()

    def test_barcode_only_csv_aliases_preserve_text_and_validate_lines(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scan.csv"
            path.write_text("штрихкод;орналасуы\n0000123;Компьютер сыныбы (үлгі)\nlab-002;Кітапхана\n", encoding="utf-8-sig")
            rows = read_scan_csv(path)
            self.assertEqual([row["barcode"] for row in rows], ["0000123", "LAB-002"])
            self.assertEqual(len(reconcile_assets(self.assets, rows)["matched"]), 2)
            path.write_text("barcode\nКОД-001\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "2-жолы"):
                read_scan_csv(path)

    def test_duplicate_scans_coalesce_and_preview_has_no_mutations(self):
        observations = [{"barcode": "0000123", "observed_at": "2024-01-01T10:00:00Z"}, {"barcode": "0000123", "observed_at": "2024-01-02T10:00:00Z"}]
        before_assets, before_observations = copy.deepcopy(self.assets), copy.deepcopy(observations)
        before_audit = self.db.audit_log()
        result = reconcile_assets(self.assets, observations)
        self.assertEqual(len(result["matched"]), 1)
        self.assertEqual(result["matched"][0]["observation_count"], 2)
        self.assertEqual(result["summary"]["observed"], 2)
        self.assertEqual(self.assets, before_assets)
        self.assertEqual(observations, before_observations)
        self.assertEqual(self.db.audit_log(), before_audit)
        self.assertEqual(self.db.get_asset(self.first)["last_seen"], "")
        self.db.record_scan("Barcode session", result)
        self.assertEqual(self.db.get_asset(self.first)["last_seen"], "2024-01-02T10:00:00+00:00")
        self.assertEqual(self.db.get_asset(self.second)["last_seen"], "")
        self.assertEqual(self.db.asset_history(self.first)[0]["action"], "scan_seen")

    def test_all_identifier_contradictions_are_conflicts_including_unknown_extra_code(self):
        contradictions = [
            {"barcode": "0000123", "inventory_no": "UNIT-002"},
            {"barcode": "0000123", "serial_no": "SERIAL-002"},
            {"barcode": "0000123", "serial_no": "UNKNOWN-SERIAL"},
            {"barcode": "UNKNOWN-CODE", "inventory_no": "UNIT-001"},
        ]
        for observation in contradictions:
            with self.subTest(observation=observation):
                result = reconcile_assets(self.assets, [observation])
                self.assertEqual(len(result["unknown"]), 1)
                self.assertIn("қайшы", result["unknown"][0]["status"])
                self.assertEqual(result["matched"], [])
                self.assertEqual(result["changed"], [])
                self.assertEqual(len(result["missing"]), 2)

    def test_cross_identifier_duplicate_locations_cannot_trust_the_first_scan(self):
        result = reconcile_assets(self.assets, [{"barcode": "0000123", "location": "A"}, {"serial_no": "SERIAL-001", "location": "B"}])
        self.assertEqual(result["matched"], [])
        self.assertEqual(result["changed"], [])
        self.assertEqual(len(result["unknown"]), 2)
        self.assertTrue(any(row["conflict"] for row in result["duplicates"]))

    def test_consistent_partial_duplicates_merge_location_evidence(self):
        result = reconcile_assets(self.assets, [{"barcode": "0000123"}, {"inventory_no": "UNIT-001", "location": "Жаңа кабинет"}])
        self.assertEqual(len(result["changed"]), 1)
        self.assertEqual(result["matched"], [])
        self.assertEqual(result["changed"][0]["observed_location"], "Жаңа кабинет")
        self.assertEqual(result["changed"][0]["observation_count"], 2)

    def test_stale_barcode_or_serial_snapshot_cannot_stamp_reassigned_identity(self):
        for change in ({"barcode": "RELABELED-001"}, {"serial_no": "REPLACED-SERIAL"}):
            with self.subTest(change=change):
                snapshot = self.db.list_assets()
                before = self.db.get_asset(self.first)
                result = reconcile_assets(snapshot, [{"barcode": before["barcode"]}])
                self.db.update_asset(self.first, change)
                self.db.record_scan("Stale preview", result)
                self.assertEqual(self.db.get_asset(self.first)["last_seen"], "")


if __name__ == "__main__":
    unittest.main()
