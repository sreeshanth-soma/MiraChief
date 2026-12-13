"""Human reply plus proof for one question (PLAN F2, F3, F10).

Three parts:
  Reply            what Chief tells the rider: route, gate, departure, walk or stay, or the desk line
  Evidence         one line per claim, each naming the record it rests on
  Not used         same-org records the rider could see at t that were set aside, with the reason
  Tempting mistake taken from the rider's own mail: an email's stale gate, a forwarded chat

What never appears: future records, other organisations' records, other riders' mail, and any
note after it was forgotten. The resolvers never return those, so explain cannot print them.
"""
import json
import re
from datetime import datetime, timedelta

from . import config
from .context import build as build_context
from .context import rider_name
from .timeutil import clock, ist_minute, service_day

# Where the rider says they are standing. Used only to word the reply ("stay" or "walk to"), never
# as evidence. Any capitals; the number in digits or words; short forms such as "gate no. N",
# "gate #N", "gate-N" and "G<N>".
NUMBER_WORDS = {word: n for n, word in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen twenty".split())}
_NUMBER = r"([0-9]+|%s)" % "|".join(sorted(NUMBER_WORDS, key=len, reverse=True))
GATE_MENTION = re.compile(r"(?:\bgate\s*(?:no\.|no|number|#|-|:)?\s*|\bG-?(?=[0-9]))" + _NUMBER + r"\b",
                          re.IGNORECASE | re.ASCII)
STANDING = re.compile(r"\b(?:at|near|by|beside|outside|in front of)\s+(?:the\s+)?$", re.IGNORECASE)


def rider_gate(text):
    """The gate the rider says they are at, or None when it's missing or unclear.

    One gate mentioned: that one. Several: the one marked "at", "near", "by"... if exactly one is
    marked; otherwise None, and the reply uses the neutral "board at" wording instead of guessing.
    """
    mentions = []
    for match in GATE_MENTION.finditer(text or ""):
        word = match.group(1).lower()
        number = int(word) if word.isdigit() else NUMBER_WORDS[word]
        mentions.append((number, bool(STANDING.search(text[:match.start()]))))
    marked = {n for n, standing in mentions if standing}
    if len(marked) == 1:
        return marked.pop()
    if not marked and len({n for n, _ in mentions}) == 1:
        return mentions[0][0]
    return None


def _desk(name):
    line = config.DESK_LINE
    return "%s, %s%s" % (name, line[0].lower(), line[1:]) if name else line


def departure_time(day, departure):
    if not departure:
        return None
    try:
        local = datetime.fromisoformat("%sT%s" % (day, departure))
    except ValueError:
        return None
    return local.replace(tzinfo=config.SERVICE_TZ)


def reply(engine, ans, llm=None):
    """What Chief tells the rider. With the language layer (--llm), a question that isn't plain
    English is answered in its own language. The facts are decided here first, either way."""
    q = ans.question
    name = None
    if ans.identity is not None and ans.identity.alias is not None:
        name = (rider_name(engine, q.org, ans.identity.alias.staff) or "").split(" ")[0] or None
    language, said = llm.understand(q.text, name) if llm else (None, None)
    english = _english_reply(engine, ans, name, said)
    return llm.translate(english, language, name) if llm else english


def _english_reply(engine, ans, name, said):
    q = ans.question
    if ans.identity is None or ans.identity.alias is None:
        return ("I can’t match this login to exactly one active person, so I can’t share bus details. "
                "Please ask the transport desk.")
    psg = ans.passage
    if psg is None or psg.mail is None:
        if psg is not None and psg.reason == "disputed":
            return "%s, your ticket records conflict, so I can’t confirm your bus. Please ask the transport desk." % name
        return "%s, I can’t find a valid boarding pass for you today. Please ask the transport desk." % name
    if psg.mail.cancel:
        return "%s, your pass for today was cancelled (Pass %d), so no bus is booked for you." % (name, psg.mail.pass_no)
    d = ans.decision
    if d is None or d.sheet is None:
        return _desk(name)
    route, dep = d.sheet.route, d.sheet.departure
    bus = "Your bus %s leaves at %s." % (route, dep) if dep else "Your bus is %s." % route
    if d.gate is None:
        return "%s %s" % (_desk(name), bus)
    here = rider_gate(q.text)
    if here is None:
        here = said
    if here is not None and str(here) == str(d.gate):
        return "%s, stay at Gate %s. %s" % (name, d.gate, bus)
    if here is not None:
        leave = departure_time(service_day(q.at), dep)
        walk = "The walk takes %d minutes" % config.WALK_MINUTES
        if leave is not None:
            leave_by = leave - timedelta(minutes=config.WALK_MINUTES + config.SPARE_MINUTES)
            walk += ", so leave by %s." % clock(leave_by) if q.at <= leave_by else "; go now."
        else:
            walk += "."
        return "%s, walk to Gate %s. %s %s" % (name, d.gate, bus, walk)
    return "%s, board %s at Gate %s. %s" % (name, route, d.gate, bus)


def _mail_label(m):
    return "Pass %d mail %s" % (m.pass_no, m.id) if m.line_ok else "mail %s from %s" % (m.id, m.sender)


def _row_label(r):
    kind = "sheet" if r.kind == config.SHEET_KIND else "confirmation"
    return "%s %s (rev %d)" % (kind, r.id, r.revision)


def evidence(engine, ans):
    lines = []
    q = ans.question
    if ans.identity is None or ans.identity.alias is None:
        reason = ans.identity.reason if ans.identity else "disputed question"
        lines.append(("rider", "no single active person holds this login at %s (%s)" % (clock(q.at), reason)))
        return lines
    a = ans.identity.alias
    lines.append(("rider", "%s · alias row %s (%s), valid at %s" % (a.staff, a.id, a.email, clock(q.at))))
    psg = ans.passage
    if psg is None or psg.mail is None:
        lines.append(("pass", "none valid at %s (%s)" % (clock(q.at), psg.reason if psg else "-")))
        return lines
    m = psg.mail
    what = "Cancel" if m.cancel else "Board %s" % m.trip
    lines.append(("pass", "Pass %d, %s · mail %s from %s, sent %s, received %s, to alias row %s at send time"
                  % (m.pass_no, what, m.id, m.sender, clock(m.sent), clock(m.received), psg.alias.id)))
    d = ans.decision
    if d is None:
        return lines
    if d.sheet is None:
        lines.append(("route", "no approved sheet visible at %s" % clock(q.at)))
        return lines
    s = d.sheet
    lines.append(("route", "%s · sheet %s (rev %d, approved, posted %s)" % (s.route, s.id, s.revision, clock(s.at))))
    if s.departure:
        lines.append(("departs", "%s · sheet %s" % (s.departure, s.id)))
    if d.disputed:
        gate = "not confirmed: conflicting copies of a transport record exist; the desk must check"
    elif d.marshal is None:
        gate = "not confirmed: sheet %s says Gate %s, but no boarding-staff confirmation is visible at %s" % (
            s.id, s.gate, clock(q.at))
    elif d.marshal.gate != s.gate:
        gate = "not confirmed: sheet %s says Gate %s, confirmation %s says Gate %s" % (
            s.id, s.gate, d.marshal.id, d.marshal.gate)
    else:
        gate = "Gate %s · sheet %s and boarding-staff confirmation %s (rev %d, posted %s) agree" % (
            d.gate, s.id, d.marshal.id, d.marshal.revision, clock(d.marshal.at))
    lines.append(("gate", gate))
    if ans.note is not None:
        lines.append(("note", "“%s” · note %s, set %s" % (ans.note.text, ans.note.id, clock(ans.note.start))))
    return lines


def not_used(ans):
    out = []
    if ans.passage is not None:
        for m, why in sorted(ans.passage.set_aside, key=lambda pair: (pair[0].sent, pair[0].id)):
            out.append("%s · %s" % (_mail_label(m), why))
    if ans.decision is not None:
        for r, why in sorted(ans.decision.set_aside, key=lambda pair: (pair[0].kind, pair[0].revision, pair[0].id)):
            if why == "access ended" and r.access_ends is not None:
                if r.at >= r.access_ends:
                    why = "posted and cut off at %s, so never usable" % clock(r.access_ends)
                else:
                    why = "access ended at %s" % clock(r.access_ends)
            out.append("%s · %s" % (_row_label(r), why))
    return out


def tempting_mistakes(ans):
    out = []
    psg, d = ans.passage, ans.decision
    if psg is None or psg.mail is None:
        return out
    gate = d.gate if d is not None else None
    m = psg.mail
    if m.gate_mention is not None and m.gate_mention != gate:
        out.append("Your ticket email %s mentions Gate %s. An email shows the gate when it was sent (%s); "
                   "it can never authorise a move. Only an approved sheet plus a matching boarding-staff "
                   "confirmation can." % (m.id, m.gate_mention, clock(m.sent)))
    for other, why in psg.set_aside:
        if not other.from_ticket_sender and (other.quotes_pass or other.gate_mention is not None):
            bits = []
            if other.gate_mention is not None:
                bits.append("says Gate %s" % other.gate_mention)
            if other.quotes_pass:
                bits.append("quotes a pass")
            out.append("A message from %s (%s) %s. It is not from the ticket sender, and quoted text proves "
                       "nothing." % (other.sender, other.id, " and ".join(bits)))
            break
    if d is not None:
        for r, why in d.set_aside:
            if why == "access ended" and r.kind == config.MARSHAL_KIND and r.at < r.access_ends:
                out.append("Boarding-staff confirmation %s (rev %d) was valid earlier, but its access ended at %s, "
                           "so it can't be used now." % (r.id, r.revision, clock(r.access_ends)))
                break
    return out


def render(engine, qid, show_context=False, llm=None):
    ans = engine.answer(qid)
    q = ans.question
    parts = ["Question  %s · %s · “%s”" % (q.id, ist_minute(q.at), q.text), "",
             "Reply     " + reply(engine, ans, llm), "", "Evidence"]
    parts += ["  %-8s %s" % (k, v) for k, v in evidence(engine, ans)]
    unused = not_used(ans)
    if unused:
        parts += ["", "Not used (same organisation, available at %s)" % clock(q.at)]
        parts += ["  " + line for line in unused]
    mistakes = tempting_mistakes(ans)
    if mistakes:
        parts += ["", "Tempting mistake"] + ["  " + line for line in mistakes]
    if show_context:
        parts += ["", "Model context (the only evidence a model would ever see)",
                  json.dumps(build_context(engine, qid), indent=2, ensure_ascii=False)]
    return "\n".join(parts)
