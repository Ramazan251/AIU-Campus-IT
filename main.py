"""AIU Campus IT 3.1.2 entry point. Prefer OPEN_AIU_V3_1_2.bat on Windows."""
from pathlib import Path
import argparse
import importlib.util
import os
import subprocess
import sys
import traceback

ROOT = Path(__file__).resolve().parent


def main():
    parser=argparse.ArgumentParser(description="AIU Campus IT 3.1.2")
    parser.add_argument("--db",type=Path,help="Белгілі SQLite файлын ашу; сақталған PostgreSQL баптауын қолданбайды")
    parser.add_argument("--postgres",action="store_true",help="Тек бапталған PostgreSQL базасын ашу")
    parser.add_argument("--database-browser",action="store_true",help="База кестелерін бөлек оқу терезесінде ашу")
    parser.add_argument("--no-seed",action="store_true")
    args=parser.parse_args()
    try:
        from PySide6.QtWidgets import QApplication,QMessageBox
        from PySide6.QtCore import QLockFile
        from barcode import Code128
        from argon2 import PasswordHasher
        import psycopg, qrcode
    except (ImportError,OSError) as exc:
        local=ROOT/".venv"/("Scripts/python.exe" if os.name=="nt" else "bin/python")
        # VS Code may still launch global Python. Reuse this project's environment.
        if local.is_file() and local.resolve()!=Path(sys.executable).resolve():
            probe=subprocess.run([str(local),"-c","from PySide6.QtWidgets import QApplication; from barcode import Code128; from argon2 import PasswordHasher; import psycopg, qrcode"],capture_output=True)
            if probe.returncode==0:
                return subprocess.call([str(local),str(ROOT/"main.py"),*sys.argv[1:]],cwd=str(ROOT))
        print(f"Жүктелмеген кітапхана: {exc}")
        print(f"Қазір қолданылған Python: {sys.executable}")
        print("Windows: осы буманың OPEN_AIU_V3_1_2.bat файлын ашыңыз.")
        print(f'Немесе: "{sys.executable}" -m pip install -r "{ROOT / "requirements.txt"}"')
        return 1
    app=QApplication(sys.argv[:1]);app.setApplicationName("AIU Campus IT");app.setApplicationVersion("3.1.2")
    app.setOrganizationName("AIU Student Project")
    from inventory_app.i18n import install_language
    languages = install_language(app)
    from inventory_app.style import install_vector_style
    install_vector_style(app)
    if args.database_browser:
        from inventory_app.database_browser_app import run_database_browser
        return run_database_browser(app,ROOT,sqlite_path=args.db,require_postgres=args.postgres)
    from inventory_app.database_config import load_database_config, open_database
    from inventory_app.accounts import AccountService
    from inventory_app.mail_service import MailService
    from inventory_app.account_controller import AccountController
    from inventory_app.mobile_runtime import MobileQrRuntime
    db=None;lock=None;mobile_qr=None
    def log_error(typ,value,tb):
        text="".join(traceback.format_exception(typ,value,tb))
        print(text,file=sys.stderr)
        try:
            (ROOT/"logs").mkdir(exist_ok=True)
            with (ROOT/"logs"/"errors.log").open("a",encoding="utf-8") as f:f.write(text+"\n")
        except OSError:pass
        QMessageBox.warning(None,"Қате туралы мәлімет",f"{value}\n\nТолық мәлімет logs/errors.log файлында.")
    sys.excepthook=log_error
    try:
        config=load_database_config(ROOT,sqlite_path=args.db,require_postgres=args.postgres)
        config.lock_path.parent.mkdir(parents=True,exist_ok=True)
        lock=QLockFile(str(config.lock_path));lock.setStaleLockTime(30000)
        if not lock.tryLock(100):
            from inventory_app.single_instance import activate_existing_instance
            if activate_existing_instance(lock):
                return 0
            QMessageBox.warning(None,"Бағдарлама ашық","Осы базаны пайдаланатын терезе ашық. Алдыңғы бағдарламаны жабыңыз.")
            return 1
        print("AIU Campus IT 3.1.2",flush=True)
        print(f"Project: {ROOT}\nPython: {sys.executable}\nDatabase: {config.display_name}",flush=True)
        db=open_database(config)
        db.initialize(seed=not args.no_seed and config.backend=='sqlite')
        mailer=MailService(ROOT)
        accounts=AccountService(db,mailer)
        mobile_qr=MobileQrRuntime(config,ROOT,language=lambda: languages.code)
        controller=AccountController(app,db,ROOT,accounts,mailer,mobile_qr=mobile_qr)
        controller.show_login()
        return app.exec()
    except Exception:
        log_error(*sys.exc_info());return 1
    finally:
        if mobile_qr is not None:mobile_qr.stop()
        if db is not None:db.close()
        if lock is not None:lock.unlock()


if __name__=="__main__":
    raise SystemExit(main())
