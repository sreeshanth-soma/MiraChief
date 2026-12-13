"""Optional language layer: Gemini, used as little as possible and never for facts.

Off unless a command gets --llm (explain, actions). `run` and `replay` never import this module, so
the four answer groups, the checker score and the timings cannot depend on it.

What it does, and only this:
  understand  a question that isn't plain English -> (language, the gate the rider says they're at)
  translate   a finished English reply -> that language

How usage is kept down:
  - A plain-English question makes no call. All 12,238 questions in the kit are plain English.
  - A reply is masked before it leaves: the rider's first name becomes {NAME}, and every number,
    route or time becomes {1}, {2}... Riders on different buses share one template, so each
    (template, language) pair is sent once. Questions are cached by a hash of their masked text.
  - Answers go to a cache file, so running the same command again makes no calls.
  - At most config.LLM_MAX_CALLS calls per command; past that, replies stay in English.

How facts are protected:
  - The model never sees a name, gate, route, time, login, note or mail.
  - A translation must hold exactly the same placeholders and no digits of its own. Otherwise it
    is thrown away and the English reply is used.
  - A gate the model reads from a question counts only if that number is written in the question
    in digits. Otherwise the reply uses the neutral "board at Gate N" wording.
  - Any failure (no key, network, quota, bad JSON) gives the English reply. Nothing raises.

Key: the GEMINI_API_KEY environment variable, or the file named by MIRA_GEMINI_KEY_FILE (default
~/.config/mira-chief/gemini_key). It travels in a request header, never in the URL, and is never
printed or written anywhere.
"""
import hashlib
import json
import os
import re
import urllib.request
from pathlib import Path

from . import config

ENGLISH = "English"
CACHE = Path(__file__).resolve().parent.parent / ".cache" / "language.json"
KEY_FILE = Path.home() / ".config" / "mira-chief" / "gemini_key"

# A question with only ASCII letters and at least one of these words is answered without a call.
PLAIN_WORDS = frozenset(
    "which where what when how should could can will my i i'm im am at the is for go board to me do "
    "please shift".split())
_WORDS = re.compile(r"[a-z']+")
_FACT = re.compile(r"[A-Za-z]*\d+(?::\d+)*[A-Za-z]*")     # a gate, route, time or count in a reply
_SLOT = re.compile(r"\{(?:NAME|[0-9]+)\}")
_DIGITS = re.compile(r"\d+")                              # any script's digits, e.g. Devanagari too
_LANGUAGE = re.compile(r"[A-Za-z][A-Za-z ()-]{0,39}")
_MODEL = re.compile(r"[A-Za-z0-9.-]+")

UNDERSTAND = (
    "You read one question a shuttle rider sent to a transport assistant. Reply with JSON only: "
    '{"language": the English name of the language it is written in, "gate": the gate number the '
    "rider says they are standing at, as an integer, or null if they don't say}. "
    "{NAME} stands for the rider's name.")
TRANSLATE = (
    "You translate one short message from a shuttle transport assistant to a rider. Translate it "
    "into the language given, plainly and politely. Keep every placeholder such as {NAME} or {1} "
    "exactly as written, each one once. Do not add any number, name, time or fact. "
    'Reply with JSON only: {"text": the translated message}.')


def plain_english(text):
    """True when the question can be read without a model: ASCII and at least one common English word."""
    t = (text or "").replace("’", "'").replace("‘", "'")
    if any(ord(c) > 127 and c not in "“”–—…" for c in t):
        return False
    return bool(PLAIN_WORDS & set(_WORDS.findall(t.lower())))


def _mask_name(text, name):
    return re.sub(r"\b%s\b" % re.escape(name), "{NAME}", text) if name else text


def mask(reply, name=None):
    """('{NAME}, board {1} at Gate {2}...', {'{1}': <route>, ...}): the reply's shape without its facts."""
    values = {}

    def slot(match):
        key = "{%d}" % (len(values) + 1)
        values[key] = match.group(0)
        return key
    return _FACT.sub(slot, _mask_name(reply, name)), values


def unmask(text, values, name=None):
    for key, value in values.items():
        text = text.replace(key, value)
    return text.replace("{NAME}", name or "")


def valid_translation(text, template):
    """Same placeholders, each as often as in the template, and no digits the model made up."""
    if not isinstance(text, str) or not text.strip() or len(text) > 4 * len(template) + 40:
        return False
    if sorted(_SLOT.findall(text)) != sorted(_SLOT.findall(template)):
        return False
    return not _DIGITS.search(_SLOT.sub("", text))


def _language(value):
    if not isinstance(value, str) or not _LANGUAGE.fullmatch(value.strip()):
        return ENGLISH
    value = value.strip()
    return ENGLISH if value.lower() == "english" else value


def read_key():
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if key:
        return key
    try:
        return Path(os.environ.get("MIRA_GEMINI_KEY_FILE") or KEY_FILE).read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def post(model, key, body):
    """One generateContent request. The key goes in a header, so it never appears in a URL or a log."""
    if not _MODEL.fullmatch(model):
        raise ValueError("bad model name")
    request = urllib.request.Request(
        config.LLM_ENDPOINT % model, data=json.dumps(body).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", "x-goog-api-key": key})
    with urllib.request.urlopen(request, timeout=config.LLM_TIMEOUT_SECONDS) as response:
        return json.loads(response.read().decode("utf-8"))


def from_args(args):
    """A Language for a command given --llm, else None (and nothing is ever sent)."""
    return Language.from_env() if getattr(args, "llm", False) else None


class Language:
    def __init__(self, key=None, model=None, cache_path=None, send=post, max_calls=None):
        self.key = key
        self.model = model or os.environ.get("MIRA_LLM_MODEL") or config.LLM_MODEL
        self.cache_path = Path(cache_path) if cache_path else None
        self.cache = self._load()
        self.send = send
        self.max_calls = config.LLM_MAX_CALLS if max_calls is None else max_calls
        self.calls = self.cached = self.failed = self.rejected = 0
        self.tokens_in = self.tokens_out = 0
        self.last_error = None if key else "no key (set GEMINI_API_KEY)"

    @classmethod
    def from_env(cls):
        return cls(key=read_key(), cache_path=CACHE)

    # ------------------------------------------------------------------ the two uses
    def understand(self, text, name=None):
        """(language, gate the rider says they're at). Plain English: (English, None) with no call."""
        if not (text or "").strip() or plain_english(text):
            return ENGLISH, None
        masked = _mask_name(text, name)
        got = self._ask("q|" + hashlib.sha256(masked.encode("utf-8")).hexdigest()[:24], UNDERSTAND, masked,
                        lambda r: isinstance(r.get("language"), str)) or {}
        gate = got.get("gate")
        written = {int(d) for d in _DIGITS.findall(text)}
        if isinstance(gate, bool) or not isinstance(gate, int) or gate not in written:
            gate = None
        return _language(got.get("language")), gate

    def translate(self, reply, language, name=None):
        """The reply in `language`, facts put back locally; the English reply if anything is off."""
        if language == ENGLISH:
            return reply
        template, values = mask(reply, name)
        got = self._ask("t|%s|%s" % (language, template), TRANSLATE,
                        "Language: %s\nMessage: %s" % (language, template),
                        lambda r: valid_translation(r.get("text"), template))
        return unmask(got["text"], values, name) if got else reply

    def summary(self):
        line = "language layer (%s): %d model calls, %d answered from cache, %d tokens in, %d out" % (
            self.model, self.calls, self.cached, self.tokens_in, self.tokens_out)
        if self.failed or self.rejected:
            line += "; %d failed, %d rejected" % (self.failed, self.rejected)
        if self.last_error:
            line += "; " + self.last_error
        return line

    # ------------------------------------------------------------------ calls and cache
    def _ask(self, cache_key, system, user, check):
        if cache_key in self.cache:
            self.cached += 1
            return self.cache[cache_key]
        if not self.key:
            return None
        if self.calls >= self.max_calls:
            self.last_error = "call cap of %d reached" % self.max_calls
            return None
        self.calls += 1
        body = {"systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user}]}],
                "generationConfig": {"maxOutputTokens": config.LLM_MAX_OUTPUT_TOKENS,
                                     "responseMimeType": "application/json"}}
        try:
            data = self.send(self.model, self.key, body)
            usage = data.get("usageMetadata") or {}
            self.tokens_in += int(usage.get("promptTokenCount") or 0)
            self.tokens_out += int(usage.get("candidatesTokenCount") or 0) + int(usage.get("thoughtsTokenCount") or 0)
            result = json.loads(data["candidates"][0]["content"]["parts"][0]["text"])
        except Exception as exc:                    # network, quota, refusal, bad JSON: English instead
            self.failed += 1
            self.last_error = "%s: %s" % (type(exc).__name__, str(exc)[:120])
            return None
        if not isinstance(result, dict) or not check(result):
            self.rejected += 1
            return None
        self.cache[cache_key] = result
        self._save()
        return result

    def _load(self):
        try:
            data = json.loads(self.cache_path.read_text(encoding="utf-8")) if self.cache_path else {}
        except (OSError, ValueError):
            data = {}
        return data if isinstance(data, dict) else {}

    def _save(self):
        if not self.cache_path:
            return
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.cache_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.cache, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
        tmp.replace(self.cache_path)
