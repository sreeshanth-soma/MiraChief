#!/bin/sh
# Three-minute demo, in the order from PLAN.md. Run from the repo root: sh scripts/demo.sh
# Every step is read-only or writes under out/ and a temporary folder. Nothing is ever sent.
set -e
cd "$(dirname "$0")/.."
step() { printf '\n\033[1m== %s\033[0m\n' "$1"; }
pause() { [ -n "$NOPAUSE" ] || { printf '   (enter)'; read -r _; }; }

step "1. Checker PASS at both sizes"
python3 -m chief run data/1000/shuttle --out out/pilot.jsonl
python3 check.py shuttle 1000 out/pilot.jsonl
python3 -m chief run data/10000/shuttle --out out/rollout.jsonl
python3 check.py shuttle 10000 out/rollout.jsonl
pause

step "2. Mira at 08:52 (ask the desk) and 08:53 (walk to Gate 7)"
python3 -m chief explain data/1000/shuttle --login mira.sen@tamarind.example --at 08:52
python3 -m chief explain data/1000/shuttle --login mira.sen@tamarind.example --at 08:53 | sed -n 3p
pause

step "3. Every decoy rejected for its own reason"
python3 -m unittest tests.test_mira_timeline -v 2>&1 | grep -E "Decoys|ok$" | sed 's/ (tests.test_mira_timeline.[A-Za-z]*)//'
pause

step "4. 08:54: the forgotten note is gone, even from the model context"
python3 -m chief explain data/1000/shuttle --login mira.sen@tamarind.example --at 08:54 --show-context | sed -n '/Model context/,$p'
pause

step "5. Mira vs Robin at 09:00 in the 10,000-person company"
python3 -m chief explain data/10000/shuttle --login mira.sen@tamarind.example --at 09:00 | sed -n 3p
ROBIN=$(python3 -c "
from chief.engine import Engine
e = Engine.from_folder('data/10000/shuttle')
for q in e.ix.questions.values():
    d = e.answer(q.id).groups['decision']
    if q.login.lower().startswith('robin.kaur.') and d and d['route'] == 'R070':
        print(q.id)")
python3 -m chief explain data/10000/shuttle "$ROBIN" | sed -n '1,3p'
pause

step "6. Live changes: exact duplicate, then a conflicting duplicate"
python3 -m chief replay data/1000/shuttle --events fixtures/1000/dup_exact.jsonl
python3 -m chief replay data/1000/shuttle --events fixtures/1000/dup_conflict.jsonl --show 1
pause

step "7. Benchmark (from bench/results.md; rerun with: python3 scripts/bench.py)"
sed -n '/^| People/,/^$/p' bench/results.md
pause

step "8. Changed case: five mutations, each asserted"
TMP=$(mktemp -d)
python3 scripts/make_changed_case.py data/1000/shuttle "$TMP"
python3 -m chief explain "$TMP/m2_other_gate" --login mira.sen@tamarind.example --at 09:00 | sed -n 3p
python3 -m unittest tests.test_changed_cases -v 2>&1 | grep -E "ok$|FAIL" | sed 's/ (tests.test_changed_cases.ChangedCases)//'
rm -rf "$TMP"

step "Bonus: the simulated 09:00 outbox (nothing is sent)"
python3 -m chief actions data/1000/shuttle --out out/outbox.jsonl
