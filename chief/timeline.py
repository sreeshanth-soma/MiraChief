"""Time machine: how one rider's answer changes through the morning, and why.

For every minute of a window, the rider's question is answered as if it were asked at that minute.
It goes through Engine.answer_as, the path the real questions take, so the timeline can't disagree
with the answers file. The minute's Question exists only for that call and is never stored. The
minutes where the reply or the facts change are kept, each with the records that changed it.

The view has a "now", its last minute, and two privacy rules follow from it:
  - At each minute only records at or before that minute are used, as for any question.
  - A note forgotten at or before "now" appears at no minute, not even the minutes before it was
    forgotten. Its text and ID are in no reply, cause, evidence line or JSON field.
"""
from datetime import datetime, timedelta

from . import config, explain
from .index import Question
from .timeutil import clock

STEP = timedelta(minutes=1)


def default_window(engine):
    """From a little before the first question to a little after the last, in whole minutes."""
    times = [q.at.astimezone(config.SERVICE_TZ) for q in engine.ix.questions.values()]
    if not times:
        raise LookupError("the folder has no questions, so give --from and --to")
    start = min(times).replace(second=0, microsecond=0) - timedelta(minutes=config.TIMELINE_BEFORE_MINUTES)
    start -= timedelta(minutes=start.minute % 5)
    end = max(times).replace(second=0, microsecond=0) + timedelta(minutes=config.TIMELINE_AFTER_MINUTES)
    return start, end


def at_minute(hhmm, reference):
    """'08:52' on the India-time date of `reference`."""
    hour, minute = (int(part) for part in hhmm.split(":"))
    day = reference.astimezone(config.SERVICE_TZ)
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=config.SERVICE_TZ)


def logins(engine):
    """(login, org) pairs that asked at least one question: the riders a desk would look up."""
    return sorted({(q.login.strip().lower(), q.org) for q in engine.ix.questions.values()})


def build(engine, login, org=None, start=None, end=None, text=None, llm=None):
    key = login.strip().lower()
    asked = sorted((q for q in engine.ix.questions.values()
                    if q.login.strip().lower() == key and (org is None or q.org == org)), key=lambda q: q.at)
    if org is None:
        orgs = sorted({q.org for q in asked})
        if len(orgs) != 1:
            raise LookupError("%s asked no question here; give --org" % login if not orgs
                              else "%s is in several organisations (%s); give --org" % (login, ", ".join(orgs)))
        org = orgs[0]
    if text is None:
        text = asked[-1].text if asked else config.TIMELINE_DEFAULT_QUESTION
    if start is None or end is None:
        first, last = default_window(engine)
        start, end = start or first, end or last
    if end < start:
        raise ValueError("the window ends before it starts")

    points, used, t = [], [], start
    while t <= end:
        ans = _hide_forgotten(engine.answer_as(Question("timeline", org, login, t, text)), end)
        points.append({
            "t": clock(t), "reply": explain.reply(engine, ans, llm), "facts": ans.groups,
            "evidence": [[k, v] for k, v in explain.evidence(engine, ans)],
            "not_used": explain.not_used(ans), "mistakes": explain.tempting_mistakes(ans),
        })
        used.append(_records(ans))
        t += STEP

    for i, point in enumerate(points):
        if i == 0:
            point["change"], point["causes"] = True, ["how things stand at the start of the window"]
            continue
        before = points[i - 1]
        changed = point["reply"] != before["reply"] or point["facts"] != before["facts"]
        point["change"] = changed
        point["causes"] = _causes(used[i - 1], used[i], point, before) if changed else []
    return {"login": login, "org": org, "text": text, "from": clock(start), "to": clock(end),
            "now": clock(end), "points": points,
            "changes": [i for i, p in enumerate(points) if p["change"]]}


def render(timeline):
    out = ["Timeline · %s (%s) · %s–%s India time · asked as “%s”" % (
               timeline["login"], timeline["org"], timeline["from"], timeline["to"], timeline["text"]),
           "A view as of %s: nothing later is used, and a note forgotten by then is shown at no minute."
           % timeline["now"], ""]
    for i in timeline["changes"]:
        p = timeline["points"][i]
        out.append("%s  %s" % (p["t"], p["reply"]))
        out += ["       why: " + cause for cause in p["causes"]]
    out += ["", "%d change(s) in %d minutes." % (len(timeline["changes"]) - 1, len(timeline["points"]))]
    return "\n".join(out)


# ---------------------------------------------------------------------------------------- helpers
def _hide_forgotten(ans, now):
    n = ans.note
    if n is None or n.forgot is None or n.forgot > now:
        return ans
    groups = dict(ans.groups)
    groups["note"] = None
    return ans._replace(note=None, groups=groups)


def _records(ans):
    """id -> (kind, record) for every record this answer rests on."""
    out = {}
    if ans.identity is not None and ans.identity.alias is not None:
        out[ans.identity.alias.id] = ("alias", ans.identity.alias)
    if ans.passage is not None and ans.passage.mail is not None:
        out[ans.passage.mail.id] = ("mail", ans.passage.mail)
    if ans.decision is not None:
        for row in (ans.decision.sheet, ans.decision.marshal):
            if row is not None:
                out[row.id] = ("dispatch", row)
    if ans.note is not None:
        out[ans.note.id] = ("note", ans.note)
    return out


ORDER = ("alias", "mail", "dispatch", "note")     # who the rider is, their pass, their bus, their note


def _causes(before, after, point, previous):
    causes = []
    trip = (point["facts"].get("passage") or {}).get("trip")
    for kind in ORDER:
        causes += [_arrived(k, r) for rid, (k, r) in sorted(after.items()) if k == kind and rid not in before]
        causes += [_left(k, r, point, trip) for rid, (k, r) in sorted(before.items()) if k == kind and rid not in after]
    if not causes and point["facts"] == previous["facts"]:
        causes.append("same records; the reply's clock-based wording changed (the leave-by time passed)")
    elif not causes:
        causes.append("same records, but their standing changed (for example, a conflicting copy arrived)")
    return causes


def _arrived(kind, r):
    if kind == "alias":
        return "the login now belongs to alias row %s (from %s)" % (r.id, clock(r.start))
    if kind == "mail":
        return "%s became usable (sent %s, received %s)" % (explain._mail_label(r), clock(r.sent), clock(r.received))
    if kind == "dispatch":
        gate = ", Gate %s" % r.gate if r.gate is not None else ""
        return "%s posted %s%s" % (explain._row_label(r), clock(r.at), gate)
    return "note %s became visible (set %s)" % (r.id, clock(r.start))


def _left(kind, r, point, trip):
    for line in point["not_used"]:
        if r.id in line:
            return "no longer used: " + line
    if kind == "dispatch" and r.trip != trip:
        return "%s belongs to the previous trip" % explain._row_label(r)
    if kind == "alias":
        return "alias row %s no longer holds the login" % r.id
    if kind == "mail":
        return "%s is no longer the winning pass" % explain._mail_label(r)
    if kind == "dispatch":
        return "%s is no longer used" % explain._row_label(r)
    return "note %s was replaced by a newer note" % r.id
