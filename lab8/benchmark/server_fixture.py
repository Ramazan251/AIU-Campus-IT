"""Launch the real mobile QR service with an isolated, short-lived database."""
import json
import os
import secrets
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from inventory_app.db import Database
from inventory_app.mobile_qr import MobileQRServer
from inventory_app.mobile_reports import MobileReportStore


def main():
    with tempfile.TemporaryDirectory(prefix="lab8-qr-") as folder, Database(Path(folder) / "campus.db") as db:
        db.initialize(seed=True)
        store = MobileReportStore(db, Path(folder))
        store.campus.initialize()
        store.prepare()
        asset = db.find_asset_by_barcode("AIU-000001")
        server = MobileQRServer(store, secrets.token_bytes(32), "127.0.0.1", 0)
        try:
            server.start()
            print(json.dumps({"url": server.url_for(asset["id"]), "pid": os.getpid()}), flush=True)
            sys.stdin.readline()
        finally:
            server.stop()


if __name__ == "__main__":
    main()
