"""Real HTTP requests against a loopback listener; no production data is used."""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
import re
import threading
import unittest

from inventory_app.mobile_qr import MobileQRServer, PHOTO_LIMIT, verify_instance


class MemoryReports:
    def __init__(self):
        self.lock = threading.Lock()
        self.records = {}

    def get_public_asset(self, asset_id):
        if asset_id == 41:
            return dict(id=41, name="Ноутбук <сынақ>", location="305", inventory_no="INV-41", category="Ноутбук")

    def submit_report(self, asset_id, request_id, description, photo=None, *, blocks_use=False):
        with self.lock:
            self.records.setdefault(request_id, (asset_id, description, photo, blocks_use))
        return 12


class MobileQRHttpTests(unittest.TestCase):
    def setUp(self):
        self.store = MemoryReports()
        self.secret = b"test-only" * 4
        self.notices = []
        self.language = "kk"
        self.server = MobileQRServer(self.store, self.secret, "127.0.0.1", 0,
                                     on_report=self.notices.append, language=lambda: self.language).start()
        self.addCleanup(self.server.stop)
        self.path = self.server.url_for(41).split(str(self.server.port), 1)[1]

    def call(self, method, path, body=None, headers=None):
        conn = HTTPConnection(self.server.host, self.server.port, timeout=4)
        try:
            conn.request(method, path, body, headers or {})
            response = conn.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            conn.close()

    def form(self):
        code, _, page = self.call("GET", self.path)
        self.assertEqual(200, code)
        return re.search(rb'name="form" value="([^"]+)"', page)[1].decode("ascii")

    def post(self, token, photo=None, *, origin=None, unavailable=False, description="Экран қосылмайды."):
        values = {"form": token, "description": description}
        if unavailable:
            values["blocks_use"] = "1"
        parts = [f'Content-Disposition: form-data; name="{name}"\r\n\r\n{value}'.encode()
                 for name, value in values.items()]
        if photo is not None:
            parts.append(b'Content-Disposition: form-data; name="photo"; filename="image.png"\r\nContent-Type: image/png\r\n\r\n' + photo)
        marker = b"--DemoTestBoundary"
        body = marker + b"\r\n" + (b"\r\n" + marker + b"\r\n").join(parts) + b"\r\n" + marker + b"--\r\n"
        headers = {"Content-Type": "multipart/form-data; boundary=DemoTestBoundary"}
        if origin is not None:
            headers["Origin"] = origin
        return self.call("POST", self.path, body, headers)

    def test_scanning_loads_one_scoped_card_and_checks_local_instance(self):
        code, headers, body = self.call("GET", self.path)
        self.assertEqual(200, code)
        self.assertIn("Ноутбук &lt;сынақ&gt;", body.decode())
        self.assertEqual("no-store", headers["Cache-Control"])
        self.assertEqual("same-origin", headers["Referrer-Policy"])
        self.assertTrue(verify_instance("127.0.0.1", self.server.port, self.secret))
        self.assertFalse(verify_instance("127.0.0.1", self.server.port, b"wrong"*8))
        for path in ("/", "/assets", self.server.url_for(42).split(str(self.server.port),1)[1], self.path.replace("/41.", "/42.")):
            self.assertEqual(404, self.call("GET", path)[0])
        self.assertEqual(404, self.call("GET", self.path, headers={"Host":"unrelated.invalid"})[0])

    def test_post_receipt_and_concurrent_retry_use_one_request_id(self):
        token = self.form()
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(lambda _: self.post(token, unavailable=True), range(2)))
        self.assertEqual([303, 303], [reply[0] for reply in replies])
        self.assertEqual(replies[0][1]["Location"], replies[1][1]["Location"])
        location = replies[0][1]["Location"]
        self.assertIn(b"IT-0012", self.call("GET", location)[2])
        self.assertEqual(404, self.call("GET", location.replace("/sent/12.", "/sent/13."))[0])
        self.assertEqual([(41, "Экран қосылмайды.", None, True)], list(self.store.records.values()))
        self.assertEqual([12, 12], self.notices)

    def test_open_qr_link_follows_desktop_language_and_preserves_report_text(self):
        token = self.form()
        for language, heading in (("ru", "Сообщить о неисправности"), ("en", "Report an issue"),
                                  ("kk", "Ақау туралы хабарлау")):
            self.language = language
            code, _, page = self.call("GET", self.path)
            self.assertEqual(code, 200)
            self.assertIn(f'lang="{language}"', page.decode())
            self.assertIn(heading, page.decode())
            self.assertIn("Ноутбук &lt;сынақ&gt;", page.decode())

        self.language = "en"
        status, _, page = self.post(token, description="")
        self.assertEqual(422, status)
        self.assertIn("Describe the issue in 1–4000 characters.", page.decode())
        text = "Ақау туралы хабарлау"
        status, headers, _ = self.post(token, description=text)
        self.assertEqual(303, status)
        self.assertEqual([(41, text, None, False)], list(self.store.records.values()))
        location = headers["Location"]
        self.assertIn("Report received", self.call("GET", location)[2].decode())
        self.language = "ru"
        self.assertIn("Заявка принята", self.call("GET", location)[2].decode())

    def test_image_is_decoded_and_saved_as_jpeg(self):
        from PySide6.QtCore import QBuffer, QIODevice, Qt
        from PySide6.QtGui import QImage
        image = QImage(32, 48, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.darkCyan)
        image.setText("unneeded metadata", "demo GPS info")
        target = QBuffer()
        target.open(QIODevice.OpenModeFlag.WriteOnly)
        self.assertTrue(image.save(target, "PNG"))
        status, _, _ = self.post(self.form(), bytes(target.data()))
        self.assertEqual(303, status)
        _, _, data, blocks = next(iter(self.store.records.values()))
        self.assertFalse(blocks)
        self.assertTrue(data.startswith(b"\xff\xd8\xff"))
        decoded = QImage.fromData(data)
        self.assertEqual((32, 48), (decoded.width(), decoded.height()))
        self.assertEqual([], decoded.textKeys())

    def test_bad_media_cross_origin_and_unissued_form_never_create_tickets(self):
        token = self.form()
        self.assertEqual(422, self.post(token, b"not an image")[0])
        self.assertEqual(422, self.post(token, b"\x89PNG\r\n\x1a\ncorrupt")[0])
        self.assertEqual(422, self.post("invalid")[0])
        self.assertEqual(403, self.post(token, origin="http://unrelated.invalid")[0])
        self.assertEqual(413, self.call("POST", self.path, b"", {"Content-Length": str(PHOTO_LIMIT+100000)})[0])
        self.assertFalse(self.store.records)


if __name__ == "__main__":
    unittest.main()
