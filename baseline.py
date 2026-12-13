"""Naive baseline: the same GUIDE.md rules with no indexes (PLAN F8).

For every question it scans whole tables: all aliases (identity), all aliases again (the asker's
addresses), all mail (tickets), all aliases once more per candidate ticket (sent-time owner), all
dispatch and all notes. It parses timestamps once at load, the same as the entry, so the
comparison measures the lookup strategy and not the parser.

It shares only `timeutil.parse` and the rule constants with the entry. The rule logic is written
again from GUIDE.md, so the two programs agreeing on the checker is also a cross-check of the rules.

usage: python3 baseline.py <folder> [--out FILE]
"""
import argparse
import json
import re
import sys
from pathlib import Path

from chief import config
from chief.timeutil import parse, service_day

LINE = re.compile(r"Pass ([0-9]+) \| (?:Board (\S+)|Cancel) \| ([0-9]{4}-[0-9]{2}-[0-9]{2})", re.ASCII)


def read(folder, name):
    path = Path(folder) / (name + ".jsonl")
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig") as f:
        return [json.loads(line) for line in f if line.strip()]


def load(folder):
    t = {name: read(folder, name) for name in ("aliases", "staff", "mail", "dispatch", "notes", "questions")}
    for a in t["aliases"]:
        a["email"], a["start"], a["end"] = a["email"].strip().lower(), parse(a["start"]), parse(a.get("end"))
    for m in t["mail"]:
        m["to"], m["sent"], m["received"] = m["to"].strip().lower(), parse(m["sent"]), parse(m["received"])
        m["sender"] = (m.get("sender") or "").strip().lower()
    for d in t["dispatch"]:
        d["at"], d["access_ends"] = parse(d["at"]), parse(d.get("access_ends"))
    for n in t["notes"]:
        n["start"], n["forgot"] = parse(n["start"]), parse(n.get("forgot"))
    for q in t["questions"]:
        q["t"] = parse(q["at"])
    return t


def live(start, end, t):
    return start <= t and (end is None or t < end)


def is_active(tables, org, staff):
    rows = [s for s in tables["staff"] if s["org"] == org and s["staff"] == staff]
    return bool(rows) and all(s.get("active") is True for s in rows)


def answer(tables, q):
    org, t, login = q["org"], q["t"], q["login"].strip().lower()
    out = {"identity": None, "passage": None, "decision": None, "note": None}
    rows = [a for a in tables["aliases"] if a["org"] == org and a["email"] == login and live(a["start"], a["end"], t)]
    rows = [a for a in rows if is_active(tables, org, a["staff"])]
    if len(rows) != 1:
        return out
    me = rows[0]["staff"]
    out["identity"] = {"staff": me, "alias": rows[0]["id"]}
    day = service_day(t)
    mine = {a["email"] for a in tables["aliases"] if a["org"] == org and a["staff"] == me}
    best = None
    for m in tables["mail"]:
        if m["org"] != org or m["to"] not in mine or m["sender"] != config.TICKET_SENDER:
            continue
        if m["sent"] > t or m["received"] > t:
            continue
        hit = LINE.fullmatch((m.get("body") or "").split("\n", 1)[0].rstrip("\r"))
        if not hit or hit.group(3) != day:
            continue
        owners = [a for a in tables["aliases"]
                  if a["org"] == org and a["email"] == m["to"] and live(a["start"], a["end"], m["sent"])]
        if len(owners) != 1 or owners[0]["staff"] != me:
            continue
        key = (int(hit.group(1)), m["sent"], m["id"])
        if best is None or key > best[0]:
            best = (key, m, owners[0], hit.group(2))
    if best is None:
        return out
    _, mail, owner, trip = best
    out["passage"] = {"mail": mail["id"], "alias": owner["id"], "trip": trip}
    if trip is None:
        return out
    rows = [d for d in tables["dispatch"] if d["org"] == org and d["trip"] == trip and d["day"] == day
            and live(d["at"], d["access_ends"], t)]
    sheets = [d for d in rows if d["kind"] == config.SHEET_KIND and d["status"] == config.SHEET_OK]
    marshals = [d for d in rows if d["kind"] == config.MARSHAL_KIND and d["status"] == config.MARSHAL_OK]
    rank = lambda d: (int(d["revision"]), d["at"], d["id"])  # noqa: E731
    sheet = max(sheets, key=rank) if sheets else None
    marshal = max(marshals, key=rank) if marshals else None
    if sheet is not None:
        agree = marshal is not None and marshal["gate"] == sheet["gate"]
        out["decision"] = {"route": sheet["route"], "gate": sheet["gate"] if agree else None,
                           "sheet": sheet["id"], "marshal": marshal["id"] if marshal else None}
    notes = [n for n in tables["notes"] if n["org"] == org and n["owner"] == me and live(n["start"], n["forgot"], t)]
    if notes:
        n = max(notes, key=lambda n: (n["start"], n["id"]))
        out["note"] = {"source": n["id"], "text": n["text"]}
    return out


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("folder", type=Path)
    cli.add_argument("--out", type=Path)
    args = cli.parse_args()
    tables = load(args.folder)
    out = open(args.out, "w", encoding="utf-8") if args.out else sys.stdout
    try:
        for q in tables["questions"]:
            out.write(json.dumps(dict(answer(tables, q), q=q["id"]), ensure_ascii=False) + "\n")
    finally:
        if args.out:
            out.close()


if __name__ == "__main__":
    main()
