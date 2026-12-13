"""Shared fixtures: the real pilot/rollout engines, and tiny hand-built worlds."""
import functools
from pathlib import Path

from chief.engine import Engine

ROOT = Path(__file__).resolve().parent.parent
PILOT = ROOT / "data" / "1000" / "shuttle"
ROLLOUT = ROOT / "data" / "10000" / "shuttle"


@functools.lru_cache(maxsize=None)
def engine_for(folder):
    engine = Engine.from_folder(folder)
    list(engine.run())
    return engine


def pilot():
    return engine_for(PILOT)


def rollout():
    return engine_for(ROLLOUT)


def answer(engine, qid):
    return engine.answer(qid)


def questions_for(engine, login):
    login = login.lower()
    return sorted((q for q in engine.ix.questions.values() if q.login.lower() == login), key=lambda q: q.at)


# ------------------------------------------------------------------ tiny worlds
ORG = "T1"
DAY = "2026-12-14"


def alias(id, staff, email, start="2026-12-14T08:00+05:30", end=None, org=ORG):
    return ("aliases", {"id": id, "org": org, "staff": staff, "email": email, "start": start, "end": end})


def staff(id, key, active=True, org=ORG, name="Test Rider"):
    return ("staff", {"id": id, "org": org, "staff": key, "name": name, "active": active})


def ticket(id, to, line, sent="2026-12-14T08:10+05:30", received=None, sender="tickets@tamarind.example",
           org=ORG, rest="Your shuttle is due at 9:10."):
    return ("mail", {"id": id, "org": org, "sender": sender, "to": to, "sent": sent,
                     "received": received or sent, "subject": "Your bus", "body": line + "\n" + rest,
                     "thread": "t" + id})


def row(id, kind, revision, gate, at, trip="tripA", status=None, access_ends=None, day=DAY, org=ORG, route="R1"):
    status = status or ("approved" if kind == "sheet" else "confirmed")
    return ("dispatch", {"id": id, "org": org, "trip": trip, "route": route, "day": day, "at": at,
                         "revision": revision, "kind": kind, "status": status, "gate": gate,
                         "access_ends": access_ends, "departure": "09:10"})


def note(id, owner, text, start="2026-12-14T08:00+05:30", forgot=None, org=ORG):
    return ("notes", {"id": id, "org": org, "owner": owner, "text": text, "start": start, "forgot": forgot})


def question(id, login, at, org=ORG, text="Which gate?"):
    return ("questions", {"id": id, "org": org, "login": login, "at": at, "text": text})


def world(*records):
    engine = Engine()
    for table, record in records:
        engine.ingest(table, record)
    list(engine.run())
    return engine


def rider_world(*extra):
    """One active rider S1 with address r@t.example, a valid pass for tripA and an agreeing gate."""
    base = [
        staff("s1", "S1"),
        alias("a1", "S1", "r@t.example", start="2026-12-14T07:00+05:30"),
        ticket("m1", "r@t.example", "Pass 3 | Board tripA | %s" % DAY),
        row("d1", "sheet", 1, 5, "2026-12-14T08:00+05:30"),
        row("d2", "marshal", 1, 5, "2026-12-14T08:01+05:30"),
        question("q1", "r@t.example", "2026-12-14T09:00+05:30"),
    ]
    return world(*(base + list(extra)))
