"""Make five changed copies of a data folder, one mutation each (PLAN Phase 5, F14).

The checker can't grade a changed folder (its fingerprints won't match), so
tests/test_changed_cases.py asserts the expected outcome of each one instead. Records are found
by rule from the rider who logs in as LOGIN, so nothing about the base answer is assumed:

  m1_delay_confirmation  the confirmation in force at the last question moves to 08:56
                         -> 08:53 and 08:54 must say "ask the desk"; 09:00 gets the gate back
  m2_other_gate          that sheet and confirmation both say Gate 11
                         -> from 08:53 the answer is Gate 11 (proves no gate is hardcoded)
  m3_reassign_address    the login moves to another active person at 08:45, and a question is
                         added from the rider's other live address
                         -> the old pass stays with the rider; the new owner gets nothing from it
  m4_forget_earlier      the rider's note is forgotten at 08:50
                         -> present at 08:43, gone from 08:52
  m5_new_pass            a Pass 8 for another trip arrives at 08:50
                         -> from 08:52 the passage switches to it, with that trip's route

checks.jsonl is never copied.

usage: python3 scripts/make_changed_case.py <src folder> <dst folder> [--login LOGIN]
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from chief import config, resolve  # noqa: E402
from chief.engine import Engine  # noqa: E402
from chief.load import TABLES, read_table  # noqa: E402
from chief.timeutil import local, service_day  # noqa: E402


def at_clock(moment, hh, mm):
    return local(moment).replace(hour=hh, minute=mm).isoformat(timespec="minutes")


def load_raw(folder):
    return {t: list(read_table(folder, t, warn=False)) for t in TABLES}


def write_folder(dst, tables, manifest):
    dst.mkdir(parents=True, exist_ok=True)
    for name, rows in tables.items():
        with (dst / (name + ".jsonl")).open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    (dst / "MUTATION.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def edit(rows, record_id, **changes):
    for r in rows:
        if r["id"] == record_id:
            r.update(changes)
            return r
    raise KeyError(record_id)


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("src", type=Path)
    cli.add_argument("dst", type=Path)
    cli.add_argument("--login", default="mira.sen@tamarind.example")
    args = cli.parse_args()

    e = Engine.from_folder(args.src)
    list(e.run())
    asks = sorted((q for q in e.ix.questions.values() if q.login.lower() == args.login), key=lambda q: q.at)
    first, last = asks[0], e.answer(asks[-1].id)
    org, day = first.org, service_day(first.at)
    me, my_alias = last.identity.alias.staff, last.identity.alias
    sheet, marshal, ticket = last.decision.sheet, last.decision.marshal, last.passage.mail

    # m1: delay the confirmation in force
    t = load_raw(args.src)
    edit(t["dispatch"], marshal.id, at=at_clock(first.at, 8, 56))
    write_folder(args.dst / "m1_delay_confirmation", t, {"login": args.login, "moved": marshal.id, "to": "08:56"})

    # m2: another gate on both the sheet and the confirmation
    t = load_raw(args.src)
    edit(t["dispatch"], sheet.id, gate=11)
    edit(t["dispatch"], marshal.id, gate=11)
    write_folder(args.dst / "m2_other_gate", t, {"login": args.login, "sheet": sheet.id, "marshal": marshal.id, "gate": 11})

    # m3: the login changes hands at 08:45; add a question from the rider's other live address
    t = load_raw(args.src)
    edit(t["aliases"], my_alias.id, end=at_clock(first.at, 8, 45))
    newcomer = sorted(k for (o, k), rows in e.ix.staff.items()
                      if o == org and k != me and resolve.staff_active(e.ix, o, k))[0]
    t["aliases"].append({"id": "xc0ffee000003", "org": org, "staff": newcomer, "email": my_alias.email,
                         "start": at_clock(first.at, 8, 45), "end": None})
    other = sorted(a.email for a in e.ix.aliases_by_staff[(org, me)]
                   if a.email != my_alias.email and resolve.owner_at(e.ix, org, a.email, asks[-1].at) is not None
                   and resolve.owner_at(e.ix, org, a.email, asks[-1].at).staff == me)[0]
    t["questions"].append({"id": "xc0ffee00003q", "org": org, "login": other,
                           "at": at_clock(first.at, 9, 0), "text": "Which gate for my shift bus?"})
    write_folder(args.dst / "m3_reassign_address", t, {"login": args.login, "rider": me, "new_owner": newcomer,
                                                        "from": "08:45", "kept_pass": ticket.id,
                                                        "other_address": other, "added_question": "xc0ffee00003q"})

    # m4: forget the note at 08:50
    t = load_raw(args.src)
    note = next(r for r in t["notes"] if r["org"] == org and r["owner"] == me)
    edit(t["notes"], note["id"], forgot=at_clock(first.at, 8, 50))
    write_folder(args.dst / "m4_forget_earlier", t, {"login": args.login, "note": note["id"], "forgot": "08:50"})

    # m5: a higher pass for another trip that has an approved sheet
    t = load_raw(args.src)
    trips = sorted({r.trip for (o, _, d), rows in e.ix.dispatch.items() if o == org and d == day
                    for r in rows if r.kind == config.SHEET_KIND and r.status == config.SHEET_OK
                    and r.trip != ticket.trip})
    other_trip = trips[0]
    t["mail"].append({"id": "xc0ffee000005", "org": org, "sender": config.TICKET_SENDER, "to": my_alias.email,
                      "sent": at_clock(first.at, 8, 50), "received": at_clock(first.at, 8, 50),
                      "subject": "Your bus has changed", "body": "Pass %d | Board %s | %s\nNew route." % (
                          ticket.pass_no + 1, other_trip, day), "thread": "tc0ffee"})
    write_folder(args.dst / "m5_new_pass", t, {"login": args.login, "mail": "xc0ffee000005", "trip": other_trip,
                                                "pass": ticket.pass_no + 1})
    print("wrote 5 changed folders under %s" % args.dst)


if __name__ == "__main__":
    main()
