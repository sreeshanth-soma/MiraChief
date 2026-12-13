"""Decision edge cases found by the random-dataset check (scripts/fuzz.py), plus one random round.

GUIDE makes only login addresses case-insensitive, so dispatch `kind` and `status` must match
exactly: "Approved" is not "approved", and an unrecognised status never authorises a gate."""
import copy
import importlib.util
import random
import tempfile
import unittest
from pathlib import Path

from tests.helpers import PILOT, ROOT, rider_world, row


class ExactStatus(unittest.TestCase):
    def test_capitalised_approved_is_not_an_approved_sheet(self):
        e = rider_world(row("d3", "sheet", 2, 9, "2026-12-14T08:30+05:30", status="Approved"))
        d = e.answer("q1").groups["decision"]
        self.assertEqual((d["sheet"], d["gate"]), ("d1", 5))

    def test_capitalised_confirmed_is_not_a_confirmation(self):
        e = rider_world(row("d3", "marshal", 2, 9, "2026-12-14T08:30+05:30", status="Confirmed"))
        d = e.answer("q1").groups["decision"]
        self.assertEqual((d["marshal"], d["gate"]), ("d2", 5))

    def test_unknown_kind_is_ignored(self):
        e = rider_world(row("d3", "Sheet", 3, 9, "2026-12-14T08:30+05:30", status="approved"))
        d = e.answer("q1").groups["decision"]
        self.assertEqual((d["sheet"], d["gate"]), ("d1", 5))


class RandomDataset(unittest.TestCase):
    def test_one_random_round_matches_the_baseline(self):
        spec = importlib.util.spec_from_file_location("fuzz", ROOT / "scripts" / "fuzz.py")
        fuzz = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fuzz)
        data = copy.deepcopy(fuzz.read_folder(PILOT))
        fuzz.Round(random.Random(20261214), data).mutate(150)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "round"
            fuzz.write_folder(folder, data)
            count, diffs, malformed = fuzz.compare(folder)
        self.assertEqual(count, len(data["questions"]))
        self.assertEqual(malformed, [])
        self.assertEqual(diffs[:3], [])


if __name__ == "__main__":
    unittest.main()
