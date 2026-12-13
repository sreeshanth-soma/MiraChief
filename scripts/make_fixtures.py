"""Build the four replay fixtures from a data folder (default: the pilot).

Records are located by rule (the rider who logs in as LOGIN, the trip their pass names, the
confirmation in force at 09:00), so this works on any folder that has that rider.

  fixtures/<size>/dup_exact.jsonl     an identical copy of the confirmation in force -> nothing changes
  fixtures/<size>/dup_conflict.jsonl  same ID, different gate -> disputed: gate null + desk alert
  fixtures/<size>/forget_twice.jsonl  the rider forgets their note at 08:50, sent twice -> applied once
  fixtures/<size>/new_marshal.jsonl   a later confirmation with another gate -> only that trip recomputes

usage: python3 scripts/make_fixtures.py [folder] [--login LOGIN] [--out fixtures/1000]
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from chief.engine import Engine  # noqa: E402
from chief.load import read_table  # noqa: E402
from chief.timeutil import local  # noqa: E402


def at_clock(moment, hh, mm):
    """Same India-time day as `moment`, at hh:mm, as an ISO string."""
    return local(moment).replace(hour=hh, minute=mm).isoformat(timespec="minutes")


def raw_by_id(folder, table, record_id):
    return next(r for r in read_table(folder, table) if r["id"] == record_id)


def write(path, events):
    path.write_text("".join(json.dumps({"table": t, "record": r}, ensure_ascii=False) + "\n" for t, r in events),
                    encoding="utf-8")
    print("wrote %s (%d event%s)" % (path, len(events), "" if len(events) == 1 else "s"))


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("folder", nargs="?", default="data/1000/shuttle", type=Path)
    cli.add_argument("--login", default="mira.sen@tamarind.example")
    cli.add_argument("--out", default="fixtures/1000", type=Path)
    args = cli.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    engine = Engine.from_folder(args.folder)
    list(engine.run())
    asks = sorted((q for q in engine.ix.questions.values() if q.login.lower() == args.login), key=lambda q: q.at)
    latest = engine.answer(asks[-1].id)
    marshal = raw_by_id(args.folder, "dispatch", latest.decision.marshal.id)
    owner = latest.identity.alias.staff
    note = next(r for r in read_table(args.folder, "notes") if r["owner"] == owner and r["org"] == asks[0].org)

    write(args.out / "dup_exact.jsonl", [("dispatch", dict(marshal))])
    conflicting_gate = 5 if marshal["gate"] != 5 else 6
    write(args.out / "dup_conflict.jsonl", [("dispatch", dict(marshal, gate=conflicting_gate))])
    forget = dict(note, forgot=at_clock(asks[0].at, 8, 50))
    write(args.out / "forget_twice.jsonl", [("notes", forget), ("notes", dict(forget))])
    newer = dict(marshal, id=marshal["id"][:-4] + "beef", revision=int(marshal["revision"]) + 1,
                 gate=int(marshal["gate"]) + 2, at=at_clock(asks[0].at, 8, 55), access_ends=None)
    write(args.out / "new_marshal.jsonl", [("dispatch", newer)])


if __name__ == "__main__":
    main()
