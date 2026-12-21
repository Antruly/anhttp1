#!/usr/bin/env python3
"""C ABI microbenchmark driver: anhttp1 C ABI vs llhttp 9.5.0 strict mode.

Measures the same tests/bench/messages.bin request/response head messages as
the five-column benchmark:
  anhttp1         one-shot anhttp1_parse_request/response + scalar accessors
                  + free (copies input, allocates header table and carrier)
  anhttp1_parser  reusable anhttp1_parser context (created once, input copied
                  into its reusable buffer) + parser scalar accessors
  anhttp1_parser_info
                  reusable context + one parse_request_info call filling an
                  anhttp1_result_info struct (no per-field accessor calls)
  anhttp1_direct  direct AnLang parse_request/parse_response with a reusable
                  header vec and string view (no C ABI copy or result handle)
  llhttp          llhttp_init + llhttp_execute stopped at headers complete
  llhttp_copy     memcpy into a work buffer + the same llhttp parse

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
DIRECT = os.environ.get("BENCH_CAPI_DIRECT",
                        os.path.join(ROOT, "build", "bench_capi_direct"))
BUNDLE = os.environ.get("BUNDLE", os.path.join(ROOT, "tests", "bench", "messages.bin"))
TOOLS = ("anhttp1", "anhttp1_parser", "anhttp1_parser_info", "llhttp",
         "llhttp_copy")
DIRECT_TOOL = "anhttp1_direct"
TOGGLE = {
    "anhttp1": "run_anhttp1_once",
    "anhttp1_parser": "run_anhttp1_parser_once",
    "anhttp1_parser_info": "run_anhttp1_parser_info_once",
    "llhttp": "run_llhttp_once",
    "llhttp_copy": "run_llhttp_once",
    "anhttp1_direct": None,
}


def run_ns(idx, tool, pin):
    if tool == DIRECT_TOOL:
        cmd = [DIRECT, BUNDLE, "--only", str(idx)]
    else:
        cmd = [BENCH, BUNDLE, "--only", str(idx), "--mode", tool]
    if pin:
        cmd = ["taskset", "-c", "0"] + cmd
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit("bench failed for %s: %s" % (tool, p.stderr[:400]))
    for line in p.stdout.splitlines():
        parts = line.split()
        if (len(parts) >= 8 and parts[0] == "entry" and parts[2] == "tool"
                and parts[3] == tool):
            iters = int(parts[5])
            ns = int(parts[7])
            return ns / iters
    raise SystemExit("missing output for idx=%d tool=%s: %r" % (idx, tool, p.stdout))


def run_ir(idx, tool, kind):
    valgrind = shutil.which("valgrind")
    if not valgrind:
        return None
    if tool == DIRECT_TOOL:
        exe = DIRECT
        args = [BUNDLE, "--only", str(idx), "--iters", "1", "--warmup", "0"]
        toggle = "run_parse"
    else:
        exe = BENCH
        args = [BUNDLE, "--only", str(idx), "--mode", tool, "--iters", "1",
                "--warmup", "0"]
        toggle = TOGGLE[tool]
    with tempfile.TemporaryDirectory(prefix="anhttp1-capi-cg-") as td:
        out = os.path.join(td, "callgrind.out")
        cmd = [
            valgrind, "--tool=callgrind", "--collect-atstart=no",
            "--toggle-collect=" + toggle,
            "--callgrind-out-file=" + out,
            exe,
        ] + args
        env = dict(os.environ)
        env["LD_BIND_NOW"] = "1"
        p = subprocess.run(cmd, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, env=env)
        if p.returncode != 0 or not os.path.exists(out):
            return None
        with open(out, "r", encoding="latin1") as f:
            for line in f:
                if line.startswith("summary:"):
                    return int(line.split()[1])
    return None


def med_min(samples):
    return statistics.median(samples), min(samples)


def main():
    rounds = int(os.environ.get("ROUNDS", "9"))
    passes = int(os.environ.get("PASSES", "1"))
    pin = os.environ.get("NO_TASKSET", "") == "" and shutil.which("taskset")
    if not os.path.exists(BENCH):
        raise SystemExit("bench_capi binary missing; run make bench-capi")
    if not os.path.exists(DIRECT):
        raise SystemExit("bench_capi_direct binary missing; run make bench-capi")
    if not os.path.exists(BUNDLE):
        messages.write_bundle(BUNDLE)
    rows = [(i, name, kind, payload)
            for i, (name, kind, payload) in enumerate(messages.MESSAGES)
            if kind in (0, 1)]
    all_tools = TOOLS + (DIRECT_TOOL,)
    samples = {(i, t): [] for i, _, _, _ in rows for t in all_tools}
    for ps in range(passes):
        for r in range(rounds):
            for idx, name, kind, payload in rows:
                order = all_tools if ((r + ps) % 2 == 0) else tuple(reversed(all_tools))
                for tool in order:
                    samples[(idx, tool)].append(run_ns(idx, tool, bool(pin)))
    irs = {}
    ir_skipped = False
    for idx, name, kind, payload in rows:
        for tool in all_tools:
            v = run_ir(idx, tool, kind)
            if v is None:
                ir_skipped = True
            irs[(idx, tool)] = v

    total = passes * rounds
    print("C ABI microbenchmark: %d passes x %d rounds = %d samples/tool, "
          "iterations inside harness, pinned_core=%s" % (
              passes, rounds, total, 0 if pin else None))
    print("anhttp1 = one-shot copy+alloc/free; anhttp1_parser = reusable context "
          "with scalar accessor calls; anhttp1_parser_info = reusable context "
          "with one parse_request_info call; both copy the needed head bytes "
          "into the reusable buffer; anhttp1_direct = direct AnLang parse "
          "(string view, reusable header vec); llhttp_copy adds memcpy on the "
          "llhttp side.")
    print()

    def ns_cell(t):
        med, mn = med_min(samples[(idx, t)])
        return "%.1f / %.1f" % (med, mn)

    def ratio_cell(num_t, den_t, num_idx=None):
        a = samples[(num_idx if num_idx is not None else idx, num_t)]
        b = samples[(idx, den_t)]
        return statistics.median(a) / statistics.median(b)

    print("### Latency (median / min ns per operation)")
    print()
    print("| message | bytes | anhttp1 old ns | anhttp1_parser ns | "
          "anhttp1_parser_info ns | anhttp1_direct ns | llhttp ns | "
          "llhttp+copy ns |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for idx, name, kind, payload in rows:
        print("| %s | %d | %s | %s | %s | %s | %s | %s |" % (
            name, len(payload),
            ns_cell("anhttp1"), ns_cell("anhttp1_parser"),
            ns_cell("anhttp1_parser_info"), ns_cell(DIRECT_TOOL),
            ns_cell("llhttp"), ns_cell("llhttp_copy")))
    print()

    print("### Speedups (llhttp / anhttp1; larger is faster for anhttp1)")
    print()
    print("| message | old vs llhttp | old vs llhttp+copy | "
          "new(acc) vs llhttp | new(acc) vs llhttp+copy | "
          "new(info) vs llhttp | new(info) vs llhttp+copy | "
          "direct vs llhttp | direct vs llhttp+copy |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for idx, name, kind, payload in rows:
        print("| %s | %.2fx | %.2fx | %.2fx | %.2fx | %.2fx | %.2fx | %.2fx | %.2fx |" % (
            name,
            ratio_cell("llhttp", "anhttp1"),
            ratio_cell("llhttp_copy", "anhttp1"),
            ratio_cell("llhttp", "anhttp1_parser"),
            ratio_cell("llhttp_copy", "anhttp1_parser"),
            ratio_cell("llhttp", "anhttp1_parser_info"),
            ratio_cell("llhttp_copy", "anhttp1_parser_info"),
            ratio_cell("llhttp", DIRECT_TOOL),
            ratio_cell("llhttp_copy", DIRECT_TOOL)))
    print()

    print("### Callgrind Ir per operation")
    print()
    print("| message | anhttp1 old Ir | anhttp1_parser Ir | "
          "anhttp1_parser_info Ir | anhttp1_direct Ir | llhttp Ir | "
          "llhttp+copy Ir | new(info) Ir ratio vs llhttp | "
          "direct Ir ratio vs llhttp |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for idx, name, kind, payload in rows:
        ir = {t: irs[(idx, t)] for t in all_tools}
        cells = [("%d" % ir[t]) if ir[t] is not None else "-" for t in
                 ("anhttp1", "anhttp1_parser", "anhttp1_parser_info",
                  DIRECT_TOOL, "llhttp", "llhttp_copy")]
        new_ratio = ("%.2fx" % (ir["llhttp"] / ir["anhttp1_parser_info"])
                     if ir["llhttp"] is not None and ir["anhttp1_parser_info"] else "-")
        dir_ratio = ("%.2fx" % (ir["llhttp"] / ir[DIRECT_TOOL])
                     if ir["llhttp"] is not None and ir[DIRECT_TOOL] else "-")
        print("| %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            name, cells[0], cells[1], cells[2], cells[3], cells[4], cells[5],
            new_ratio, dir_ratio))
    if ir_skipped:
        print("\nIr: skipped some/all columns (valgrind/callgrind unavailable or failed)")
    else:
        print("\nIr: Callgrind Ir per operation with LD_BIND_NOW=1, collected only "
              "inside the measured helper/parse function (input copy, parse, "
              "result accessors, free where applicable).")
    print()

    # Explicit hard-target check for the new C ABI (both accessor and info
    # styles) and the direct parse layer.
    bad_new = []
    bad_direct = []
    for idx, name, kind, payload in rows:
        for tool in ("anhttp1_parser", "anhttp1_parser_info"):
            r1 = ratio_cell("llhttp", tool)
            r2 = ratio_cell("llhttp_copy", tool)
            if min(r1, r2) < 2.0:
                bad_new.append((tool, name, r1, r2))
        d1 = ratio_cell("llhttp", DIRECT_TOOL)
        d2 = ratio_cell("llhttp_copy", DIRECT_TOOL)
        if min(d1, d2) < 2.0:
            bad_direct.append((name, d1, d2))
    print("Hard target >=2.0x: new C ABI vs llhttp/llhttp_copy: %s; "
          "direct parse vs llhttp/llhttp_copy: %s" % (
              "PASS" if not bad_new else "FAIL %r" % (bad_new,),
              "PASS" if not bad_direct else "FAIL %r" % (bad_direct,)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
