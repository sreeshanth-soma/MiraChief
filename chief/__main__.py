"""Mira Chief command line.

  python3 -m chief run <folder> [--out FILE]                write the JSONL answers
  python3 -m chief explain <folder> <qid> [--show-context]  rider reply + evidence for one question
  python3 -m chief replay <folder> --events FILE            apply live events, show what changed
  python3 -m chief actions <folder> [--out FILE]            simulated outbox (never sends anything)
  python3 -m chief timeline <folder> --login L [--json]     how one rider's answer changes, and why
  python3 -m chief serve <folder> [--port N]                the time machine in a local web page

  explain and actions take --llm: a question that isn't plain English is answered in its own
  language through Gemini (chief/language.py). Facts never come from the model, and run and replay
  never use it.
"""
import argparse
import json
import sys
import time
from pathlib import Path

from .engine import Engine


def _write_rows(rows, out):
    for row in rows:
        out.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")


def cmd_run(args):
    engine = Engine.from_folder(args.folder)
    rows = engine.run()
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as out:
            _write_rows(rows, out)
    else:
        _write_rows(rows, sys.stdout)
    _report(engine)
    return 0


def _report(engine):
    if engine.store.conflicts:
        print("needs a human: %d conflicting duplicate record(s): %s" % (
            len(engine.store.conflicts),
            ", ".join("a note" if c["table"] == "notes" else "%s %s" % (c["table"], c["id"])
                      for c in engine.store.conflicts)), file=sys.stderr)
    if engine.malformed:
        print("skipped %d malformed record(s)" % len(engine.malformed), file=sys.stderr)


def cmd_explain(args):
    from . import explain
    from .language import from_args as llm_from
    from .timeutil import clock
    engine = Engine.from_folder(args.folder)
    qids = [args.qid] if args.qid else [
        q.id for q in sorted(engine.ix.questions.values(), key=lambda q: q.at)
        if args.login and q.login.strip().lower() == args.login.strip().lower()
        and (args.at is None or clock(q.at) == args.at)]
    if not qids or any(qid not in engine.ix.questions for qid in qids):
        print("no matching question (give a question id, or --login and optionally --at HH:MM)", file=sys.stderr)
        return 2
    if args.ask is not None:
        for qid in qids:
            engine.ix.questions[qid] = engine.ix.questions[qid]._replace(text=args.ask)
    llm = llm_from(args)
    print(("\n\n" + "-" * 72 + "\n\n").join(
        explain.render(engine, qid, show_context=args.show_context, llm=llm) for qid in qids))
    if llm:
        print(llm.summary(), file=sys.stderr)
    return 0


def cmd_replay(args):
    started = time.perf_counter()
    engine = Engine.from_folder(args.folder)
    list(engine.run())
    base_seconds = time.perf_counter() - started
    from .load import read_events
    events = list(read_events(args.events))
    t0 = time.perf_counter()
    statuses, recomputed, changed = engine.apply(events)
    update_ms = (time.perf_counter() - t0) * 1000
    for table, rid, status in statuses:
        shown = "(note id hidden)" if table == "notes" else rid   # notes may be withdrawn material
        print("event %-9s %-16s %s" % (table, shown, status))
    for c in engine.store.conflicts:
        shown = "a note" if c["table"] == "notes" else "%s %s" % (c["table"], c["id"])
        print("needs a human: conflicting copies of %s (%d versions)" % (shown, c["versions"]))
    print("recomputed %d of %d questions in %.2f ms (full run: %.2f s)" % (
        len(recomputed), len(engine.ix.questions), update_ms, base_seconds))
    for f in engine.store.forgets:
        print("forget applied to a note (content never logged)")
    groups_changed = {}
    for qid, old, new in changed:
        for group in ("identity", "passage", "decision", "note"):
            if (None if old is None else old.get(group)) != new.get(group):
                groups_changed[group] = groups_changed.get(group, 0) + 1
    if changed:
        print("%d answer(s) changed: %s" % (len(changed), ", ".join(
            "%s %d" % (g, n) for g, n in sorted(groups_changed.items()))))
    for qid, old, new in changed[:args.show]:
        for group in ("identity", "passage", "decision", "note"):
            before = None if old is None else old.get(group)
            if before != new.get(group):
                print("changed %s %s: %s" % (qid, group, _describe_change(group, before, new.get(group))))
    if len(changed) > args.show:
        print("... %d more (use --show N)" % (len(changed) - args.show))
    if not changed:
        print("no answer changed")
    if args.json:
        print(json.dumps({"recomputed": len(recomputed), "changed": len(changed),
                          "update_ms": update_ms, "base_seconds": base_seconds}))
    return 0


def _describe_change(group, before, after):
    """Logs never carry note content: a forgotten note must not survive in a log (PLAN F3)."""
    if group == "note":
        if before is None:
            return "note added"
        if after is None:
            return "note removed"
        return "note replaced"
    return "%s -> %s" % (json.dumps(before, ensure_ascii=False), json.dumps(after, ensure_ascii=False))


def cmd_timeline(args):
    import json as _json
    from . import timeline
    from .language import from_args as llm_from
    engine = Engine.from_folder(args.folder)
    first, last = timeline.default_window(engine) if engine.ix.questions else (None, None)
    ref = first or last
    try:
        start = timeline.at_minute(args.start, ref) if args.start else first
        end = timeline.at_minute(args.end, ref) if args.end else last
        llm = llm_from(args)
        tl = timeline.build(engine, args.login, org=args.org, start=start, end=end, text=args.ask, llm=llm)
    except (LookupError, ValueError, TypeError) as exc:
        print(exc, file=sys.stderr)
        return 2
    print(_json.dumps(tl, ensure_ascii=False, indent=1) if args.json else timeline.render(tl))
    if llm:
        print(llm.summary(), file=sys.stderr)
    return 0


def cmd_serve(args):
    from . import serve
    return serve.main(args)


def cmd_actions(args):
    from . import actions
    engine = Engine.from_folder(args.folder)
    list(engine.run())
    return actions.main(engine, args)


def main(argv=None):
    cli = argparse.ArgumentParser(prog="python3 -m chief", description=__doc__,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = cli.add_subparsers(dest="command")
    run = sub.add_parser("run", help="write the JSONL answers")
    run.add_argument("folder", type=Path)
    run.add_argument("--out", type=Path)
    run.set_defaults(func=cmd_run)
    exp = sub.add_parser("explain", help="explain one answer")
    exp.add_argument("folder", type=Path)
    exp.add_argument("qid", nargs="?")
    exp.add_argument("--login", help="explain this login's questions instead of one id")
    exp.add_argument("--at", help="with --login: only the question asked at HH:MM (India time)")
    exp.add_argument("--show-context", action="store_true")
    exp.add_argument("--ask", metavar="TEXT", help="ask in these words instead (only the reply's wording can change)")
    exp.add_argument("--llm", action="store_true", help="answer non-English questions in their language (Gemini)")
    exp.set_defaults(func=cmd_explain)
    rep = sub.add_parser("replay", help="apply live events and show what changed")
    rep.add_argument("folder", type=Path)
    rep.add_argument("--events", type=Path, required=True)
    rep.add_argument("--json", action="store_true", help="also print a timing summary as JSON")
    rep.add_argument("--show", type=int, default=3, help="how many changed answers to print (default 3)")
    rep.set_defaults(func=cmd_replay)
    act = sub.add_parser("actions", help="simulated outbox for the 9:00 update (sends nothing)")
    act.add_argument("folder", type=Path)
    act.add_argument("--out", type=Path)
    act.add_argument("--llm", action="store_true", help="answer non-English questions in their language (Gemini)")
    act.set_defaults(func=cmd_actions)
    tim = sub.add_parser("timeline", help="how one rider's answer changes through the morning, and why")
    tim.add_argument("folder", type=Path)
    tim.add_argument("--login", required=True)
    tim.add_argument("--org", help="needed only if the login is in several organisations")
    tim.add_argument("--from", dest="start", metavar="HH:MM")
    tim.add_argument("--to", dest="end", metavar="HH:MM", help="also the view's 'now' (default: after the last question)")
    tim.add_argument("--ask", metavar="TEXT", help="the question asked at every minute (default: the rider's own)")
    tim.add_argument("--llm", action="store_true", help="answer non-English questions in their language (Gemini)")
    tim.add_argument("--json", action="store_true", help="every minute as JSON, not just the changes")
    tim.set_defaults(func=cmd_timeline)
    srv = sub.add_parser("serve", help="the time machine as a local web page (127.0.0.1 only)")
    srv.add_argument("folder", type=Path)
    srv.add_argument("--port", type=int, default=8765)
    srv.add_argument("--llm", action="store_true", help="answer non-English questions in their language (Gemini)")
    srv.set_defaults(func=cmd_serve)
    args = cli.parse_args(argv)
    if not getattr(args, "func", None):
        cli.print_help()
        return 2
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
