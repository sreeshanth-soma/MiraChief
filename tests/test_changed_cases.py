"""PLAN Phase 5: the expected change for each mutation of the pilot. The checker can't grade a
changed folder, so these asserts are the proof that nothing about the base answer is hardcoded."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from chief import resolve
from chief.engine import Engine
from tests.helpers import PILOT, ROOT

LOGIN = "mira.sen@tamarind.example"


class ChangedCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="chief-changed-"))
        subprocess.run([sys.executable, "scripts/make_changed_case.py", str(PILOT), str(cls.tmp)],
                       cwd=ROOT, check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def open(self, name):
        folder = self.tmp / name
        e = Engine.from_folder(folder)
        list(e.run())
        manifest = json.loads((folder / "MUTATION.json").read_text(encoding="utf-8"))
        by_clock = {q.at.strftime("%H:%M"): e.answer(q.id) for q in e.ix.questions.values()
                    if q.login.lower() == LOGIN}
        return e, manifest, by_clock

    def gates(self, by_clock):
        return {k: (a.groups["decision"] or {}).get("gate") for k, a in sorted(by_clock.items())}

    def test_no_checks_file_is_copied(self):
        for folder in self.tmp.iterdir():
            self.assertFalse((folder / "checks.jsonl").exists())

    def test_m1_delayed_confirmation_means_ask_the_desk(self):
        _, _, mira = self.open("m1_delay_confirmation")
        self.assertEqual(self.gates(mira), {"08:43": 4, "08:52": None, "08:53": None, "08:54": None,
                                            "09:00": 7, "09:03": 7})

    def test_m2_other_gate_is_followed(self):
        _, _, mira = self.open("m2_other_gate")
        self.assertEqual(self.gates(mira), {"08:43": 4, "08:52": None, "08:53": 11, "08:54": 11,
                                            "09:00": 11, "09:03": 11})

    def test_m3_reassigned_address_keeps_old_pass_with_old_owner(self):
        e, m, mira = self.open("m3_reassign_address")
        self.assertEqual(mira["08:43"].groups["identity"]["staff"], m["rider"])
        self.assertEqual(mira["08:43"].groups["passage"]["mail"], m["kept_pass"])
        for clock in ("08:52", "08:53", "08:54", "09:00", "09:03"):
            g = mira[clock].groups
            self.assertEqual(g["identity"]["staff"], m["new_owner"], clock)        # the login is theirs now
            self.assertNotEqual((g["passage"] or {}).get("mail"), m["kept_pass"], clock)
        added = e.answer(m["added_question"]).groups                              # F14: the rider asks again
        self.assertEqual(added["identity"]["staff"], m["rider"])
        self.assertEqual(added["passage"]["mail"], m["kept_pass"])
        self.assertEqual(added["decision"]["gate"], 7)

    def test_m4_forget_at_850(self):
        _, m, mira = self.open("m4_forget_earlier")
        present = {k: a.groups["note"] is not None for k, a in sorted(mira.items())}
        self.assertEqual(present, {"08:43": True, "08:52": False, "08:53": False, "08:54": False,
                                   "09:00": False, "09:03": False})

    def test_m5_new_pass_switches_trip(self):
        e, m, mira = self.open("m5_new_pass")
        self.assertNotEqual(mira["08:43"].groups["passage"]["mail"], m["mail"])
        for clock in ("08:52", "08:53", "08:54", "09:00", "09:03"):
            g = mira[clock].groups
            self.assertEqual(g["passage"]["mail"], m["mail"], clock)
            self.assertEqual(g["passage"]["trip"], m["trip"], clock)
            sheet = resolve.decision(e.ix, "TW", m["trip"], "2026-12-14", mira[clock].question.at).sheet
            if sheet is None:
                self.assertIsNone(g["decision"], clock)
            else:
                self.assertEqual(g["decision"]["route"], sheet.route, clock)

    def test_the_one_command_runs_on_a_changed_folder(self):
        out = self.tmp / "m2.jsonl"
        subprocess.run([sys.executable, "-m", "chief", "run", str(self.tmp / "m2_other_gate"), "--out", str(out)],
                       cwd=ROOT, check=True, capture_output=True)
        rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(rows), 1113)


if __name__ == "__main__":
    unittest.main()
