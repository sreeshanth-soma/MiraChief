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

### `store.py` — duplicates and disputes (F5)
Every record is fingerprinted with canonical JSON (sorted keys) and SHA-256.
- New ID → accepted.
- Same ID, same fingerprint → **no-op**. Replaying an event is harmless (idempotent).
- Same ID, different fingerprint → **disputed**. Both versions are kept and flagged. No version is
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

---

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

*(Sections below are filled in as each phase is built.)*
