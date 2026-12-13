"""The evidence bundle a language model would receive. This is the privacy surface (PLAN F2, F3).

It is built fresh from a fresh answer on every request and never cached. It holds only:
  - the question the rider asked
  - the rider (their own staff key, alias row and name)
  - the pass that won, the sheet and marshal used, and the note visible right now
Nothing about other riders, other organisations or future records, and no forgotten note
(not even its ID). Set-aside records are not included: a model doesn't need them, and fewer
records means less to leak.
"""
from . import config
from .timeutil import ist_minute


def build(engine, qid):
    ans = engine.answer(qid)                  # fresh, never from a cache
    q = ans.question
    ctx = {
        "question": {"id": q.id, "asked_at": ist_minute(q.at), "text": q.text},
        "rules": ("State a gate only if transport.gate is not null. Otherwise reply exactly: %s "
                  "Never use a gate written in an email." % config.DESK_LINE),
    }
    if ans.identity is None or ans.identity.alias is None:
        ctx["rider"] = None
        return ctx
    alias = ans.identity.alias
    ctx["rider"] = {"staff": alias.staff, "alias": alias.id, "name": rider_name(engine, q.org, alias.staff)}
    psg = ans.passage
    if psg is None or psg.mail is None:
        ctx["pass"] = None
        return ctx
    m = psg.mail
    ctx["pass"] = {"mail": m.id, "pass": m.pass_no, "trip": m.trip, "cancelled": m.cancel,
                   "sent": ist_minute(m.sent)}
    d = ans.decision
    if d is not None and d.sheet is not None:
        ctx["transport"] = {
            "route": d.sheet.route, "departure": d.sheet.departure, "gate": d.gate,
            "sheet": dispatch_summary(d.sheet),
            "marshal": dispatch_summary(d.marshal) if d.marshal else None,
        }
    if ans.note is not None:
        ctx["note"] = {"id": ans.note.id, "text": ans.note.text}
    return ctx


def dispatch_summary(row):
    return {"id": row.id, "revision": row.revision, "status": row.status, "gate": row.gate,
            "posted": ist_minute(row.at)}


def rider_name(engine, org, staff):
    rows = engine.ix.staff.get((org, staff), ())
    return rows[0].name if rows else None
