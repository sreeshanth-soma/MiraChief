"""PLAN F4, F15, F18: the judges run a changed folder we have never seen."""
import json
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from chief.engine import Engine
from chief.load import TABLES
from tests.helpers import PILOT, ROOT


def rows_of(folder):
    return {r["q"]: r for r in Engine.from_folder(folder).run()}


class UnseenFolders(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="chief-test-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_shuffled_input_gives_identical_answers(self):
        rng = random.Random(14)
        for name in TABLES:
            lines = (PILOT / (name + ".jsonl")).read_text(encoding="utf-8").splitlines()
            rng.shuffle(lines)
            (self.tmp / (name + ".jsonl")).write_text("\n".join(lines) + "\n\n", encoding="utf-8")
        self.assertEqual(rows_of(self.tmp), rows_of(PILOT))

    def test_missing_table_is_empty_not_a_crash(self):
        for name in TABLES:
            if name != "notes":
                shutil.copy(PILOT / (name + ".jsonl"), self.tmp / (name + ".jsonl"))
        rows = rows_of(self.tmp)
        self.assertEqual(len(rows), 1113)
        self.assertTrue(all(r["note"] is None for r in rows.values()))

    def test_damaged_line_is_skipped_not_fatal(self):
        for name in TABLES:
            shutil.copy(PILOT / (name + ".jsonl"), self.tmp / (name + ".jsonl"))
        with (self.tmp / "mail.jsonl").open("a", encoding="utf-8") as f:
            f.write('{"id": "broken", "org": \n[1, 2]\n')
        self.assertEqual(rows_of(self.tmp), rows_of(PILOT))

    def test_one_command_from_repo_root(self):
        out = self.tmp / "out.jsonl"
        subprocess.run([sys.executable, "-m", "chief", "run", str(PILOT), "--out", str(out)],
                       cwd=ROOT, check=True, capture_output=True)
        first = json.loads(out.read_text(encoding="utf-8").splitlines()[0])
        self.assertEqual(sorted(first), ["decision", "identity", "note", "passage", "q"])

    def test_checks_file_is_never_opened(self):
        # Behavioural proof: record every file the engine opens while loading the pilot.
        opened, real_open = [], Path.open

        def spy(self, *args, **kwargs):
            opened.append(self.name)
            return real_open(self, *args, **kwargs)

        with mock.patch.object(Path, "open", spy):
            Engine.from_folder(PILOT)
        self.assertEqual(sorted(opened), sorted(name + ".jsonl" for name in TABLES))
        self.assertNotIn("checks.jsonl", opened)


class NoHardcodedData(unittest.TestCase):
    """F15: data tokens must never appear in the solver source."""
    PATTERNS = [r"U0\d{4}", r"trip[0-9a-f]{12}", r"\bx[0-9a-f]{12}\b", r"\bR0\d\d\b", r"Gate \d",
                r"2026-12-1\d", r"mira\.sen", r"Robin", r"09:10"]

    def test_solver_source_has_no_data_literals(self):
        offenders = []
        for path in sorted((ROOT / "chief").glob("*.py")):
            text = path.read_text(encoding="utf-8")
            for pattern in self.PATTERNS:
                for match in re.finditer(pattern, text):
                    line = text[:match.start()].count("\n") + 1
                    offenders.append("%s:%d %s" % (path.name, line, match.group(0)))
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
