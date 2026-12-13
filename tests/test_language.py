"""The optional language layer (--llm). A fake Gemini stands in for the network: these tests never
send anything. What they pin down: plain English costs nothing, nothing personal or factual leaves,
a bad model answer can't change a fact, and the answer path never loads the layer."""
import json
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from chief import explain, language
from chief.language import Language, mask, plain_english, valid_translation
from tests.helpers import PILOT, ROOT, question, rider_world

HINDI_AT_2 = "मैं गेट 2 पर हूँ, कहाँ जाऊँ?"


class FakeGemini:
    """Answers like Gemini: understand -> Hindi and `gate`; translate -> `translate(template)`."""

    def __init__(self, gate=2, translate=lambda t: "[hi] " + t, fail=False):
        self.gate, self.translate, self.fail = gate, translate, fail
        self.sent = []

    def __call__(self, model, key, body):
        self.sent.append(body)
        if self.fail:
            raise urllib.error.URLError("offline")
        system = body["systemInstruction"]["parts"][0]["text"]
        user = body["contents"][0]["parts"][0]["text"]
        if system == language.UNDERSTAND:
            result = {"language": "Hindi", "gate": self.gate}
        else:
            result = {"text": self.translate(user.split("Message: ", 1)[1])}
        return {"candidates": [{"content": {"parts": [{"text": json.dumps(result, ensure_ascii=False)}]}}],
                "usageMetadata": {"promptTokenCount": 40, "candidatesTokenCount": 20}}

    def texts(self):
        return [b["contents"][0]["parts"][0]["text"] for b in self.sent]


def reply_for(text, llm):
    """rider_world: 'Test Rider', bus R1 at Gate 5, leaving 09:10."""
    e = rider_world(question("q2", "r@t.example", "2026-12-14T09:00+05:30", text=text))
    return explain.reply(e, e.answer("q2"), llm)


class PlainEnglish(unittest.TestCase):
    def test_every_question_in_the_kit_costs_nothing(self):
        with (PILOT / "questions.jsonl").open(encoding="utf-8") as f:
            texts = {json.loads(line)["text"] for line in f}
        self.assertTrue(all(plain_english(t) for t in texts), texts)

    def test_other_languages_and_romanised_hindi_are_not_plain(self):
        for text in (HINDI_AT_2, "mera bus kahan hai", "¿Cuál es mi puerta?"):
            with self.subTest(text=text):
                self.assertFalse(plain_english(text))

    def test_english_reply_makes_no_call(self):
        fake = FakeGemini()
        llm = Language(key="k", send=fake)
        self.assertIn("board R1 at Gate 5", reply_for("Which gate?", llm))
        self.assertEqual((fake.sent, llm.calls), ([], 0))


class OtherLanguage(unittest.TestCase):
    def test_hindi_question_gets_a_hindi_reply_with_local_facts(self):
        fake = FakeGemini()
        llm = Language(key="k", send=fake)
        text = reply_for(HINDI_AT_2, llm)
        self.assertTrue(text.startswith("[hi] Test, walk to Gate 5."), text)
        self.assertIn("leaves at 09:10", text)
        self.assertEqual(llm.calls, 2)

    def test_nothing_personal_or_factual_is_sent(self):
        fake = FakeGemini()
        reply_for(HINDI_AT_2, Language(key="k", send=fake))
        question_text, template = fake.texts()
        self.assertEqual(question_text, HINDI_AT_2)
        for secret in ("Test", "R1", "09:10", "r@t.example"):
            self.assertNotIn(secret, template)
        self.assertNotRegex(language._SLOT.sub("", template), r"\d")
        self.assertIn("{NAME}", template)

    def test_cache_means_one_call_per_template_and_none_next_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "c.json"
            fake = FakeGemini()
            llm = Language(key="k", send=fake, cache_path=cache)
            reply_for(HINDI_AT_2, llm)
            reply_for(HINDI_AT_2, llm)
            self.assertEqual((llm.calls, llm.cached), (2, 2))
            again = Language(key="k", send=fake, cache_path=cache)
            reply_for(HINDI_AT_2, again)
            self.assertEqual(again.calls, 0)
            self.assertNotIn("Test", cache.read_text(encoding="utf-8"))


class ModelCannotChangeFacts(unittest.TestCase):
    def check_rejected(self, translate):
        llm = Language(key="k", send=FakeGemini(translate=translate))
        text = reply_for(HINDI_AT_2, llm)
        self.assertTrue(text.startswith("Test, walk to Gate 5."), text)
        self.assertEqual(llm.rejected, 1)
        self.assertEqual([k for k in llm.cache if k.startswith("t|")], [])

    def test_dropped_placeholder_is_rejected(self):
        self.check_rejected(lambda t: t.replace("{2}", ""))

    def test_made_up_number_is_rejected(self):
        self.check_rejected(lambda t: t + " Gate 9.")

    def test_made_up_number_in_another_script_is_rejected(self):
        self.check_rejected(lambda t: t + " ९")

    def test_gate_not_written_in_the_question_is_ignored(self):
        text = reply_for(HINDI_AT_2, Language(key="k", send=FakeGemini(gate=3, translate=lambda t: t)))
        self.assertIn("board R1 at Gate 5", text)

    def test_validator(self):
        template, values = mask("Mira, walk to Gate 7. Your bus R017 leaves at 09:10.", "Mira")
        self.assertEqual(template, "{NAME}, walk to Gate {1}. Your bus {2} leaves at {3}.")
        self.assertEqual(values, {"{1}": "7", "{2}": "R017", "{3}": "09:10"})
        self.assertTrue(valid_translation("{NAME}, गेट {1} पर जाइए। बस {2} {3} बजे।", template))
        self.assertFalse(valid_translation("{NAME}, गेट {1} पर जाइए।", template))
        self.assertFalse(valid_translation("", template))


class Failures(unittest.TestCase):
    def test_network_error_gives_english(self):
        llm = Language(key="k", send=FakeGemini(fail=True))
        self.assertTrue(reply_for(HINDI_AT_2, llm).startswith("Test, board R1 at Gate 5."))
        self.assertEqual(llm.failed, 1)

    def test_no_key_sends_nothing(self):
        fake = FakeGemini()
        llm = Language(key=None, send=fake)
        self.assertTrue(reply_for(HINDI_AT_2, llm).startswith("Test, board R1 at Gate 5."))
        self.assertEqual(fake.sent, [])

    def test_call_cap(self):
        fake = FakeGemini()
        llm = Language(key="k", send=fake, max_calls=1)
        reply_for(HINDI_AT_2, llm)
        self.assertEqual(len(fake.sent), 1)
        self.assertIn("cap", llm.summary())

    def test_key_goes_in_a_header_never_the_url(self):
        captured = []

        def urlopen(request, timeout):
            captured.append(request)
            raise urllib.error.URLError("offline")
        with mock.patch("urllib.request.urlopen", urlopen):
            llm = Language(key="SECRET-KEY")
            llm.understand(HINDI_AT_2)
        self.assertNotIn("SECRET-KEY", captured[0].full_url)
        self.assertEqual(captured[0].get_header("X-goog-api-key"), "SECRET-KEY")
        self.assertNotIn("SECRET-KEY", llm.summary())


class AnswerPath(unittest.TestCase):
    def test_run_never_loads_the_layer_or_the_network(self):
        code = ("import sys, io, contextlib\nfrom chief.__main__ import main\n"
                "with contextlib.redirect_stdout(io.StringIO()): main(['run', %r])\n"
                "print([m for m in ('chief.language', 'urllib.request', 'socket') if m in sys.modules])"
                % str(PILOT))
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True)
        self.assertEqual(out.stdout.strip(), "[]")


if __name__ == "__main__":
    unittest.main()
