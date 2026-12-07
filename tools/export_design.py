"""Export actual v3 Qt pages to SVG after requirements are installed.
These are static snapshots of visible windows, not interactive Figma prototypes.
"""
from pathlib import Path
import os,sys,tempfile
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtCore import QSize,QPoint
from PySide6.QtGui import QPainter,QRegion
from PySide6.QtSvg import QSvgGenerator
from PySide6.QtWidgets import QApplication,QWidget
from PySide6.QtTest import QTest
from inventory_app.db import Database
from inventory_app.style import install_vector_style
from inventory_app.premium_window import PremiumMainWindow

app=QApplication([]);install_vector_style(app)
with tempfile.TemporaryDirectory() as td:
    source=Database(ROOT/"data"/"inventory.db")
    try:source.backup(Path(td)/"copy.db")
    finally:source.close()
    db=Database(Path(td)/"copy.db");db.initialize(seed=False);db.set_setting("motion_enabled",False)
    window=PremiumMainWindow(db,ROOT);window.resize(1480,940);window.show();QTest.qWait(120)
    output=ROOT/"design";output.mkdir(exist_ok=True)
    for index,name in [(0,"dashboard_v3"),(8,"service_desk_v3"),(9,"campus_map_v3"),(10,"passport_v3"),(11,"health_v3"),(12,"readiness_v3"),(6,"settings_v3")]:
        window.navigate(index);QTest.qWait(100);app.processEvents()
        generator=QSvgGenerator();generator.setFileName(str(output/(name+".svg")))
        generator.setSize(window.size());generator.setViewBox(window.rect());generator.setTitle("AIU Campus IT 3.0 · "+name)
        painter=QPainter(generator)
        window.render(painter,QPoint(0,0),QRegion(),QWidget.RenderFlag.DrawWindowBackground|QWidget.RenderFlag.DrawChildren)
        painter.end();print(output/(name+".svg"))
    window.close();app.processEvents();db.close()
