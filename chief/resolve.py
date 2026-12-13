"""The four GUIDE.md rules as pure functions over the Index.

Each function returns what it chose and, for explanations, what it set aside and why. "Set aside"
lists only contain records the asker may see at t: same org, already available, and theirs.
Future records are skipped silently. They don't exist yet from the asker's point of view.
"""
from collections import namedtuple

from . import config
from .timeutil import visible

Identity = namedtuple("Identity", "alias reason")             # alias: Alias or None
Passage = namedtuple("Passage", "mail alias reason set_aside")  # set_aside: [(Mail, reason)]
Decision = namedtuple("Decision", "sheet marshal gate disputed set_aside")  # set_aside: [(Dispatch, reason)]


def staff_active(ix, org, staff):
    """Active only if every row for the person says active and none is disputed."""
    rows = ix.staff.get((org, staff), ())
    if not rows or any(r.id in ix.disputed["staff"] for r in rows):
        return False
    return all(r.active for r in rows)


def _alias_rows_at(ix, org, address, t):
    return [a for a in ix.aliases_by_email.get((org, address), ()) if visible(a.start, a.end, t)]


def identity(ix, org, login, t):
    """GUIDE 1: exactly one visible alias row for (org, login) whose staff is active."""
    rows = _alias_rows_at(ix, org, login.strip().lower(), t)
    if any(a.id in ix.disputed["aliases"] for a in rows):
        return Identity(None, "disputed")
    active = [a for a in rows if staff_active(ix, org, a.staff)]
    if len(active) == 1:
        return Identity(active[0], "ok")
    if not rows:
        return Identity(None, "no-alias")
    if not active:
        return Identity(None, "inactive")
    return Identity(None, "shared")   # several active people hold this address right now


def owner_at(ix, org, address, sent):
    """Who uniquely held `address` at the SENT time. None if nobody or several did."""
    rows = _alias_rows_at(ix, org, address, sent)
    if len(rows) != 1 or rows[0].id in ix.disputed["aliases"]:
        return None
    if config.RECIPIENT_MUST_BE_ACTIVE and not staff_active(ix, org, rows[0].staff):
        return None
    return rows[0]


def _ticket_problem(mail, day):
    if not mail.from_ticket_sender:
        return "not from the ticket sender"
    if not mail.line_ok:
        return "first line is not a pass"
    if mail.line_day != day:
        return "pass is for %s, not %s" % (mail.line_day, day)
    return None


def passage(ix, org, staff, t, day):
    """GUIDE 2. Candidates are mails whose address belonged uniquely to this person when sent."""
    addresses = sorted({a.email for a in ix.aliases_by_staff.get((org, staff), ())})
    valid, set_aside, disputed_seen = [], [], False
    for address in addresses:
        for mail in ix.mail_by_to.get((org, address), ()):
            if mail.sent > t or mail.received > t:
                continue                          # not available yet: invisible, not "rejected"
            owner = owner_at(ix, org, address, mail.sent)
            if owner is None or owner.staff != staff:
                continue                          # someone else's mail: never shown to this rider
            if mail.id in ix.disputed["mail"]:
                disputed_seen = True
                set_aside.append((mail, "conflicting copies of this mail"))
                continue
            problem = _ticket_problem(mail, day)
            if problem:
                set_aside.append((mail, problem))
            else:
                valid.append((mail, owner))
    if not valid or disputed_seen:
        # A disputed ticket might be the true winner, so no pass can be trusted (PLAN F5).
        set_aside.extend((m, "not used: a conflicting ticket exists") for m, _ in valid)
        return Passage(None, None, "disputed" if disputed_seen else "no-pass", set_aside)
    # Highest numeric pass, then latest sent, then ID (never file order).
    best, best_alias = max(valid, key=lambda pair: (pair[0].pass_no, pair[0].sent, pair[0].id))
    for mail, _ in valid:
        if mail.id == best.id:
            continue
        if mail.pass_no < best.pass_no:
            set_aside.append((mail, "lower pass than Pass %d" % best.pass_no))
        else:
            set_aside.append((mail, "same Pass %d, sent earlier" % best.pass_no))
    return Passage(best, best_alias, "ok", set_aside)


def _rank(row):
    return (row.revision, row.at, row.id)


def decision(ix, org, trip, day, t):
    """GUIDE 3. Sheet and marshal are ranked independently; the gate needs both to agree."""
    rows = ix.dispatch.get((org, trip, day), ())
    disputed_ids = ix.disputed["dispatch"]
    sheets, marshals, set_aside, disputed_now = [], [], [], False
    for row in rows:
        if row.at > t:
            continue                              # future: does not exist yet at t
        if row.id in disputed_ids:
            disputed_now = True
            set_aside.append((row, "conflicting copies of this record"))
            continue
        is_sheet = row.kind == config.SHEET_KIND
        is_marshal = row.kind == config.MARSHAL_KIND
        if is_sheet and row.status != config.SHEET_OK:
            set_aside.append((row, "sheet is %s, not %s" % (row.status, config.SHEET_OK)))
        elif is_marshal and row.status != config.MARSHAL_OK:
            set_aside.append((row, "confirmation is %s, not %s" % (row.status, config.MARSHAL_OK)))
        elif not visible(row.at, row.access_ends, t):
            set_aside.append((row, "access ended"))
        elif is_sheet:
            sheets.append(row)
        elif is_marshal:
            marshals.append(row)
    sheet = max(sheets, key=_rank, default=None)
    marshal = max(marshals, key=_rank, default=None)
    for row in sheets:
        if row is not sheet:
            set_aside.append((row, "superseded by sheet rev %d" % sheet.revision))
    for row in marshals:
        if row is not marshal:
            set_aside.append((row, "superseded by confirmation rev %d" % marshal.revision))
    agree = sheet is not None and marshal is not None and marshal.gate == sheet.gate
    gate = sheet.gate if agree and not disputed_now else None
    return Decision(sheet, marshal, gate, disputed_now, set_aside)


def decision_group(d):
    if d.sheet is None:
        return None
    return {"route": d.sheet.route, "gate": d.gate, "sheet": d.sheet.id,
            "marshal": d.marshal.id if d.marshal else None}


def note(ix, org, staff, t):
    """GUIDE 4. Latest note with start <= t < forgot. Never cached by anyone."""
    rows = ix.notes.get((org, staff), ())
    disputed_ids = ix.disputed["notes"]
    if any(n.id in disputed_ids and n.start <= t for n in rows):
        return None                               # when in doubt, hide personal material
    live = [n for n in rows if n.id not in disputed_ids and visible(n.start, n.forgot, t)]
    return max(live, key=lambda n: (n.start, n.id), default=None)


def note_group(n):
    return None if n is None else {"source": n.id, "text": n.text}
