"""PLAN.md Phase 3: Mira's morning on the pilot, and every decoy rejected for its own reason."""
import unittest

from chief import resolve
from chief.timeutil import parse
from tests.helpers import pilot, questions_for, rollout

MIRA = "mira.sen@tamarind.example"
TRIP, DAY = "trip26344870def3", "2026-12-14"

#        t       gate  sheet            marshal          note present
TABLE = [("08:43", 4, "x818322a79ee7", "xd05aec2f7ba4", True),
         ("08:52", None, "xbc3fdffec541", None, True),
         ("08:53", 7, "xbc3fdffec541", "x05a9ea6c97a7", True),
         ("08:54", 7, "xbc3fdffec541", "x05a9ea6c97a7", False),
         ("09:00", 7, "xbc3fdffec541", "x05a9ea6c97a7", False),
         ("09:03", 7, "xbc3fdffec541", "x05a9ea6c97a7", False)]


def mira_answers():
    e = pilot()
    return {q.at.strftime("%H:%M"): e.answer(q.id) for q in questions_for(e, MIRA)}


def decision_at(clock):
    return resolve.decision(pilot().ix, "TW", TRIP, DAY, parse("2026-12-14T%s+05:30" % clock))


class MiraTimeline(unittest.TestCase):
    def test_table(self):
        answers = mira_answers()
        self.assertEqual(sorted(answers), [row[0] for row in TABLE])
        for clock, gate, sheet, marshal, has_note in TABLE:
            g = answers[clock].groups
            self.assertEqual(g["identity"]["staff"], "U00803", clock)
            self.assertEqual(g["decision"], {"route": "R017", "gate": gate, "sheet": sheet, "marshal": marshal}, clock)
            self.assertEqual(g["note"] is not None, has_note, clock)
            if has_note:
                self.assertEqual(g["note"], {"source": "xca8acd885385", "text": "Wait by the blue kiosk"})

    def test_what_changes_in_the_minute_after_852(self):
        before, after = decision_at("08:52"), decision_at("08:53")
        self.assertEqual((before.sheet.gate, before.marshal, before.gate), (7, None, None))
        self.assertEqual((after.sheet.gate, after.marshal.gate, after.gate), (7, 7, 7))


class Decoys(unittest.TestCase):
    """Each decoy is rejected for its own reason, not by luck."""

    def test_13_december_marshal_rev_10_is_another_day(self):
        e = pilot()
        rows = {r.id: r for r in e.ix.dispatch[("TW", TRIP, "2026-12-13")]}
        self.assertIn("x8869a9472cb7", rows)                       # lives under another day's key
        self.assertNotIn("x8869a9472cb7", {r.id for r in e.ix.dispatch[("TW", TRIP, DAY)]})

    def test_zz_sheet_rev_9_is_another_org(self):
        e = pilot()
        self.assertIn("xcba7d14d3b56", {r.id for r in e.ix.dispatch[("ZZ", TRIP, DAY)]})
        for clock in ("08:53", "09:00"):
            ids = {r.id for r, _ in decision_at(clock).set_aside}
            self.assertNotIn("xcba7d14d3b56", ids, "other-org rows must not even appear as rejected")

    def test_marshal_rev_7_with_at_equal_access_ends_is_never_visible(self):
        reasons = {r.id: why for r, why in decision_at("08:54").set_aside}
        self.assertEqual(reasons["x48ad3e255b7f"], "access ended")
        for clock in ("08:54", "09:00"):
            self.assertNotEqual(decision_at(clock).marshal.id, "x48ad3e255b7f")

    def test_draft_sheet_rev_6_is_not_approved(self):
        reasons = {r.id: why for r, why in decision_at("09:00").set_aside}
        self.assertEqual(reasons["x9939a2907a80"], "sheet is draft, not approved")

    def test_sheet_rev_8_at_910_is_future_and_invisible(self):
        d = decision_at("09:03")
        self.assertEqual(d.sheet.id, "xbc3fdffec541")
        self.assertNotIn("xfe35abba3ce1", {r.id for r, _ in d.set_aside}, "future rows must not appear at all")
        # At 09:10 it exists: sheet rev 8 says Gate 4 while the marshal says 7, so ask the desk.
        later = decision_at("09:10")
        self.assertEqual((later.sheet.id, later.marshal.gate, later.gate), ("xfe35abba3ce1", 7, None))

    def test_old_marshal_access_ends_exactly_at_852(self):
        reasons = {r.id: why for r, why in decision_at("08:52").set_aside}
        self.assertEqual(reasons["xd05aec2f7ba4"], "access ended")
        self.assertEqual(decision_at("08:51").marshal.id, "xd05aec2f7ba4")


class RobinAt900(unittest.TestCase):
    def test_robin_on_r070_stays_at_gate_4(self):
        e = rollout()
        robins = [q for q in e.ix.questions.values() if q.login.lower().startswith("robin.kaur.")]
        on_r070 = [e.answer(q.id) for q in robins
                   if e.answer(q.id).groups["decision"] and e.answer(q.id).groups["decision"]["route"] == "R070"]
        self.assertEqual(len(on_r070), 1, "exactly one Robin Kaur resolves to R070")
        self.assertEqual(on_r070[0].groups["decision"]["gate"], 4)
        self.assertEqual(on_r070[0].question.at.strftime("%H:%M"), "09:00")

    def test_mira_in_rollout_at_900_walks_to_7(self):
        e = rollout()
        rows = [e.answer(q.id).groups for q in e.ix.questions.values()
                if q.login.lower() == MIRA and q.at.strftime("%H:%M") == "09:00"]
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["decision"]["route"], rows[0]["decision"]["gate"]), ("R017", 7))


if __name__ == "__main__":
    unittest.main()
