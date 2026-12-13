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
from .context import rider_name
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
        # The organisation comes from the rider's own questions, or else from any address row for
        # this login: a rider may ask from a second address they own.
        orgs = sorted({q.org for q in asked}) or sorted({o for (o, address) in engine.ix.aliases_by_email
                                                         if address == key})
        if len(orgs) != 1:
            raise LookupError("No rider uses the login %s. Pick one from the list." % login if not orgs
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
            "status": _status(ans.groups), "summary": _summary(engine, ans),
            "evidence": [[k, v] for k, v in explain.evidence(engine, ans)],
            "not_used": explain.not_used(ans), "mistakes": explain.tempting_mistakes(ans),
        })
        used.append(_records(ans))
        t += STEP

    for i, point in enumerate(points):
        if i == 0:
            point["change"], point["causes"] = True, ["how things stand at the start of the window"]
            point["why"], point["headline"] = [], "Start of the morning"
            continue
        before = points[i - 1]
        changed = point["reply"] != before["reply"] or point["facts"] != before["facts"]
        point["change"] = changed
        point["causes"] = _causes(used[i - 1], used[i], point, before) if changed else []
        point["why"] = _why(used[i - 1], used[i], point, before) if changed else []
        point["headline"] = _headline(before, point) if changed else ""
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


# ------------------------------------------------------------------- plain words, for people
def _status(groups):
    """The one-word state of a minute: what the rider would see at a glance."""
    if not groups["identity"]:
        return {"label": "Login not matched", "tone": "stop"}
    if not groups["passage"]:
        return {"label": "No valid pass", "tone": "stop"}
    if groups["passage"].get("trip") is None:
        return {"label": "Pass cancelled", "tone": "stop"}
    d = groups["decision"]
    if d and d.get("gate") is not None:
        return {"label": "Gate %s" % d["gate"], "tone": "ok"}
    return {"label": "Ask the desk", "tone": "warn"}


def _summary(engine, ans):
    """What Chief knows at this minute, one plain line per fact (the proof keeps the record IDs)."""
    if ans.identity is None or ans.identity.alias is None:
        return [["Rider", "This login doesn't match exactly one active person"]]
    a = ans.identity.alias
    rows = [["Rider", "%s · %s" % (rider_name(engine, a.org, a.staff) or a.staff, a.email)]]
    psg = ans.passage
    if psg is None or psg.mail is None:
        return rows + [["Pass", "No valid pass yet"]]
    m = psg.mail
    if m.cancel:
        return rows + [["Pass", "Pass %d cancels today's booking" % m.pass_no]]
    rows.append(["Pass", "Pass %d · arrived %s" % (m.pass_no, clock(m.received))])
    d = ans.decision
    if d is None or d.sheet is None:
        return rows + [["Bus", "No approved sheet yet"]]
    sh = d.sheet
    rows.append(["Bus", "%s · leaves %s" % (sh.route, sh.departure) if sh.departure else sh.route])
    if d.disputed:
        gate = "Not confirmed: two different copies of a record exist, so the desk must check"
    elif d.marshal is None:
        gate = "Not confirmed: the sheet says Gate %s, but the boarding staff haven't confirmed it" % sh.gate
    elif d.marshal.gate != sh.gate:
        gate = "Not confirmed: the sheet says Gate %s, the boarding staff say Gate %s" % (sh.gate, d.marshal.gate)
    else:
        gate = "Gate %s · the sheet and the boarding staff agree" % d.gate
    rows.append(["Gate", gate])
    if ans.note is not None:
        rows.append(["Note", "“%s”" % ans.note.text])
    return rows


def _why(before, after, point, previous):
    out = []
    trip = (point["facts"].get("passage") or {}).get("trip")
    for kind in ORDER:
        out += [_plain_arrived(k, r) for rid, (k, r) in sorted(after.items()) if k == kind and rid not in before]
        out += [_plain_left(k, r, point, trip) for rid, (k, r) in sorted(before.items()) if k == kind and rid not in after]
    if not out:
        out.append("The leave-by time has passed, so: go now" if point["facts"] == previous["facts"]
                   else "A record's standing changed (for example, a conflicting copy arrived)")
    seen = set()
    return [line for line in out if not (line in seen or seen.add(line))]


def _plain_arrived(kind, r):
    if kind == "alias":
        return "The login now belongs to this rider"
    if kind == "mail":
        return ("A cancellation arrived (Pass %d)" if r.cancel else "Pass %d arrived") % r.pass_no
    if kind == "dispatch":
        if r.kind == config.SHEET_KIND:
            return "New transport sheet: Gate %s" % r.gate
        return "Boarding staff confirmed Gate %s" % r.gate
    return "A note became visible"


def _plain_left(kind, r, point, trip):
    line = next((l for l in point["not_used"] if r.id in l), "")
    who = "sheet" if kind == "dispatch" and r.kind == config.SHEET_KIND else "staff confirmation"
    if kind == "dispatch" and r.trip != trip:
        return "The old bus's records no longer apply"
    if kind == "dispatch" and "access ended" in line:
        return "The old %s expired" % who
    if kind == "dispatch":
        return "The older %s was replaced" % who
    if kind == "mail":
        return "Pass %d was replaced by a higher pass" % r.pass_no
    if kind == "alias":
        return "The login no longer matches this rider"
    return "The note was replaced by a newer one"


def _headline(before, point):
    a, b = before["status"]["label"], point["status"]["label"]
    route_a = ((before["facts"].get("decision") or {}).get("route"))
    route_b = ((point["facts"].get("decision") or {}).get("route"))
    if route_a and route_b and route_a != route_b:
        return "Moved to bus %s" % route_b + (" · %s" % b if b.startswith("Gate") else "")
    if a != b and a.startswith("Gate") and b.startswith("Gate"):
        return "Gate changed to %s" % b[5:]
    if a != b and b.startswith("Gate"):
        return "%s confirmed" % b
    if a != b and a.startswith("Gate"):
        return "%s is no longer confirmed" % a
    if a != b and point["status"]["tone"] == "stop":
        return b
    if point["why"] and point["why"][0].startswith("The leave-by time"):
        return "Time to go now"
    return point["why"][0] if point["why"] else b
