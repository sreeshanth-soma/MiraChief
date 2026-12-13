"""Proposed actions: a SIMULATED outbox for the 9:00 update (PLAN F20). Nothing is ever sent.

Story PDF p.2: "Help Chief send each employee one update for their own bus by 9:05 am ... If a
request fails, try again without sending the same person two messages."

  rider_update  one per person per distinct reply. The idempotency key is
                sha256(org | staff | day | reply), so a second question from the same person with
                the same answer gives the same key and is never sent twice. A changed answer gets a
                new key (a correction).
  desk_alert    one per trip where a sheet exists but no agreeing confirmation does, so a person
                at the transport desk can resolve it before 09:05.

`deliver` simulates a flaky channel with retries and proves every key lands exactly once.
"""
import hashlib
import json
import random
import sys
from collections import OrderedDict

from . import explain
from .language import from_args as llm_from
from .timeutil import clock, ist_minute, service_day


def key_for(org, staff, day, text):
    return hashlib.sha256("|".join((org, staff, day, text)).encode("utf-8")).hexdigest()[:16]


def plan(engine, at=None, llm=None):
    """Outbox entries for questions asked at `at` (default: the busiest minute, i.e. the 9:00 batch)."""
    questions = [engine.ix.questions[qid] for qid in engine.ix.question_order]
    if at is None:
        counts = {}
        for q in questions:
            counts[q.at] = counts.get(q.at, 0) + 1
        at = max(counts, key=lambda t: (counts[t], t))
    outbox, alerts = OrderedDict(), OrderedDict()
    for q in questions:
        if q.at != at:
            continue
        ans = engine.answer(q.id)
        if ans.identity is None or ans.identity.alias is None:
            continue                               # nobody to address: the desk handles unknown logins
        staff, day = ans.identity.alias.staff, service_day(q.at)
        text = explain.reply(engine, ans, llm)
        key = key_for(q.org, staff, day, text)
        if key not in outbox:
            outbox[key] = {"type": "rider_update", "key": key, "org": q.org, "staff": staff,
                           "deadline": "%s (+5 min)" % ist_minute(q.at), "text": text,
                           "evidence": [x for x in (ans.passage.mail.id if ans.passage and ans.passage.mail else None,
                                                    ans.decision.sheet.id if ans.decision and ans.decision.sheet else None,
                                                    ans.decision.marshal.id if ans.decision and ans.decision.marshal else None)
                                        if x]}
        d = ans.decision
        if d is not None and d.sheet is not None and d.gate is None:
            alert_key = (q.org, d.sheet.trip, d.sheet.day)
            if alert_key not in alerts:
                reason = ("conflicting copies of a transport record" if d.disputed else
                          "no boarding-staff confirmation" if d.marshal is None else
                          "sheet says Gate %s, confirmation says Gate %s" % (d.sheet.gate, d.marshal.gate))
                alerts[alert_key] = {"type": "desk_alert", "org": q.org, "route": d.sheet.route,
                                     "trip": d.sheet.trip, "at": clock(q.at), "reason": reason,
                                     "sheet": d.sheet.id, "marshal": d.marshal.id if d.marshal else None}
    return list(outbox.values()), list(alerts.values()), at


def deliver(outbox, failure_rate=0.1, seed=905, max_attempts=5):
    """Simulated channel: each attempt fails with `failure_rate`. Retries reuse the idempotency key,
    and a key already delivered is skipped, so nobody gets two messages."""
    rng = random.Random(seed)
    delivered, attempts, pending = {}, 0, list(outbox)
    for _ in range(max_attempts):
        retry = []
        for msg in pending:
            if msg["key"] in delivered:
                continue
            attempts += 1
            if rng.random() < failure_rate:
                retry.append(msg)
            else:
                delivered[msg["key"]] = msg
        pending = retry
        if not pending:
            break
    return delivered, attempts, pending


def main(engine, args):
    llm = llm_from(args)
    outbox, alerts, at = plan(engine, llm=llm)
    delivered, attempts, undelivered = deliver(outbox)
    rows = alerts + outbox
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("SIMULATION ONLY: nothing was sent.", file=sys.stderr)
    if llm:
        print(llm.summary(), file=sys.stderr)
    print("batch at %s: %d rider updates, %d desk alerts" % (clock(at), len(outbox), len(alerts)))
    print("simulated delivery: %d attempts, %d delivered once each, %d left for the desk after retries"
          % (attempts, len(delivered), len(undelivered)))
    for a in alerts[:5]:
        print("desk alert: %s %s · %s" % (a["route"], a["trip"], a["reason"]))
    if not args.out:
        for r in outbox[:3]:
            print(json.dumps(r, ensure_ascii=False))
    return 0
