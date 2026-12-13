# Mira Chief — revised plan (v2)

Deadline **17:30 IST, 13 Dec 2026**. Started v2 at 12:35. This replaces the 7-hour v1 plan
(kept unchanged in `~/Downloads/PLAN.md`). Every change from v1 is listed in §2 with
**why**, **how** and **does it matter**.

---

## 1 · How we plan (the plan for the plan)

**Sources of truth, highest first.** When two disagree, the higher one wins.

1. `check.py` on the real data. It is the only grader of the JSONL.
2. `Mira/GUIDE.md`: the rules and the scoring.
3. `Mira/README.md`, the story PDF and `Mira/SUBMISSION.md`: deliverables, wording, demo.
4. Our own `PLAN.md` / `CLAUDE.md`: a means to the above, never an authority.

**Five decision passes.** Each pass reads the plan through one lens and records its
decisions in §3. A pass may overrule an earlier one.

| Pass | Lens | Question it asks |
|---|---|---|
| 1 | Spec conformance | Does every sentence in GUIDE/README/PDF/SUBMISSION map to a phase? |
| 2 | Data reality | Is every assumption true in the actual files, at both sizes? |
| 3 | Architecture | What is the simplest design that makes live changes *safe by construction*? |
| 4 | Premortem | "It's 17:30 and we lost points." What went wrong? |
| 5 | Time and value | Points per hour. What gets cut first if we're late? |

**Rule for the build:** each phase ends green (tests plus checker) and gets a local git commit
before the next one starts. A phase that runs over its timebox triggers the cut list (§5), and
the next phase is never squeezed instead.

---

## 2 · Fixes to v1: why, how, does it matter

Impact key: **H** = points or a rule at stake · **M** = robustness or proof · **L** = hygiene.

### F1 · One 10-point category was mislabelled — H
- **Why:** GUIDE.md says "10 for a clear next step and 10 for reproducing the result on new data".
  v1 says "useful answer with the right records (10)", and its next step is one bullet in Phase 8.
- **How:** SUBMISSION gets a real *Next step* section, backed by a working prototype (F20:
  a simulated 9:00 outbox).
- **Matters:** 10 points were planned for the wrong thing.

### F2 · The rider-facing trace leaked future and other-org records — H
- **Why:** GUIDE: "Never let another organisation's data, future events or withdrawn material
  enter the answer, visible trace or model input." v1's explain listed the ZZ sheet (org) and the
  09:10 sheet (future) as "rejected", and Phase 8 said "reject the ZZ sheet and say why".
- **How:** every index key starts with `org`, so no lookup for a TW question can reach a ZZ row
  (isolation by key, not by a filter someone must remember). The explanation's "not used" list
  holds only **same-org records available at t**. The decoy proofs (org, future, day, draft,
  `at == access_ends`) live in unit tests, which are developer-facing, not in the rider trace.
- **Matters:** this is the exact privacy sentence the judges check.

### F3 · A forgotten note was shown as "suppressed" — H
- **Why:** GUIDE: "Keep suppressed material out of prompts and explanations." Even the word
  "suppressed" reveals that a note existed.
- **How:** after `forgot`, the note's text and ID appear nowhere: not in the answer, context,
  explanation, logs or cache. A privacy test greps every output for both.
- **Matters:** privacy is judged directly. The demo shows the absence, not a placeholder.

### F4 · `src/` layout needed PYTHONPATH, so the judges' one command could fail — H
- **Why:** README: "Include one command that accepts a fresh folder." `python3 -m chief` with a
  `src/` layout gives ModuleNotFoundError unless PYTHONPATH is set.
- **How:** put the package `chief/` at the repo root. `python3 -m chief run <folder> > out.jsonl`
  then works from the repo with zero setup.
- **Matters:** 10 reproducibility points depend on one copy-pasted command.

### F5 · Conflicting duplicates were "keep first", which is an arrival-order rule — H
- **Why:** GUIDE: "Arrival order … alone prove nothing." Keeping the first version picks a winner
  by arrival order. When records disagree, the story's answer is "ask the transport desk".
- **How:** same ID with the same canonical content is a no-op. Same ID with different content marks
  the record **disputed**: no version is used as evidence, and once any version is available at t
  the group it feeds degrades safely (gate → null and ask the desk; note → hidden;
  identity/passage → null). Each dispute is reported for a human.
- **Matters:** 20 points for "safe handling of live changes". A rider sent to the wrong gate on
  an arrival-order guess is the exact failure in the story.
- **Data check:** neither size has a repeated ID, so disputes only come from live events.

### F6 · Incremental updates needed hand-written invalidation — H
- **Why:** v1 pre-built `tickets_by_staff` at load and then had to work out "the tickets that
  resolve through" a changed alias. Two code paths (batch and incremental) can drift apart.
- **How:** **one engine, one code path.** A batch run means ingesting every record and then
  answering every question. Indexes are append-only and keyed by raw keys (email, trip, owner).
  The sent-time recipient check runs at query time over tiny lists. After a change, only
  questions linked to the touched keys are recomputed. A test proves incremental == batch.
- **Matters:** correct live changes and less code to explain.

### F7 · `RUSAGE_CHILDREN` reports the max over *all* children so far — H
- **Why:** v1's bench runs four solvers from one process. `ru_maxrss` of RUSAGE_CHILDREN is the
  largest child seen so far, so an entry run after the baseline would report the baseline's memory.
- **How:** each measurement runs inside its own fresh wrapper (`scripts/measure.py`) that spawns
  exactly one child. macOS reports bytes and Linux KiB; the table states the unit.
- **Matters:** wrong numbers in the 20-point performance section.

### F8 · The v1 baseline could never finish at 10k — M/H
- **Why:** "scan all mail, resolving each recipient on the spot" is about 61k × 40k operations
  *per question* × 11k questions.
- **How:** the baseline uses the same rules with no indexes. Per question it does a linear scan of
  aliases, mail, dispatch and notes, and checks the sent-time owner only for tickets addressed to
  one of the asker's addresses. It must PASS the checker. It runs in the background while we
  build.
- **Matters:** a comparison needs two real numbers, not "did not finish".

### F9 · The service day was a constant — M
- **Why:** CLAUDE.md bans hardcoded rule data, but v1 kept the day in config.
- **How:** service day = the India-time calendar date of the question's own clock, which is
  2026-12-14 for every question here. `config.SERVICE_DAY` can pin it. No date literal in the code.
- **Matters:** a changed case with re-dated records still works.

### F10 · The answer must cite its sources and name a tempting mistake — H
- **Why:** GUIDE step 1: "Show the source of each important claim and explain one tempting
  mistake." The PDF says "Give the route, confirmed gate and departure time" and gives the exact
  fallback wording. The judges check explanations.
- **How:** every claim in the reply carries its record ID (route and departure → sheet; gate →
  sheet + marshal; pass → mail). Departure comes from the `departure` field (every row says
  `09:10`, so a hardcoded value would pass the checker and fail a changed case). The walk time
  (4 min) lives in config. The fallback line uses the PDF's exact words: *"We’re still checking
  your gate. Please ask the transport desk."* Tempting mistakes come from the rider's **own** mail:
  "the sheet currently lists Gate 4" in Mira's ticket, and a forwarded chat quoting
  `> Pass 14` / "I heard Gate 3".
- **Matters:** "A correct number without proof is incomplete."

### F11 · The tracker ignored staff records — M
- **Why:** an update that turns someone inactive changes their identity, and so all four groups.
- **How:** a staff record touches every login of that staff.
- **Matters:** missing it would leave a stale answer after a permission change.

### F12 · "No valid pass" must null decision and note, not just "Cancel" — M
- **Why:** GUIDE: "In either case with no trip, return null for decision and note." The rollout has
  338 cancels.
- **How:** an explicit rule in the code plus tests for the cancel case and the no-pass case.
- **Matters:** the checker catches it, but the test documents the rule for judges.

### F13 · Shared mailboxes: one address, two active people — M
- **Why:** the data has 13 pilot and 125 rollout addresses (e.g. `shift.…@works.example`) owned
  by two active staff at the same time. v1 never names this.
- **How:** "exactly one" makes identity null, and a ticket to a shared address doesn't count. There
  is a test on a real case, and the explanation says "this login belongs to more than one person".
- **Matters:** correctness, and a privacy story for the demo.

### F14 · Mutation 3 of the changed case could not be observed — M
- **Why:** if `mira.sen@` moves to someone else at 08:45, every later question from that login is
  the *new* owner's. U00803 then has no question that could show "the old pass stays with her".
- **How:** the changed-case script also adds a question from U00803's other live address
  (`mira.sen.bda0bc4@works.example`, valid since 08:30). It should still get Pass 7, and the new
  owner should get a null passage.
- **Matters:** this is the proof for the 10 reproducibility points.

### F15 · The literal-grep list included `trip`, which is a field name — L
- **How:** grep for data tokens instead: `U0\d{4}`, `trip[0-9a-f]{12}`, `x[0-9a-f]{12}`, `R0\d\d`,
  `Gate \d`, `2026-12-1\d`.

### F16 · The note's output shape is not in GUIDE.md — H
- **Why:** the example only shows `"note": null`. v1 assumes `{source, text}`.
- **How:** start with v1's shape. The checker grades the note group on its own, so a wrong shape
  shows as `note k/N`. If it fails, try the natural alternatives against the checker and record
  which shape it accepts. This is schema discovery, never reading `checks.jsonl`.
- **Matters:** note is a quarter of all groups, up to 10 points.

### F17 · Ticket regex robustness — L/M
- **How:** `[0-9]+` (ASCII digits only), `re.escape(day)`, `int()` comparison so Pass 10 beats
  Pass 9, and a fullmatch on the first line only (so a quoted `> Pass 14` never counts).

### F18 · Unseen folders: missing files, blank lines, input order — M
- **How:** a tolerant loader (a missing optional table means empty, with a warning on stderr), every
  tie broken by the record's ID and never by file order, and a test that shuffled input gives
  byte-identical output.
- **Matters:** the judges run a changed case we've never seen.

### F19 · This Mac has Python 3.13, but the target is 3.9 — L/M
- **Why:** `fromisoformat` accepts more formats from 3.11 on, so code can pass here and fail on 3.9.
- **How:** `timeutil.parse` accepts the kit's format, normalises a trailing `Z` and rejects
  timestamps without a timezone. No 3.10+ syntax (`match`, `X | Y` types).

### F20 · "Proposed actions" were missing — M
- **Why:** GUIDE: "The judges also check explanations, privacy and proposed actions." The PDF wants
  one update per employee by 09:05, app users by 09:02, and retries without double messages.
- **How:** `python3 -m chief actions <folder>` writes a **simulated** outbox. It holds one message
  per resolved person per update, each with an idempotency key `(org, staff, day, content hash)`,
  plus desk alerts for trips where the sheet has no agreeing confirmation. It never sends anything.
- **Matters:** it backs the next-step points (F1) and shows judgement.

### F21 · Process — L
- CLAUDE.md and PLAN.md moved into the repo so every session loads them. `git init`, with a local
  commit per green phase. No push.

---

## 3 · Decision log (what each pass decided)

**Pass 1 · spec conformance** → F1, F2, F3, F10, F12, F16, F20. The rider reply follows the PDF's
format: route, gate, departure, plus "walk to Gate X" or "stay at Gate X" (using the gate the rider
says they are at, read from their question text, which is a statement and not evidence). The
practice folder is **out of scope** (no points).

**Pass 2 · data reality** → F13, F14 and F9. Confirmed facts:
- No repeated IDs at either size.
- Timestamps mix `+00:00` and `+05:30`; none end in `Z`.
- 980 / 9,800 tickets carry the wrong day, and a decoy sender sends 980 / 9,800 mails.
- The question login is in capitals for 20 / 200 questions; aliases are always lowercase.
- Every person has at most one note.
- Every person asks at most once at 9:00.
- Every v1 ID (`x05a9ea6c97a7`, `xbc3fdffec541`, `xd05aec2f7ba4`) and every v1 decoy exists, and
  Mira's timeline and Robin's R070 → Gate 4 match.

**Pass 3 · architecture** →
- F5 and F6: one engine; disputes degrade to null.
- **Keep** a decision cache keyed `(org, trip, day, t)`. Why: at 09:00, 10,125 questions share
  about 200 trips, so most lookups repeat, and GUIDE names cache hits explicitly. It is invalidated
  by any dispatch record or dispute on its key. Notes are **never** cached.
- **Drop** a separate tracker module; the engine's dependency map covers it.

**Pass 4 · premortem.** Failure → guard:
- The judges can't run the command → F4, plus a fresh-folder smoke test.
- The memory numbers are wrong → F7.
- The baseline never finishes → F8.
- The changed case can't be proven → F14.
- A different order or Python version changes the output → F18, F19.
- The note format is wrong → F16, checked first.
- Out of time → §5.

**Pass 5 · time and value.** Correctness banks 40 points by 14:05, so it goes first. Live changes
and performance (40 points together) come next. The outbox is a stretch goal.

---

## 4 · Build phases (timeboxed)

| # | Until | Phase | Done when |
|---|---|---|---|
| 0 | 13:05 | Docs, workspace, git | This file, CLAUDE.md, DESIGN.md; data and check.py copied |
| 1 | 14:05 | Core solver: time, load, index, identity, passage, decision, note, `run` | Both sizes **PASS**; Mira timeline and decoy tests green |
| 2 | 14:35 | Explain and context | Rider reply plus evidence; privacy tests green (F2, F3, F10) |
| 3 | 15:20 | Ingest, duplicates, disputes, cache, `replay` | 4 fixtures; incremental == batch test; shuffle test |
| 4 | 15:55 | Baseline and bench | Baseline PASSes; `bench/results.md` from real runs |
| 5 | 16:30 | Changed case | 5 mutations (+F14 question) asserted; literal grep clean |
| 6 | 17:00 | Outbox (stretch), SUBMISSION, demo script | SUBMISSION filled from real IDs and numbers |
| 7 | 17:30 | Buffer | Fresh clone → one command → PASS ×2 |

## 5 · Cut list (in this order, only if a phase overruns)
1. Outbox becomes a written next step only.
2. Replay fixtures go from 4 to 2 (exact duplicate and conflict).
3. The decision cache is dropped; the direct computation is already fast.

Never cut: checker PASS ×2, privacy tests, the baseline comparison, the changed-case proof.

---

## 6 · Progress log (actual vs timebox)

| Phase | Timebox | Actual | Notes |
|---|---|---|---|
| 0 docs + workspace | 13:05 | 12:42 | |
| 1 core solver | 14:05 | 12:47 | PASS ×2 on the first run, also byte-identical on Python 3.9. The note shape `{source, text}` was confirmed by the checker (F16) |
| 2 explain + context | 14:35 | 12:50 | A privacy test caught a replay log printing a forgotten note's ID; fixed. A design fix: a forget is a one-way update, not a conflict |
| 3 live changes | 15:20 | 12:52 | Incremental == batch for 4 fixtures + 40 random events (218 answers changed) |
| 4 baseline + bench | 15:55 | 13:26 | The baseline PASSes the checker too. Final bench: entry ~15× faster at 1k, ~175× at 10k, 3.5 ms vs 517 s after one update. Measured under other-app load, which is stated next to the table. Fixed a machine label (macOS version printed as "Darwin") |
| 5 changed case | 16:30 | 12:58 | 5 mutations, asserted in `tests/test_changed_cases.py` |
| 6 outbox + submission | 17:00 | 13:30 | `chief actions`, SUBMISSION.md (performance table filled), `scripts/demo.sh` |
| extra: walkthrough | — | 13:30 | WALKTHROUGH.md for explaining the build: every module, real traces, all tables explained. 62 tests pass on 3.13 and 3.9 |
| extra: random datasets | — | 14:01 | `scripts/fuzz.py`: 80 random changed datasets, 89,040 questions, entry == baseline. It found one real difference first ("Approved" counted as approved); `kind`/`status` now match exactly. 66 tests pass on 3.13 and 3.9 |
| extra: gate phrasing | — | 14:18 | The reply now reads where the rider stands in any capitals, words ("gate four") and short forms ("G4"); no guess when unclear. All 12,238 real replies unchanged; 74 tests pass on 3.13 and 3.9 |
| extra: language layer | — | 14:28 | `chief/language.py` behind `--llm`: Gemini reads non-English questions and translates masked reply templates; facts stay local. 0 calls on the kit, 4 for an all-Hindi outbox at either size. 90 tests pass on 3.13 and 3.9; all real replies and outputs unchanged. Live check: Hindi and romanised Hindi answered correctly in 2 calls each (about 190 tokens in, 60 out); 0 on rerun and 0 for the kit outbox |
| extra: time machine | — | 15:20 | `chief timeline` + `chief serve`: every minute answered through `Engine.answer_as`, change points with causes; Mira's morning shows 9 changes in 0.3 s. Forgotten-by-now notes hidden at every minute. 106 tests pass |

Nothing from the cut list was needed.
