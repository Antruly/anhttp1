#!/usr/bin/env python3
"""Run the three parsers in alternating order for N rounds, pinned to core 0
when taskset is available, and report median ns/req and MB/s."""
import json
import os
import statistics
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import messages  # noqa: E402


def run_one(cmd, bundle, pin):
    full = (["taskset", "-c", "0"] if pin else []) + [cmd, bundle]
    p = subprocess.run(full, capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit("bench failed %s: %s" % (cmd, p.stderr[:400]))
    res = {}
    for line in p.stdout.splitlines():
        parts = line.split()
        if len(parts) == 6 and parts[0] == "entry":
            idx = int(parts[1])
            iters = int(parts[3])
            ns = int(parts[5])
            res[idx] = (iters, ns)
    return res


def main():
    rounds = int(os.environ.get("ROUNDS", "15"))
    bundle = os.environ.get("BUNDLE", os.path.join(ROOT, "tests", "bench", "messages.bin"))
    if not os.path.exists(bundle):
        messages.write_bundle(bundle)
    tools = {
        "pico": os.environ.get("BENCH_PICO", os.path.join(ROOT, "build", "bench_pico")),
        "verilith": os.environ.get("BENCH_VERILITH", os.path.join(ROOT, "build", "cargo-bench", "release", "bench_verilith")),
        "anhttp1": os.environ.get("BENCH_ANHTTP1", os.path.join(ROOT, "build", "bench_anhttp1")),
    }
    names = messages.BENCH_NAMES + [messages.CHUNKED_NAME]
    samples = {k: {i: [] for i in range(len(names))} for k in tools}
    order = ["pico", "verilith", "anhttp1"]
    for r in range(rounds):
        seq = order if r % 2 == 0 else list(reversed(order))
        for name in seq:
            out = run_one(tools[name], bundle, True)
            for idx, (iters, ns) in out.items():
                samples[name][idx].append((ns * 1.0) / iters)
    result = {"rounds": rounds, "messages": []}
    for idx, mname in enumerate(names):
        row = {"name": mname}
        for k in tools:
            vals = samples[k][idx]
            row[k] = {"median_ns": statistics.median(vals), "min_ns": min(vals),
                      "max_ns": max(vals), "samples": len(vals)}
        result["messages"].append(row)
    print(json.dumps(result, indent=2))
    print()
    print("| message | bytes | pico ns | verilith ns | anhttp1 ns | anhttp1 MB/s | pico/anhttp1 | verilith/anhttp1 |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    lens = [len(m[2]) for m in messages.MESSAGES] + [len(messages.CHUNKED_DECODE[2])]
    for row, blen in zip(result["messages"], lens):
        p = row["pico"]["median_ns"]
        v = row["verilith"]["median_ns"]
        a = row["anhttp1"]["median_ns"]
        mbs = blen / a * 1000.0
        print("| %s | %d | %.1f | %.1f | %.1f | %.1f | %.2fx | %.2fx |" % (
            row["name"], blen, p, v, a, mbs, p / a, v / a))
    return 0


if __name__ == "__main__":
    sys.exit(main())
