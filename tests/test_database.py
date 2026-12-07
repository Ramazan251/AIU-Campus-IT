"""Behavioral tests for persistence, rollback, reconciliation and local discovery.

Run from the project folder: python -m unittest discover -s tests -v
"""

from __future__ import annotations

import copy
import csv
import importlib.util
import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from inventory_app.db import ASSET_FIELDS, Database
from inventory_app.inventory_service import read_scan_csv, reconcile_assets


def asset_data(**changes):
    result = {
        "inventory_no": "TEST-001",
        "name": "Оқу ноутбугі",
        "category": "Ноутбук",
        "serial_no": "SERIAL-001",
        "department": "IT бөлімі",
        "owner": "Рамазан Муса",
        "location": "301-кабинет",
        "status": "Қолданыста",
        "purchase_date": "2020-02-29",
        "purchase_price": 350000,
        "replacement_cost": 475000,
        "condition_score": 76,
        "repairs_12m": 2,
        "downtime_hours": 8.5,
        "criticality": 4,
        "notes": "Оқу дерегі.",
    }
    result.update(changes)
    return result


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = Database(self.root / "inventory.db")
        self.db.initialize(seed=False)

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def csv_file(self, rows, name="import.csv", fields=None):
        path = self.root / name
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields or list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        return path

    def test_crud_normalizes_identifiers_and_keeps_before_after_audit(self):
        asset_id = self.db.add_asset(
            asset_data(inventory_no=" test-001 ", serial_no=" serial-001 ")
        )
        stored = self.db.get_asset(asset_id)
        self.assertEqual(set(stored), set(ASSET_FIELDS))
        self.assertEqual(stored["inventory_no"], "TEST-001")
        self.assertEqual(stored["serial_no"], "SERIAL-001")
        created_at = stored["created_at"]
        self.db.update_asset(
            asset_id, {"location": "402-зертхана", "condition_score": 63}
        )
        updated = self.db.get_asset(asset_id)
        self.assertEqual(updated["name"], "Оқу ноутбугі")
        self.assertEqual(updated["created_at"], created_at)
        log = self.db.audit_log()[0]
        self.assertEqual(log["action"], "update")
        self.assertEqual(log["before"]["location"], "301-кабинет")
        self.assertEqual(log["after"]["location"], "402-зертхана")
        self.assertEqual(json.loads(log["after_json"])["condition_score"], 63)
        self.db.delete_asset(asset_id)
        self.assertIsNone(self.db.get_asset(asset_id))
        self.assertEqual(self.db.audit_log()[0]["before"]["inventory_no"], "TEST-001")
        self.assertIsNone(self.db.audit_log()[0]["after"])

    def test_uniqueness_is_normalized_and_failure_rolls_back(self):
        first = self.db.add_asset(asset_data())
        for duplicate in (
            asset_data(inventory_no="test-001", serial_no="OTHER"),
            asset_data(inventory_no="ＴＥＳＴ-００１", serial_no="OTHER"),
            asset_data(inventory_no="OTHER", serial_no="serial-001"),
        ):
            with self.subTest(duplicate=duplicate), self.assertRaises(ValueError):
                self.db.add_asset(duplicate)
        second = self.db.add_asset(
            asset_data(inventory_no="TEST-002", serial_no="SERIAL-002")
        )
        before_audit = len(self.db.audit_log())
        with self.assertRaises(ValueError):
            self.db.update_asset(second, {"serial_no": "SERIAL-001"})
        self.assertEqual(self.db.get_asset(second)["serial_no"], "SERIAL-002")
        self.assertEqual(len(self.db.audit_log()), before_audit)
        self.assertEqual(self.db.summary()["total"], 2)

    def test_validation_rejects_bad_cost_dates_ranges_and_required_fields(self):
        invalids = [
            {"purchase_price": -1},
            {"purchase_price": float("nan")},
            {"replacement_cost": float("inf")},
            {"purchase_price": True},
            {"purchase_date": "2020-2-29"},
            {"purchase_date": "2023-02-29"},
            {"purchase_date": (date.today() + timedelta(days=1)).isoformat()},
            {"condition_score": 101},
            {"condition_score": 1.5},
            {"repairs_12m": -1},
            {"repairs_12m": 101},
            {"downtime_hours": 8761},
            {"criticality": 0},
            {"criticality": 6},
            {"category": "Телефон"},
            {"status": "Жоғалған"},
            {"name": "  "},
            {"owner": None},
            {"inventory_no": ""},
            {"serial_no": ""},
        ]
        for invalid in invalids:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.db.add_asset(asset_data(**invalid))
        self.assertEqual(self.db.summary()["total"], 0)
        self.assertEqual(self.db.audit_log(), [])

    def test_unicode_search_and_sql_metacharacters_are_literal(self):
        asset_id = self.db.add_asset(asset_data())
        self.db.add_asset(
            asset_data(
                inventory_no="TEST-002",
                serial_no="S-002",
                category="Монитор",
                name="Dell Monitor",
            )
        )
        self.assertEqual(len(self.db.list_assets(search="оқу НОУТБУГІ")), 1)
        self.assertEqual(
            len(self.db.list_assets(category="Монитор", status="Қолданыста")), 1
        )
        self.assertEqual(self.db.list_assets(search="' OR 1=1 --"), [])
        self.assertIsNone(self.db.get_asset("1 OR 1=1"))
        self.assertEqual(self.db.get_asset(asset_id)["name"], "Оқу ноутбугі")

    def test_import_rolls_back_earlier_update_insert_and_audit_on_bad_row(self):
        asset_id = self.db.add_asset(asset_data())
        before_audit = len(self.db.audit_log())
        rows = [
            asset_data(location="Changed room"),
            asset_data(inventory_no="TEST-002", serial_no="S-002"),
            asset_data(
                inventory_no="TEST-003", serial_no="S-003", replacement_cost="nan"
            ),
        ]
        with self.assertRaisesRegex(ValueError, "кері қайтарылды"):
            self.db.import_assets_csv(self.csv_file(rows))
        self.assertEqual(self.db.get_asset(asset_id)["location"], "301-кабинет")
        self.assertEqual(self.db.summary()["total"], 1)
        self.assertEqual(len(self.db.audit_log()), before_audit)

    def test_import_upserts_and_export_round_trips_excel_bom(self):
        asset_id = self.db.add_asset(asset_data())
        rows = [
            asset_data(location="New room"),
            asset_data(inventory_no="TEST-002", serial_no="S-002"),
        ]
        counts = self.db.import_assets_csv(self.csv_file(rows))
        self.assertEqual(counts, {"added": 1, "updated": 1, "skipped": 0, "total": 2})
        self.assertEqual(self.db.get_asset(asset_id)["location"], "New room")
        output = self.root / "export.csv"
        self.db.export_assets_csv(output)
        self.assertTrue(output.read_bytes().startswith(b"\xef\xbb\xbf"))
        with Database(":memory:") as other:
            other.initialize(seed=False)
            self.assertEqual(other.import_assets_csv(output)["added"], 2)
            self.assertEqual(other.list_assets()[0]["owner"], "Рамазан Муса")
            self.assertEqual(other.summary()["total_value"], 700000)

    def test_import_rejects_duplicate_rows_atomically(self):
        rows = [asset_data(), asset_data(inventory_no="test-001", serial_no="S-002")]
        with self.assertRaises(ValueError):
            self.db.import_assets_csv(self.csv_file(rows))
        self.assertEqual(self.db.list_assets(), [])
        self.assertEqual(self.db.audit_log(), [])

    def test_settings_roundtrip_types_and_backup_contains_committed_wal_data(self):
        asset_id = self.db.add_asset(asset_data())
        theme = {
            "name": "office",
            "colors": ["#426378", "#E4E8E9"],
            "enabled": True,
            "size": 12,
        }
        self.db.set_setting("theme", theme)
        self.assertEqual(self.db.get_setting("theme"), theme)
        self.assertEqual(self.db.get_setting("absent", "fallback"), "fallback")
        backup_path = self.db.backup(self.root / "backup.db")
        with Database(backup_path) as backup:
            backup.initialize(seed=False)
            self.assertEqual(backup.get_asset(asset_id)["name"], "Оқу ноутбугі")
            self.assertEqual(backup.get_setting("theme"), theme)
            self.assertEqual(len(backup.audit_log()), 1)
        with self.assertRaises(ValueError):
            self.db.backup(self.db.path)

    def test_seed_is_persistent_and_does_not_restore_intentionally_empty_registry(self):
        self.db.initialize(seed=True)
        self.assertEqual(self.db.summary()["total"], 18)
        self.db.initialize(seed=True)
        self.assertEqual(self.db.summary()["total"], 18)
        for asset in self.db.list_assets():
            self.db.delete_asset(asset["id"])
        self.db.close()
        self.db = Database(self.root / "inventory.db")
        self.db.initialize(seed=True)
        self.assertEqual(self.db.summary()["total"], 0)
        self.assertTrue(self.db.get_setting("sample_seeded"))

    def test_existing_imported_registry_never_gets_demo_rows_after_deletion(self):
        asset_id = self.db.add_asset(asset_data())
        self.db.initialize(seed=True)
        self.assertEqual(self.db.summary()["total"], 1)
        self.db.delete_asset(asset_id)
        self.db.initialize(seed=True)
        self.assertEqual(self.db.summary()["total"], 0)

    def test_scan_records_counts_and_only_positive_known_assets_last_seen(self):
        first = self.db.add_asset(asset_data())
        second = self.db.add_asset(
            asset_data(inventory_no="TEST-002", serial_no="S-002")
        )
        results = reconcile_assets(
            self.db.list_assets(),
            [
                {
                    "inventory_no": "TEST-001",
                    "serial_no": "SERIAL-001",
                    "location": "Elsewhere",
                    "observed_at": "2023-01-01T12:00:00Z",
                },
                {
                    "inventory_no": "NOT-REGISTERED",
                    "serial_no": "UNKNOWN",
                    "name": "Other device",
                },
            ],
        )
        scan_id = self.db.record_scan("sample.csv", results)
        scans = self.db.list_scans()
        self.assertEqual(scans[0]["id"], scan_id)
        self.assertEqual(scans[0]["changed"], 1)
        self.assertEqual(scans[0]["missing"], 1)
        self.assertEqual(scans[0]["unknown"], 1)
        self.assertEqual(scans[0]["results"]["summary"]["observed"], 2)
        self.assertEqual(
            self.db.get_asset(first)["last_seen"], "2023-01-01T12:00:00+00:00"
        )
        self.assertEqual(self.db.get_asset(first)["location"], "301-кабинет")
        self.assertEqual(self.db.get_asset(second)["last_seen"], "")
        self.assertEqual(self.db.get_asset(second)["status"], "Қолданыста")
        results["changed"][0]["observed_at"] = "2022-01-01T00:00:00Z"
        self.db.record_scan("older.csv", results)
        self.assertEqual(
            self.db.get_asset(first)["last_seen"], "2023-01-01T12:00:00+00:00"
        )

    def test_invalid_scan_rolls_back_record_and_close_is_idempotent(self):
        with self.assertRaises(ValueError):
            self.db.record_scan(
                "bad.csv",
                {"matched": ["bad row"], "missing": [], "unknown": [], "changed": []},
            )
        self.assertEqual(self.db.list_scans(), [])
        self.db.close()
        self.db.close()
        with self.assertRaises(RuntimeError):
            self.db.list_assets()


class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.assets = [
            dict(asset_data(), id=1),
            dict(
                asset_data(
                    inventory_no="TEST-002",
                    serial_no="SERIAL-002",
                    location="204-кабинет",
                ),
                id=2,
            ),
        ]

    def test_matching_by_serial_location_change_unknown_and_input_immutability(self):
        observations = [
            {"serial_no": "serial-001", "location": "301-кабинет"},
            {
                "inventory_no": "test-002",
                "serial_no": "SERIAL-002",
                "location": "Қойма",
            },
            {"inventory_no": "NEW", "serial_no": "NEW-S", "name": "New device"},
        ]
        original_assets, original_observations = copy.deepcopy(
            self.assets
        ), copy.deepcopy(observations)
        results = reconcile_assets(self.assets, observations)
        self.assertEqual(
            [len(results[key]) for key in ("matched", "changed", "unknown", "missing")],
            [1, 1, 1, 0],
        )
        self.assertEqual(results["changed"][0]["changes"][0]["field"], "location")
        self.assertEqual(self.assets, original_assets)
        self.assertEqual(observations, original_observations)

    def test_conflicting_identifiers_are_not_silently_matched(self):
        results = reconcile_assets(
            self.assets, [{"inventory_no": "TEST-001", "serial_no": "SERIAL-002"}]
        )
        self.assertEqual(len(results["unknown"]), 1)
        self.assertEqual(len(results["matched"]), 0)
        self.assertEqual(len(results["missing"]), 2)
        self.assertIn("қайшы", results["unknown"][0]["status"])

    def test_identical_duplicates_coalesce_and_conflicting_duplicates_are_flagged(self):
        same = {
            "inventory_no": "TEST-001",
            "serial_no": "SERIAL-001",
            "location": "301-кабинет",
        }
        results = reconcile_assets(self.assets, [same, dict(same)])
        self.assertEqual(len(results["matched"]), 1)
        self.assertTrue(results["warnings"])
        conflict = reconcile_assets(self.assets, [same, dict(same, location="Қойма")])
        self.assertEqual(len(conflict["matched"]), 0)
        self.assertEqual(len(conflict["unknown"]), 2)
        self.assertTrue(any(group["conflict"] for group in conflict["duplicates"]))

    def test_unobserved_is_not_physical_loss_and_retired_is_excluded(self):
        self.assets.append(
            dict(
                asset_data(
                    inventory_no="OLD", serial_no="OLD-S", status="Есептен шығарылған"
                ),
                id=3,
            )
        )
        results = reconcile_assets(self.assets, [])
        self.assertEqual(results["summary"]["expected"], 2)
        self.assertEqual(len(results["missing"]), 2)
        self.assertEqual(results["missing"][0]["status"], "Бақыланбады")
        self.assertIn("өшірулі", results["missing"][0]["details"])
        self.assertIn("жоғалу дәлелі емес", results["missing"][0]["details"])

    def test_read_scan_accepts_semicolons_aliases_and_header_only(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "scan.csv"
            path.write_text(
                "инвентарлық нөмір;сериялық нөмір;орналасуы\n test-001 ;serial-001;301-кабинет\n",
                encoding="utf-8-sig",
            )
            result = read_scan_csv(path)
            self.assertEqual(result[0]["inventory_no"], "TEST-001")
            self.assertEqual(result[0]["serial_no"], "SERIAL-001")
            path.write_text("inventory_no,serial_no,name\n", encoding="utf-8")
            self.assertEqual(read_scan_csv(path), [])
            path.write_text(
                "inventory_no,serial_no,name\n,,Empty identity\n", encoding="utf-8"
            )
            with self.assertRaises(ValueError):
                read_scan_csv(path)


class CollectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parents[1] / "tools" / "collect_device.py"
        spec = importlib.util.spec_from_file_location("inventory_collector", path)
        cls.collector = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.collector)

    def test_non_windows_is_explicit_local_hostname_fallback(self):
        with mock.patch.object(
            self.collector.platform, "system", return_value="Linux"
        ), mock.patch.object(
            self.collector.socket, "gethostname", return_value="lab-pc"
        ), mock.patch.object(
            self.collector.subprocess, "run"
        ) as process:
            row, warnings = self.collector.collect_local_device(
                "INV-TEST", "301-кабинет"
            )
        process.assert_not_called()
        self.assertEqual(row["serial_no"], "HOST-LAB-PC")
        self.assertEqual(row["identifier_source"], "hostname-fallback")
        self.assertEqual(row["source"], "local-computer")
        self.assertTrue(warnings)

    def test_windows_uses_local_cim_without_admin_or_network_targets(self):
        output = json.dumps(
            {
                "serial_no": " ab123 ",
                "manufacturer": "Lenovo",
                "model": "ThinkPad",
                "os": "Windows 11",
            }
        )
        with mock.patch.object(
            self.collector.platform, "system", return_value="Windows"
        ), mock.patch.object(
            self.collector.subprocess,
            "run",
            return_value=SimpleNamespace(returncode=0, stdout=output),
        ) as process:
            row, warnings = self.collector.collect_local_device(
                "INV-TEST", "301-кабинет"
            )
        self.assertEqual(row["serial_no"], "AB123")
        self.assertEqual(row["identifier_source"], "local-bios-serial")
        args = process.call_args.args[0]
        self.assertIn("Get-CimInstance", args[-1])
        self.assertNotIn("-ComputerName", args[-1])
        self.assertNotIn("RunAs", args[-1])
        self.assertFalse(process.call_args.kwargs.get("shell", False))
        self.assertEqual(warnings, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
