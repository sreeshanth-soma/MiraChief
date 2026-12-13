"""Benchmark baseline vs entry at both sizes and write bench/results.md (PLAN Phase 4).

For each (size, solver):
  total seconds and peak MiB: the full run (load + answer + write), measured by scripts/measure.py
                              in its own process (see F7)
  checker points:             check.py on that run's output
  time after one update:      entry = `chief replay` with the new_marshal fixture (re-answers
                              only the affected questions, in-process)
                              baseline = a full rerun on the folder with that record appended
                              (it has no incremental path)

usage: python3 scripts/bench.py [--sizes 1000 10000] [--timeout 1800]
"""
import argparse
import json
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable


def sh(args, timeout=None):
    return subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=timeout)


def measure(cmd, timeout):
    try:
        done = sh([PY, "scripts/measure.py", "--"] + cmd, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"seconds": None, "peak_mib": None, "exit": "timeout"}
    return json.loads(done.stdout.strip().splitlines()[-1])


def points(size, path):
    out = sh([PY, "check.py", "shuttle", size, str(path)]).stdout
    m = re.search(r"\| ([0-9.]+)/20", out)
    return (float(m.group(1)) if m else None), ("PASS" in out)


def fixture_for(size):
    target = ROOT / "fixtures" / size
    if not (target / "new_marshal.jsonl").exists():
        sh([PY, "scripts/make_fixtures.py", "data/%s/shuttle" % size, "--out", str(target)])
    return target / "new_marshal.jsonl"


def merged_folder(size, events):
    tmp = Path(tempfile.mkdtemp(prefix="chief-bench-"))
    src = ROOT / "data" / size / "shuttle"
    for f in src.glob("*.jsonl"):
        if f.name != "checks.jsonl":
            shutil.copy(f, tmp / f.name)
    for line in events.read_text(encoding="utf-8").splitlines():
        ev = json.loads(line)
        with (tmp / (ev["table"] + ".jsonl")).open("a", encoding="utf-8") as f:
            f.write(json.dumps(ev["record"]) + "\n")
    return tmp


def machine():
    def sysctl(key):
        try:
            return subprocess.run(["sysctl", "-n", key], capture_output=True, text=True).stdout.strip()
        except OSError:
            return ""
    cpu = sysctl("machdep.cpu.brand_string") or platform.processor()
    mem = sysctl("hw.memsize")
    mem = "%d GiB RAM" % (int(mem) // 2 ** 30) if mem.isdigit() else ""
    mac = platform.mac_ver()[0]
    system = ("macOS " + mac) if mac else ("%s %s" % (platform.system(), platform.release()))
    return "%s, %s, %s, Python %s" % (cpu, mem, system, platform.python_version())


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--sizes", nargs="+", default=["1000", "10000"])
    cli.add_argument("--timeout", type=int, default=1800)
    args = cli.parse_args()
    outdir = ROOT / "bench" / "out"
    outdir.mkdir(parents=True, exist_ok=True)
    rows = []
    for size in args.sizes:
        folder = "data/%s/shuttle" % size
        events = fixture_for(size)
        for solver, cmd in (("Baseline", [PY, "baseline.py", folder]), ("Entry", [PY, "-m", "chief", "run", folder])):
            out = outdir / ("%s-%s.jsonl" % (solver.lower(), size))
            run = measure(cmd + ["--out", str(out)], args.timeout)
            pts, passed = points(size, out) if run["exit"] == 0 else (None, False)
            if solver == "Entry":
                rep = sh([PY, "-m", "chief", "replay", folder, "--events", str(events), "--json", "--show", "0"])
                summary = json.loads(rep.stdout.strip().splitlines()[-1])
                update = "%.1f ms (re-answered %d of %s)" % (summary["update_ms"], summary["recomputed"],
                                                             "{:,}".format(sum(1 for _ in open(ROOT / folder / "questions.jsonl"))))
            else:
                tmp = merged_folder(size, events)
                try:
                    again = measure([PY, "baseline.py", str(tmp), "--out", str(tmp / "out.jsonl")], args.timeout)
                finally:
                    shutil.rmtree(tmp, ignore_errors=True)
                update = ("%.2f s (full rerun)" % again["seconds"]) if again["seconds"] is not None else \
                    "> %d s (did not finish)" % args.timeout
            rows.append({"size": size, "solver": solver, "run": run, "points": pts, "pass": passed, "update": update})
            print(json.dumps(rows[-1]), flush=True)
    (ROOT / "bench" / "results.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    lines = ["# Benchmark results", "",
             "Measured %s on %s." % (datetime.now().strftime("%Y-%m-%d %H:%M"), machine()), "",
             "Each run is a fresh process measured by `scripts/measure.py` (wall clock with "
             "`time.perf_counter`; peak memory from `getrusage(RUSAGE_CHILDREN).ru_maxrss` of that single "
             "child, reported in bytes on macOS and converted to MiB). Total = load + answer + write.", "",
             "| People | Approach | Total seconds | Peak memory in MiB | Time after one update | Checker points |",
             "| ---: | --- | ---: | ---: | ---: | ---: |"]
    for r in rows:
        secs = "%.2f" % r["run"]["seconds"] if r["run"]["seconds"] is not None else "> %d (did not finish)" % args.timeout
        mib = "%.1f" % r["run"]["peak_mib"] if r["run"]["peak_mib"] is not None else "not measured"
        pts = "%.2f/20" % r["points"] if r["points"] is not None else "-"
        lines.append("| %s | %s | %s | %s | %s | %s |" % ("{:,}".format(int(r["size"])), r["solver"], secs, mib,
                                                          r["update"], pts))
    lines += ["", "Update = one new boarding-staff confirmation for Mira's trip (`fixtures/<size>/new_marshal.jsonl`)."]
    (ROOT / "bench" / "results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
