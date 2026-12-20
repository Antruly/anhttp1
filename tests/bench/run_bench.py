#!/usr/bin/env python3
"""Run the benchmark binaries in alternating order for N rounds, pinned to
core 0 when taskset is available, and report median/min ns/req and MB/s.

Tools (all compiled by `make build-bench`):
  pico              clang -O3
  pico_native       clang -O3 -march=native
  verilith          cargo --release, RUSTFLAGS="-C target-cpu=native"
  anhttp1_native    anlangc build --cpu native
  anhttp1_baseline  anlangc build --cpu baseline
"""
import json
import os
import statistics
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import messages  # noqa: E402

TOOLS = [
    ("pico", "BENCH_PICO", ["build", "bench_pico"]),
    ("pico_native", "BENCH_PICO_NATIVE", ["build", "bench_pico_native"]),
    ("verilith", "BENCH_VERILITH", ["build", "cargo-bench", "release", "bench_verilith"]),
    ("anhttp1_native", "BENCH_ANHTTP1", ["build", "bench_anhttp1"]),
    ("anhttp1_baseline", "BENCH_ANHTTP1_BASELINE", ["build", "bench_anhttp1_baseline"]),
]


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
    repeats = int(os.environ.get("REPEATS", "1"))
    pin = os.environ.get("NO_TASKSET", "") == ""
    bundle = os.environ.get("BUNDLE", os.path.join(ROOT, "tests", "bench", "messages.bin"))
    if not os.path.exists(bundle):
        messages.write_bundle(bundle)
    tools = {}
    for name, env, rel in TOOLS:
        path = os.environ.get(env, os.path.join(ROOT, *rel))
        if os.path.exists(path):
            tools[name] = path
        else:
            sys.stderr.write("warning: %s missing at %s; skipping\n" % (name, path))
    if "pico" not in tools or "verilith" not in tools or "anhttp1_native" not in tools:
        raise SystemExit("required benchmark binary missing; run `make build-bench`")
    tool_names = [t[0] for t in TOOLS if t[0] in tools]
    names = messages.BENCH_NAMES + [messages.CHUNKED_NAME]
    samples = {k: {i: [] for i in range(len(names))} for k in tool_names}
    for rep in range(repeats):
        for r in range(rounds):
            seq = tool_names if (r + rep) % 2 == 0 else list(reversed(tool_names))
            for name in seq:
                out = run_one(tools[name], bundle, pin)
                for idx, (iters, ns) in out.items():
                    samples[name][idx].append((ns * 1.0) / iters)
    result = {"rounds": rounds, "repeats": repeats,
              "samples_per_tool_message": rounds * repeats,
              "pinned_core": 0 if pin else None, "messages": []}
    for idx, mname in enumerate(names):
        row = {"name": mname}
        for k in tool_names:
            vals = samples[k][idx]
            row[k] = {
                "median_ns": statistics.median(vals),
                "min_ns": min(vals),
                "max_ns": max(vals),
                "samples": len(vals),
            }
        result["messages"].append(row)
    print(json.dumps(result, indent=2))
    print()
    print("Compile flags: pico=-O3; pico_native=-O3 -march=native; "
          "verilith=release target-cpu=native; anhttp1_native=anlangc --cpu native; "
          "anhttp1_baseline=anlangc --cpu baseline")
    print("Runs: %d x %d alternating rounds = %d samples per tool/message "
          "(median / min ns per request, taskset -c 0)" % (
              repeats, rounds, repeats * rounds))
    print()
    print("| message | bytes | pico -O3 | pico -O3 native | verilith | anhttp1 native | anhttp1 baseline | anhttp1 MB/s | pico_n/anhttp1 | verilith/anhttp1 |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    lens = [len(m[2]) for m in messages.MESSAGES] + [len(messages.CHUNKED_DECODE[2])]

    def fmt(row, key):
        if key not in row:
            return "-"
        return "%.1f / %.1f" % (row[key]["median_ns"], row[key]["min_ns"])

    for row, blen in zip(result["messages"], lens):
        a = row["anhttp1_native"]["median_ns"]
        pn = row.get("pico_native", row["pico"])["median_ns"]
        v = row["verilith"]["median_ns"]
        mbs = blen / a * 1000.0
        print("| %s | %d | %s | %s | %s | %s | %s | %.1f | %.2fx | %.2fx |" % (
            row["name"], blen,
            fmt(row, "pico"), fmt(row, "pico_native"), fmt(row, "verilith"),
            fmt(row, "anhttp1_native"), fmt(row, "anhttp1_baseline"),
            mbs, pn / a, v / a))
    return 0


if __name__ == "__main__":
    sys.exit(main())
