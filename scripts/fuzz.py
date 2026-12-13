"""Random changed datasets: the entry and the independent baseline must agree on every answer.

Each round copies the pilot, picks random riders who ask questions, and changes their records at
the edges where rule code usually breaks:
  - times exactly at, or one minute either side of, the question time; open-ended windows
  - the same instant written in another time zone (+05:30, +00:00, Z, -04:00, +09:00)
  - tied pass numbers and tied send times; near-miss ticket lines; sender spelling
  - addresses moving to another person, or shared by two; inactive staff rows
  - tied sheet/confirmation revisions, drafts, kinds, gates, cut-off rows, other days and trips
  - note windows and ties; logins in other capitals or with spaces
Then it runs both solvers on the changed folder and compares the four groups for every question.

It can't find a rule both programs read the same wrong way, or a bug in the shared time parser:
only the organisers' checker can judge those.

usage: python3 scripts/fuzz.py [--rounds 40] [--seed 1] [--riders 80] [--source data/1000/shuttle]
"""
import argparse
import copy
import json
import random
import re
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import baseline  # noqa: E402
from chief.engine import Engine  # noqa: E402

TABLES = ("staff", "aliases", "mail", "dispatch", "notes", "questions")
GROUPS = ("identity", "passage", "decision", "note")
ZONES = [timezone(timedelta(hours=5, minutes=30)), timezone.utc, "Z",
         timezone(timedelta(hours=-4)), timezone(timedelta(hours=9))]
FIRST = re.compile(r"Pass ([0-9]+) \| (?:Board (\S+)|Cancel) \| (\S+)")


def when(text):
    text = text.strip()
    return datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)


def write_time(rng, moment):
    zone = rng.choice(ZONES)
    if zone == "Z":
        return moment.astimezone(timezone.utc).isoformat(timespec="minutes").replace("+00:00", "Z")
    return moment.astimezone(zone).isoformat(timespec="minutes")


class Round:
    def __init__(self, rng, data):
        self.rng, self.d = rng, data
        self.ids = {r["id"] for t in TABLES for r in data[t]}

    def new_id(self):
        while True:
            rid = "xf%011x" % self.rng.getrandbits(44)
            if rid not in self.ids:
                self.ids.add(rid)
                return rid

    def focus(self, q):
        """The records that can matter to this question's rider."""
        d, org, login = self.d, q["org"], q["login"].strip().lower()
        staffs = {a["staff"] for a in d["aliases"] if a["org"] == org and a["email"].strip().lower() == login}
        aliases = [a for a in d["aliases"] if a["org"] == org and a["staff"] in staffs]
        addrs = {a["email"].strip().lower() for a in aliases}
        mail = [m for m in d["mail"] if m["org"] == org and m["to"].strip().lower() in addrs]
        trips = set()
        for m in mail:
            hit = FIRST.match((m.get("body") or "").split("\n", 1)[0])
            if hit and hit.group(2):
                trips.add(hit.group(2))
        return {"q": q, "org": org, "staffs": sorted(staffs), "aliases": aliases, "mail": mail,
                "tickets": [m for m in mail if FIRST.match((m.get("body") or "").split("\n", 1)[0])],
                "dispatch": [r for r in d["dispatch"] if r["org"] == org and r["trip"] in trips],
                "notes": [n for n in d["notes"] if n["org"] == org and n["owner"] in staffs],
                "staff": [s for s in d["staff"] if s["org"] == org and s["staff"] in staffs]}

    def anchor(self, f):
        return when(f["q"]["at"]) + timedelta(minutes=self.rng.choice((-1, 0, 0, 0, 1)))

    # ------------------------------------------------------------------ mutations
    def m_time_edge(self, f):
        fields = [(a, k) for a in f["aliases"] for k in ("start", "end")]
        fields += [(m, k) for m in f["mail"] for k in ("sent", "received")]
        fields += [(r, k) for r in f["dispatch"] for k in ("at", "access_ends")]
        fields += [(n, k) for n in f["notes"] for k in ("start", "forgot")]
        if not fields:
            return
        rec, key = self.rng.choice(fields)
        if key in ("end", "access_ends", "forgot") and self.rng.random() < 0.25:
            rec[key] = None                       # open-ended window
        else:
            rec[key] = write_time(self.rng, self.anchor(f))

    def m_reencode(self, f):
        pool = f["aliases"] + f["mail"] + f["dispatch"] + f["notes"] + [f["q"]]
        rec = self.rng.choice(pool)
        for key in ("start", "end", "sent", "received", "at", "access_ends", "forgot"):
            if isinstance(rec.get(key), str):
                rec[key] = write_time(self.rng, when(rec[key]))

    def _set_line(self, mail, line):
        rest = (mail.get("body") or "").split("\n", 1)
        mail["body"] = line + ("\n" + rest[1] if len(rest) > 1 else "")

    def m_pass_tie(self, f):
        tickets = f["tickets"]
        if len(tickets) < 2:
            return
        a, b = self.rng.sample(tickets, 2)
        hit_a = FIRST.match(a["body"].split("\n", 1)[0])
        hit_b = FIRST.match(b["body"].split("\n", 1)[0])
        if not (hit_a and hit_b):
            return
        line_b = b["body"].split("\n", 1)[0]
        self._set_line(b, "Pass %s" % hit_a.group(1) + line_b[len("Pass %s" % hit_b.group(1)):])
        if self.rng.random() < 0.5:
            b["sent"] = a["sent"]                 # full tie: only the ID can decide

    def m_line_variant(self, f):
        if not f["tickets"]:
            return
        mail = self.rng.choice(f["tickets"])
        line = mail["body"].split("\n", 1)[0]
        hit = FIRST.match(line)
        if not hit:
            return
        n, trip, day = hit.group(1), hit.group(2), hit.group(3)
        other_day = (datetime.fromisoformat(day) - timedelta(days=1)).date().isoformat() if re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day) else day
        variants = [
            "Pass 0%s | Board %s | %s" % (n, trip, day) if trip else line,
            "Pass %s |  Board %s | %s" % (n, trip, day) if trip else line,
            "pass %s | Board %s | %s" % (n, trip, day) if trip else line,
            line + " ",
            "Pass %s | Cancel | %s" % (n, day),
            "Pass %s | Board %s | %s" % (n, trip or "tripx", other_day),
            "Pass %d | Board %s | %s" % (int(n) + 10, trip, day) if trip else line,
            "  " + line,
        ]
        self._set_line(mail, self.rng.choice(variants))

    def m_sender(self, f):
        if not f["mail"]:
            return
        mail = self.rng.choice(f["mail"])
        mail["sender"] = self.rng.choice(["TICKETS@TAMARIND.EXAMPLE", " tickets@tamarind.example ",
                                          "tickets@tamarind-ops.example", "tickets@tamarind.example.com",
                                          "tickets@tamarind.example"])

    def m_ownership(self, f):
        if not f["aliases"]:
            return
        alias = self.rng.choice(f["aliases"])
        others = [s["staff"] for s in self.d["staff"] if s["org"] == f["org"] and s["staff"] not in f["staffs"]]
        if not others:
            return
        other = self.rng.choice(others)
        if self.rng.random() < 0.5:
            alias["staff"] = other                # the address now belongs to someone else
        else:
            twin = dict(alias, id=self.new_id(), staff=other)   # shared: two owners at once
            twin["start"] = write_time(self.rng, self.anchor(f) - timedelta(minutes=self.rng.choice((0, 30, 600))))
            self.d["aliases"].append(twin)

    def m_active(self, f):
        if not f["staff"]:
            return
        row = self.rng.choice(f["staff"])
        if self.rng.random() < 0.5:
            row["active"] = not row["active"]
        else:
            self.d["staff"].append(dict(row, id=self.new_id(), active=False))

    def m_dispatch(self, f):
        rows = f["dispatch"]
        if not rows:
            return
        row = self.rng.choice(rows)
        other = self.rng.choice(rows)
        pick = self.rng.randrange(8)
        if pick == 0:
            row["revision"], row["at"] = other["revision"], other["at"]     # tie: only the ID decides
        elif pick == 1:
            row["status"] = self.rng.choice(["approved", "draft", "confirmed", "Approved", "cancelled"])
        elif pick == 2:
            row["kind"] = "marshal" if row["kind"] == "sheet" else "sheet"
        elif pick == 3:
            row["gate"] = other["gate"] if self.rng.random() < 0.7 else self.rng.randrange(1, 13)
        elif pick == 4:
            row["access_ends"] = row["at"]                                     # cut off when posted
        elif pick == 5:
            row["day"] = (when(row["at"]) - timedelta(days=1)).astimezone(ZONES[0]).date().isoformat()
        elif pick == 6:
            row["trip"] = other["trip"]
        else:
            row["revision"] = other["revision"]

    def m_note(self, f):
        notes = f["notes"]
        if not notes:
            return
        n = self.rng.choice(notes)
        pick = self.rng.randrange(4)
        if pick == 0 and len(notes) > 1:
            n["start"] = self.rng.choice(notes)["start"]                       # tie on start
        elif pick == 1:
            n["forgot"] = n["start"]                                            # never visible
        elif pick == 2:
            n["forgot"] = None
        else:
            n["start"] = write_time(self.rng, self.anchor(f))
            if self.rng.random() < 0.5 and f["staffs"]:
                self.d["notes"].append(dict(n, id=self.new_id(), text="Extra note %d" % self.rng.randrange(99)))

    def m_question(self, f):
        q = f["q"]
        pick = self.rng.randrange(3)
        if pick == 0:
            q["login"] = self.rng.choice([q["login"].upper(), " %s " % q["login"], q["login"].title()])
        elif pick == 1:
            q["at"] = write_time(self.rng, when(q["at"]))
        else:
            q["at"] = write_time(self.rng, when(q["at"]) + timedelta(minutes=self.rng.choice((-1, 1))))

    MUTATIONS = ("m_time_edge", "m_time_edge", "m_reencode", "m_pass_tie", "m_line_variant", "m_sender",
                 "m_ownership", "m_active", "m_dispatch", "m_dispatch", "m_note", "m_question")

    def mutate(self, riders):
        questions = [q for q in self.d["questions"]]
        for q in self.rng.sample(questions, min(riders, len(questions))):
            f = self.focus(q)
            for _ in range(self.rng.randrange(2, 7)):
                getattr(self, self.rng.choice(self.MUTATIONS))(f)


def read_folder(folder):
    out = {}
    for t in TABLES:
        with (Path(folder) / (t + ".jsonl")).open(encoding="utf-8") as f:
            out[t] = [json.loads(line) for line in f if line.strip()]
    return out


def write_folder(folder, data):
    folder.mkdir(parents=True, exist_ok=True)
    for t in TABLES:
        with (folder / (t + ".jsonl")).open("w", encoding="utf-8") as f:
            for r in data[t]:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")


def compare(folder):
    engine = Engine.from_folder(folder)
    entry = {row["q"]: row for row in engine.run()}
    tables = baseline.load(folder)
    diffs = []
    for q in tables["questions"]:
        base = baseline.answer(tables, q)
        mine = entry[q["id"]]
        for g in GROUPS:
            if mine[g] != base[g]:
                diffs.append((q["id"], g, mine[g], base[g]))
    return len(tables["questions"]), diffs, engine.malformed


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--rounds", type=int, default=40)
    cli.add_argument("--seed", type=int, default=1)
    cli.add_argument("--riders", type=int, default=80, help="riders whose records are changed per round")
    cli.add_argument("--source", default=str(ROOT / "data" / "1000" / "shuttle"))
    cli.add_argument("--keep", default=None, help="folder to keep the first failing dataset in")
    args = cli.parse_args()

    original = read_folder(args.source)
    work = Path(tempfile.mkdtemp(prefix="chief-fuzz-"))
    total_q = total_diffs = failing = 0
    try:
        for n in range(args.rounds):
            rng = random.Random(args.seed * 100003 + n)
            data = copy.deepcopy(original)
            Round(rng, data).mutate(args.riders)
            folder = work / ("round%03d" % n)
            write_folder(folder, data)
            count, diffs, malformed = compare(folder)
            total_q += count
            total_diffs += len(diffs)
            status = "ok" if not diffs else "%d MISMATCHES" % len(diffs)
            print("round %3d  seed %d  %d questions  %s%s" % (
                n, args.seed, count, status, "  (%d malformed records)" % len(malformed) if malformed else ""),
                flush=True)
            for qid, g, mine, base in diffs[:5]:
                print("    %s %-8s entry=%s\n    %s %-8s base =%s" % (qid, g, json.dumps(mine), "", "", json.dumps(base)))
            if diffs:
                failing += 1
                if args.keep and failing == 1:
                    shutil.copytree(folder, args.keep, dirs_exist_ok=True)
                    print("    kept in %s" % args.keep)
            shutil.rmtree(folder, ignore_errors=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print("\n%d rounds, %d questions compared, %d group mismatches in %d rounds" % (
        args.rounds, total_q, total_diffs, failing))
    return 1 if total_diffs else 0


if __name__ == "__main__":
    sys.exit(main())
