#!/usr/bin/env python3
"""Differential test: AnLang verdict tool vs verilith-http verdict tool over
the deterministic corpus (fixed vectors + generated/mutated messages).

Differences that follow the llhttp 9.5.0 strict-mode authority ruling are
accepted when they match a documented compliance category; everything else
fails.
"""
import collections
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compliance
import corpus

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ANL = os.environ.get("ANHTTP1_BIN", os.path.join(ROOT, "build", "anhttp1"))
RUST = os.environ.get(
    "VERILITH_DIFF_BIN",
    os.path.join(ROOT, "build", "cargo-diff", "release", "verilith-diff"),
)
ORACLE = os.environ.get("LLHTTP_ORACLE",
                        os.path.join(ROOT, "build", "llhttp_oracle"))


def run(tool, data):
    p = subprocess.run([tool], input=data, capture_output=True)
    if p.returncode != 0:
        raise SystemExit("tool failed %s rc=%d %s" %
                         (tool, p.returncode,
                          p.stderr[:400].decode(errors="replace")))
    return p.stdout.decode("latin1").splitlines()


def main():
    if not os.path.exists(RUST):
        print("diff_test: skipped (verilith-diff unavailable)")
        return 0
    recs = corpus.all_records()
    data = corpus.pack(recs)
    a = run(ANL, data)
    b = run(RUST, data)
    c = run(ORACLE, data) if os.path.exists(ORACLE) else [None] * len(a)
    if len(a) != len(b):
        print("line count mismatch", len(a), len(b))
        return 1
    mismatches = 0
    counts = collections.Counter()
    unexpected = []
    for i, (x, y, z) in enumerate(zip(a, b, c)):
        if x == y:
            continue
        mismatches += 1
        tag, payload = recs[i]
        cat = compliance.classify_verilith_authority(tag, payload, x, y, z)
        if cat is None:
            unexpected.append((i, tag, payload, x, y, z))
        else:
            counts[cat] += 1
    for i, tag, payload, x, y, z in unexpected[:20]:
        print("MISMATCH record", i, "tag", tag, "payload", repr(payload[:120]))
        print("  anhttp1:", x)
        print("  verilith:", y)
        if z is not None:
            print("  llhttp :", z)
    if unexpected:
        print("diff_test: FAILED %d unexpected of %d records (%d authority "
              "differences)" % (len(unexpected), len(a), mismatches))
        return 1
    extra = ""
    if counts:
        extra = ", %d authority-aligned differences (%s)" % (
            sum(counts.values()),
            ", ".join("%s=%d" % kv for kv in sorted(counts.items())))
    print("diff_test: %d records agree%s" % (len(a) - mismatches, extra))
    return 0


if __name__ == "__main__":
    sys.exit(main())
