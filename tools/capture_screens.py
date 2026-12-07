"""Capture actual Qt windows, not design mockups. Run after installing requirements."""
from pathlib import Path
import os,sys,tempfile,sqlite3,shutil
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from inventory_app.db import Database
from inventory_app.style import install_vector_style
from inventory_app.premium_window import PremiumMainWindow

app=QApplication([]);install_vector_style(app)
with tempfile.TemporaryDirectory() as td:
    source=Database(ROOT/"data"/"inventory.db")
    try:source.backup(Path(td)/"capture.db")
    finally:source.close()
    db=Database(Path(td)/"capture.db");db.initialize(seed=False);db.set_setting("motion_enabled",False)
    window=PremiumMainWindow(db,ROOT);window.resize(1480,940);window.show();QTest.qWait(100)
    out=ROOT/"docs"/"v3_screenshots";out.mkdir(exist_ok=True)
    for index,name in [(0,"dashboard"),(8,"service_desk"),(9,"campus_map"),(10,"passport"),(11,"health"),(12,"readiness"),(6,"settings")]:
        window.navigate(index);QTest.qWait(100);app.processEvents();window.grab().save(str(out/(name+".png")))
        print(out/(name+".png"))
    window.close();app.processEvents();db.close()
