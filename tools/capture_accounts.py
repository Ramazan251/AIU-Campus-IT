"""Export real Qt screenshots and SVGs on the user's installed computer.

Only uses a temporary demo database. Never reads the user's accounts, inventory,
SMTP secrets or recipients. Does not send any email. No real credentials shipped.
"""
from pathlib import Path
import os,sys,tempfile
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtCore import QPoint
from PySide6.QtGui import QPainter,QRegion
from PySide6.QtSvg import QSvgGenerator
from PySide6.QtWidgets import QApplication,QWidget
from PySide6.QtTest import QTest
from inventory_app.db import Database
from inventory_app.style import install_vector_style
from inventory_app.themes import stylesheet,default_theme
from inventory_app.premium_widgets import premium_css
from inventory_app.accounts import AccountService
from inventory_app.mail_service import MailService
from inventory_app.account_dialogs import AuthDialog
from inventory_app.secure_window import SecureMainWindow


def capture(widget,name):
    widget.show();QTest.qWait(120);app.processEvents()
    png=ROOT/'docs'/'v3_1_2_screenshots'/f'{name}.png';png.parent.mkdir(parents=True,exist_ok=True)
    if not widget.grab().save(str(png)):raise RuntimeError('PNG жазылмады: '+str(png))
    svg=ROOT/'design'/f'{name}_312.svg';svg.parent.mkdir(parents=True,exist_ok=True)
    generator=QSvgGenerator();generator.setFileName(str(svg));generator.setSize(widget.size());generator.setViewBox(widget.rect())
    generator.setTitle('AIU Campus IT 3.1.2 — '+name)
    painter=QPainter(generator)
    widget.render(painter,QPoint(0,0),QRegion(),QWidget.RenderFlag.DrawWindowBackground|QWidget.RenderFlag.DrawChildren)
    painter.end();print(png);print(svg)


if __name__=='__main__':
    app=QApplication([]);app.setQuitOnLastWindowClosed(False);install_vector_style(app)
    app.setStyleSheet(stylesheet(default_theme())+premium_css(default_theme()))
    with tempfile.TemporaryDirectory() as td:
        db=Database(Path(td)/'demo.db');db.initialize();db.set_setting('motion_enabled',False)
        mail=MailService(Path(td));accounts=AccountService(db,mail)
        # Generated demonstration account exists only in this temporary directory.
        import secrets
        pw=secrets.token_urlsafe(24)
        accounts.register('Муса Рамазан','demo@example.kz',pw,pw,'IT қызметі · оқу мысалы')
        login=AuthDialog(accounts,ROOT)
        for i,name in [(0,'login'),(1,'registration'),(2,'password_reset')]:
            login.tabs.setCurrentIndex(i);capture(login,name)
        login.close();login.deleteLater();app.processEvents()
        token=accounts.login('demo@example.kz',pw)
        window=SecureMainWindow(db,ROOT,accounts,token,mail);window.resize(1480,940)
        for i,name in [(0,'dashboard'),(13,'profile'),(14,'history'),(5,'reports'),(6,'theme')]:
            window.navigate(i);capture(window,name)
        window.close();window.deleteLater();app.processEvents();db.close()
    print('Дайын. SVG файлдарын Figma-ға импорттап, ауысуларды өзіңіз байланыстырыңыз.')
