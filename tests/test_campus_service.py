"""New v3 functionality, errors, histories and data-preserving upgrade checks."""
from pathlib import Path
from datetime import date,timedelta
from contextlib import closing
import sqlite3,tempfile,unittest,json,zipfile
from inventory_app.db import Database
from inventory_app.campus_service import CampusService,trend_analysis


def asset(number=1,**changes):
    a=dict(inventory_no=f"T-{number}",serial_no=f"SERIAL-{number}",name="Dell OptiPlex",category="ДК",department="IT",
           owner="Тест",location="301-аудитория",status="Қолданыста",purchase_date="2020-01-01",purchase_price=1000,
           replacement_cost=2000,condition_score=85,repairs_12m=0,downtime_hours=0,criticality=3,notes="Тест",last_seen="")
    a.update(changes);return a


class CampusTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.db=Database(self.root/"data"/"inventory.db");self.db.initialize(seed=False)
        self.aid=self.db.add_asset(asset());self.c=CampusService(self.db,self.root);self.c.initialize()
    def tearDown(self):self.db.close();self.temp.cleanup()
    def room(self,required=2):
        r=self.c.rooms()[0];self.c.save_room({**r,"required_seats":required},r["id"]);return self.c.readiness()[0]
    def ticket(self,**changes):
        d=dict(asset_id=self.aid,title="Тест ақауы",description="Тек оқу тексерісі",reporter="Тест",priority="Орташа",blocks_use=True)
        d.update(changes);return self.c.create_ticket(d)

    def test_upgrade_creates_backup(self):self.assertTrue(Path(self.c.migration_backup).is_file())
    def test_upgrade_preserves_assets(self):self.assertEqual(self.db.get_asset(self.aid)["serial_no"],"SERIAL-1")
    def test_upgrade_idempotent(self):
        count=len(self.c.observations(self.aid));self.c.initialize();self.assertEqual(len(self.c.observations(self.aid)),count)
    def test_room_floor_inferred(self):self.assertEqual(self.c.rooms()[0]["floor"],3)
    def test_room_no_target_is_unknown(self):self.assertIsNone(self.c.readiness()[0]["percent"])
    def test_readiness_math(self):
        r=self.room(2);self.assertEqual((r["ready"],r["percent"],r["shortage"]),(1,50.0,1))
    def test_no_computers_not_hundred_percent(self):
        self.db.update_asset(self.aid,asset(category="Монитор"));self.assertEqual(self.room(2)["percent"],0)
    def test_stock_not_ready(self):
        self.db.update_asset(self.aid,asset(status="Қоймада"));self.assertEqual(self.room(2)["ready"],0)
    def test_poor_condition_not_ready(self):
        self.db.update_asset(self.aid,asset(condition_score=59));self.assertEqual(self.room(2)["ready"],0)
    def test_boundary_condition_sixty_ready(self):
        self.db.update_asset(self.aid,asset(condition_score=60));self.assertEqual(self.room(2)["ready"],1)
    def test_ready_percent_capped(self):self.assertEqual(self.room(1)["percent"],100)
    def test_blocking_ticket_changes_readiness(self):
        self.room();self.ticket();self.assertEqual(self.c.readiness()[0]["ready"],0)
    def test_nonblocking_ticket_preserves_readiness(self):
        self.ticket(blocks_use=False);self.assertEqual(self.room()["ready"],1)
    def test_room_ticket_blocks_computers(self):
        self.ticket(asset_id=None,location="301-аудитория");self.assertEqual(self.room()["ready"],0)
    def test_ticket_resolution_restores_readiness(self):
        tid=self.ticket();self.c.update_ticket(tid,status="Аяқталды",resolution="Қосылым түзетілді",assignee="Маман")
        self.assertEqual(self.room()["ready"],1)
    def test_ticket_closed_does_not_fix_bad_condition(self):
        self.db.update_asset(self.aid,asset(condition_score=30));tid=self.ticket();self.c.update_ticket(tid,status="Аяқталды",resolution="Тексерілді",assignee="Маман")
        self.assertEqual(self.room()["ready"],0)
    def test_ticket_requires_resolution(self):
        with self.assertRaises(ValueError):self.c.update_ticket(self.ticket(),status="Аяқталды",assignee="Маман")

    def test_reference_search_is_exact_and_respects_existing_filters(self):
        target = self.ticket()
        reference = f"IT-{target:04d}"
        self.ticket(title=reference)
        self.assertEqual([r["id"] for r in self.c.tickets(f"  {reference.lower()}  ")], [target])
        self.assertEqual(self.c.tickets(reference, status="Аяқталды"), [])
        self.assertEqual(self.c.tickets(reference, asset_id=self.aid + 1), [])
        self.assertEqual(self.c.tickets("IT-9999"), [])

    def test_finishing_requires_the_actual_assignee_and_keeps_an_existing_assignment(self):
        ticket = self.ticket()
        updates = dict(status="Аяқталды", resolution="Кабель ауыстырылды", actor="Әкімші")
        for assignee in (None, "", "   "):
            with self.subTest(assignee=assignee), self.assertRaisesRegex(ValueError, "маманның аты-жөнін"):
                self.c.update_ticket(ticket, assignee=assignee, **updates)
        self.assertEqual(self.c.ticket(ticket)["status"], "Жаңа")
        self.assertEqual(len(self.c.ticket_events(ticket)), 1)
        self.c.claim_ticket(ticket, "Жөндеген маман")
        self.c.update_ticket(ticket, **updates)
        act = self.c.repair_act(ticket)
        self.assertEqual((act["assignee"], act["closed_by"]), ("Жөндеген маман", "Әкімші"))
        with self.assertRaisesRegex(ValueError, "маманның аты-жөнін"):
            self.c.update_ticket(ticket, assignee=" ", **updates)

    def test_old_completed_ticket_with_no_assignee_can_still_open_its_act(self):
        ticket = self.ticket()
        with self.db._transaction() as conn:
            conn.execute("UPDATE service_tickets SET status='Аяқталды',resolution='Жөнделді' WHERE id=?", (ticket,))
        self.assertEqual(self.c.repair_act(ticket)["assignee"], "")
    def test_in_progress_requires_assignee(self):
        with self.assertRaises(ValueError):self.c.update_ticket(self.ticket(),status="Орындалуда")
    def test_ticket_history(self):
        tid=self.ticket();self.c.update_ticket(tid,status="Орындалуда",assignee="Маман")
        self.assertEqual(len(self.c.ticket_events(tid)),2)
    def test_ticket_search_case_insensitive(self):
        self.ticket(title="WiFi ақауы");self.assertEqual(len(self.c.tickets(search="wifi")),1)
    def test_invalid_ticket_asset(self):
        with self.assertRaises(ValueError):self.ticket(asset_id=9999)
    def test_empty_ticket_title(self):
        with self.assertRaises(ValueError):self.ticket(title=" ")
    def test_bad_priority(self):
        with self.assertRaises(ValueError):self.ticket(priority="BOGUS")
    def test_duplicate_room_name(self):
        with self.assertRaises(ValueError):self.c.save_room(dict(name="301-аудитория",building="A"))
    def test_negative_capacity(self):
        with self.assertRaises(ValueError):self.room(-1)
    def test_room_sync_preserves_capacity(self):
        self.room(25);self.c.sync_rooms();self.assertEqual(self.c.rooms()[0]["required_seats"],25)
    def test_room_rename_rejected(self):
        r=self.c.rooms()[0]
        with self.assertRaises(ValueError):self.c.save_room({**r,"name":"404"},r["id"])
    def test_profile_persists(self):
        self.c.save_profile(self.aid,"2027-01-01","Тексерілді");self.assertEqual(self.c.profile(self.aid)["notes"],"Тексерілді")
    def test_bad_warranty_date(self):
        with self.assertRaises(ValueError):self.c.save_profile(self.aid,"2027-99-99")
    def test_path_traversal_denied(self):
        with self.assertRaises(ValueError):self.c.resolve_media("../../secrets.txt")
    def test_file_import_and_document(self):
        path=self.root/"manual.txt";path.write_text("test")
        rel=self.c.attach_document(self.aid,path);self.assertTrue(self.c.resolve_media(rel).is_file())
        self.assertEqual(len(self.c.documents(self.aid)),1)
    def test_executable_denied(self):
        path=self.root/"bad.exe";path.write_bytes(b"MZ")
        with self.assertRaises(ValueError):self.c.import_media(path)
    def test_future_observation_denied(self):
        with self.assertRaises(ValueError):self.c.record_observation(self.aid,(date.today()+timedelta(days=1)).isoformat(),70)
    def test_before_purchase_denied(self):
        with self.assertRaises(ValueError):self.c.record_observation(self.aid,"2019-01-01",70)
    def test_nan_observation_denied(self):
        with self.assertRaises(ValueError):self.c.record_observation(self.aid,date.today().isoformat(),70,downtime=float("nan"))
    def test_observation_replace_explicit(self):
        with self.assertRaises(ValueError):self.c.record_observation(self.aid,date.today().isoformat(),70)
    def test_current_observation_updates_asset_and_audit(self):
        n=len(self.db.asset_history(self.aid));self.c.record_observation(self.aid,date.today().isoformat(),70,2,10,replace=True)
        self.assertEqual(self.db.get_asset(self.aid)["condition_score"],70);self.assertEqual(len(self.db.asset_history(self.aid)),n+1)
    def test_historical_observation_keeps_current_asset(self):
        self.c.record_observation(self.aid,"2021-01-01",98)
        self.assertEqual(self.db.get_asset(self.aid)["condition_score"],85)
    def test_automatic_snapshot_follows_inventory_edit(self):
        self.db.update_asset(self.aid,asset(condition_score=55));self.c.capture_today()
        self.assertEqual(self.c.observations(self.aid)[-1]["condition_score"],55)
    def test_manual_measurement_not_overwritten_by_snapshot(self):
        self.c.record_observation(self.aid,date.today().isoformat(),72,replace=True)
        self.db.update_asset(self.aid,asset(condition_score=55));self.c.capture_today()
        self.assertEqual(self.c.observations(self.aid)[-1]["condition_score"],72)
    def test_invalid_observation_atomic(self):
        n=len(self.c.observations(self.aid))
        with self.assertRaises(ValueError):self.c.record_observation(self.aid,"2021-01-01",200)
        self.assertEqual(len(self.c.observations(self.aid)),n)
    def test_delete_preserves_ticket_snapshot(self):
        tid=self.ticket();self.db.delete_asset(self.aid);t=self.c.ticket(tid)
        self.assertIsNone(t["asset_id"]);self.assertIn("Dell",t["asset_label"])
    def test_deleted_unit_ticket_does_not_block_whole_room(self):
        self.ticket();self.db.delete_asset(self.aid)
        second=self.db.add_asset(asset(2));self.assertEqual(self.room(1)["ready"],1)
    def test_deleted_asset_cascades_profile(self):
        self.c.save_profile(self.aid,notes="n");self.db.delete_asset(self.aid)
        with self.assertRaises(ValueError):self.c.profile(self.aid)
    def test_media_backup_contains_db_and_file(self):
        p=self.root/"note.txt";p.write_text("test");rel=self.c.attach_document(self.aid,p)
        target=self.root/"backup.zip";self.c.backup_bundle(target)
        with zipfile.ZipFile(target) as z:self.assertIn("data/inventory.db",z.namelist());self.assertIn(rel,z.namelist())
    def test_full_backup_rejects_current_database(self):
        with self.assertRaises(ValueError):self.c.backup_bundle(self.db.path)
        self.assertIsNotNone(self.db.get_asset(self.aid))
    def test_ticket_unknown_status_no_write(self):
        tid=self.ticket()
        with self.assertRaises(ValueError):self.c.update_ticket(tid,status="BOGUS")
        self.assertEqual(self.c.ticket(tid)["status"],"Жаңа")
    def test_move_asset_readiness_follows_current_room(self):
        self.room(1);self.ticket();self.db.move_asset(self.aid,"IT","Маман","402-аудитория","Тест")
        self.c.sync_rooms();rows=self.c.readiness();new=next(r for r in rows if r["name"]=="402-аудитория")
        self.assertEqual(new["ready"],0);self.assertEqual(new["tickets"],1)
    def test_update_and_reopen_history(self):
        tid=self.ticket();self.c.update_ticket(tid,status="Аяқталды",resolution="Бітті",assignee="Маман")
        self.c.update_ticket(tid,status="Қаралуда",resolution="Қате қайта шықты")
        self.assertEqual(len(self.c.ticket_events(tid)),3)


class TrendTests(unittest.TestCase):
    def test_few_points_explicitly_unknown(self):self.assertFalse(trend_analysis([])["available"])
    def test_known_linear_slope(self):
        rows=[dict(recorded_on=d,condition_score=s) for d,s in [("2026-01-01",90),("2026-01-11",80),("2026-01-21",70)]]
        r=trend_analysis(rows);self.assertEqual(r["slope_per_day"],-1);self.assertEqual(r["projected_condition"],40)
    def test_less_than_week_unknown(self):
        rows=[dict(recorded_on=f"2026-01-0{i}",condition_score=90-i) for i in [1,2,3]]
        self.assertFalse(trend_analysis(rows)["available"])
    def test_forecast_clipped_at_zero(self):
        rows=[dict(recorded_on=d,condition_score=s) for d,s in [("2026-01-01",95),("2026-01-11",55),("2026-01-21",15)]]
        self.assertEqual(trend_analysis(rows)["projected_condition"],0)
    def test_duplicate_dates_are_not_three_points(self):
        rows=[dict(recorded_on="2026-01-01",condition_score=i) for i in [90,80,70]]
        self.assertFalse(trend_analysis(rows)["available"])


class ImportTests(unittest.TestCase):
    def test_old_database_is_copied_not_modified(self):
        from tools.import_previous import import_previous
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);source=root/"old"/"data"/"inventory.db";target=root/"new"/"data"/"inventory.db"
            db=Database(source);db.initialize(seed=False);db.add_asset(asset());db.close()
            before=source.read_bytes();r=import_previous(source,target,root/"new")
            self.assertEqual(r["assets"],1);self.assertEqual(source.read_bytes(),before)
            with closing(sqlite3.connect(target)) as c:
                self.assertEqual(c.execute("select count(*) from campus_rooms").fetchone()[0],1)
