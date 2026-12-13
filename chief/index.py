"""Parsed facts, filed under keys that always start with org.

There is no lookup without the question's org, so another organisation's rows can't be reached
from a question. That is isolation by construction, not a filter someone must remember.

Records are parsed once here: timestamps become aware datetimes, emails lowercase, and a mail
body is reduced to the facts the rules and explanations need. Bodies are not kept.
"""
import re
from collections import defaultdict, namedtuple

from . import config
from .timeutil import parse

Alias = namedtuple("Alias", "id org staff email start end")
Staff = namedtuple("Staff", "id org staff name active")
Mail = namedtuple("Mail", "id org sender to sent received from_ticket_sender pass_no trip "
                          "cancel line_day line_ok gate_mention quotes_pass")
Dispatch = namedtuple("Dispatch", "id org trip route day at revision kind status gate access_ends departure")
Note = namedtuple("Note", "id org owner text start forgot")
Question = namedtuple("Question", "id org login at text")

# First line only, full match, ASCII digits. A quoted "> Pass 14 | ..." can never match because
# it starts with ">" and is not on the first line.
TICKET_LINE = re.compile(r"Pass ([0-9]+) \| (?:Board (\S+)|Cancel) \| ([0-9]{4}-[0-9]{2}-[0-9]{2})", re.ASCII)
GATE_WORD = re.compile(r"\bGate ([0-9]+)", re.ASCII)


def email(value):
    return value.strip().lower()


def parse_alias(r):
    return Alias(r["id"], r["org"], r["staff"], email(r["email"]), parse(r["start"]), parse(r.get("end")))


def parse_staff(r):
    return Staff(r["id"], r["org"], r["staff"], r.get("name"), r.get("active") is True)


def parse_mail(r):
    body = r.get("body") or ""
    first = body.split("\n", 1)[0].rstrip("\r")
    match = TICKET_LINE.fullmatch(first)
    gate = GATE_WORD.search(body)
    quotes = any(line.lstrip().startswith(">") and "Pass" in line for line in body.split("\n")[1:])
    return Mail(
        id=r["id"], org=r["org"], sender=email(r.get("sender") or ""), to=email(r["to"]),
        sent=parse(r["sent"]), received=parse(r["received"]),
        from_ticket_sender=email(r.get("sender") or "") == config.TICKET_SENDER,
        pass_no=int(match.group(1)) if match else None,
        trip=match.group(2) if match else None,
        cancel=bool(match) and match.group(2) is None,
        line_day=match.group(3) if match else None,
        line_ok=bool(match),
        gate_mention=int(gate.group(1)) if gate else None,
        quotes_pass=quotes,
    )


def parse_dispatch(r):
    # kind and status are compared exactly: GUIDE makes only login addresses case-insensitive, and
    # only an exact "approved" / "confirmed" may authorise a gate.
    return Dispatch(
        r["id"], r["org"], r["trip"], r.get("route"), r["day"], parse(r["at"]), int(r["revision"]),
        r["kind"], r["status"], r.get("gate"), parse(r.get("access_ends")),
        r.get("departure"),
    )


def parse_note(r):
    return Note(r["id"], r["org"], r["owner"], r["text"], parse(r["start"]), parse(r.get("forgot")))


def parse_question(r):
    return Question(r["id"], r["org"], r["login"], parse(r["at"]), r.get("text") or "")


PARSERS = {
    "aliases": parse_alias, "staff": parse_staff, "mail": parse_mail,
    "dispatch": parse_dispatch, "notes": parse_note, "questions": parse_question,
}


class Index:
    def __init__(self):
        self.aliases_by_email = defaultdict(list)   # (org, email) -> [Alias]
        self.aliases_by_staff = defaultdict(list)   # (org, staff) -> [Alias]
        self.staff = defaultdict(list)              # (org, staff) -> [Staff]
        self.mail_by_to = defaultdict(list)         # (org, email) -> [Mail]
        self.dispatch = defaultdict(list)           # (org, trip, day) -> [Dispatch]
        self.notes = defaultdict(list)              # (org, owner) -> [Note]
        self.questions = {}                         # id -> Question
        self.question_order = []
        self.disputed = defaultdict(set)            # table -> {record id}

    def add(self, table, rec):
        """File an already-parsed record. Both versions of a disputed record are filed; the
        resolvers skip disputed IDs and use their presence to degrade safely."""
        if table == "aliases":
            self.aliases_by_email[(rec.org, rec.email)].append(rec)
            self.aliases_by_staff[(rec.org, rec.staff)].append(rec)
        elif table == "staff":
            self.staff[(rec.org, rec.staff)].append(rec)
        elif table == "mail":
            self.mail_by_to[(rec.org, rec.to)].append(rec)
        elif table == "dispatch":
            self.dispatch[(rec.org, rec.trip, rec.day)].append(rec)
        elif table == "notes":
            self.notes[(rec.org, rec.owner)].append(rec)
        elif table == "questions":
            if rec.id not in self.questions:
                self.question_order.append(rec.id)
            self.questions[rec.id] = rec
        else:
            raise KeyError(table)

    def replace_note(self, rec):
        """A live forget: the note with this ID is replaced, never duplicated."""
        rows = self.notes[(rec.org, rec.owner)]
        rows[:] = [n for n in rows if n.id != rec.id] + [rec]

    def mark_disputed(self, table, record_id):
        self.disputed[table].add(record_id)
