"""Explicit demo preparation; NOT called when importing/opening user databases.
Only works with the shipped 18 clearly labelled sample records.
"""
from pathlib import Path
from datetime import date,timedelta
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from inventory_app.db import Database
from inventory_app.campus_service import CampusService

def prepare():
    db=Database(ROOT/"data"/"inventory.db");db.initialize(seed=False)
    try:
        assets=db.list_assets()
        if len(assets)!=18 or not all("үлгі" in a["location"] for a in assets):
            raise ValueError("Бұл құрал тек 18 бастапқы оқу жазбасына арналған. Пайдаланушы деректерін өзгертпеді.")
        service=CampusService(db,ROOT);service.initialize()
        if db.get_setting("v3_demo_prepared",False):return
        for room in service.rooms():
            name=room["name"]
            computers=sum(a["location"]==name and a["category"] in {"ДК","Ноутбук"} and a["status"]!="Есептен шығарылған" for a in assets)
            room.update(building="AIU · Оқу корпусы (сызба)",floor=2 if any(w in name for w in ["сыныбы","зертханасы"]) else 1,
                        required_seats=computers if computers else 0,kind="Компьютер сыныбы" if computers else "Кабинет",
                        contact="Оқу жауаптысы",notes="ОҚУ ҮЛГІСІ. Бөлме мен жоспар нақты университет есебі емес.")
            if "Мультимедиа" in name:room["required_seats"]=2
            service.save_room(room,room["id"])
        examples=[(3,"Принтер қағазды тартпайды","Жоғары","Жаңа"),(11,"Компьютер баяу жұмыс істейді","Жоғары","Орындалуда"),
                  (16,"UPS батареясын тексеру","Орташа","Қаралуда"),(4,"Монитор кабелін ауыстыру","Төмен","Аяқталды")]
        for aid,title,priority,status in examples:
            tid=service.create_ticket(dict(asset_id=aid,title=title,description="ОҚУ ҮЛГІСІ: демонстрациялық өтінім, нақты ақау тіркелімі емес.",reporter="Оқу пайдаланушысы",priority=priority,blocks_use=True))
            if status!="Жаңа":service.update_ticket(tid,status=status,assignee="Оқу IT маманы",priority=priority,resolution="ОҚУ ҮЛГІСІ: жұмыс барысын көрсету" if status!="Аяқталды" else "ОҚУ ҮЛГІСІ: кабель ауыстырылды")
        # Synthetic history is separately marked in storage and in the visible UI.
        for aid,values in [(1,[96,94,92]),(11,[62,52,42]),(3,[62,51,43])]:
            for days,score in zip([60,30,14],values):
                d=(date.today()-timedelta(days=days)).isoformat()
                service.record_observation(aid,d,score,note="ОҚУ ҮЛГІСІ: трендті көрсетуге арналған синтетикалық өлшем.")
                with db._transaction() as conn:conn.execute("UPDATE health_observations SET source='demo' WHERE asset_id=? AND recorded_on=?",(aid,d))
        db.set_setting("v3_demo_prepared",True)
        db._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        print("Prepared labelled sample rooms, 4 tickets and 9 synthetic history points.")
    finally:db.close()

if __name__=="__main__":prepare()
