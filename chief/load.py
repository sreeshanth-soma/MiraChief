"""Read one data folder. Never opens checks.jsonl."""
import json
import sys
from pathlib import Path

# Order matters only for readability; answers are computed after everything is ingested.
TABLES = ("staff", "aliases", "mail", "dispatch", "notes", "questions")


def read_table(folder, name, warn=True):
    """Yield one dict per non-blank line. A missing table is treated as empty (F18)."""
    path = Path(folder) / (name + ".jsonl")
    if not path.exists():
        if warn:
            print("warning: %s not found; treating %s as empty" % (path, name), file=sys.stderr)
        return
    with path.open(encoding="utf-8-sig") as lines:
        for number, line in enumerate(lines, 1):
            line = line.strip()
            if not line:
                continue
            record = json.loads(line)
            if not isinstance(record, dict):
                raise ValueError("%s:%d: expected a JSON object" % (path, number))
            yield record


def read_events(path):
    """Replay events: one {"table": ..., "record": {...}} per line."""
    with Path(path).open(encoding="utf-8-sig") as lines:
        for number, line in enumerate(lines, 1):
            line = line.strip()
            if not line:
                continue
            event = json.loads(line)
            if not isinstance(event, dict) or event.get("table") not in TABLES \
                    or not isinstance(event.get("record"), dict):
                raise ValueError("%s:%d: expected {\"table\": <name>, \"record\": {...}}" % (path, number))
            yield event["table"], event["record"]
