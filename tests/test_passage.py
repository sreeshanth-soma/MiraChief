import unittest

from tests.helpers import DAY, alias, pilot, question, questions_for, rider_world, staff, ticket, world

MIRA = "mira.sen@tamarind.example"


def mira_at(hhmm):
    e = pilot()
    for q in questions_for(e, MIRA):
        if q.at.strftime("%H:%M") == hhmm:
            return e.answer(q.id)
    raise KeyError(hhmm)


class PassageOnPilot(unittest.TestCase):
    def test_mira_holds_pass_7_all_morning(self):
        for hhmm in ("08:43", "08:52", "08:53", "08:54", "09:00", "09:03"):
            p = mira_at(hhmm).groups["passage"]
            self.assertEqual(p, {"mail": "x8856150b7694", "alias": "xbe4f3cfa73f6", "trip": "trip26344870def3"}, hhmm)

    def test_quoted_forward_with_higher_pass_is_rejected(self):
        # Forwarded chat received 08:53 quotes "> Pass 14": wrong sender, and quoted text proves nothing.
        reasons = {m.id: r for m, r in mira_at("08:53").passage.set_aside}
        self.assertEqual(reasons["xea79c7ace5b1"], "not from the ticket sender")

    def test_mail_received_after_t_is_invisible(self):
        # Pass 17 is sent 08:59 but received 09:04, so at 09:03 it must not exist at all.
        ids = {m.id for m, _ in mira_at("09:03").passage.set_aside}
        self.assertNotIn("x1deff55f7fe9", ids)
        self.assertEqual(mira_at("09:03").groups["passage"]["mail"], "x8856150b7694")

    def test_wrong_day_and_decoy_sender_rejected(self):
        reasons = {m.id: r for m, r in mira_at("09:00").passage.set_aside}
        self.assertIn("not " + DAY, reasons["x2278a7fa6ea4"])              # Pass 8 for 13 Dec
        self.assertEqual(reasons["x48d7594004a1"], "not from the ticket sender")  # tickets@tamarind-ops

    def test_old_badge_pass_belongs_to_whoever_held_the_address_when_sent(self):
        # BADGE.825431 became Mira's at 08:30; Priya Rao's Pass 4 was sent to it at 08:04.
        ids = {m.id for m, _ in mira_at("09:00").passage.set_aside}
        self.assertNotIn("xc8949dabd746", ids, "another rider's mail must not appear in Mira's trace")

    def test_other_org_pass_94_is_unreachable(self):
        ids = {m.id for m, _ in mira_at("09:00").passage.set_aside}
        self.assertNotIn("xd715469cb0f3", ids)


class PassageRules(unittest.TestCase):
    def test_numeric_not_string_pass_order(self):
        e = rider_world(ticket("m2", "r@t.example", "Pass 10 | Board tripA | %s" % DAY, sent="2026-12-14T08:05+05:30"),
                        ticket("m3", "r@t.example", "Pass 9 | Board tripA | %s" % DAY, sent="2026-12-14T08:20+05:30"))
        self.assertEqual(e.answer("q1").groups["passage"]["mail"], "m2")

    def test_tie_on_pass_number_goes_to_latest_sent(self):
        e = rider_world(ticket("m2", "r@t.example", "Pass 3 | Board tripB | %s" % DAY, sent="2026-12-14T08:30+05:30"))
        self.assertEqual(e.answer("q1").groups["passage"]["trip"], "tripB")

    def test_cancel_keeps_proof_and_nulls_downstream(self):
        e = rider_world(ticket("m2", "r@t.example", "Pass 4 | Cancel | %s" % DAY, sent="2026-12-14T08:30+05:30"))
        g = e.answer("q1").groups
        self.assertEqual(g["passage"], {"mail": "m2", "alias": "a1", "trip": None})
        self.assertIsNone(g["decision"])
        self.assertIsNone(g["note"])

    def test_no_valid_pass_nulls_downstream(self):
        e = world(staff("s1", "S1"), alias("a1", "S1", "r@t.example"),
                  ticket("m1", "r@t.example", "Pass 3 | Board tripA | 2026-12-13"),
                  question("q1", "r@t.example", "2026-12-14T09:00+05:30"))
        g = e.answer("q1").groups
        self.assertIsNotNone(g["identity"])
        self.assertEqual((g["passage"], g["decision"], g["note"]), (None, None, None))

    def test_address_reassigned_after_send_keeps_pass_with_sender_time_owner(self):
        e = world(staff("s1", "OLD"), staff("s2", "NEW"),
                  alias("a1", "OLD", "x@t.example", start="2026-12-14T07:00+05:30", end="2026-12-14T08:45+05:30"),
                  alias("a2", "NEW", "x@t.example", start="2026-12-14T08:45+05:30"),
                  alias("a3", "OLD", "old2@t.example", start="2026-12-14T07:00+05:30"),
                  ticket("m1", "x@t.example", "Pass 7 | Board tripA | %s" % DAY, sent="2026-12-14T08:40+05:30"),
                  question("qnew", "x@t.example", "2026-12-14T09:00+05:30"),
                  question("qold", "old2@t.example", "2026-12-14T09:00+05:30"))
        self.assertIsNone(e.answer("qnew").groups["passage"])
        self.assertEqual(e.answer("qold").groups["passage"], {"mail": "m1", "alias": "a1", "trip": "tripA"})

    def test_ticket_to_shared_address_counts_for_nobody(self):
        e = world(staff("s1", "S1"), staff("s2", "S2"),
                  alias("a1", "S1", "shared@t.example"), alias("a2", "S2", "shared@t.example"),
                  alias("a3", "S1", "own@t.example"),
                  ticket("m1", "shared@t.example", "Pass 3 | Board tripA | %s" % DAY),
                  question("q1", "own@t.example", "2026-12-14T09:00+05:30"))
        self.assertIsNone(e.answer("q1").groups["passage"])

    def test_first_line_must_fullmatch(self):
        e = world(staff("s1", "S1"), alias("a1", "S1", "r@t.example"),
                  ticket("m1", "r@t.example", "> Pass 3 | Board tripA | %s" % DAY),
                  ticket("m2", "r@t.example", "Pass 3 | Board tripA | %s extra" % DAY),
                  question("q1", "r@t.example", "2026-12-14T09:00+05:30"))
        self.assertIsNone(e.answer("q1").groups["passage"])

    def test_sent_and_received_must_both_be_at_or_before_t(self):
        e = world(staff("s1", "S1"), alias("a1", "S1", "r@t.example"),
                  ticket("m1", "r@t.example", "Pass 3 | Board tripA | %s" % DAY,
                         sent="2026-12-14T09:00+05:30", received="2026-12-14T03:00+00:00"),
                  ticket("m2", "r@t.example", "Pass 4 | Board tripA | %s" % DAY,
                         sent="2026-12-14T08:00+05:30", received="2026-12-14T09:01+05:30"),
                  question("q1", "r@t.example", "2026-12-14T09:00+05:30"))
        self.assertEqual(e.answer("q1").groups["passage"]["mail"], "m1")   # both times exactly at t


if __name__ == "__main__":
    unittest.main()
