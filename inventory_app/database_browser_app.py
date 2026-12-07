"""Local database viewer using the same OS-protected connection as psql.

This entry point is for the Windows user who owns the saved connection. The
in-application entry point additionally checks the signed-in admin session.
The standalone connection is read-only and never initializes or seeds tables.
"""
from pathlib import Path


def open_readonly_database(root, *, sqlite_path=None, require_postgres=False):
    from .database_config import load_database_config, open_database
    config = load_database_config(root, sqlite_path=sqlite_path,
                                  require_postgres=require_postgres)
    if config.backend == 'sqlite':
        from .db import Database
        if not config.sqlite_path.is_file():
            raise ValueError('База файлы табылмады. Алдымен AIU бағдарламасын іске қосыңыз.')
        return Database(config.sqlite_path, readonly=True)
    db = open_database(config)
    try:
        with db._lock:
            db._raw.execute('SET default_transaction_read_only = on')
            db._raw.execute("SET statement_timeout = '10s'")
            db._raw.execute("SET lock_timeout = '3s'")
        return db
    except Exception:
        db.close()
        raise


def run_database_browser(app, root, *, sqlite_path=None, require_postgres=False):
    from PySide6.QtWidgets import QMessageBox
    from .database_browser_dialog import DatabaseBrowserDialog
    from .themes import stylesheet, saved_theme
    from .premium_widgets import premium_css, icon
    db = None
    try:
        db = open_readonly_database(Path(root), sqlite_path=sqlite_path,
                                    require_postgres=require_postgres)
        theme = saved_theme(db)
        app.setStyleSheet(stylesheet(theme) + premium_css(theme))
        dialog = DatabaseBrowserDialog(db, theme=theme)
        dialog.setWindowIcon(icon('grid', size=48))
        dialog.exec()
        return 0
    except Exception:
        # A connection exception can include local paths or backend parameters.
        QMessageBox.critical(None, 'Деректер базасы ашылмады',
            'База кестелерін жүктеу мүмкін болмады. PostgreSQL баптауын және '
            'сервердің қосылғанын тексеріңіз. AIU бағдарламасындағы '
            '«Жеке профиль → База байланысын тексеру» батырмасын қолдануға болады.')
        return 1
    finally:
        if db is not None:
            db.close()
