"""Small LAN HTTP service for a single equipment QR card and its report form."""
from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import logging
from email.message import Message
from email.parser import BytesHeaderParser
import re
import secrets
import socket
import threading
import time

from .mobile_qr_views import asset_page, message_page, receipt_page


DEFAULT_PORT = 8765
PHOTO_LIMIT = 12 * 1024 * 1024
BODY_LIMIT = PHOTO_LIMIT + 64 * 1024
ASSET_ROUTE = re.compile(r"/a/([1-9][0-9]{0,18})\.([A-Za-z0-9_-]{22})(?:/sent/([1-9][0-9]{0,18})\.([A-Za-z0-9_-]{22}))?")
FORM = re.compile(r"([0-9]{1,12})\.([0-9a-f]{32})\.([A-Za-z0-9_-]{22})")
HEALTH = re.compile(r"/health/([0-9a-f]{32})")


def _sign(secret, value):
    digest = hmac.digest(secret, value.encode("ascii"), hashlib.sha256)
    return base64.urlsafe_b64encode(digest[:16]).rstrip(b"=").decode("ascii")


def asset_path(asset_id: int, secret: bytes) -> str:
    if type(asset_id) is not int or not 0 < asset_id < 2**63:
        raise ValueError("Жабдық нөмірі қате.")
    return f"/a/{asset_id}.{_sign(secret, f'asset:{asset_id}')}"


def _ipv4(host):
    address = ipaddress.IPv4Address(host)
    if address.is_unspecified or address.is_multicast:
        raise ValueError("Компьютердің жергілікті IPv4 мекенжайын таңдаңыз.")
    return str(address)


def verify_instance(host: str, port: int, secret: bytes) -> bool:
    """Identify another local process for this same database without sending a QR link."""
    connection = None
    try:
        host = _ipv4(host)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind((host, 0))
        nonce = secrets.token_hex(16)
        connection = http.client.HTTPConnection(host, port, timeout=1.5)
        connection.request("GET", f"/health/{nonce}")
        response = connection.getresponse()
        expected = _sign(secret, f"instance:{nonce}").encode("ascii")
        return response.status == 200 and hmac.compare_digest(response.read(32), expected)
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        if connection is not None:
            connection.close()


def _form_token(secret, asset_id):
    stamp, nonce = int(time.time()), secrets.token_hex(16)
    return f"{stamp}.{nonce}." + _sign(secret, f"form:{asset_id}:{stamp}:{nonce}")


def _request_id(secret, asset_id, token):
    match = FORM.fullmatch(token)
    if match:
        stamp, nonce, signature = match.groups()
        age = time.time() - int(stamp)
        if -60 <= age <= 7200 and hmac.compare_digest(signature, _sign(secret, f"form:{asset_id}:{stamp}:{nonce}")):
            return nonce
    raise ValueError("Форманың уақыты аяқталды. Өтінімді қайта жіберіңіз.")


def _form_parts(content_type, body):
    media_type = Message()
    media_type["Content-Type"] = content_type
    boundary = media_type.get_boundary() or ""
    if media_type.get_content_type() != "multipart/form-data" or not re.fullmatch(r"[ -~]{1,70}", boundary):
        raise ValueError("Форма деректері оқылмады.")
    marker = b"--" + boundary.encode("ascii")
    if body.endswith(b"\r\n"):
        body = body[:-2]
    closing = b"\r\n" + marker + b"--"
    if not body.startswith(marker + b"\r\n") or not body.endswith(closing):
        raise ValueError("Форма толық жіберілмеді.")
    parts = body[len(marker) + 2:-len(closing)].split(b"\r\n" + marker + b"\r\n", 4)
    if len(parts) > 4:
        raise ValueError("Формада артық өрістер бар.")
    fields = {}
    for part in parts:
        header, sep, data = part.partition(b"\r\n\r\n")
        if not sep or len(header) > 4096:
            raise ValueError("Форма өрісі оқылмады.")
        headers = BytesHeaderParser().parsebytes(header + b"\r\n\r\n")
        name = headers.get_param("name", header="content-disposition")
        if (name not in {"form", "description", "photo", "blocks_use"} or name in fields
                or headers.get_content_disposition() != "form-data" or headers.get("Content-Transfer-Encoding")):
            raise ValueError("Форма өрісі қате.")
        if name == "photo":
            if len(data) > PHOTO_LIMIT:
                raise ValueError("Көлемі 12 МБ дейінгі фотоны таңдаңыз.")
            fields[name] = data
        else:
            if len(data) > 16000:
                raise ValueError("Мәтін тым ұзын.")
            try:
                fields[name] = data.decode("utf-8")
            except UnicodeDecodeError:
                raise ValueError("Мәтіннің кодталуы қате.") from None
    return fields


def _clean_photo(data):
    from PySide6.QtCore import QBuffer, QIODevice, QSize, Qt
    from PySide6.QtGui import QImage, QImageReader, QPainter

    if not data:
        return None
    if data.startswith(b"\xff\xd8\xff"):
        codec = b"JPEG"
    elif data.startswith(b"\x89PNG\r\n\x1a\n"):
        codec = b"PNG"
    else:
        raise ValueError("JPEG немесе PNG форматындағы фотоны таңдаңыз.")
    source = QBuffer()
    source.setData(data)
    source.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(source, codec)
    original = reader.size()
    if not original.isValid() or not 0 < original.width() * original.height() <= 50_000_000:
        raise ValueError("Фото оқылмады немесе өлшемі тым үлкен.")
    if max(original.width(), original.height()) > 1600:
        reader.setScaledSize(original.scaled(QSize(1600, 1600), Qt.AspectRatioMode.KeepAspectRatio))
    reader.setAutoTransform(True)
    image = reader.read()
    if image.isNull():
        raise ValueError("Фото ашылмады. Басқа файлды таңдаңыз.")
    # Copy only pixels so incidental metadata and GPS coordinates are discarded.
    pixels = QImage(image.size(), QImage.Format.Format_RGB32)
    pixels.fill(Qt.GlobalColor.white)
    painter = QPainter(pixels)
    painter.drawImage(0, 0, image)
    painter.end()
    output = QBuffer()
    output.open(QIODevice.OpenModeFlag.WriteOnly)
    if not pixels.save(output, "JPEG", 82):
        raise ValueError("Фото өңделмеді.")
    return bytes(output.data())


class _Listener(ThreadingHTTPServer):
    daemon_threads = False
    allow_reuse_address = False

    def __init__(self, address, service):
        self.service = service
        self.slots = threading.BoundedSemaphore(6)
        self._active = set()
        self._active_lock = threading.Lock()
        super().__init__(address, _Handler)

    def get_request(self):
        request, address = super().get_request()
        request.settimeout(8)
        return request, address

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        with self._active_lock:
            self._active.add(request)
        try:
            super().process_request(request, client_address)
        except BaseException:
            with self._active_lock:
                self._active.discard(request)
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            with self._active_lock:
                self._active.discard(request)
            self.slots.release()

    def server_close(self):
        # A scanner may preconnect and send nothing. Never hold Qt shutdown
        # open for that socket; already-running database transactions can finish.
        with self._active_lock:
            for request in self._active:
                try:
                    request.shutdown(socket.SHUT_RD)
                except OSError:
                    pass
        super().server_close()


class MobileQRServer:
    def __init__(self, store, secret: bytes, host: str, port: int = DEFAULT_PORT, *, on_report=None, language=None):
        if not isinstance(secret, bytes) or len(secret) < 32:
            raise ValueError("QR кілті кемінде 32 байт болуы керек.")
        self.store = store
        self.secret = secret
        self.host = _ipv4(host)
        self.port = port
        self.on_report = on_report
        self.language = language or (lambda: "kk")
        self._listener = None
        self._thread = None

    def start(self):
        if self._listener is None:
            listener = _Listener((self.host, self.port), self)
            self.port = listener.server_port
            self._listener = listener
            self._thread = threading.Thread(target=listener.serve_forever, kwargs={"poll_interval": 0.15},
                                            name="Campus IT QR", daemon=True)
            self._thread.start()
        return self

    def stop(self):
        if self._listener is not None:
            self._listener.shutdown()
            self._listener.server_close()
            self._thread.join()
            self._listener = self._thread = None

    def url_for(self, asset_id: int, host=None) -> str:
        if host is not None and _ipv4(host) != self.host:
            raise ValueError("Мекенжай QR серверіне сәйкес келмейді.")
        return f"http://{self.host}:{self.port}" + asset_path(asset_id, self.secret)


class _Handler(BaseHTTPRequestHandler):
    server_version = "CampusIT"
    sys_version = ""

    def handle(self):
        try:
            super().handle()
        except (ConnectionError, TimeoutError):
            self.close_connection = True

    def log_message(self, format, *args):
        # Capability URLs should not be written to the access log.
        pass

    def do_GET(self):
        self._dispatch()

    def do_HEAD(self):
        self._dispatch()

    def do_POST(self):
        self._dispatch()

    def _response(self, code, body, *, content_type="text/html; charset=utf-8", location=None):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        # Browsers use the document referrer policy to construct the Origin
        # header for a form POST. Preserve it on this origin only.
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        if location:
            self.send_header("Location", location)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _dispatch(self):
        # Take one snapshot so a desktop switch during a request cannot mix languages.
        self.language = self.server.service.language()
        try:
            self._route()
        except (ConnectionError, TimeoutError):
            raise
        except Exception:
            self._response(HTTPStatus.SERVICE_UNAVAILABLE, message_page(
                "Қызмет уақытша қолжетімсіз", "Кейінірек қайталап көріңіз.", language=self.language))

    def _not_found(self):
        self._response(HTTPStatus.NOT_FOUND, message_page(
            "Жабдық табылмады", "Жабдықтағы QR-кодты қайта сканерлеңіз.", language=self.language))

    def _route(self):
        service = self.server.service
        host = f"{service.host}:{service.port}"
        valid_hosts = {host, service.host} if service.port == 80 else {host}
        if self.headers.get("Host") not in valid_hosts:
            return self._not_found()
        health = HEALTH.fullmatch(self.path)
        if health and self.command == "GET":
            proof = _sign(service.secret, f"instance:{health[1]}")
            return self._response(200, proof.encode("ascii"), content_type="text/plain")
        match = ASSET_ROUTE.fullmatch(self.path)
        if not match:
            return self._not_found()
        identifier, signature, ticket, receipt = match.groups()
        aid = int(identifier)
        if aid >= 2**63 or not hmac.compare_digest(signature, _sign(service.secret, f"asset:{aid}")):
            return self._not_found()
        path = asset_path(aid, service.secret)
        if ticket:
            if self.command == "POST" or not hmac.compare_digest(receipt, _sign(service.secret, f"receipt:{aid}:{ticket}")):
                return self._not_found()
            return self._response(200, receipt_page(int(ticket), path, language=self.language))
        asset = service.store.get_public_asset(aid)
        if asset is None:
            return self._not_found()
        if self.command != "POST":
            return self._response(200, asset_page(asset, path, _form_token(service.secret, aid), language=self.language))
        origin = self.headers.get("Origin")
        if origin is not None and origin != "http://" + self.headers["Host"]:
            return self._response(403, message_page("Өтінім расталмады", "QR-кодты қайта сканерлеңіз.", language=self.language))
        length = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]{1,9}", length) or self.headers.get("Transfer-Encoding"):
            return self._response(400, message_page("Өтінім оқылмады", "Форманы қайта ашып көріңіз.", language=self.language))
        if int(length) > BODY_LIMIT:
            return self._response(413, asset_page(asset, path, _form_token(service.secret, aid),
                error="Көлемі 12 МБ дейінгі фотоны таңдаңыз.", language=self.language))
        description = ""
        blocks_use = False
        token = _form_token(service.secret, aid)
        try:
            body = self.rfile.read(int(length))
            if len(body) != int(length):
                raise ValueError("Өтінім толық жіберілмеді.")
            fields = _form_parts(self.headers.get("Content-Type", ""), body)
            description = fields.get("description", "").strip()
            blocks_use = fields.get("blocks_use") == "1"
            nonce = _request_id(service.secret, aid, fields.get("form", ""))
            token = fields["form"]
            if not description or len(description) > 4000:
                raise ValueError("Ақау сипаттамасын 1–4000 таңбамен енгізіңіз.")
            photo = _clean_photo(fields.get("photo"))
            ticket_id = service.store.submit_report(aid, nonce, description, photo, blocks_use=blocks_use)
        except ValueError as error:
            return self._response(422, asset_page(asset, path, token, description, str(error), blocks_use, language=self.language))
        if service.on_report is not None:
            try:
                service.on_report(ticket_id)
            except Exception:
                logging.getLogger(__name__).warning("Mobile ticket saved; desktop notification failed.")
        proof = _sign(service.secret, f"receipt:{aid}:{ticket_id}")
        self._response(303, b"", location=f"{path}/sent/{ticket_id}.{proof}")
