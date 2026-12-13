import unittest

from chief import resolve
from tests.helpers import alias, pilot, question, questions_for, staff, world


class IdentityOnPilot(unittest.TestCase):
    def test_login_case_is_ignored(self):
        e = pilot()
        rows = {q.login: e.answer(q.id).groups["identity"] for q in questions_for(e, "mira.sen@tamarind.example")}
        self.assertIn("MIRA.SEN@TAMARIND.EXAMPLE", rows)
        self.assertEqual(len({(r["staff"], r["alias"]) for r in rows.values()}), 1)
        self.assertEqual(rows["MIRA.SEN@TAMARIND.EXAMPLE"]["staff"], "U00803")

    def test_other_org_alias_for_same_address_is_unreachable(self):
        e = pilot()
        zz = [a for a in e.ix.aliases_by_email[("ZZ", "mira.sen@tamarind.example")]]
        self.assertTrue(zz, "the pilot has a ZZ alias for Mira's address")
        for q in questions_for(e, "mira.sen@tamarind.example"):
            self.assertNotIn(e.answer(q.id).groups["identity"]["alias"], {a.id for a in zz})

    def test_inactive_staff_gives_all_nulls(self):
        e = pilot()
        found = 0
        for q in e.ix.questions.values():
            rows = resolve._alias_rows_at(e.ix, q.org, q.login.lower(), q.at)
            if rows and all(not resolve.staff_active(e.ix, q.org, a.staff) for a in rows):
                found += 1
                self.assertEqual(set(e.answer(q.id).groups.values()), {None}, q.id)
        self.assertGreater(found, 0, "the pilot has questions from inactive staff")

    def test_shared_mailbox_is_not_one_person(self):
        e = pilot()
        found = 0
        for q in e.ix.questions.values():
            rows = resolve._alias_rows_at(e.ix, q.org, q.login.lower(), q.at)
            if len({a.staff for a in rows if resolve.staff_active(e.ix, q.org, a.staff)}) > 1:
                found += 1
                self.assertEqual(e.answer(q.id).identity.reason, "shared")
                self.assertEqual(set(e.answer(q.id).groups.values()), {None})
        self.assertGreater(found, 0, "the pilot has shared shift mailboxes")


class IdentityRules(unittest.TestCase):
    def test_alias_end_equal_to_t_is_not_visible(self):
        e = world(staff("s1", "S1"), alias("a1", "S1", "x@t.example", end="2026-12-14T09:00+05:30"),
                  question("q1", "x@t.example", "2026-12-14T09:00+05:30"),
                  question("q2", "x@t.example", "2026-12-14T08:59+05:30"))
        self.assertIsNone(e.answer("q1").groups["identity"])
        self.assertEqual(e.answer("q2").groups["identity"], {"staff": "S1", "alias": "a1"})

    def test_alias_start_equal_to_t_is_visible(self):
        e = world(staff("s1", "S1"), alias("a1", "S1", "x@t.example", start="2026-12-14T09:00+05:30"),
                  question("q1", "x@t.example", "2026-12-14T03:30+00:00"))
        self.assertEqual(e.answer("q1").groups["identity"]["alias"], "a1")

    def test_other_org_question_never_sees_our_rows(self):
        e = world(staff("s1", "S1"), alias("a1", "S1", "x@t.example"),
                  question("q1", "x@t.example", "2026-12-14T09:00+05:30", org="OTHER"))
        self.assertIsNone(e.answer("q1").groups["identity"])


if __name__ == "__main__":
    unittest.main()
