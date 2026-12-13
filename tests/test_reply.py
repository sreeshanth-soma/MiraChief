"""Reading where the rider says they are standing. It only changes the reply's wording ("stay at" /
"walk to" / "board at"), never the four answer groups."""
import unittest

from chief import explain
from chief.explain import rider_gate
from tests.helpers import question, rider_world


class RiderGate(unittest.TestCase):
    def test_phrasings_that_name_one_gate(self):
        cases = {
            "I’m at Gate 4. Where should I go?": 4,
            "i'm at gate 4": 4,
            "AT GATE 4": 4,
            "I'm standing near gate four": 4,
            "at G4 now": 4,
            "gate no. 4": 4,
            "gate number 4": 4,
            "gate #4": 4,
            "gate-4": 4,
            "by gate fourteen": 14,
            "at gate 12, which bus?": 12,
        }
        for text, gate in cases.items():
            with self.subTest(text=text):
                self.assertEqual(rider_gate(text), gate)

    def test_the_four_real_questions(self):
        self.assertEqual(rider_gate("I’m at Gate 4. Where should I go?"), 4)
        for text in ("Which gate for my shift bus?", "Which gate?", "Where should I board?"):
            with self.subTest(text=text):
                self.assertIsNone(rider_gate(text))

    def test_marked_gate_wins_over_another_mention(self):
        self.assertEqual(rider_gate("They said gate 3 but I'm at gate 4"), 4)

    def test_unclear_means_no_guess(self):
        for text in ("Is it gate 3 or gate 4?", "tailgate 4", "gate for my bus", "", None):
            with self.subTest(text=text):
                self.assertIsNone(rider_gate(text))


class ReplyWording(unittest.TestCase):
    """rider_world: the rider's bus boards at Gate 5 (sheet and confirmation agree)."""

    def reply(self, text):
        e = rider_world(question("q2", "r@t.example", "2026-12-14T09:00+05:30", text=text))
        return explain.reply(e, e.answer("q2"))

    def test_same_gate_in_words_says_stay(self):
        self.assertIn("stay at Gate 5", self.reply("i'm at gate five"))

    def test_other_gate_says_walk(self):
        self.assertIn("walk to Gate 5", self.reply("standing near G2"))

    def test_no_gate_says_board(self):
        self.assertIn("board R1 at Gate 5", self.reply("Which gate?"))

    def test_wording_never_changes_the_answer(self):
        e = rider_world(question("q2", "r@t.example", "2026-12-14T09:00+05:30", text="near gate two"))
        self.assertEqual(e.answer("q2").groups["decision"], e.answer("q1").groups["decision"])


if __name__ == "__main__":
    unittest.main()
