"""Restricted storage operations used by the phone's asset card and issue form."""
from __future__ import annotations

from uuid import uuid4

from .campus_service import CampusService, clean, ensure_mobile_ticket_schema


class MobileReportStore:
    def __init__(self, db, project_dir):
        self.db = db
        self.campus = CampusService(db, project_dir)

    def prepare(self):
        with self.db._transaction() as conn:
            ensure_mobile_ticket_schema(conn, self.db.backend)

    def get_public_asset(self, asset_id):
        with self.db._lock:
            row = self.db._conn.execute(
                "SELECT id, name, inventory_no, location, category FROM assets WHERE id=?",
                (asset_id,),
            ).fetchone()
        return dict(row) if row else None

    def submit_report(self, asset_id, request_id, description, photo=None, *, blocks_use=False):
        """Commit the ticket, first event and the reference to its optional JPEG together."""
        if type(asset_id) is not int or asset_id <= 0:
            raise ValueError("Жабдық табылмады.")
        if not isinstance(request_id, str) or not 1 <= len(request_id) <= 128:
            raise ValueError("Өтінім нөмірі жарамсыз.")
        if not isinstance(description, str) or "\x00" in description or "\x00" in request_id:
            raise ValueError("Сипаттама немесе өтінім нөмірі жарамсыз.")
        description = clean(description, "Сипаттама", 4000)
        if type(blocks_use) is not bool:
            raise ValueError("Жабдық күйі дұрыс емес.")
        if photo is not None and (
            not isinstance(photo, bytes) or len(photo) > 5 * 1024 * 1024
            or not photo.startswith(b"\xff\xd8\xff") or not photo.endswith(b"\xff\xd9")
        ):
            raise ValueError("Фотосурет жарамсыз.")

        target = None
        try:
            with self.db._transaction() as conn:
                existing = conn.execute(
                    "SELECT id FROM service_tickets WHERE asset_id=? AND mobile_request_id=?",
                    (asset_id, request_id),
                ).fetchone()
                if existing:
                    return existing["id"]
                relative_path = ""
                if photo is not None:
                    relative_path = f"data/media/{uuid4().hex}.jpg"
                    destination = self.campus.resolve_media(relative_path)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    with destination.open("xb") as output:
                        target = destination
                        output.write(photo)
                title = " ".join(description.split())
                data = {
                    "asset_id": asset_id,
                    "title": title if len(title) <= 100 else title[:99] + "…",
                    "description": description,
                    "reporter": "Телефон арқылы",
                    "blocks_use": blocks_use,
                }
                return self.campus._insert_ticket(conn, data, mobile_request_id=request_id,
                                                  mobile_photo_path=relative_path)
        except BaseException:
            if target is not None:
                target.unlink(missing_ok=True)
            raise
