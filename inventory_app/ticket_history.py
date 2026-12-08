"""Record typed service events and localize only application-owned text."""
import json
import re


OPENED = "Өтінім ашылды."
CLAIMED = "Өтінім жұмысқа алынды."
CHANGE = ("{previous} → {current}; орындаушы: {assignee}; маңыздылық: {priority}; "
          "пайдалануды бұғаттайды: {blocked}.")
NOTE = '{"kind":"note"}'
_OLD_CHANGE = re.compile(
    r"(Жаңа|Қаралуда|Орындалуда|Аяқталды) → (Жаңа|Қаралуда|Орындалуда|Аяқталды); "
    r"орындаушы: (.+?); маңыздылық: (Төмен|Орташа|Жоғары|Шұғыл); "
    r"пайдалануды бұғаттайды: (иә|жоқ)\. (.*)", re.DOTALL,
)


def _system_text(data, translate):
    kind = data["kind"]
    if kind == "opened":
        return translate(OPENED) + " " + data["title"]
    if kind == "claimed":
        return translate(CLAIMED)
    if kind == "changed":
        summary = translate(CHANGE).format(
            previous=translate(data["previous"]), current=translate(data["current"]),
            assignee=data["assignee"] or translate("тағайындалмаған"),
            priority=translate(data["priority"]), blocked=translate("иә" if data["blocked"] else "жоқ"),
        )
        return summary + " " + data["resolution"]
    raise ValueError("Unknown ticket event")


def write_system_event(conn, ticket_id, stamp, actor, kind, **fields):
    data = {"kind": kind, **fields}
    conn.execute(
        "INSERT INTO ticket_events(ticket_id,happened_at,actor,message,event_data) VALUES (?,?,?,?,?)",
        (ticket_id, stamp, actor, _system_text(data, str), json.dumps(data, ensure_ascii=False)),
    )


def _legacy_event(event, ticket, first):
    message = event["message"]
    if (first and event["actor"] == ticket["reporter"] and event["happened_at"] == ticket["created_at"]
            and message == OPENED + " " + ticket["title"]):
        return {"kind": "opened", "title": ticket["title"]}
    # Only account-linked requests accepted free-text client or staff replies.
    # Their older untyped messages cannot safely be classified from wording.
    if ticket["reporter_user_id"] is not None:
        return None
    if message == CLAIMED:
        return {"kind": "claimed"}
    match = _OLD_CHANGE.fullmatch(message)
    if match and message.count("; маңыздылық: ") == 1:
        previous, current, assignee, priority, blocked, resolution = match.groups()
        return dict(kind="changed", previous=previous, current=current, priority=priority,
                    assignee=assignee if assignee != "тағайындалмаған" else "",
                    blocked=blocked == "иә", resolution=resolution)
    return None


def read_ticket_history(conn, ticket_id, ticket=None):
    rows = [dict(row) for row in conn.execute(
        "SELECT id,ticket_id,happened_at,actor,message,event_data FROM ticket_events "
        "WHERE ticket_id=? ORDER BY id DESC", (ticket_id,),
    )]
    for row in rows:
        raw = row.pop("event_data")
        if raw is None:
            if ticket is None:
                ticket = conn.execute(
                    "SELECT reporter_user_id,reporter,created_at,title FROM service_tickets WHERE id=?",
                    (ticket_id,),
                ).fetchone()
            row["system_event"] = _legacy_event(row, ticket, row is rows[-1]) if ticket else None
        else:
            try:
                data = json.loads(raw)
            except (ValueError, TypeError):
                data = None
            row["system_event"] = data if isinstance(data, dict) and data.get("kind") != "note" else None
    return rows


def event_text(event, translate):
    if event.get("system_event"):
        try:
            return _system_text(event["system_event"], translate)
        except (KeyError, ValueError, TypeError):
            pass
    return event["message"]
