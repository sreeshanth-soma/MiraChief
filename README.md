# Mira Chief

Offline answers for WorkElate's *"Will Mira catch her bus?"*. It uses Python 3.9+ and the
standard library only, with no setup. The answers use no model and no network. An optional
`--llm` flag answers non-English questions in the rider's language through Gemini; it never
decides a fact.

```sh
python3 -m chief run data/1000/shuttle > pilot.jsonl          # any folder with questions.jsonl
python3 check.py shuttle 1000 pilot.jsonl                     # PASS
python3 -m chief explain data/1000/shuttle --login mira.sen@tamarind.example --at 08:52
python3 -m chief replay data/1000/shuttle --events fixtures/1000/dup_conflict.jsonl
python3 -m chief actions data/1000/shuttle                    # simulated 09:00 outbox, sends nothing
python3 -m unittest discover -s tests -t .
sh scripts/demo.sh                                            # the 3-minute demo
python3 -m chief timeline data/1000/shuttle --login mira.sen@tamarind.example   # time machine: how her answer changes, and why
python3 -m chief serve data/1000/shuttle                      # http://127.0.0.1:8765: Ask Chief (chat) and /timeline
python3 scripts/fuzz.py --rounds 10                           # random changed datasets: entry vs baseline
GEMINI_API_KEY=... python3 -m chief explain data/1000/shuttle --login mira.sen@tamarind.example --at 08:53 \
    --llm --ask "मैं गेट 4 पर हूँ, कहाँ जाऊँ?"                     # optional: a Hindi question, answered in Hindi
```

`data/` is the participant kit's `Mira/data`; copy it in, since it isn't tracked in git.

| file | what it is |
|---|---|
| `SUBMISSION.md` | the submission note: reproduction, one decision, performance, next step |
| `DESIGN.md` | how every module works and why |
| `PLAN.md` | the plan: the planning method, the fixes F1–F21, the decision log, timeboxes |
| `chief/` | the solver (`resolve.py` holds the four rules) |
| `baseline.py` | the naive full-scan solver used for the comparison |
| `scripts/` | `bench.py`, `measure.py`, `make_fixtures.py`, `make_changed_case.py`, `fuzz.py`, `demo.sh` |
| `bench/results.md` | measured numbers |
| `out/` | `pilot.jsonl`, `rollout.jsonl` |
