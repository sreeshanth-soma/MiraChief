# Mira Chief — design, explained

This explains how the solver works and *why* each part is shaped the way it is. Read it top to
bottom once; after that each section stands alone. PLAN.md has the fixes (F1–F21) referenced here.

---

## 1 · The problem in one paragraph

A rider asks "which gate?" at a time `t`. Chief must answer from records that existed at `t`
only. Four questions are chained:

```
login ──identity──▶ staff ──passage──▶ trip ──decision──▶ gate
                         └──────────note──────────▶ personal reminder
```

If a link fails, everything to its right is null. Identity null → all four null. No pass or a
cancel → decision and note null. That chain is the whole answer. Everything else (explanations,
replay, benchmarks) is proof around it.

## 2 · Architecture

```
folder/*.jsonl
   │  load.py      read lines, skip blanks, tolerate a missing table
   ▼
Engine.ingest(table, record)            engine.py
   │  1. Store: is this ID new, an exact duplicate, or a conflicting duplicate?   store.py
   │  2. Index: parse once (timestamps, lowercase emails, ticket first line),     index.py
   │            append to dicts keyed by (org, …)
   │  3. Return the dependency keys this record touches (for replay)
   ▼
Engine.answer(question)
   │  resolve.py  pure rule functions: identity → passage → decision → note
   │  cache       decision memo keyed (org, trip, day, t); notes never cached
   ▼
Answer = {groups (the JSONL), evidence (records used), deps (keys it read)}
   ├─▶ JSONL row          __main__.py run
   ├─▶ rider reply + proof explain.py
   └─▶ model context      context.py   (the only evidence a model would ever see)
```

**Why one engine for batch and live (F6).** A batch run is "ingest every record, then answer
every question". A live update is "ingest one more record, then re-answer the questions that
depended on what it touched". Both paths run the same code, so they can't disagree. A test checks
it anyway.

**Why answers are computed at query time, not precomputed.** Ownership of an email address
changes over time, and a ticket belongs to whoever held its address *at the sent time*. If we
precompute "tickets per staff" at load, every alias change needs custom invalidation. Instead the
index holds raw facts keyed by address, and the sent-time ownership check runs when a question
is asked. The lists involved are tiny (a person has about 4 addresses, and an address gets a few
mails), so this costs microseconds.

## 3 · Modules

### `config.py` — the only rule constants
Ticket sender, service timezone (+05:30), optional pinned service day, walk minutes, and the
desk fallback sentence from the PDF. No IDs, routes, gates or dates live anywhere else in the
solver.

### `timeutil.py` — time done one way
- `parse(s)`: ISO string → timezone-aware `datetime`. Rejects naive times and normalises `Z`
  (F19). Comparing aware datetimes compares instants, so `03:23+00:00 == 08:53+05:30`.
  Comparing *strings* would get this wrong, which is why string comparison is banned.
- `visible(start, end, t)`: `start <= t and (end is None or t < end)`. Every window in the
  challenge (aliases, notes, dispatch access) uses this one function, so the inclusive-start /
  exclusive-end rule is written once.
- `ist_minute(dt)`: human output in India time to the minute.
- `service_day(t)`: the India-time date of the question's clock (F9).

### `load.py` — reading a folder
It streams each `.jsonl`, skips blank lines and treats a missing table as empty (with a warning).
It never opens `checks.jsonl`.

### `store.py` — duplicates, forgets and disputes (F5)
Every record is fingerprinted with canonical JSON (sorted keys) and SHA-256.
- New ID → accepted.
- Same ID, same fingerprint → **no-op**. Replaying an event is harmless (idempotent).
- Same note ID, where the only change is that `forgot` is added or moved earlier → **forget**. The
  note is replaced by the tightened version. *Why:* the story makes forgetting a live event, and a
  forget only ever increases privacy. Forgetting moves one way: removing `forgot` or moving it later
  is treated as a conflict, which hides the note.
- Same ID, any other difference → **disputed**. Both versions are kept and flagged. No version is
  used as evidence, and the answer group that would have read it degrades to null once any version
  is available at `t`. *Why:* GUIDE says arrival order proves nothing, so "keep the first" or "keep
  the latest" would both be guesses. When the evidence disagrees, the story's safe answer is
  "ask the transport desk".

### `index.py` — parsed facts, keyed by org first
Every key starts with `org`. There is no lookup without the question's org, so another
organisation's rows can never be reached from a TW question. Isolation is enforced by the key,
not by remembering a filter.

| index | key | holds |
|---|---|---|
| `aliases_by_email` | (org, email) | alias rows: staff, window |
| `aliases_by_staff` | (org, staff) | the same rows, from the person's side |
| `staff` | (org, staff) | staff rows (active flag, name) |
| `mail_by_to` | (org, email) | parsed mail facts. The body is reduced at load to what the rules and explanations need: the ticket fields, the gate it mentions, whether it quotes a pass |
| `dispatch` | (org, trip, day) | sheet and marshal rows |
| `notes` | (org, owner) | notes with start/forgot |

### `resolve.py` — the four rules as pure functions
Each takes the index, the question's org and `t`, and returns the chosen records.
- **identity:** alias rows for (org, login.lower()) visible at `t` whose staff is active. Exactly
  one → that row. Zero or several → null. Several happens for real: shared `shift.…` mailboxes
  have two active owners (F13).
- **owner_at(email, sent):** the same uniqueness rule at the *sent* time, used for tickets.
- **passage:** for each address the person ever had, take the mails to that address and keep
  those that satisfy all of these:
  - from the ticket sender;
  - first line is a valid pass for the service day;
  - sent and received both `<= t`;
  - the address belonged uniquely to this person at the sent time.
  The highest `int` pass wins, then the latest sent, then the ID.
- **decision:** dispatch rows for (org, trip, day) visible at `t`. Pick the best approved sheet
  and the best confirmed marshal *independently* by (revision, at, id). The gate counts only when
  both exist and agree.
- **note:** the person's notes with `start <= t < forgot`; the latest start wins.

### `engine.py` — glue, cache, live changes
It holds the store, index and decision cache, plus a reverse map from dependency key → question
IDs. Ingesting a record returns the keys it touched:

| record | touches |
|---|---|
| alias | that login + every person who ever held that address |
| staff | every login of that person + the person |
| mail | every person who ever held the recipient address |
| dispatch | (org, trip, day), which also clears that trip's cache entries |
| note | the owner |

`replay` recomputes only the questions behind those keys and reports what changed.

### `explain.py` and `context.py` — proof without leaks (F2, F3, F10)
- **Rider reply:** route, gate, departure, "walk to / stay at", or the exact desk sentence. Each
  claim carries its source record ID.
- **Not used:** same-org records available at `t` that were set aside, each with its reason
  (draft, superseded, access ended, wrong sender, wrong day, lower pass). Future records,
  other-org records and forgotten notes are never listed, not even by ID.
- **Tempting mistake:** taken from the rider's *own* mail. For example: "your ticket says the
  sheet lists Gate 4" (true when sent, stale now), or a forwarded chat quoting `> Pass 14`.
- **Context:** only the asker, their chosen pass, sheet, marshal and visible note. It is rebuilt
  on every request and never cached.

### `language.py` — optional Gemini layer for other languages (`--llm`)
- **Job:** language only. It reads a question that isn't plain English (which language, and which
  gate the rider says they're at), then translates the finished English reply. The facts are
  decided before it runs.
- **Few calls:** plain English needs none. Replies are masked into templates (`{NAME}`, `{1}`…),
  so one call per (template, language). Results are cached on disk, and there's a cap per
  command.
- **Safe by construction:** nothing personal or factual is sent, and a translation with missing
  or extra placeholders or digits is rejected. A gate the model reads must be written in the
  question. Any failure falls back to English. `run` and `replay` never import it.

---

### `timeline.py` and `serve.py` — the time machine
- **Job:** answer one rider's question at every minute of a window through `Engine.answer_as`
  (the same path as the real questions), and keep the minutes where the reply or facts change.
  For each change it lists the records that arrived or left, with the reason from `not_used`.
- **"Now" = the window's last minute.** A note forgotten by then is hidden at every minute, and
  no minute uses later records.
- **`serve.py`** puts this on a local page (127.0.0.1, one request at a time, no request log).
  `timeline.html` is plain JavaScript with no outside files.

## 4 · Worked example: Mira (pilot, U00803, trip `trip26344870def3`, R017)

| t | sheet used | marshal used | gate | note |
|---|---|---|---|---|
| 08:43 | rev 4, Gate 4 | rev 4, Gate 4 (access ends 08:52) | **4** | blue kiosk |
| 08:52 | rev 5, Gate 7 (posted 08:52) | none: rev 4's access ended at 08:52 (exclusive), rev 5 posts at 08:53 | **null → ask desk** | blue kiosk |
| 08:53 | rev 5, Gate 7 | rev 5, Gate 7 | **7** | blue kiosk |
| 08:54 | rev 5 | rev 5 | **7** | gone (forgot 08:54) |
| 09:00 / 09:03 | rev 5 (rev 8 posts at 09:10) | rev 5 | **7** | gone |

Decoys, each rejected for its own reason:
- marshal rev 10 is for 13 Dec;
- sheet rev 9 belongs to org ZZ;
- marshal rev 7 has `at == access_ends`, so it is never visible;
- sheet rev 6 is a draft;
- sheet rev 8 is posted at 09:10.

The passage is Pass 7 (`x8856150b7694`). Pass 6 went to an old badge address, and Pass 17 is
received at 09:04, after the 09:03 question.

## 5 · Questions the data settled (and one it couldn't)

| question | how it was settled | result |
|---|---|---|
| Note output shape (GUIDE shows only `null`) | the checker grades the note group on its own | `{"source": id, "text": text}`, 1113/1113 and 11125/11125 |
| Must a ticket's recipient be *active* at the sent time? | ran both readings through the checker | both PASS at both sizes, so the data can't tell. We keep the literal GUIDE reading (`config.RECIPIENT_MUST_BE_ACTIVE = False`) and list it for human judgement |
| Shared mailboxes | data probe | 13 / 125 addresses have two active owners → identity null (`reason = shared`) |

## 6 · Live changes, end to end

```
python3 -m chief replay data/1000/shuttle --events fixtures/1000/dup_conflict.jsonl
event dispatch  x05a9ea6c97a7    conflict
needs a human: conflicting copies of dispatch x05a9ea6c97a7 (2 versions)
recomputed 54 of 1113 questions in 1.5 ms (full run: 0.14 s)
51 answer(s) changed: decision 51
```

1. `Engine.ingest` asks the store what this record is (new, duplicate, forget or conflict).
2. The index files it, or marks it disputed. The engine returns the dependency keys it touched.
3. `Engine.apply` turns the keys into question IDs through the reverse map, which was filled
   during the first run (every answer records the keys it read).
4. Only those questions are re-answered. The decision cache entries for a touched trip were
   already dropped in step 2.
5. Replay logs print what changed, **but never note content or note IDs**. The privacy test caught
   an early version that printed a forgotten note's ID in the event line.

**Proof:** `tests/test_live.py` builds the same final state two ways: base + events answered
live, and base + events ingested before answering. It compares every answer for the four
fixtures and for 40 random events across every table (which change 218 answers).

## 7 · Explanations and the privacy test

`python3 -m chief explain data/1000/shuttle xea9e1cec7cb9` (Mira at 08:52) prints the reply, one
evidence line per claim, the set-aside records and the tempting mistakes. The generic privacy test
(`tests/test_privacy.py`) renders the explanation and model context for **all 1,113 pilot
questions**. For each one, it checks every record ID and staff key in the text against what that
asker may see at that minute:
- the asker's own aliases;
- mail that belonged to them at the sent time and had arrived;
- same-org dispatch already posted;
- their own live note.

## 8 · Baseline and measurement

- `baseline.py` writes the same rules again with no indexes: whole-table scans per question.
  Because it's independent code that also PASSes the checker, it cross-checks the reading of the
  rules as well as the speed.
- `scripts/measure.py` runs exactly one child per process, so `RUSAGE_CHILDREN` is that child's
  own peak (F7). On macOS `ru_maxrss` is in bytes.
- `scripts/bench.py` runs all four measurements and writes `bench/results.md`.

## 9 · Changed case (unseen data)

`scripts/make_changed_case.py <src> <dst>` writes five mutated folders. Records are found **by
rule** from the login, not by ID, and `tests/test_changed_cases.py` asserts each expected change.
`MUTATION.json` in each folder records what was changed.

## 10 · Proposed actions (simulated)

`python3 -m chief actions <folder>` plans the 09:00 update:
- one rider update per person per distinct reply, keyed by an idempotency hash, so a retry or a
  second question never produces a second message;
- one desk alert per trip whose sheet has no agreeing confirmation.

A simulated flaky channel retries and delivers each key exactly once. Nothing is ever sent.
