# Mira Chief — project rules

Offline solver for the WorkElate "Will Mira catch her bus?" challenge. PLAN.md is the phased
build (v2, with the reasoning for every fix). DESIGN.md explains every module.
Spec: `~/Downloads/WorkElate-Both-Participants/Mira/` (GUIDE.md wins over this file).

## Hard rules
- Python 3.9+, standard library only. No pip installs, no network, no LLM calls in the answer path.
  No 3.10+ syntax. The one exception is the opt-in `--llm` language layer (`chief/language.py`,
  explain and actions only): it may translate wording, never decide a fact, and `run` never loads it.
- The package `chief/` sits at the repo root: `python3 -m chief run <folder>` must work with no setup.
- Inputs come only from the folder passed on the command line. Never read `checks.jsonl`. The
  checker is the only judge.
- Never open, read or use anything from `~/Desktop/sjhdf/WorkElate-Both-Organisers` (or any
  organisers kit). Only the participant kit is allowed.
- No hardcoded people, IDs, routes, gates, trips or dates. Rule constants live in `chief/config.py`.
- Output JSONL: exactly `q`, `identity`, `passage`, `decision`, `note`. JSON null for absent.
  No prose in the JSONL.

## Time rules
- Parse every timestamp with `timeutil.parse` (aware datetime). Never compare timestamp strings.
- Windows are half-open: `start <= t < end`; a `None` end is open. One helper: `timeutil.visible`.
- A record is usable only if its time is `<= question time`.
- The service day is the India-time date of the question's clock unless `config.SERVICE_DAY` pins it.
- Human-facing times are in India time to the minute.

## Answer rules (from GUIDE.md)
1. **identity:** same org, case-insensitive login, alias window at t, staff active. Exactly one
   row, or all four groups are null.
2. **passage:** sender `tickets@tamarind.example`, same org, sent <= t and received <= t, first-line
   fullmatch `Pass N | Board TRIP | DAY` or `Pass N | Cancel | DAY`, and the recipient resolved at
   the SENT time to exactly one alias of the same staff. The highest int N wins, then the latest
   sent. No pass or a cancel → decision null, note null.
3. **decision:** same org, trip and day. A row is visible when `at <= t < access_ends`. Rank the
   approved sheet and the confirmed marshal independently by (revision, at). The gate counts only if
   both exist and agree. An email's gate is never evidence.
4. **note:** owner = staff, `start <= t < forgot`, latest start wins. Never cached.
- Ties that remain are broken by record ID, never by file order.

## Live changes
- Same ID with the same content is a no-op. Same ID with different content marks the record
  **disputed**: it is never used as evidence, and the group it feeds degrades to null once any
  version is available at t. Each dispute is reported for a human.
- Batch and incremental share one code path (`Engine.ingest` then `answer`). The incremental
  result must equal the batch result.

## Privacy rules
- A forgotten note's text and ID never appear anywhere after `forgot`, not even as "suppressed".
- One rider's records never appear in another rider's answer, explanation or context. A mail
  belongs to a rider only if its address resolved to them at the sent time.
- Every index key starts with org: other-org rows are unreachable. Future records (time > t) never enter a trace.

## Commands
- `python3 -m chief run <folder> > out.jsonl`
- `python3 -m chief explain <folder> <qid> [--show-context]`
- `python3 -m chief replay <folder> --events extra.jsonl`
- `python3 check.py shuttle 1000 out/pilot.jsonl`
- `python3 -m unittest discover -s tests -t .`
