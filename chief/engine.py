"""One engine for batch and live (PLAN F6).

batch run   = ingest every record, then answer every question
live update = ingest one more record, then re-answer only the questions whose dependency keys it
              touched

Both paths run the same code, so incremental == batch by construction (and a test checks it).
"""
import sys
from collections import defaultdict, namedtuple

from . import resolve
from .index import PARSERS, Index
from .load import TABLES, read_table
from .store import CONFLICT, DUPLICATE, FORGET, Store
from .timeutil import service_day

Answer = namedtuple("Answer", "question groups identity passage decision note deps")
GROUPS = ("identity", "passage", "decision", "note")


def empty_groups():
    return {g: None for g in GROUPS}


class Engine:
    def __init__(self):
        self.store = Store()
        self.ix = Index()
        self.malformed = []                       # records that could not be parsed
        self._decisions = {}                      # (org, trip, day, t) -> resolve.Decision
        self._decision_keys = defaultdict(set)    # (org, trip, day) -> {cache keys}
        self.cache_hits = 0
        self.cache_misses = 0
        self._answers = {}                        # qid -> groups (for replay diffs)
        self._deps_of = {}                        # qid -> {dependency key}
        self._questions_on = defaultdict(set)     # dependency key -> {qid}

    # ---------------------------------------------------------------- ingest
    @classmethod
    def from_folder(cls, folder):
        engine = cls()
        for table in TABLES:
            for record in read_table(folder, table):
                engine.ingest(table, record)
        return engine

    def ingest(self, table, record):
        """Admit one raw record. Returns (status, touched dependency keys)."""
        if not isinstance(record.get("id"), str):
            self.malformed.append({"table": table, "reason": "missing id"})
            return "malformed", set()
        try:
            parsed = PARSERS[table](record)
        except (KeyError, TypeError, ValueError) as error:
            self.malformed.append({"table": table, "id": record["id"], "reason": str(error)})
            return "malformed", set()
        status = self.store.admit(table, record)
        if status == DUPLICATE:
            return status, set()                  # idempotent: nothing changes, nothing recomputes
        if status == FORGET:
            # Replace the note with the tightened version; the old object leaves the index.
            merged = PARSERS["notes"](self.store.current_note(parsed.id))
            self.ix.replace_note(merged)
            return status, self._touched("notes", merged)
        if status == CONFLICT:
            self.ix.mark_disputed(table, parsed.id)
        self.ix.add(table, parsed)
        touched = self._touched(table, parsed)
        if status == CONFLICT and table != "questions":
            # The first version's keys may differ from this version's (e.g. another trip).
            touched |= self._touched_by_id(table, parsed.id)
        return status, touched

    def _touched(self, table, rec):
        org = rec.org
        if table == "aliases":
            keys = {("login", org, rec.email)}
            keys |= {("staff", org, a.staff) for a in self.ix.aliases_by_email[(org, rec.email)]}
            return keys
        if table == "staff":
            keys = {("staff", org, rec.staff)}
            keys |= {("login", org, a.email) for a in self.ix.aliases_by_staff[(org, rec.staff)]}
            return keys
        if table == "mail":
            return {("staff", org, a.staff) for a in self.ix.aliases_by_email[(org, rec.to)]}
        if table == "dispatch":
            self._invalidate(org, rec.trip, rec.day)
            return {("trip", org, rec.trip, rec.day)}
        if table == "notes":
            return {("staff", org, rec.owner)}
        if table == "questions":
            return {("question", rec.id)}
        raise KeyError(table)

    def _touched_by_id(self, table, record_id):
        keys = set()
        buckets = {
            "aliases": self.ix.aliases_by_email, "staff": self.ix.staff, "mail": self.ix.mail_by_to,
            "dispatch": self.ix.dispatch, "notes": self.ix.notes,
        }[table]
        for rows in list(buckets.values()):
            for row in rows:
                if row.id == record_id:
                    keys |= self._touched(table, row)
        return keys

    def _invalidate(self, org, trip, day):
        for key in self._decision_keys.pop((org, trip, day), ()):
            self._decisions.pop(key, None)

    # ---------------------------------------------------------------- answer
    def _decision(self, org, trip, day, t):
        """Decisions read only shared transport rows, never personal ones, so they are safe to
        cache. Any dispatch record for the trip clears its entries."""
        key = (org, trip, day, t)
        hit = self._decisions.get(key)
        if hit is not None:
            self.cache_hits += 1
            return hit
        self.cache_misses += 1
        result = resolve.decision(self.ix, org, trip, day, t)
        self._decisions[key] = result
        self._decision_keys[(org, trip, day)].add(key)
        return result

    def answer(self, qid):
        return self.answer_as(self.ix.questions[qid], disputed=qid in self.ix.disputed["questions"])

    def answer_as(self, q, disputed=False):
        """Answer one Question. The stored questions come through here, and so does the timeline's
        "what if this rider asked at minute t", whose Question is never stored anywhere."""
        qid, org, t = q.id, q.org, q.at
        deps = {("question", qid), ("login", org, q.login.strip().lower())}
        groups = empty_groups()
        if disputed:
            return Answer(q, groups, None, None, None, None, deps)
        ident = resolve.identity(self.ix, org, q.login, t)
        if ident.alias is None:
            return Answer(q, groups, ident, None, None, None, deps)
        staff = ident.alias.staff
        deps.add(("staff", org, staff))
        groups["identity"] = {"staff": staff, "alias": ident.alias.id}
        day = service_day(t)
        psg = resolve.passage(self.ix, org, staff, t, day)
        if psg.mail is None:
            return Answer(q, groups, ident, psg, None, None, deps)
        groups["passage"] = {"mail": psg.mail.id, "alias": psg.alias.id, "trip": psg.mail.trip}
        if psg.mail.trip is None:                 # Cancel: keep the proof, nothing downstream
            return Answer(q, groups, ident, psg, None, None, deps)
        deps.add(("trip", org, psg.mail.trip, day))
        dec = self._decision(org, psg.mail.trip, day, t)
        groups["decision"] = resolve.decision_group(dec)
        nt = resolve.note(self.ix, org, staff, t)  # recomputed on every request, never cached
        groups["note"] = resolve.note_group(nt)
        return Answer(q, groups, ident, psg, dec, nt, deps)

    def _remember(self, ans):
        qid = ans.question.id
        for key in self._deps_of.get(qid, ()):
            self._questions_on[key].discard(qid)
        self._deps_of[qid] = ans.deps
        for key in ans.deps:
            self._questions_on[key].add(qid)
        self._answers[qid] = ans.groups

    def run(self):
        """Answer every question in file order. Yields JSONL-ready rows."""
        for qid in self.ix.question_order:
            ans = self.answer(qid)
            self._remember(ans)
            yield dict(ans.groups, q=qid)

    # ---------------------------------------------------------------- live
    def apply(self, events):
        """Ingest events after a run; re-answer only affected questions.

        Returns (statuses, recomputed qids, changed [(qid, old groups, new groups)])."""
        statuses, touched = [], set()
        for table, record in events:
            status, keys = self.ingest(table, record)
            statuses.append((table, record.get("id"), status))
            touched |= keys
        affected = set()
        for key in touched:
            if key[0] == "question":
                affected.add(key[1])
            affected |= self._questions_on.get(key, set())
        changed = []
        for qid in sorted(affected):
            if qid not in self.ix.questions:
                continue
            old = self._answers.get(qid)
            ans = self.answer(qid)
            self._remember(ans)
            if ans.groups != old:
                changed.append((qid, old, ans.groups))
        return statuses, sorted(affected), changed

    def snapshot(self):
        return {qid: self._answers[qid] for qid in self.ix.question_order if qid in self._answers}


def warn(message):
    print(message, file=sys.stderr)
