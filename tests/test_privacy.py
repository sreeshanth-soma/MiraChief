"""PLAN F2, F3: nothing the rider shouldn't see reaches the reply, the trace or the model context.

Generic, not just Mira: every record ID and staff key printed for every pilot question must be one
the asker is allowed to see at that moment.
"""
import contextlib
import io
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from chief import explain, resolve
from chief.__main__ import main as cli
from chief.context import build as build_context
from chief.timeutil import visible
from tests.helpers import PILOT, pilot

RECORD_ID = re.compile(r"\bx[0-9a-f]{12}\b")
STAFF_KEY = re.compile(r"\bU[0-9]{5}\b")


def all_records(engine):
    ix = engine.ix
    out = {}
    for table, buckets in (("aliases", ix.aliases_by_email), ("mail", ix.mail_by_to),
                           ("dispatch", ix.dispatch), ("notes", ix.notes), ("staff", ix.staff)):
        for rows in buckets.values():
            for r in rows:
                out.setdefault(r.id, []).append((table, r))
    return out


def allowed(engine, q, staff, table, rec):
    if rec.org != q.org:
        return False
    t = q.at
    if table == "aliases":
        return rec.staff == staff
    if table == "mail":
        owner = resolve.owner_at(engine.ix, q.org, rec.to, rec.sent)
        return rec.sent <= t and rec.received <= t and owner is not None and owner.staff == staff
    if table == "dispatch":
        return rec.at <= t
    if table == "notes":
        return rec.owner == staff and visible(rec.start, rec.forgot, t)
    return False


class EveryTraceOnlyShowsWhatTheAskerMaySee(unittest.TestCase):
    def test_all_pilot_questions(self):
        e = pilot()
        records = all_records(e)
        checked = 0
        for q in e.ix.questions.values():
            ans = e.answer(q.id)
            staff = ans.identity.alias.staff if ans.identity and ans.identity.alias else None
            text = explain.render(e, q.id, show_context=True)
            for token in STAFF_KEY.findall(text):
                self.assertEqual(token, staff, "another person's staff key in %s" % q.id)
            for token in RECORD_ID.findall(text):
                if token == q.id:
                    continue
                versions = records.get(token)
                self.assertIsNotNone(versions, token)
                self.assertTrue(any(allowed(e, q, staff, table, rec) for table, rec in versions),
                                "%s printed %s (%s) which the asker may not see" % (q.id, token, versions[0][0]))
                checked += 1
        self.assertGreater(checked, 1000)


class ForgottenNotesLeaveNoTrace(unittest.TestCase):
    def test_after_forgot_no_text_or_id_anywhere(self):
        e = pilot()
        forgotten = [n for rows in e.ix.notes.values() for n in rows if n.forgot is not None]
        self.assertTrue(forgotten)
        seen_after = 0
        for q in e.ix.questions.values():
            ans = e.answer(q.id)
            if not (ans.identity and ans.identity.alias):
                continue
            for n in forgotten:
                if n.org == q.org and n.owner == ans.identity.alias.staff and q.at >= n.forgot:
                    seen_after += 1
                    blob = "\n".join([json.dumps(ans.groups, ensure_ascii=False),
                                      explain.render(e, q.id, show_context=True),
                                      json.dumps(build_context(e, q.id), ensure_ascii=False)])
                    self.assertNotIn(n.text, blob, q.id)
                    self.assertNotIn(n.id, blob, q.id)
                    self.assertNotIn("suppressed", blob.lower(), q.id)
        self.assertGreater(seen_after, 0)

    def test_mira_note_present_at_853_gone_at_854(self):
        e = pilot()
        by_clock = {q.at.strftime("%H:%M"): q.id for q in e.ix.questions.values()
                    if q.login.lower() == "mira.sen@tamarind.example"}
        self.assertIn("blue kiosk", json.dumps(build_context(e, by_clock["08:53"])))
        self.assertNotIn("blue kiosk", json.dumps(build_context(e, by_clock["08:54"])))

    def test_replay_log_never_prints_note_content(self):
        tmp = Path(tempfile.mkdtemp(prefix="chief-priv-"))
        try:
            note = next(json.loads(l) for l in (PILOT / "notes.jsonl").read_text(encoding="utf-8").splitlines()
                        if '"owner":"U00803"' in l.replace(" ", ""))
            earlier = dict(note, forgot="2026-12-14T08:50+05:30")
            events = tmp / "forget.jsonl"
            events.write_text(json.dumps({"table": "notes", "record": earlier}) + "\n", encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cli(["replay", str(PILOT), "--events", str(events)])
            log = out.getvalue()
            self.assertIn("note removed", log)                # the 08:52 and 08:53 answers lose the note
            self.assertNotIn(note["text"], log)
            self.assertNotIn(note["id"], log)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class ContextIsMinimal(unittest.TestCase):
    def test_context_never_names_another_person(self):
        e = pilot()
        for q in e.ix.questions.values():
            ctx = json.dumps(build_context(e, q.id))
            staff = {s for s in STAFF_KEY.findall(ctx)}
            self.assertLessEqual(len(staff), 1, q.id)
            self.assertNotIn('"ZZ"', ctx)


if __name__ == "__main__":
    unittest.main()
