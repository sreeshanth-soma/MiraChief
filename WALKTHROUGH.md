# Mira Chief — implementation walkthrough

This is the document to explain the implementation from. It goes through the system in the
order data flows, then traces real questions through every function with the actual records.
Every claim has a `file:line` reference so you can open the code while you read.

**Reading paths**
- **5 minutes:** Part A, Part D1 (Mira at 08:52), C7 "In plain words" (the engine and live
  updates), Part I (judge questions).
- **45 minutes:** read top to bottom with the code open beside it.

Contents:
- A · The problem as the code sees it
- B · What happens when you type the command
- C · Module by module
- D · Traces through real records
- E · How each claim is proven (tests)
- F · Baseline, measurement and complexity
- G · Design decisions and the alternatives that lost
- H · Limitations and what needs a human
- I · Questions a judge will ask, with answers
- J · Glossary

---

# A · The problem as the code sees it

## A1. Inputs: six tables, one JSON object per line

Think of the six tables as six kinds of paper a company's transport office keeps:
- a staff list;
- an address book that says who owns which email address, and when;
- an inbox;
- the transport team's board;
- people's personal sticky notes;
- the questions people are asking right now.

Each file in the data folder is one table, and each line in a file is one record (one JSON object).
Every record has an `id` (unique, used to cite it) and an `org` (which organisation it belongs to:
`TW` is the company in the story, `ZZ` is another organisation mixed into the same files).

*How to read this table:* one row per input file. "Rows" gives how many records each file holds in
the two datasets (pilot = 1,000 people, rollout = 10,000 people). "Used by" names the answer group
(A2) that reads it. The plain-words sections below the table explain every field.

| table | rows: pilot / rollout | in plain words | fields | used by |
|---|---|---|---|---|
| `staff` | 1,001 / 10,001 | the staff list | `org, staff, name, active` | identity |
| `aliases` | 4,027 / 40,251 | the address book, with dates | `org, staff, email, start, end` | identity, passage |
| `mail` | 6,156 / 61,534 | everyone's inbox | `org, sender, to, sent, received, subject, body, thread` | passage |
| `dispatch` | 173 / 1,721 | the transport board: plans and confirmations per bus | `org, trip, route, day, at, revision, kind, status, gate, access_ends, departure` | decision |
| `notes` | 241 / 2,401 | personal reminders | `org, owner, text, start, forgot` | note |
| `questions` | 1,113 / 11,125 | who is asking what, and when | `org, login, at, text` | everything |

### `staff`: the staff list
One row per person per organisation.
- `staff`: the employee key, such as `U00803`. This is what an answer reports as "who".
- `name`: the display name. It's used only to greet the rider ("Mira, …"), **never to identify
  them**: the rollout has 13 people called Robin Kaur.
- `active`: `false` means the person has left or is suspended, so they get no answer (20 in the
  pilot, 200 in the rollout).

```json
{"id":"x75718bc5f311","org":"TW","staff":"U00803","name":"Mira Sen","active":true}
```

**Trap:** there is also a `ZZ` row with the same key `U00803` and the same name (`x076e84a428b4`).
A staff key means something only together with its organisation.

### `aliases`: the address book, with dates
One row says "person `staff` owns address `email` from `start` until `end`". A missing `end`
(`null`) means they still own it.
- One person has about 4 addresses: a main one, a works one, and old badge addresses.
- Addresses **change hands**. `badge.825431@old.example` was Priya Rao's until 08:30 on 14 Dec,
  then Mira's.
- The `login` in a question is matched against this table, ignoring case.

```json
{"id":"xbe4f3cfa73f6","org":"TW","staff":"U00803","email":"mira.sen@tamarind.example","start":"2026-12-03T14:00+05:30","end":null}
```

**Traps:**
- The same address can have rows in two organisations; Mira's main address also has a `ZZ` row.
- Some `shift.…` mailboxes are held by two active people at once (13 in the pilot), so they
  identify nobody.

### `mail`: everyone's inbox
One row per email.
- `sender`, `to`: who sent it and to which address.
- `sent`, `received`: when it left and when it arrived. Both must be at or before the question's
  time.
- `body`: the text. A ticket is a mail whose **first line** is exactly
  `Pass N | Board TRIP | DAY` or `Pass N | Cancel | DAY`. N is the pass number (higher wins), and
  TRIP is the bus.
- `subject`, `thread`: not used by any rule.

```json
{"id":"x8856150b7694","org":"TW","sender":"tickets@tamarind.example","to":"mira.sen@tamarind.example","sent":"2026-12-14T03:10+00:00","received":"2026-12-14T08:40+05:30","subject":"Your 9:10 bus","body":"Pass 7 | Board trip26344870def3 | 2026-12-14\nMira Sen, your route is R017. The sheet currently lists Gate 4. Check for changes before you leave.","thread":"t5863fcfaa684"}
```

**Traps:**
- `sent` is `03:10+00:00`, which is **08:40 in India**. The data mixes time offsets on purpose.
- Lookalikes: tickets from `tickets@tamarind-ops.example` (a decoy sender), passes for yesterday,
  passes quoted on a second line ("> Pass 14"), and mail that arrives after the question.
- The body's "The sheet currently lists Gate 4" is a **stale hint**, not evidence.

### `dispatch`: the transport board
One row is one posting about one bus (`trip`) on one `day`. There are two kinds, and **both must
agree** before a gate is given:

| `kind` | who writes it | usable only when `status` is | pilot rows |
|---|---|---|---|
| `sheet` | the transport team's plan | `approved` (not `draft`) | 80 approved, 20 draft |
| `marshal` | the boarding staff's confirmation | `confirmed` | 73 |

*How to read this small table:* one row per kind of dispatch record. A record whose status differs
from the third column is ignored.

The fields:
- `route` (R017) is the bus name riders know.
- `gate` is where it boards.
- `departure` is "09:10".
- `at` is when the posting appeared.
- `revision` is its version number; a higher one replaces a lower one **of the same kind**.
- `access_ends` is when it stops being usable (exclusive: usable *before* that minute, not at it).

```json
{"id":"x05a9ea6c97a7","org":"TW","trip":"trip26344870def3","route":"R017","day":"2026-12-14","at":"2026-12-14T03:23+00:00","revision":5,"kind":"marshal","status":"confirmed","gate":7,"access_ends":null,"departure":"09:10"}
```

**Traps:**
- Postings that appear later than the question don't exist yet.
- Some postings are cut off the minute they're posted (`at == access_ends`).
- Rows for the same trip can belong to another day or another organisation.
- The pilot has 173 rows across only 60 trip-days, so each bus has several revisions.

### `notes`: personal reminders
A private note from a person to themselves (`owner` is a staff key). It is visible while
`start <= t < forgot`. After `forgot` it must vanish completely: no text, no ID, no hint it ever
existed. 121 of the 241 pilot notes are forgotten at some point.

```json
{"id":"xca8acd885385","org":"TW","owner":"U00803","text":"Wait by the blue kiosk","start":"2026-12-14T08:41+05:30","forgot":"2026-12-14T08:54+05:30"}
```

### `questions`: what we must answer
- `login` is the address the person typed (any capitalisation).
- `at` is **the clock**: every rule is applied as of this moment.
- `text` is what they said. It's used only to word the reply ("I'm at Gate 4" changes "walk to" into
  "stay at"), never as evidence.

```json
{"id":"x619660816597","org":"TW","login":"mira.sen@tamarind.example","at":"2026-12-14T08:43+05:30","text":"I’m at Gate 4. Where should I go?"}
```

## A2. Output: one row per question, four groups

```json
{"q":"x038050d17e3f",
 "identity":{"staff":"U00803","alias":"xbe4f3cfa73f6"},
 "passage":{"mail":"x8856150b7694","alias":"xbe4f3cfa73f6","trip":"trip26344870def3"},
 "decision":{"route":"R017","gate":7,"sheet":"xbc3fdffec541","marshal":"x05a9ea6c97a7"},
 "note":{"source":"xca8acd885385","text":"Wait by the blue kiosk"}}
```

*How to read this table:* one row per field of an output row, grouped by the four answer groups.
"Means" is what the field states; the last column is its value in Mira's 08:53 row above. Every
value except `route`, `gate` and `text` is a record ID or key, so a checker or a person can look up
the exact record behind each claim.

| group | field | means | Mira at 08:53 |
|---|---|---|---|
| — | `q` | which question this answers | `x038050d17e3f` |
| identity | `staff` | who is asking | `U00803` |
| identity | `alias` | the address-book row that proves the login is theirs right now | `xbe4f3cfa73f6` |
| passage | `mail` | their winning ticket | `x8856150b7694` (Pass 7) |
| passage | `alias` | the address-book row that owned the ticket's address **when it was sent** | `xbe4f3cfa73f6` |
| passage | `trip` | the bus on the ticket; `null` for a cancel | `trip26344870def3` |
| decision | `route` | the bus name riders know, from the sheet | `R017` |
| decision | `gate` | the gate, **only** if sheet and confirmation agree; `null` means "ask the desk" | `7` |
| decision | `sheet` | the sheet used | `xbc3fdffec541` |
| decision | `marshal` | the confirmation used; `null` if none is usable | `x05a9ea6c97a7` |
| note | `source` | the note's ID | `xca8acd885385` |
| note | `text` | the note's text | "Wait by the blue kiosk" |

A whole group is `null` when its rule finds nothing usable: for example, no single active person
for identity, or no valid ticket for passage.

The groups form a chain, and a break nulls everything to its right:

```
identity ──▶ passage ──▶ decision
   │            │   └──▶ note
   │            └── a cancel or no valid pass: decision and note are null
   └── no single active person: all four are null
```

## A3. What the answers look like across the whole dataset

*How to read this table:* each row is one way a question can end, and the two number columns count
how many questions in each dataset end that way. Each column adds up to all the questions: 472 +
575 + 33 + 20 + 13 = 1,113 for the pilot, and 4,318 + 6,163 + 319 + 200 + 125 = 11,125 for the
rollout. Only the first row gets a gate; every other row is a safe refusal or a cancel.

| outcome | pilot (1,113) | rollout (11,125) |
|---|---:|---:|
| confirmed gate | 472 | 4,318 |
| gate null → "ask the desk" | 575 | 6,163 |
| cancelled pass | 33 | 319 |
| identity null: inactive person | 20 | 200 |
| identity null: shared mailbox | 13 | 125 |

"Ask the desk" is common because at 09:00 many trips' newest sheet has no agreeing confirmation.
The checker agrees with every one of those nulls.

---

# B · What happens when you type the command

`python3 -m chief run data/1000/shuttle --out out/pilot.jsonl`

1. Python runs `chief/__main__.py`. `main()` (`__main__.py:122`) parses the arguments and calls
   `cmd_run` (`__main__.py:22`).
2. `Engine.from_folder(folder)` (`engine.py:41`) loops over `TABLES` (`load.py:7`): staff, aliases,
   mail, dispatch, notes, questions. For each line from `read_table` (`load.py:10`) it calls
   `Engine.ingest(table, record)` (`engine.py:48`).
3. `ingest` does three things:
   - parses the record (`PARSERS`, `index.py:79`);
   - asks the store whether it is new, a duplicate, a forget or a conflict (`Store.admit`,
     `store.py:51`);
   - files it in the index (`Index.add`, `index.py:97`).
4. `engine.run()` (`engine.py:163`) walks the questions in file order and calls `answer(qid)`
   (`engine.py:127`) for each one. `answer` calls the four rules in `resolve.py` in chain order and
   builds the four groups.
5. Each answer is remembered with the dependency keys it read (`_remember`, `engine.py:154`), so a
   later live change knows which answers to redo.
6. `_write_rows` (`__main__.py:17`) writes `json.dumps(row)` per line. Conflicts and malformed
   records are reported on stderr, never in the JSONL.

Wall time is about 0.2 s for the pilot and 1.7 s for the rollout, most of it JSON parsing and
fingerprinting.

---

# C · Module by module

## C1. `chief/config.py`: the only rule constants
Each constant cites the kit sentence it comes from:
- `TICKET_SENDER` (`config.py:8`)
- `SERVICE_TZ` = +05:30 (`:11`)
- `SERVICE_DAY = None` (`:15`), so the day comes from each question's own clock
- `SHEET_KIND/SHEET_OK`, `MARSHAL_KIND/MARSHAL_OK`
- `WALK_MINUTES = 4` and `SPARE_MINUTES = 1`, from the PDF's "leave at 9:05 with a minute to spare"
- `DESK_LINE`, the PDF's exact wording
- `RECIPIENT_MUST_BE_ACTIVE` (see G8)

A test (`tests/test_robustness.py`, `NoHardcodedData`) greps the whole `chief/` package for data
tokens (`U0####`, `trip…`, `x…` IDs, `R0##`, `Gate N`, `2026-12-1#`, `09:10`, names) and fails if
any appear.

## C2. `chief/timeutil.py`: time, done one way
- **`parse` (`timeutil.py:11`)** turns an ISO string into an *aware* datetime. A trailing `Z` is
  rewritten to `+00:00` because Python 3.9's `fromisoformat` rejects `Z`. A timestamp with no
  offset raises an error, because comparing naive and aware times is meaningless.
- **`visible(start, end, t)` (`:30`)** is `start <= t and (end is None or t < end)`. This one
  function implements every window in the challenge: alias validity, note start/forgot and
  dispatch access.
- **`service_day(t)` (`:57`)** is the India-time date of the question, unless
  `config.SERVICE_DAY` pins it.
- **`ist_minute` / `clock` (`:46`, `:52`)** format human output in India time to the minute.

**The trap it prevents.** Mira's Gate 7 confirmation has `at = "2026-12-14T03:23+00:00"`. Her
question is at `"2026-12-14T08:52+05:30"`. Compared as text, `"…T03:23…" < "…T08:52…"`, so the
confirmation looks visible at 08:52 and Chief would say "Gate 7" one minute early. As instants,
03:23 UTC is 08:53 IST, which is *after* 08:52. `tests/test_time.py` asserts both the correct
order and the string trap.

## C3. `chief/load.py`: reading a folder
- **`read_table` (`load.py:10`)** opens `<folder>/<name>.jsonl` with `utf-8-sig` (which tolerates a
  BOM), skips blank lines, and skips a damaged line with a warning instead of crashing 11,000
  answers. A missing table is treated as empty, with a warning.
- **`read_events` (`:33`)** reads replay events, one `{"table": …, "record": {…}}` per line.
- It never opens `checks.jsonl`. `test_checks_file_is_never_opened` patches `Path.open` and
  records every file the engine opens while loading the pilot. The list is exactly the six tables.

## C4. `chief/index.py`: parsed facts, keyed by organisation first

**Records** are namedtuples (`index.py:15-21`): `Alias`, `Staff`, `Mail`, `Dispatch`, `Note` and
`Question`. Parsing happens **once**: timestamps become datetimes, emails are lowercased
(`email()`, `:29`), and revision becomes an `int`.

**`parse_mail` (`:41`)** keeps facts, not the body. The ticket regex (`TICKET_LINE`, `:25`) is:

```
Pass ([0-9]+) \| (?:Board (\S+)|Cancel) \| ([0-9]{4}-[0-9]{2}-[0-9]{2})
      └ group 1   └ group 2: trip     └ or Cancel   └ group 3: the day on the line
```

- It is applied with `fullmatch` to the **first line only**. So `"> Pass 14 | …"` in a forwarded
  mail can never match: it's on line 2 and starts with `>`.
- `[0-9]` with `re.ASCII` means only ASCII digits count, and `int()` makes "Pass 10" beat
  "Pass 9" (as strings, "10" < "9").
- The day is *captured*, not baked into the regex, so it's compared with each question's service
  day at query time.
- `gate_mention` (the first "Gate N" anywhere in the body) and `quotes_pass` (a quoted line
  mentioning a pass) are kept **only for explanations**, never as evidence.
- The body itself is not stored. That saves memory, and private text can't leak from the index.

**The index (`class Index`, `:85`)** is dictionaries of lists:

*How to read this table:* each row is one kind of drawer in the filing cabinet.
- "Attribute" is its name in the code (`ix.<attribute>`).
- "Key" is the label on the drawer.
- "Value" is what's inside.

To find something, the code builds the label and opens exactly that drawer, so there's no
searching. Every label starts with `org`, which is why another organisation's drawer can never be
opened by mistake.

| attribute | key | value |
|---|---|---|
| `aliases_by_email` | `(org, email)` | alias rows: who held this address, and when |
| `aliases_by_staff` | `(org, staff)` | the same rows, from the person's side |
| `staff` | `(org, staff)` | staff rows |
| `mail_by_to` | `(org, email)` | mail facts addressed there |
| `dispatch` | `(org, trip, day)` | every sheet and marshal row for that trip-day |
| `notes` | `(org, owner)` | notes |
| `questions` / `question_order` | `id` | questions, and their file order |
| `disputed` | `table` | the set of disputed record IDs |

**Why org first.** Every key starts with the organisation. A TW question can only build TW keys,
so the ZZ alias for `mira.sen@tamarind.example`, the ZZ "Pass 94" mail and the ZZ sheet rev 9 are
unreachable by construction. Nobody has to remember a filter.

**Other methods:**
- `add` (`:97`) appends a record to its lists.
- `replace_note` (`:118`) swaps a note for its forgotten version (a live forget; see C5).
- `mark_disputed` (`:123`) adds an ID to the disputed set.

## C5. `chief/store.py`: has this record been seen before?

**`fingerprint` (`store.py:27`)** is SHA-256 over canonical JSON (sorted keys, no spaces). The
same content in a different key order gives the same fingerprint.

**`Store.admit` (`:51`)** decides one of four outcomes:

```
ID never seen?                                  ─▶ NEW        (index it)
same fingerprint as a version we hold?          ─▶ DUPLICATE  (no-op: replay is harmless)
a note whose only change is an added or earlier
`forgot`?  (_tightens_forgot, :32)              ─▶ FORGET     (replace the note; earliest forgot wins)
anything else                                   ─▶ CONFLICT   (disputed; report for a human)
```

**Why CONFLICT doesn't keep one version.** GUIDE.md says "arrival order … alone prove nothing".
"Keep the first" and "keep the latest" are both arrival-order rules. If two copies of Mira's
confirmation say Gate 7 and Gate 5, we can't know which is true. The safe answer the story gives
for disagreement is "ask the transport desk", so disputed records never count as evidence (see
C6 for how each rule degrades).

**Why FORGET is special.** The story makes forgetting a *live* event: "a personal note disappears
while people are boarding". A forget only ever increases privacy, so accepting it is safe.
Forgetting moves **one way**: a version that removes `forgot` or moves it later is a CONFLICT,
which hides the note completely (`test_unforget_is_a_conflict_that_hides_the_note`).

**State:**
- `_versions` holds the fingerprints per `(table, id)`.
- `_notes` holds the current raw note. Notes are few, and the raw note is needed to build the
  merged forget.
- `_disputed`, `conflicts` (reports) and `forgets` hold note IDs only, never the text.

## C6. `chief/resolve.py`: the four rules as pure functions

They are "pure" because they read the index and the clock and change nothing. That makes them
easy to test and safe to call any number of times.

### identity (`resolve.py:29`)
```python
rows = _alias_rows_at(ix, org, login.strip().lower(), t)      # visible alias rows for this login
if any(a.id in ix.disputed["aliases"] for a in rows): return Identity(None, "disputed")
active = [a for a in rows if staff_active(ix, org, a.staff)]  # person must be active
if len(active) == 1: return Identity(active[0], "ok")         # EXACTLY one
```
- The reasons are `no-alias`, `inactive`, `shared` (two active people hold the address right now)
  and `disputed`. They feed the explanation; the JSONL just gets nulls.
- `staff_active` (`:17`) is true only when every staff row for the key says active and none is
  disputed.

### owner_at (`resolve.py:44`)
This is the same uniqueness rule, but at the **sent** time of a mail. It answers "who held this
address when the ticket was sent?" It returns `None` if nobody or several people did.

### passage (`resolve.py:64`)
It walks every address the person *ever* held (`aliases_by_staff`). For each mail to that address,
filters run in this order. The order matters:

*How to read this table:* read it top to bottom. Every mail to the rider's addresses goes through
these checks in this order and stops at the first one it fails. "If it fails" says what happens:
- **skip silently**: the mail is hidden from this rider completely, even in explanations;
- **set aside**: the rider is shown it in the explanation with the reason.

The last column explains why the check sits at that position.

| step | check | if it fails | why it's in this position |
|---|---|---|---|
| 1 (`:70`) | `sent <= t and received <= t` | skip silently | a mail that hasn't arrived doesn't exist yet, so it must not even appear as "rejected" (no future data in a trace) |
| 2 (`:72`) | `owner_at(address, sent)` is this person | skip silently | the mail belonged to someone else, so it must never appear in this rider's trace (privacy) |
| 3 (`:75`) | the mail is not disputed | remember the dispute | a disputed ticket might be the true winner |
| 4 (`:79`) | from `TICKET_SENDER`, first line valid, line day == service day | set aside, with the reason | these mails are the rider's own and visible, so explaining why we ignored them is useful |
| 5 (`:89`) | among the valid ones: max of `(pass_no, sent, id)` | others set aside: "lower pass" / "same pass, sent earlier" | highest numeric pass, then latest sent; the ID breaks the final tie, never file order |

If any disputed ticket was seen, the passage is null ("disputed"), because we can't know which
pass wins (`:84`).

### decision (`resolve.py:104`)
It takes the rows under `(org, trip, day)` and classifies each one (`:109-127`):

```
at > t                         → skip (future: doesn't exist yet)
disputed                       → set aside; mark disputed_now
sheet but not approved         → set aside ("sheet is draft, not approved")
marshal but not confirmed      → set aside
not visible(at, access_ends, t)→ set aside ("access ended")
otherwise                      → candidate sheet or candidate marshal
```

Then:
- `sheet = max(sheets, key=(revision, at, id))` and `marshal = max(marshals, …)`. **Each is ranked
  separately.**
- `gate = sheet.gate` only if `marshal.gate == sheet.gate` and nothing is disputed (`:136-137`).

**Why rank separately?** The sheet and the boarding staff are two independent witnesses. Each
must be at its *own* newest version before they're compared. Picking "the newest row of either
kind" would leave one witness. Requiring "the same revision" would wrongly reject a valid pair.

`decision_group` (`:141`) shapes the JSON: route and sheet come from the sheet, and marshal is the
best confirmation's ID even when it disagrees.

### note (`resolve.py:148`)
This is the latest note with `start <= t < forgot`. If a disputed note had started, it returns
`None`: when in doubt, hide personal material. `note_group` (`:158`) gives
`{"source": id, "text": text}`, a shape the checker confirmed (G9).

## C7. `chief/engine.py`: glue, cache, live changes

### In plain words (read this first)

**The engine is a filing cabinet for the records, plus a notebook. For every answer, the notebook
says which drawers the answer opened.**

**Normal run (batch)**
1. **File every record.** Each record goes into a drawer labelled by organisation plus what it is
   about: "TW, login mira.sen@…", "TW, person U00803", "TW, trip R017, 14 Dec".
2. **Answer every question.** Answering Mira's question means opening three drawers: her login,
   her person and her trip.
3. **Write down which drawers each answer opened.** The engine also keeps the reverse list: drawer
   → the answers that opened it. It works like a library card that says who borrowed a book.

**Live update.** For example, a new confirmation for R017 arrives saying Gate 9:

```
new record ─▶ ① seen it before? ─▶ ② file it ─▶ ③ which drawer? ─▶ ④ who opened that drawer? ─▶ ⑤ redo only those answers
```

*How to read this table:* the left column is the five numbered steps of the arrow diagram just
above; the right column is what each step did for this one real event.

| step | what happens in the Gate 9 example |
|---|---|
| ① seen before? | New ID, so it's new |
| ② file it | It goes into the drawer "TW, trip R017, 14 Dec" |
| ③ which drawer | That one drawer |
| ④ who opened it | 54 answers (everyone whose pass is for R017) |
| ⑤ redo them | 54 of 1,113 answers redone in about 2 ms, against about 0.25 s to redo everything. 47 of them actually change |

The other 1,059 answers never opened that drawer, so the new record can't affect them, and they
aren't touched.

**Step ① matters: four kinds of arrival**

*How to read this table:* one row per kind of incoming record. Step ① decides which row applies by
comparing the new record with anything already held under the same ID. The exact-copy row is the
only one that changes nothing; the conflict row is the only one that also alerts a person.

| what arrives | what we do | why |
|---|---|---|
| **New record** | File it and redo the affected answers | Normal update |
| **Exact copy of one we have** | Nothing at all. 0 answers redone | Repeated events are harmless |
| **Same ID, different content** (Mira's confirmation again, but Gate 5) | Mark both copies "don't trust". Affected riders get "ask the desk", and a person is alerted | We can't know which copy is true, and arrival order proves nothing |
| **A note being forgotten** | Swap in the forgotten version and redo the owner's answers. A second copy of the same forget does nothing | Forgetting only ever hides more, so it's safe to accept |

Not every answer in the drawer changes. With the Gate 5 conflict, Mira's 08:43 and 08:52 answers
stay the same, because at those minutes the confirmation didn't exist yet. Only the answers from
08:53 on become "ask the desk".

**Why it can't drift from the full run.** The live path doesn't have its own logic. It calls **the
same two functions** as the normal run: "file a record" and "answer a question". The only
difference is *which* questions get re-answered. A test checks this anyway: it feeds in 40 random
events (new records, copies, conflicts, forgets) and compares the live answers with a fresh full
run from scratch. They match every time.

**The cache.** At 09:00, 1,047 answers need a bus decision, but there are only 108 different
trip-and-minute pairs. So each decision is worked out once and remembered.
- **Why it's safe:** a bus decision uses only shared transport records, nothing personal. When any
  record for a trip arrives, everything remembered about that trip is thrown away.
- **Notes are never cached.** A forgotten note can't come back from memory; it's looked up fresh
  every time.

**Why this matters for the story.** At 09:00 thousands of people ask at once, and records keep
changing. Redoing everything on each change is slow. Caching blindly is dangerous: Mira could be
told Gate 4 after it changed, or a forgotten note could reappear. The engine redoes exactly the
answers that could change, and nothing else.

**The 30-second version for judges:**

> "Every answer records which records it used: the rider's login, their person, their trip. When
> something new arrives, we check whether it's new, a repeat, a conflict or a forget, file it, and
> redo only the answers that used that record. A new confirmation for Mira's bus redoes 54 of 1,113
> answers in about 2 ms. It runs the same code as the full run, and a test proves the results are
> identical after 40 random changes."

**How the plain words map to the code**

*How to read this table:* the left column is an idea as it's said in the plain explanation above;
the right column is the name in `chief/engine.py` to point at when someone asks "show me where".

| plain words | in the code |
|---|---|
| filing cabinet | `self.store` (have we seen it?) + `self.ix` (the drawers) |
| drawer label | a dependency key such as `("trip", org, trip, day)` |
| "file a record" | `Engine.ingest` (`engine.py:48`) |
| "answer a question" | `Engine.answer` (`engine.py:127`) |
| the notebook | `_deps_of` (answer → drawers) and `_questions_on` (drawer → answers), kept by `_remember` (`engine.py:154`) |
| "which drawer did it go in?" | `_touched` (`engine.py:75`) |
| the live update | `Engine.apply` (`engine.py:171`) |
| remembered bus decisions | `_decisions`, filled by `_decision` (`engine.py:113`), emptied by `_invalidate` (`engine.py:108`) |

### The detail, with code

**State (`engine.py:27-37`):**
- `store` and `ix`;
- `_decisions`, the cache, keyed `(org, trip, day, t)`, plus `_decision_keys` to find a trip's
  cache entries;
- `_answers`, the last groups per question;
- `_deps_of` and `_questions_on`, dependency keys in both directions.

**`ingest` (`:48`)**, step by step:
1. No string `id` → recorded as malformed, nothing else happens.
2. Parse. A parse error (bad timestamp, missing field) → malformed, nothing else happens.
3. `store.admit`:
   - DUPLICATE → return; nothing is touched.
   - FORGET → `replace_note`; touch the owner.
   - CONFLICT → `mark_disputed`. The new version is also filed, so both versions sit in the index
     and both are skipped by the rules.
4. `ix.add`, then `_touched` (`:75`) returns the dependency keys this record can affect:

*How to read this table:* one row per input table.
- "Keys touched" are the drawers marked as changed when a record of that kind arrives. Every
  answer that opened one of those drawers is redone.
- "Reasoning" says why those drawers and no others.

If a row touched too few drawers, some answers would go stale. If it touched too many, answers
would be redone for nothing; that wastes time but is never wrong.

| record | keys touched | reasoning |
|---|---|---|
| alias | `("login", org, email)` + `("staff", org, s)` for every s that ever held that address | identity for that login can change; passage ownership for everyone on that address can change |
| staff | `("staff", org, staff)` + `("login", org, e)` for each of their addresses | an active flag changes identity for every login of that person |
| mail | `("staff", org, s)` for everyone who ever held the recipient address | it may be a new winning ticket for any of them |
| dispatch | `("trip", org, trip, day)`, and clears that trip's cache entries | only riders on that trip read it |
| note | `("staff", org, owner)` | only the owner's answers show it |
| question | `("question", id)` | answer the new question |

**`answer` (`:127`)** builds the chain and records its dependency keys:
1. `("question", qid)` and `("login", org, login)` always.
2. `("staff", org, staff)` once identity resolves.
3. `("trip", org, trip, day)` once a trip is known.
4. A cancel stops after the passage (`:145`).
5. The decision goes through the cache (`_decision`, `:113`); the note never does (`:150`).

**The cache (`_decision`, `:113`).** Why cache decisions at all? At 09:00 thousands of riders
share a few hundred trips, so the same `(trip, minute)` decision is asked over and over:
- **Pilot:** 1,047 answers need a decision, but only 108 distinct pairs exist, so 939 lookups
  (90%) are hits.
- **Rollout:** 10,481 lookups, 1,096 misses.

Why it's safe:
- A decision reads **only shared transport rows**, never personal data.
- The key includes the exact question time `t`, because visibility depends on `t`.
- Any dispatch record for the trip deletes its entries (`_invalidate`, `:108`).
- Notes are never cached, so a forget can't be served stale from a cache.

**`_remember` (`:154`)** replaces a question's old dependency keys with the new ones in both maps.

**`apply(events)` (`:171`)** is the live path:
1. Ingest every event and union the touched keys.
2. Map the keys to question IDs through `_questions_on`.
3. Re-answer only those questions, and compare with the remembered groups.
4. Return the statuses, the recomputed IDs and the changed answers.

Because `apply` calls the same `ingest` and `answer` as the batch run, incremental and batch
can't diverge. `tests/test_live.py` checks it anyway.

## C8. `chief/explain.py`: the rider's reply and the proof

- **`reply` (`explain.py:67`)** is a decision tree:
  - no identity → "I can’t match this login to exactly one active person… ask the transport desk";
  - no valid pass → "I can’t find a valid boarding pass for you today… ask the transport desk";
  - a disputed pass → "your ticket records conflict… ask the transport desk";
  - cancel → "your pass for today was cancelled (Pass N)";
  - gate null → *"Mira, we’re still checking your gate. Please ask the transport desk. Your bus R017 leaves at 09:10."*;
  - gate known, and the rider says where they are ("I’m at Gate 4"). `rider_gate` (`:33`) reads
    this in any capitals, with the number in digits or words, or as "G4", "gate no. 4" or
    "gate #4". If two different gates are named and neither is marked "at", "near" or "by", it
    doesn't guess, and the reply falls back to "board at":
    - same gate → "stay at Gate 4";
    - different gate → "walk to Gate 7 … The walk takes 4 minutes, so leave by 09:05". The
      leave-by time is departure − walk − 1 minute spare; if it has already passed, "go now".
  - The rider's own sentence is used only to choose the wording, never as evidence.
- **`evidence` (`:111`)** gives one line per claim, each naming its record: rider (alias row), pass
  (mail, sender, sent/received, alias at send time), route, departure, gate (sheet and
  confirmation, or why it is not confirmed) and note.
- **`not_used` (`:155`)** lists the set-aside lists from `resolve`, sorted. A row with
  `at == access_ends` is worded "posted and cut off at 08:54, so never usable".
- **`tempting_mistakes` (`:171`)** covers three patterns:
  - the winning ticket mentions a different gate ("The sheet currently lists Gate 4");
  - a non-ticket mail quotes a pass or names a gate (the forwarded "Pass 14 … I heard Gate 3");
  - a confirmation that was valid earlier but whose access has ended.

**Why the trace can't leak:** explain prints only what `resolve` returns, and `resolve` never
returns future records (skipped at step 1), other people's mail (skipped at step 2), other-org
rows (unreachable keys) or forgotten notes (not visible).

## C9. `chief/context.py`: what a language model would see
`build` (`context.py:15`) is rebuilt from a fresh `answer` on every call and never cached. It
holds only:
- the question;
- the rider (staff key, alias row, name);
- the winning pass;
- the transport (route, departure, gate, sheet and marshal summaries);
- the visible note;
- a `rules` line ("state a gate only if transport.gate is not null; otherwise reply exactly: <desk line>").

Set-aside records are left out, because a model doesn't need them and fewer records means less
that can leak.

## C9b. `chief/language.py`: the optional Gemini layer (`--llm`)
**Why it exists:** a rider may ask in Hindi, or in romanised Hindi ("mera gate kaunsa hai"). Rules
can't read that, but a model can. The organisers asked for model use to be kept small, so the
model does *language only*, and as rarely as possible.

**How a reply flows with `--llm`:**
1. `reply` (`explain.py:67`) finds the rider's first name, then calls `understand`
   (`language.py:154`).
   - A plain-English question returns at once with no call. `plain_english` (`:66`) means ASCII
     and at least one common English word, which covers every question in the kit.
   - Otherwise one call (or the cache) returns the language and the gate the rider says they're
     at. That gate counts only if the number is written in the question in digits.
2. `_english_reply` (`:79`) builds the English reply exactly as before. The facts are now fixed.
3. `translate` (`language.py:167`):
   - `mask` (`:78`) turns the reply into a template: "{NAME}, walk to Gate {1}. Your bus {2}
     leaves at {3}…".
   - One call per (template, language), or the cache.
   - `valid_translation` (`:95`) requires the same placeholders, each once, and no digits of the
     model's own.
   - `unmask` (`:89`) puts the real values back locally.

**What can go wrong, and what happens:**

| situation | result |
|---|---|
| no key, network error, quota, bad JSON | English reply; counted as failed |
| translation drops `{2}` or adds "Gate 9" | rejected, not cached; English reply |
| model says "gate 3" but the question says 2 | gate ignored; neutral "board at Gate N" wording |
| more than 20 calls in one command | the rest stay in English |

**Cost on the kit's data: 0 calls** (all 12,238 questions are plain English). With every 09:00
question turned into Hindi, the outbox takes **4 calls** (one to read the question, three
reply templates), for 980 riders and for 9,800 alike: the cost doesn't grow with riders.

**Live check against the real Gemini (`gemini-3.5-flash-lite`):**

| what was run | calls | tokens in / out | result |
|---|---:|---:|---|
| Mira at 08:53, in Hindi: "मैं गेट 4 पर हूँ, कहाँ जाऊँ?" | 2 | 191 / 68 | "Mira, गेट 7 पर चल कर जाइए। … 09:05 तक निकल जाइए।" (walk to Gate 7, leave by 09:05) |
| the same command again | 0 | 0 / 0 | the same reply, from the cache |
| romanised Hindi: "mera bus kaunse gate pe hai?" | 2 | 177 / 52 | "Mira, गेट 7 पर R017 में सवार हों। …" (board R017 at Gate 7) |
| the whole kit's 09:00 outbox | 0 | 0 / 0 | byte-identical to the run without `--llm` |

The cache file afterwards holds four entries: two question results (language and gate) and two
templates such as "{NAME}, गेट {1} पर चल कर जाइए…". It holds no name, route, time or key. Every command
with `--llm` prints its calls, cache hits and tokens to stderr. The key comes from
`GEMINI_API_KEY` or a key file; it travels in a header, never in a URL, a log or the cache.

## C10. `chief/actions.py`: proposed actions, simulated
- **`plan` (`actions.py:29`)** takes the busiest question minute (the 09:00 batch). It produces one
  `rider_update` per person per distinct reply, keyed by `key_for` (`:25`) =
  `sha256(org|staff|day|reply)[:16]`, plus one `desk_alert` per trip with a sheet but no gate. The
  alert gives the reason: no confirmation, sheet and confirmation disagree, or conflicting copies.
- **`deliver` (`:67`)** simulates a channel that fails 10% of the time and retries up to five
  rounds. A key already delivered is skipped, so nobody gets two messages.
- Pilot result: **980 rider updates**, which equals the PDF's "updates due by 9:05" for 1,000
  employees. Delivery took 1,073 attempts, each message landed exactly once, and there were 11
  desk alerts.

## C10b. `chief/timeline.py` and `chief/serve.py`: the time machine
**Why it exists:** every rule here depends on the question's time. A single answer shows one
moment; the timeline shows the whole morning and *why* each change happened. That is the clearest
way to explain the system to a judge or a desk.

**How `build` (`timeline.py:45`) works:**
1. Pick the window. By default that's 45 minutes before the first question to 15 after the last
   (`default_window`, `:22`), constants in `config.py`. The question is the rider's own latest
   one, or `--ask`.
2. For each minute, make a throwaway `Question` and call `Engine.answer_as` (`engine.py:130`).
   That's the same path the real questions take; `answer(qid)` now just calls it. Nothing is
   stored.
3. `_hide_forgotten` (`:101`): if the answer's note was forgotten by the window's last minute
   ("now"), drop it from that minute. A note forgotten at 08:50 therefore doesn't appear at 08:45
   in a view up to 09:00.
4. Build the reply, evidence, set-aside lists and tempting mistakes with the usual `explain`
   functions.
5. Compare each minute with the one before. A change in the reply or the facts is a change point.
   `_causes` (`:129`) compares the records each answer rests on, in the order rider → pass → bus →
   note:
   - a record that **arrived** gets its time, for example "confirmation … (rev 5) posted 08:53,
     Gate 7";
   - a record that **left** gets its reason from the set-aside list ("access ended at 08:52",
     "lower pass than Pass 17"), or "belongs to the previous trip";
   - the same records with a new reply means "the leave-by time passed".

**`serve.py`** is an `http.server` on 127.0.0.1:
- one request at a time;
- three routes: the page, the rider list, and one rider's timeline as JSON;
- bad input gets a 400, never a crash;
- windows are capped at 6 hours;
- logins are kept out of the request log.

`timeline.html` fetches the JSON once, so dragging the slider costs no requests.

## C11. `chief/__main__.py`: the command line
- **Subcommands:** `run`, `explain` (by question ID, or `--login` + `--at HH:MM`, optionally
  `--show-context`), `replay --events FILE [--show N] [--json]`, and `actions`.
- **`cmd_replay` (`__main__.py:61`)** loads, runs, applies the events and prints:
  - each event's status;
  - conflicts for a human;
  - "recomputed N of M questions in X ms (full run: Y s)";
  - a summary per group, and the first N changes.
- **Log privacy:** a note event prints `(note id hidden)`, and a note change prints only "note
  added/removed/replaced" (`_describe_change`, `:104`). A privacy test caught an earlier version
  that printed the forgotten note's ID.

---

# D · Traces through real records

## D1. Mira at 08:52, pilot question `xea9e1cec7cb9`

**identity.** `_alias_rows_at(TW, "mira.sen@tamarind.example", 08:52)` finds `xbe4f3cfa73f6`
(U00803, valid since 3 Dec, no end). The ZZ row `xf92f9e2d44e4` lives under key
`(ZZ, mira.sen@…)` and is never looked at. Staff row `x75718bc5f311` is active, so the result is
**U00803 via `xbe4f3cfa73f6`**.

**passage.** U00803's TW addresses, sorted: `badge.825431@old.example`,
`badge.848888@old.example`, `mira.sen.bda0bc4@works.example`, `mira.sen@tamarind.example`.

Who held the two old badges:
- `badge.825431`: Priya Rao (U00802) until 08:30, then Mira.
- `badge.848888`: Mira until 08:30, then U00804.

*How to read this table:* one row per mail sent to any of Mira's four addresses (TW only). The
"at 08:52" column is what the passage rule decides at the question's minute:
- **valid**: a usable ticket;
- **invisible**: not yet sent or received, so it doesn't exist at 08:52;
- **not Mira's**: the address belonged to someone else when the mail was sent.

The last column names the passage step (C6) that decided it, and what changes at later minutes.

| mail | to | what it is | at 08:52 | which filter, and what happens later |
|---|---|---|---|---|
| `x2278a7fa6ea4` | badge.825431 | Pass 8 for **13 Dec**, sent 08:54 | invisible | step 1: not sent yet. Later: wrong day |
| `xc8949dabd746` | `BADGE.825431@OLD.EXAMPLE` | Pass 4, body says "Priya Rao", sent 08:04 | not Mira's | step 2: at 08:04 the address was Priya's, so this is Priya's ticket and never appears in Mira's trace |
| `xef918f709803` | badge.825431 | Pass 3, sent 07:11, received 08:58 | invisible | step 1. Later: still Priya's by step 2 |
| `x046e1a0de4b4` | badge.848888 | Pass 5, sent 07:11, received 08:58 | invisible | step 1. From 08:58 it's a **valid** Mira ticket (she held the badge at 07:11), but it loses to Pass 7 |
| `x228d65f06e82` | `BADGE.848888@OLD.EXAMPLE` | Pass 6, sent 08:04 | **valid** | Mira held the badge at 08:04. Uppercase is fine (lowercased at parse) |
| `x6996fbcf485b` | badge.848888 | Pass 10 for 13 Dec, sent 08:54 | invisible | step 1. By 08:54 the badge belongs to U00804, so it is never Mira's |
| `x48d7594004a1` | mira.sen.bda0bc4@works.example | Pass 16 from `tickets@tamarind-ops.example`, sent 08:57 | invisible | step 1. Later: decoy sender |
| `xa2bd7a888087` | mira.sen.bda0bc4@works.example | Priya: "my copy still says Gate 4", sent 08:57 | invisible | step 1. Later: not from the ticket sender |
| `x8856150b7694` | mira.sen@tamarind.example | **Pass 7**, sent and received 08:40 | **valid** | Mira's alias `xbe4f3cfa73f6` at 08:40 |
| `xea79c7ace5b1` | mira.sen@tamarind.example | chat "I heard Gate 3" + quoted `> Pass 14`, sent 08:52, received 08:53 | invisible | step 1. From 08:53: not from the ticket sender, and the pass is a quoted second line |
| `x1deff55f7fe9` | mira.sen@tamarind.example | Pass 17, sent 08:59, received 09:04 | invisible | step 1, even at 09:03 |

The valid passes at 08:52 are 6 and 7, so the max is **Pass 7 `x8856150b7694`**, and Pass 6 is set
aside as "lower pass than Pass 7". At 09:00, Pass 5 joins the valid set and also loses to Pass 7.
The ZZ "Pass 94" mail (`xd715469cb0f3`) is under a ZZ key and never seen.

**decision.** The key `(TW, trip26344870def3, 2026-12-14)` holds 7 rows:

*How to read this table:* every bus record filed under Mira's trip and day, with times converted
to India time. "Access ends" is the first minute the record is no longer usable; "—" means never.
The last column applies the decision rule at 08:52:
1. **Skipped** if posted after 08:52.
2. **Set aside** if it's a draft or already cut off.
3. Otherwise it's a **candidate**.

Then the newest sheet and the newest confirmation are picked **separately**, and the gate is given
only if they agree.

| row | kind, rev, gate | at (IST) | access ends | at 08:52 |
|---|---|---|---|---|
| `x818322a79ee7` | sheet 4, Gate 4 | 08:20 | — | candidate → superseded by rev 5 |
| `xbc3fdffec541` | sheet 5, Gate 7 | 08:52 | — | **best sheet** (at 08:52 <= t) |
| `x9939a2907a80` | sheet 6 (draft), Gate 4 | 08:54 | — | future: skipped |
| `xfe35abba3ce1` | sheet 8, Gate 4 | 09:10 | — | future: skipped |
| `xd05aec2f7ba4` | marshal 4, Gate 4 | 08:21 | **08:52** | access ended (08:52 < 08:52 is false) |
| `x05a9ea6c97a7` | marshal 5, Gate 7 | 08:53 | — | future: skipped |
| `x48ad3e255b7f` | marshal 7, Gate 4 | 08:54 | 08:54 | future: skipped |

Two rows live under other keys and are never read: the 13 Dec marshal rev 10 (`x8869a9472cb7`)
is under `(TW, trip, 2026-12-13)`, and the ZZ sheet rev 9 (`xcba7d14d3b56`) is under `(ZZ, …)`.

So the sheet is rev 5 (Gate 7), there is **no marshal**, and the gate is **null**:
`{"route":"R017","gate":null,"sheet":"xbc3fdffec541","marshal":null}`.

**note.** `xca8acd885385` (start 08:41, forgot 08:54) is visible at 08:52: *"Wait by the blue kiosk"*.

**reply.** *"Mira, we’re still checking your gate. Please ask the transport desk. Your bus R017
leaves at 09:10."*

## D2. One minute later: 08:53 (`x038050d17e3f`, asked in capitals)
- `x05a9ea6c97a7` (marshal rev 5, Gate 7, at 08:53) is now visible. Sheet 7 and marshal 7 agree,
  so the **gate is 7**.
- The forwarded chat `xea79c7ace5b1` has now arrived. It's set aside ("not from the ticket
  sender") and shown as a tempting mistake.
- Reply: *"Mira, walk to Gate 7. Your bus R017 leaves at 09:10. The walk takes 4 minutes, so
  leave by 09:05."*

## D3. 08:54: the note disappears
`visible(08:41, 08:54, 08:54)` is false, because the end is exclusive, so the note group is null.
The note's text and ID are absent from the JSONL row, the explanation and the model context
(`python3 -m chief explain … --at 08:54 --show-context`). Marshal rev 7 (`at == access_ends ==
08:54`) now appears as "posted and cut off at 08:54, so never usable", and the draft rev 6 as
"sheet is draft, not approved". The gate stays 7 at 09:00 and 09:03, because sheet rev 8 (09:10)
is still in the future.

## D4. Robin at 09:00, rollout question `x85af90aa8608`
- **identity:** login `robin.kaur.f8a80e2@tamarind.example` → **U03492** via alias `xbd8021f8e754`.
  It's one of 13 Robin Kaurs, and the only one whose answer is R070.
- **passage:** Pass 4 `xdfb8803bb178`, sent 08:04 to `badge.924572@old.example`. Robin held that
  badge until 08:30 (alias `x70e8a07998cb`), so it's Robin's ticket even though Robin no longer
  has the address at 09:00. This shows why the code walks every address the person ever held.
  Set aside:
  - `xa984699d4512`: for 13 Dec;
  - `x92bb933656da` and `x77457c72fb35`: not from the ticket sender;
  - `xc383f400ebab`: lower pass than Pass 4.
- **decision** on `trip22f0235446c8`:
  - best sheet: rev 6 `x4940216a5a3d`, Gate 4, posted 08:49;
  - best marshal: rev 6 `xac0ad47b004f`, Gate 4, posted 08:50;
  - they agree, so **Gate 4**.
  - Set aside: marshal rev 8 (posted and cut off at 08:51), marshal rev 5 (ended 08:49), draft
    sheet rev 7, sheet rev 5 (superseded).
  - Invisible: sheet rev 9 (Gate 8, posted 09:10), the ZZ sheet rev 10, the 13 Dec marshal rev 11.
- **reply:** Robin asks *"I’m at Gate 4. Where should I go?"* and gets *"Robin, stay at Gate 4.
  Your bus R070 leaves at 09:10."* Mira asks the same sentence at the same minute and gets "walk to
  Gate 7": same question, different riders, different evidence. This is the story's point.

## D5. Filters in action: a cancel with higher decoy passes (pilot `xaa1cf61c6771`)
Vihaan's winning ticket is **Pass 4, Cancel** (`x69b3ca979868`, 08:56). There are two tempting
higher numbers in his inbox:
- Pass 12 (`x75e2b84b7eb1`) from the wrong sender;
- Pass 7 (`x1d9859460c14`) for 13 December.

Without the sender and day filters, Pass 12 would win and Vihaan would be sent to a bus. With them,
the passage is `{"mail":"x69b3ca979868","alias":"xac3cdec40810","trip":null}`, decision and note
are null, and the reply is "your pass for today was cancelled (Pass 4)".

## D6. A shared mailbox (pilot `x9674f78de06f`)
The login is a `shift.…@works.example` address held by two active staff from 00:00 with no end.
`len(active) == 2`, so `Identity(None, "shared")`, and all four groups are null. The reply refuses
to share bus details and sends the rider to the desk. It doesn't say who else holds the address.

## D7. A live conflicting duplicate, step by step
Event (`fixtures/1000/dup_conflict.jsonl`): marshal `x05a9ea6c97a7` again, but with `gate: 5`.

1. `ingest` parses it, and `store.admit` finds `(dispatch, x05a9ea6c97a7)` with a different
   fingerprint. It's not a note, so the result is **CONFLICT**, and a report goes into
   `store.conflicts`.
2. `mark_disputed("dispatch", "x05a9ea6c97a7")`, then `add`. Both versions now sit under the trip
   key.
3. `_touched` deletes the trip's cache entries and returns `("trip", TW, trip26344870def3, 2026-12-14)`.
4. `apply` looks up `_questions_on[that key]`: the **54** questions whose pass names this trip.
5. Each is re-answered.
   - From 08:53, both versions have `at <= t`, so `disputed_now` is true. The marshal list loses
     rev 5, leaving no marshal, so the **gate is null** and the reply is "ask the desk".
   - Questions before 08:53 never see the record (it's in the future), so they're unchanged.
6. Result: 51 answers changed (decision only), in a few milliseconds. A full run takes about 0.25 s.

The exact copy (`dup_exact.jsonl`) stops at step 1 as DUPLICATE: 0 recomputed, 0 changed. The
forget sent twice is FORGET then DUPLICATE: 6 recomputed, 2 changed (08:52 and 08:53 lose the
note; 08:43 is before the new 08:50 forget).

---

# E · How each claim is proven (106 tests, `python3 -m unittest discover -s tests -t .`)

*How to read this table:* one row per test file in `tests/`.
- "Tests" is how many test functions it holds; the column adds up to 106.
- "What it proves" lists the claims, roughly one per test.
- "How" says what data the tests use: the real pilot or rollout rows, or tiny hand-built worlds of
  a few records that isolate one rule.

To run just one file: `python3 -m unittest tests.test_passage`.

| file | tests | what it proves | how |
|---|---:|---|---|
| `test_time.py` | 5 | offsets compare as instants; `Z` and naive handling; half-open windows; service day; IST formatting | direct calls, including the string-comparison trap |
| `test_identity.py` | 7 | case-insensitive login; ZZ alias unreachable; inactive → all null; shared mailbox → null; `end == t` invisible; `start == t` visible; another-org question sees nothing | real pilot rows plus tiny hand-built worlds (`tests/helpers.py`) |
| `test_passage.py` | 14 | Mira holds Pass 7 all morning; the forwarded Pass 14 is rejected; a mail received after t is invisible; wrong day and decoy sender; another rider's mail never shown; ZZ Pass 94 unreachable; Pass 10 > Pass 9; latest sent breaks ties; cancel → downstream null; no pass → downstream null; reassigned address keeps the pass with the sent-time owner; shared address counts for nobody; fullmatch only; sent/received exactly at t | pilot and tiny worlds |
| `test_mira_timeline.py` | 10 | the exact 6-row table; the 08:52 → 08:53 change; each decoy rejected for its own reason (day, org, `at == access_ends`, draft, future); rev 8 at 09:10 makes it null again; Robin R070 → Gate 4; rollout Mira → Gate 7 | pilot and rollout |
| `test_privacy.py` | 5 | for **all 1,113** pilot questions, every printed record ID and staff key is one the asker may see; forgotten notes absent (text, ID, the word "suppressed"); replay logs carry no note content; context names at most one person and no ZZ | a generic allow-list check |
| `test_live.py` | 8 | exact duplicate no-op; conflict → disputed, reported, gate null; forget twice applies once; new marshal recomputes only its trip; unforget is a conflict; **40 random events: incremental == batch**; cache hits and invalidation; notes never cached | fixtures and a seeded random generator |
| `test_changed_cases.py` | 7 | five mutations (delayed confirmation, Gate 11, reassigned address with the F14 question, earlier forget, new Pass 8 on another trip); no `checks.jsonl` copied; the one command runs on a changed folder | `scripts/make_changed_case.py` output |
| `test_decision.py` | 4 | dispatch `kind` and `status` match exactly ("Approved" is not approved, "Confirmed" is not confirmed, an unknown kind is ignored); one random changed dataset gives the same answers as the baseline | tiny worlds, plus one seeded round of `scripts/fuzz.py` (see F5) |
| `test_timeline.py` | 16 | Mira's morning: the gate drops at 08:52 (confirmation expired), Gate 7 at 08:53 (rev 5), another bus at 09:04 (Pass 17), "go now" at 09:06; `answer_as` equals every stored pilot answer; nothing is stored; a note forgotten by the view's "now" appears nowhere, but shows in a view that ends earlier; nothing after the view; no other rider's records; the page's routes, 400s and 127.0.0.1-only binding; the CLI | the pilot and tiny worlds |
| `test_language.py` | 16 | the `--llm` layer, against a fake Gemini that never touches the network: plain English costs no call; a Hindi question gets a Hindi reply with local facts; nothing personal or factual is sent; the cache gives one call per template and none next run; dropped placeholders and made-up digits are rejected; a gate not written in the question is ignored; errors, no key and the call cap fall back to English; the key is sent in a header only; `run` never loads the layer or the network | a tiny world and a fake sender |
| `test_reply.py` | 8 | where the rider says they are is read in any capitals, in words ("gate four") and short forms ("G4", "gate no. 4"); a gate marked "at" wins; two unmarked gates mean no guess; the wording never changes the four groups | tiny worlds and plain strings |
| `test_robustness.py` | 6 | shuffled input gives identical answers; a missing table means empty; a damaged line is skipped; the one command from the repo root; the files opened are exactly the six tables; no data literals in the source | temporary folders, a `Path.open` spy, a grep |

All 106 pass on Python 3.13.7 and on 3.9.6 (`/usr/bin/python3`).

---

# F · Baseline, measurement and complexity

## F1. The baseline (`baseline.py`)
It implements the same rules again, independently, with **no indexes**. Per question:
1. Scan all aliases for the login (40k rows in the rollout), and scan staff for each candidate.
2. Scan all aliases for the person's addresses.
3. Scan **all mail** (61k).
4. For each candidate ticket, scan all aliases again for the sent-time owner.
5. Scan all dispatch and all notes.

It parses timestamps once at load, like the entry, so the comparison is about lookups, not parsing.
It scores 4452/4452 and 44500/44500, which is a second, independent reading of the rules giving
the same answers.

## F2. Complexity
- **Entry:** load is O(N) over all records (parse + fingerprint + append). Each question is
  O(k), where k is tiny: about 1–2 alias rows per login, about 4 addresses and a few mails per
  person, about 9 dispatch rows per trip, and a decision often served from the cache. Total:
  **O(N + Q·k)**.
- **Baseline:** O(Q · (A + M)), about 11k × 100k ≈ 10⁹ row checks for the rollout.
- **Live update (entry):** O(affected questions · k). For one new confirmation that's 54 of 1,113
  questions (pilot) or 60 of 11,125 (rollout), in about 2 ms.

## F3. Measuring correctly (`scripts/measure.py`, `scripts/bench.py`)
- Wall time comes from `time.perf_counter()` around the whole child process: load + answer + write.
- Peak memory comes from `resource.getrusage(RUSAGE_CHILDREN).ru_maxrss`. **The trap:** this is
  the largest child the calling process has *ever* waited for. If one script measured all four
  runs, later readings would be polluted by earlier ones. So every measurement runs inside a fresh
  `measure.py` process with exactly one child.
- **Units:** macOS reports bytes and Linux reports KiB, so `measure.py` converts to MiB.
- **Time after one update:**
  - for the entry, the in-process `replay` timing with `fixtures/<size>/new_marshal.jsonl`;
  - for the baseline, a full rerun on a copy of the folder with that record appended (it has no
    incremental path).

## F4. Numbers
See `bench/results.md` (generated by `python3 scripts/bench.py`; nothing typed by hand).

*How to read this table:* one row per solver per dataset size.
- **"Approach"**: Entry is `chief`; Baseline is the full-scan `baseline.py`.
- **"Total seconds"**: wall time for one complete run (load + answer every question + write the
  file), measured in its own process.
- **"Peak memory in MiB"**: the most memory that process used at any moment.
- **"Time after one update"**: how long it takes to get correct answers again after one new
  confirmation arrives for Mira's trip. The entry redoes only the affected answers; the baseline
  has no live path, so it reruns everything.
- **"Checker points"**: the official checker's score, which must be a PASS.

Compare Entry with Baseline at the same size: the answers are identical, so the difference is
purely speed and memory.

Measured on 13 Dec 2026 on an Apple M2 (16 GiB RAM, macOS 26.5.1, Python 3.13.7):

| People | Approach | Total seconds | Peak memory in MiB | Time after one update | Checker points |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1,000 | Baseline | 4.65 | 33.6 | 4.64 s (full rerun) | 20.00/20 |
| 1,000 | Entry | 0.32 | 36.1 | 2.6 ms (re-answered 54 of 1,113) | 20.00/20 |
| 10,000 | Baseline | 487.91 | 176.8 | 517.24 s (full rerun) | 20.00/20 |
| 10,000 | Entry | 2.79 | 175.6 | 3.5 ms (re-answered 60 of 11,125) | 20.00/20 |

**What the numbers say:**
- **10× the people makes the baseline about 100× slower** (4.65 s → 488 s), because it scans every
  table for every question: 10× questions × 10× records. The entry grows about 9× (0.32 s →
  2.79 s), roughly in line with the data.
- **After one update**, the entry is correct again in 3.5 ms. The baseline needs another 8½
  minutes.
- **Memory is about equal.** Both keep all parsed records; indexing costs almost nothing extra.
- **A caveat:** other apps were busy during this run (load average about 4 to 12 on 8 cores), so
  absolute times are pessimistic. An earlier partial run measured 2.67 s (baseline) and 0.19 s
  (entry) for 1,000 people. The ratios are the meaningful part.

## F5. Random changed datasets (`scripts/fuzz.py`)

**The question it answers:** "will it hold up on data we haven't seen?" The checker can grade only
the two datasets we were given. So we make new ones and check the entry against the baseline,
which is independent code.

**How a round works:**
1. Copy the pilot and pick random riders who ask questions (80 or 200 per round).
2. Change 2 to 6 of each rider's records, aimed at the rules' edges:
   - times set exactly at the question minute, or one minute either side, and open-ended
     windows;
   - the same instant written in another time zone (`+05:30`, `+00:00`, `Z`, `-04:00`,
     `+09:00`);
   - tied pass numbers and send times;
   - near-miss ticket lines (`Pass 07`, double spaces, lowercase `pass`, a trailing space,
     another day);
   - sender spellings;
   - addresses moved to another person or shared by two;
   - inactive staff rows;
   - tied revisions, drafts, swapped kinds, other gates, rows cut off when posted, other days and
     trips;
   - note windows and ties, and logins in other capitals or with spaces.
3. Run both solvers and compare all four groups for every question.

*How to read the result:*

| run | rounds | questions compared | answers changed per round | disagreements |
|---|---:|---:|---:|---:|
| seed 1, 80 riders per round | 40 | 44,520 | about 400–600 of 1,113 | 0 |
| seed 2, 200 riders per round | 40 | 44,520 | about 900 of 1,113 | 0 |

- "Answers changed per round" is measured against the real pilot answers, sampled on two rounds of
  each run. It shows the random changes really reach the rules; otherwise agreement would mean
  little.
- **Before the final run it found one real difference.** The entry lowercased `status` and
  `kind`, so a sheet marked `"Approved"` gave a gate; the baseline required exactly `approved`.
  The entry now matches exactly (G16), and `tests/test_decision.py` pins this down. That test
  file also runs one random round on every test run.
- **What it can't catch:** a rule both programs read the same wrong way, or a bug in the time
  parser they share. Only the organisers' checker can judge those (part H).

---

# G · Design decisions and the alternatives that lost

*How to read this table:* one row per design choice.
- "Alternatives" are the obvious other ways to do it.
- "Chosen" is what the code actually does.
- "Why" is the reason the alternatives lost.

Each row is a ready answer to "why didn't you just …?".

| # | decision | alternatives | chosen | why |
|---|---|---|---|---|
| G1 | conflicting duplicate | keep first; keep latest | **dispute: no version is evidence, the group degrades to null, a human is told** | GUIDE: arrival order proves nothing; the story's answer to disagreement is "ask the desk" |
| G2 | a forget arriving live | treat as conflict; accept any update | **one-way forget: accept only an added or earlier `forgot`** | forgetting is a story event and only increases privacy; "unforget" stays suspicious |
| G3 | other organisations | drop at load; filter in each function | **every key starts with org** | structural: no code path can forget the filter, and a ZZ question would still work correctly |
| G4 | who owns a ticket | precompute tickets per person at load | **resolve at query time from raw facts** | addresses change hands; precomputed ownership would need custom invalidation on every alias change |
| G5 | batch vs live | separate incremental code | **one engine: ingest, then answer** | the two can't drift; the test is a check, not the only defence |
| G6 | caching | none; cache whole answers | **decisions only, keyed (org, trip, day, t)** | the 09:00 fan-out repeats them about 9 times in 10; they hold no personal data; notes are never cached because of forgets |
| G7 | service day | constant in config | **the question's India date (pinnable)** | no hardcoded date; works on a re-dated changed case |
| G8 | recipient active at sent time? | require it | **don't require it (literal GUIDE)** | both readings PASS at both sizes, so the data can't decide; it's flagged for a human |
| G9 | note JSON shape | `{id,text}`, `{note,text}` | **`{source,text}`** | GUIDE shows only `null`; the checker grades the group on its own and accepted this shape first time |
| G10 | what explanations list | everything considered | **only same-org records available at t that belong to the asker** | GUIDE forbids other-org, future and withdrawn material in the "visible trace" |
| G11 | mail bodies | keep them | **reduce to facts at parse** | less memory, and private text can't leak from the index |
| G12 | packaging | `src/` + PYTHONPATH | **`chief/` at the repo root** | the judges' one command works with no setup |
| G13 | measuring memory | one bench process | **one wrapper process per measurement** | the RUSAGE_CHILDREN max-so-far trap |
| G14 | baseline | reuse the entry's rules | **independent code** | an honest speed comparison *and* a cross-check of the rules |
| G15 | damaged input | crash | **skip the line and warn** | one bad line must not sink 11,000 answers |
| G16 | dispatch `kind` / `status` spelling | ignore case | **exact match only** | GUIDE makes only login addresses case-insensitive; only an exact `approved` / `confirmed` may authorise a gate. Found by the random-dataset check (F5) |
| G17 | Gemini key | no model at all, or a model per question | **model for language only, behind `--llm`** | answers stay exact, free and offline; non-English riders still get understood; masked templates and a cache make the cost flat (4 calls for a whole Hindi outbox) |
| G18 | explaining answers over time | one answer per question | **a timeline through the same `answer_as`, with causes** | shows *why* the answer changes; it can't disagree with the answers file; privacy is judged against the view's "now" |

---

# H · Limitations and what needs a human

- **Conflicting duplicates** are refused rather than resolved. A person must say which version is
  true; the resolution then arrives as an event.
- **The recipient-activity reading (G8)** should be confirmed with the organisers.
- **Exact `status` and `kind` (G16)** is also a reading: if the organisers meant "Approved" to count,
  those rows would be missed. The given data is all lowercase, so it can't tell.
- **Shared mailboxes** (13 pilot, 125 rollout) get no answer. They should be split.
- **A disputed ticket nulls the whole passage**, which is conservative: it may hide a valid pass
  that would have won anyway.
- **A disputed draft sheet still nulls the gate** once it's available. Also conservative: any
  dispute on the trip-day means "ask the desk".
- **App openers vs the 09:00 batch** can't be told apart in this data, so the outbox has one lane.
  The next step adds a priority lane.

---

# I · Questions a judge will ask, with answers

1. **"Walk me through Mira at 08:52."** The sheet moved R017 to Gate 7 at 08:52. The only
   confirmation in force (rev 4, Gate 4) had its access end at 08:52, and ends are exclusive. The
   new confirmation is posted at 08:53. Two witnesses are required and only one exists, so "ask
   the desk".
2. **"Why both the sheet and the marshal?"** GUIDE requires them to agree. The PDF says "If the
   records disagree, say 'We’re still checking…'". One source alone can be wrong; two independent
   ones agreeing is the safety bar.
3. **"Why rank them separately?"** They're independent witnesses. Each must be at its own newest
   version before comparing. Taking the newest row of either kind leaves one witness.
4. **"How do you know which of 29 Mira Sens is asking?"** Not by name. By the login, the
   organisation and the alias window at that minute, and exactly one active person must match.
5. **"What if a login is shared?"** Two active owners means no answer (13 / 125 cases). We never
   guess between people.
6. **"Why resolve the ticket's recipient at the sent time?"** An address can change owners while a
   mail is in transit. Priya's Pass 4 went to `badge.825431` at 08:04, and Mira got that address at
   08:30. It's Priya's ticket.
7. **"What about the forwarded 'Pass 14'?"** It's the wrong sender, and the pass is on a quoted
   second line. Only a first line from `tickets@tamarind.example` counts.
8. **"How do you treat a duplicate event?"** An identical copy is a no-op (fingerprint match, 0
   recomputed). A same-ID different copy is disputed: no version is used, the affected riders are
   told to ask the desk, and a person is alerted.
9. **"Why not keep the first copy?"** Arrival order proves nothing (GUIDE). Guessing could send a
   rider to the wrong gate.
10. **"What happens when Mira forgets her note?"** A forget is applied once; repeats are no-ops.
    From that minute the note is in no answer, explanation, model context, log or cache. Before
    that minute, earlier answers still show it, because rules apply at the question's time.
11. **"How do you guarantee no cross-organisation leak?"** Every lookup key starts with the org.
    There's no code path to a ZZ row from a TW question. A test checks every printed ID for all
    1,113 questions.
12. **"What gets recomputed after a change, and how do you know it's right?"** Each answer records
    the keys it read, and an event maps to keys and then to questions. A new confirmation
    re-answers 54 of 1,113 in about 2 ms. Incremental equals batch on 40 random events (218
    changed answers).
13. **"What's in your cache, and why is it safe?"** Only decisions, which come from shared
    transport rows, keyed with the exact minute. Any record for that trip clears it. Notes are
    never cached.
14. **"How did you measure memory?"** `ru_maxrss` of a single child, in its own wrapper process,
    because RUSAGE_CHILDREN is a max over all children so far. macOS reports bytes.
15. **"Isn't your baseline a straw man?"** It's the obvious first implementation (scan the tables
    per question), it's correct (PASS), and it parses once like the entry. The difference is
    purely indexing.
16. **"How do you know nothing is hardcoded?"** Five changed cases, located by rule, with asserted
    outcomes (for example Gate 11 is followed), plus a grep test for data literals in the source.
17. **"Why do 6,163 rollout riders get 'ask the desk'?"** At their minute, their trip's newest
    approved sheet has no agreeing confirmation. The checker agrees with every one; it's the safe
    answer by design.
18. **"What's the next step?"**
    - A live stream into the same engine.
    - A 09:00 fan-out with a priority lane for app users.
    - A desk console for disputes and unconfirmed trips.
    - Asking the organisers about G8.
19. **"Will it work on our hidden data?"** Nobody can promise that for unseen data, but here's
    the evidence:
    - nothing data-specific is in the code (a test greps for it);
    - five changed cases give the expected answers;
    - 80 random changed datasets (89,040 questions) give the same answers as an independently
      written baseline.

    The remaining risk is in readings GUIDE leaves open, listed in part H.
20. **"Did you use the Gemini key?"** Yes, but only for language, behind `--llm`.
    - It reads a non-English question and translates the reply.
    - The facts are decided by the rules first, and the model only ever sees masked templates.
    - On the kit's data it makes 0 calls. With every 09:00 question turned into Hindi, the whole
      outbox takes 4 calls, for 980 riders and for 9,800 alike.
    - A wrong translation is detected and replaced by English.
21. **"Why did Mira's answer change at 08:52?"** Run `python3 -m chief timeline … --login
    mira.sen@tamarind.example`, or drag the page to 08:52.
    - Sheet rev 5 (Gate 7) was posted at 08:52.
    - The rev 4 confirmation's access ended at the same minute.
    - With a sheet and no agreeing confirmation, the rule is "ask the desk".

    At 08:53, confirmation rev 5 agrees, so she's sent to Gate 7.

---

# J · Glossary

- **alias row:** "staff S owns address E from `start` until `end`". One person has several, and an
  address can pass between people.
- **staff key:** the employee key (`U00803`), the identity the answer reports.
- **pass:** a ticket mail whose first line is `Pass N | Board TRIP | DAY` or `Pass N | Cancel | DAY`.
- **trip / route:** the trip token comes from the pass (`trip26344870def3`); the route (`R017`)
  comes from the sheet.
- **sheet:** the transport team's plan for a trip; it must be `approved`.
- **marshal:** the boarding staff's confirmation; it must be `confirmed`.
- **access_ends:** the moment a record stops being usable (exclusive).
- **half-open window:** `start <= t < end`.
- **disputed:** the same record ID seen with different content; never used as evidence.
- **dependency key:** what an answer read, such as `("trip", org, trip, day)`; used to find which
  answers to redo after a change.
- **fingerprint:** SHA-256 of canonical JSON, used to tell exact duplicates from conflicts.
- **idempotency key:** `sha256(org|staff|day|reply)`, so a retried send never produces a second
  message.
