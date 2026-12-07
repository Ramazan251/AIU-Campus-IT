"""Searchable local activity and immutable analysis snapshots (not live replays)."""
from __future__ import annotations
from datetime import date
import hashlib
import csv
import json
from .accounts import AccountError, stamp


class HistoryService:
    def __init__(self, db, accounts):
        self.db, self.accounts = db, accounts
        if getattr(db, 'backend', 'sqlite') == 'postgresql':
            return
        with db._transaction() as conn:
            conn.execute('''CREATE TABLE IF NOT EXISTS analysis_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES app_users(id),
                happened_at TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL,
                input_json TEXT NOT NULL, result_json TEXT NOT NULL, input_sha256 TEXT NOT NULL)''')
            conn.execute('''CREATE TABLE IF NOT EXISTS email_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES app_users(id),
                happened_at TEXT NOT NULL, recipient TEXT NOT NULL, subject TEXT NOT NULL,
                attachment_name TEXT NOT NULL, status TEXT NOT NULL, details TEXT NOT NULL DEFAULT '')''')

    def save_analysis(self, token, kind, title, inputs, results) -> int:
        user = self.accounts.require(token)
        if kind not in ('ЖИ','TOPSIS'): raise AccountError("Талдау түрі жарамсыз.")
        input_json = json.dumps(inputs,ensure_ascii=False,sort_keys=True,allow_nan=False)
        result_json = json.dumps(results,ensure_ascii=False,allow_nan=False)
        if len(input_json)+len(result_json)>20_000_000: raise AccountError("Талдау мұрағаты тым үлкен.")
        digest = hashlib.sha256(input_json.encode('utf-8')).hexdigest()
        with self.db._transaction() as conn:
            self.accounts.require(token)
            return conn.execute('''INSERT INTO analysis_history(user_id,happened_at,kind,title,input_json,result_json,input_sha256)
                VALUES (?,?,?,?,?,?,?)''',(user['id'],stamp(self.accounts.clock()),kind,str(title)[:250],input_json,result_json,digest)).lastrowid

    def record_email(self, token, recipient, subject, attachment_name, status, details=''):
        user = self.accounts.require(token)
        with self.db._transaction() as conn:
            self.accounts.require(token)
            conn.execute('''INSERT INTO email_history(user_id,happened_at,recipient,subject,attachment_name,status,details)
                VALUES (?,?,?,?,?,?,?)''',(user['id'],stamp(self.accounts.clock()),recipient,subject,attachment_name,status,details))

    def analysis(self, token, ident):
        user = self.accounts.require(token)
        with self.db._lock:
            row = self.db._conn.execute('SELECT * FROM analysis_history WHERE id=?',(ident,)).fetchone()
        if not row or (row['user_id'] != user['id'] and not user['is_admin']):
            raise AccountError("Бұл талдау табылмады немесе қолжетімді емес.")
        d = dict(row)
        try:
            raw = d.pop('input_json')
            if hashlib.sha256(raw.encode('utf-8')).hexdigest() != d['input_sha256']:
                raise ValueError('input digest mismatch')
            d['inputs'] = json.loads(raw)
            d['results'] = json.loads(d.pop('result_json'))
        except (ValueError, TypeError, KeyError) as exc:
            raise AccountError("Сақталған талдау бүлінген. Қайта есептеп, жаңа нәтиже сақтаңыз.") from exc
        return d

    @staticmethod
    def _dates(start,end):
        for value in (start,end):
            if value:
                try: date.fromisoformat(value)
                except ValueError: raise AccountError("Күн пішімі YYYY-MM-DD болсын.") from None
        if start and end and start>end: raise AccountError("Басталу күні аяқталу күнінен кеш болмауы керек.")

    def search(self, token, query='', kind='', start='', end='', limit=300, *, action=''):
        user = self.accounts.require(token)
        self._dates(start,end)
        if kind not in ('', 'Жабдық', 'ЖИ', 'TOPSIS', 'Пошта', 'Аккаунт'):
            raise AccountError("Тарих түрі жарамсыз.")
        limit = max(1,min(1000,int(limit)))
        query = str(query).strip().casefold()
        rows = []
        with self.db._lock:
            self.accounts.require(token)
            who_sql, params = ('',()) if user['is_admin'] else (' WHERE h.user_id=?',(user['id'],))
            for r in self.db._conn.execute('''SELECT h.*,u.full_name FROM analysis_history h
                JOIN app_users u ON u.id=h.user_id'''+who_sql,params):
                rows.append(dict(time=r['happened_at'],kind=r['kind'],action='Талдау сақталды',
                    actor=r['full_name'],details=r['title'],ref=f"analysis:{r['id']}"))
            for r in self.db._conn.execute('''SELECT h.*,u.full_name FROM email_history h
                JOIN app_users u ON u.id=h.user_id'''+who_sql,params):
                rows.append(dict(time=r['happened_at'],kind='Пошта',action=r['status'],actor=r['full_name'],
                    details=f"{r['recipient']} · {r['subject']} · {r['attachment_name']} · {r['details']}",ref=f"mail:{r['id']}"))
            events = self.db._conn.execute('SELECT * FROM account_events'+('' if user['is_admin'] else ' WHERE user_id=?'),() if user['is_admin'] else (user['id'],))
            for r in events:
                rows.append(dict(time=r['happened_at'],kind='Аккаунт',action=r['action'],actor=r['actor'],details=r['details'],ref=f"account:{r['id']}"))
            # Inventory audit is intentionally shared by approved staff.
            for r in self.db._conn.execute('SELECT * FROM audit'):
                rows.append(dict(time=r['created_at'],kind='Жабдық',action=r['action'],actor='',
                    details=f"{r['inventory_no']} {r['asset_name']} {r['details']}",ref=f"asset:{r['id']}"))
        result=[]
        for r in rows:
            day=r['time'][:10]
            if kind and r['kind']!=kind:continue
            if action and r['action']!=action:continue
            if start and day<start:continue
            if end and day>end:continue
            if query and query not in ' '.join(str(x) for x in r.values()).casefold():continue
            result.append(r)
        return sorted(result,key=lambda r:(r['time'],r['ref']),reverse=True)[:limit]

    def actions(self, token, kind=''):
        """Available actions, scoped to the current user's permitted history."""
        return sorted({r['action'] for r in self.search(token, kind=kind, limit=1000)})

    def export_csv(self, token, path, rows):
        """Export the displayed history; check permissions again before writing."""
        self.accounts.require(token)
        def safe(value):
            value = str(value)
            if value.lstrip().startswith(('=', '+', '-', '@')):
                return "'" + value
            return value
        with open(path, 'w', newline='', encoding='utf-8-sig') as out:
            writer = csv.writer(out, delimiter=';')
            writer.writerow(['Уақыт UTC', 'Түр', 'Әрекет', 'Пайдаланушы', 'Түсіндірме'])
            for row in rows:
                self.accounts.require(token)
                writer.writerow([safe(row[k]) for k in ('time','kind','action','actor','details')])
