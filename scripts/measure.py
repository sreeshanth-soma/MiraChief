"""Measure one command: wall time and peak memory of exactly one child process (PLAN F7).

Why a wrapper: RUSAGE_CHILDREN reports the largest child the *calling* process has ever waited
for. If one bench process ran four solvers, the fourth reading would really be the max of all
four. Here every measurement is a fresh process with a single child, so the reading is that
child's own peak.

Units: ru_maxrss is bytes on macOS and KiB on Linux. It's converted to MiB here.

usage: python3 scripts/measure.py -- <command ...>      prints one JSON line
"""
import json
import resource
import subprocess
import sys
import time


def main():
    argv = sys.argv[1:]
    if argv[:1] == ["--"]:
        argv = argv[1:]
    started = time.perf_counter()
    done = subprocess.run(argv, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    seconds = time.perf_counter() - started
    peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    mib = peak / (1024 * 1024) if sys.platform == "darwin" else peak / 1024
    print(json.dumps({"command": argv, "exit": done.returncode, "seconds": round(seconds, 3),
                      "peak_mib": round(mib, 1), "ru_maxrss_unit": "bytes" if sys.platform == "darwin" else "KiB",
                      "stderr": done.stderr.decode("utf-8", "replace")[-400:]}))
    return done.returncode


if __name__ == "__main__":
    sys.exit(main())
