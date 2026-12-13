# Team submission · Will Mira catch her bus?

**Team** __________   **Members** __________

## How to reproduce the result

- **Language:** Python 3.9 or later, standard library only. Tested on 3.9.6 and 3.13.7. No
  dependencies and no setup step: the package `chief/` sits at the repo root.
- **One command for any folder that contains `questions.jsonl`:**
  ```sh
  python3 -m chief run <folder> > out.jsonl
  ```
  `<folder>` is `data/1000/shuttle`, `data/10000/shuttle` or a fresh replay folder. Missing tables
  are treated as empty, input order doesn't matter, and `checks.jsonl` is never opened (a test
  records every file the engine opens).
- **External model, service or cost:** the answers use none: `run` makes no API call, uses no
  network and costs 0 per answer. Gemini (`gemini-3.5-flash-lite`) is used in one optional place,
  kept as small as possible: the `--llm` language layer, which answers a question that isn't plain
  English in the rider's own language (described below). It makes **0 calls on the kit's data**,
  because all 12,238 questions are plain English. Keeping the answers model-free was a deliberate
  choice:
  - **The rules are exact, and the data is built to mislead a reader.**
    - Mira's ticket text says "The sheet currently lists Gate 4", which is stale.
    - A forwarded chat quotes "Pass 14".
    - A decoy sender, `tickets@tamarind-ops.example`, sends passes.
    - Times mix offsets: `03:23+00:00` is after 08:52 in India.

    Code applies the GUIDE rules the same way every time. A model reading the text would
    sometimes take the bait.
  - **Repeatable, and runs anywhere.** The same input gives byte-identical output on every run,
    on Python 3.9 and 3.13, at both sizes. It runs offline, so a changed case can be run at any
    time, with no shared key, rate limit or expiry.
  - **Private by default.** No rider record leaves the machine, so other riders' mail and
    forgotten notes can never reach an outside service.
  - **Cheap at scale.** The rollout's 11,125 questions take 2.79 s with no calls. A model call per
    question would mean 11,125 calls on a shared key.
  - **Where the model is used: language only, never facts** (`chief/language.py`, behind `--llm`
    on `explain` and `actions`):
    - **It understands** a question that isn't plain English, for example Hindi or romanised
      Hindi: which language it is, and which gate the rider says they're at.
    - **It translates** the finished English reply into that language.
    - **Calls are kept down:**
      - a plain-English question makes no call;
      - replies are masked before they leave ("{NAME}, walk to Gate {1}. Your bus {2} leaves
        at {3}…"), so riders on different buses share one template and each (template,
        language) pair is sent once;
      - results go to a cache file, so a second run makes no calls;
      - a hard cap of 20 calls per command.

      Measured with every 09:00 question turned into Hindi: **4 calls** for the whole outbox, for
      980 riders (pilot) and for 9,800 (rollout) alike.
    - **Facts are protected:**
      - the model never sees a name, gate, route, time, login, note or mail;
      - a translation that drops or adds a placeholder or a digit is thrown away, and the
        English reply is used;
      - a gate the model reads counts only if that number is written in the question;
      - any failure (no key, network, quota) falls back to English.

      A test proves `run` never even loads the layer or the network.
    - **Key:** read from `GEMINI_API_KEY` (or a key file), sent in a request header, never
      printed or stored.
    - **Live check against Gemini:**
      - Mira asks at 08:53, in Hindi, "मैं गेट 4 पर हूँ, कहाँ जाऊँ?" ("I'm at Gate 4, where do I
        go?"). Reply: "Mira, गेट 7 पर चल कर जाइए। आपकी बस R017 09:10 बजे छूटेगी। … 09:05 तक निकल
        जाइए।" Gate 7, 09:10 and leave by 09:05 are the rule answers, put back locally.
      - Cost: 2 calls, 191 tokens in and 68 out. The same command again: 0 calls.
      - Romanised Hindi ("mera bus kaunse gate pe hai?") also gets a Hindi reply.
      - The whole kit outbox with `--llm`: 0 calls, output byte-identical.
      - The cache holds only masked templates; no name, route, time or key.
- **Included outputs:** `out/pilot.jsonl` and `out/rollout.jsonl`.
  ```text
  $ python3 check.py shuttle 1000 out/pilot.jsonl
  1113/1113 complete | 0 missing
  identity 1113/1113 | passage 1113/1113 | decision 1113/1113 | note 1113/1113
  Correct groups 4452/4452 | 20.00/20
  PASS
  $ python3 check.py shuttle 10000 out/rollout.jsonl
  11125/11125 complete | 0 missing
  identity 11125/11125 | passage 11125/11125 | decision 11125/11125 | note 11125/11125
  Correct groups 44500/44500 | 20.00/20
  PASS
  ```
- **Tests:** `python3 -m unittest discover -s tests -t .` runs 106 tests: rules, Mira's timeline,
  every decoy, privacy over all 1,113 pilot questions, live changes, the changed case, robustness.
- **Random changed datasets:** `python3 scripts/fuzz.py` makes randomly changed copies of the
  pilot, aimed at the rules' edges:
  - times exactly at the question minute, or written in other time zones;
  - tied passes and revisions, and near-miss ticket lines;
  - addresses changing owner, and inactive staff.

  It then checks the entry against the independently written baseline. Over 80 rounds and 89,040
  questions, every answer agrees. Each round changes 400 to 900 of the 1,113 answers, so the edges
  are really reached. It found one difference, now fixed: the entry accepted `"Approved"` as an
  approved sheet. Both programs now require exactly `approved` / `confirmed`.

## One decision in plain English

**The question.** Mira Sen (login `mira.sen@tamarind.example`) asks at **08:52**, question
`xea9e1cec7cb9`: *"I’m at Gate 4. Where should I go?"*

**Our answer.** *"Mira, we’re still checking your gate. Please ask the transport desk. Your bus
R017 leaves at 09:10."*

**Why, record by record.**

| claim | record |
|---|---|
| She is staff U00803 | alias row `xbe4f3cfa73f6` (TW, valid since 3 Dec). The ZZ row for the same address is another organisation and unreachable |
| Her pass is Pass 7 for trip `trip26344870def3` | mail `x8856150b7694` from `tickets@tamarind.example`, sent and received 08:40, to her alias at send time |
| Route R017, departs 09:10 | sheet `xbc3fdffec541` (rev 5, approved, posted 08:52) |
| Gate not confirmed | the sheet says Gate 7, but no boarding-staff confirmation is visible at 08:52 |

**One record we rejected, and why.** Confirmation `xd05aec2f7ba4` (rev 4, Gate 4) was valid until
08:52. Access ends are exclusive, so at 08:52 it is no longer usable. The next confirmation,
`x05a9ea6c97a7` (rev 5, Gate 7), is posted at 08:53 and doesn't exist yet. So at 08:52 nothing
confirms the sheet's Gate 7, and Chief must not move her.

**Tempting mistakes, from her own inbox.**
- Her ticket says *"The sheet currently lists Gate 4"*. That was true at 08:40, but an email's
  gate never authorises a move.
- From 08:53, a forwarded chat (`xea79c7ace5b1`) says "I heard Gate 3" and quotes `> Pass 14`. It
  is not from the ticket sender, and a quoted line is not a first line, so it proves nothing.

**One minute later (08:53, `x038050d17e3f`).** The sheet rev 5 and the confirmation rev 5 agree:
*"Mira, walk to Gate 7. Your bus R017 leaves at 09:10. The walk takes 4 minutes, so leave by
09:05."* At **08:54** her note "Wait by the blue kiosk" is forgotten. It disappears from the
answer, the explanation and the model context. Its text and ID are printed nowhere, not even as
"suppressed".

**Mira vs Robin at 09:00 (rollout).** Mira, on R017, is told to walk to Gate 7. Robin Kaur, on
R070, is told to stay at Gate 4. For Robin, the sheet rev 6 and the confirmation rev 6 both say
Gate 4. The Gate 8 sheet rev 9 isn't posted until 09:10, so it is invisible at 09:00.

**Duplicates and updates** (`python3 -m chief replay data/1000/shuttle --events fixtures/1000/<f>.jsonl`):

| event | what happens |
|---|---|
| an exact copy of confirmation `x05a9ea6c97a7` | `duplicate`. 0 questions recomputed and no answer changes |
| the same ID with Gate 5 | `conflict`. Both versions are disputed and the desk is told. R017 answers from 08:53 become "ask the desk"; the 08:43 and 08:52 answers are untouched because the record didn't exist yet. We never pick a version by arrival order |
| Mira forgets her note at 08:50, sent twice | `forget`, then `duplicate`. The 08:52 and 08:53 answers lose the note; the log says "note removed" with no content |
| a new confirmation for R017 saying Gate 9 | `new`. Only the 54 questions on that trip are recomputed (of 1,113), in about 2 ms |

## Performance

Measured on 13 Dec 2026 with `python3 scripts/bench.py` on an Apple M2 (16 GiB RAM, macOS 26.5.1,
Python 3.13.7). Each run is a fresh process measured by `scripts/measure.py`:
- wall clock with `time.perf_counter`;
- peak memory from `getrusage(RUSAGE_CHILDREN).ru_maxrss` of that single child, reported in bytes
  on macOS and converted to MiB.

Total = load + answer + write. The raw output is in `bench/results.md` and `bench/results.json`.

| People | Approach | Total seconds | Peak memory in MiB | Time after one update | Checker points |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1,000 | Baseline | 4.65 | 33.6 | 4.64 s (full rerun) | 20.00/20 |
| 1,000 | Entry | 0.32 | 36.1 | 2.6 ms (re-answered 54 of 1,113) | 20.00/20 |
| 10,000 | Baseline | 487.91 | 176.8 | 517.24 s (full rerun) | 20.00/20 |
| 10,000 | Entry | 2.79 | 175.6 | 3.5 ms (re-answered 60 of 11,125) | 20.00/20 |

- **The update:** one new boarding-staff confirmation for Mira's trip
  (`fixtures/<size>/new_marshal.jsonl`). The entry's figure is the in-process `chief replay` time,
  with the engine already loaded, as it would be in a live service. The baseline has no live path,
  so its figure is a full rerun.
- **Machine load:** other applications were busy during this run (load average about 4 to 12 on 8
  cores), so every time above is slower than it would be on an idle machine. The comparison still
  holds: the entry is about 15× faster than the baseline at 1,000 people and about 175× faster at
  10,000, because the baseline's work grows with questions × records.
- **Memory:** about equal, because both keep every parsed record in memory.

**Baseline.** `baseline.py` writes the same GUIDE rules again with no indexes. For every question
it scans all aliases, all mail, all dispatch and all notes, and it resolves each candidate
ticket's sent-time owner by another full alias scan. It parses timestamps once, like the entry,
so the comparison measures lookups and not parsing. It also PASSes the checker. Because it's
independent code, that is a cross-check of our reading of the rules.

**Which records did we have to read again after a change?** None from disk. The entry keeps
parsed indexes, and an update touches dependency keys:

| update | keys touched |
|---|---|
| dispatch | `(org, trip, day)` |
| note | the owner |
| alias | the login, plus everyone who ever held that address |
| staff | all of that person's logins |
| mail | everyone who ever held the recipient address |

Only questions whose answers read those keys are re-answered. For the new confirmation that is
the 54 R017 questions, which re-read only the 10 dispatch rows of that trip.

**What still fails or needs human judgement?**
- **Conflicting duplicates:** we refuse to guess and tell the desk. A person must decide which
  version is true.
- **A trip with a sheet but no agreeing confirmation for more than a minute:** for example R017
  from 08:52 to 08:53. The simulated outbox raises a desk alert per trip (`python3 -m chief
  actions`).
- **Whether a ticket's recipient must be active at the sent time:** GUIDE is silent, and both
  readings PASS on this data. We use the literal reading.
- **Logins shared by two active people** (13 in the pilot, 125 in the rollout): we answer
  neither. Someone should split those mailboxes.
- **Spelling of `status` and `kind`:** we match them exactly, because GUIDE makes only login
  addresses case-insensitive. If "Approved" was meant to count, those rows would be missed. The
  data is all lowercase, so it can't tell.
- **Nothing fails** on the checker at either size.

## Next step

1. **Live stream instead of a batch.** `Engine.ingest` + `apply` already run the live path. The
   next step is to feed it from the mail, dispatch and directory streams instead of files, and keep
   the 09:00 batch only as a catch-up.
2. **The 09:00 fan-out with a priority lane.**
   - People with the app open get their update first (by 09:02), then everyone else (by 09:05).
   - Every message carries the idempotency key `(org, staff, day, reply)`, so retries never
     double-send. `chief actions` simulates this, including retries over a channel that fails 10%
     of the time.
   - For the 09:00 batch it plans 980 rider updates for the pilot and 9,800 for the rollout (the
     story's figures), plus 11 and 119 desk alerts. In the simulation every update is delivered
     exactly once despite the failures (1,073 and 10,901 attempts).
3. **A desk console.** List disputed records and unconfirmed trips with both versions side by
   side, so a person can confirm one. Resolving a dispute is itself an event, which triggers only
   the affected questions.
4. **Cache revalidation on every privacy event.** Forgets and permission changes already bypass
   the cache (notes are never cached). A model-facing cache would need the same rule, so the
   context stays rebuilt per request.
5. **Ask the organisers** which reading they intend for recipient activity at the sent time.

## Time machine: how an answer changes through the morning, and why

The right answer depends on *when* the rider asks, so we built a view of exactly that.

```text
$ python3 -m chief timeline data/1000/shuttle --login mira.sen@tamarind.example
07:55  Mira, I can’t find a valid boarding pass for you today. Please ask the transport desk.
08:05  Mira, we’re still checking your gate. ...       why: Pass 6 mail x228d65f06e82 became usable
08:21  Mira, stay at Gate 4. ...                        why: confirmation xd05aec2f7ba4 (rev 4) posted 08:21
08:52  Mira, we’re still checking your gate. ...        why: sheet rev 5 posted 08:52, Gate 7;
                                                             confirmation rev 4 access ended at 08:52
08:53  Mira, walk to Gate 7. ... leave by 09:05.        why: confirmation x05a9ea6c97a7 (rev 5) posted 08:53
09:04  Mira, walk to Gate 12. Your bus R003 ...         why: Pass 17 mail became usable (received 09:04);
                                                             the R017 rows belong to the previous trip
09:06  ... The walk takes 4 minutes; go now.            why: the leave-by time passed
09:10  Mira, we’re still checking your gate. ...        why: sheet rev 11 posted 09:10, Gate 4
```
(The output is shortened here; the command prints one cause per line.)

- **What it shows:** each minute of the window, answered as if the rider asked then. The minutes
  where the reply or the facts change are listed, each with the records that changed it. Mira's
  nine changes take 0.3 s.
- **A local page:** `python3 -m chief serve data/1000/shuttle` opens http://127.0.0.1:8765. You
  can drag the clock or press Play (it pauses at each change) and jump between changes. Each
  minute shows the reply, the evidence and what was set aside.
- **It can't disagree with the answers file:** every minute goes through the same
  `Engine.answer_as` as the real questions. A test compares all 1,113 pilot questions, and
  nothing is stored.
- **Privacy:** the view has a "now" (its last minute).
  - No minute uses later records.
  - A note forgotten by "now" is shown at no minute, not even the earlier ones.
  - No other rider's records appear.

  The page listens on 127.0.0.1 only and keeps logins out of its log.

## Privacy

- Every index key starts with the organisation, so another organisation's rows are unreachable.
- A mail belongs to a rider only if its address resolved to them at the sent time, so a ticket
  sent to an address before it changed hands never shows in the new holder's trace.
- Future records are skipped silently; they are never listed as "rejected".
- Forgotten notes leave no trace in answers, explanations, model context, replay logs or the
  cache.
- `tests/test_privacy.py` checks every printed ID for all 1,113 pilot questions.
