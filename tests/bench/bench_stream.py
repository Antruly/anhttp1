#!/usr/bin/env python3
"""Full-message streaming benchmark driver: anhttp1 streaming C ABI vs llhttp.

Runs build/bench_stream over tests/bench/stream_messages.bin in alternating
tool order, pins to core 0 when taskset is available, and reports median/min
ns per message and the llhttp/anhttp1 speedup ratio.  Optionally collects
Callgrind Ir for each entry when valgrind is installed (IR=1).
"""
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BENCH = os.environ.get("BENCH_STREAM", os.path.join(ROOT, "build", "bench_stream"))
BUNDLE = os.environ.get("STREAM_BUNDLE",
                        os.path.join(ROOT, "tests", "bench", "stream_messages.bin"))
AN_TOOL = os.environ.get("AN_TOOL", "anhttp1_stream")
TOOLS = (AN_TOOL, "llhttp_stream")
NEXT_TOOL = "anhttp1_stream_next"
TOGGLE = {
    "anhttp1_stream": "run_anhttp1_stream*",
    "anhttp1_stream_direct": "run_anhttp1_stream*",
    "anhttp1_stream_next": "run_anhttp1_stream*",
    "llhttp_stream": "run_llhttp_stream",
}
NAMES = [
    "minimal_get", "browser_req", "big_100_headers", "post_cl",
    "post_chunked", "chunked_decode_4k", "response_reason", "pipelined_10",
    "upgrade_ws", "body_1m_stream", "lenient_flags", "error_early",
]


def run_ns(idx, tool, pin):
    cmd = [BENCH, BUNDLE, "--only", str(idx), "--mode", tool]
    if pin:
        cmd = ["taskset", "-c", "0"] + cmd
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit("bench_stream failed for %s idx=%d: %s" %
                         (tool, idx, p.stderr[:400]))
    for line in p.stdout.splitlines():
        parts = line.split()
        if (len(parts) >= 12 and parts[0] == "entry" and parts[2] == "tool"
                and parts[3] == tool):
            iters = int(parts[5])
            ns = int(parts[7])
            length = int(parts[9])
            return ns / iters, length
    raise SystemExit("missing output idx=%d tool=%s: %r" % (idx, tool, p.stdout))


def run_ir(idx, tool):
    valgrind = shutil.which("valgrind")
    if not valgrind:
        return None
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, "cg.out")
        cmd = [valgrind, "--tool=callgrind", "--callgrind-out-file=" + out,
               "--collect-atstart=no",
               "--toggle-collect=" + TOGGLE[tool],
               BENCH, BUNDLE, "--only", str(idx), "--mode", tool,
               "--iters", "1", "--warmup", "0"]
        env = dict(os.environ, LD_BIND_NOW="1")
        p = subprocess.run(cmd, capture_output=True, text=True, env=env)
        if p.returncode != 0 or not os.path.exists(out):
            return None
        events = None
        for line in open(out, encoding="utf-8", errors="replace"):
            if line.startswith("summary:"):
                events = int(line.split()[1])
                break
        if events is None and os.path.exists(out):
            for line in open(out, encoding="utf-8", errors="replace"):
                if line.startswith("events:"):
                    events = int(line.split()[1])
                    break
        return events


def main():
    rounds = int(os.environ.get("ROUNDS", "15"))
    repeats = int(os.environ.get("REPEATS", "3"))
    pin = os.environ.get("NO_TASKSET", "") == ""
    want_ir = os.environ.get("IR", "") != ""
    if not os.path.exists(BENCH):
        raise SystemExit("bench_stream missing at %s (run make build-bench-stream)" % BENCH)
    if not os.path.exists(BUNDLE):
        subprocess.run([sys.executable, os.path.join(ROOT, "tests", "bench",
                                                     "stream_messages.py"), BUNDLE],
                       check=True)

    samples = {t: {} for t in TOOLS + (NEXT_TOOL,)}
    lengths = {}
    for _rep in range(repeats):
        for r in range(rounds):
            order = TOOLS if (r % 2 == 0) else tuple(reversed(TOOLS))
            for idx in range(len(NAMES)):
                for tool in order:
                    ns, length = run_ns(idx, tool, pin)
                    samples[tool].setdefault(idx, []).append(ns)
                    lengths[idx] = length

    want_next = os.environ.get("NEXT", "") != ""
    if want_next:
        for _rep in range(repeats):
            for r in range(rounds):
                order = (TOOLS + (NEXT_TOOL,)) if (r % 2 == 0) else tuple(
                    reversed(TOOLS + (NEXT_TOOL,)))
                for idx in range(len(NAMES)):
                    for tool in order:
                        ns, length = run_ns(idx, tool, pin)
                        samples[tool].setdefault(idx, []).append(ns)
                        lengths[idx] = length

    rows = []
    for idx, name in enumerate(NAMES):
        a = samples[AN_TOOL][idx]
        l = samples["llhttp_stream"][idx]
        amed, amin = statistics.median(a), min(a)
        lmed, lmin = statistics.median(l), min(l)
        ratio = lmed / amed
        row = {
            "idx": idx, "name": name, "bytes": lengths[idx],
            "anhttp1_med": amed, "anhttp1_min": amin,
            "llhttp_med": lmed, "llhttp_min": lmin,
            "speedup_med": ratio, "speedup_min": lmin / amin,
            "pass": ratio >= 2.0,
        }
        if want_next:
            nn = samples[NEXT_TOOL][idx]
            row["anhttp1_next_med"] = statistics.median(nn)
            row["speedup_next_med"] = lmed / row["anhttp1_next_med"]
        rows.append(row)

    ir = {}
    if want_ir:
        for idx, name in enumerate(NAMES):
            a = run_ir(idx, "anhttp1_stream")
            l = run_ir(idx, "llhttp_stream")
            ir[idx] = (a, l)
            if a and l:
                rows[idx]["anhttp1_ir"] = a
                rows[idx]["llhttp_ir"] = l
                rows[idx]["ir_ratio"] = l / a

    try:
        load = list(os.getloadavg())
    except OSError:
        load = None
    result = {
        "rounds": rounds, "repeats": repeats,
        "samples_per_tool_message": rounds * repeats,
        "pinned_core": 0 if pin else None,
        "host_load": load,
        "rows": rows,
    }
    print(json.dumps(result, indent=2, sort_keys=True))

    print("\nRuns: %d x %d alternating rounds = %d samples per tool/message "
          "(ns/op median / min)" % (repeats, rounds, rounds * repeats))
    print("| message | bytes | %s ns | llhttp stream ns | "
          "speedup (llhttp/anhttp1) | pass >=2x |" % AN_TOOL)
    print("| --- | ---: | ---: | ---: | ---: | --- |")
    passed = 0
    for row in rows:
        if row["pass"]:
            passed += 1
        print("| %s | %d | %.1f / %.1f | %.1f / %.1f | %.2fx (min %.2fx) | %s |" %
              (row["name"], row["bytes"],
               row["anhttp1_med"], row["anhttp1_min"],
               row["llhttp_med"], row["llhttp_min"],
               row["speedup_med"], row["speedup_min"],
               "pass" if row["pass"] else "FAIL"))
    if want_next:
        print("\nEvent_next (per-event poll) comparison (ns/op median):")
        print("| message | batch event_buffer ns | event_next ns | next vs batch |")
        print("| --- | ---: | ---: | ---: |")
        for row in rows:
            print("| %s | %.1f | %.1f | %.2fx |" %
                  (row["name"], row["anhttp1_med"], row["anhttp1_next_med"],
                   row["anhttp1_next_med"] / row["anhttp1_med"]))
    print("\nSummary: %d/%d entries >= 2x on median (target: all entries)."
          % (passed, len(rows)))
    if want_ir:
        print("\nCallgrind Ir per message (one measured message per run):")
        print("| message | anhttp1 Ir | llhttp Ir | Ir ratio |")
        print("| --- | ---: | ---: | ---: |")
        for idx, name in enumerate(NAMES):
            a, l = ir.get(idx, (None, None))
            if a and l:
                print("| %s | %d | %d | %.2fx |" % (name, a, l, l / a))
    return 0


if __name__ == "__main__":
    sys.exit(main())
