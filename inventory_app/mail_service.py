"""SMTP transport with verified TLS and no silent fake-delivery mode.

Non-secret settings are JSON. On Windows, an opted-in SMTP password is protected
with user-scoped DPAPI; on other systems use the environment or session memory.
Messages are only transmitted after the user explicitly presses Send.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
import json
import os
from pathlib import Path
import re
import smtplib
import ssl
from typing import Iterable

from .accounts import email_address, AccountError


class MailError(AccountError):
    pass


class SecretStore:
    def __init__(self, path):
        self.path = Path(path)
        self.memory = ''

    @staticmethod
    def _dpapi(data: bytes, decrypt: bool = False) -> bytes:
        if os.name != 'nt':
            raise MailError("Құпиясөзді тұрақты сақтау бұл нұсқада Windows-та ғана қолжетімді.")
        class Blob(ctypes.Structure):
            _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_ubyte))]
        buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
        source = Blob(len(data),buffer)
        output = Blob()
        crypt = ctypes.WinDLL('crypt32', use_last_error=True)
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.LocalFree.argtypes = [ctypes.c_void_p]
        kernel.LocalFree.restype = ctypes.c_void_p
        func = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
        # The optional description parameter differs; both are null here.
        func.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                         ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
        func.restype = wintypes.BOOL
        if not func(ctypes.byref(source),None,None,None,None,1,ctypes.byref(output)):
            raise MailError("Windows құпия қоймасын ашу мүмкін болмады. SMTP құпиясөзін қайта енгізіңіз.")
        try:
            return ctypes.string_at(output.pbData,output.cbData)
        finally:
            kernel.LocalFree(ctypes.cast(output.pbData,ctypes.c_void_p))

    def set(self, value: str, persist: bool = False):
        if not isinstance(value,str) or not value or len(value) > 4096:
            raise MailError("SMTP құпиясөзі бос немесе тым ұзын.")
        if persist:
            encrypted = self._dpapi(value.encode('utf-8'))
            self.path.parent.mkdir(parents=True,exist_ok=True)
            tmp = self.path.with_suffix('.tmp')
            tmp.write_bytes(encrypted)
            try: tmp.chmod(0o600)
            except OSError: pass
            tmp.replace(self.path)
        elif self.path.exists():
            self.path.unlink()
        self.memory = value

    def get(self) -> str:
        env = os.environ.get('AIU_SMTP_PASSWORD','')
        if env: return env
        if self.memory: return self.memory
        if self.path.is_file():
            return self._dpapi(self.path.read_bytes(),decrypt=True).decode('utf-8')
        return ''

    def clear(self):
        self.memory = ''
        if self.path.exists(): self.path.unlink()


class MailService:
    DEFAULT = {'host':'','port':465,'security':'SSL','username':'','sender':''}
    MAX_ATTACHMENT = 12 * 1024 * 1024

    def __init__(self, project_dir):
        self.root = Path(project_dir)
        self.path = self.root / 'config' / 'smtp.json'
        self.secrets = SecretStore(self.root/'config'/'smtp_secret.dpapi')

    def config(self) -> dict:
        result = dict(self.DEFAULT)
        if self.path.is_file():
            try:
                saved = json.loads(self.path.read_text(encoding='utf-8'))
                if not isinstance(saved,dict): raise ValueError()
                result.update({key:saved[key] for key in result if key in saved})
            except (OSError,ValueError) as exc:
                raise MailError("config/smtp.json баптау файлы жарамсыз. SMTP баптауын қайта сақтаңыз.") from exc
        for key in result:
            environment = os.environ.get('AIU_SMTP_'+key.upper())
            if environment is not None: result[key] = environment
        return result

    @staticmethod
    def validate(data: dict) -> dict:
        if not isinstance(data,dict): raise MailError("SMTP баптауы дұрыс емес.")
        c = {key:data.get(key,default) for key,default in MailService.DEFAULT.items()}
        host = str(c['host']).strip()
        if not host or len(host) > 253 or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9.:-]*',host):
            raise MailError("SMTP серверінің дұрыс атауын енгізіңіз (URL емес).")
        try:
            port = int(c['port'])
            if isinstance(c['port'],bool) or not 1 <= port <= 65535: raise ValueError()
        except (TypeError,ValueError):
            raise MailError("SMTP порты 1–65535 аралығында болсын.") from None
        if c['security'] not in ('SSL','STARTTLS'):
            raise MailError("Тек SSL немесе STARTTLS қорғалған қосылымы қолданылады.")
        user = str(c['username']).strip()
        if not user or len(user)>254 or any(ord(ch)<32 for ch in user):
            raise MailError("SMTP логинін енгізіңіз.")
        return {'host':host,'port':port,'security':c['security'],'username':user,'sender':email_address(c['sender'])}

    def save(self, data: dict, password: str = '', *, persist: bool = False):
        c = self.validate(data)
        old = self.config()
        changed = any(old[k] != c[k] for k in ('host','username','port','security'))
        if changed and not password and not os.environ.get('AIU_SMTP_PASSWORD'):
            raise MailError("Сервер не логин өзгерген: SMTP құпиясөзін қайта енгізіңіз.")
        if password:
            self.secrets.set(password,persist=persist)
        elif persist and not self.secrets.path.exists() and self.secrets.memory:
            self.secrets.set(self.secrets.memory,persist=True)
        elif not persist and self.secrets.path.exists():
            existing = self.secrets.get()
            if existing: self.secrets.set(existing,persist=False)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(c,ensure_ascii=False,indent=2),encoding='utf-8')
        temp.replace(self.path)
        return c

    def ensure_ready(self) -> tuple[dict,str]:
        try:
            c = self.validate(self.config())
            password = self.secrets.get()
            if not password: raise MailError("SMTP құпиясөзі берілмеген. Әкімші «Профиль → Пошта баптауы» бөлімін ашсын.")
            return c,password
        except AccountError as exc:
            raise MailError(f"Пошта бапталмаған немесе қате: {exc}") from exc

    def send(self, recipient: str, subject: str, body: str,
             attachments: Iterable[tuple[str,bytes,str]] = ()) -> str:
        recipient = email_address(recipient)
        if not isinstance(subject,str) or not subject.strip() or len(subject)>200 or any(ord(c)<32 for c in subject):
            raise MailError("Хат тақырыбы бос емес, бір жолда және 200 таңбадан аспасын.")
        if not isinstance(body,str) or len(body)>100_000:
            raise MailError("Хат мәтіні тым ұзын.")
        c,password = self.ensure_ready()
        msg = EmailMessage()
        msg['From'] = c['sender']
        msg['To'] = recipient
        msg['Subject'] = subject
        msg['Date'] = formatdate(localtime=True)
        msg['Message-ID'] = make_msgid(domain=c['sender'].split('@')[1])
        msg.set_content(body)
        total = 0
        for filename,data,mime in attachments:
            if not isinstance(data,bytes): raise MailError("Тіркеме bytes форматында болуы керек.")
            filename = str(filename)
            if filename != Path(filename).name or any(ord(ch)<32 for ch in filename) or len(filename)>120:
                raise MailError("Тіркеме атауы жарамсыз.")
            total += len(data)
            if total > self.MAX_ATTACHMENT: raise MailError("Тіркемелердің жалпы көлемі 12 МБ-тан аспасын.")
            if mime not in ('application/pdf','text/csv','application/json'):
                raise MailError("PDF, CSV немесе JSON есептерін ғана жіберуге болады.")
            main,sub = mime.split('/',1)
            msg.add_attachment(data,maintype=main,subtype=sub,filename=filename)
        context = ssl.create_default_context()
        accepted = False
        try:
            if c['security'] == 'SSL':
                connection = smtplib.SMTP_SSL(c['host'],c['port'],timeout=20,context=context)
            else:
                connection = smtplib.SMTP(c['host'],c['port'],timeout=20)
            with connection as smtp:
                smtp.ehlo()
                if c['security'] == 'STARTTLS':
                    smtp.starttls(context=context)
                    smtp.ehlo()
                smtp.login(c['username'],password)
                refused = smtp.send_message(msg)
                if refused: raise MailError("SMTP сервері алушыны қабылдамады.")
                accepted = True  # DATA accepted; a later QUIT failure must not trigger a duplicate send.
        except smtplib.SMTPAuthenticationError as exc:
            raise MailError("SMTP логині/құпиясөзі қабылданбады. Провайдер талап етсе, қолданба құпиясөзін пайдаланыңыз.") from exc
        except (ssl.SSLError,smtplib.SMTPNotSupportedError) as exc:
            raise MailError("Қорғалған SMTP қосылымы орнамады. Сертификат пен SSL/STARTTLS баптауын тексеріңіз.") from exc
        except smtplib.SMTPRecipientsRefused as exc:
            raise MailError("SMTP сервері алушы поштасын қабылдамады.") from exc
        except (OSError,smtplib.SMTPException) as exc:
            if accepted:
                return str(msg['Message-ID'])
            raise MailError("Пошта жіберілмеді: сервер/порт, интернет және поштаның SMTP рұқсатын тексеріңіз.") from exc
        return str(msg['Message-ID'])
