"""The time machine: `chief timeline` and the local page. What these pin down: every minute agrees
with the real answer path; the causes name the right records; nothing is stored; and the
privacy rules (nothing later than a minute, no note forgotten by the view's "now", no other rider)
hold in every field."""
import io
import json
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from http.server import HTTPServer

from chief import serve, timeline
from chief.__main__ import main
from chief.engine import Engine
from chief.index import Question
from tests.helpers import (PILOT, alias, note, pilot, question, rider_world, row, staff, ticket)

MIRA = "mira.sen@tamarind.example"


def at(engine, hhmm):
    return timeline.at_minute(hhmm, next(iter(engine.ix.questions.values())).at)


def build(engine, login, start, end, **kw):
    return timeline.build(engine, login, start=at(engine, start), end=at(engine, end), **kw)


def point(tl, hhmm):
    return next(p for p in tl["points"] if p["t"] == hhmm)


class MiraMorning(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tl = timeline.build(pilot(), MIRA)
        cls.changes = {cls.tl["points"][i]["t"]: cls.tl["points"][i] for i in cls.tl["changes"]}

    def test_the_gate_drops_at_0852_because_the_confirmation_expired(self):
        p = self.changes["08:52"]
        self.assertIsNone(p["facts"]["decision"]["gate"])
        self.assertTrue(any("xd05aec2f7ba4" in c and "access ended at 08:52" in c for c in p["causes"]), p["causes"])

    def test_gate_7_at_0853_because_rev_5_was_posted(self):
        p = self.changes["08:53"]
        self.assertEqual(p["facts"]["decision"]["gate"], 7)
        self.assertTrue(any("x05a9ea6c97a7" in c and "posted 08:53" in c for c in p["causes"]), p["causes"])

    def test_pass_17_moves_her_to_another_bus_at_0904(self):
        p = self.changes["09:04"]
        self.assertEqual((p["facts"]["decision"]["route"], p["facts"]["decision"]["gate"]), ("R003", 12))
        self.assertIn("Pass 17", p["causes"][0])
        self.assertTrue(any("previous trip" in c for c in p["causes"]))

    def test_only_the_wording_changes_at_0906(self):
        self.assertIn("go now", self.changes["09:06"]["reply"])
        self.assertIn("leave-by", self.changes["09:06"]["causes"][0])

    def test_quiet_minutes_have_no_causes(self):
        quiet = [p for p in self.tl["points"] if not p["change"]]
        self.assertTrue(quiet)
        self.assertTrue(all(p["causes"] == [] for p in quiet))


class SameAnswerPath(unittest.TestCase):
    def test_answer_as_matches_every_stored_answer(self):
        engine = pilot()
        for qid, q in engine.ix.questions.items():
            if qid in engine.ix.disputed["questions"]:
                continue
            asked = engine.answer_as(Question("timeline", q.org, q.login, q.at, q.text))
            self.assertEqual(asked.groups, engine.answer(qid).groups, qid)

    def test_a_timeline_minute_matches_the_question_asked_then(self):
        engine = pilot()
        for q in sorted(engine.ix.questions.values(), key=lambda q: q.id)[:40]:
            tl = timeline.build(engine, q.login, org=q.org, start=q.at, end=q.at, text=q.text)
            facts, real = tl["points"][0]["facts"], engine.answer(q.id).groups
            for group in ("identity", "passage", "decision"):
                self.assertEqual(facts[group], real[group], (q.id, group))

    def test_nothing_is_stored(self):
        engine = Engine.from_folder(PILOT)
        before = [json.dumps(r, sort_keys=True) for r in engine.run()]
        count = len(engine.ix.questions)
        timeline.build(engine, MIRA)
        self.assertEqual(len(engine.ix.questions), count)
        self.assertEqual([json.dumps(r, sort_keys=True) for r in engine.run()], before)


class Privacy(unittest.TestCase):
    def test_a_note_forgotten_by_now_is_shown_at_no_minute(self):
        e = rider_world(note("n1", "S1", "gate code 4471", start="2026-12-14T08:30+05:30",
                             forgot="2026-12-14T08:50+05:30"))
        dump = json.dumps(build(e, "r@t.example", "08:35", "09:00"), ensure_ascii=False)
        self.assertNotIn("4471", dump)
        self.assertNotIn("n1", dump)

    def test_the_same_note_is_visible_in_a_view_before_it_was_forgotten(self):
        e = rider_world(note("n1", "S1", "gate code 4471", start="2026-12-14T08:30+05:30",
                             forgot="2026-12-14T08:50+05:30"))
        tl = build(e, "r@t.example", "08:35", "08:45")
        self.assertEqual(point(tl, "08:40")["facts"]["note"]["text"], "gate code 4471")

    def test_nothing_after_the_view_appears(self):
        e = rider_world(row("d9", "marshal", 2, 6, "2026-12-14T08:55+05:30"))
        early = json.dumps(build(e, "r@t.example", "08:30", "08:54"))
        self.assertNotIn("d9", early)
        late = build(e, "r@t.example", "08:30", "09:00")
        self.assertIn("d9", " ".join(point(late, "08:55")["causes"]))

    def test_another_riders_records_never_appear(self):
        e = rider_world(
            staff("s2", "S2", name="Other Person"), alias("a2", "S2", "o@t.example"),
            ticket("m2", "o@t.example", "Pass 9 | Board tripA | 2026-12-14"),
            note("n2", "S2", "other private note"))
        dump = json.dumps(build(e, "r@t.example", "08:00", "09:00"), ensure_ascii=False)
        for secret in ("a2", "m2", "n2", "o@t.example", "Other", "other private note"):
            self.assertNotIn(secret, dump)


class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), serve.make_handler(rider_world()))
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def get(self, path):
        try:
            with urllib.request.urlopen(self.base + path, timeout=10) as r:
                return r.status, r.read().decode("utf-8")
        except urllib.error.HTTPError as err:
            return err.code, err.read().decode("utf-8")

    def test_page_and_timeline(self):
        status, page = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn("Time machine", page)
        status, body = self.get("/api/timeline?login=r@t.example&from=08:30&to=08:40")
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(body)["points"]), 11)

    def test_ask_answers_one_question_at_one_minute(self):
        status, body = self.get("/api/ask?login=r@t.example&q=Which+gate%3F&t=08:30")
        self.assertEqual(status, 200)
        answer = json.loads(body)
        self.assertEqual((answer["t"], answer["status"]["label"]), ("08:30", "Gate 5"))
        self.assertIn("Gate 5", answer["reply"])
        status, body = self.get("/api/ask?login=r@t.example&q=Which+gate%3F")
        self.assertEqual(json.loads(body)["t"], "09:00")          # default: when the rider really asked
        for path in ("/api/ask?login=r@t.example", "/api/ask?q=hi", "/api/ask?login=r@t.example&q=hi&t=9am"):
            with self.subTest(path=path):
                self.assertEqual(self.get(path)[0], 400)

    def test_bad_requests_are_400_not_crashes(self):
        for path in ("/api/timeline", "/api/timeline?login=nobody@t.example",
                     "/api/timeline?login=r@t.example&from=8h", "/api/timeline?login=r@t.example&from=00:00&to=23:00"):
            with self.subTest(path=path):
                self.assertEqual(self.get(path)[0], 400)
        self.assertEqual(self.get("/nope")[0], 404)

    def test_listens_on_this_machine_only(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")


class Command(unittest.TestCase):
    def test_cli(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(main(["timeline", str(PILOT), "--login", MIRA]), 0)
            self.assertEqual(main(["timeline", str(PILOT), "--login", "nobody@nowhere.example"]), 2)
        self.assertIn("why: ", out.getvalue())
        self.assertIn("No rider uses the login", err.getvalue())

    def test_a_second_address_of_the_rider_works_too(self):
        e = rider_world(alias("a3", "S1", "second@t.example", start="2026-12-14T08:00+05:30"))
        tl = build(e, "second@t.example", "08:30", "08:30")
        self.assertEqual(tl["points"][0]["facts"]["identity"]["staff"], "S1")


if __name__ == "__main__":
    unittest.main()
