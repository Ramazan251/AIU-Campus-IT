"""Copy an old local SQLite database into v3; never edit the source.
Close both versions first. Current target and its media are backed up as a ZIP.
"""
from pathlib import Path
from contextlib import closing
import argparse
import os
import shutil
import sqlite3
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from inventory_app.db import Database
from inventory_app.campus_service import CampusService


def import_previous(source, target=ROOT/"data"/"inventory.db", project_dir=ROOT):
    source=Path(source).expanduser().resolve();target=Path(target).resolve();root=Path(project_dir).resolve()
    if source.is_dir():source=source/"data"/"inventory.db"
    if not source.is_file():raise ValueError("Ескі data/inventory.db файлы табылмады.")
    if source==target:raise ValueError("Ескі және жаңа база бір файл болмауы тиіс.")
    for p in [source,target]:
        if Path(str(p)+".lock").exists():raise ValueError("Бағдарлама ашық болуы мүмкін. Екі нұсқаны да жабыңыз.")
    # Read-only connection prevents accidental creation of a missing source.
    source_conn=sqlite3.connect(source.as_uri()+"?mode=ro",uri=True)
    try:
        if source_conn.execute("PRAGMA integrity_check").fetchone()[0]!="ok":raise ValueError("Ескі база тексеруден өтпеді.")
        fields={r[1] for r in source_conn.execute("PRAGMA table_info(assets)")}
        if not {"id","inventory_no","serial_no","name","location","condition_score"}.issubset(fields):
            raise ValueError("Бұл AIU Campus IT деректер базасы емес.")
        target.parent.mkdir(parents=True,exist_ok=True)
        backup=None
        if target.exists():
            from datetime import datetime
            old=Database(target)
            try:
                backup=root/"data"/"backups"/("before_import_"+datetime.now().strftime("%Y%m%d_%H%M%S")+".zip")
                CampusService(old,root).backup_bundle(backup)
            finally:old.close()
        with tempfile.TemporaryDirectory(dir=target.parent) as td:
            staged=Path(td)/"inventory.db"
            with closing(sqlite3.connect(staged)) as dest:source_conn.backup(dest)
            check=Database(staged)
            try:
                check.initialize(seed=False)
                CampusService(check,root).initialize()
                count=len(check.list_assets())
                check._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            finally:check.close()
            # Imported photo/document filenames are UUIDs. Refuse conflicting bytes.
            old_media=source.parent/"media"
            copies=[]
            if old_media.exists():
                for oldfile in old_media.rglob("*"):
                    if not oldfile.is_file() or oldfile.is_symlink():continue
                    newfile=root/"data"/"media"/oldfile.relative_to(old_media)
                    if newfile.exists() and oldfile.read_bytes()!=newfile.read_bytes():
                        raise ValueError("Фото атаулары қайшы. Ескі база өзгерген жоқ; көшірме data/backups ішінде.")
                    copies.append((oldfile,newfile))
            for oldfile,newfile in copies:
                newfile.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(oldfile,newfile)
            # Connections are closed. Refuse live WAL instead of deleting user data.
            for suffix in ["-wal","-shm"]:
                sidecar=Path(str(target)+suffix)
                if sidecar.exists() and sidecar.stat().st_size:
                    raise ValueError("Жаңа база әлі ашық болуы мүмкін (WAL бар). Бағдарламаны жауып, қайта көріңіз.")
            os.replace(staged,target)
        return {"assets":count,"backup":str(backup) if backup else None,"target":str(target)}
    finally:source_conn.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("--source",type=Path);args=parser.parse_args()
    source=args.source
    if source is None:
        print("Ескі және жаңа бағдарламаны жабыңыз. Ескі папканы немесе inventory.db жолын енгізіңіз.")
        source=Path(input("Ескі жоба/база жолы: ").strip().strip('"').strip("'"))
    try:
        result=import_previous(source)
        print(f"Дайын: {result['assets']} жабдық көшірілді.\nЖаңа база: {result['target']}\nРезерв: {result['backup']}\nЕскі файл өзгерген жоқ.")
    except Exception as exc:
        print(f"Көшіру тоқтатылды: {exc}");sys.exit(1)
