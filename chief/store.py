"""Duplicate and conflict handling (PLAN F5).

Every record is fingerprinted by its canonical JSON (sorted keys, no whitespace), so the same
content in a different key order is still "the same record".

  new ID                          -> NEW        index it
  same ID, same fingerprint       -> DUPLICATE  no-op (replays are idempotent)
  same note ID, only `forgot` set
    or moved earlier              -> FORGET     a legitimate forget: the earliest forgot wins
  same ID, any other difference   -> CONFLICT   disputed; no version is evidence

Why not "keep the first"? GUIDE.md: "Arrival order ... alone prove nothing." Picking either
version would be a guess about which one is true.

Why is a forget special? The story makes forgetting a live event ("a personal note disappears
while people are boarding"), and it only ever tightens privacy. Forgetting moves one way only:
a version that removes `forgot` or moves it later is a CONFLICT, which hides the note.
"""
import hashlib
import json

from .timeutil import parse

NEW, DUPLICATE, FORGET, CONFLICT = "new", "duplicate", "forget", "conflict"


def fingerprint(record):
    canonical = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _tightens_forgot(old, new):
    """True when `new` equals `old` except for an added or earlier `forgot`."""
    if {k: v for k, v in old.items() if k != "forgot"} != {k: v for k, v in new.items() if k != "forgot"}:
        return False
    if new.get("forgot") is None:
        return False
    if old.get("forgot") is None:
        return True
    return parse(new["forgot"]) < parse(old["forgot"])


class Store:
    def __init__(self):
        self._versions = {}   # (table, id) -> [fingerprint, ...] in arrival order
        self._notes = {}      # (table, id) -> current raw note (notes are few; needed for forgets)
        self._disputed = set()
        self.conflicts = []   # reports for a human (the transport desk / operator)
        self.forgets = []     # forgets applied live: (note id) only, never the text

    def admit(self, table, record):
        key = (table, record.get("id"))
        fp = fingerprint(record)
        versions = self._versions.get(key)
        if versions is None:
            self._versions[key] = [fp]
            if table == "notes":
                self._notes[key] = dict(record)
            return NEW
        if fp in versions:
            return DUPLICATE
        versions.append(fp)
        if table == "notes" and key not in self._disputed and _tightens_forgot(self._notes[key], record):
            self._notes[key] = dict(record)
            self.forgets.append(key[1])
            return FORGET
        self._disputed.add(key)
        self.conflicts.append({"table": table, "id": key[1], "versions": len(versions)})
        return CONFLICT

    def current_note(self, record_id):
        return self._notes[("notes", record_id)]

    def is_disputed(self, table, record_id):
        return (table, record_id) in self._disputed
