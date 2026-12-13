"""PLAN F5, F6: live changes are safe, idempotent, and incremental == batch."""
import copy
import json
import random
import unittest

from chief.engine import Engine
from chief.load import TABLES, read_events, read_table
from tests.helpers import PILOT, ROOT

FIXTURES = ROOT / "fixtures" / "1000"


def batch(events):
    """Ingest the base data AND the events before answering anything."""
    e = Engine.from_folder(PILOT)
    for table, record in events:
        e.ingest(table, record)
    return {r["q"]: {k: v for k, v in r.items() if k != "q"} for r in e.run()}


def incremental(events):
    """Answer the base data first, then apply the events live."""
    e = Engine.from_folder(PILOT)
    list(e.run())
    statuses, recomputed, changed = e.apply(events)
    return e, statuses, recomputed, changed


def fixture(name):
    return list(read_events(FIXTURES / (name + ".jsonl")))


class Fixtures(unittest.TestCase):
    def assert_same_as_batch(self, events):
        e, *_ = incremental(events)
        self.assertEqual(e.snapshot(), batch(events))

    def test_exact_duplicate_is_a_no_op(self):
        e, statuses, recomputed, changed = incremental(fixture("dup_exact"))
        self.assertEqual([s for _, _, s in statuses], ["duplicate"])
        self.assertEqual((recomputed, changed), ([], []))
        self.assert_same_as_batch(fixture("dup_exact"))

    def test_conflicting_duplicate_is_disputed_reported_and_safe(self):
        events = fixture("dup_conflict")
        e, statuses, recomputed, changed = incremental(events)
        self.assertEqual([s for _, _, s in statuses], ["conflict"])
        self.assertEqual(len(e.store.conflicts), 1)
        self.assertTrue(changed)
        for _, old, new in changed:
            self.assertEqual(old["decision"]["gate"], 7)
            self.assertIsNone(new["decision"]["gate"])      # never a guessed gate: ask the desk
        self.assert_same_as_batch(events)

    def test_forget_twice_applies_once(self):
        events = fixture("forget_twice")
        e, statuses, recomputed, changed = incremental(events)
        self.assertEqual([s for _, _, s in statuses], ["forget", "duplicate"])
        self.assertTrue(all(new["note"] is None and old["note"] is not None for _, old, new in changed))
        self.assertEqual(len(changed), 2)                   # 08:52 and 08:53; 08:43 is before 08:50
        self.assert_same_as_batch(events)

    def test_new_marshal_recomputes_only_that_trip(self):
        events = fixture("new_marshal")
        e, statuses, recomputed, changed = incremental(events)
        trip = events[0][1]["trip"]
        for qid in recomputed:
            self.assertEqual(e.snapshot()[qid]["passage"]["trip"], trip)
        self.assertLess(len(recomputed), len(e.ix.questions) / 10)
        self.assert_same_as_batch(events)

    def test_unforget_is_a_conflict_that_hides_the_note(self):
        note = next(r for r in read_table(PILOT, "notes") if r["forgot"] is not None)
        events = [("notes", dict(note, forgot=None))]
        e, statuses, _, _ = incremental(events)
        self.assertEqual([s for _, _, s in statuses], ["conflict"])
        self.assertTrue(all(a["note"] is None for a in e.snapshot().values()
                            if a["note"] and a["note"]["source"] == note["id"]))
        self.assert_same_as_batch(events)


class RandomMutations(unittest.TestCase):
    """40 random live events across every table: incremental must equal batch every time."""

    def test_random_events(self):
        rng = random.Random(1214)
        base = {t: list(read_table(PILOT, t)) for t in TABLES}
        events = []
        for i in range(40):
            table = rng.choice(["aliases", "staff", "mail", "dispatch", "notes", "dispatch", "mail"])
            rec = copy.deepcopy(rng.choice(base[table]))
            kind = rng.choice(["new", "conflict", "duplicate"])
            if kind == "new":
                rec["id"] = "xrand%07d" % i
            if table == "dispatch":
                rec["gate"] = rng.randint(1, 12) if kind != "duplicate" else rec["gate"]
                rec["at"] = "2026-12-14T08:%02d+05:30" % rng.randint(40, 59)
            elif table == "aliases" and kind != "duplicate":
                rec["start"] = "2026-12-14T08:%02d+05:30" % rng.randint(40, 59)
            elif table == "staff" and kind != "duplicate":
                rec["active"] = not rec["active"]
            elif table == "mail" and kind != "duplicate":
                rec["body"] = "Pass %d | Board %s | 2026-12-14\nchanged" % (rng.randint(1, 30), "trip" + "0" * 12)
            elif table == "notes" and kind != "duplicate":
                rec["forgot"] = "2026-12-14T08:%02d+05:30" % rng.randint(40, 59)
            events.append((table, rec))
        for cut in (1, 7, 40):
            e, *_ = incremental(events[:cut])
            self.assertEqual(e.snapshot(), batch(events[:cut]), "after %d events" % cut)


class DecisionCache(unittest.TestCase):
    def test_cache_hits_and_invalidation(self):
        e = Engine.from_folder(PILOT)
        list(e.run())
        self.assertGreater(e.cache_hits, e.cache_misses)    # 09:00 fan-out shares trips
        events = fixture("new_marshal")
        trip = events[0][1]["trip"]
        e.apply(events)
        for key in e._decisions:
            if key[1] == trip:
                # Anything cached for this trip now was computed after the new record arrived.
                self.assertIn(events[0][1]["id"], {r.id for r in e.ix.dispatch[key[:3]]})

    def test_notes_are_never_cached(self):
        e = Engine.from_folder(PILOT)
        list(e.run())
        blob = json.dumps([[r.id for r in (d.sheet, d.marshal) if r] for d in e._decisions.values()])
        for rows in e.ix.notes.values():
            for n in rows:
                self.assertNotIn(n.id, blob)


if __name__ == "__main__":
    unittest.main()
