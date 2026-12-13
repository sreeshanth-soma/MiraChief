"""Duplicate and conflict handling (PLAN F5).

Every record is fingerprinted by its canonical JSON (sorted keys, no whitespace), so the same
content in a different key order is still "the same record".

  new ID                         -> NEW        index it
  same ID, same fingerprint      -> DUPLICATE  no-op (replays are idempotent)
  same ID, different fingerprint -> CONFLICT   both versions are disputed; no version is evidence

Why not "keep the first"? GUIDE.md: "Arrival order ... alone prove nothing." Picking either
version would be a guess about which one is true.
"""
import hashlib
import json

NEW, DUPLICATE, CONFLICT = "new", "duplicate", "conflict"


def fingerprint(record):
    canonical = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class Store:
    def __init__(self):
        self._versions = {}   # (table, id) -> list of fingerprints, in arrival order
        self.conflicts = []   # human-readable reports, for the transport desk / operator

    def admit(self, table, record):
        key = (table, record.get("id"))
        print_ = fingerprint(record)
        versions = self._versions.get(key)
        if versions is None:
            self._versions[key] = [print_]
            return NEW
        if print_ in versions:
            return DUPLICATE
        versions.append(print_)
        self.conflicts.append({"table": table, "id": key[1], "versions": len(versions)})
        return CONFLICT

    def is_disputed(self, table, record_id):
        versions = self._versions.get((table, record_id))
        return versions is not None and len(versions) > 1
