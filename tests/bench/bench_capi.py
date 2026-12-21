#!/usr/bin/env python3
"""C ABI microbenchmark driver: anhttp1 C ABI vs llhttp 9.5.0 strict mode.

Measures the same tests/bench/messages.bin request/response head messages as
the five-column benchmark:
  anhttp1      anhttp1_parse_request/response + scalar accessors + free
               (input is copied internally; header table and result carrier
               are allocated and released on every iteration)
  llhttp       llhttp_init + llhttp_execute stopped at headers complete
  llhttp_copy  memcpy into a work buffer + the same llhttp parse

Also records Callgrind Ir per operation when valgrind/callgrind is available.
This is a C ABI microbenchmark, not an HttpArena end-to-end result.
"""
import os
import shutil
import statistics
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import messages  # noqa: E402

BENCH = os.environ.get("BENCH_CAPI", os.path.join(ROOT, "build", "bench_capi"))
BUNDLE = os.environ.get("BUNDLE", os.path.join(ROOT, "tests", "bench", "messages.bin"))
TOOLS = ("anhttp1", "llhttp", "llhttp_copy")
TOGGLE = {
    "anhttp1": "run_anhttp1_once",
    "llhttp": "run_llhttp_once",
    "llhttp_copy": "run_llhttp_once",
}


def run_ns(idx, tool, pin):
    cmd = [BENCH, BUNDLE, "--only", str(idx), "--mode", tool]
    if pin:
        cmd = ["taskset", "-c", "0"] + cmd
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit("bench_capi failed: %s" % p.stderr[:400])
    for line in p.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 12 and parts[0] == "entry" and parts[2] == "tool" and parts[3] == tool:
            iters = int(parts[5])
            ns = int(parts[7])
            return ns / iters
    raise SystemExit("missing output for idx=%d tool=%s: %r" % (idx, tool, p.stdout))


def run_ir(idx, tool):
    valgrind = shutil.which("valgrind")
    if not valgrind:
        return None
    with tempfile.TemporaryDirectory(prefix="anhttp1-capi-cg-") as td:
        out = os.path.join(td, "callgrind.out")
        cmd = [
            valgrind, "--tool=callgrind", "--collect-atstart=no",
            "--toggle-collect=" + TOGGLE[tool],
            "--callgrind-out-file=" + out,
            BENCH, BUNDLE, "--only", str(idx), "--mode", tool,
            "--iters", "1", "--warmup", "0",
        ]
        p = subprocess.run(cmd, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
        if p.returncode != 0 or not os.path.exists(out):
            return None
        with open(out, "r", encoding="latin1") as f:
            for line in f:
                if line.startswith("summary:"):
                    return int(line.split()[1])
    return None


def main():
    rounds = int(os.environ.get("ROUNDS", "9"))
    pin = os.environ.get("NO_TASKSET", "") == "" and shutil.which("taskset")
    if not os.path.exists(BENCH):
        raise SystemExit("bench_capi binary missing; run make bench-capi")
    if not os.path.exists(BUNDLE):
        messages.write_bundle(BUNDLE)
    rows = [(i, name, kind, payload)
            for i, (name, kind, payload) in enumerate(messages.MESSAGES)
            if kind in (0, 1)]
    samples = {(i, t): [] for i, _, _, _ in rows for t in TOOLS}
    for r in range(rounds):
        for idx, name, kind, payload in rows:
            order = TOOLS if (r % 2 == 0) else tuple(reversed(TOOLS))
            for tool in order:
                samples[(idx, tool)].append(run_ns(idx, tool, bool(pin)))
    irs = {}
    ir_skipped = False
    for idx, name, kind, payload in rows:
        for tool in TOOLS:
            v = run_ir(idx, tool)
            if v is None:
                ir_skipped = True
            irs[(idx, tool)] = v
    print("C ABI microbenchmark: %d rounds, iterations inside harness, "
          "pinned_core=%s" % (rounds, 0 if pin else None))
    print("anhttp1 C ABI includes internal input copy + result/header-table "
          "allocation/free; llhttp_copy adds memcpy on the llhttp side.")
    print()
    print("| message | bytes | anhttp1 ns/op | llhttp ns/op | llhttp+copy ns/op | "
          "llhttp/anhttp1 | llhttp_copy/anhttp1 | anhttp1 Ir | llhttp Ir | llhttp_copy Ir |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for idx, name, kind, payload in rows:
        med = {t: statistics.median(samples[(idx, t)]) for t in TOOLS}
        ir = {t: irs[(idx, t)] for t in TOOLS}
        irs_s = [("%d" % ir[t]) if ir[t] is not None else "-" for t in TOOLS]
        print("| %s | %d | %.1f | %.1f | %.1f | %.2fx | %.2fx | %s | %s | %s |" % (
            name, len(payload), med["anhttp1"], med["llhttp"], med["llhttp_copy"],
            med["llhttp"] / med["anhttp1"], med["llhttp_copy"] / med["anhttp1"],
            irs_s[0], irs_s[1], irs_s[2]))
    if ir_skipped:
        print("\nIr: skipped some/all columns (valgrind/callgrind unavailable or failed)")
    else:
        print("\nIr: Callgrind Ir per operation, collected only inside the measured "
              "helper (input copy, parse, result accessors, free).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
